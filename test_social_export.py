"""Synthetic local fixtures only. No real credentials, accounts or uploads."""
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import social_export as export


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.film = self.folder / 'film.mp4'
        self.video = b'fixture-data' * 100
        self.film.write_bytes(self.video)
        self.data = {'title': 'Как проверить скидку?', 'post': 'Сравните цены до и после.'}
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('Network disabled')))

    def unpack(self, **kwargs):
        content = export.build(self.folder, self.data, **kwargs)
        self.assertIsInstance(content, bytes)
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(len(archive.namelist()), 10)
            self.assertEqual(archive.read('film.mp4'), self.video)
            return {n: archive.read(n).decode('utf-8-sig').replace('\r\n', '\n')
                    for n in archive.namelist() if n.endswith('.txt')}

    def test_package_is_allowlisted_and_local(self):
        (self.folder / 'private.bin').write_bytes(b'NEVER_COPY')
        self.data.update(reference='NEVER_COPY', token='NEVER_COPY')
        self.data['title'] = '../Заголовок'
        with patch.object(export, 'CHUNK', 11):
            notes = self.unpack(expected_checksum=hashlib.sha256(self.video).hexdigest())
        self.assertEqual(set(notes), {'START.txt', 'title.txt', 'post.txt', 'tiktok.txt',
            'vk-clips.txt', 'instagram-reels.txt', 'youtube-shorts.txt', 'dzen.txt', 'rutube.txt'})
        self.assertNotIn('NEVER_COPY', repr(notes))
        self.assertEqual(notes['START.txt'].count('https://'), 6)
        self.assertEqual(notes['title.txt'], self.data['title'])
        self.assertEqual(notes['youtube-shorts.txt'], self.data['post'])
        self.assertEqual(notes['tiktok.txt'], self.data['title'] + '\n\n' + self.data['post'])
        self.assertEqual({p.name for p in self.folder.iterdir()}, {'film.mp4', 'private.bin'})

    def test_duplicate_title_and_complete_sentences(self):
        self.data['post'] = self.data['title'] + '\r\n\r\nЦена — 1 000 ₽.'
        notes = self.unpack()
        self.assertEqual(notes['instagram-reels.txt'].count(self.data['title']), 1)
        self.assertEqual(notes['dzen.txt'], 'Цена — 1 000 ₽.')
        self.data['post'] = 'слово ' * 600 + 'только при покупке двух товаров.'
        notes = self.unpack()
        self.assertEqual(notes['post.txt'], self.data['post'])
        for name in ('youtube-shorts', 'tiktok', 'vk-clips', 'dzen', 'instagram-reels', 'rutube'):
            self.assertEqual(notes[name + '.txt'], self.data['title'])

    def test_missing_invalid_and_changed_files(self):
        with self.assertRaises(ValueError):
            export.build(self.folder, self.data, expected_checksum='0' * 64)
        with patch.object(export, 'MAX_VIDEO', len(self.video) - 1):
            with self.assertRaises(ValueError):
                export.build(self.folder, self.data)
        self.film.write_bytes(b'')
        with self.assertRaises(ValueError):
            export.build(self.folder, self.data)
        self.film.unlink()
        with self.assertRaises(ValueError):
            export.build(self.folder, self.data)
        self.film.mkdir()
        with self.assertRaises(ValueError):
            export.build(self.folder, self.data)

    def test_no_links(self):
        with patch.object(Path, 'is_symlink', return_value=True):
            with self.assertRaises(ValueError):
                export.build(self.folder, self.data)

    def test_bad_text(self):
        for bad in (None, {}, {'title': 'x', 'post': ' '}, {'title': 'x', 'post': 'a' * 10001},
                    {'title': 'x', 'post': 'a\x00b'}, {'title': 'x' * 91, 'post': 'a'}):
            with self.subTest(value=type(bad)), self.assertRaises(ValueError):
                export.build(self.folder, bad)


if __name__ == '__main__':
    unittest.main()
