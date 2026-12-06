"""Use one locally recorded narration and time existing script captions to it."""
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
import math
from pathlib import Path
import re
import subprocess
import tempfile
import wave

import runtime


SAMPLE_RATE = 24_000
FPS = 30
FRAME_BYTES = 2 * SAMPLE_RATE // FPS
MAX_SECONDS = 300
_HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_LEX = re.compile(r'[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+(?:[,.][0-9]+)?|[0-9]+(?:[,.][0-9]+)?|[а-яёa-z]+|[−+×÷%=₽-]', re.I)
_TIMING_ERROR = 'Не удалось сопоставить запись со сценарием. Запишите текущие реплики подряд и в том же порядке, без вступления и дублей.'

_CARDINALS = {
    'ноль': 0, 'нуля': 0, 'один': 1, 'одна': 1, 'одно': 1, 'одной': 1, 'одного': 1,
    'два': 2, 'две': 2, 'двух': 2, 'три': 3, 'трех': 3, 'четыре': 4, 'четырех': 4,
    'пять': 5, 'пяти': 5, 'шесть': 6, 'шести': 6, 'семь': 7, 'семи': 7,
    'восемь': 8, 'восьми': 8, 'девять': 9, 'девяти': 9,
    **{word: i for i, word in enumerate(('десять', 'одиннадцать', 'двенадцать', 'тринадцать',
       'четырнадцать', 'пятнадцать', 'шестнадцать', 'семнадцать', 'восемнадцать', 'девятнадцать'), 10)},
    **{word: i*10 for i, word in enumerate(('двадцать', 'тридцать', 'сорок', 'пятьдесят', 'шестьдесят',
       'семьдесят', 'восемьдесят', 'девяносто'), 2)},
    **{word: i*100 for i, word in enumerate(('сто', 'двести', 'триста', 'четыреста', 'пятьсот',
       'шестьсот', 'семьсот', 'восемьсот', 'девятьсот'), 1)},
    'десяти': 10, 'двадцати': 20, 'тридцати': 30, 'сорока': 40, 'ста': 100,
}
_MAGNITUDE = {'тысяч': 1_000, 'тысяча': 1_000, 'тысячи': 1_000, 'тысячу': 1_000,
              'миллион': 1_000_000, 'миллиона': 1_000_000, 'миллионов': 1_000_000,
              'миллиард': 1_000_000_000, 'миллиарда': 1_000_000_000, 'миллиардов': 1_000_000_000}
_SYMBOLS = {'−':'минус', '-':'минус', '+':'плюс', '×':'умножить', '÷':'разделить',
            '%':'процент', '=':'равно', '₽':'рубль'}


@dataclass(frozen=True, slots=True)
class Token:
    value: str
    start: int
    end: int


def _lex(text, offset=None):
    return [Token(hit[0].lower().replace('ё','е'), hit.start() if offset is None else offset,
                  hit.end() if offset is None else offset + 1)
            for hit in _LEX.finditer(text)
            if hit[0] != '-' or hit.end() < len(text) and text[hit.end()].isdigit()]


def _unit(word):
    if word.startswith('процент'):
        return 'процент'
    if word == 'руб' or word.startswith('рубл'):
        return 'рубль'
    return _SYMBOLS.get(word, word)


def _number(tokens, begin):
    total = group = 0
    ceiling = math.inf
    previous = 1_000_000_001
    i = begin
    while i < len(tokens):
        word = tokens[i].value
        magnitude = _MAGNITUDE.get(word)
        value = _CARDINALS.get(word)
        if magnitude is not None and magnitude < previous:
            total += (group or 1) * magnitude
            group, ceiling, previous = 0, math.inf, magnitude
        elif value is not None and value < ceiling:
            if i != begin and 10 <= value < 20 and ceiling == 10:
                break
            group += value
            ceiling = 100 if value >= 100 else 10 if value >= 20 else 0
        elif word.isdigit() and i == begin and i+1 < len(tokens) and tokens[i+1].value in _MAGNITUDE:
            group, ceiling = int(word), 0
        else:
            break
        i += 1
    if i > begin and i+2 < len(tokens) and tokens[i].value.startswith(('целых','целая')):
        part = _CARDINALS.get(tokens[i+1].value)
        denominator = {'десятых': 10, 'десятая': 10, 'сотых': 100, 'сотая': 100,
                       'тысячных': 1000, 'тысячная': 1000}.get(tokens[i+2].value)
        if part is not None and denominator and part < denominator:
            fraction = str(part).zfill(len(str(denominator))-1).rstrip('0')
            return str(total+group) + ('.' + fraction if fraction else ''), i+3
    return (str(total+group), i) if i > begin else (None, begin)


def _normalize(tokens):
    result = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        value, end = _number(tokens, i)
        if value is not None:
            result.append(Token(value, token.start, tokens[end-1].end))
            i = end
            continue
        value = _unit(token.value)
        if value[0].isdigit():
            value = value.replace(' ','').replace('\u00a0','').replace('\u202f','').replace(',','.')
            left, dot, right = value.partition('.')
            right = right.rstrip('0')
            value = str(int(left)) + (dot+right if right else '')
        result.append(Token(value, token.start, token.end))
        i += 1
    return result


@lru_cache(maxsize=4_096)
def _match_cost(left, right):
    if left == right:
        return 0
    if (min(len(left),len(right)) >= 4 and left[:2] == right[:2] and
            left.isalpha() and right.isalpha() and abs(len(left)-len(right)) <= 3 and
            SequenceMatcher(None,left,right,autojunk=False).ratio() >= .80):
        return 3
    return 10


def _align(expected, observed):
    """Global edit alignment with only exact or close lexical matches eligible as anchors."""
    width = len(observed)+1
    traces = bytearray((len(expected)+1)*width)
    previous = [3*j for j in range(width)]
    for i, token in enumerate(expected,1):
        current = [4*i] + [0]*(width-1)
        for j, actual in enumerate(observed,1):
            options = (previous[j-1]+_match_cost(token.value,actual.value), previous[j]+4,current[j-1]+3)
            direction = min(range(3),key=options.__getitem__)
            current[j] = options[direction]
            traces[i*width+j] = direction
        previous = current
    pairs = []
    i,j = len(expected),len(observed)
    while i and j:
        direction = traces[i*width+j]
        if direction == 0:
            pairs.append((i-1,j-1))
            i,j = i-1,j-1
        elif direction == 1:
            i -= 1
        else:
            j -= 1
    return pairs[::-1]


def _different_numbers(expected, observed, matching):
    boundaries = [(-1,-1),*matching,(len(expected),len(observed))]
    for (before, heard_before),(after, heard_after) in zip(boundaries,boundaries[1:]):
        scripted = {item.value for item in expected[before+1:after] if item.value[0].isdigit()}
        spoken = {item.value for item in observed[heard_before+1:heard_after] if item.value[0].isdigit()}
        if scripted and spoken and scripted != spoken:
            return True
    return False


def _decode(path, work):
    if str(path).startswith(('\\\\','//')) or path.is_symlink() or not path.is_file():
        raise ValueError('Откройте локальный аудиофайл с вашим голосом.')
    local = path.resolve()
    if str(local).startswith(('\\\\','//')):
        raise ValueError('Откройте локальный аудиофайл с вашим голосом.')
    try:
        subprocess.run([runtime.FF,'-nostdin','-hide_banner','-loglevel','error',
                        '-protocol_whitelist','file','-format_whitelist','wav,mp3,mov,mp4,m4a,3gp,3g2,mj2,aac',
                        '-i',str(local),'-map','0:a:0','-vn','-sn','-dn','-threads','1',
                        '-t',str(MAX_SECONDS+1),'-ac','1','-ar',str(SAMPLE_RATE),'-c:a','pcm_s16le',str(work)],
                       check=True,timeout=45,capture_output=True,creationflags=_HIDDEN)
        with wave.open(str(work),'rb') as wav:
            frames = wav.getnframes()
            if frames > MAX_SECONDS*SAMPLE_RATE:
                raise ValueError('Запись озвучки должна длиться не дольше пяти минут.')
            return wav.readframes(frames)
    except (EOFError, OSError, wave.Error, subprocess.SubprocessError) as exc:
        raise ValueError('Не удалось открыть запись. Используйте WAV, MP3 или M4A.') from exc


def _chunks(text):
    words = list(re.finditer(r'\S+',text))
    starts = [0]
    for i,word in enumerate(words[1:],1):
        size = word.end()-starts[-1]
        tail = text[words[i-1].start():words[i-1].end()]
        digit_group = tail[-1:].isdigit() and re.fullmatch(r'[0-9]{3}[,.]?',word[0])
        if not digit_group and (size>48 or tail.endswith(('.', '!', '?')) and words[i-1].end()-starts[-1]>=20):
            starts.append(word.start())
    if len(starts)>1 and len(text[starts[-1]:].split()) == 1:
        candidates = [word.start() for word in words if starts[-2] < word.start() < starts[-1]
                      and len(text[word.start():]) <= 48]
        if candidates:
            starts[-1] = candidates[-1]
    return [(a,text[a:b].strip()) for a,b in zip(starts,starts[1:]+[len(text)])]


def _captions(text, anchors, beginning, end):
    chunks = _chunks(text)
    frames = end-beginning
    if frames < len(chunks)*4:
        return [(frames,text)]
    timing = []
    last = 0
    for i,(_,phrase) in enumerate(chunks[:-1]):
        pos = chunks[i+1][0]
        before = next((pair for pair in reversed(anchors) if pair[0]<pos),None)
        after = next((pair for pair in anchors if pair[0]>=pos),None)
        if before and after:
            interval = (pos-before[0])/(after[0]-before[0])
            moment = before[1]+(after[1]-before[1])*interval
        elif after:
            moment = after[1]
        else:
            moment = (beginning+frames*pos/len(text))/FPS
        last = max(last+4,min(round(moment*FPS)-beginning,frames-4*(len(chunks)-i-1)))
        timing.append((last,phrase))
    timing.append((frames,chunks[-1][1]))
    return timing


def _sound_outside(raw, start, end):
    samples = memoryview(raw).cast('h')
    loud = 0
    for a,b in ((0,start),(end,len(samples))):
        for index in range(a,b,6_000):
            block = samples[index:min(b,index+6_000):8]
            if len(block) >= 150 and sum(sample*sample for sample in block)/len(block) > 500**2:
                loud += 1
    return loud >= 6


def _split(raw, lines, recognized):
    duration = len(raw)/(SAMPLE_RATE*2)
    if (not recognized or len(recognized)>6_000 or
            any(not math.isfinite(item['start']) or not math.isfinite(item['end']) or
                not 0 <= item['start'] <= item['end'] <= duration+.3 for item in recognized)):
        raise ValueError(_TIMING_ERROR)

    expected = []
    scene_ranges = []
    for line in lines:
        first = len(expected)
        expected.extend(_normalize(_lex(line)))
        scene_ranges.append((first,len(expected)))
    observed = _normalize([token for j,item in enumerate(recognized) for token in _lex(item['text'],j)])
    matching = _align(expected,observed)
    ordered = [j for _,j in matching]
    if (len(matching)<max(3,math.ceil(len(expected)*.73)) or
            len(matching)<len(observed)*.73 or any(observed[b].start<observed[a].start for a,b in zip(ordered,ordered[1:]))):
        raise ValueError(_TIMING_ERROR)
    if _different_numbers(expected,observed,matching):
        raise ValueError('Распознанные числа отличаются от сценария. Проверьте, как в записи произнесены суммы, проценты и даты.')
    used = {j for j in ordered}
    unused = []
    for j in range(len(observed)+1):
        if j in used or j == len(observed):
            if len(unused)>=5:
                a,b = unused[0],unused[-1]
                if recognized[observed[b].end-1]['end']-recognized[observed[a].start]['start']>=1.8:
                    raise ValueError(_TIMING_ERROR)
            unused.clear()
        else:
            unused.append(j)

    scenes = []
    for a,b in scene_ranges:
        matching_scene = [(expected[i],observed[j]) for i,j in matching if a<=i<b]
        if len(matching_scene)<max(1,math.ceil((b-a)*.55)):
            raise ValueError(_TIMING_ERROR)
        start = recognized[matching_scene[0][1].start]['start']
        end = recognized[matching_scene[-1][1].end-1]['end']
        anchors = [(script.start,recognized[spoken.start]['start']) for script,spoken in matching_scene]
        scenes.append((start,end,anchors))

    beginning = max(0,math.floor((min(scenes[0][0],recognized[0]['start'])-.17)*FPS))
    finish = min(math.ceil(duration*FPS),math.ceil((max(scenes[-1][1],recognized[-1]['end'])+.22)*FPS))
    if _sound_outside(raw,beginning*FRAME_BYTES//2,finish*FRAME_BYTES//2):
        raise ValueError('В начале или конце записи есть лишний звук. Оставьте только озвучку сценария.')
    cuts = [beginning,*[round((before[1]+after[0])*FPS/2) for before,after in zip(scenes,scenes[1:])],finish]
    if any(b-a<8 for a,b in zip(cuts,cuts[1:])):
        raise ValueError(_TIMING_ERROR)

    audio = []
    subtitles = []
    for line,(_,_,anchors),a,b in zip(lines,scenes,cuts[:-1],cuts[1:],strict=True):
        clip = raw[a*FRAME_BYTES:b*FRAME_BYTES]
        audio.append(clip.ljust((b-a)*FRAME_BYTES,b'\0'))
        subtitles.append(_captions(line,anchors,a,b))
    return audio,subtitles


def prepare(path: Path, lines: list[str], work: Path) -> tuple[list[bytes], list[list[tuple[int,str]]]]:
    """Return aligned PCM16 mono 24 kHz and scene-relative caption end frames."""
    if not 1 <= len(lines) <= 10 or not all(isinstance(line,str) and 0<len(line.strip())<=180 for line in lines):
        raise ValueError('У каждой сцены должна быть реплика для озвучки.')
    clean = [' '.join(line.split()) for line in lines]
    with tempfile.TemporaryDirectory(dir=work) as staging:
        normalized = Path(staging)/'recording.wav'
        raw = _decode(path,normalized)
        recognized = runtime.transcribe(normalized,timed=True)
        return _split(raw,clean,recognized)
