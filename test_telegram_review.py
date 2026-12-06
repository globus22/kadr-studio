"""Offline Telegram approval tests. No credentials, real bot, worker or publication."""
import json
from pathlib import Path
from queue import Queue
import tempfile
import threading
from unittest import TestCase, main
from unittest.mock import Mock, patch
import zipfile

import telegram_review as tr


class FakeTelegram:
    def __init__(self):
        self.calls = []
        self.keyboards = {}
        self.serial = 100
        self.owner = 19
        self.bot = 61
        self.channel = -10073
        self.username = 'fixture_bot'
        self.webhook = ''

    def _message(self, payload):
        self.serial += 1
        self.keyboards[self.serial] = payload.get('reply_markup', {}).get('inline_keyboard', [])
        return {'message_id': self.serial, 'chat': {'id': payload['chat_id'], 'type': 'private'}}

    def call(self, method, **payload):
        self.calls.append((method, payload))
        if method == 'getMe':
            return {'id': self.bot, 'is_bot': True, 'username': self.username}
        if method == 'getChat':
            return {'id': self.channel, 'type': 'channel'}
        if method == 'getChatAdministrators':
            return [{'status': 'creator', 'user': {'id': self.owner, 'is_bot': False}}]
        if method == 'getWebhookInfo':
            return {'url': self.webhook}
        if method == 'sendMessage':
            return self._message(payload)
        if method in ('editMessageReplyMarkup','editMessageText'):
            self.keyboards[payload['message_id']] = payload['reply_markup']['inline_keyboard']
            return True
        if method == 'answerCallbackQuery':
            return True
        raise AssertionError(f'Unexpected Telegram call: {method}')

    def media(self, method, payload, files):
        self.calls.append((method, payload))
        if method == 'sendVideo':
            return self._message(payload)
        if method == 'sendMediaGroup':
            return [self._message(payload) for _ in files]
        raise AssertionError(f'Unexpected Telegram media: {method}')

    def button(self, message_id, prefix):
        return next(b['callback_data'] for row in self.keyboards[message_id] for b in row
                    if b['text'].startswith(prefix))


class TelegramReviewTests(TestCase):
    def setUp(self):
        self.enterContext(patch('socket.getaddrinfo', side_effect=AssertionError('Unexpected DNS')))
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('Unexpected network')))
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        import studio

        self.studio = studio
        self.root = Path(tmp).resolve()
        self.enterContext(patch.multiple(studio, STORE=self.root, DB=self.root/'store.db', Q=Queue()))
        self.enterContext(patch.object(tr.autopilot, 'DISPATCH', threading.Event()))
        self.routes = {'vk': 'VK · канал 900', 'youtube': 'YouTube · канал 901'}
        self.enterContext(patch.object(tr.channels, 'configured', side_effect=lambda: self.routes.copy()))
        self.publish = self.enterContext(patch.object(tr.channels, 'publish', side_effect=AssertionError('Unexpected publication')))
        self.approval = self.enterContext(patch.object(tr.autopilot, 'approve', wraps=tr.autopilot.approve))
        self.api = FakeTelegram()
        self.binding = tr.identity(self.api, '@fixture_channel')
        studio.init()
        studio.put(tr.BINDING, self.binding)
        self.review = tr.Review(studio, self.api, self.binding)

    def ready(self, title='Проверка ролика', thread='Тред для проверки', **status):
        studio = self.studio
        data = studio.draftdata(dict(
            title=title, post='Пост для проверки', thread=thread,
            theme='night', voice='silent', scenes=[dict(headline='Разбор', text='Реплика.')]*3,
        ))
        job = studio.enqueue(data)
        self.assertEqual(studio.Q.get_nowait(), job)
        studio.Q.task_done()
        folder = studio.STORE/job
        folder.mkdir()
        (folder/'film.mp4').write_bytes(b'synthetic video')
        (folder/'scenario.json').write_text(json.dumps(data), encoding='utf-8')
        for i in range(1,6):
            (folder/f'0{i}.png').write_bytes(bytes([i]))
        with zipfile.ZipFile(folder/'kit.zip','w') as kit:
            for path in folder.iterdir():
                if path.name != 'kit.zip':
                    kit.write(path, path.name)
        studio.update(job, status='ready', archive=studio.digest(folder/'kit.zip'),
                      checksum=studio.digest(folder/'film.mp4'), **status)
        return job

    def click(self, data, message_id=21, sender=None, chat=None, chat_type='private'):
        owner = self.binding['owner']
        callback = dict(id='fixture', data=data, **{
            'from': {'id': owner if sender is None else sender, 'is_bot': False},
            'message': {'message_id': message_id, 'chat': {'id': owner if chat is None else chat,
                                                          'type': chat_type}},
        })
        self.review.update({'callback_query': callback})

    def dm(self, text, sender=None, chat_type='private'):
        sender = self.binding['owner'] if sender is None else sender
        self.review.update({'message': {'text': text, 'from': {'id': sender, 'is_bot': False},
                                        'chat': {'id': sender, 'type': chat_type}}})

    def open_preview(self, job):
        self.click('k:v:'+job)
        return self.api.serial

    def select_vk(self, message_id):
        self.click(self.api.button(message_id, 'Выбрать площадки'), message_id)
        self.click(self.api.button(message_id, '○ VK'), message_id)
        return self.confirmation(message_id)

    def confirmation(self, message_id):
        self.click(self.api.button(message_id, 'Проверить адресатов'), message_id)
        return self.api.button(self.api.serial, 'Одобрить и отправить'), self.api.serial

    def assert_pending(self, job):
        self.assertFalse(self.studio.job(job)['approved'])
        self.assertFalse(self.studio.job(job).get('deliveries'))
        self.publish.assert_not_called()

    def test_threads_preview_labels_question_and_answer_without_approval(self):
        copy = tr.threads_copy.compose('Какая пицца больше?', 'Одна на 40 см.')
        job = self.ready(thread=copy)
        preview = self.open_preview(job)
        self.click(self.api.button(preview, 'Threads'), preview)
        method, payload = self.api.calls[-1]
        self.assertEqual(method, 'sendMessage')
        self.assertEqual(payload['text'], '«Проверка ролика»\n\nПост · вопрос\nКакая пицца больше?\n'
                         'Ответ — в первом комментарии.\n\nКомментарий · ответ\nОдна на 40 см.')
        self.assert_pending(job)

    def test_cancel_confirmation_invalidates_the_approval_button(self):
        job = self.ready()
        preview = self.open_preview(job)
        approval, confirmation = self.select_vk(preview)
        self.click(self.api.button(confirmation,'Отмена'),confirmation)
        self.click(approval,confirmation)
        self.assert_pending(job)
        self.approval.assert_not_called()

    def test_status_requires_public_access_and_verification_and_never_reuploads(self):
        job = self.ready(approved=True)
        for row, expected in [
            ({'status':'verifying'},'загружено, проверяем доступ'),
            ({'status':'verifying','visibility':'processing'},'идёт обработка'),
            ({'status':'not_public','visibility':'private'},'закрытый доступ'),
            ({'status':'not_public','visibility':'unlisted'},'доступ по ссылке'),
            ({'status':'not_public','visibility':'failed'},'сбой обработки'),
            ({'status':'not_public','visibility':'unknown'},'нет ответа о доступности'),
            ({'status':'sent','visibility':'public'},'открытый доступ не подтверждён'),
            ({'status':'sent','verifiedAt':'2026-12-06','visibility':'private'},'открытый доступ не подтверждён'),
            ({'status':'sent','verifiedAt':'2026-12-06','visibility':'public'},'опубликовано, открытый доступ проверен'),
        ]:
            with self.subTest(row=row):
                self.studio.update(job,deliveries={'youtube':row,'vk':{'status':'sent'}})
                self.dm('/status')
                text=self.api.calls[-1][1]['text']
                self.assertIn(expected,text)
                self.assertIn('VK · видео и запись — отправлено, открытый доступ не подтверждён',text)
                if row['status']=='not_public':
                    self.assertIn('Обновить метрики',text)
                if not expected.startswith('опубликовано'):
                    self.assertNotIn('опубликовано',text)
                self.assertFalse(self.review.reviewable(self.studio.job(job)))
        self.click(self.api.button(self.api.serial, 'Обновить статус'),self.api.serial)
        self.assertIn('опубликовано, открытый доступ проверен',self.api.calls[-1][1]['text'])
        self.publish.assert_not_called()
        self.approval.assert_not_called()

    def test_each_social_delivery_requires_its_own_verified_public_status(self):
        job = self.ready(approved=True)
        for key in ('vk','instagram','instagram_cards','telegram','telegram_cards','telegram_post','threads'):
            with self.subTest(key=key):
                label = 'Threads · текстовая ветка' if key=='threads' else tr.TARGETS[key]
                for row, expected in [
                    ({'status':'sent'}, 'отправлено, открытый доступ не подтверждён'),
                    ({'status':'not_public','visibility':'unknown'}, 'открытый доступ не подтверждён · нет ответа о доступности'),
                    ({'status':'verifying'}, 'отправлено, проверяем доступ'),
                    ({'status':'sent','visibility':'public','verifiedAt':'2026-12-06'}, 'опубликовано, открытый доступ проверен'),
                ]:
                    self.studio.update(job,deliveries={key:row})
                    self.dm('/status')
                    text=self.api.calls[-1][1]['text']
                    self.assertIn(label+' — '+expected,text)
                    self.assertEqual('Обновить метрики' in text,row['status']=='not_public' or row=={'status':'sent'})
                    if row.get('visibility')=='unknown':
                        self.assertNotIn('закрытый доступ',text)
        self.publish.assert_not_called()
        self.approval.assert_not_called()

    def test_youtube_access_visible_before_confirmation_and_route_unchanged(self):
        self.routes['youtube']='YouTube · канал 901 · public'
        job=self.ready()
        message_id=self.open_preview(job)
        self.click(self.api.button(message_id,'Выбрать площадки'),message_id)
        self.click(self.api.button(message_id,'○ YouTube'),message_id)
        approve, confirmation=self.confirmation(message_id)
        self.assertIn('открытый доступ',self.api.calls[-1][1]['text'])
        self.click(approve,confirmation)
        self.assertIn('/status',self.api.calls[-1][1]['text'])
        self.assertEqual(self.studio.job(job)['deliveries']['youtube']['label'],self.routes['youtube'])

    def test_start_and_queue_show_only_ready_unapproved_jobs_to_private_owner(self):
        job = self.ready()
        self.ready('Одобрен', approved=True)
        self.ready('Отклонён', rejected=True)
        self.ready('Заменён', supersededBy='b'*32)
        self.ready('Доставка уже была', deliveries={'vk': {'status':'sent'}})
        before = len(self.api.calls)
        self.dm('/start', sender=806)
        self.dm('/queue', chat_type='group')
        self.assertEqual(len(self.api.calls), before)
        for command in ('/start', '/queue'):
            with self.subTest(command=command):
                self.dm(command)
                send, payload = self.api.calls[-1]
                self.assertEqual((send,payload['chat_id']), ('sendMessage',self.binding['owner']))
                self.assertIs(payload['protect_content'], True)
                self.assertEqual([b['callback_data'] for row in payload['reply_markup']['inline_keyboard']
                                  for b in row if b['callback_data'].startswith('k:v:')], ['k:v:'+job])
        self.assert_pending(job)

    def test_foreign_user_or_chat_cannot_read_private_preview_or_approve(self):
        job = self.ready()
        message_id = self.open_preview(job)
        approve, confirmation = self.select_vk(message_id)
        for kwargs in ({'sender':89}, {'chat':89}, {'chat_type':'supergroup'}):
            with self.subTest(kwargs=kwargs):
                before = len(self.api.calls)
                self.click('k:v:'+job, message_id, **kwargs)
                self.click(approve, confirmation, **kwargs)
                self.assertEqual([method for method,_ in self.api.calls[before:]],
                                 ['answerCallbackQuery','answerCallbackQuery'])
        self.approval.assert_not_called()
        self.assert_pending(job)

    def test_selecting_platform_does_not_approve_and_unknown_callbacks_do_nothing(self):
        job = self.ready()
        message_id = self.open_preview(job)
        preview = next(payload for method,payload in self.api.calls if method == 'sendVideo')
        self.assertIs(preview['protect_content'], True)
        self.assertEqual(preview['chat_id'], self.binding['owner'])
        self.select_vk(message_id)
        for data in ('x:approve', 'k:unknown:token', 'k:a:unrecognized', 'k:a:x:y'):
            self.click(data, message_id)
        self.approval.assert_not_called()
        self.assert_pending(job)

    def test_expired_or_wrong_message_cannot_approve(self):
        job = self.ready()
        message_id = self.open_preview(job)
        approve, confirmation = self.select_vk(message_id)
        self.click(approve, confirmation+1000)
        self.click(approve, message_id)
        self.assert_pending(job)
        for session in self.review.sessions.values():
            session.expires = 0
        self.click(approve, confirmation)
        self.approval.assert_not_called()
        self.assert_pending(job)

    def test_double_click_approves_once_and_only_selected_routes(self):
        job = self.ready()
        message_id = self.open_preview(job)
        approve, confirmation = self.select_vk(message_id)
        self.click(approve, confirmation)
        self.assertTrue(self.studio.job(job)['approved'])
        self.assertEqual(set(self.studio.job(job)['deliveries']), {'vk'})
        self.assertEqual(self.studio.job(job)['deliveries']['vk']['status'], 'queued')
        tr.autopilot.set_delivery(self.studio,job,'vk',status='blocked')
        self.click(approve, confirmation)
        self.approval.assert_called_once()
        self.assertEqual(self.studio.job(job)['deliveries']['vk']['status'], 'blocked')
        self.publish.assert_not_called()

    def test_version_destination_and_owner_changes_invalidate_preview(self):
        for change in ('version','destination','owner','media'):
            with self.subTest(change=change):
                job = self.ready()
                message_id = self.open_preview(job)
                approve, confirmation = self.select_vk(message_id)
                if change == 'version':
                    self.studio.update(job, archive='0'*64)
                elif change == 'destination':
                    self.routes['vk'] = 'VK · другой канал'
                elif change == 'owner':
                    self.api.owner = self.binding['owner']+1
                else:
                    (self.root/job/'film.mp4').write_bytes(b'changed')
                self.click(approve, confirmation)
                self.assert_pending(job)
                self.routes['vk'] = 'VK · канал 900'
                self.api.owner = self.binding['owner']

    def test_approval_button_cannot_confirm_another_selection(self):
        job = self.ready()
        message_id = self.open_preview(job)
        stale_approve, stale_confirmation = self.select_vk(message_id)
        self.click(self.api.button(message_id, '○ YouTube'), message_id)
        self.click(stale_approve, stale_confirmation)
        self.approval.assert_not_called()
        self.assert_pending(job)
        self.click(*self.confirmation(message_id))
        self.approval.assert_called_once()
        self.assertEqual(set(self.studio.job(job)['deliveries']), {'vk','youtube'})

    def test_failed_keyboard_edit_revokes_older_confirmation(self):
        job = self.ready()
        message_id = self.open_preview(job)
        stale_approve, stale_confirmation = self.select_vk(message_id)
        switch = self.api.button(message_id, '○ YouTube')
        call = self.api.call

        def timeout(method, **payload):
            if method == 'editMessageReplyMarkup':
                raise tr.TelegramError(503)
            return call(method, **payload)

        with patch.object(self.api,'call',side_effect=timeout):
            try:
                self.click(switch, message_id)
            except tr.TelegramError:
                pass
        self.click(stale_approve, stale_confirmation)
        self.approval.assert_not_called()
        self.assert_pending(job)

    def test_poller_progresses_offset_and_acknowledges_only_processed_updates(self):
        self.ready()
        stop = threading.Event()
        poll_offsets = []
        fake_api = self.api
        call = fake_api.call

        def side_effect(method, **payload):
            if method != 'getUpdates':
                return call(method, **payload)
            if set(payload.get('allowed_updates', [])) != {'message','callback_query'}:
                stop.set()
                raise AssertionError('Unexpected Telegram update subscription')
            poll_offsets.append(payload['offset'])
            if len(poll_offsets)>1:
                stop.set()
                return []
            return [{'update_id':71,'message':{'chat':{'id':555,'type':'private'},
                                               'from':{'id':555,'is_bot':False},'text':'/queue'}},
                    {'update_id':72,'message':{'chat':{'id':fake_api.owner,'type':'private'},
                                               'from':{'id':fake_api.owner,'is_bot':False},'text':'/queue'}}]

        with patch.object(tr, 'Telegram', return_value=fake_api), patch.object(fake_api,'call',side_effect=side_effect):
            tr.run(self.studio,stop)
        self.assertEqual(poll_offsets,[0,73])
        self.assertEqual(self.studio.get('telegram:review:offset:'+str(self.binding['bot'])), 73)
        self.assertEqual(len([payload for method,payload in fake_api.calls if method=='sendMessage']),1)
        self.approval.assert_not_called()
        self.publish.assert_not_called()

    def test_poller_does_not_process_returned_batch_after_stop_or_unbind(self):
        self.ready()
        for revoke in (False, True):
            with self.subTest(revoke=revoke):
                self.studio.put(tr.BINDING,self.binding)
                stop = threading.Event()
                call = self.api.call

                def during_poll(method, **payload):
                    if method != 'getUpdates':
                        return call(method, **payload)
                    if revoke:
                        self.studio.put(tr.BINDING,None)
                    else:
                        stop.set()
                    owner = self.api.owner
                    return [{'update_id':81,'message':{'chat':{'id':owner,'type':'private'},
                                                       'from':{'id':owner,'is_bot':False},'text':'/queue'}}]

                with patch.object(tr, 'Telegram', return_value=self.api), patch.object(self.api,'call',side_effect=during_poll):
                    tr.run(self.studio,stop)
                self.assertFalse(any(method=='sendMessage' for method,_ in self.api.calls))
                self.assertIsNone(self.studio.get('telegram:review:offset:'+str(self.binding['bot'])))
        self.approval.assert_not_called()
        self.publish.assert_not_called()

    def test_direct_transport_closes_connection_and_scrubs_api_errors(self):
        conn = Mock(spec=['request','getresponse','close'])
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"ok":true,"result":{"id":61}}'
        with patch.object(tr.http.client,'HTTPSConnection',return_value=conn) as connect:
            api = tr.Telegram('61:synthetic-fixture')
            self.assertEqual(api.call('getMe'), {'id':61})
            connect.assert_called_once_with('api.telegram.org',timeout=35)
            conn.close.assert_called_once()
            response.status = 429
            response.read.return_value = b'{"ok":false,"description":"sensitive server response"}'
            with self.assertRaises(tr.TelegramError) as error:
                api.call('getUpdates')
            self.assertEqual(error.exception.code,429)
            self.assertNotIn('sensitive server response',str(error.exception))
            self.assertEqual(conn.close.call_count,2)


if __name__ == '__main__':
    main()
