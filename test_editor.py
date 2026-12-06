from pathlib import Path
from copy import deepcopy
import sys, json, os, unittest
import re
from unittest.mock import patch, MagicMock

import editor as e
from threads_copy import ANSWER_HINT, parts

class EditorTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"STUDIO_USE_AI": "0"})
        env.start()
        self.addCleanup(env.stop)

    def test_catalogue(self):
        self.assertEqual(len(e.IDEAS),14)
        for a in e.IDEAS:
            for style in ["Коротко и по делу", "Экспертно, на вы","С юмором","Дружелюбно, на ты",""]:
                b=e.draft(a["source"],style,"Проверьте свой чек.")
                self.assertEqual(b["title"],a["title"])
                first = b['scenes'][0]
                self.assertIn('?', first['headline'])
                self.assertIn('?', first['text'])
                self.assertEqual(e.scene_visual(first['visual']), first['visual'])
                self.assertEqual(e.opening_notes(b), [])
                for line in a["source"].splitlines():
                    self.assertIn(line,b["post"])
                question, answer = parts(b["thread"])
                self.assertTrue(question.endswith(ANSWER_HINT))
                self.assertNotIn(answer, question)
                self.assertNotIn("Проверьте свой чек.", b["thread"])
                self.assertEqual(b['scenes'][-1]['text'],"Проверьте свой чек.")

    def test_threads_without_source_answer_stays_a_draft(self):
        result = e.draft("Как снимать кулинарные ролики?")
        self.assertNotIn(ANSWER_HINT, result['thread'])
        with self.assertRaises(ValueError):
            parts(result['thread'])

    def test_automatic_lessons_open_with_a_concrete_question(self):
        from topics import extra
        for episode in extra():
            with self.subTest(title=episode['title']):
                draft = e.authored(episode)
                first, second = draft['scenes'][:2]
                self.assertIn('?', first['headline'])
                self.assertIn('?', first['text'])
                self.assertLessEqual(len(first['text'].split('?')[0].split()), 13)
                self.assertTrue(first['visual']['items'])
                self.assertNotEqual(first['visual'], second['visual'])
                self.assertEqual(e.opening_notes(draft), [])
                parts(draft['thread'])

    def test_season_demonstrations_survive_editing_and_follow_the_script(self):
        from topics import extra
        import studio
        seen = set()
        for episode in extra():
            draft = studio.action('draft', {'source':episode['source']})
            data = studio.draftdata(dict(draft, theme='night', voice='female'))
            self.assertEqual(data['reference'],episode['reference'])
            key = data['scenes'][0]['visual']['items'][0]
            self.assertNotIn(key,seen)
            seen.add(key)
            self.assertEqual([row['visual']['items'] for row in data['scenes']],
                             [[key,str(i)] for i in range(5)])
        self.assertEqual(seen,e.OPTICAL | e.DIGITAL)
        for invalid in (['wrong','2'], ['race','5'], ['race']):
            with self.assertRaises(ValueError):
                e.scene_visual({'kind':'demo','items':invalid})

    def test_arithmetic(self):
        self.assertEqual([1000*.8*.8,2000*.75*.9,135/.9,120/.75,120*.8,100/80,36**2/30**2,30/1.5,45/1.25],[640,1350,150,160,96,1.25,1.44,20,36])
        self.assertEqual(round(100*(20**2/(2*14**2)-1)),2)
        self.assertEqual((270-180)/270,1/3)
        self.assertEqual((800-600)/800,.25)

    def test_offline(self):
        with patch('urllib.request.build_opener') as net:
            for source in ['а','0','тема','12345','Проба\nВторая идея.', '0 '*15000,'А'*30000,'🦊'*30000,'!?'*15000,'Факт. '*5000,'Смета 1 000,25 ₽. Изменения 12,5%.']:
                b=e.draft(source)
                self.assertTrue(3<=len(b['scenes'])<=10)
            net.assert_not_called()

    def test_opening_notes_flag_specific_editorial_problems(self):
        draft = e._check({
            'title': 'Две скидки в одном чеке',
            'scenes': [
                {'headline': 'Сколько спишут с карты?',
                 'text': 'Две скидки по двадцать процентов. Сколько спишут с карты?',
                 'visual': {'kind': 'comparison', 'items': ['Ценник|1 000 ₽', 'Скидки|−20% и −20%']}},
                {'headline': 'После первой скидки', 'text': 'Из тысячи вычитаем двести рублей.'},
                {'headline': 'Другая база', 'text': 'Вторую скидку считают от восьмисот рублей.'},
                {'headline': 'Сумма в чеке', 'text': 'С карты спишут шестьсот сорок рублей.'},
            ],
            'post': 'Две скидки применяют последовательно.',
            'thread': 'После первой скидки меняется база расчёта.',
        })
        self.assertEqual(e.opening_notes(draft), [])
        for label, index, replacement in (
            ('generic opening', 0, 'Сегодня поговорим об этой теме и разберём пример.'),
            ('long first sentence', 0, 'Сколько денег останется после того как мы применим к покупке две скидки подряд?'),
            ('repeated opening', 1, draft['scenes'][0]['text']),
            ('generic ending', -1, 'Как проверить этот вывод?'),
        ):
            with self.subTest(problem=label):
                variant = deepcopy(draft)
                variant['scenes'][index]['text'] = replacement
                snapshot = deepcopy(variant)
                notes = e.opening_notes(variant)
                self.assertIsInstance(notes, list)
                self.assertTrue(notes)
                self.assertTrue(all(isinstance(note, str) and note.strip() for note in notes))
                self.assertEqual(variant, snapshot)

    def test_local_topic_opens_without_a_generic_introduction(self):
        draft = e.draft('Скидка в чеке')
        opening = draft['scenes'][0]['text'].lower()
        self.assertIn('скидк', opening)
        self.assertNotIn('сегодня обсуждаем тему', opening)
        self.assertNotIn('сегодня поговорим', opening)
        self.assertFalse(re.search(r'\d', ' '.join(scene['text'] for scene in draft['scenes'])))
        self.assertTrue(3 <= len(draft['scenes']) <= 10)

    def test_local_source_skips_intro_and_preserves_the_verifiable_details(self):
        details = (
            'Почему цена после скидки 20% стала 800 рублей?',
            'До скидки товар стоил 1 000 рублей.',
            'Проверьте обе цены в чеке.',
        )
        source = ' '.join(('Всем привет!', 'Сегодня поговорим о процентах.', *details))
        draft = e.draft(source)
        narration = ' '.join(scene['text'] for scene in draft['scenes'])
        self.assertTrue(draft['scenes'][0]['text'].startswith(details[0]))
        for sentence in details:
            self.assertIn(sentence, narration)
        self.assertNotIn('Всем привет!', narration)
        self.assertNotIn('Сегодня поговорим о процентах.', narration)
        self.assertEqual(re.findall(r'\d+(?:[.,]\d+)?', narration), re.findall(r'\d+(?:[.,]\d+)?', source))

    def test_bad(self):
        for s in ['',None,'туда\0сюда',' '*50,'x'*30001]:
            with self.assertRaises(ValueError): e.draft(s)
        with self.assertRaises(ValueError): e.draft('Источник','x'*201)
        with self.assertRaises(ValueError): e.draft('Источник','','x'*151)

    def test_intro_with_source_facts_is_not_discarded(self):
        first = 'В этом видео мы сравниваем цены: 1 000 и 800 рублей.'
        draft = e.draft(first + ' Сделайте снимок чека. Перепроверьте данные.')
        self.assertEqual(draft['scenes'][0]['text'], first)
        self.assertTrue(e.opening_notes(draft))

    def test_context_alone_is_not_a_viewer_goal(self):
        visual = {'kind':'metric','items':['10 000 ₽']}
        draft = {'scenes':[
            {'role':'intro','headline':'Деньги на счёте','text':'На счёте было десять тысяч рублей.','visual':visual},
            {'headline':'Хватит ли удвоения?','text':'Остаток удвоился. Хватит ли до цели?','visual':visual},
            {'headline':'Проверка','text':'До цели всё ещё не хватает двух тысяч рублей.','visual':visual},
        ]}
        self.assertIn('Назовите во введении действие или решение, которое получит зритель.',e.opening_notes(draft))
        draft['scenes'][0]['text'] = 'Посчитаем, сколько нужно заработать, чтобы вернуть десять тысяч.'
        self.assertTrue(e.opening_notes(draft))
        draft['scenes'][0].update(headline='Хватит ли удвоения?', text='Удвоим четыре тысячи. Хватит до десяти тысяч?')
        self.assertEqual(e.opening_notes(draft), [])

    def test_short_question_is_visible_with_the_source_evidence(self):
        source = 'Билет стоит 900 рублей. Хватит ли тысячи на дорогу? Добавьте сбор 50 рублей. Поездка стоит 950 рублей.'
        draft = e.draft(source)
        first = draft['scenes'][0]
        self.assertEqual(first['headline'], 'Хватит ли тысячи на дорогу?')
        self.assertEqual(first['visual']['items'], ['900 рублей'])
        self.assertEqual(' '.join(s['text'] for s in draft['scenes']), source)

    def test_late_question_needs_revision_despite_a_short_first_sentence(self):
        draft = e.draft(e.IDEAS[0]['source'])
        draft['scenes'][0]['text'] = 'У кассы очередь. Продавец достаёт второй купон и объясняет покупателю все условия. Сколько спишут с карты?'
        self.assertTrue(any('подводку' in note for note in e.opening_notes(draft)))

    def test_remote(self):
        data=e.draft(e.IDEAS[0]['source'])
        with patch.dict(os.environ,{'STUDIO_USE_AI':'1','OPENAI_API_KEY':'test-key-for-local-mock'}),patch('urllib.request.build_opener') as net:
            def mock(d):
                net.return_value.open.return_value.__enter__.return_value.read.return_value=json.dumps(dict(status='completed',output=[dict(type='message',content=[dict(type='output_text',text=json.dumps(d))])]))
            mock(data)
            result=e.draft(e.IDEAS[0]['source'])
            self.assertEqual(result,data)
            req=net.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url,'https://api.openai.com/v1/responses')
            self.assertFalse(json.loads(req.data)['store'])
            self.assertNotIn('test-key-for-local-mock',str(req.data))
            mock({})
            with self.assertRaises(ValueError):e.draft('Источник')
            mock(data)
            with self.assertRaises(ValueError):e.draft('Источник без чисел')
            net.return_value.open.side_effect=OSError('test-key-for-local-mock')
            with self.assertRaises(ValueError) as x:e.draft('Источник')
            self.assertNotIn('test-key-for-local-mock',str(x.exception))

if __name__=='__main__':unittest.main(verbosity=2)

