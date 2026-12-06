import base64, hashlib, json, os, unittest,threading,http.client
from http.server import HTTPServer
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs,urlencode
import account_check as ac,find_channel,vk_auth
class Check(unittest.TestCase):
    def test_reconnect_keeps_visibility_only_for_same_channel(self):
        for mode in ('private','public','unlisted'):
            saved=dict(YOUTUBE_CHANNEL_ID='first',YOUTUBE_PRIVACY=mode)
            self.assertEqual(ac.youtube_reconnect_privacy(saved,'first'),mode)
            self.assertEqual(ac.youtube_reconnect_privacy(saved,'second'),'private')
        self.assertEqual(ac.youtube_reconnect_privacy({},'first'),'private')
    def test_threads_discovery_uses_only_bearer(self):
        with patch.object(ac,'request',return_value={'id':'51','username':'studio'}) as api:
            self.assertEqual(ac.discover('Threads','demo'),[('51','@studio')])
            api.assert_called_once_with('graph.threads.com','/v1.0/me?fields=id,username',bearer='demo')
            with self.assertRaises(ac.Guidance):
                ac.check('Threads',dict(THREADS_USER_ID='52',THREADS_ACCESS_TOKEN='demo'))

    def test_instagram_paging_never_follows_external_url(self):
        item={'id':'101','instagram_business_account':{'id':'99','username':'kadr'}}
        first={'data':[{'id':'76'},item],'paging':{'next':'https://example.invalid/steal','cursors':{'after':'A/B&key=1'}}}
        second={'data':[item,{'instagram_business_account':{'id':'21','username':'math'}}]}
        with patch.object(ac,'request',side_effect=[first,second]) as api:
            self.assertEqual(ac.discover('Instagram','demo'),[('99','@kadr'),('21','@math')])
            for call in api.call_args_list:
                host,path=call.args
                self.assertEqual(host,'graph.facebook.com')
                self.assertEqual(urlsplit(path).path,'/v23.0/me/accounts')
                self.assertNotIn('access_token',path)
                self.assertEqual(call.kwargs,{'bearer':'demo'})
            self.assertEqual(parse_qs(urlsplit(path).query)['after'],['A/B&key=1'])
        with patch.object(ac,'request',return_value=first) as api:
            with self.assertRaises(ac.Guidance):ac.discover('Instagram','demo')
            self.assertEqual(api.call_count,2)

    def test_instagram_page_token(self):
        with patch.object(ac,'request',side_effect=[ac.Guidance('test'),{'id':'23','instagram_business_account':{'id':'8','username':'studio'}}]) as api:
            self.assertEqual(ac.discover('Instagram','demo'),[('8','@studio')])
            self.assertEqual(urlsplit(api.call_args.args[1]).path,'/v23.0/me')
        with patch.object(ac,'request',return_value={'data':[{'id':'9'}]}):
            with self.assertRaises(ac.Guidance):ac.discover('Instagram','demo')

    def test_vk_managed_only(self):
        def groups(host,path,params):
            self.assertEqual((host,path),('api.vk.ru','/method/groups.get'))
            self.assertEqual((params['filter'],params['extended'],params['access_token']),('admin',1,'demo'))
            batch={0:[{'id':3,'name':'a','is_admin':1},{'id':4,'name':'b','is_admin':0}],
                   2:[{'id':5,'name':'c','is_admin':1},{'id':6,'name':'x','deactivated':'deleted'}]}
            return {'response':{'items':batch[params['offset']],'count':4}}
        with patch.object(ac,'request',groups):
            self.assertEqual(ac.discover('VK','demo'),[('3','a'),('5','c')])
        for val in [0,'0',False,None]:
            with patch.object(ac,'request',side_effect=[{'response':{'groups':[{'id':3,'is_admin':val}]}},
                                                       {'response':262144 | 8192 | 16}]):
                with self.assertRaisesRegex(ac.Guidance, 'роль администратора'):
                    ac.check('VK',dict(VK_ACCESS_TOKEN='demo',VK_GROUP_ID='3'))

    def test_vk_falls_back_to_admin_list_when_role_fields_are_absent(self):
        replies = [
            {'response': {'groups': [{'id': 3, 'name': 'Кадр'}]}},
            {'response': 262144 | 8192 | 16},
            {'response': {'count': 1, 'items': [{'id': 3, 'name': 'Кадр'}]}},
        ]
        with patch.object(ac, 'request', side_effect=replies) as api:
            self.assertIn('Кадр', ac.check('VK', dict(VK_ACCESS_TOKEN='demo', VK_GROUP_ID='3')))
        self.assertEqual(api.call_args_list[0].args[2]['fields'], 'is_admin,admin_level')
        self.assertEqual(api.call_args_list[2].args[2]['filter'], 'admin')

    def test_vk_checks_app_permissions_without_writes(self):
        config = dict(VK_ACCESS_TOKEN='demo', VK_GROUP_ID='3')
        group = {'response': {'groups': [{'id': 3, 'name': 'Кадр', 'is_admin': 1}]}}
        all_permissions = 262144 | 8192 | 16
        for permissions, error in [(all_permissions, None), (all_permissions & ~16, 'Видео'),
                                   (0, 'Сообщества, Стена, Видео'), (True, 'неизвестный ответ')]:
            with self.subTest(permissions=permissions), patch.object(
                ac, 'request', side_effect=[group, {'response': permissions}]
            ) as api:
                if error is None:
                    self.assertIn('Кадр', ac.check('VK', config))
                else:
                    with self.assertRaisesRegex(ac.Guidance, error):
                        ac.check('VK', config)
                self.assertEqual([call.args[1] for call in api.call_args_list],
                                 ['/method/groups.getById', '/method/account.getAppPermissions'])

        with patch.object(ac, 'request', side_effect=[group, ac.Guidance('API error')]):
            with self.assertRaisesRegex(ac.Guidance, 'пользовательский доступ'):
                ac.check('VK', config)
        with patch.object(ac, 'request', side_effect=[group, ac.Guidance('API error', code=1051)]):
            with self.assertRaisesRegex(ac.Guidance, 'расширенные доступы'):
                ac.check('VK', config)

    def test_vk_login_checks_state_and_exchanges_code(self):
        server_address = []

        def loopback(address, handler):
            self.assertEqual(address, ('127.0.0.1', 80))
            server = HTTPServer(('127.0.0.1', 0), handler)
            server_address.extend(server.server_address)
            return server

        for wrapped in (False, True):
            with self.subTest(wrapped=wrapped):
                server_address.clear()
                seen = {}
                statuses = []
                clients = []

                def browser(url):
                    parsed = urlsplit(url)
                    self.assertEqual((parsed.netloc, parsed.path), ('id.vk.ru', '/authorize'))
                    seen.update(parse_qs(parsed.query))
                    self.assertEqual(seen['redirect_uri'], ['http://localhost/vk/callback'])

                    def complete():
                        callback = '/vk/callback?'
                        valid = dict(code='demo-code', state=seen['state'][0], device_id='demo-device')
                        args = {'payload': json.dumps(valid)} if wrapped else valid
                        for query in (dict(valid, state='wrong-state'), args):
                            conn = http.client.HTTPConnection(*server_address, timeout=5)
                            try:
                                conn.request('GET', callback + urlencode(query), headers={'Host': 'localhost'})
                                response = conn.getresponse()
                                statuses.append(response.status)
                                response.read()
                            finally:
                                conn.close()

                    client = threading.Thread(target=complete, daemon=True)
                    clients.append(client)
                    client.start()
                    return True

                def api(host, path, body):
                    self.assertEqual((host, urlsplit(path).path), ('id.vk.ru', '/oauth2/auth'))
                    params = parse_qs(urlsplit(path).query)
                    self.assertEqual(params['grant_type'], ['authorization_code'])
                    self.assertEqual(params['device_id'], ['demo-device'])
                    self.assertEqual(params['state'], seen['state'])
                    digest = hashlib.sha256(params['code_verifier'][0].encode()).digest()
                    self.assertEqual(seen['code_challenge'], [base64.urlsafe_b64encode(digest).decode().rstrip('=')])
                    self.assertEqual(body, {'code': 'demo-code'})
                    return dict(access_token='demo-access', refresh_token='demo-refresh', expires_in=3600,
                                state=params['state'][0])

                with patch.object(vk_auth, 'HTTPServer', loopback), patch.object(vk_auth.webbrowser, 'open', browser), patch.object(ac, 'request', api):
                    self.assertEqual(vk_auth.login('987')['access_token'], 'demo-access')
                clients[0].join(5)
                self.assertFalse(clients[0].is_alive())
                self.assertEqual(statuses, [400, 200])

    def test_vk_refresh_persists_rotation(self):
        session = dict(app_id='987', device_id='test-device', expires_at=0,
                       access_token='old', refresh_token='old-refresh')
        values = {vk_auth.SESSION: json.dumps(session), 'VK_GROUP_ID': '123'}
        updated = dict(session, expires_at=10**10, access_token='new', refresh_token='rotated')
        with patch.dict(os.environ, VK_ACCESS_TOKEN=''), patch.object(vk_auth.vault, 'read', return_value=values), patch.object(
            vk_auth.vault, 'save'
        ) as save, patch.object(vk_auth, '_exchange', return_value=updated) as exchange:
            self.assertEqual(vk_auth.current_token(), 'new')
            self.assertEqual(exchange.call_args.args[-2:], ('refresh_token', {'refresh_token': 'old-refresh'}))
            stored = save.call_args.args[0]
            self.assertEqual(json.loads(stored[vk_auth.SESSION]), updated)
            self.assertEqual(stored['VK_GROUP_ID'], '123')

    def test_discovery_invalid_inputs_and_ids(self):
        with patch.object(ac,'request') as api:
            for tab,token in [('VK',''),('Threads','a\nb'),('Instagram','x y'),('Fake','demo')]:
                with self.assertRaises(ac.Guidance):ac.discover(tab,token)
            api.assert_not_called()
        for uid in ['0','01','2/1','３',None,'1'*31]:
            with patch.object(ac,'request',return_value={'id':uid,'username':'name'}):
                with self.assertRaises(ac.Guidance):ac.discover('Threads','demo')
    def test_find(self):
        def mock(host,path,params):
            self.assertEqual(host,'api.telegram.org')
            return dict(result={'getMe':{'id':3,'username':'testbot'},'getChat':{'id':-123,'title':'Кадр','type':'channel'},
              'getChatMember':{'can_post_messages':True},'getWebhookInfo':{},'getUpdates':[{'my_chat_member':{'chat':{'id':-123,'type':'channel'},'new_chat_member':{'user':{'id':3},'can_post_messages':True}}}]}[path.split('/')[-1]])
        with patch.object(ac,'request',mock),patch.object(find_channel,'request',mock):
            self.assertEqual(find_channel.find('123:test')[0],'-123')
    def test_deny(self):
        with patch.object(find_channel,'request',return_value={'result':{'url':'set'}}):
            with self.assertRaises(ac.Guidance):find_channel.find('123:test')
    def test_oauth(self):
        seen={}
        def browser(link):
            q=parse_qs(urlsplit(link).query);seen.update(q)
            self.assertEqual(q['code_challenge_method'],['S256'])
            def run():
                uri=urlsplit(q['redirect_uri'][0])
                for state in ['invalid',q['state'][0]]:
                    c=http.client.HTTPConnection(uri.hostname,uri.port,timeout=5)
                    c.request('GET','/?'+urlencode({'state':state,'code':'demo'}));r=c.getresponse();r.read();c.close()
            threading.Thread(target=run,daemon=True).start()
            return True
        def api(host,path,params=None,bearer=None):
            if host=='oauth2.googleapis.com':
                self.assertTrue(params['code_verifier'])
                return {'access_token':'demo','scope':seen['scope'][0],'refresh_token':'refresh'}
            self.assertEqual(bearer,'demo')
            return {'items':[{'id':'UC-test','snippet':{'title':'Test'}}]}
        with patch.object(ac.webbrowser,'open',browser),patch.object(ac,'request',api):
            title,vals=ac.google({'client_id':'test.apps.googleusercontent.com','client_secret':'dummy'})
            self.assertEqual(vals['YOUTUBE_PRIVACY'],'private');self.assertEqual(title,'Test')
    def test_wrong_account(self):
        with patch.object(ac,'youtube_me',return_value=('wrong','channel')):
            with self.assertRaises(ac.Guidance):ac.check('YouTube',dict(YOUTUBE_CHANNEL_ID='id',YOUTUBE_ACCESS_TOKEN='demo'))

