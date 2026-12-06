"""Личный ведущий. Входные файлы никогда не передаются в HeyGen.

https://developers.heygen.com/docs/generate-avatar-video
Используется заранее зарегистрированный личный Digital Twin и разрешённый голос.
"""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from urllib.parse import urlsplit

import clip
import runtime

_ID = re.compile(r'[a-zA-Z0-9_.-]{1,200}')
_CDN = {'resource.heygen.ai','resource2.heygen.ai','resource.heygen.com',
        'resource2.heygen.com','cdn.heygen.com','cdn.heygen.ai','files.heygen.ai'}


def configured() -> bool:
    return (os.getenv('STUDIO_USE_HEYGEN') == '1' and os.getenv('HEYGEN_CONSENT') == '1'
            and bool(os.getenv('HEYGEN_API_KEY','').strip())
            and all(_ID.fullmatch(os.getenv(k,'')) for k in ('HEYGEN_AVATAR_ID','HEYGEN_VOICE_ID')))


def _api(route, payload=None, key=None):
    conn = http.client.HTTPSConnection('api.heygen.com', timeout=30)
    try:
        headers = {'X-Api-Key': os.environ['HEYGEN_API_KEY']}
        if key:
            headers.update({'Idempotency-Key': key, 'Content-Type': 'application/json'})
        body = json.dumps(payload, ensure_ascii=False).encode() if payload else None
        conn.request('POST' if body else 'GET', '/v3/videos'+route, body, headers)
        r = conn.getresponse()
        if r.status not in (200,201,202):
            raise ValueError()
        data = json.loads(r.read(1024*1024))['data']
        if not isinstance(data,dict):
            raise ValueError()
        return data
    except Exception:
        raise ValueError('Не удалось получить ответ HeyGen. Проверьте список операций в аккаунте до повторной генерации.') from None
    finally:
        conn.close()


def _download(url, dest, limit):
    # No redirects, credentials or user-supplied domains. Never forward the API key.
    conn = None
    try:
        p=urlsplit(url)
        if (p.scheme!='https' or p.netloc not in _CDN or p.fragment or
                not p.path.startswith('/') or p.path.startswith('//')):
            raise ValueError()
        conn=http.client.HTTPSConnection(p.netloc,timeout=25)
        conn.request('GET',p.path+('?' + p.query if p.query else ''))
        r=conn.getresponse()
        if r.status!=200 or int(r.getheader('Content-Length','0'))>limit:
            raise ValueError()
        end=time.monotonic()+120
        with dest.open('xb') as out:
            while block:=r.read(65536):
                if time.monotonic()>end or out.tell()+len(block)>limit:
                    raise ValueError()
                out.write(block)
        if not dest.stat().st_size:
            raise ValueError()
    except Exception:
        raise ValueError('Не удалось безопасно получить файлы HeyGen. Проверьте готовый рендер у поставщика.') from None
    finally:
        if conn: conn.close()


def _srt(path):
    text=path.read_text('utf-8-sig').strip()
    clock=r'(\d{2}):([0-5]\d):([0-5]\d)[,.](\d{3})'
    def ms(h,m,s,d):return ((int(h)*60+int(m))*60+int(s))*1000+int(d)
    out=[]
    for block in re.split(r'\n[ \t]*\n+',text):
        match=re.fullmatch(r'\d+\s*\n'+clock+r'\s*-->\s*'+clock+r'[ \t]*\n(.+)',block,re.S)
        if not match:raise ValueError('Поставщик вернул некорректные титры.')
        a=ms(*match.groups()[:4]);b=ms(*match.groups()[4:8])
        line=' '.join(re.sub(r'<[^>]*>|[{}\\\x00]','',match[9]).split())
        if b<=a or b>300000 or not line or len(line)>1000:
            raise ValueError('Неверная длительность или текст субтитров.')
        out.append(f'{len(out)+1}\n{clip._stamp(a)} --> {clip._stamp(b)}\n{line}\n\n')
    path.write_text(''.join(out),'utf8')


def _avatar(folder, work, data, progress):
    if not configured():
        raise ValueError('Для личного ведущего нужны согласие владельца внешности и голоса, настройки HeyGen и разрешение на платный режим.')
    script=' '.join(s['text'].strip() for s in data['scenes']).strip()
    if not 1<=len(script)<=1809:raise ValueError('Проверьте длину реплик ведущего.')
    payload={'type':'avatar','avatar_id':os.environ['HEYGEN_AVATAR_ID'],
             'voice_id':os.environ['HEYGEN_VOICE_ID'],'script':script,
             'resolution':'720p','aspect_ratio':'9:16','caption':{'file_format':'srt'}}
    key=hashlib.sha256((str(folder.resolve())+json.dumps(payload,sort_keys=True)).encode()).hexdigest()
    # Persist an attempt before network I/O: an ambiguous timeout must not spend twice.
    receipt=folder/'.heygen.json'
    if not receipt.exists():
        progress('Создаём видео с личным ведущим в HeyGen')
        with receipt.open('x',encoding='utf8') as f:json.dump({'key':key},f)
        video=_api('',payload,key).get('video_id')
        if not isinstance(video,str) or not _ID.fullmatch(video):
            raise ValueError('HeyGen не вернул ID. Проверьте рендер в кабинете.')
        tmp=work/'receipt.json'
        tmp.write_text(json.dumps({'key':key,'id':video}),'utf8')
        tmp.replace(receipt)
    record=json.loads(receipt.read_text('utf8'))
    video=record.get('id')
    if record.get('key')!=key or not isinstance(video,str) or not _ID.fullmatch(video):
        raise ValueError('Предыдущий запрос требует проверки в кабинете HeyGen. Повторное списание заблокировано.')
    progress('Ожидаем готовности личного ведущего')
    deadline=time.monotonic()+900
    while time.monotonic()<deadline:
        result=_api('/'+video)
        if result.get('status')=='completed':break
        if result.get('status') in ('failed','canceled','cancelled'):
            raise ValueError('HeyGen не собрал ролик. Проверьте настройки ведущего и баланс.')
        time.sleep(10)
    else:raise ValueError('Видео ещё не готово спустя 15 минут. Проверьте рендер в HeyGen.')
    progress('Проверяем видео и синхронизируем титры')
    _download(result.get('video_url'),work/'raw.mp4',200*1024**2)
    _download(result.get('subtitle_url'),work/'captions.srt',512*1024)
    _srt(work/'captions.srt')
    vf=("fps=30,scale=720:1280:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1,"
        "pad=720:1280:(ow-iw)/2:(oh-ih)/2,setsar=1,subtitles=filename=captions.srt:"
        "force_style='FontName=Segoe UI,FontSize=15,Bold=1,Outline=1,Shadow=0,Alignment=2,MarginV=56'")
    stats,_=clip._ff([*clip._ALLOWED,'-i','raw.mp4','-map','0:v:0','-map','0:a:0','-vf',vf,
                       '-t','301','-c:v','libx264','-preset','veryfast','-threads','4','-pix_fmt','yuv420p',
                       '-c:a','aac','-movflags','+faststart','film.mp4'],work)
    seconds=int(stats.get('frame',0))/30
    if not 0<seconds<=300:raise ValueError('Видео ведущего должно длиться до 5 минут.')
    return {'seconds':round(seconds,3),'cuts':0,'voice':'avatar'}


def replace(folder: Path,data: dict,progress,original: Path|None=None) -> dict:
    mode=data.get('presenter')
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        work=Path(tmp)
        if mode=='original':
            if not runtime.asr:raise ValueError('Для титров установите распознавание через Setup-ASR.cmd.')
            if original is None or not original.is_file() or original.is_symlink():
                raise ValueError('Нужен ваш локальный видеофайл с голосом.')
            progress('Сохраняем исходный голос, сокращаем паузы и встраиваем субтитры')
            info=clip.edit(original,work,data.get('start',0),data.get('duration',90),True,True)
            info['voice']='original'
        elif mode=='avatar':
            info=_avatar(folder,work,data,progress)
        else:raise ValueError('Выберите режим ведущего.')
        names=('captions.srt','film.mp4')
        for name in names:
            if not (work/name).stat().st_size:raise ValueError('Не удалось подготовить ведущего.')
            if (folder/name).exists():shutil.copyfile(folder/name,work/(name+'.backup'))
        # The job remains invisible to the web UI until the parent marks it ready.
        changed=[]
        try:
            for name in names:
                (work/name).replace(folder/name)
                changed.append(name)
        except OSError:
            for name in changed:
                backup=work/(name+'.backup')
                if backup.exists():backup.replace(folder/name)
                else:(folder/name).unlink()
            raise
        return {'presenter':mode,**info}
