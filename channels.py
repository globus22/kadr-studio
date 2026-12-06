"""Destination adapters. Call only after a durable, per-version approval.
No automatic retries of writes. Exceptions after dispatch mean unknown/partial delivery.
"""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlencode, urlsplit, quote
import hashlib, hmac, http.client, io, json, os, re, time, uuid
import integrations
import threads_copy
import vk_auth

def env(k, default=''):
    return os.getenv(k, default).strip()

def digits(s):
    if not re.fullmatch(r'[1-9][0-9]{0,29}', str(s)):
        raise ValueError('Некорректный идентификатор площадки.')
    return str(s)

def configured():
    """Configuration only. Network rights and token expiration are checked by providers."""
    out={}
    chat=env('TELEGRAM_CHAT_ID')
    if integrations.telegram() and re.fullmatch(r'(-?[1-9][0-9]{0,19}|@[A-Za-z0-9_]{5,32})',chat):
        for k,v in [('telegram','видео'),('telegram_post','пост'),('telegram_cards','5 карточек')]:
            out[k]=f'Telegram · {chat} · {v}'
    yt=env('YOUTUBE_CHANNEL_ID')
    privacy=env('YOUTUBE_PRIVACY','private')
    if (re.fullmatch(r'UC[A-Za-z0-9_-]{22}',yt) and privacy in ('private','public','unlisted')
        and (env('YOUTUBE_ACCESS_TOKEN') or all(env('YOUTUBE_'+k) for k in ('CLIENT_ID','CLIENT_SECRET','REFRESH_TOKEN')))):
        out['youtube']=f'YouTube · {yt} · {privacy}'
    for slug,prefix in [('vk','VK_GROUP'),('instagram','INSTAGRAM_USER'),('threads','THREADS_USER')]:
        account=env(prefix+'_ID')
        has_token = env(slug.upper()+'_ACCESS_TOKEN') or (slug=='vk' and env(vk_auth.SESSION))
        if has_token and re.fullmatch(r'[1-9][0-9]{0,29}',account):
            if slug=='vk':out[slug]=f'VK · клуб {account} · видео и запись на стене'
            if slug=='threads':out[slug]=f'Threads · {account} · вопрос и ответ'
            if slug=='instagram':
                out[slug]=f'Instagram · {account} · Reels'
                bucket=env('KADR_S3_BUCKET')
                if (re.fullmatch(r'[a-z0-9][a-z0-9-]{1,61}[a-z0-9]',bucket)
                    and re.fullmatch(r'[a-z]{2}-[a-z]+-[0-9]',env('KADR_S3_REGION'))
                    and all(env('KADR_S3_'+k) for k in ('ACCESS_KEY_ID','SECRET_ACCESS_KEY'))):
                    out['instagram_cards']=f'Instagram · {account} · карусель через AWS S3 · {bucket}'
    return out

def preflight(slug,folder,data):
    if slug not in configured():raise ValueError('Площадка не подключена.')
    if slug in ('telegram','vk','youtube','instagram'):
        path=Path(folder)/'film.mp4'
        if not path.is_file() or not 0<path.stat().st_size<=(49_000_000 if slug=='telegram' else 200_000_000):
            raise ValueError('Проверьте наличие и размер ролика.')
    if slug in ('instagram_cards','telegram_cards'):
        for i in range(1,6):
            p=Path(folder)/f'{i:02}.png'
            if not p.is_file() or not 0<p.stat().st_size<=9_900_000:raise ValueError('Нужны пять карточек до 9,9 МБ каждая.')
    if slug=='threads':threads_copy.parts(data['thread'])
    if slug=='telegram_post' and len(data['post'])>4096:raise ValueError('Лимит Telegram — 4096 знаков.')
    if slug=='youtube' and (len(data['post'].encode())>5000 or any(c in (data['title']+data['post']) for c in '<>')):
        raise ValueError('YouTube — описание до 5000 байт, без знаков угловых скобок.')
    if slug=='instagram_cards' and len(data['post'])>2200:raise ValueError('Сократите подпись карусели до 2200 символов.')

def _http(host,path,verb='GET',body=None,headers=None,*,raw=False):
    # No redirection, explicit HTTPS and bounded responses. Never return raw errors.
    c=http.client.HTTPSConnection(host,timeout=120)
    try:
        c.request(verb,path,body=body,headers=headers or {})
        r=c.getresponse()
        buf=r.read(2_000_001)
        if not 200<=r.status<300 or len(buf)>2_000_000:raise RuntimeError()
        if raw:return dict(r.getheaders())
        obj=json.loads(buf)
        if not isinstance(obj,dict) or 'error' in obj or obj.get('ok') is False:raise RuntimeError()
        return obj
    finally:c.close()

def _form(host,path,body,auth=None):
    headers={'Content-Type':'application/x-www-form-urlencoded'}
    if auth:headers['Authorization']='Bearer '+auth
    return _http(host,path,'POST',urlencode(body).encode(),headers)

def _multi(host,path,fields,files):
    sep=uuid.uuid4().hex
    parts=[]
    for k,v in fields.items():
        parts.append(f'--{sep}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for key,file,mime in files:
        parts.extend([f'--{sep}\r\nContent-Disposition: form-data; name="{key}"; filename="{file.name}"\r\nContent-Type: {mime}\r\n\r\n'.encode(),file.read_bytes(),b'\r\n'])
    return _http(host,path,'POST',b''.join(parts)+f'--{sep}--\r\n'.encode(),{'Content-Type':'multipart/form-data; boundary='+sep})

def _telegram(slug,folder,data):
    chat=env('TELEGRAM_CHAT_ID')
    target='/bot'+env('TELEGRAM_BOT_TOKEN')+'/'
    if slug=='telegram':
        mid=integrations.send_video(folder/'film.mp4',data['title'])
    elif slug=='telegram_post':
        mid=_form('api.telegram.org',target+'sendMessage',dict(chat_id=chat,text=data['post'],link_preview_options='{"is_disabled":true}'))['result']['message_id']
    else:
        media=[dict(type='photo',media=f'attach://photo{i}') for i in range(1,6)]
        media[0]['caption']=data['title']
        album=_multi('api.telegram.org',target+'sendMediaGroup',dict(chat_id=chat,media=json.dumps(media)),
                   [(f'photo{i}',folder/f'{i:02}.png','image/png') for i in range(1,6)])['result']
        mid=album[0]['message_id']
    mid=digits(mid)
    result=dict(id=mid,url=f'https://t.me/{chat[1:]}/{mid}' if chat.startswith('@') else '')
    if slug=='telegram_cards':result['parts']=[digits(x['message_id']) for x in album]
    return result

def _yt_token():
    if all(env('YOUTUBE_'+k) for k in ('CLIENT_ID','CLIENT_SECRET','REFRESH_TOKEN')):
        return _form('oauth2.googleapis.com','/token',dict(grant_type='refresh_token',client_id=env('YOUTUBE_CLIENT_ID'),
           client_secret=env('YOUTUBE_CLIENT_SECRET'),refresh_token=env('YOUTUBE_REFRESH_TOKEN')))['access_token']
    return env('YOUTUBE_ACCESS_TOKEN')

def youtube_visibility(vid):
    """Check the uploaded video as owner, then verify its public metadata anonymously."""
    channel = env('YOUTUBE_CHANNEL_ID')
    if not isinstance(vid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{11}', vid):
        return 'unknown'
    if not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', channel):
        return 'unknown'
    try:
        token = _yt_token()
        if not token:
            return 'unknown'
        query = urlencode({'part': 'snippet,status', 'id': vid,
                           'fields': 'items(id,snippet/channelId,status(uploadStatus,privacyStatus,publishAt))'})
        result = _http('www.googleapis.com', '/youtube/v3/videos?' + query,
                       headers={'Authorization': 'Bearer ' + token})
        video, = result['items']
        if video['id'] != vid or video['snippet']['channelId'] != channel:
            return 'unknown'
        status = video['status']
        upload = status['uploadStatus']
        if upload in ('failed', 'rejected', 'deleted'):
            return 'failed'
        if upload == 'uploaded':
            return 'processing'
        if upload != 'processed':
            return 'unknown'
        privacy = status['privacyStatus']
        if privacy in ('private', 'unlisted'):
            return privacy
        if privacy != 'public' or status.get('publishAt'):
            return 'unknown'

        # oEmbed can also return unlisted videos, so both checks are required.
        query = urlencode({'url': 'https://www.youtube.com/watch?v=' + vid, 'format': 'json'})
        embed = _http('www.youtube.com', '/oembed?' + query)
        if embed.get('type') != 'video' or embed.get('provider_name') != 'YouTube':
            return 'unknown'
        if re.search(r'https://www\.youtube\.com/embed/' + re.escape(vid) + r'(?=[?"\'&])', embed['html']):
            return 'public'
    except Exception:
        # Keep a transient provider error pending and never expose OAuth details.
        return 'unknown'
    return 'unknown'

def _youtube(folder,data):
    headers={'Authorization':'Bearer '+_yt_token()}
    owner=_http('www.googleapis.com','/youtube/v3/channels?mine=true&part=id',headers=headers)['items']
    if [v['id'] for v in owner]!=[env('YOUTUBE_CHANNEL_ID')]:raise RuntimeError()
    path=folder/'film.mp4'
    size=str(path.stat().st_size)
    meta={'snippet':{'title':data['title'],'description':data['post']},'status':{'privacyStatus':env('YOUTUBE_PRIVACY','private')}}
    res=_http('www.googleapis.com','/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status&notifySubscribers=false','POST',
         json.dumps(meta).encode(),{**headers,'Content-Type':'application/json','X-Upload-Content-Length':size,'X-Upload-Content-Type':'video/mp4'},raw=True)
    where=urlsplit({k.lower():v for k,v in res.items()}['location'])
    if where.scheme!='https' or where.netloc not in ('www.googleapis.com','youtube.googleapis.com') or not where.path.startswith('/upload/'):raise RuntimeError()
    with path.open('rb') as src:
        obj=_http(where.netloc,where.path+'?'+where.query,'PUT',src,{**headers,'Content-Type':'video/mp4','Content-Length':size})
    vid=obj['id']
    if not re.fullmatch(r'[\w-]{11}',vid,re.ASCII):raise RuntimeError()
    return dict(id=vid,url='https://youtu.be/'+vid)

def _vk(method,**opts):
    return _form('api.vk.ru','/method/'+method,dict(v='5.199',access_token=vk_auth.current_token(),**opts))['response']

def _vkwall(folder,data):
    gid=env('VK_GROUP_ID')
    v=_vk('video.save',group_id=gid,name=data['title'],wallpost=0,privacy_view='all',is_private=0)
    dest=urlsplit(v['upload_url'])
    if (dest.scheme!='https' or not re.fullmatch(r'(?:[\w-]+\.)+(?:vk\.com|vk\.ru|vkuserlive\.net|userapi\.com|vkvideo\.ru)',dest.netloc,re.ASCII)
        or str(v['owner_id'])!='-'+gid):raise RuntimeError()
    upload=_multi(dest.hostname,dest.path+'?'+dest.query,{},[('video_file',folder/'film.mp4','video/mp4')])
    vid=digits(v['video_id'])
    if str(upload.get('video_id',vid))!=vid:raise RuntimeError()
    post=_vk('wall.post',owner_id='-'+gid,from_group=1,message=data['post'],attachments=f'video-{gid}_{vid}',guid=uuid.uuid4().hex)
    key='-'+gid+'_'+digits(post['post_id'])
    return dict(id=key,url='https://vk.ru/wall'+key,parts=[key,vid])


def _s3(verb,key,payload=None):
    """AWS SigV4, private bucket. Short-lived capability URL for Meta, never logged."""
    bucket=env('KADR_S3_BUCKET')
    region=env('KADR_S3_REGION')
    host=f'{bucket}.s3.{region}.amazonaws.com'
    when=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    scope=when[:8]+'/'+region+'/s3/aws4_request'
    sig='AWS4-HMAC-SHA256'
    q={'X-Amz-Algorithm':sig,'X-Amz-Credential':env('KADR_S3_ACCESS_KEY_ID')+'/'+scope,'X-Amz-Date':when,
       'X-Amz-Expires':'900','X-Amz-SignedHeaders':'host'}
    query=urlencode(sorted(q.items()),quote_via=quote)
    canonical='\n'.join((verb,key,query,'host:'+host+'\n','host','UNSIGNED-PAYLOAD'))
    tosign='\n'.join((sig,when,scope,hashlib.sha256(canonical.encode()).hexdigest()))
    mac=('AWS4'+env('KADR_S3_SECRET_ACCESS_KEY')).encode()
    for value in [when[:8],region,'s3','aws4_request',tosign]:
        mac=hmac.new(mac,value.encode(),hashlib.sha256).digest()
    target=key+'?'+query+'&X-Amz-Signature='+mac.hex()
    if verb=='GET':return 'https://'+host+target
    _http(host,target,verb,payload,{'Content-Type':'image/jpeg'} if payload else {},raw=True)

def _graph(slug):
    if slug=='threads':return ('graph.threads.com','/v1.0/',env('THREADS_ACCESS_TOKEN'),env('THREADS_USER_ID'))
    return ('graph.facebook.com','/v23.0/',env('INSTAGRAM_ACCESS_TOKEN'),env('INSTAGRAM_USER_ID'))

def _ig_ready(ids):
    host,base,token,_=_graph('instagram')
    pending=set(ids)
    for _ in range(6):
        for key in tuple(pending):
            state=_http(host,base+key+'?fields=status_code',headers={'Authorization':'Bearer '+token})['status_code']
            if state=='FINISHED':pending.remove(key)
            elif state!='IN_PROGRESS':raise RuntimeError()
        if not pending:return
        time.sleep(60)
    raise RuntimeError()

def _instagram(slug,folder,data):
    host,base,token,account=_graph(slug)
    def create(**kw):
        return digits(_form(host,base+account+'/media',kw,token)['id'])
    if slug=='instagram':
        container=create(media_type='REELS',upload_type='resumable',caption=data['title'])
        path=folder/'film.mp4'
        size=str(path.stat().st_size)
        with path.open('rb') as src:
            reply=_http('rupload.facebook.com','/ig-api-upload'+base+container,'POST',src,
                    {'Authorization':'OAuth '+token,'file_size':size,'offset':'0','Content-Length':size,'Content-Type':'application/octet-stream'})
        if not reply.get('success'):raise RuntimeError()
    else:
        from PIL import Image
        keys=[];children=[]
        try:
            for i in range(1,6):
                key='/kadr/'+uuid.uuid4().hex+'.jpg'
                keys.append(key)
                with Image.open(folder/f'{i:02}.png') as im:
                    buf=io.BytesIO()
                    im.convert('RGB').save(buf,'JPEG',quality=94)
                _s3('PUT',key,buf.getvalue())
                children.append(create(image_url=_s3('GET',key),is_carousel_item='true'))
            _ig_ready(children)
            container=create(media_type='CAROUSEL',children=','.join(children),caption=data['post'])
        finally:
            for key in keys:
                try:_s3('DELETE',key)
                except Exception:pass  # bucket lifecycle is a second cleanup mechanism
    _ig_ready([container])
    key=digits(_form(host,base+account+'/media_publish',{'creation_id':container},token)['id'])
    return dict(id=key,url='')

def _threads(data):
    question, answer = threads_copy.parts(data['thread'])
    host,base,token,account=_graph('threads')

    def send(payload):
        cid=digits(_form(host,base+account+'/threads',payload,token)['id'])
        time.sleep(30)
        return digits(_form(host,base+account+'/threads_publish',{'creation_id':cid},token)['id'])

    first=send(dict(media_type='TEXT',text=question))
    reply=send(dict(media_type='TEXT',text=answer,reply_to_id=first))
    return dict(id=first,url='',parts=[first,reply])

def _guest_html(host,path):
    conn=http.client.HTTPSConnection(host,timeout=15)
    try:
        conn.request('GET',path,headers={'Accept':'text/html','User-Agent':'KadrStudio/1.0'})
        r=conn.getresponse()
        if r.status!=200:return ''
        return r.read(2000000).decode('utf-8','replace')
    finally:conn.close()

def _telegram_visibility(slug,mid,parts):
    from html.parser import HTMLParser
    chat=env('TELEGRAM_CHAT_ID')
    mid=digits(mid)
    target='/bot'+env('TELEGRAM_BOT_TOKEN')+'/getChat'
    info=_form('api.telegram.org',target,dict(chat_id=chat))['result']
    username=info.get('username','')
    if info['type']!='channel':return 'unknown'
    if chat.startswith('@'):
        if chat[1:].lower()!=username.lower():return 'unknown'
    elif str(info['id'])!=chat:return 'unknown'
    if not username:return 'private'
    if not re.fullmatch(r'[A-Za-z0-9_]{5,32}',username):return 'unknown'
    ids=[mid]
    if slug=='telegram_cards':
        if not isinstance(parts,list) or len(parts)!=5:return 'unknown'
        ids=[digits(x) for x in parts]
        if len(set(ids))!=5 or ids[0]!=mid:return 'unknown'
    class Widget(HTMLParser):
        def __init__(self):
            super().__init__()
            self.posts=set();self.video=False;self.classes=set()
        def handle_starttag(self,tag,attrs):
            a=dict(attrs)
            if a.get('data-post'):self.posts.add(a['data-post'].lower())
            self.classes.update((a.get('class') or '').split())
            if tag=='video' and (a.get('src') or '').startswith('https://'):self.video=True
    for key in ids:
        path=username+'/'+key
        w=Widget()
        w.feed(_guest_html('t.me','/'+path+'?embed=1&single=1'))
        if path.lower() not in w.posts:return 'unknown'
        if slug=='telegram' and not w.video:return 'unknown'
        if slug=='telegram_post' and 'tgme_widget_message_text' not in w.classes:return 'unknown'
        if slug=='telegram_cards' and 'tgme_widget_message_photo_wrap' not in w.classes:return 'unknown'
    return dict(visibility='public',url=f'https://t.me/{username}/{mid}')

def _vk_visibility(key,parts):
    gid=digits(env('VK_GROUP_ID'))
    if not re.fullmatch('-'+gid+r'_[1-9]\d*',key):return 'unknown'
    response=_vk('groups.getById',group_ids=gid,fields='is_closed')
    group,=response['groups'] if isinstance(response,dict) else response
    if str(group['id'])!=gid or group.get('deactivated'):return 'unknown'
    if group['is_closed']!=0:return 'private'
    response=_vk('wall.getById',posts=key)
    post,=response['items'] if isinstance(response,dict) else response
    if str(post['owner_id'])+'_'+str(post['id'])!=key or post.get('post_type')!='post':return 'unknown'
    if post.get('friends_only') or post.get('is_donut') or post.get('donut',{}).get('is_donut'):return 'private'
    video,=[a['video'] for a in post['attachments'] if a['type']=='video']
    vid=digits(video['id'])
    if str(video['owner_id'])!='-'+gid or (parts is not None and parts!=[key,vid]):return 'unknown'
    vkid='-'+gid+'_'+vid
    item,=_vk('video.get',videos=vkid,extended=1)['items']
    if str(item['owner_id'])+'_'+str(item['id'])!=vkid:return 'unknown'
    if item.get('processing') or item.get('converting'):return 'processing'
    if item.get('is_private') or item.get('content_restricted'):return 'private'
    if item.get('privacy_view',{}).get('category')!='all':return 'unknown'
    # Reject anonymous login stubs even when a signed-in admin sees the post.
    page=_guest_html('vk.ru','/wall'+key)
    if 'wall'+key not in page or 'video'+vkid not in page:return 'unknown'
    return dict(visibility='public',url='https://vk.ru/wall'+key)

def social_visibility(slug,id,*,parts=None,thread=None):
    """Read-only verification. Never retry a write to resolve an ambiguous response."""
    try:
        if slug not in configured():return 'unknown'
        if slug.startswith('telegram'):return _telegram_visibility(slug,id,parts)
        if slug=='vk':return _vk_visibility(id,parts)
        if slug=='threads':return _threads_visibility(id,parts,thread)
        if slug.startswith('instagram'):return _instagram_visibility(slug,id)
        if slug=='youtube':return youtube_visibility(id)
    except Exception:pass
    return 'unknown'

def publish(slug,folder,data):
    """Public boundary. All exceptions are deliberately scrubbed. Never replay a failure."""
    preflight(slug,folder,data)
    folder=Path(folder)
    try:
        if slug.startswith('telegram'):return _telegram(slug,folder,data)
        if slug=='youtube':return _youtube(folder,data)
        if slug=='vk':return _vkwall(folder,data)
        if slug.startswith('instagram'):return _instagram(slug,folder,data)
        if slug=='threads':return _threads(data)
    except Exception:pass
    raise RuntimeError('Результат не подтверждён. Проверьте площадку вручную, возможна частичная публикация.')

def metrics(slug,id):
    """Public aggregate counts only. Telegram has no views endpoint in the Bot API."""
    if slug not in configured() or slug.startswith('telegram'):return {}
    try:
        if slug=='youtube':
            if not re.fullmatch(r'[\w-]{11}',id,re.ASCII):return {}
            headers={'Authorization':'Bearer '+_yt_token()}
            result=_http('www.googleapis.com','/youtube/v3/videos?part=snippet,statistics&id='+id,headers=headers)['items'][0]
            if result['snippet']['channelId']!=env('YOUTUBE_CHANNEL_ID'):return {}
            counts={'views':int(result['statistics']['viewCount'])}
            if 'publishedAt' in result['snippet'] and env('YOUTUBE_ANALYTICS')=='1':
                # Analytics dates are Pacific days. Include the preceding day at the UTC boundary.
                since=datetime.fromisoformat(result['snippet']['publishedAt']).date()-timedelta(days=1)
                query=urlencode(dict(ids='channel==MINE',startDate=since.isoformat(),endDate=datetime.now(timezone.utc).date().isoformat(),
                                     metrics='shares,averageViewPercentage',filters='video=='+id))
                try:
                    row=_http('youtubeanalytics.googleapis.com','/v2/reports?'+query,headers=headers)['rows'][0]
                    counts['shares']=int(row[0])
                    if 0<=float(row[1])<=100:counts['retention']=float(row[1])
                except Exception:pass  # No Analytics permission or data yet. Do not manufacture zeros.
            return counts
        if slug=='vk':
            if not re.fullmatch('-'+env('VK_GROUP_ID')+r'_[0-9]+',id):return {}
            r=_vk('wall.getById',posts=id)
            post=(r['items'] if isinstance(r,dict) else r)[0]
            return {k:int(post[a]['count']) for k,a in [('views','views'),('shares','reposts')] if 'count' in post.get(a,{})}
        if slug in ('threads','instagram','instagram_cards'):
            host,base,token,_=_graph(slug)
            path=base+digits(id)+'/insights?metric='
            result={}
            for metric in ('views','shares'):
                try:
                    values=_http(host,path+metric,headers={'Authorization':'Bearer '+token})['data']
                    result[metric]=int(next(v for v in values if v['name']==metric)['values'][0]['value'])
                except Exception:pass
            return result
    except Exception:pass
    return {}

def _meta_code(url,threads=False):
    link=urlsplit(url)
    if link.scheme!='https':return None
    if threads:
        if link.netloc not in ('threads.com','threads.net','www.threads.com','www.threads.net'):return None
        pattern=r'/@[\w.]+/post/([A-Za-z0-9_-]+)/?'
    else:
        if link.netloc not in ('instagram.com','www.instagram.com'):return None
        pattern=r'/(?:[\w.]+/)?(?:reels?|p|tv)/([A-Za-z0-9_-]+)/?'
    match=re.fullmatch(pattern,link.path,re.ASCII)
    return match[1] if match else None

def _meta_tags(host,path):
    """Read just the public page head, without credentials, redirects or cookies."""
    from html.parser import HTMLParser
    class Head(HTMLParser):
        def handle_starttag(self,tag,attrs):
            if tag=='meta':
                values=dict(attrs)
                prop=values.get('property','')
                if prop in ('og:url','og:description','og:title','og:image'):
                    tags[prop]=values.get('content','')
    tags={}
    conn=http.client.HTTPSConnection(host,timeout=15)
    try:
        conn.request('GET',path,headers={'Accept':'text/html','User-Agent':'KadrStudio/1.0'})
        response=conn.getresponse()
        if response.status!=200:return {}
        raw=response.read(2_000_000).split(b'</head>',1)[0]
        Head().feed(raw.decode('utf-8','replace'))
        return tags
    finally:conn.close()

def _meta_guest(url,username,threads=False):
    """Match both the public canonical post and its author, never a login page."""
    key=_meta_code(url,threads)
    if not key or not re.fullmatch(r'[\w.]+',username,re.ASCII):return False
    link=urlsplit(url)
    tags=_meta_tags('www.threads.com' if threads else 'www.instagram.com',link.path)
    canonical=tags.get('og:url','')
    if _meta_code(canonical,threads)!=key:return False
    if threads and urlsplit(canonical).path.split('/')[1].lower()!='@'+username.lower():return False
    author=r'@'+re.escape(username)+r'(?![\w.])'
    return bool(re.search(author,tags.get('og:title',''),re.I) and
                (tags.get('og:description','').strip() if threads else tags.get('og:image')))

def _instagram_visibility(slug,id):
    try:
        host,base,token,uid=_graph(slug)
        if not token or slug not in ('instagram','instagram_cards'):return 'unknown'
        fields='id,owner,media_type,media_product_type,permalink,username'
        item=_http(host,base+digits(id)+'?fields='+fields,headers={'Authorization':'Bearer '+token})
        if str(item['id'])!=str(id) or str(item['owner']['id'])!=digits(uid):return 'unknown'
        if slug=='instagram':
            if item['media_type']!='VIDEO' or item['media_product_type']!='REELS':return 'unknown'
        elif item['media_type']!='CAROUSEL_ALBUM':return 'unknown'
        url=item['permalink']
        if _meta_guest(url,item['username']):return dict(visibility='public',url=url)
    except Exception:pass
    return 'unknown'

def _threads_visibility(id,parts=None,thread=None):
    """Read every post, including replies. A visible root alone is insufficient."""
    try:
        host,base,token,uid=_graph('threads')
        if not token:return 'unknown'
        root=digits(id)
        uid=digits(uid)
        expected=threads_copy.blocks(thread or '')
        if len(expected)<2 or len(expected)>25:return 'unknown'
        headers={'Authorization':'Bearer '+token}
        def read(path):
            return _http(host,base+path,headers=headers)
        def norm(value):
            return ' '.join(value.split())
        fields='id,owner,media_type,permalink,username,text'
        first=read(root+'?fields='+fields)
        if str(first['id'])!=root or str(first['owner']['id'])!=uid or first['media_type']!='TEXT_POST':return 'unknown'
        if norm(first['text'])!=norm(expected[0]):return 'unknown'
        if not _meta_guest(first['permalink'],first['username'],True):return 'unknown'
        if parts is not None:
            if not isinstance(parts,list) or len(parts)!=len(expected):return 'unknown'
            ids=[digits(v) for v in parts]
            if ids[0]!=root or len(set(ids))!=len(ids):return 'unknown'
            rows=[]
            for parent,key in zip(ids,ids[1:]):
                row=read(key+'?fields='+fields+',root_post,replied_to')
                # Threads omits owner on some direct replies. Still require the
                # verified root's username, exact stored ID and parent chain.
                if str(row['id'])!=key or row['username']!=first['username'] or row['media_type']!='TEXT_POST':return 'unknown'
                if 'owner' in row and str(row['owner']['id'])!=uid:return 'unknown'
                if str(row['root_post']['id'])!=root or str(row['replied_to']['id'])!=parent:return 'unknown'
                rows.append(row)
        else:
            replies=read(root+'/conversation?fields=id,username,permalink,text,root_post,replied_to,is_reply&limit=100')['data']
            rows=[]
            parent=root
            for message in expected[1:]:
                row=next(r for r in replies if r.get('username')==first['username'] and
                         str((r.get('root_post') or {}).get('id'))==root and
                         str((r.get('replied_to') or {}).get('id'))==parent and
                         norm(r.get('text',''))==norm(message))
                parent=digits(row['id'])
                rows.append(row)
        for row,message in zip(rows,expected[1:]):
            if norm(row['text'])!=norm(message) or not _meta_guest(row['permalink'],first['username'],True):return 'unknown'
        return dict(visibility='public',url=first['permalink'])
    except Exception:return 'unknown'

