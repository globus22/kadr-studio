"""Find the current bot's recent admin grants. No updates are acknowledged."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
from account_check import request, Guidance, check


def _review_channel(bot_id):
    root=Path(os.getenv('STUDIO_DATA') or Path(__file__).resolve().parent/'data').resolve()
    db=root/'studio.sqlite3'
    if not db.is_file():return None
    try:
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=2)) as current:
            row=current.execute('SELECT value FROM records WHERE k=?',('telegram:review:binding',)).fetchone()
        binding=json.loads(row[0]) if row else None
        if binding and binding.get('bot')==bot_id:
            return str(binding['channel'])
    except (sqlite3.Error,TypeError,ValueError,KeyError):pass
    return None

def find(token):
    if not re.fullmatch(r'\d+:[\w-]+',token):raise Guidance('Сначала вставьте токен нового бота на вкладке Telegram.')
    base='/bot'+token+'/'
    def read(method, **kw):return request('api.telegram.org',base+method,kw)['result']
    if read('getWebhookInfo').get('url'):raise Guidance('Бот уже обслуживается другим приложением. Введите ID канала вручную.')
    me=read('getMe')
    linked=_review_channel(me['id'])
    if linked:return linked,check('Telegram',{'TELEGRAM_CHAT_ID':linked,'TELEGRAM_BOT_TOKEN':token})
    matches={}
    for row in read('getUpdates',limit=100,timeout=0,allowed_updates='["my_chat_member"]'):
        update=row.get('my_chat_member',{})
        chat=update.get('chat',{})
        status=update.get('new_chat_member',{})
        if chat.get('type')=='channel' and status.get('user',{}).get('id')==me['id']:
            if status.get('can_post_messages'):matches[str(chat['id'])]=chat.get('title','Канал')
            else:matches.pop(str(chat['id']),None)
    if len(matches)!=1:raise Guidance('Не найден единственный новый канал. Проверьте права бота или введите числовой ID вручную.')
    ident=next(iter(matches))
    result=check('Telegram',{'TELEGRAM_CHAT_ID':ident,'TELEGRAM_BOT_TOKEN':token})
    return ident,result
