"""Offline regression tests. No server, clock thread, real account or upload."""
import json
import os
from pathlib import Path
from queue import Queue
import tempfile
from unittest import TestCase, main
from unittest.mock import patch
import zipfile
import threading


class AutoTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.enterContext(patch.dict(os.environ, STUDIO_DATA=str(self.root), STUDIO_USE_AI='0', STUDIO_USE_HEYGEN='0'))
        import studio, autopilot, channels
        self.s, self.a = studio, autopilot
        self.enterContext(patch.multiple(studio, STORE=self.root, DB=self.root/'store.db', Q=Queue()))
        self.enterContext(patch.object(autopilot, 'DISPATCH', threading.Event()))
        self.enterContext(patch('socket.getaddrinfo', side_effect=AssertionError('Unexpected DNS')))
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('Unexpected network')))
        self.routes = {'vk':'VK · тест 225', 'youtube':'YouTube · UC'+'x'*22+' · public'}
        self.enterContext(patch.object(channels, 'configured', side_effect=lambda: dict(self.routes)))
        self.pub = self.enterContext(patch.object(channels, 'publish', return_value={'id':'fixture-123','url':''}))
        self.visible = self.enterContext(patch.object(channels,'youtube_visibility',return_value='public',create=True))
        self.social = self.enterContext(patch.object(channels,'social_visibility',return_value='public',create=True))
        self.stats = self.enterContext(patch.object(channels, 'metrics', return_value={'views':700,'shares':14}))
        studio.init()
        studio.put('auto', {**autopilot.DEFAULT, 'feeds':[], 'topic':'both', 'enabled':True, 'limit':2})

    def ready(self, title='Тест ролика'):
        s=self.s
        data={'title':title,'post':'Текст для теста', 'thread':'Тред', 'scenes':[dict(text='Реплика',headline='Тест')]*3,
              'theme':'night','voice':'silent','reference':''}
        i=s.enqueue(data,automatic=True,topic='ai')
        self.assertEqual(s.Q.get_nowait(),i)
        s.Q.task_done()
        folder=s.STORE/i
        folder.mkdir()
        (folder/'film.mp4').write_bytes(b'test video')
        (folder/'scenario.json').write_text(json.dumps(data),encoding='utf-8')
        for n in range(1,6):
            (folder/f'0{n}.png').write_bytes(bytes([n]))
        with zipfile.ZipFile(folder/'kit.zip','w') as z:
            for p in folder.iterdir():
                if p.name!='kit.zip':z.write(p,p.name)
        s.update(i,status='ready',archive=s.digest(folder/'kit.zip'),checksum=s.digest(folder/'film.mp4'))
        return i

    def approval(self,i,*slugs):
        return dict(id=i,archive=self.s.job(i)['archive'],confirm=True,targets={k:self.routes[k] for k in slugs})

    def test_pause_alternation_capacity_and_rejection(self):
        a,s=self.a,self.s
        a.action(s,'settings',dict(a.settings(s),enabled=False))
        self.assertIsNone(a.prepare(s))
        self.assertFalse(s.jobs())
        a.action(s,'settings',dict(a.settings(s),enabled=True))
        x,y=a.prepare(s),a.prepare(s)
        self.assertEqual({s.job(x)['topic'],s.job(y)['topic']},{'math','ai'})
        self.assertNotEqual(s.job(x)['sourceKey'],s.job(y)['sourceKey'])
        with self.assertRaises(ValueError):a.prepare(s)
        s.update(x,status='ready')
        a.action(s,'reject',dict(id=x))
        self.assertTrue(s.job(x)['rejected'])
        z=a.prepare(s)
        self.assertNotEqual(s.job(z)['sourceKey'],s.job(x)['sourceKey'])
        self.pub.assert_not_called()

    def test_archive_only_and_consent_guards(self):
        a,s=self.a,self.s
        i=self.ready()
        valid=self.approval(i,'vk')
        for change in ({'confirm':False},{'confirm':1},{'targets':{'vk':'другой адресат'}},
                       {'targets':{'invalid':'любое'}},{'archive':'0000'}):
            with self.assertRaises(ValueError):a.approve(s,{**valid,**change})
            self.assertFalse(s.job(i)['approved'])
        a.approve(s,self.approval(i))
        self.assertTrue(s.job(i)['approved'])
        a.send(s,i,'vk')
        self.pub.assert_not_called()

    def test_snapshot_integrity_and_destination_binding(self):
        a,s=self.a,self.s
        for scenario in ['archive','destination','script']:
            i=self.ready()
            a.approve(s,self.approval(i,'vk'))
            if scenario=='archive':(s.STORE/i/'kit.zip').write_bytes(b'modified')
            if scenario=='destination':self.routes['vk']='VK · другой адресат'
            if scenario=='script':s.update(i,data={**s.job(i)['data'],'title':'Подмена'})
            a.send(s,i,'vk')
            self.assertEqual(s.job(i)['deliveries']['vk']['status'],'blocked')
        self.pub.assert_not_called()

    def test_approval_rejects_modified_files(self):
        a,s=self.a,self.s
        for name in ['film.mp4','kit.zip','03.png']:
            i=self.ready()
            (s.STORE/i/name).write_bytes(b'changed')
            with self.assertRaises(ValueError):a.approve(s,self.approval(i,'vk'))
            self.assertFalse(s.job(i)['approved'])
        self.pub.assert_not_called()

    def test_paid_input_not_retried_after_timeout(self):
        s,a=self.s,self.a
        s.put('auto',{**a.settings(s),'remote':True})
        s.put('ideas',[{'title':'Мой источник', 'source':'Исходный материал, который передаётся внешнему редактору.'}])
        key=a.catalog(s,a.settings(s),False)[0]['key']
        with patch.dict(os.environ,STUDIO_USE_AI='1',OPENAI_API_KEY='test-only'), patch.object(a.editor,'draft',side_effect=TimeoutError('unavailable')) as remote:
            with self.assertRaises(TimeoutError):a.prepare(s)
            remote.assert_called_once()
        self.assertIn(key,s.get('reservations'))
        a.action(s,'retry',{})
        self.assertNotIn(key,[x['key'] for x in a.catalog(s,a.settings(s),False)])
        self.assertFalse(s.jobs())

    def test_inbox_priority_and_duplicate_filter(self):
        s,a=self.s,self.a
        folder=self.root/'Inbox'
        folder.mkdir(exist_ok=True)
        p=folder/'Заметка.txt'
        p.write_text('Сначала прочитайте расшифровку. Потом сравните числа. Проверьте заголовки.',encoding='utf8')
        os.utime(p,(1700000000,1700000000))
        i=a.prepare(s)
        self.assertIn(p.name,s.job(i)['data']['reference'])
        self.assertNotIn(s.job(i)['sourceKey'],[x['key'] for x in a.catalog(s,a.settings(s),False)])

    def test_exactly_one_attempt_per_route(self):
        a,s=self.a,self.s
        i=self.ready()
        approval=self.approval(i,'youtube','vk')
        a.approve(s,approval)
        self.pub.assert_not_called()
        with self.assertRaises(ValueError):a.approve(s,approval)
        for slug in approval['targets']:
            a.send(s,i,slug)
            a.send(s,i,slug)
            self.assertEqual(s.job(i)['deliveries'][slug]['status'],'sent')
        self.assertEqual(self.pub.call_count,2)

    def test_unknown_and_recovery_do_not_replay(self):
        a,s=self.a,self.s
        i=self.ready()
        a.approve(s,self.approval(i,'vk','youtube'))
        self.pub.side_effect=TimeoutError('fixture')
        a.send(s,i,'vk')
        a.set_delivery(s,i,'youtube',status='sending')
        a.recover(s)
        for k in ('vk','youtube'):
            self.assertEqual(s.job(i)['deliveries'][k]['status'],'unknown')
            a.send(s,i,k)
            with self.assertRaises(ValueError):a.approve(s,self.approval(i,k))
        a.action(s,'resolve',dict(id=i,slug='vk',externalId='-225_100'))
        self.assertEqual(s.job(i)['deliveries']['vk']['id'],'-225_100')
        self.assertEqual(s.job(i)['deliveries']['vk']['status'],'verifying')
        a.verify_delivery(s,i,'vk')
        self.assertEqual(s.job(i)['deliveries']['vk']['status'],'sent')
        self.pub.assert_called_once()

    def test_social_receipts_require_public_confirmation(self):
        a,s=self.a,self.s
        i=self.ready()
        for k in a.NETWORKS.keys()-{'youtube'}:
            self.routes[k]=k+' · 123'
            self.pub.return_value={'id':'12','parts':['12','13']}
            self.social.side_effect=[TimeoutError(), 'private', {'visibility':'public','url':'https://t.me/demo/12'}]
            with patch('channels.preflight'):
                a.approve(s,self.approval(i,k))
                a.send(s,i,k)
            d=s.job(i)['deliveries'][k]
            self.social.assert_called_with(k,'12',parts=['12','13'],thread='Тред')
            self.assertEqual((d['status'],d['visibility']),('verifying','unknown'))
            self.assertEqual(d['parts'],['12','13'])
            a.recover(s)
            a.send(s,i,k)
            a.verify_delivery(s,i,k,force=True)
            self.assertEqual(s.job(i)['deliveries'][k]['visibility'],'private')
            with self.assertRaises(ValueError):a.approve(s,self.approval(i,k))
            a.verify_delivery(s,i,k,force=True)
            d=s.job(i)['deliveries'][k]
            self.assertEqual((d['status'],d['visibility'],d['url']),('sent','public','https://t.me/demo/12'))
            self.assertTrue(d['verifiedAt'])
        self.assertEqual(self.pub.call_count,len(a.NETWORKS)-1)

    def test_legacy_threads_route_is_bound_to_same_account_and_export_unchanged(self):
        a,s=self.a,self.s
        i=self.ready()
        a.set_delivery(s,i,'threads',status='sent',id='12',label='Threads · 123 · цепочка')
        a.set_delivery(s,i,'export',status='sent',id='17',label='Папка')
        a.recover(s)
        self.assertEqual(s.job(i)['deliveries']['export']['status'],'sent')
        self.routes['threads']='Threads · 456 · вопрос и ответ'
        a.verify_delivery(s,i,'threads')
        self.social.assert_not_called()
        self.routes['threads']='Threads · 123 · вопрос и ответ'
        a.verify_delivery(s,i,'threads',force=True)
        self.social.assert_called_once_with('threads','12',parts=None,thread='Тред')
        self.assertEqual(s.job(i)['deliveries']['threads']['status'],'sent')
        self.pub.assert_not_called()

    def test_social_unverified_ends_without_replay_and_can_be_rechecked(self):
        a,s=self.a,self.s
        i=self.ready()
        a.approve(s,self.approval(i,'vk'))
        self.social.return_value={'visibility':'private'}
        a.send(s,i,'vk')
        for _ in a.YT_DELAYS:a.verify_delivery(s,i,'vk',force=True)
        self.assertEqual(s.job(i)['deliveries']['vk']['status'],'not_public')
        self.social.return_value='public'
        a.refresh(s)
        self.assertEqual(s.job(i)['deliveries']['vk']['status'],'sent')
        self.pub.assert_called_once()

    def test_youtube_verification_survives_restart_without_reupload(self):
        a,s=self.a,self.s
        i=self.ready()
        a.approve(s,self.approval(i,'youtube'))
        self.visible.side_effect=['processing',TimeoutError(), 'public']
        a.send(s,i,'youtube')
        def delivery():return s.job(i)['deliveries']['youtube']
        self.assertEqual(delivery()['status'],'verifying')
        self.assertEqual(delivery()['id'],'fixture-123')
        self.assertNotIn('verifiedAt',delivery())
        a.recover(s)
        a.verify_youtube(s,i)
        self.assertEqual(self.visible.call_count,1)
        a.action(s,'settings',dict(a.settings(s),enabled=False))
        for expected in ['unknown','public']:
            a.set_delivery(s,i,'youtube',nextCheckAt=0)
            a.verify_youtube(s,i)
            self.assertEqual(delivery()['visibility'],expected)
            a.send(s,i,'youtube')
        self.assertEqual(delivery()['status'],'sent')
        self.assertTrue(delivery()['verifiedAt'])
        self.pub.assert_called_once()

    def test_youtube_nonpublic_does_not_report_success(self):
        a,s=self.a,self.s
        for visibility in ('private','unlisted','failed','unknown','processing'):
            i=self.ready()
            self.visible.return_value=visibility
            a.approve(s,self.approval(i,'youtube'))
            a.send(s,i,'youtube')
            for _ in a.YT_DELAYS:a.verify_youtube(s,i,force=True)
            d=s.job(i)['deliveries']['youtube']
            self.assertEqual((d['status'],d['visibility']),('not_public',visibility))
            self.assertNotIn('verifiedAt',d)
            with self.assertRaises(ValueError):a.approve(s,self.approval(i,'youtube'))
            a.send(s,i,'youtube')
        self.assertEqual(self.pub.call_count,5)
        self.visible.return_value='public'
        a.refresh(s)
        for j in s.jobs():self.assertEqual(j['deliveries']['youtube']['status'],'sent')
        self.assertEqual(self.pub.call_count,5)

    def test_youtube_legacy_label_survives_privacy_change_not_channel_change(self):
        a,s=self.a,self.s
        i=self.ready()
        old=self.routes['youtube'].replace('public','private')
        a.set_delivery(s,i,'youtube',status='sent',id='fixture-123',label=old)
        a.recover(s)
        self.assertEqual(s.job(i)['deliveries']['youtube']['status'],'verifying')
        self.routes['youtube']=old.replace('xxx','yyy')
        a.verify_youtube(s,i)
        self.visible.assert_not_called()
        self.routes['youtube']=old.replace('private','public')
        a.verify_youtube(s,i,force=True)
        m=s.job(i)['deliveries']['youtube']
        self.assertEqual((m['status'],m['label']),('sent',old))
        a.refresh(s)
        self.stats.assert_called_once_with('youtube','fixture-123')
        self.pub.assert_not_called()

    def test_youtube_resolve_requires_independent_check(self):
        a,s=self.a,self.s
        i=self.ready()
        a.approve(s,self.approval(i,'youtube'))
        a.set_delivery(s,i,'youtube',status='unknown')
        with self.assertRaises(ValueError):a.action(s,'resolve',dict(id=i,slug='youtube',externalId='invalid'))
        a.action(s,'resolve',dict(id=i,slug='youtube',externalId='fixture-123'))
        self.assertEqual(s.job(i)['deliveries']['youtube']['status'],'verifying')
        a.verify_youtube(s,i)
        self.visible.assert_called_once_with('fixture-123')
        self.assertEqual(s.job(i)['deliveries']['youtube']['status'],'sent')
        self.pub.assert_not_called()

    def test_metrics_to_plan_and_sparse_data(self):
        a,s=self.a,self.s
        x=self.ready('Проверка субтитров')
        y=self.ready('Ошибки распознавания')
        for i in (x,y):
            a.approve(s,self.approval(i,'vk'))
            a.send(s,i,'vk')
        candidates=[{'title':'Разбор субтитров'}, {'title':'Проверка распознавания речи'}]
        self.stats.side_effect=[{'views':499,'shares':200},{'views':900,'shares':18}]
        a.refresh(s)
        self.assertEqual(a.rank(s,candidates,'ai'),candidates)
        self.stats.side_effect=[{'views':800,'shares':100},{'views':900,'shares':18}]
        a.refresh(s)
        self.assertEqual(a.rank(s,candidates,'ai')[0],candidates[1])
        self.assertEqual(len(s.get('metrics:'+x)),2)
        self.assertNotIn('leads',s.get('metrics:'+y)[0])
        self.assertEqual(s.job(y)['deliveries']['vk']['metrics']['views'],800)

if __name__=='__main__':main()

