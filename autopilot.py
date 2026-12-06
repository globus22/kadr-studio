"""Persistent daily production and reviewed, destination-bound dispatch."""
import datetime as dt, os, re, time, threading, json, hashlib, shutil, tempfile, zipfile, math, uuid
from pathlib import Path
import editor, runtime
from contextlib import suppress
DEFAULT=dict(enabled=True,hour=10,limit=2,topic='both',feeds=['https://habr.com/ru/rss/hubs/artificial_intelligence/articles/?fl=ru'],voice='female',theme='alternate',presenter='stick',remote=False,targets=[],watch=True)
def now():return dt.datetime.now().astimezone()
def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def channels():
    import channels
    return channels.configured()
def settings(s):return {**DEFAULT,**s.get('auto',{})}
def event(s,text):
    with s.LOCK:s.put('events',([dict(at=now().isoformat(timespec='seconds'),text=text)]+s.get('events',[]))[:60])
def check_settings(d):
    import presenter
    v={k:d.get(k,x) for k,x in DEFAULT.items()}
    for k in ('enabled','remote','watch'):
        if type(v[k]) is not bool:raise ValueError('Некорректная настройка.')
    for k,opts in dict(topic=['both','math','ai'],voice=['male','female','silent'],theme=['alternate','paper','night'],presenter=['stick','avatar','original']).items():
        if v[k] not in opts:raise ValueError('Неверный режим.')
    for k,lo,hi in [('hour',0,23),('limit',1,8)]:
        if type(v[k])!=int or not lo<=v[k]<=hi:raise ValueError('Проверьте время или размер очереди.')
    if not isinstance(v['feeds'],list) or len(v['feeds'])>8 or any(not isinstance(u,str) or not re.fullmatch(r'https://[^\s#@]{4,490}|UC[\w-]{22}',u) for u in v['feeds']):raise ValueError('До восьми публичных HTTPS-лент или ID каналов.')
    import sources
    for feed in v['feeds']:
        if feed.startswith('https://'):sources._url(feed)
    if not isinstance(v['targets'],list) or any(not isinstance(k,str) or k not in channels() for k in v['targets']):raise ValueError('Проверьте подключения.')
    v['targets']=sorted(set(v['targets']))
    if v['remote'] and not (os.getenv('STUDIO_USE_AI')=='1' and os.getenv('OPENAI_API_KEY')):raise ValueError('Внешний сценарист не подключён.')
    if v['presenter']=='avatar' and not presenter.configured():raise ValueError('Сначала подключите личный аватар и голос.')
    return v
def overview(s):
    import presenter
    return dict(signals=[{k:a.get(k) for k in ('title','reference','score')} for a in s.get('feed-cache',[])[:6]],settings=settings(s),channels=channels(),avatar=presenter.configured(),events=s.get('events',[]),inbox=str(s.STORE/'Inbox'),next=s.get('next',[]),running=PRODUCE.locked(),last=s.get('last',''),sourceErrors=s.get('input_errors',{}))
def family(s,t):
    return 'math' if re.search(r'процент|рубл|пицц|скидк|[₽%]|выгодн|литр|килограмм|скорост|цен[уаы]|лекци|копеек',t,re.I) else 'ai'
def rank(s,arr,kind):
    # Only use a comparison within one platform. Sparse data has no influence.
    pool={}
    for j in s.jobs():
        m=j.get('metrics',{})
        if m.get('views',0)>=500 and m.get('shares') is not None and j.get('topic',family(s,j['title']))==kind:
            pool.setdefault(m.get('platform',''),[]).append((m['shares']/m['views'],j['title']))
    group=max(pool.values(),key=len,default=[])
    if len(group)<2:return arr
    best=max(group)[1]
    terms=lambda t:set(re.findall('[а-яёa-z]{4,}',t.lower()))
    return sorted(arr,key=lambda a:-len(terms(a['title'])&terms(best)))
def inputs(s,c):
    box=s.STORE/'Inbox';box.mkdir(exist_ok=True)
    if not c['watch']:return []
    entries=[]
    for p in box.iterdir():
        if p.is_symlink() or not p.is_file() or p.resolve().parent!=box.resolve():continue
        if p.suffix.lower() not in ('.txt','.md','.mp4','.mov','.webm','.mkv','.m4a','.mp3','.wav','.ogg','.flac'):continue
        st=p.stat()
        if time.time()-st.st_mtime<8 or not 0<st.st_size<=200*1024**2:continue
        k=fingerprint([p.name,st.st_mtime_ns,st.st_size])
        entries.append(dict(key=k,path=p,title=p.stem[:90],reference='Входящие · '+p.name[:200],mtime=st.st_mtime))
    return sorted(entries,key=lambda a:a['mtime'])
def catalog(s,c,live):
    rows=s.jobs()
    keys={j.get('sourceKey') for j in rows if j['status']!='error'}
    titles={j['title'].lower() for j in rows if j['status']!='error'}
    recent=[j for j in rows if j.get('automatic') and j['status']!='error']
    kind=c['topic']
    if kind=='both':kind='math' if recent and recent[0].get('topic')=='ai' else 'ai'
    errors={**s.get('input_errors',{}),**s.get('reservations',{})}
    local=[a for a in inputs(s,c) if a['key'] not in keys and a['key'] not in errors]
    def normalize(a):
        t=a['title'];ref=a.get('reference','')
        base=dict(title=t,source=a['source'],reference=ref,key=fingerprint(ref if ref.startswith('https://') else a['source'].strip()),topic=a.get('topic',family(s,t+' '+a['source'][:130])))
        if a.get('edition')=='editorial':
            base['editorial']=a
            base['key']=fingerprint(['editorial',t,a['source'].strip()])
        return base
    def eligible(items):
        return [a for a in map(normalize,items) if a['key'] not in keys and a['title'].lower() not in titles and a['key'] not in errors]
    custom=eligible(s.get('ideas',[]))
    if c['feeds'] and live and time.time()-s.get('fetched',0)>3600:
        import sources
        try:
            found=sources.discover(c)
            s.put('feed-cache',found);s.put('fetched',time.time())
            event(s,f'Найдено материалов из лент — {len(found)}.')
        except Exception:
            s.put('fetched',time.time());event(s,'Не удалось обновить ленты. Использую сохранённый план.')
    feeds=eligible([dict(row,topic='ai') if 'habr.com/ru/' in row['reference'] else row for row in s.get('feed-cache',[])] if c['feeds'] else [])
    from topics import extra
    base=eligible(extra())
    # The editorial calendar has an explicit sequence. Keep incoming user
    # materials first and only fall back to feeds after the slate is exhausted.
    planned=[item for item in base if c['topic']=='both' or item['topic']==kind]
    if planned:
        return local+custom+planned
    selected=[]
    for category in ([kind,'math' if kind=='ai' else 'ai'] if c['topic']=='both' else [kind]):
        selected.extend(rank(s,[a for a in feeds if a['topic']==category],category))
    if c['topic']=='both':
        a=[x for x in selected if x['topic']==kind];b=[x for x in selected if x['topic']!=kind]
        selected=[z for n in range(max(len(a),len(b))) for z in (a[n:n+1]+b[n:n+1])]
    return [r for r in local+custom+selected if r['key'] not in errors]
PRODUCE=threading.Lock()
def prepare(s,manual=False):
    if not PRODUCE.acquire(False):raise ValueError('Подготовка уже идёт.')
    try:
        c=settings(s)
        if not manual and not c['enabled']:return
        if shutil.disk_usage(s.STORE).free<600*1024**2:raise ValueError('Освободите место для монтажа.')
        pending=[j for j in s.jobs() if j.get('automatic') and not j.get('approved') and not j.get('rejected') and j['status']!='error']
        if len(pending)>=c['limit']:raise ValueError('Очередь заполнена. Одобрите или отклоните выпуск.')
        choices=catalog(s,c,True)
        if not choices:
            s.put('attempt',time.time()+3300)
            raise ValueError('Нужны новые источники. Добавьте материал в папку или подключите ленту.')
        a=choices[0];path=a.get('path')
        mode=c['presenter'];original=None
        authored=a.get('editorial')
        remote=c['remote'] and not authored
        paid=remote or mode=='avatar'
        if paid:
            if not manual and s.get('paid_day')==now().date().isoformat():return
            with s.LOCK:
                s.put('paid_day',now().date().isoformat())
                reservations=s.get('reservations',{})
                if a['key'] in reservations:raise ValueError('Материал уже передан на обработку.')
                reservations[a['key']]=a['title'];s.put('reservations',reservations)
                s.put('last',now().date().isoformat())
        try:
            if path:
                if path.suffix.lower() in ('.txt','.md'):
                    if path.stat().st_size>150000:raise ValueError('Слишком большой текст.')
                    src=path.read_text('utf-8-sig')
                else:
                    src=runtime.transcribe(path)
                    if mode=='original' and path.suffix.lower() in ('.mp4','.mov','.webm','.mkv'):original=path
            else:src=a['source']
            if mode=='original' and not original:mode='stick'
            src=src.strip()
            if not src or len(src)>30000:raise ValueError('Исходник пуст или длиннее 30 000 знаков.')
            profile=s.get('profile',{})
            args=(src,profile.get('style',''),profile.get('cta',''))
            if authored:
                d=editor.authored(authored, profile.get('cta',''))
            elif remote:
                if not (os.getenv('STUDIO_USE_AI')=='1' and os.getenv('OPENAI_API_KEY')):raise ValueError('Отключён внешний редактор.')
                d=editor.draft(*args)
            else:d=editor._check(editor._local(*args))
            if not path and (a['reference'] or a.get('topic')):d['title']=a['title']
            if not remote and not authored and a['reference'].startswith('https://'):
                d['post']+='\n\nИсточник: '+a['reference']
            topic=a.get('topic',family(s,src))
            theme=('paper' if topic=='math' else 'night') if c['theme']=='alternate' else c['theme']
            d.update(theme=theme,voice=c['voice'],reference=a['reference'],topic=topic)
            d=s.draftdata(d)
            d['presenter']=mode
            if settings(s)!=c:return
            if original:
                if fingerprint([original.name,original.stat().st_mtime_ns,original.stat().st_size])!=a['key']:raise ValueError('Файл изменился.')
            numerals=lambda x:set(re.findall(r'\d+(?:[.,]\d+)?',x))
            additions=numerals(' '.join(q['text'] for q in d['scenes']))-numerals(src)
            notes=[]
            if additions:notes.append('Сверьте новые числа: '+', '.join(sorted(additions))[:150])
            if path and path.suffix.lower() not in ('.txt','.md'):notes.append('Проверьте имена и числа после распознавания речи.')
            if a['reference'].startswith('https://'):notes.append('Проверьте факты, авторство и права по ссылке на источник.')
            i=s.enqueue(d,automatic=True,sourceKey=a['key'],topic=topic,review=notes,original=original.name if original else None)
        except Exception:
            if paid or path or a['reference'].startswith('https://'):
                errs=s.get('input_errors',{});errs[a['key']]=a['title'];s.put('input_errors',errs)
            raise
        s.put('last',now().date().isoformat())
        s.put('next',[x['title'] for x in choices[1:5]])
        event(s,'Запущена сборка «'+d['title']+'».')
        return i
    finally:PRODUCE.release()


def set_delivery(s,i,k,**v):
    with s.LOCK:
        m=s.job(i).get('deliveries',{})
        m[k]={**m.get(k,{}),**v}
        s.update(i,deliveries=m)
def recover(s):
    for j in s.jobs():
        for k,m in j.get('deliveries',{}).items():
            if m['status']=='sending':set_delivery(s,j['id'],k,status='unknown')
            elif k in NETWORKS and m['status']=='sent' and not (m.get('verifiedAt') and m.get('visibility')=='public'):
                set_delivery(s,j['id'],k,status='verifying',nextCheckAt=0)

# Only reads may be retried. A durable remote ID is never sent back to the uploader.
NETWORKS={'telegram':'Telegram','telegram_cards':'Telegram','telegram_post':'Telegram',
          'instagram':'Instagram','instagram_cards':'Instagram','threads':'Threads','vk':'VK','youtube':'YouTube'}
YT_DELAYS=(30,60,120,240,480,900,1800)
_VERIFY_ACTIVE=set()
def _yt_route(label):
    match=re.fullmatch(r'YouTube · (UC[A-Za-z0-9_-]{22}) · (?:public|private|unlisted)',label or '')
    return match.group(1) if match else None

def verify_youtube(s,i,force=False):
    return verify_delivery(s,i,'youtube',force)

def _same_route(k,saved,current):
    if not saved or not current:return False
    if k=='youtube':return bool(_yt_route(saved)) and _yt_route(saved)==_yt_route(current)
    if k=='threads' and saved.endswith(' · цепочка'):
        return saved.removesuffix(' · цепочка')+' · вопрос и ответ'==current
    return saved==current

def verify_delivery(s,i,k,force=False):
    import channels as ch
    if k not in NETWORKS:return
    key=(i,k)
    with s.LOCK:
        j=s.job(i);m=j.get('deliveries',{}).get(k,{})
        if key in _VERIFY_ACTIVE:return
        if m.get('status')=='verifying':
            if not force and (m.get('nextCheckAt') or 0)>time.time():return
        elif m.get('status')=='not_public':
            if not force:return
        elif m.get('status')!='sent' or (m.get('verifiedAt') and m.get('visibility')=='public'):return
        _VERIFY_ACTIVE.add(key)
    try:
        vid=str(m.get('id') or '')
        state='unknown';url=None
        try:
            if vid and _same_route(k,m.get('label'),channels().get(k)):
                if k=='youtube':
                    if re.fullmatch(r'[A-Za-z0-9_-]{11}',vid):state=ch.youtube_visibility(vid)
                else:
                    result=ch.social_visibility(k,vid,parts=m.get('parts'),thread=j.get('data',{}).get('thread'))
                    if isinstance(result,dict):
                        state=result.get('visibility');url=result.get('url')
                    else:state=result
        except Exception:state='unknown'
        if state not in ('public','private','unlisted','processing','failed','unknown'):state='unknown'
        attempt=m.get('verificationAttempts',0)+1
        stamp=now().isoformat(timespec='seconds')
        fields=dict(visibility=state,checkedAt=stamp,verificationAttempts=attempt,nextCheckAt=None)
        message=None;name=NETWORKS[k]
        if state=='public':
            fields.update(status='sent',verifiedAt=stamp)
            if isinstance(url,str) and url.startswith('https://'):fields['url']=url
            message=name+' · Открытый доступ подтверждён'
        elif state=='failed' or attempt>len(YT_DELAYS) or m['status']=='not_public':
            fields.update(status='not_public')
            message=name+' · '+{'private':'Ограниченный доступ','unlisted':'Доступ только по ссылке',
                'processing':'Обработка ещё не завершена','failed':'Ошибка обработки публикации',
                'unknown':'Не удалось подтвердить открытый доступ'}[state]+'. Проверьте '+('YouTube Studio' if k=='youtube' else 'публикацию на площадке')
        else:
            fields.update(status='verifying',nextCheckAt=time.time()+YT_DELAYS[attempt-1])
            if attempt==1:message=name+' · Проверяем открытый доступ'
        with s.LOCK:
            current=s.job(i).get('deliveries',{}).get(k,{})
            if any(current.get(field)!=m.get(field) for field in ('id','parts','label','status','approvedAt','verificationAttempts')):return
            set_delivery(s,i,k,**fields)
            if message:event(s,message+' · '+j['title'])
    finally:
        with s.LOCK:_VERIFY_ACTIVE.discard(key)

def approve(s,d):
    import channels as ch
    targets=d.get('targets')
    if d.get('confirm') is not True or not isinstance(targets,dict):raise ValueError('Выберите площадки и одобрите выпуск.')
    with s.LOCK:
        j=s.job(d.get('id'));i=j['id'];f=s.STORE/i
        if j['status']!='ready' or j.get('rejected') or j.get('archive')!=d.get('archive'):raise ValueError('Проверьте актуальную версию выпуска.')
        if any(row.get('recordedFrom')==i and row['status'] in ('queued','rendering') for row in s.jobs()):
            raise ValueError('Дождитесь сборки новой версии с записью диктора.')
        if s.digest(f/'kit.zip')!=j['archive'] or s.digest(f/'film.mp4')!=j['checksum']:raise ValueError('Файлы изменены. Подготовьте новую версию.')
        with zipfile.ZipFile(f/'kit.zip') as pkg:
            if json.loads(pkg.read('scenario.json'))!=j['data']:raise ValueError('Сценарий изменён.')
            for n in range(1,6):
                name=f'0{n}.png'
                if hashlib.sha256(pkg.read(name)).hexdigest()!=s.digest(f/name):raise ValueError('Карточки изменены. Пересоберите выпуск.')
        routes=channels();m=j.get('deliveries',{})
        for k,label in targets.items():
            if k not in routes or routes[k]!=label:raise ValueError('Подключение изменилось. Обновите список.')
            if (k in m and m[k]['status']!='blocked') or (k=='telegram' and j.get('publication')):raise ValueError('Повторная отправка заблокирована.')
            ch.preflight(k,f,j['data'])
            m[k]=dict(status='queued',label=label,checksum=j['archive'],dataHash=fingerprint(j['data']),approvedAt=now().isoformat())
        s.update(i,approved=True,deliveries=m)
    event(s,'Одобрен выпуск «'+j['title']+'». Направлений отправки — '+str(len(targets))+'.')
    DISPATCH.set()
DISPATCH=threading.Event()
def send(s,i,k):
    import channels as ch
    with s.LOCK:
        j=s.job(i);m=j.get('deliveries',{}).get(k,{})
        if m.get('status')!='queued' or not j['approved'] or j.get('rejected'):return
        set_delivery(s,i,k,status='sending')
    sent=False
    try:
        if channels().get(k)!=m['label'] or m['dataHash']!=fingerprint(j['data']):raise ValueError()
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            pkg=folder/'kit.zip';shutil.copyfile(s.STORE/i/'kit.zip',pkg)
            if s.digest(pkg)!=m['checksum']:raise ValueError()
            with zipfile.ZipFile(pkg) as z:
                for name in ['film.mp4']+[f'0{n}.png' for n in range(1,6)]:z.extract(name,folder)
                if json.loads(z.read('scenario.json'))!=j['data']:raise ValueError()
            ch.preflight(k,folder,j['data'])
            sent=True
            result=ch.publish(k,folder,j['data'])
            if not result.get('id'):raise ValueError()
            set_delivery(s,i,k,status='verifying' if k in NETWORKS else 'sent',
                         id=str(result['id']),url=result.get('url',''),at=now().isoformat(),
                         **({'parts':result['parts']} if result.get('parts') else {}))
        if k in NETWORKS:
            verify_delivery(s,i,k)
            return
        event(s,'Отправлено · '+m['label']+' · '+j['title'])
    except Exception:
        if s.job(i)['deliveries'][k]['status'] in ('sent','verifying','not_public'):return
        set_delivery(s,i,k,status='unknown' if sent else 'blocked')
        event(s,('Статус неизвестен. Проверьте площадку · ' if sent else 'Проверка перед отправкой не прошла · ')+m['label'])
def dispatch(s):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=3) as pool:
        while True:
            DISPATCH.wait(30);DISPATCH.clear()
            try:
                jobs=list(reversed(s.jobs()))
                for j in jobs:
                    fs=[pool.submit(send,s,j['id'],k) for k,v in j.get('deliveries',{}).items() if v['status']=='queued']
                    for f in fs:f.result()
                for j in jobs:
                    checks=[pool.submit(verify_delivery,s,j['id'],k) for k,v in j.get('deliveries',{}).items()
                            if v['status']=='verifying' and k in NETWORKS]
                    for f in checks:f.result()
            except Exception:event(s,'Проверьте состояние очереди доставки.')
REFRESH=threading.Lock()
def refresh(s):
    import channels as ch
    if not REFRESH.acquire(False):return
    try:
        count=0;routes=channels()
        jobs=s.jobs()
        for j in jobs:
            for k,m in j.get('deliveries',{}).items():
                if k in NETWORKS and (m['status']=='not_public' or
                        (m['status']=='sent' and not (m.get('verifiedAt') and m.get('visibility')=='public'))):
                    verify_delivery(s,j['id'],k,force=True)
        for j in jobs[:100]:
            for k,m in j.get('deliveries',{}).items():
                if m['status']!='sent' or k.startswith('telegram'):continue
                if k in NETWORKS and not (m.get('verifiedAt') and m.get('visibility')=='public'):continue
                if not _same_route(k,m['label'],routes.get(k)):continue
                try:
                    raw=ch.metrics(k,m['id'])
                    vals={x:y for x,y in raw.items() if x in ('views','shares','leads','retention') and type(y) in (float,int) and math.isfinite(y) and y>=0}
                    if not vals:continue
                    stamp=now().isoformat(timespec='seconds')
                    i=j['id'];set_delivery(s,i,k,metrics=vals,measuredAt=stamp)
                    with s.LOCK:
                        key='metrics:'+i
                        s.put(key,(s.get(key,[])+[dict(vals,platform=k,at=stamp)])[-500:])
                        if 'views' in vals and 'shares' in vals:
                            s.update(i,metrics={**dict(retention=None,leads=None),**vals,'platform':k})
                    count+=1
                except Exception:event(s,'Статистика пока недоступна · '+m['label'])
        s.put('measured',time.time())
        event(s,'Собрано срезов статистики — '+str(count)+'.')
    finally:REFRESH.release()
def produce_safe(s,manual):
    try:prepare(s,manual)
    except ValueError as e:event(s,str(e)[:200] if not re.search(r'http|[\\/]',str(e)) else 'Проверьте входной материал.')
    except Exception:event(s,'Сбой подготовки. Проверьте настройки и входящие файлы.')
def clock(s):
    while True:
        try:
            c=settings(s);t=now()
            if c['enabled']:
                if time.time()-s.get('measured',0)>21600 and channels():
                    threading.Thread(target=refresh,args=(s,),daemon=True).start()
                due=t.hour>=c['hour'] and s.get('last')!=t.date().isoformat()
                seen={j.get('sourceKey') for j in s.jobs()}|set(s.get('input_errors',{}))|set(s.get('reservations',{}))
                incoming=any(a['key'] not in seen for a in inputs(s,c))
                full=sum(1 for j in s.jobs() if j.get('automatic') and not j.get('approved') and not j.get('rejected') and j['status']!='error')>=c['limit']
                if not full and (due or incoming) and time.time()-s.get('attempt',0)>120 and not PRODUCE.locked():
                    s.put('attempt',time.time());produce_safe(s,False)
        except Exception:event(s,'Не удалось обновить автоматический план.')
        time.sleep(30)
def start(s):
    (s.STORE/'Inbox').mkdir(exist_ok=True);recover(s)
    DISPATCH.set()
    for fn in (dispatch,clock):threading.Thread(target=fn,args=(s,),daemon=True).start()
def action(s,name,d):
    if name=='settings':
        c=check_settings(d)
        with s.LOCK:
            if settings(s)['feeds']!=c['feeds']:s.put('feed-cache',[]);s.put('fetched',0)
            s.put('auto',c);s.put('attempt',0)
        event(s,'Обновлён режим подготовки выпусков.')
    elif name=='run':
        if sum(1 for j in s.jobs() if j.get('automatic') and not j.get('approved') and not j.get('rejected') and j['status']!='error')>=settings(s)['limit']:
            raise ValueError('Очередь заполнена. Одобрите или отклоните выпуск.')
        if PRODUCE.locked():raise ValueError('Подготовка уже выполняется.')
        threading.Thread(target=produce_safe,args=(s,True),daemon=True).start()
    elif name=='approve':approve(s,d)
    elif name=='retry':s.put('input_errors',{});s.put('attempt',0)
    elif name=='refresh':threading.Thread(target=refresh,args=(s,),daemon=True).start()
    elif name=='reject':
        with s.LOCK:
            j=s.job(d.get('id'))
            if j.get('approved') or j['status']!='ready':raise ValueError('Выпуск нельзя отклонить.')
            s.update(j['id'],rejected=True)
    elif name=='resolve':
        with s.LOCK:
            j=s.job(d.get('id'));k=s.txt(d,'slug',40);x=s.txt(d,'externalId',120)
            if j.get('deliveries',{}).get(k,{}).get('status')!='unknown' or not re.fullmatch(r'[-\w.]+',x):raise ValueError('Укажите ID фактической публикации.')
            if k in NETWORKS:
                if k=='youtube' and not re.fullmatch(r'[A-Za-z0-9_-]{11}',x):raise ValueError('Проверьте ID видео на YouTube.')
                set_delivery(s,j['id'],k,status='verifying',id=x,url='https://youtu.be/'+x if k=='youtube' else '',at=now().isoformat())
                DISPATCH.set()
            else:set_delivery(s,j['id'],k,status='sent',id=x,at=now().isoformat())
    else:raise ValueError('Нет такого действия.')
    return {'ok':True}

