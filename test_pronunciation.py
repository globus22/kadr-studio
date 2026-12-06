import unittest

import runtime
import kitten_voice
from russian_pronunciation import normalize_quantities


@unittest.skipUnless(kitten_voice.available('kitten-tts-2-mini'), 'Local Russian voice is not installed')
class RussianPronunciationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.voice = kitten_voice._engine('kitten-tts-2-mini')

    def phones(self, text):
        return ' '.join(self.voice.phonemize(text, language='ru'))

    def test_money_and_measurement_take_the_case_of_the_preposition(self):
        self.assertEqual(normalize_quantities('До 640 ₽. Из 10 000 ₽ осталось 8 000 ₽.'),
                         'До шестисот сорока рублей. Из десяти тысяч рублей осталось восемь тысяч рублей.')
        self.assertEqual(normalize_quantities('По 28 см. К 21 ₽ прибавили 2 ₽. В 15% случаев.'),
                         'По двадцать восемь сантиметров. К двадцати одному рублю прибавили два рубля. '
                         'В пятнадцати процентах случаев.')
        self.assertEqual(self.phones('На 20%.'), self.phones('На двадцать процентов.'))

    def test_stress_is_present_in_the_phones_passed_to_the_model(self):
        self.assertIn('sˈorʌk', self.phones('Шестьсот сорок рублей.'))
        self.assertIn('prʌmʌkˈodu', self.phones('Скидка по промокоду.'))
        self.assertIn('vyʧʲitˈɑjim', self.phones('Вычитаем сто шестьдесят.'))
        self.assertIn('vˈyʧʲitʌjim', self.phones('Из книги мы это вычитаем.'))

    def test_identically_written_words_can_have_different_stress_in_one_scene(self):
        phones = self.phones('Сколько стоит квадратный сантиметр? Стакан стоит на полке.')
        self.assertRegex(phones, r'stˈoɪt.*stʌˈit')
        if self.voice.frontend.stress is not None:
            phones = self.phones('На двери висит замок. На холме стоит старинный замок.')
            self.assertRegex(phones, r'zamˈok.*zˈɑmʌk')
            self.assertRegex(self.phones('Текущей цены. Цены разные.'), r'ʦynˈy.*ʦˈɛny')

    def test_other_russian_phrases_keep_the_native_phones(self):
        text = 'Модель записывает: «Макет к пятнице». Откроем переписку.'
        self.assertEqual(self.voice.phonemize(text, language='ru'), self.voice.frontend.native(text, 'ru')[0])
