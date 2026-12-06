"""Offline tests for the presenter contract. No credentials or network needed."""
import os
import tempfile
from pathlib import Path
from unittest import TestCase,main
from unittest.mock import patch
import presenter as p

FAKE={'STUDIO_USE_HEYGEN':'1','HEYGEN_CONSENT':'1','HEYGEN_AVATAR_ID':'my-avatar',
      'HEYGEN_VOICE_ID':'my-voice','HEYGEN_API_KEY':'mock'}
DATA={'presenter':'avatar','scenes':[{'text':'Тестовое видео.'}]}
SRT='1\n00:00:00,000 --> 00:00:01,000\nТестовое видео.\n\n'

class PresenterTests(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.f=Path(tmp.name)
        for name in ('film.mp4','captions.srt'):(self.f/name).write_bytes(b'old')
        self.env=patch.dict(os.environ,FAKE)
        self.env.start();self.addCleanup(self.env.stop)

    def test_consent(self):
        for k in FAKE:
            with patch.dict(os.environ,{k:''}),patch.object(p,'_api') as call:
                self.assertFalse(p.configured())
                with self.assertRaises(ValueError):p.replace(self.f,DATA,lambda s:None)
                call.assert_not_called()
        self.assertEqual((self.f/'film.mp4').read_bytes(),b'old')

    def test_no_redirects_or_private_urls(self):
        with patch.object(p.http.client,'HTTPSConnection') as conn:
            for url in ('http://resource2.heygen.ai/test','https://127.0.0.1/a',
                        'https://x@resource2.heygen.ai/file','https://resource2.heygen.ai.example.org/','file://x'):
                with self.assertRaises(ValueError):p._download(url,self.f/'file',100)
            conn.assert_not_called()
            conn.return_value.getresponse.return_value.status=307
            with self.assertRaises(ValueError):p._download('https://resource2.heygen.ai/x',self.f/'file',1)
            conn.return_value.request.assert_called_once_with('GET','/x')

    def test_no_double_charge_on_timeout(self):
        with patch.object(p,'_api',side_effect=ValueError('timeout')) as api:
            for _ in range(2):
                with self.assertRaises(ValueError):p.replace(self.f,DATA,lambda s:None)
            self.assertEqual(api.call_count,1)
        self.assertEqual((self.f/'captions.srt').read_bytes(),b'old')

    def test_original_and_rollback(self):
        src=self.f/'input.mp4';src.write_bytes(b'source')
        def edit(src,work,*args):
            (work/'film.mp4').write_bytes(b'video')
            (work/'captions.srt').write_text(SRT,'utf8')
            return dict(seconds=1,cuts=0)
        real=Path.replace
        def fail(src,dest):
            if src.name=='film.mp4':raise PermissionError()
            return real(src,dest)
        with patch.object(p.runtime,'asr',True),patch.object(p.clip,'edit',side_effect=edit),patch.object(p,'_api') as api:
            with patch.object(Path,'replace',fail),self.assertRaises(PermissionError):
                p.replace(self.f,{'presenter':'original'},lambda s:None,src)
            self.assertEqual((self.f/'captions.srt').read_bytes(),b'old')
            self.assertEqual(p.replace(self.f,{'presenter':'original'},lambda s:None,src)['voice'],'original')
            api.assert_not_called()
            self.assertEqual((self.f/'film.mp4').read_bytes(),b'video')

    def test_avatar_download_and_resume(self):
        def download(url,dest,limit):
            if dest.suffix=='.srt':dest.write_text(SRT,'utf8')
            else:dest.write_bytes(b'raw')
        def ff(args,cwd):
            (cwd/'film.mp4').write_bytes(b'new')
            return {'frame':30},''
        done={'status':'completed','video_url':'mock-mp4','subtitle_url':'mock-srt'}
        with patch.object(p,'_api',side_effect=[{'video_id':'v_a'},done,done]) as api, \
             patch.object(p,'_download',side_effect=download),patch.object(p.clip,'_ff',side_effect=ff):
            for _ in range(2):
                self.assertEqual(p.replace(self.f,DATA,lambda s:None)['seconds'],1)
            self.assertEqual([c.args[0] for c in api.call_args_list],['','/v_a','/v_a'])
            self.assertEqual(api.call_args_list[0].args[1]['voice_id'],'my-voice')
            self.assertEqual((self.f/'captions.srt').read_text('utf8'),SRT)
            self.assertEqual((self.f/'film.mp4').read_bytes(),b'new')

if __name__=='__main__':main()
