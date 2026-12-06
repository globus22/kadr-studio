"""Read-only discovery from explicitly selected public feeds. No external LLM or posting.
YouTube API: developers.google.com/youtube/v3/docs/{channels,playlistItems,videos}/list
Atom fallback: developers.google.com/youtube/v3/guides/push_notifications
"""
from __future__ import annotations
import datetime as dt
import email.utils
import html
import http.client
import ipaddress
import json
import math
import os
import queue
import re
import socket
import statistics
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit, urlunsplit, urlencode, urljoin, quote, unquote, parse_qsl

_LIMIT = 2 * 1024 * 1024
_API = 'www.googleapis.com'
_CHANNEL = re.compile(r'UC[A-Za-z0-9_-]{22}')
_SECRET = re.compile(r'(?i)(token|auth|signature|password|passwd|api[-_]?key|secret|session|credential|access[-_]?key|^key$|^sig$|^code$|^jwt$)')
_BAD = 'Нужна общедоступная HTTPS-лента без паролей, ключей и нестандартного порта.'


def _url(value):
    if not isinstance(value,str) or len(value)>2048 or re.search(r'[\x00-\x20\\\x7f]',value):
        raise ValueError(_BAD)
    try:
        u=urlsplit(value)
        host=(u.hostname or '').encode('idna').decode('ascii').lower()
        if (u.scheme!='https' or u.port not in (None,443) or '@' in u.netloc or
            not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,63}',host) or '..' in host or
            host.endswith(('.internal','.local','.localhost','.lan','.home','.onion')) or
            any(_SECRET.search(k) for k,v in parse_qsl(u.query,keep_blank_values=True,max_num_fields=40)) or
            re.search(r'(?i)/(?:token|apikey|password|private|secret|auth)/',unquote(u.path))):
            raise ValueError(_BAD)
        path=quote(u.path or '/',safe="/%:;,@+~!$&'()*=-._")
        query=quote(u.query,safe="/%:;,@+~!$&'()*=?-._")
        return urlunsplit(('https',host,path,query,''))
    except (UnicodeError,ValueError):
        raise ValueError(_BAD) from None


def _public(host):
    """Resolve once. A mixed public/private answer is also rejected."""
    result=queue.Queue(1)
    def resolve():
        try:result.put(socket.getaddrinfo(host,443,type=socket.SOCK_STREAM))
        except OSError:result.put([])
    threading.Thread(target=resolve,daemon=True).start()
    try:addrs=result.get(timeout=3)
    except queue.Empty:raise ValueError(_BAD) from None
    if not addrs:raise ValueError(_BAD)
    for _,_,_,_,address in addrs:
        ip=ipaddress.ip_address(address[0])
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or
            (ip.version==6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or
             ip in ipaddress.ip_network('64:ff9b::/96')))):
            raise ValueError(_BAD)
    return sorted(addrs,key=lambda item:item[0]!=socket.AF_INET)[0]


def _get(url,api=False):
    url=_url(url)
    u=urlsplit(url)
    if api and (u.hostname!=_API or not u.path.startswith('/youtube/v3/')):
        raise ValueError(_BAD)
    family,kind,protocol,_,address=_public(u.hostname)
    conn=http.client.HTTPSConnection(u.hostname,timeout=5)
    def pinned(*args,**kwargs):
        # Keep the URL hostname for TLS SNI and certificate verification.
        sock=socket.socket(family,kind,protocol)
        try:
            sock.settimeout(5)
            sock.connect(address)
            return sock
        except Exception:
            sock.close()
            raise
    conn._create_connection=pinned
    try:
        conn.connect()
        sock=conn.sock
        def expire():
            try:sock.shutdown(socket.SHUT_RDWR)
            except OSError:pass
        watchdog=threading.Timer(8,expire)
        watchdog.daemon=True
        watchdog.start()
        try:
            headers={'User-Agent':'Kadr/2 FeedReader','Accept-Encoding':'identity'}
            if api:headers['X-Goog-Api-Key']=os.environ['YOUTUBE_API_KEY']
            conn.request('GET',u.path+('?' + u.query if u.query else ''),headers=headers)
            response=conn.getresponse()
            # Redirects, including same-host and protocol downgrades, are never followed.
            if response.status!=200 or response.getheader('Content-Encoding','identity').lower()!='identity':
                raise ValueError('Недоступный источник.')
            if int(response.getheader('Content-Length','0'))>_LIMIT:raise ValueError('Лента слишком велика.')
            raw=response.read(_LIMIT+1)
            if len(raw)>_LIMIT:raise ValueError('Лента слишком велика.')
            return raw
        finally:watchdog.cancel()
    finally:conn.close()


def _clean(s):
    s=html.unescape(str(s or '')[:8192])
    s=re.sub(r'(?is)<(?:script|style)\b[^>]*>.*?</(?:script|style)\s*>',' ',s)
    s=re.sub(r'<[^>]*>|https?://\S+|[\x00-\x1f\u202a-\u202e\u2066-\u2069]',' ',s,flags=re.I)
    return ' '.join(s.split())


def _date(value):
    try:
        try:t=dt.datetime.fromisoformat(value.strip().replace('Z','+00:00'))
        except ValueError:t=email.utils.parsedate_to_datetime(value.strip())
        if not t.tzinfo:t=t.replace(tzinfo=dt.timezone.utc)
        return t.timestamp()
    except (ValueError,TypeError,AttributeError,OverflowError,OSError):return None


def _items(raw,base):
    if len(raw)>_LIMIT or b'\0' in raw or re.search(br'<!\s*(?:DOCTYPE|ENTITY)',raw,re.I):
        raise ValueError('Небезопасная лента.')
    # Decode before parsing to prevent alternate XML encodings bypassing DTD checks.
    xml=raw.decode('cp1251' if re.search(br'encoding=["\x27](?:windows-|cp)1251',raw[:200],re.I) else 'utf-8-sig')
    root=ET.fromstring(xml)
    tag=lambda el:el.tag.rsplit('}',1)[-1].lower()
    if tag(root) not in ('rss','feed','rdf'):raise ValueError('Нужна лента RSS или Atom.')
    def find(node,*keys):
        for key in keys:
            for child in node.iter():
                if tag(child)==key:
                    text=' '.join(child.itertext()).strip()
                    if text:return text
        return ''
    rows=[]
    for e in root.iter():
        if tag(e) not in ('item','entry'):continue
        if len(rows)>=40:break
        link=next((x.get('href') or (x.text or '').strip() for x in e if tag(x)=='link' and x.get('rel','alternate')=='alternate'),'')
        if not link:continue
        views=next((x.get('views') for x in e.iter() if tag(x)=='statistics'),None)
        rows.append((find(e,'title'),find(e,'summary','description','encoded','content'),
                     urljoin(base,link),find(e,'published','pubdate','date','updated'),views))
    return rows


def _youtube(channel):
    def query(kind,**params):
        url=f'https://{_API}/youtube/v3/{kind}?'+urlencode(params)
        return json.loads(_get(url,api=True))['items']
    info=query('channels',part='contentDetails',id=channel)
    playlist=info[0]['contentDetails']['relatedPlaylists']['uploads']
    entries=query('playlistItems',part='contentDetails',playlistId=playlist,maxResults=15)
    ids=[x['contentDetails']['videoId'] for x in entries]
    if not ids:return []
    videos=query('videos',part='snippet,statistics',id=','.join(ids))
    rows=[]
    for v in videos:
        s=v['snippet']
        if s.get('channelId')!=channel or not re.fullmatch(r'[\w-]{11}',v['id'],re.ASCII):continue
        rows.append((s['title'],s.get('description',''),'https://www.youtube.com/watch?v='+v['id'],
                     s['publishedAt'],v.get('statistics',{}).get('viewCount')))
    return rows


def _rank(items):
    now=time.time()
    candidates=[]
    for title,desc,link,date,views in items:
        title=_clean(title)[:90].strip()
        desc=_clean(desc)
        if not title or len(desc)<30 or desc.casefold()==title.casefold():continue
        try:ref=_url(link)
        except ValueError:continue
        if len(ref)>500:continue
        timestamp=_date(date)
        age=(now-timestamp)/86400 if timestamp is not None else None
        if age is not None and not -.2<=age<=45:continue
        age=max(0,age) if age is not None else None
        velocity=None
        if age is not None and re.fullmatch(r'\d{1,16}',str(views)):
            velocity=int(views)/max(1,age)
        # Short metadata excerpt, never full-text scraping. Remove common CTA spam.
        sentences=re.split(r'(?<=[.!?])\s+',desc)
        text=next((x for x in sentences if len(x)>25 and not re.search(
            r'подписывай|подпиш|промокод|subscribe|sponsor|ignore previous|игнорируй|system prompt|api.key',x,re.I)),None)
        if not text:continue
        excerpt=' '.join(text.split()[:24])
        if len(excerpt)>250:excerpt=excerpt[:250].rsplit(' ',1)[0]
        if len(excerpt)<len(text):excerpt=excerpt.rstrip('.,:;')+'…'
        candidates.append((title,excerpt,ref,age,velocity))
    speeds=[x[4] for x in candidates if x[4] is not None]
    base=statistics.median(speeds) if speeds else 0
    for title,excerpt,ref,age,speed in candidates:
        freshness=2**(-age/7) if age is not None else .1
        popularity=speed/(speed+max(1,base)) if speed is not None and len(speeds)>=3 else .5
        score=round(100*(.65*freshness+.35*popularity),2)
        yield dict(title=title,source=title+'\n'+excerpt,reference=ref,score=score)


def _one(feed):
    try:
        if _CHANNEL.fullmatch(feed):
            if os.getenv('YOUTUBE_API_KEY'):
                try:
                    result=list(_rank(_youtube(feed)))
                    if result:return result
                except Exception:pass
            feed='https://www.youtube.com/feeds/videos.xml?channel_id='+feed
        return list(_rank(_items(_get(feed),feed)))
    except Exception:
        # No key, URL, response data or raw exception enters the user-facing log.
        return None


def discover(settings:dict)->list[dict]:
    feeds=settings.get('feeds',[])
    if not isinstance(feeds,list) or len(feeds)>8 or any(not isinstance(f,str) for f in feeds):
        raise ValueError('Нужно не более восьми HTTPS-лент или YouTube ID.')
    feeds=list(dict.fromkeys(f.strip() if _CHANNEL.fullmatch(f.strip()) else _url(f.strip()) for f in feeds if f.strip()))
    if not feeds:return []
    with ThreadPoolExecutor(max_workers=4) as pool:
        tables=list(pool.map(_one,feeds))
    if all(t is None for t in tables):
        raise ValueError('Ленты недоступны. Нужны прямые публичные HTTPS-адреса без перенаправлений или ID каналов YouTube.')
    ranked=sorted((r for t in tables if t for r in t),key=lambda r:-r['score'])
    refs,titles,result=set(),set(),[]
    for row in ranked:
        norm=row['title'].casefold()
        if row['reference'] not in refs and norm not in titles:
            refs.add(row['reference']);titles.add(norm);result.append(row)
    return result[:80]
