"""VK ID OAuth for the local setup wizard and publishing worker."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import account_check as ac
import connections as vault

VK_ID_HOST = 'id.vk.ru'
CALLBACK_PATH = '/vk/callback'
REDIRECT_URL = 'http://localhost' + CALLBACK_PATH
SCOPES = 'groups wall video'
SESSION = 'VK_ID_SESSION'
PENDING_SESSION = 'VK_ID_PENDING_SESSION'
_refresh_lock = threading.Lock()


def _exchange(app_id, device_id, state, grant_type, proof):
    # VK ID's Web SDK sends the grant metadata in the URL and the credential in the body.
    credential = 'code' if grant_type == 'authorization_code' else 'refresh_token'
    params = dict(client_id=app_id, device_id=device_id, state=state,
                  redirect_uri=REDIRECT_URL, grant_type=grant_type)
    if credential == 'code':
        params['code_verifier'] = proof['code_verifier']
    try:
        result = ac.request(VK_ID_HOST, '/oauth2/auth?' + urlencode(params),
                            {credential: proof[credential]})
    except ac.Guidance as exc:
        raise ac.Guidance('VK ID отклонил вход или обновление. Проверьте доступы приложения и доверенный Redirect URL.') from exc
    lifetime = result.get('expires_in')
    if (result.get('state') != state or type(lifetime) is not int or lifetime <= 0 or
            any(not isinstance(result.get(key), str) or not result[key].isascii() or
                not result[key].isprintable() or ' ' in result[key] or not result[key]
                for key in ('access_token', 'refresh_token'))):
        raise ac.Guidance('VK ID вернул неполные данные входа. Повторите подключение.')
    return dict(app_id=app_id, device_id=device_id, expires_at=int(time.time()) + lifetime,
                access_token=result['access_token'], refresh_token=result['refresh_token'])


def login(app_id):
    if not re.fullmatch(r'[1-9][0-9]{0,19}', app_id):
        raise ac.Guidance('Введите числовой ID приложения из кабинета VK ID.')
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    reply = {}

    class Callback(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path != CALLBACK_PATH or self.headers.get('Host') != 'localhost':
                self.send_error(404)
                return
            try:
                query = parse_qs(url.query, max_num_fields=24)
                if 'payload' in query:
                    values = json.loads(query['payload'][0])
                else:
                    values = {key: parts[0] for key, parts in query.items() if len(parts) == 1}
                response_state = values.get('state')
                if (not isinstance(response_state, str) or not response_state.isascii() or
                        not hmac.compare_digest(response_state, state)):
                    raise ValueError()
                if values.get('error'):
                    reply['error'] = True
                else:
                    for key in ('code', 'device_id'):
                        value = values.get(key)
                        if not isinstance(value, str) or not 0 < len(value) <= 4096 or not value.isascii() or not value.isprintable():
                            raise ValueError()
                    reply.update(code=values['code'], device_id=values['device_id'])
            except (AttributeError, ValueError):
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            self.wfile.write(('<!doctype html><meta charset=utf-8><title>Кадр</title>'
                              '<p>Вернитесь в окно «Кадр» для проверки сообщества.</p>'
                              '<script>history.replaceState(null,"","/vk/return");</script>').encode())

    try:
        server = HTTPServer(('127.0.0.1', 80), Callback)
    except OSError as exc:
        raise ac.Guidance('Не удалось открыть локальный адрес localhost для ответа VK ID. Проверьте, свободен ли порт 80.') from exc
    with server:
        server.timeout = 1
        url = 'https://' + VK_ID_HOST + '/authorize?' + urlencode(dict(
            client_id=app_id, redirect_uri=REDIRECT_URL, scope=SCOPES, state=state,
            response_type='code', code_challenge=challenge, code_challenge_method='s256'))
        if not webbrowser.open(url):
            raise ac.Guidance('Не удалось открыть VK ID в браузере.')
        deadline = time.monotonic() + 300
        while not reply and time.monotonic() < deadline:
            server.handle_request()
    if not reply or reply.get('error'):
        raise ac.Guidance('Вход VK ID отменён или истекло время ожидания.')
    return _exchange(app_id, reply['device_id'], state, 'authorization_code',
                     dict(code=reply['code'], code_verifier=verifier))


def current_token():
    """Prefer an explicit legacy token, and persist any rotating VK ID refresh token."""
    if token := os.environ.get('VK_ACCESS_TOKEN', '').strip():
        return token
    with _refresh_lock:
        config = vault.read()
        session = json.loads(config[SESSION])
        if session['expires_at'] > time.time() + 60:
            return session['access_token']
        updated = _exchange(session['app_id'], session['device_id'], secrets.token_urlsafe(32),
                            'refresh_token', dict(refresh_token=session['refresh_token']))
        latest = vault.read()
        if latest.get(SESSION) != config[SESSION]:
            raise ac.Guidance('Подключение VK ID изменилось. Проверьте доступ и повторите отправку.')
        vault.save({**latest, SESSION: json.dumps(updated, separators=(',', ':'))})
        return updated['access_token']
