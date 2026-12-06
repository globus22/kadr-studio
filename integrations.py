"""External requests are opt-in and made only to fixed HTTPS hosts."""
import os,re,json,uuid,http.client,ssl,statistics
from urllib.parse import urlencode
def telegram():
    return bool(re.fullmatch(r'\d+:[\w-]+',os.getenv('TELEGRAM_BOT_TOKEN','')) and os.getenv('TELEGRAM_CHAT_ID'))
def send_video(path,title):
    if not telegram() or path.stat().st_size>49_000_000:raise ValueError('Проверьте канал и размер файла.')
    sep=uuid.uuid4().hex
    parts=[]
    for key,value in [('chat_id',os.environ['TELEGRAM_CHAT_ID']),('caption',title),('supports_streaming','true')]:
        parts.append(f'--{sep}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{sep}\r\nContent-Disposition: form-data; name="video"; filename="film.mp4"\r\nContent-Type: video/mp4\r\n\r\n'.encode())
    parts.extend([path.read_bytes(),f'\r\n--{sep}--\r\n'.encode()])
    c=http.client.HTTPSConnection('api.telegram.org',timeout=90)
    try:
        c.request('POST','/bot'+os.environ['TELEGRAM_BOT_TOKEN']+'/sendVideo',b''.join(parts),{'Content-Type':'multipart/form-data; boundary='+sep})
        r=json.loads(c.getresponse().read(1048576))
        if not r.get('ok'):raise RuntimeError()
        return r['result']['message_id']
    finally:c.close()
def investigate(d):
    rows=d.get('rows',[])
    if d.get('ids'):
        ids=d['ids']
        if not isinstance(ids,list) or not 1<=len(ids)<=50 or not all(isinstance(i,str) and re.fullmatch(r'[\w-]{11}',i,re.ASCII) for i in ids) or not os.getenv('YOUTUBE_API_KEY'):
            raise ValueError('Нужны корректные ID и ключ YouTube.')
        c=http.client.HTTPSConnection('www.googleapis.com',timeout=20)
        try:
            c.request('GET','/youtube/v3/videos?'+urlencode({'part':'snippet,statistics','id':','.join(dict.fromkeys(ids))}),headers={'X-Goog-Api-Key':os.environ['YOUTUBE_API_KEY']})
            obj=json.loads(c.getresponse().read(4000000))
            rows=[{'title':v['snippet']['title'],'views':int(v['statistics']['viewCount']),'id':v['id']} for v in obj['items'] if 'viewCount' in v.get('statistics',{})]
        except Exception:raise ValueError('Не удалось получить статистику. Проверьте ключ, квоту и ID.') from None
        finally:c.close()
    if not isinstance(rows,list) or not 2<=len(rows)<=100:raise ValueError('Нужно от 2 до 100 сопоставимых публикаций.')
    result=[]
    for r in rows:
        if not isinstance(r,dict) or not isinstance(r.get('title'),str) or not 1<=len(r['title'].strip())<=250 or type(r.get('views')) is not int or not 0<=r['views']<=10**13:
            raise ValueError('Проверьте название и целое число просмотров.')
        result.append(dict(title=r['title'].strip(),views=r['views']))
    median=statistics.median(v['views'] for v in result)
    return dict(median=median,rows=sorted(result,key=lambda x:-x['views']))

