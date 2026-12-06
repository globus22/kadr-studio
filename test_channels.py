"""Local-only transport fixtures. No outbound requests or real credentials."""
import os, tempfile, unittest, json, sys
from pathlib import Path
from urllib.parse import parse_qs
from unittest.mock import patch
import runtime  # load the bundled Pillow path
import channels as ch

class ChannelTests(unittest.TestCase):
    def setUp(self):
        cfg=dict(TELEGRAM_BOT_TOKEN='123:SECRET',TELEGRAM_CHAT_ID='@example',
                 INSTAGRAM_ACCESS_TOKEN='SECRET',INSTAGRAM_USER_ID='12',
                 THREADS_USER_ID='89',THREADS_ACCESS_TOKEN='SECRET',
                 YOUTUBE_CHANNEL_ID='UC'+'a'*22,YOUTUBE_ACCESS_TOKEN='SECRET',
                 VK_GROUP_ID='44',VK_ACCESS_TOKEN='SECRET',KADR_S3_BUCKET='example-kadr',
                 KADR_S3_REGION='us-east-1',KADR_S3_SECRET_ACCESS_KEY='SECRET',KADR_S3_ACCESS_KEY_ID='TEST')
        self.enterContext(patch.dict(os.environ,cfg,clear=True))
        self.enterContext(patch.object(ch.time,'sleep'))
        self.enterContext(patch('http.client.HTTPSConnection',side_effect=AssertionError('No network')))
        self.http=self.enterContext(patch.object(ch,'_http'))
        self.f=Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.f/'film.mp4').write_bytes(b'fake')
        from PIL import Image
        for i in range(1,6):Image.new('RGB',(10,10),'white').save(self.f/f'{i:02}.png')
        self.d=dict(title='Тема',post='Пост',thread='Какая пицца больше?\n\nОдна на 40 см.')

    def test_labels(self):
        self.assertEqual(len(ch.configured()),8)
        self.assertNotIn('SECRET',str(ch.configured()))
        self.assertIn('private',ch.configured()['youtube'])
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(ch.configured(),{})
            with self.assertRaises(ValueError):ch.publish('vk',self.f,self.d)
        with self.assertRaises(ValueError):ch.publish('threads',self.f,dict(self.d,thread='д'*501))
        self.http.assert_not_called()

    def test_telegram(self):
        self.http.side_effect=[{'result':{'message_id':1}},{'result':[{'message_id':2}]}]
        with patch.object(ch.integrations,'send_video',return_value=4):
            self.assertEqual(ch.publish('telegram',self.f,self.d)['url'],'https://t.me/example/4')
        self.assertEqual(ch.publish('telegram_post',self.f,self.d)['id'],'1')
        self.assertEqual(ch.publish('telegram_cards',self.f,self.d)['id'],'2')
        self.assertEqual(self.http.call_args.args[3].count(b'image/png'),5)
        self.assertEqual(ch.metrics('telegram','1'),{})

    def test_vk(self):
        self.http.side_effect=[{'response':dict(owner_id=-44,video_id=7,upload_url='https://upload.vk.com/a?v=2')},
                                {'video_id':7},{'response':{'post_id':56}},
                                {'response':{'items':[{'views':{'count':20},'reposts':{'count':4}}]}}]
        k=ch.publish('vk',self.f,self.d)['id']
        self.assertEqual(k,'-44_56')
        self.assertEqual(ch.metrics('vk',k),dict(views=20,shares=4))
        self.assertEqual(ch.metrics('vk','-55_56'),{})

    def test_threads(self):
        self.http.side_effect=[dict(id=x) for x in ('1','2','3','4')]
        self.assertEqual(ch.publish('threads',self.f,self.d)['id'],'2')
        self.assertEqual(self.http.call_count,4)
        params=[parse_qs(call.args[3].decode('ascii')) for call in self.http.call_args_list]
        self.assertEqual(params,[
            {'media_type':['TEXT'],'text':['Какая пицца больше?']},
            {'creation_id':['1']},
            {'media_type':['TEXT'],'text':['Одна на 40 см.'],'reply_to_id':['2']},
            {'creation_id':['3']},
        ])
        self.http.side_effect=[{'data':[dict(name='views',values=[{'value':17}])]},RuntimeError()]
        self.assertEqual(ch.metrics('threads','2'),dict(views=17))

    def test_threads_requires_exactly_one_direct_answer(self):
        for invalid in ('Вопрос?', 'Формула.\n\nОтвет.', 'Вопрос?\n\nОтвет.\n\nЕщё.', '1/2 Вопрос?\n\n2/2 Ответ.', 'Вопрос?\n\n'+'а'*501):
            with self.subTest(invalid=invalid[:45]), self.assertRaises(ValueError):
                ch.publish('threads',self.f,dict(self.d,thread=invalid))
        self.http.assert_not_called()

    def test_youtube(self):
        own=os.environ['YOUTUBE_CHANNEL_ID']
        self.http.side_effect=[{'items':[dict(id=own)]},{'Location':'https://www.googleapis.com/upload/a?session=t'},
                                {'id':'abc_56789-1'},{'items':[dict(snippet=dict(channelId=own),statistics=dict(viewCount='52'))]}]
        k=ch.publish('youtube',self.f,self.d)['id']
        self.assertEqual(ch.metrics('youtube',k),dict(views=52))
        self.assertEqual(json.loads(self.http.call_args_list[1].args[3])['status']['privacyStatus'],'private')
        self.http.side_effect=[{'items':[dict(id='wrong')]}]
        with self.assertRaises(RuntimeError):ch.publish('youtube',self.f,self.d)

    def test_youtube_visibility_checks_owner_and_anonymous_oembed(self):
        vid = 'abc_56789-1'
        item = dict(id=vid, snippet=dict(channelId=os.environ['YOUTUBE_CHANNEL_ID']),
                    status=dict(uploadStatus='processed', privacyStatus='public'))
        embed = dict(type='video', provider_name='YouTube',
                     html=f'<iframe src="https://www.youtube.com/embed/{vid}?feature=oembed"></iframe>')
        self.http.side_effect = [dict(items=[item]), embed]
        self.assertEqual(ch.youtube_visibility(vid), 'public')
        owner, guest = self.http.call_args_list
        self.assertEqual(owner.args[0], 'www.googleapis.com')
        self.assertEqual(owner.kwargs['headers']['Authorization'], 'Bearer SECRET')
        self.assertEqual(parse_qs(owner.args[1].split('?')[1])['id'], [vid])
        self.assertEqual(guest.args[0], 'www.youtube.com')
        self.assertTrue(guest.args[1].startswith('/oembed?'))
        self.assertEqual(parse_qs(guest.args[1].split('?')[1])['url'],
                         ['https://www.youtube.com/watch?v=' + vid])
        self.assertEqual(len(guest.args), 2)
        self.assertEqual(guest.kwargs, {})
        for unavailable in (TimeoutError('SECRET'), {}, dict(embed, html=embed['html'].replace(vid, vid+'x'))):
            with self.subTest(unavailable=type(unavailable)):
                self.http.side_effect = [dict(items=[item]), unavailable]
                self.assertEqual(ch.youtube_visibility(vid), 'unknown')

    def test_youtube_visibility_guards(self):
        vid = 'abc_56789-1'
        for bad in (None, '', vid+'?', 'bad&param=x'):
            self.assertEqual(ch.youtube_visibility(bad), 'unknown')
        self.http.assert_not_called()
        own = os.environ['YOUTUBE_CHANNEL_ID']
        item = dict(id=vid, snippet=dict(channelId=own))
        public = dict(uploadStatus='processed', privacyStatus='public')
        for changes, expected in [
                ({'privacyStatus': 'private'}, 'private'),
                ({'privacyStatus': 'unlisted'}, 'unlisted'),
                ({'privacyStatus': 'other'}, 'unknown'),
                ({'uploadStatus': 'uploaded'}, 'processing'),
                ({'uploadStatus': 'rejected'}, 'failed'),
                ({'uploadStatus': 'failed'}, 'failed'),
                ({'uploadStatus': 'deleted'}, 'failed'),
                ({'uploadStatus': 'other'}, 'unknown'),
                ({'publishAt': '2099-02-01T00:00:00Z'}, 'unknown')]:
            with self.subTest(changes=changes):
                self.http.reset_mock()
                self.http.return_value = dict(items=[dict(item, status={**public, **changes})])
                self.assertEqual(ch.youtube_visibility(vid), expected)
                self.http.assert_called_once()
        for response in (dict(items=[]), dict(items=[dict(item, id='wrong', status=public)]),
                         dict(items=[dict(item, snippet=dict(channelId='UC'+'b'*22), status=public)]),
                         TimeoutError('SECRET')):
            self.http.reset_mock()
            self.http.side_effect = [response]
            self.assertEqual(ch.youtube_visibility(vid), 'unknown')
            self.http.assert_called_once()

    def test_youtube_analytics(self):
        own=os.environ['YOUTUBE_CHANNEL_ID']
        item=dict(snippet=dict(channelId=own,publishedAt='2026-09-01T02:01:02Z'),statistics=dict(viewCount=300))
        self.http.side_effect=[dict(items=[item]),dict(rows=[[15,63.2]]),dict(items=[item]),dict(rows=[])]
        with patch.dict(os.environ,{'YOUTUBE_ANALYTICS':'1'}):
            self.assertEqual(ch.metrics('youtube','abc_56789-1'),dict(views=300,shares=15,retention=63.2))
            self.assertEqual(ch.metrics('youtube','abc_56789-1'),dict(views=300))

    def test_instagram(self):
        self.http.side_effect=[{'id':'12'},{'success':True},{'status_code':'IN_PROGRESS'},{'status_code':'FINISHED'},{'id':'34'}]
        self.assertEqual(ch.publish('instagram',self.f,self.d)['id'],'34')
        self.assertEqual(self.http.call_args_list[1].args[0],'rupload.facebook.com')
        calls=[]
        def fake(host,path,verb='GET',*a,**kw):
            if host.endswith('amazonaws.com'):
                calls.append(verb)
                self.assertIn('X-Amz-Expires=900',path)
                return {}
            if verb=='GET':return {'status_code':'FINISHED'}
            return {'id':str(self.http.call_count)}
        self.http.side_effect=fake
        self.assertTrue(ch.publish('instagram_cards',self.f,self.d)['id'])
        self.assertEqual(calls,['PUT']*5+['DELETE']*5)

    def test_no_redirect_no_retry_no_secret(self):
        self.http.side_effect=[{'response':dict(owner_id=-44,video_id=7,upload_url='https://vk.com.evil.invalid/x')}]
        with self.assertRaises(RuntimeError):ch.publish('vk',self.f,self.d)
        self.assertEqual(self.http.call_count,1)
        self.http.side_effect=TimeoutError('SECRET')
        with self.assertRaises(RuntimeError) as ex:ch.publish('telegram_post',self.f,self.d)
        self.assertNotIn('SECRET',str(ex.exception))
        self.assertIsNone(ex.exception.__context__)
        self.assertEqual(self.http.call_count,2)

    def test_instagram_verifies_reel_owner_and_public_metadata(self):
        url='https://www.instagram.com/reel/ABC/'
        post=dict(id='101',owner={'id':'12'},media_type='VIDEO',media_product_type='REELS',
                  username='example.news',permalink=url)
        guest={'og:url':'https://www.instagram.com/example.news/reel/ABC/',
               'og:title':'@example.news on Instagram: "Test"','og:image':'https://example.org/post.jpg'}
        self.http.return_value=post
        with patch.object(ch,'_meta_tags',return_value=guest) as tags:
            self.assertEqual(ch._instagram_visibility('instagram','101'),dict(visibility='public',url=url))
            tags.assert_called_once_with('www.instagram.com','/reel/ABC/')
            for change in ({'owner':{'id':'13'}},{'id':'999'},{'media_type':'IMAGE'},
                           {'media_product_type':'STORY'},{'permalink':'https://example.org/reel/ABC/'}):
                self.http.return_value={**post,**change}
                self.assertEqual(ch._instagram_visibility('instagram','101'),'unknown')
            self.http.return_value=post
            for change in ({'og:url':url.replace('ABC','ABCD')},{'og:title':'@example.news2 on Instagram'},{}):
                tags.return_value={**guest,**change} if change else {}
                self.assertEqual(ch._instagram_visibility('instagram','101'),'unknown')
            tags.return_value=guest
            self.http.return_value={**post,'media_type':'CAROUSEL_ALBUM','media_product_type':'FEED'}
            self.assertEqual(ch._instagram_visibility('instagram_cards','101')['visibility'],'public')

    def test_threads_public_reply_required_and_historical_chain(self):
        def post(n):
            return dict(id=str(n),owner={'id':'89'},username='example.news',media_type='TEXT_POST',
                        permalink=f'https://www.threads.com/@example.news/post/code{n}',text=f'Text {n}',
                        root_post={'id':'1'},replied_to={'id':str(n-1)})
        def guest(host,path):
            return {'og:url':'https://www.threads.com'+path,'og:title':'Example (@example.news)',
                    'og:description':'Text'}
        thread='Text 1\n\nText 2'
        with patch.object(ch,'_meta_tags',side_effect=guest) as tags:
            self.http.side_effect=[post(1),post(2)]
            self.assertEqual(ch._threads_visibility('1',['1','2'],thread)['visibility'],'public')
            self.assertEqual(tags.call_count,2)
            self.http.side_effect=[post(1),post(2)]
            tags.side_effect=[guest('', '/@example.news/post/code1'),{}]
            self.assertEqual(ch._threads_visibility('1',['1','2'],thread),'unknown')
            tags.side_effect=guest
            self.http.side_effect=[post(1),dict(post(2),owner={'id':'999'})]
            self.assertEqual(ch._threads_visibility('1',['1','2'],thread),'unknown')
            full=thread+'\n\nText 3\n\nText 4'
            self.http.side_effect=[post(1),dict(data=[post(4),post(2),post(3)])]
            self.assertEqual(ch._threads_visibility('1',None,full)['visibility'],'public')
            self.http.side_effect=[post(1),dict(data=[post(2),post(4)])]
            self.assertEqual(ch._threads_visibility('1',None,full),'unknown')
            self.http.side_effect=[post(1),dict(data=[dict(post(2),username='another')])]
            self.assertEqual(ch._threads_visibility('1',None,thread),'unknown')

    def test_anonymous_meta_request_does_not_forward_secrets(self):
        from unittest.mock import MagicMock
        conn=MagicMock()
        response=conn.getresponse.return_value
        response.status=200
        response.read.return_value=b'<meta content="A &amp; B" property="og:title"></head>'
        with patch.object(ch.http.client,'HTTPSConnection',return_value=conn):
            self.assertEqual(ch._meta_tags('www.instagram.com','/reel/ABC/'),{'og:title':'A & B'})
            conn.request.assert_called_once_with('GET','/reel/ABC/',headers={'Accept':'text/html','User-Agent':'KadrStudio/1.0'})
            response.status=302
            self.assertEqual(ch._meta_tags('www.instagram.com','/reel/ABC/'),{})


    def test_telegram_guest_and_identity(self):
        info=dict(type='channel',id=-100,username='example')
        self.http.return_value={'result':info}
        with patch.object(ch,'_guest_html') as guest:
            guest.return_value='<div data-post="example/9"><video src="https://cdn.example/v"></video></div>'
            self.assertEqual(ch.social_visibility('telegram','9')['url'],'https://t.me/example/9')
            self.assertEqual(ch.social_visibility('telegram','8'),'unknown')
            self.assertEqual(ch.social_visibility('telegram_post','9'),'unknown')
            guest.return_value='<div data-post="example/9"><div class="tgme_widget_message_text"></div></div>'
            self.assertEqual(ch.social_visibility('telegram','9'),'unknown')
            self.assertEqual(ch.social_visibility('telegram_post','9')['visibility'],'public')
            info['username']='wrong'
            self.assertEqual(ch.social_visibility('telegram_post','9'),'unknown')
            with patch.dict(os.environ,TELEGRAM_CHAT_ID='-100'):
                info.pop('username')
                self.assertEqual(ch.social_visibility('telegram','9'),'private')
                info['username']='example'
                guest.side_effect=TimeoutError('SECRET')
                self.assertEqual(ch.social_visibility('telegram','9'),'unknown')
        self.assertTrue(all(x.args[1].endswith('/getChat') for x in self.http.call_args_list))

    def test_telegram_whole_album(self):
        self.http.return_value={'result':dict(type='channel',id=-100,username='example')}
        ids=list('12345')
        def widget(host,path):
            key=path.split('?')[0][1:]
            return f'<div data-post="{key}"><a class="tgme_widget_message_photo_wrap"></a></div>'
        with patch.object(ch,'_guest_html',side_effect=widget) as guest:
            self.assertEqual(ch.social_visibility('telegram_cards','1',parts=ids)['visibility'],'public')
            self.assertEqual(guest.call_count,5)
            self.assertEqual(ch.social_visibility('telegram_cards','1',parts=ids[:-1]),'unknown')

    def test_vk_open_wall_and_video(self):
        group=dict(id=44,is_closed=0)
        video=dict(id=7,owner_id=-44,privacy_view={'category':'all'})
        wall=dict(id=56,owner_id=-44,post_type='post',attachments=[dict(type='video',video=video)])
        def read(method,**kw):
            return {'groups.getById':{'groups':[group]},'wall.getById':{'items':[wall]},'video.get':{'items':[video]}}[method]
        with patch.object(ch,'_vk',side_effect=read),patch.object(ch,'_guest_html',return_value='wall-44_56 video-44_7') as guest:
            check=lambda:ch.social_visibility('vk','-44_56',parts=['-44_56','7'])
            self.assertEqual(check()['visibility'],'public')
            guest.return_value='login'
            self.assertEqual(check(),'unknown')
            video['is_private']=1
            self.assertEqual(check(),'private')
            video['processing']=1
            self.assertEqual(check(),'processing')
            group['is_closed']=1
            self.assertEqual(check(),'private')
            self.assertEqual(ch.social_visibility('vk','-43_56'),'unknown')

    def test_threads_reply_without_owner_still_requires_matching_parent_and_author(self):
        first=dict(id='1',username='example',owner={'id':'89'},text='Q?',media_type='TEXT_POST',permalink='one')
        reply=dict(id='2',username='example',root_post={'id':'1'},replied_to={'id':'1'},text='A',media_type='TEXT_POST',permalink='two')
        with patch.object(ch,'_meta_guest',return_value=True):
            for changes,ok in [({},True),({'replied_to':{'id':'9'}},False),({'username':'other'},False)]:
                self.http.side_effect=[first,{**reply,**changes}]
                result=ch.social_visibility('threads','1',parts=['1','2'],thread='Q?\n\nA')
                self.assertEqual(isinstance(result,dict) and result['visibility']=='public',ok)

if __name__=='__main__':unittest.main()

