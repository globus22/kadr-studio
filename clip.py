"""Local, frame-accurate reformatting of uploaded footage. No remote media URLs."""
from pathlib import Path
import math
import re
import subprocess
import tempfile

import runtime

_ALLOWED = ['-protocol_whitelist', 'file', '-format_whitelist',
            'mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mp3,wav,ogg,flac,aac,avi']
_FPS = 30


def _ff(args, cwd, *, probe=False):
    cmd = [runtime.FF, '-nostdin', '-hide_banner', '-loglevel', 'info' if probe else 'error',
           '-nostats', '-progress', 'pipe:1', '-filter_complex_threads', '3', *args]
    try:
        run = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=180,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        raise ValueError('Монтаж занял больше трёх минут. Сократите фрагмент.') from None
    stderr = run.stderr.decode('utf-8', errors='replace')
    if run.returncode:
        if probe and 'matches no streams' in stderr:
            return None, ''
        raise ValueError('Не удалось обработать файл. Проверьте, что это видео с доступным фрагментом.') 
    fields = dict(item.split('=', 1) for item in run.stdout.decode('ascii', 'ignore').splitlines() if '=' in item)
    return fields, stderr


def _cuts(log, length):
    # Keep at least 180 ms on each side of speech, use inward-rounded video
    # boundaries for both streams. Do not shorten entirely silent footage.
    starts = re.findall(r'(?m)^\[.*?silencedetect[^\]]*\] silence_start: ([0-9.]+)', log)
    ends = re.findall(r'(?m)^\[.*?silencedetect[^\]]*\] silence_end: ([0-9.]+)', log)
    removed = []
    for a, b in zip(starts, ends):
        left = math.ceil((float(a) + .18) * _FPS)
        right = math.floor((min(length, float(b)) - .18) * _FPS) - 1
        if right-left >= 4:
            removed.append((left, right))
    if length - sum((b-a+1)/_FPS for a,b in removed) < min(1.2, length):
        return []
    return removed


def _stamp(ms):
    return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}'


def _srt(words, seconds):
    chunks, phrase, start, end = [], '', 0., 0.
    for word in words:
        # Plain text only. Do not allow subtitle tags or libass overrides.
        text = ' '.join(re.sub(r'[{}<>\\]', '', str(word['text'])).split())
        a, b = float(word['start']), float(word['end'])
        if not text or not (0 <= a < seconds and math.isfinite(b)):
            continue
        if phrase and (a-end > .42 or b-start > 3.0 or len(phrase)+1+len(text)>40):
            chunks.append((start, end, phrase))
            phrase = ''
        if not phrase:
            start = a
        phrase = (phrase+' '+text).strip()
        end = max(a, b)
    if phrase:
        chunks.append((start, end, phrase))
    result = []
    for idx, (a,b,text) in enumerate(chunks):
        limit = chunks[idx+1][0] if idx+1<len(chunks) else seconds
        lo, hi = round(a*1000), round(min(seconds,limit,max(b+.09,a+.32))*1000)
        if hi>lo:
            result.append(f'{len(result)+1}\n{_stamp(lo)} --> {_stamp(hi)}\n{text}\n\n')
    if not result:
        raise ValueError('Для субтитров не найдено речи. Проверьте звук или отключите титры.')
    return ''.join(result)


def edit(path: Path, out: Path, start: float, duration: float, trim: bool, captions: bool) -> dict:
    """Produce film.mp4 and, when requested, a UTF-8 captions.srt sidecar."""
    start, duration = float(start), float(duration)
    if not 0 <= start <= 600 or not 3 <= duration <= 90:
        raise ValueError('Начало должно быть от 0 до 600 с, длина от 3 до 90 с.')
    path, out = Path(path).resolve(), Path(out).resolve()
    if not path.is_file() or path in (out/'film.mp4',out/'captions.srt'):
        raise ValueError('Нужен отдельный исходный видеофайл.')
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        work = Path(temp)
        source = [*_ALLOWED,'-ss',f'{start:.6f}','-t',f'{duration:.6f}','-threads','3','-i',str(path)]
        info, log = _ff([*source, '-map','0:a:0','-vn','-af',
                         'aresample=48000:async=1:first_pts=0,silencedetect=noise=-39dB:d=0.62',
                         '-f','null','-'], work, probe=True)
        audio = info is not None and info.get('out_time_us','N/A') not in ('N/A','0')
        if not audio and captions:
            raise ValueError('У этого фрагмента нет звуковой дорожки. Отключите субтитры.')
        cuts = _cuts(log, min(duration,int(info['out_time_us'])/1e6)) if audio and trim else []
        # 1600 samples at 48 kHz are exactly one 30-fps frame. Drop the same
        # frame indices in both streams, then rebuild timestamps consecutively.
        select = ''
        if cuts:
            select = "select='not(" + '+'.join(f'between(n,{a},{b})' for a,b in cuts) + ")',"
        video = (
            f'[0:v:0]fps=30:start_time=0,{select}setpts=N/(30*TB),split=2[base][front];'
            '[base]scale=180:320:force_original_aspect_ratio=increase:reset_sar=1,crop=180:320,'
            'boxblur=12:2,eq=brightness=-0.12,scale=720:1280[bg];'
            '[front]scale=720:1280:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1[fit];'
            '[bg][fit]overlay=(W-w)/2:(H-h)/2:shortest=1,setsar=1[v]'
        )
        sound = ('[0:a:0]aresample=48000:async=1:first_pts=0,asetnsamples=n=1600:p=1,'
                 + ('a'+select if cuts else '') + 'asetpts=N/SR/TB,apad[a]') if audio else 'anullsrc=r=48000:cl=stereo[a]'
        encode = ['-c:v','libx264','-pix_fmt','yuv420p','-preset','veryfast','-crf','19',
                  '-threads','4','-movflags','+faststart']
        first = 'draft.mp4' if captions else 'film.mp4'
        stats, _ = _ff([*source,'-filter_complex',video+';'+sound,'-map','[v]','-map','[a]',
                        *encode,'-c:a','aac','-ac','2','-b:a','128k','-shortest','-t',str(duration),first], work)
        seconds = int(stats.get('frame',0))/_FPS
        if seconds < .3:
            raise ValueError('Слишком мало кадров. Выберите более раннее начало фрагмента.')
        if captions:
            words = runtime.transcribe(work/first, timed=True)
            (work/'captions.srt').write_text(_srt(words, seconds),'utf-8')
            burn = ("subtitles=filename=captions.srt:force_style='FontName=Segoe UI,FontSize=15,"
                    "Bold=1,Outline=1,Shadow=0,Alignment=2,MarginV=56,MarginL=15,MarginR=15'")
            _ff([*_ALLOWED,'-i',first,'-vf',burn,*encode,'-c:a','copy','film.mp4'], work)
            (work/'captions.srt').replace(out/'captions.srt')
        (work/'film.mp4').replace(out/'film.mp4')
    return {'seconds':round(seconds,3), 'cuts':len(cuts)}
