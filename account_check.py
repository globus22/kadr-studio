"""Interactive authorization and read-only account checks. Never print token values."""
import base64,hashlib,secrets,time,json,webbrowser,re,http.client
from http.server import BaseHTTPRequestHandler,HTTPServer
from urllib.parse import urlencode,parse_qs,urlsplit
class Guidance(Exception):
    def __init__(self, message, *, code=None):
        super().__init__(message)
        self.code = code


def request(host,path,params=None,bearer=None):
    headers={'Accept':'application/json'}
    if bearer:headers['Authorization']='Bearer '+bearer
    body=None
    if params is not None:
        body=urlencode(params).encode()
        headers['Content-Type']='application/x-www-form-urlencoded'
    c=http.client.HTTPSConnection(host,timeout=15)
    try:
        c.request('POST' if body else 'GET',path,body,headers)
        r=c.getresponse()
        data=json.loads(r.read(1000000))
        if r.status//100!=2 or 'error' in data or data.get('ok') is False:
            error = data.get('error')
            code = error.get('error_code') if isinstance(error, dict) else None
            raise Guidance('Сервис отклонил запрос. Проверьте ключ, права и выбранный аккаунт.', code=code)
        return data
    finally:c.close()

def youtube_me(token):
    rows=request('www.googleapis.com','/youtube/v3/channels?mine=true&part=id,snippet',bearer=token)['items']
    if len(rows)!=1:raise Guidance('Выберите один канал YouTube и повторите вход.')
    return rows[0]['id'],rows[0]['snippet']['title']

def youtube_reconnect_privacy(saved, channel):
    """Keep the selected visibility only when reconnecting the same channel."""
    mode=saved.get('YOUTUBE_PRIVACY')
    if channel and saved.get('YOUTUBE_CHANNEL_ID')==channel and mode in ('public','private','unlisted'):
        return mode
    return 'private'

def google(client,analytics=False):
    cid=client['client_id'];secret=client['client_secret']
    if not re.fullmatch(r'[\w.-]+\.apps\.googleusercontent\.com',cid) or not secret:raise Guidance('Нужен JSON клиента Google типа Desktop app.')
    auth=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(64)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    result={}
    class Callback(BaseHTTPRequestHandler):
        def setup(self):
            super().setup();self.connection.settimeout(4)
        def log_message(self,*args):pass
        def do_GET(self):
            u=urlsplit(self.path);q=parse_qs(u.query)
            if u.path!='/' or q.get('state')!=[auth] or self.headers.get('Host')!=host:
                self.send_error(400);return
            result.update(q)
            self.send_response(200);self.send_header('Content-Type','text/plain; charset=utf-8')
            self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer');self.end_headers()
            self.wfile.write('Вернитесь в окно «Кадр» для проверки канала. Вкладку можно закрыть.'.encode())
    with HTTPServer(('127.0.0.1',0),Callback) as srv:
        srv.timeout=1;host='127.0.0.1:'+str(srv.server_port);redirect='http://'+host+'/'
        scopes=['youtube.readonly','youtube.upload']+(['yt-analytics.readonly'] if analytics else [])
        scopes=['https://www.googleapis.com/auth/'+x for x in scopes]
        link='https://accounts.google.com/o/oauth2/v2/auth?'+urlencode(dict(client_id=cid,redirect_uri=redirect,
            scope=' '.join(scopes),access_type='offline',response_type='code',state=auth,prompt='consent select_account',
            code_challenge=challenge,code_challenge_method='S256'))
        if not webbrowser.open(link):raise Guidance('Не удалось открыть браузер.')
        until=time.monotonic()+300
        while not result and time.monotonic()<until:srv.handle_request()
    if not result.get('code'):raise Guidance('Вход отменён или истекло время ожидания.')
    t=request('oauth2.googleapis.com','/token',dict(client_id=cid,client_secret=secret,code=result['code'][0],
        redirect_uri=redirect,grant_type='authorization_code',code_verifier=verifier))
    if not t.get('refresh_token') or not set(scopes)<=set(t.get('scope','').split()):raise Guidance('Не получены нужные права или доступ для обновления. Повторите вход.')
    channel,title=youtube_me(t['access_token'])
    return title,dict(YOUTUBE_CLIENT_ID=cid,YOUTUBE_CLIENT_SECRET=secret,YOUTUBE_REFRESH_TOKEN=t['refresh_token'],
                      YOUTUBE_CHANNEL_ID=channel,YOUTUBE_ANALYTICS='1' if analytics else '0',YOUTUBE_PRIVACY='private')

PROFILE_IDS = {'VK':'VK_GROUP_ID', 'Instagram':'INSTAGRAM_USER_ID', 'Threads':'THREADS_USER_ID'}
VK_PERMISSIONS = {'Сообщества': 262144, 'Стена': 8192, 'Видео': 16}

def _profile_id(value):
    if not re.fullmatch(r'[1-9][0-9]{0,29}', str(value)):
        raise Guidance('Нужен положительный числовой ID профиля или сообщества.')
    return str(value)

def _managed_vk(token):
    offset = 0
    for _ in range(10):
        page = request('api.vk.ru', '/method/groups.get',
                       dict(filter='admin', extended=1, count=100, offset=offset,
                            access_token=token, v='5.199'))['response']
        items = page['items']
        for group in items:
            if not group.get('deactivated') and group.get('is_admin', 1) == 1:
                yield group['id'], group['name']
        offset += len(items)
        if not items or offset >= page['count']:
            return
    raise Guidance('Слишком много сообществ. Введите ID нужного сообщества вручную.')

def _linked_instagram(token):
    fields = 'name,instagram_business_account{id,username}'
    base = '/v23.0/me/accounts?'+urlencode(dict(fields=fields,limit=100))
    path = base
    seen = set()
    for _ in range(10):
        try:
            page = request('graph.facebook.com', path, bearer=token)
        except Guidance:
            if path != base:
                raise
            # With a Page token /me is the Page, not the managing Facebook user.
            page = {'data':[request('graph.facebook.com','/v23.0/me?'+urlencode(dict(fields=fields)),bearer=token)]}
        for item in page['data']:
            ig = item.get('instagram_business_account')
            if ig:
                yield ig['id'], '@'+ig['username']
        paging = page.get('paging') or {}
        if not paging.get('next'):
            return
        # Never follow provider-supplied URLs or copy their query parameters.
        cursor = paging.get('cursors',{}).get('after')
        if not isinstance(cursor,str) or not 0 < len(cursor) <= 4096 or cursor in seen:
            raise Guidance('Не удалось прочитать список страниц. Введите ID профиля вручную.')
        seen.add(cursor)
        path = base + '&' + urlencode(dict(after=cursor))
    raise Guidance('Слишком много страниц. Введите ID нужного профиля вручную.')

def discover(tab, token):
    """Read-only candidates. Return display names and IDs, never credentials."""
    if tab not in PROFILE_IDS:
        raise Guidance('Выберите VK, Instagram или Threads.')
    if not token or len(token)>8192 or not token.isascii() or not token.isprintable() or ' ' in token:
        raise Guidance('Вставьте токен в поле '+tab.upper()+'_ACCESS_TOKEN без пробелов.')
    if tab=='Threads':
        obj=request('graph.threads.com','/v1.0/me?fields=id,username',bearer=token)
        rows=[(obj['id'],'@'+obj['username'])]
    elif tab=='VK':
        rows=_managed_vk(token)
    else:
        rows=_linked_instagram(token)
    matches={}
    for ident,name in rows:
        clean=' '.join(''.join(ch for ch in name if ch.isprintable()).split())[:100]
        if clean and clean!='@':
            matches[_profile_id(ident)]=clean
    if not matches:
        if tab=='Instagram':
            raise Guidance('Нет связанных профилей. Проверьте привязку профессионального Instagram к странице Facebook и разрешение pages_show_list.')
        if tab=='VK':
            raise Guidance('Нет доступных сообществ. Проверьте права администратора и доступ пользовательского токена к группам.')
        raise Guidance('Проверьте доступ к профилю Threads.')
    return list(matches.items())

def check(tab,d):
    def need(k):
        if not d.get(k):raise Guidance('Заполните '+k)
        return d[k]
    if tab=='Telegram':
        token=need('TELEGRAM_BOT_TOKEN')
        if not re.fullmatch(r'\d+:[\w-]+',token):raise Guidance('Проверьте формат токена BotFather.')
        def tg(method,**kw):return request('api.telegram.org','/bot'+token+'/'+method,kw)['result']
        me=tg('getMe');chat=need('TELEGRAM_CHAT_ID')
        obj=tg('getChat',chat_id=chat)
        if obj.get('type')!='channel':raise Guidance('Для проверки укажите именно канал, а не группу или профиль.')
        m=tg('getChatMember',chat_id=obj['id'],user_id=me['id'])
        if not m.get('can_post_messages'):raise Guidance('Дайте боту @'+me['username']+' право публиковать сообщения в канале.')
        return 'Бот @'+me['username']+' может публиковать в канале «'+obj['title']+'».'
    if tab=='YouTube':
        if d.get('YOUTUBE_REFRESH_TOKEN'):
            token=request('oauth2.googleapis.com','/token',dict(client_id=need('YOUTUBE_CLIENT_ID'),client_secret=need('YOUTUBE_CLIENT_SECRET'),
                refresh_token=need('YOUTUBE_REFRESH_TOKEN'),grant_type='refresh_token'))['access_token']
        else:token=need('YOUTUBE_ACCESS_TOKEN')
        cid,title=youtube_me(token)
        if cid!=need('YOUTUBE_CHANNEL_ID'):raise Guidance('ID не совпадает с каналом, выбранным в Google.')
        return 'Доступен канал «'+title+'».'
    if tab=='VK':
        gid=_profile_id(need('VK_GROUP_ID'))
        token = need('VK_ACCESS_TOKEN')
        auth = dict(access_token=token, v='5.199')
        data = request('api.vk.ru', '/method/groups.getById',
                       dict(group_ids=gid, fields='is_admin,admin_level', **auth))['response']
        groups = data['groups'] if isinstance(data, dict) else data
        group = next((item for item in groups if str(item.get('id')) == gid), {})
        if not group or group.get('deactivated'):
            raise Guidance('VK не вернул активное сообщество с указанным ID.')
        try:
            permissions = request('api.vk.ru', '/method/account.getAppPermissions', auth).get('response')
        except Guidance as exc:
            if exc.code == 1051:
                raise Guidance('Вход VK ID прошёл, но VK API отклонил этот тип доступа (1051). Проверьте расширенные доступы приложения в кабинете VK ID.') from exc
            raise Guidance('VK не подтвердил права приложения. Проверьте, что вы дали приложению пользовательский доступ.') from exc
        if type(permissions) is not int or permissions < 0:
            raise Guidance('VK вернул неизвестный ответ при проверке прав приложения. Повторите проверку позже.')
        missing = [name for name, permission in VK_PERMISSIONS.items() if not permissions & permission]
        if missing:
            raise Guidance('VK не подтвердил разрешения приложения: '+', '.join(missing)+'. Проверьте доступы в кабинете VK ID.')
        if 'admin_level' in group:
            manages_group = group['admin_level'] == 3
        elif 'is_admin' in group:
            manages_group = group['is_admin'] == 1
        else:
            manages_group = any(str(ident) == gid for ident, _ in _managed_vk(token))
        if not manages_group:
            raise Guidance('VK не подтвердил роль администратора сообщества. Войдите с аккаунта, который управляет этим сообществом.')
        return 'VK подтвердил доступ к сообществу «'+group['name']+'» и права приложения «Сообщества», «Стена» и «Видео».'
    if tab in ('Instagram','Threads'):
        ig=tab=='Instagram';prefix=tab.upper()
        uid=_profile_id(need(prefix+'_USER_ID'))
        obj=request('graph.facebook.com' if ig else 'graph.threads.com',('/v23.0/'+uid if ig else '/v1.0/me')+'?fields=id,username',bearer=need(prefix+'_ACCESS_TOKEN'))
        if str(obj['id'])!=uid:raise Guidance('Проверьте ID и токен профиля.')
        return 'Доступно чтение профиля @'+obj['username']+'.'
    raise Guidance('Проверка чтения предусмотрена для пяти социальных площадок.')

