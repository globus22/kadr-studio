"""Prepare Russian narration before Kitten turns its phonemes into audio."""
from functools import cached_property
import re


OMOGRAPH_MODEL = 'onnx/omograph.onnx'
QUANTITY = re.compile(r'\d')
STRESS_MARK = re.compile(r'(?<=[а-яё])\+([аеёиоуыэюя])', re.IGNORECASE)
WORD = re.compile(r'\b[а-яё]+\b', re.IGNORECASE)

# The readings use Kitten's Russian eSpeak phoneme inventory. Correct only the
# words below, keeping the model's usual phonemes and phrase rhythm elsewhere.
READINGS = {
    'сорок': (r's(?:ʌrˈok|ˈor[ʌɔ]k)', {'с+орок': 'sˈorʌk'}),
    'замок': (r'(?:zamˈok|zˈɑmʌk)', {'з+амок': 'zˈɑmʌk'}),
    'цены': (r'(?:ʦˈɛny|ʦynˈy)', {'цен+ы': 'ʦynˈy'}),
    'места': (r'(?:mʲˈesta|mʲistˈɑ)', {'мест+а': 'mʲistˈɑ'}),
    'уже': (r'(?:ˈuʒy|uʒˈɛ)', {'уж+е': 'uʒˈɛ'}),
    'стоит': (r'(?:stʌˈit|stˈoɪt)', {'ст+оит': 'stˈoɪt'}),
    'вычитаем': (r'(?:vˈyʧʲitʌjim|vyʧʲitˈɑjim)', {'вычит+аем': 'vyʧʲitˈɑjim'}),
}
PROMO_WORD = re.compile(r'промокод(?:а|у|ом|е|ы|ов|ам|ами|ах)?', re.IGNORECASE)
PROMO_PHONES = r'prʌm(?:ˈokʌ|ʌkˈo)[dt][^\s.!?,;:»)“”"]*'
CONTEXTUAL = frozenset(('замок', 'цены', 'места', 'уже'))
NUMERAL = (
    r'(?:ноль|один|одну|два|две|три|четыре|пять|шесть|семь|восемь|девять|'
    r'десять|двадцать|тридцать|сорок|пятьдесят|шестьдесят|семьдесят|восемьдесят|'
    r'девяносто|сто|двести|триста|четыреста|пятьсот|шестьсот|семьсот|восемьсот|девятьсот|тысячу)'
)
PRICE_BEFORE = re.compile(r'\bсколько\s+(?:же\s+)?$', re.IGNORECASE)
LOCATION_AFTER = re.compile(r'^\s+(?:на|в|возле|у|рядом)\b', re.IGNORECASE)
PRICE_AFTER = re.compile(
    rf'^\s+(?:ли\s+)?(?:денег|проверить|попробовать|сравнить|посмотреть|'
    rf'{NUMERAL}\s+(?:[а-яё]+\s+){{0,5}}рубл(?:ь|я|ей))\b', re.IGNORECASE,
)
SUBTRACTION = re.compile(
    rf'^\s+(?:из\s+(?:суммы|разницы|результата)|(?:минус\s+)?{NUMERAL})\b',
    re.IGNORECASE,
)


def normalize_quantities(text):
    if not QUANTITY.search(text):
        return text
    from tiny_voca_ru.frontend.normalize import rules

    # The Russian normalizer may mark stresses with +. eSpeak reads that symbol
    # as the word «плюс», so remove those marks before passing the sentence on.
    return STRESS_MARK.sub(r'\1', rules(text))


def _whole_phone(pattern):
    return re.compile(rf'(?<![\wˈˌ])(?:{pattern})(?![\wˈˌ])')


def _apply(phonemes, pattern, readings):
    pattern = _whole_phone(pattern)
    # Punctuation, reduction and voicing can change eSpeak's phone spelling.
    # Only align corrections when every occurrence of this word was located.
    if len(pattern.findall(phonemes)) != len(readings):
        return phonemes
    intended = iter(readings)
    return pattern.sub(lambda match: next(intended) or match[0], phonemes)


class RussianFrontend:
    def __init__(self, native, model_dir):
        self.native = native
        self.model_dir = model_dir

    @cached_property
    def stress(self):
        from tiny_voca_ru.frontend.stress import FullStress

        path = self.model_dir / OMOGRAPH_MODEL
        return FullStress(model_path=path, local_files_only=True) if path.is_file() else None

    def __call__(self, text, language):
        if language != 'ru':
            return self.native(text, language)
        from kittenml.kittentts2_tiny.frontend import front_end

        return front_end(self._g2p, normalize_quantities(text or ''))

    def _g2p(self, text, normalise=True):
        result = self.native.g2p('ru')(text, normalise=normalise)
        words = tuple(WORD.finditer(text))
        contextual = ()
        if any(word[0].lower() in CONTEXTUAL for word in words) and self.stress:
            marked = self.stress.accentuate(text.lower())
            candidates = re.findall(r'[а-яё+]+', marked)
            if [word.replace('+', '').replace('ё', 'е') for word in candidates] == [
                    word[0].lower().replace('ё', 'е') for word in words]:
                contextual = candidates

        desired = {}
        promo_count = 0
        for index, word in enumerate(words):
            key = word[0].lower()
            if PROMO_WORD.fullmatch(key):
                promo_count += 1
            if key not in READINGS:
                continue
            choices = READINGS[key][1]
            reading = contextual[index] if contextual and key in CONTEXTUAL else ''
            after = text[word.end():]
            if key == 'сорок':
                reading = 'с+орок'
            elif key == 'стоит' and (PRICE_AFTER.match(after) or
                    (PRICE_BEFORE.search(text[:word.start()]) and not LOCATION_AFTER.match(after))):
                reading = 'ст+оит'
            elif key == 'вычитаем' and SUBTRACTION.match(after):
                reading = 'вычит+аем'
            desired.setdefault(key, []).append(choices.get(reading))

        for word, readings in desired.items():
            if any(readings):
                result.phonemes = _apply(result.phonemes, READINGS[word][0], readings)
        if promo_count:
            regex = _whole_phone(PROMO_PHONES)
            if len(regex.findall(result.phonemes)) == promo_count:
                result.phonemes = regex.sub(lambda match: match[0].replace('ˈokʌ', 'ʌkˈo'), result.phonemes)
        return result
