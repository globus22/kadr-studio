import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import new_channel as nc


class ChannelTemplateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.spec = json.loads((nc.ROOT / 'channel.example.json').read_text('utf-8'))
        self.dest = self.root / 'garden'

    def test_invalid_configuration_and_existing_folder(self):
        for spec in [dict(self.spec, api_key='forbidden'), dict(self.spec, ideas=[]),
                     dict(self.spec, name=' '), dict(self.spec, ideas=self.spec['ideas']*2)]:
            with self.assertRaises(ValueError):nc.create(spec, self.dest, 17646)
        for port in [17645,0,65536,'17646',True]:
            with self.assertRaises(ValueError):nc.create(self.spec, self.dest, port)
        self.assertFalse(self.dest.exists())
        self.dest.mkdir()
        with self.assertRaises(ValueError):nc.create(self.spec, self.dest, 17646)

    def test_configuration_removes_parent_environment(self):
        config = dict(port=17646,profile=self.spec)
        (self.root/nc.LOCAL).write_text(json.dumps(config),'utf-8')
        with patch.dict(os.environ, {'TELEGRAM_BOT_TOKEN':'fake','STUDIO_DATA':'old','STUDIO_PORT':'17645'}):
            nc.configure(['TELEGRAM_BOT_TOKEN'], self.root)
            self.assertNotIn('TELEGRAM_BOT_TOKEN',os.environ)
            self.assertEqual(os.environ['STUDIO_DATA'],str(self.root/'data'))
            self.assertEqual(os.environ['STUDIO_PORT'],'17646')

    def test_clean_workspace_bootstrap_no_network(self):
        nc.create(self.spec, self.dest, 17646)
        self.assertFalse((self.dest/'private.bin').exists())
        self.assertFalse((self.dest/'season.json').exists())
        self.assertEqual(list((self.dest/'data').iterdir()),[self.dest/'data'/'Inbox'])
        self.assertIn('Kadr-Studio-17646.lnk',(self.dest/'Logon.cmd').read_text('ascii'))
        # Reuse installed libraries in this test process only, without copying any model or vault.
        script = """
import sys, os
sys.path.append(sys.argv[1])
from unittest.mock import patch
with patch('socket.socket.connect', side_effect=AssertionError('No network')):
    import studio as s, topics, connections, channels, editorial
    s.init()
    assert s.STORE==s.ROOT/'data'
    state=s.state()
    assert len(state['ideas'])==3 and not state['jobs']
    assert state['channel']['name']==editorial._INSTANCE['profile']['name']
    assert not topics.extra() and not topics.legacy() and not channels.configured()
    assert not os.environ.get('OPENAI_API_KEY') and not os.environ.get('TELEGRAM_BOT_TOKEN')
    cfg=s.autopilot.settings(s)
    assert not any(cfg[k] for k in ('enabled','watch','remote','feeds','targets'))
    assert len(s.autopilot.catalog(s,cfg,True))==3
    for idea in state['ideas']:
        draft=s.action('draft',dict(idea,**state['profile']))
        assert len(draft['scenes'])>=3
        s.draftdata(dict(draft,theme='paper',voice='silent'))
    scene=draft['scenes'][0]
    card=editorial.card(editorial.PALETTES['paper'],scene,draft['title'],scene['text'],0,'ИИ')
    assert card.size==(1080,1350)
    s.autopilot.prepare(s, manual=True)
    assert len(s.jobs())==1 and not s.jobs()[0]['approved'] and not s.jobs()[0].get('deliveries')
    s.put('ideas',[])
    s.init()
    assert not s.state()['ideas']
"""
        env = dict(os.environ, STUDIO_DATA=str(self.root/'not-used'), TELEGRAM_BOT_TOKEN='123:fake',
                   OPENAI_API_KEY='fake', STUDIO_USE_AI='1', TELEGRAM_CHAT_ID='@fake1')
        proc = subprocess.run([sys.executable,'-B','-E','-s','-X','utf8','-c',script,str(nc.ROOT/'.packages')],
                              env=env,cwd=self.dest,capture_output=True,encoding='utf-8',timeout=30)
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertFalse((self.root/'not-used').exists())


if __name__ == '__main__':unittest.main()
