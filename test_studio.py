"""Local regression suite. Run from Studio with python -B -m unittest test_studio."""
import http.client
import io
import json
import math
import os
from pathlib import Path
import queue
import tempfile
import threading
import unittest
from array import array
from unittest.mock import patch
import zipfile


class StudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        env = patch.dict(os.environ, {
            'STUDIO_DATA': temp.name, 'STUDIO_USE_AI': '0',
            'OPENAI_API_KEY': '', 'YOUTUBE_API_KEY': '',
            'TELEGRAM_BOT_TOKEN': '', 'TELEGRAM_CHAT_ID': '',
        })
        env.start()
        cls.addClassCleanup(env.stop)
        import studio
        cls.app = studio
        cls.base = Path(temp.name).resolve()
        cls.server = studio.ThreadingHTTPServer(('127.0.0.1', 0), studio.Handler)
        cls.addClassCleanup(cls.server.server_close)
        thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        root = self.base / self._testMethodName
        root.mkdir()
        change = patch.multiple(self.app, STORE=root, DB=root/'studio.sqlite3', Q=queue.Queue())
        change.start()
        self.addCleanup(change.stop)
        self.app.init()
        self.draft = dict(title='Проверка Ё', post='Итог', thread='Три шага',
                          theme='paper', voice='silent',
                          scenes=[dict(headline='Вопрос', text=s)
                                  for s in ('Сколько?', 'Два плюс два.', 'Четыре!')])

    def call(self, path, data=None, **headers):
        c = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        try:
            body = data if data is None or isinstance(data,bytes) else json.dumps(data).encode()
            c.request('GET' if body is None else 'POST', path, body, headers)
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    def post(self, name, data):
        status, raw = self.call('/api/'+name, data, **{'X-Studio': '1'})
        return status, json.loads(raw)

    def test_guards(self):
        self.assertEqual(self.call('/api/idea', {})[0], 403)
        for h in ({'Origin':'https://invalid.example'}, {'Host':'invalid.example'}):
            self.assertEqual(self.call('/api/state', **h)[0], 403)
        for key in ['../studio.py', '..%2Fstudio.py', 'A'*32, r'..\data', '0'*32]:
            self.assertIn(self.call('/files/'+key+'/kit.zip')[0], [400, 404])
            self.assertEqual(self.post('approve', {'id':key})[0], 400)
        self.assertEqual(self.call('/files/'+'1'*32+'/../studio.py')[0],404)
        self.assertEqual(self.call('/api/state')[0], 200)

    def test_consent(self):
        with patch.dict(os.environ, STUDIO_USE_AI='1', OPENAI_API_KEY='mock'), \
             patch.object(self.app.editor, 'draft', return_value=self.draft) as render:
            for flag in (False, 'true', 1, None):
                data = {'source':'Тема'}
                if flag is not None:
                    data['confirm_ai'] = flag
                self.assertEqual(self.post('draft', data)[0], 400)
            render.assert_not_called()
            self.assertEqual(self.post('draft', {'source':'Тема', 'confirm_ai':True})[0], 200)
            render.assert_called_once()

    def test_limits_and_recovery(self):
        for override in [dict(title=' '), dict(voice='other'), dict(theme='unknown'),
                         dict(scenes=self.draft['scenes'][:2]),dict(scenes=self.draft['scenes']*4),
                         dict(reference='x'*501),dict(title='x'*91),dict(post='a\x00b')]:
            self.assertEqual(self.post('render', {**self.draft, **override})[0],400)
        self.assertFalse(self.app.jobs())
        ids = [self.post('render',self.draft)[1]['id'] for _ in range(10)]
        self.assertEqual(len(set(ids)),10)
        self.assertEqual(self.post('render',self.draft)[0],400)
        self.assertEqual(self.post('approve',{'id':ids[0]})[0],400)
        self.assertEqual([self.app.Q.get_nowait() for _ in ids],ids)
        self.app.init()
        self.assertTrue(all(j['status']=='error' for j in self.app.jobs()))

    def test_neural_voice_failure_leaves_no_silent_mix(self):
        from render import audio, speech

        with patch.object(speech, 'narrate', side_effect=ValueError('Нейроголос недоступен')):
            with self.assertRaisesRegex(ValueError, 'Нейроголос недоступен'):
                audio(self.app.STORE, ['Тест диктора.'], 'female', lambda _: None)
        self.assertFalse((self.app.STORE/'mix.wav').exists())

    def test_intro_role_round_trips_only_in_the_first_scene(self):
        scenes = self.draft['scenes']
        scenes[0]['role'] = 'intro'
        self.assertEqual(self.app.draftdata(self.draft)['scenes'][0]['role'], 'intro')
        scenes[1]['role'] = scenes[0].pop('role')
        with self.assertRaisesRegex(ValueError, 'первой сценой'):
            self.app.draftdata(self.draft)

    def test_compound_amount_stays_in_one_caption(self):
        from render import cues

        examples = (
            ('Две маленькие дают триста девяносто два пи.', 'триста девяносто два'),
            ('Чтобы сверить чек, посчитайте шестьдесят четыре процента от исходной цены.', 'шестьдесят четыре процента'),
            ('От прежней суммы не хватает ещё шести тысяч рублей.', 'шести тысяч рублей'),
        )
        for text, amount in examples:
            captions = [phrase for _, phrase in cues(text,180)]
            self.assertTrue(any(amount in phrase for phrase in captions), captions)
            self.assertEqual(' '.join(captions), text)

    def test_recording_creates_unapproved_revision_and_archives_original(self):
        import recorded_voice

        old=self.app.enqueue(self.draft)
        self.assertEqual(self.app.Q.get_nowait(),old)
        self.app.build(old)
        self.app.Q.task_done()
        url='/api/recording/'+old
        payload=b'fixture bytes'
        self.assertEqual(self.call(url,payload)[0],403)
        with patch.object(self.app,'asr',True):
            status,raw=self.call(url,payload,**{'X-Studio':'1'})
            self.assertEqual(status,200)
            new=json.loads(raw)['id']
            self.assertEqual(self.call(url,payload,**{'X-Studio':'1'})[0],400)
        self.assertEqual(self.post('approve',{'id':old})[0],400)
        self.assertEqual(self.app.Q.get_nowait(),new)
        tone=array('h',(round(3200*math.sin(2*math.pi*440*i/24000)) for i in range(800*25))).tobytes()
        clips=[tone]*3
        cues=[[(25,s['text'])] for s in self.draft['scenes']]
        with patch.object(recorded_voice,'prepare',return_value=(clips,cues)) as prepare:
            self.app.build(new)
        self.app.Q.task_done()
        self.assertEqual(prepare.call_args.args[0].read_bytes(),payload)
        revised=self.app.job(new)
        self.assertEqual(revised['actual_voice'],'recorded')
        self.assertFalse(revised['approved'])
        self.assertEqual(self.app.job(old)['supersededBy'],new)
        self.assertEqual(self.post('approve',{'id':old})[0],400)

    def test_render_approve_and_export(self):
        visual = {'kind':'equation','items':['2 + 2 = 4'], 'caption':'Результат'}
        self.draft['scenes'][1]['visual'] = visual
        bad_scene = {**self.draft['scenes'][1], 'visual':{**visual, 'items':['x'*46]}}
        self.assertEqual(self.post('render', {**self.draft, 'scenes':[self.draft['scenes'][0],bad_scene,self.draft['scenes'][2]]})[0], 400)
        status, data = self.post('render', self.draft)
        self.assertEqual(status,200)
        i = data['id']
        self.assertEqual(self.app.Q.get_nowait(),i)
        self.assertEqual(self.app.job(i)['status'],'queued')
        self.app.build(i)
        self.app.Q.task_done()
        self.assertEqual(self.app.job(i)['status'],'ready')
        path = '/files/'+i+'/'
        self.assertEqual(self.call(path+'cover.jpg')[0],200)
        self.assertEqual(self.call(path+'kit.zip')[0],403)
        self.assertEqual(self.call(path+'social.zip')[0],403)
        status, first = self.call(path+'film.mp4', Range='bytes=0-12')
        self.assertEqual((status,len(first)),(206,13))
        self.assertEqual(self.call(path+'film.mp4', Range='bytes=15-12')[0],416)
        self.assertEqual(self.post('approve',{'id':i})[0],200)
        status, raw = self.call(path+'kit.zip')
        self.assertEqual(status,200)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(json.loads(z.read('scenario.json'))['scenes'], self.draft['scenes'])
            self.assertTrue(z.read('captions.srt'))
            self.assertEqual(z.read('film.mp4')[:13],first)
            self.assertEqual(sum(n.endswith('.png') for n in z.namelist()),5)
        status, manual_zip = self.call(path+'social.zip')
        self.assertEqual(status, 200)
        with zipfile.ZipFile(io.BytesIO(manual_zip)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read('film.mp4')[:13], first)
            self.assertIn('vk-clips.txt', archive.namelist())
            self.assertIn('tiktok.txt', archive.namelist())
        metrics = dict(id=i, platform='VK', views=10, shares=1, leads=0, retention=90.5)
        for invalid in [dict(retention=101),dict(views=-1),dict(leads=True),dict(shares=1.5)]:
            self.assertEqual(self.post('metrics',{**metrics,**invalid})[0],400)
        self.assertEqual(self.post('metrics', metrics)[0],200)
        self.assertEqual(len(json.loads(self.call('/api/history/'+i)[1])),1)
        with patch.object(self.app,'telegram',return_value=True), \
             patch.object(self.app,'send_video',return_value=123) as send:
            self.assertEqual(self.post('publish',dict(id=i))[0],400)
            send.assert_not_called()
            self.assertEqual(self.post('publish',dict(id=i,confirm=True))[0],400)
            self.assertEqual(self.post('publish',dict(id=i,confirm=True))[0],400)
            send.assert_not_called()
        (self.app.STORE/i/'kit.zip').write_bytes(b'changed')
        self.assertEqual(self.call(path+'kit.zip')[0],400)
        self.assertEqual(self.call(path+'social.zip')[0],400)
        self.assertEqual(self.post('approve',{'id':i})[0],400)


if __name__ == '__main__':
    unittest.main()
