"""Кадр — single-user loopback service. Run with python studio.py."""
import json,os,sys,sqlite3,re,hashlib,threading,uuid,queue,zipfile,datetime,traceback,webbrowser,tempfile,shutil,subprocess
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit
from contextlib import closing
import new_channel
INSTANCE=new_channel.configure(())
CHANNEL={k:INSTANCE['profile'][k] for k in ('name','subject','audience')} if INSTANCE else None
if __name__=='__main__':
    import connections
    connections.load()
import autopilot
from runtime import ROOT,FF,asr,transcribe
import editor,render
from integrations import telegram,send_video,investigate
STORE=Path(os.getenv('STUDIO_DATA') or ROOT/'data').resolve()
STORE.mkdir(parents=True,exist_ok=True)
DB=STORE/'studio.sqlite3'
LOCK=threading.RLock()
Q=queue.Queue()
ASR_SLOT=threading.BoundedSemaphore(1)
def encode(v):return json.dumps(v,ensure_ascii=False,allow_nan=False)
def init():
    with closing(sqlite3.connect(DB)) as c:
        c.execute('create table if not exists records(k text primary key, value text not null)')
        if INSTANCE:
            c.executemany('insert or ignore into records(k,value) values(?,?)',
                          [(k,encode(v)) for k,v in new_channel.initial(INSTANCE['profile']).items()])
        c.commit()
    for j in jobs():
        if j.get('publication')=='pending':update(j['id'],publication='unknown')
        if j['status'] in ('rendering','queued'):update(j['id'],status='error',message='Сборка прервалась. Откройте сценарий и соберите заново.')
def get(k,default=None):
    with LOCK,closing(sqlite3.connect(DB)) as c:
        row=c.execute('select value from records where k=?',(k,)).fetchone()
        return json.loads(row[0]) if row else default
def put(k,v):
    with LOCK,closing(sqlite3.connect(DB)) as c:
        c.execute('insert into records values(?,?) on conflict(k) do update set value=excluded.value',(k,encode(v)))
        c.commit()
def jobs():
    with LOCK,closing(sqlite3.connect(DB)) as c:
        return [json.loads(r[0]) for r in c.execute("select value from records where k like 'job:%' order by rowid desc")]
def job(i):
    if not isinstance(i,str) or not re.fullmatch('[0-9a-f]{32}',i):raise ValueError('Неверный номер заказа.')
    j=get('job:'+i)
    if not j:raise ValueError('Заказ не найден.')
    return j
def update(i,**kw):
    with LOCK:put('job:'+i,{**job(i),**kw})
def txt(d,k,n,required=True):
    v=d.get(k,'') if isinstance(d,dict) else None
    if not isinstance(v,str) or len(v)>n or (required and not v.strip()) or '\x00' in v:raise ValueError(f'Проверьте поле {k}. Лимит — {n} символов.')
    return v.strip()
def draftdata(d):
    v={k:txt(d,k,n) for k,n in [('title',90),('post',10000),('thread',10000)]}
    ss=d.get('scenes')
    if not isinstance(ss,list) or not 3<=len(ss)<=10:raise ValueError('Нужно от 3 до 10 сцен.')
    v['scenes']=[]
    for index, scene in enumerate(ss):
        row=dict(headline=txt(scene,'headline',65),text=txt(scene,'text',180))
        if 'visual' in scene:
            row['visual']=editor.scene_visual(scene['visual'])
        if 'role' in scene:
            if index or scene['role']!='intro':raise ValueError('Введение может быть только первой сценой.')
            row['role']='intro'
        v['scenes'].append(row)
    v['reference']=txt(d,'reference',500,False)
    if 'topic' in d:
        if d['topic'] not in ('math','ai'):raise ValueError('Выберите рубрику выпуска.')
        v['topic']=d['topic']
    for k,opts in [('voice',('female','male','silent')),('theme',('paper','night'))]:
        if d.get(k) not in opts:raise ValueError('Выберите голос и оформление.')
        v[k]=d[k]
    return v
def digest(p):
    with p.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def enqueue(v,*,recording=None,**meta):
    with LOCK:
        if Q.qsize()>=10:raise ValueError('Очередь заполнена, дождитесь завершения.')
        i=uuid.uuid4().hex
        saved = None
        if recording is not None:
            folder = STORE/'Narration'
            folder.mkdir(exist_ok=True)
            saved = folder/(i+'.audio')
            recording.replace(saved)
        try:
            put('job:'+i,dict(id=i,created=datetime.datetime.now().astimezone().isoformat(timespec='seconds'),title=v['title'],data=v,approved=False,status='queued',message='В очереди',metrics=dict(views=0,shares=0,leads=0,retention=0,platform='VK Клипы'),**meta))
        except Exception:
            if saved is not None:saved.unlink(missing_ok=True)
            raise
        Q.put(i)
        return i


def enqueue_recorded(i, source):
    if not asr:
        raise ValueError('Для привязки записи к сценарию один раз запустите Setup-ASR.cmd.')
    with LOCK:
        previous = job(i)
        if previous['status'] != 'ready' or previous['approved'] or previous.get('rejected'):
            raise ValueError('Запись можно добавить к актуальному выпуску на проверке.')
        original = previous['data']
        if original.get('presenter','stick') != 'stick':
            raise ValueError('Запись голоса поддерживается в выпусках с персонажами и графикой.')
        if any(row.get('recordedFrom') == i and row['status'] in ('queued','rendering') for row in jobs()):
            raise ValueError('Для этого выпуска уже готовится версия с записью.')
        return enqueue(dict(original,narration='recorded'), recording=source,
                       topic=previous.get('topic') or autopilot.family(sys.modules[__name__], previous['title']),
                       recordedFrom=i, automatic=previous.get('automatic',False),
                       sourceKey=previous.get('sourceKey'), review=previous.get('review',[]))


def render_cover(folder, second=1.8):
    from PIL import Image
    subprocess.run([FF,'-nostdin','-v','error','-y','-ss',str(second),'-i',str(folder/'film.mp4'),
                    '-frames:v','1','-vf','scale=360:640','-q:v','3',str(folder/'cover.jpg')],
                   check=True,timeout=20,capture_output=True)
    with Image.open(folder/'cover.jpg') as cover:cover.verify()


def verify_tracks(film, expect_voice):
    filters = ['-af', 'aresample=async=1:first_pts=0,silencedetect=noise=-42dB:d=0.55'] if expect_voice else []
    result = subprocess.run([FF, '-nostdin', '-v', 'info' if expect_voice else 'error', '-xerror',
                             '-i', str(film), '-map', '0:v:0', '-map', '0:a:0', *filters, '-f', 'null', '-'],
                            check=True, timeout=180, capture_output=True)
    if expect_voice and re.search(rb'\bsilence_start:\s*-?0(?:\.0+)?\s', result.stderr):
        raise ValueError('Озвучка начинает звучать слишком поздно. Проверьте первую реплику.')


def build(i):
    f=STORE/i;f.mkdir()
    original_job=job(i)
    data=original_job['data']
    def report(s):update(i,status='rendering',message=str(s)[:300])
    report('Готовим сцены')
    mode=data.get('presenter','stick')
    render_data={**data,'topic':data.get('topic',original_job.get('topic'))}
    if mode!='stick':render_data['voice']='silent'
    if original_job.get('recordedFrom'):
        voice=render.make(f,render_data,report,recording=STORE/'Narration'/(i+'.audio'))
    else:
        voice=render.make(f,render_data,report)
    if mode!='stick':
        import presenter
        original=None
        if mode=='original':
            j=job(i);original=STORE/'Inbox'/j['original']
            if original.is_symlink() or original.resolve().parent!=(STORE/'Inbox').resolve() or autopilot.fingerprint([original.name,original.stat().st_mtime_ns,original.stat().st_size])!=j['sourceKey']:
                raise ValueError('Видео изменено после подготовки, проверьте исходник.')
        info=presenter.replace(f,data,report,original)
        voice=info['voice']
        update(i,presentation=info)
    report('Проверяем результат')
    from PIL import Image
    for k in range(1,6):
        with Image.open(f/f'{k:02}.png') as im:im.verify()
    verify_tracks(f/'film.mp4', mode=='stick' and voice in ('female','male'))
    if not (f/'captions.srt').stat().st_size:raise ValueError('Пустые титры.')
    import director
    captions=director.read_captions(f/'captions.srt')
    if mode=='stick':director.validate_captions(captions,data['scenes'])
    render_cover(f, .63 if mode=='stick' else 1.8)
    (f/'post.txt').write_text(data['post'],encoding='utf-8-sig')
    (f/'thread.txt').write_text(data['thread'],encoding='utf-8-sig')
    (f/'scenario.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    director.export(f,data,captions)
    files=['film.mp4','captions.srt','post.txt','thread.txt','scenario.json','director.json','NOTICE.txt']+[f'{n:02}.png' for n in range(1,6)]
    with zipfile.ZipFile(f/'kit.zip','w',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
        for name in files:z.write(f/name,name)
    with zipfile.ZipFile(f/'kit.zip') as z:
        if z.testzip():raise ValueError('Проверка архива не прошла.')
    info=dict(status='ready',actual_voice=voice,voice_engine=render.speech.engine_name() if mode=='stick' and voice in ('female','male') else None,
              cover=True,message='Готово к просмотру',checksum=digest(f/'film.mp4'),archive=digest(f/'kit.zip'))
    if mode=='stick':
        info['review']=list(dict.fromkeys([*(original_job.get('review') or ()), *editor.opening_notes(data)]))
    with LOCK:
        update(i,**info)
        if original_job.get('recordedFrom'):
            previous=job(original_job['recordedFrom'])
            if not (previous['approved'] or previous.get('rejected') or previous.get('deliveries') or previous.get('publication')):
                update(previous['id'],rejected=True,supersededBy=i)
def worker():
    while True:
        i=Q.get()
        try:build(i)
        except Exception as e:
            if job(i).get('automatic'):
                autopilot.event(sys.modules[__name__],'Сборка прервалась · '+job(i)['title'])
            print('Ошибка сборки',i,type(e).__name__,flush=True)
            update(i,status='error',message=str(e)[:200] if isinstance(e,ValueError) else 'Ошибка сборки. Проверьте зависимости, свободное место и текст сцен.')
        finally:Q.task_done()
def state():
    from topics import extra
    bank = [{k: item[k] for k in ('title', 'source')} for item in extra()]
    return dict(channel=CHANNEL,ideas=get('ideas',[])+bank,profile=get('profile',dict(style='Дружелюбно, на ты',cta='')),jobs=[{k:v for k,v in j.items() if k not in ('data','checksum','archive')} for j in jobs()],asr=asr,ai=os.getenv('STUDIO_USE_AI')=='1' and bool(os.getenv('OPENAI_API_KEY')),telegram=telegram(),youtube=bool(os.getenv('YOUTUBE_API_KEY')))
def action(name,d):
    if not isinstance(d,dict):raise ValueError('Ожидался объект.')
    if name.startswith('auto/'):return autopilot.action(sys.modules[__name__],name[5:],d)
    if name=='draft':
        from topics import extra
        source=txt(d,'source',30000)
        prepared=next((episode for episode in extra() if episode['source']==source),None)
        if prepared:
            return dict(editor.authored(prepared, txt(d,'cta',150,False)),reference=prepared['reference'])
        if os.getenv('STUDIO_USE_AI')=='1' and not os.getenv('OPENAI_API_KEY'):raise ValueError('Укажите ключ или выключите внешний ИИ.')
        if os.getenv('STUDIO_USE_AI')=='1' and d.get('confirm_ai') is not True:raise ValueError('Сначала подтвердите отправку текста в OpenAI.')
        return editor.draft(source,txt(d,'style',200,False),txt(d,'cta',150,False))
    if name=='research':return investigate(d)
    if name=='profile':put('profile',dict(style=txt(d,'style',200,False),cta=txt(d,'cta',150,False)))
    elif name=='idea':
        idea=dict(title=txt(d,'title',90),source=txt(d,'source',30000))
        with LOCK:
            ideas=get('ideas',[])
            if idea not in ideas:put('ideas',[idea]+ideas)
    elif name=='render':
        return {'id':enqueue(draftdata(d))}
    elif name in ('approve','metrics','publish'):
        i=d.get('id');j=job(i)
        if j['status']!='ready':raise ValueError('Дождитесь сборки.')
        if j.get('rejected'):raise ValueError('Этот выпуск отклонён.')
        if name=='metrics':
            m=dict(platform=txt(d,'platform',40))
            for k in ('views','shares','leads','retention'):
                x=d.get(k)
                if type(x) not in (float,int) or not 0<=x<=(100 if k=='retention' else 10**12) or (k!='retention' and int(x)!=x):raise ValueError('Проверьте числа. Удержание указывается от 0 до 100%.')
                m[k]=x
            with LOCK:
                h=get('metrics:'+i,[]);put('metrics:'+i,h+[dict(m,at=datetime.datetime.now().isoformat())]);update(i,metrics=m)
        else:
            f=STORE/i
            if digest(f/'film.mp4')!=j['checksum'] or digest(f/'kit.zip')!=j['archive']:raise ValueError('Файлы изменены. Соберите новую версию.')
            if name=='approve':
                with LOCK:
                    if job(i).get('rejected') or any(row.get('recordedFrom')==i and row['status'] in ('queued','rendering') for row in jobs()):
                        raise ValueError('Проверьте актуальную версию выпуска.')
                    update(i,approved=True)
            else:
                raise ValueError('Откройте Автопилот и подтвердите адресатов текущей версии.')
    else:raise ValueError('Нет такого действия.')
    return {'ok':True}


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def headers_out(self,size,mime,status=200,extra=None):
        self.send_response(status)
        self.send_header('Content-Type',mime);self.send_header('Content-Length',str(size))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'")
        for k,v in (extra or {}).items():self.send_header(k,v)
        self.end_headers()
    def reply(self,v,status=200):
        b=encode(v).encode()
        self.headers_out(len(b),'application/json; charset=utf-8',status);self.wfile.write(b)
    def file(self,path,mime):
        size=path.stat().st_size;start=0;end=size-1;status=200
        hdr={'Accept-Ranges':'bytes',**getattr(self,'headers_extra',{})}
        if path.suffix=='.zip':hdr['Content-Disposition']='attachment; filename="Kadr-'+path.parent.name[:8]+'.zip"'
        if self.headers.get('Range'):
            m=re.fullmatch(r'bytes=(\d+)-(\d*)',self.headers['Range'])
            if not m or int(m[1])>=size or (m[2] and int(m[2])<int(m[1])):
                self.headers_out(0,mime,416,{'Content-Range':f'bytes */{size}'});return
            start=int(m[1]);end=min(int(m[2]),end) if m[2] else end;status=206
            hdr['Content-Range']=f'bytes {start}-{end}/{size}'
        n=end-start+1;self.headers_out(n,mime,status,hdr)
        with path.open('rb') as f:
            f.seek(start)
            while n:
                buf=f.read(min(n,65536))
                if not buf:break
                self.wfile.write(buf);n-=len(buf)
    def route(self):
        host=f'127.0.0.1:{self.server.server_port}'
        if self.headers.get('Host')!=host or self.headers.get('Origin','http://'+host)!='http://'+host:
            return self.reply({'error':'Откройте локальный адрес приложения.'},403)
        p=urlsplit(self.path).path
        if self.command=='GET':
            if p in ('/shell.css','/shell.js'):
                mime='text/css' if p.endswith('.css') else 'text/javascript'
                return self.file(ROOT/p[1:],mime+'; charset=utf-8')
            if p in ('/auto','/connect'):return self.file(ROOT/(p[1:]+'.html'),'text/html; charset=utf-8')
            if p=='/api/auto':
                import telegram_review
                return self.reply(dict(autopilot.overview(sys.modules[__name__]),channel=CHANNEL,jobs=jobs(),ai=state()['ai'],asr=asr,
                                       voice_engine=render.speech.engine_name(),telegramReview=telegram_review.status(sys.modules[__name__])))
            if p in ('/','/research'):return self.file(ROOT/('index.html' if p=='/' else 'research.html'),'text/html; charset=utf-8')
            if p=='/api/state':return self.reply(state())
            if p.startswith('/api/job/'):return self.reply(job(p[9:]))
            if p.startswith('/api/history/'):return self.reply(get('metrics:'+job(p[13:])['id'],[]))
            m=re.fullmatch(r'/files/([0-9a-f]{32})/(film\.mp4|cover\.jpg|0[1-5]\.png|kit\.zip|social\.zip|captions\.srt)',p)
            if m:
                job_id, name = m.groups()
                j = job(job_id)
                if j['status'] != 'ready' or (name.endswith('.zip') and (not j['approved'] or j.get('rejected'))):
                    return self.reply({'error': 'Сначала проверьте и одобрите выпуск.'}, 403)
                folder = STORE / job_id
                if name == 'social.zip':
                    import social_export
                    package = folder / 'kit.zip'
                    if digest(package) != j['archive']:
                        raise ValueError('Архив изменён.')
                    with zipfile.ZipFile(package) as archive:
                        if json.loads(archive.read('scenario.json')) != j['data']:
                            raise ValueError('Сценарий изменён.')
                    data = social_export.build(folder, j['data'], expected_checksum=j['checksum'])
                    self.headers_out(len(data), 'application/zip', extra={
                        'Content-Disposition': f'attachment; filename="Kadr-social-{job_id[:8]}.zip"',
                    })
                    self.wfile.write(data)
                    return
                f = folder / name
                if name == 'kit.zip' and digest(f) != j['archive']:
                    raise ValueError('Архив изменён.')
                return self.file(f,{'.mp4':'video/mp4','.zip':'application/zip','.png':'image/png','.jpg':'image/jpeg','.srt':'text/plain; charset=utf-8'}[f.suffix])
            return self.reply({'error':'Нет такого адреса.'},404)
        if self.headers.get('X-Studio')!='1' or not p.startswith('/api/'):return self.reply({'error':'Запрос отклонён.'},403)
        n=int(self.headers.get('Content-Length','0'))
        recording = re.fullmatch(r'/api/recording/([0-9a-f]{32})',p)
        limit = 24*1024**2 if recording else 200*1024**2 if p in ('/api/transcribe','/api/clip') else 1024**2
        if not 0<n<=limit:raise ValueError('Пустой или слишком большой запрос.')
        self.connection.settimeout(180)
        if recording:
            with tempfile.TemporaryDirectory(dir=STORE) as tmp:
                source = Path(tmp)/'voice-input'
                with source.open('wb') as stream:
                    while n:
                        block=self.rfile.read(min(n,1024**2))
                        if not block:raise ValueError('Загрузка записи прервалась.')
                        stream.write(block);n-=len(block)
                return self.reply({'id':enqueue_recorded(recording[1], source)})
        if p in ('/api/transcribe','/api/clip'):
            if not ASR_SLOT.acquire(False):raise ValueError('Распознавание уже идёт.')
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    path=Path(tmp)/'recording'
                    with path.open('wb') as f:
                        while n:
                            chunk=self.rfile.read(min(n,1024**2))
                            if not chunk:raise ValueError('Загрузка прервана.')
                            f.write(chunk);n-=len(chunk)
                    if p=='/api/clip':
                        from clip import edit
                        start=float(self.headers.get('X-Start','0'))
                        duration=float(self.headers.get('X-Duration','30'))
                        if not 0<=start<=600 or not 3<=duration<=90:raise ValueError('Начало от 0 до 600 с, длительность от 3 до 90 с.')
                        info=edit(path,Path(tmp),start,duration,self.headers.get('X-Trim')=='1',self.headers.get('X-Captions')=='1')
                        self.headers_extra={'X-Cuts':str(info['cuts']),'X-Seconds':str(info['seconds'])}
                        return self.file(Path(tmp)/'film.mp4','video/mp4')
                    return self.reply({'text':transcribe(path)})
            finally:ASR_SLOT.release()
        if p=='/api/exit':
            if self.headers.get('X-Local-Pid')!=str(os.getpid()):return self.reply({'error':'Проверьте процесс.'},403)
            if Q.unfinished_tasks or autopilot.PRODUCE.locked() or any(m['status'] in ('queued','sending') for j in jobs() for m in j.get('deliveries',{}).values()):raise ValueError('Дождитесь завершения работ.')
            self.reply({'ok':True});threading.Thread(target=self.server.shutdown,daemon=True).start();return
        return self.reply(action(p[5:],json.loads(self.rfile.read(n))))
    def do_GET(self):
        try:self.route()
        except (ConnectionError,TimeoutError):pass
        except (ValueError,TypeError,OverflowError) as e:self.reply({'error':str(e)[:300]},400)
        except Exception:self.reply({'error':'Ошибка обработки. Проверьте настройки и входные данные.'},500)
    do_POST=do_GET
def serve(port=17645,launch=True):
    url=f'http://127.0.0.1:{port}/'+('' if INSTANCE else 'auto')
    try:server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    except OSError:
        if launch:
            import http.client
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
            c.request('GET','/api/state');s=json.loads(c.getresponse().read())
            if {'profile','jobs','ideas','asr'}<=s.keys() and s.get('channel')==CHANNEL:
                if INSTANCE and not (STORE/'service.pid').is_file():
                    raise SystemExit('Этот порт уже используется. Запустите канал на другом порту.')
                webbrowser.open(url);return
        raise
    import msvcrt
    process_lock=(STORE/'server.lock').open('a+b')
    process_lock.seek(0)
    try:msvcrt.locking(process_lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:
        server.server_close()
        raise SystemExit('Эта база уже открыта работающей студией.')
    init();threading.Thread(target=worker,daemon=True).start()
    autopilot.start(sys.modules[__name__])
    import telegram_review
    review_stop=telegram_review.start(sys.modules[__name__])
    (STORE/'service.pid').write_text(str(os.getpid()),encoding='ascii')
    print('Кадр — '+url+'  |  Ctrl+C для остановки',flush=True)
    if launch:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:
        review_stop.set()
        server.server_close()
        process_lock.close()
if __name__=='__main__':serve(int(os.getenv('STUDIO_PORT','17645')),'--no-browser' not in sys.argv)




