"""Offline motion graphics for Studio. No network, scripts or shell commands from input."""
import math
from pathlib import Path
import re
import subprocess
import tempfile
import wave

import imageio_ffmpeg

import editorial
import speech

FPS = 30
HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
NUMBER_WORD = re.compile(
    r'(?:\d+(?:[.,]\d+)?|нол[ьяюе]|один|одн(?:а|о|у|ой|ого|ому|им|ом)|'
    r'дв[аеух]|тр(?:и|ёх|ех|ём|ем)|четыр(?:е|ёх|ех|ём|ем)|'
    r'(?:пят|шест|сем|восем|восьм|девят|десят)[ьи]|'
    r'(?:две|три|четыр|пят|шест|сем|восем|девят|один|одинн)надцат[ьи]|'
    r'двадцат[ьи]|тридцат[ьи]|сорок[а]?|(?:пят|шест|сем|восем)ьдесят|'
    r'(?:пяти|шести|семи|восьми)десяти|девяност[оа]|сто|ста|двести|триста|четыреста|'
    r'(?:пят|шест|сем|восем|девят)ьсот|(?:двух|тр[ёе]х|четыр[ёе]х|пяти|шести|семи|восьми|девяти)сот|'
    r'тысяч(?:[ауеией]|ами|ам|ах)?|миллион(?:[аыуе]|ов|ом)?|миллиард(?:[аыуе]|ов|ом)?)', re.I,
)
AMOUNT_UNIT = re.compile(r'(?:рубл[яьюе]|рублей|процент\w*|сантиметр\w*|метр\w*|копе\w*|₽|%)', re.I)


def font(size, bold=True):
    """Public install-time font probe."""
    return editorial.typeface(size, 'display' if bold else 'body')


def audio(work, lines, mode, progress, *, has_intro=False):
    """One WAV per scene. Pad each to whole frames so cues cannot drift."""
    spoken = mode != 'silent'
    if spoken:
        progress('Готовим русскую нейроозвучку')
        samples = [_trim_padding(raw) for raw in speech.narrate(lines, mode)]
    else:
        samples = [b''] * len(lines)
    framebytes = 2 * speech.SAMPLE_RATE // FPS
    counts = [max(45 if has_intro and index < 2 else 66,
                  math.ceil(len(raw)/framebytes) if spoken else math.ceil(len(line)*FPS/14))
              for index,(line,raw) in enumerate(zip(lines,samples,strict=True))]
    write_mix(work, samples, counts)
    return counts, mode


def _trim_padding(raw):
    """Trim only generated silence, with room for quiet consonants and breath."""
    import numpy as np

    window = speech.SAMPLE_RATE // 100
    signal = np.frombuffer(raw, dtype='<i2')
    frames = signal[:len(signal)//window*window].reshape(-1,window).astype(np.float32)
    voiced = np.flatnonzero(np.mean(frames*frames,axis=1) > (32768*.012)**2)
    if not len(voiced):
        return raw
    start = max(0,int(voiced[0])-10) * window * 2
    end = (int(voiced[-1])+15) * window * 2
    return raw[start:end]


def write_mix(work, samples, counts):
    with wave.open(str(work/'mix.wav'), 'wb') as mix:
        mix.setparams((1, 2, speech.SAMPLE_RATE, 0, 'NONE', ''))
        framebytes = 2 * speech.SAMPLE_RATE // FPS
        for raw, frames in zip(samples, counts, strict=True):
            mix.writeframes(raw.ljust(frames*framebytes, b'\x00'))


def _caption_words(text):
    words = []
    in_number = False
    for word in text.split():
        value = word.strip('«»“”".,?!:;()…')
        is_number = bool(NUMBER_WORD.fullmatch(value))
        if in_number and (is_number or AMOUNT_UNIT.fullmatch(value)):
            words[-1] += ' ' + word
        else:
            words.append(word)
        in_number = is_number and not word.endswith(('.', ',', '?', '!', ':', ';', '…', '»'))
    return words


def cues(text, frames, opening=False):
    # Keep a short opening question together, even across a comma.
    if opening and len(text) <= 54 and not re.search(r'[.!?…][»”"]?\s', text):
        return [(frames, text)]
    phrases, phrase = [], ''
    for word in _caption_words(text):
        sentence_end = re.search(r'[.!?…][»”"\')]*$', phrase)
        if phrase and (len(phrase)+len(word) > 44 or (opening and sentence_end)
                       or (len(phrase)>20 and phrase.endswith(('.', '?', '!', ',')))):
            phrases.append(phrase)
            phrase = ''
        while len(word) > 44:
            phrases.append(word[:44])
            word = word[44:]
        phrase = (phrase+' '+word).strip()
    if phrase:
        phrases.append(phrase)
    links = {'а', 'без', 'в', 'во', 'для', 'до', 'за', 'и', 'из', 'или', 'к', 'ко',
             'на', 'над', 'но', 'о', 'об', 'от', 'по', 'под', 'при', 'про', 'с',
             'со', 'у', 'через', 'что', 'чтобы'}
    for i in range(1, len(phrases)):
        before, after = phrases[i-1:i+1]
        if re.search(r'[.!?…][»”"\')]*$', before):
            continue
        former = _caption_words(before)
        later = _caption_words(after)
        while len(former) > 2 and len(former[-1]) + len(' '.join(later)) + 1 <= 44:
            if len(later) >= 3 and former[-1].lower() not in links:
                break
            later.insert(0, former.pop())
        phrases[i-1:i+1] = [' '.join(former), ' '.join(later)]
    weights = [max(9, len(p)) for p in phrases]
    return [(round(frames*sum(weights[:i+1])/sum(weights)), p) for i,p in enumerate(phrases)]


def stamp(frame):
    ms = round(frame*1000/FPS)
    return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}'


def cards(work, colors, scenes, title, topic):
    count = len(scenes)
    for index in range(5):
        if count < 5:
            indexes = [max(0, min(count - 1, index - 1))]
        else:
            indexes = range(round(count * index / 5), round(count * (index + 1) / 5))
        scene = scenes[indexes[0]]
        headline = scene['headline']
        body = ' '.join(scenes[number]['text'] for number in indexes)
        if count < 5 and index == 0:
            headline, body = title, scenes[0]['headline']
        if count == 3 and index == 4:
            headline, body = title, '  •  '.join(item['headline'] for item in scenes)
        editorial.card(colors, scene, headline, body, index, topic).save(work / f'{index + 1:02}.png')


def make(folder, data, progress, recording=None):
    folder = Path(folder).resolve()
    folder.mkdir(parents=True,exist_ok=True)
    colors = editorial.PALETTES[data['theme']]
    topic = {'ai': 'ИИ', 'math': 'Математика'}.get(data.get('topic'), '')
    title = ' '.join(data['title'].split())[:180]
    scenes = [dict(s, headline=' '.join(s['headline'].split()), text=' '.join(s['text'].split()))
              for s in data['scenes']]
    if not 3<=len(scenes)<=10 or any(not 0<len(s['text'])<=180 or not 0<len(s['headline'])<=65 for s in scenes):
        raise ValueError('Нужны 3–10 сцен. Заголовок до 65 знаков, текст до 180.')
    if data['voice'] not in ('male','female','silent'):
        raise ValueError('Неизвестный голос')
    has_intro = scenes[0].get('role') == 'intro'
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        lines = [s['text'] for s in scenes]
        if recording is not None:
            from recorded_voice import prepare
            progress('Сверяем запись со сценарием и расставляем титры')
            samples, recorded_cues = prepare(recording, lines, work)
            framebytes = 2 * speech.SAMPLE_RATE // FPS
            counts = [len(raw)//framebytes for raw in samples]
            write_mix(work, samples, counts)
            voice = 'recorded'
        else:
            counts, voice = audio(work, lines, data['voice'], progress, has_intro=has_intro)
            recorded_cues = None
        progress('Подготовка пяти карточек')
        cards(work,colors,scenes,title,topic)
        level = ['-af','loudnorm=I=-16:LRA=8:TP=-1.5','-ar',str(speech.SAMPLE_RATE)] if voice!='silent' else []
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-loglevel','error','-f','rawvideo','-pix_fmt','rgb24',
               '-s','720x1280','-r',str(FPS),'-i','pipe:0','-i',str(work/'mix.wav'),'-c:v','libx264','-threads','4',
               '-preset','veryfast','-crf','18','-pix_fmt','yuv420p',*level,'-c:a','aac','-movflags','+faststart',str(work/'film.mp4')]
        srt, offset = [], 0
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, creationflags=HIDDEN)
        try:
            for i,(scene,frames) in enumerate(zip(scenes,counts)):
                progress(f'Монтаж сцены {i+1} из {len(scenes)}')
                hook = has_intro and i == 1
                frame, box = editorial.scene_base(scene, i, len(scenes), colors, topic, hook=hook)
                brief = editorial.clean_visual(scene.get('visual'))
                reveal = editorial.reveals(box, colors, i, brief, frames, FPS, hook=hook)
                first = 0
                caption_timeline = recorded_cues[i] if recorded_cues is not None else cues(scene['text'],frames,opening=i==0 or hook)
                for end, phrase in caption_timeline:
                    srt.append(f'{len(srt)+1}\n{stamp(offset+first)} --> {stamp(offset+end)}\n{phrase}\n\n')
                    layer = frame.copy()
                    editorial.subtitle(layer, phrase, colors, demo=bool(brief and brief[0]=='demo'))
                    # Draw movement at 15 Hz, and keep the transport at 30 fps.
                    for k in range(first,end,2):
                        im = layer.copy()
                        editorial.movement(im, box, k, frames, colors, brief, reveal)
                        raw = im.tobytes()
                        proc.stdin.write(raw)
                        if k+1<end:
                            proc.stdin.write(raw)
                    first = end
                offset += frames
            proc.stdin.close()
            if proc.wait(timeout=60):
                raise RuntimeError('Ошибка кодирования видео')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if not proc.stdin.closed:
                proc.stdin.close()
        (work/'captions.srt').write_text(''.join(srt),'utf-8')
        for name in ['film.mp4','captions.srt']+[f'{i:02}.png' for i in range(1,6)]:
            (work/name).replace(folder/name)
        return voice
