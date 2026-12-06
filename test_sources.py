"""Local-only discovery checks with no network or API quota."""
import datetime as dt
import json
import os
import socket
import unittest
from unittest.mock import patch, MagicMock
import sources as s

FEED='https://example.org/feed.xml'
CHANNEL='UC'+'a'*22
TEXT='Автор подробно показывает, как сравнить два варианта расходов на материалы.'
RSS=f'<rss><channel><item><title>Разбор покупки</title><description>{TEXT}</description><link>/article</link></item></channel></rss>'.encode()
ATOM=f'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Разбор покупки</title><summary>{TEXT}</summary><link href="https://example.org/article"/></entry></feed>'.encode()

class FeedTests(unittest.TestCase):
    def test_mix(self):
        with patch.object(s,'_get',side_effect=lambda u:RSS if u==FEED else ATOM):
            rows=s.discover({'feeds':[FEED,CHANNEL]})
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['reference'],'https://example.org/article')
        self.assertIn('материалы',rows[0]['source'])
        self.assertEqual(set(rows[0]),{'title','reference','score','source'})

    def test_boundaries(self):
        self.assertEqual(s.discover({}),[])
        for bad in [[FEED]*9,[True],['http://example.org/'],['https://root:key@example.org/'],
                    ['https://example.org:8080/'],['https://example.org/?access_token=secret'],
                    ['https://[::1]/'],['https://127.0.0.1/'],['https://evil.local/']]:
            with self.assertRaises(ValueError):s.discover({'feeds':bad})
        for ip in ['127.0.0.1','192.168.20.10','169.254.169.254','::ffff:127.0.0.1','fe80::1','ff02::1','64:ff9b::a00:1']:
            with patch.object(socket,'getaddrinfo',return_value=[(2,1,6,'',('8.8.8.8',443)),(2,1,6,'',(ip,443))]):
                with self.assertRaises(ValueError):s._public('example.org')

    def test_unsafe_documents_and_errors(self):
        for raw in [b'<!DOCTYPE x><rss/>',b'<rss>\x00</rss>',b'X'*(s._LIMIT+1),b'<html/>']:
            with self.assertRaises(ValueError):s._items(raw,FEED)
        with patch.object(s,'_get',side_effect=OSError('secret-token')):
            with self.assertRaises(ValueError) as err:s.discover({'feeds':[FEED]})
            self.assertNotIn('secret-token',str(err.exception))
        with patch.object(s,'_get',side_effect=lambda u:RSS if u==FEED else b'bad'):
            self.assertEqual(len(s.discover({'feeds':[FEED,'https://example.org/broken']})),1)

    def test_redirect_size_and_credentials(self):
        with patch.object(s,'_public',return_value=(2,1,6,'',('8.8.8.8',443))),patch.object(s.http.client,'HTTPSConnection') as hc:
            response=hc.return_value.getresponse.return_value
            response.status=302
            with self.assertRaises(ValueError):s._get(FEED)
            self.assertEqual(hc.return_value.request.call_count,1)
            response.status=200
            response.getheader.side_effect=lambda k,d:str(s._LIMIT+1) if k=='Content-Length' else d
            with self.assertRaises(ValueError):s._get(FEED)
            response.read.assert_not_called()
            with self.assertRaises(ValueError):s._get(FEED,api=True)
            self.assertNotIn('X-Goog-Api-Key',hc.return_value.request.call_args.kwargs['headers'])

    def test_ranking(self):
        now=dt.datetime.now(dt.timezone.utc)
        def row(n,days,views):
            return (str(n),TEXT,'https://example.org/'+str(n),(now-dt.timedelta(days=days)).isoformat(),views)
        result=list(s._rank([row(1,1,500),row(2,1,50),row(3,7,100),row(4,60,10000)]))
        self.assertEqual(len(result),3)
        self.assertGreater(result[0]['score'],result[1]['score'])
        self.assertGreater(result[1]['score'],result[2]['score'])
        self.assertTrue(all(0<=i['score']<=100 for i in result))

    def test_youtube(self):
        vid='X'*11
        items=[[{'contentDetails':{'relatedPlaylists':{'uploads':'UUX'}}}],
               [{'contentDetails':{'videoId':vid}}],
               [{'id':vid,'snippet':{'title':'Видео','channelId':CHANNEL,'description':TEXT,
                'publishedAt':dt.datetime.now(dt.timezone.utc).isoformat()},'statistics':{'viewCount':'120'}}]]
        with patch.dict(os.environ,{'YOUTUBE_API_KEY':'demo-key'}),patch.object(s,'_get',side_effect=[json.dumps({'items':i}) for i in items]) as get:
            rows=s.discover({'feeds':[CHANNEL]})
            self.assertEqual(rows[0]['reference'],'https://www.youtube.com/watch?v='+vid)
            for call in get.call_args_list:
                self.assertTrue(call.kwargs['api'])
                self.assertNotIn('demo-key',call.args[0])

if __name__=='__main__':unittest.main()
