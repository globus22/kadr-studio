"""Private review of Kadr drafts via the configured Telegram bot."""
from contextlib import closing, suppress
from dataclasses import dataclass, field
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile

import autopilot
import channels
import runtime
import threads_copy


HOST = 'api.telegram.org'
BINDING = 'telegram:review:binding'
STATE = 'telegram:review:state'
LIMIT = 49_000_000
TTL = 30*60
PAGE = 7
TARGETS = {'telegram':'Telegram · видео','telegram_post':'Telegram · пост','telegram_cards':'Telegram · карточки',
           'youtube':'YouTube Shorts','instagram':'Instagram Reels','instagram_cards':'Instagram · карусель',
           'threads':'Threads · вопрос и ответ','vk':'VK · видео и запись'}
STATUSES = {'queued':'в очереди','sending':'отправляется','sent':'отправлено',
            'blocked':'проверка не прошла','unknown':'проверьте площадку'}
YT_ACCESS = {'private':'закрытый доступ','unlisted':'доступ по ссылке','public':'открытый доступ'}
ACCESS_REASON = {**YT_ACCESS, 'processing':'идёт обработка','failed':'сбой обработки',
             'unknown':'нет ответа о доступности','public':'ожидаем подтверждения для зрителей'}


def target_label(key, label):
    if key == 'youtube':
        base, sep, mode = label.rpartition(' · ')
        if sep and mode in YT_ACCESS:
            return base+sep+YT_ACCESS[mode]
    return label


def delivery_status(key, row):
    state = row['status']
    if key in TARGETS:
        access = row.get('visibility')
        delivered = 'загружено' if key == 'youtube' else 'отправлено'
        if state == 'sent':
            if row.get('verifiedAt') and access == 'public':
                return 'опубликовано, открытый доступ проверен'
            return delivered+', открытый доступ не подтверждён'
        if state in ('verifying','not_public'):
            reason = ACCESS_REASON.get(access, ACCESS_REASON['unknown'])
            if state == 'verifying':
                return delivered+', проверяем доступ'+(' · '+reason if access else '')
            return 'открытый доступ не подтверждён · '+reason
    return STATUSES.get(state,'проверьте в «Кадре»')


class TelegramError(Exception):
    def __init__(self, code):
        super().__init__('Telegram не выполнил запрос.')
        self.code = code


class Telegram:
    def __init__(self, token):
        if not re.fullmatch(r'[1-9][0-9]*:[A-Za-z0-9_-]+',token):
            raise ValueError('Подключите Telegram в настройках «Кадра».')
        self.prefix = '/bot'+token+'/'

    def call(self, method, **payload):
        with closing(http.client.HTTPSConnection(HOST,timeout=35)) as conn:
            conn.request('POST',self.prefix+method,json.dumps(payload).encode(),{'Content-Type':'application/json'})
            response = conn.getresponse()
            buf = response.read(2_000_001)
            if len(buf)>2_000_000 or response.status!=200:
                raise TelegramError(response.status)
            obj=json.loads(buf)
            if obj.get('ok') is not True:
                raise TelegramError(obj.get('error_code',0))
            return obj['result']

    def media(self, method, payload, files):
        fields = {k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list,bool)) else str(v)
                  for k,v in payload.items()}
        return channels._multi(HOST,self.prefix+method,fields,files)['result']


def identity(api, configured_chat):
    """Bind to the verified human creator of the existing Kadr channel."""
    bot = api.call('getMe')
    channel = api.call('getChat',chat_id=configured_chat)
    if (bot.get('is_bot') is not True or not positive(bot.get('id')) or channel.get('type')!='channel'
            or type(channel.get('id')) is not int or channel['id']>=0
            or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{4,31}',bot.get('username',''))):
        raise ValueError('Для личного просмотра нужен бот, подключённый к каналу «Кадра».')
    admins = api.call('getChatAdministrators',chat_id=channel['id'])
    owners = [row.get('user',{}) for row in admins if row.get('status')=='creator']
    if len(owners)!=1 or owners[0].get('is_bot') is not False or not positive(owners[0].get('id')):
        raise ValueError('Telegram не подтвердил единственного владельца канала.')
    return dict(bot=bot['id'],owner=owners[0]['id'],channel=channel['id'],username=bot['username'])


def positive(value):
    return type(value) is int and value>0


def button(text, action):
    return {'text':text,'callback_data':'k:'+action}


def markup(rows):
    return {'inline_keyboard':rows}


@dataclass
class Preview:
    job: str
    archive: str
    checksum: str
    routes: dict
    message: int
    expires: float
    chosen: set = field(default_factory=set)
    revision: str = ''
    confirmation: int = 0


class Review:
    def __init__(self, studio, api, binding):
        self.studio,self.api,self.binding = studio,api,binding
        self.owner=binding['owner']
        self.sessions={}

    def verify_identity(self):
        if (self.studio.get(BINDING)!=self.binding or
                identity(self.api,channels.env('TELEGRAM_CHAT_ID'))!=self.binding):
            raise ValueError('Подключение или владелец канала изменились. Проверьте настройки.')

    def send(self,text,rows=(),*,quiet=False):
        return self.api.call('sendMessage',chat_id=self.owner,text=text,protect_content=True,
                             disable_notification=quiet,link_preview_options={'is_disabled':True},reply_markup=markup(rows))

    def owns(self, message, sender):
        chat=message.get('chat',{})
        return (chat.get('type')=='private' and chat.get('id')==self.owner and
                sender.get('id')==self.owner and sender.get('is_bot') is False)

    def pending(self,offset=0):
        self.verify_identity()
        jobs=[j for j in self.studio.jobs() if self.reviewable(j)]
        offset=min(max(0,offset),max(0,((len(jobs)-1)//PAGE)*PAGE))
        keys=[[button(j['title'][:64],'v:'+j['id'])] for j in jobs[offset:offset+PAGE]]
        nav=[]
        if offset:nav.append(button('← Назад','q:'+str(offset-PAGE)))
        if offset+PAGE<len(jobs):nav.append(button('Дальше →','q:'+str(offset+PAGE)))
        if nav:keys.append(nav)
        keys.append([button('Обновить очередь','q:0'),button('Статус отправок','s')])
        note='На проверке: '+str(len(jobs))+'. Выберите выпуск.' if jobs else 'Сейчас нет готовых выпусков на проверке.'
        self.send(note,keys)

    def status(self):
        self.verify_identity()
        jobs=[j for j in self.studio.jobs() if j.get('deliveries')][:5]
        if not jobs:
            self.send('Отправок ещё не было.',[[button('К очереди','q:0')]])
            return
        entries=[]
        for j in jobs:
            lines=[j['title']]
            for key,row in j['deliveries'].items():
                label='Threads · текстовая ветка' if key=='threads' else TARGETS.get(key,key)
                line=label+' — '+delivery_status(key,row)
                url=row.get('url','')
                if url.startswith('https://'):line+=' · '+url
                lines.append(line)
            entries.append('\n'.join(lines))
        for i in range(0,len(entries),2):
            text='\n\n'.join(entries[i:i+2])
            rows=(row for job in jobs[i:i+2] for key,row in job['deliveries'].items() if key in TARGETS)
            if any(row.get('status')=='not_public' or
                   (row.get('status')=='sent' and not (row.get('verifiedAt') and row.get('visibility')=='public'))
                   for row in rows):
                text+='\n\nДля повторной проверки в «Кадре» откройте «Автопилот» и нажмите «Обновить метрики». Повторной загрузки не будет.'
            self.send(text,[[button('Обновить статус','s'),button('К очереди','q:0')]])

    @staticmethod
    def reviewable(job):
        return job['status']=='ready' and not any(job.get(k) for k in ('approved','rejected','supersededBy','deliveries','publication'))

    def current(self, job_id):
        job=self.studio.job(job_id)
        if not self.reviewable(job):raise ValueError('Выпуск уже обработан. Откройте очередь заново.')
        return job

    def routes(self):
        return {k:v for k,v in autopilot.channels().items() if k in TARGETS}

    def video(self, job_id):
        self.verify_identity()
        job=self.current(job_id)
        token=secrets.token_urlsafe(16)
        keys=[[button('Пост','p:'+token),button('Threads','t:'+token),button('Карточки','c:'+token)],
              [button('Выбрать площадки','d:'+token)], [button('К очереди','q:0')]]
        with tempfile.TemporaryDirectory() as directory:
            video=Path(directory)/'film.mp4'
            shutil.copyfile(self.studio.STORE/job_id/'film.mp4',video)
            if self.studio.digest(video)!=job['checksum']:
                raise ValueError('Файл изменился. Откройте новую версию выпуска.')
            caption=job['title']+'\n\nЧерновик на проверке'
            if video.stat().st_size>LIMIT:
                smaller=video.with_name('preview.mp4')
                subprocess.run([runtime.FF,'-nostdin','-v','error','-i',str(video),'-vf','scale=-2:720',
                                '-c:v','libx264','-crf','28','-threads','2','-c:a','aac','-b:a','96k',
                                '-movflags','+faststart',str(smaller)],check=True,capture_output=True,timeout=180,
                               creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if smaller.stat().st_size>LIMIT:
                    raise ValueError('Копия видео превышает лимит Telegram. Откройте выпуск на компьютере.')
                video=smaller
                caption+=' · уменьшенная копия'
            result=self.api.media('sendVideo',dict(chat_id=self.owner,caption=caption,supports_streaming=True,
                                   protect_content=True,reply_markup=markup(keys)),[('video',video,'video/mp4')])
        if not positive(result.get('message_id')) or result.get('chat',{}).get('id')!=self.owner:
            raise TelegramError(0)
        self.sessions={k:v for k,v in self.sessions.items() if v.expires>time.monotonic()}
        if len(self.sessions)>=20:self.sessions.pop(next(iter(self.sessions)))
        self.sessions[token]=Preview(job_id,job['archive'],job['checksum'],self.routes(),result['message_id'],time.monotonic()+TTL)

    def session(self,token,message_id,*,confirmation=False):
        view=self.sessions.get(token)
        expected=(view.confirmation if confirmation else view.message) if view else None
        if view is None or expected!=message_id or view.expires<=time.monotonic():
            raise ValueError('Кнопка устарела. Откройте выпуск из очереди ещё раз.')
        job=self.current(view.job)
        if job['archive']!=view.archive or job['checksum']!=view.checksum:
            raise ValueError('Выпуск изменился. Откройте актуальную версию.')
        return view,job

    def cards(self,job):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            archive=folder/'kit.zip'
            shutil.copyfile(self.studio.STORE/job['id']/'kit.zip',archive)
            if self.studio.digest(archive)!=job['archive']:
                raise ValueError('Комплект изменился. Откройте актуальную версию.')
            with zipfile.ZipFile(archive) as package:
                pictures=[]
                for i in range(1,6):
                    name=f'{i:02}.png'
                    if package.getinfo(name).file_size>9_900_000:
                        raise ValueError('Карточка превышает лимит Telegram.')
                    package.extract(name,folder)
                    pictures.append((f'p{i}',folder/name,'image/png'))
            media=[dict(type='photo',media='attach://'+k) for k,_,_ in pictures]
            media[0]['caption']=job['title']
            self.api.media('sendMediaGroup',dict(chat_id=self.owner,protect_content=True,media=media),pictures)

    def choose(self,token,view,chosen):
        if not view.routes or view.routes!=self.routes():
            raise ValueError('Проверьте подключения площадок и заново откройте предпросмотр.')
        revision=secrets.token_urlsafe(6)
        view.revision=''
        view.confirmation=0
        rows=[[button(('✓ ' if k in chosen else '○ ')+TARGETS[k],f'r:{token}:{revision}:{k}')] for k in view.routes]
        if chosen:rows.append([button('Проверить адресатов · '+str(len(chosen)),f'f:{token}:{revision}')])
        rows.append([button('К очереди','q:0')])
        self.api.call('editMessageReplyMarkup',chat_id=self.owner,message_id=view.message,reply_markup=markup(rows))
        view.chosen=chosen
        view.revision=revision

    def confirm(self,token,view,job):
        if not view.chosen or view.routes!=self.routes():
            raise ValueError('Сначала выберите площадки.')
        view.confirmation=0
        targets=[target_label(k,label) for k,label in view.routes.items() if k in view.chosen]
        if any(k.startswith('telegram') for k in view.chosen):
            with suppress(TelegramError, OSError, http.client.HTTPException):
                chat=self.api.call('getChat',chat_id=self.binding['channel'])
                if chat.get('type')=='channel' and chat.get('id')==self.binding['channel'] and chat.get('title'):
                    targets=[label.replace('Telegram · ','Telegram · '+chat['title']+' · ',1)
                             if label.startswith('Telegram · ') else label for label in targets]
        result=self.send('«'+job['title']+'»\n\nКуда отправить выпуск\n'+'\n'.join('• '+label for label in targets),
                         [[button('Одобрить и отправить',f'a:{token}:{view.revision}')],
                          [button('Отмена',f'x:{token}:{view.revision}')]])
        if not positive(result.get('message_id')) or result.get('chat',{}).get('id')!=self.owner:
            raise TelegramError(0)
        view.confirmation=result['message_id']

    def cancel(self,token,view):
        self.sessions.pop(token,None)
        self.api.call('editMessageText',chat_id=self.owner,message_id=view.confirmation,
                      text='Подтверждение отменено. Выпуск остался на проверке.',
                      reply_markup=markup([[button('К очереди','q:0')]]))

    def approve(self,token,view):
        self.verify_identity()
        with self.studio.LOCK:
            job=self.current(view.job)
            if (self.studio.get(BINDING)!=self.binding or job['archive']!=view.archive
                    or job['checksum']!=view.checksum or view.routes!=self.routes() or not view.chosen):
                raise ValueError('Выпуск или адресаты изменились. Откройте предпросмотр заново.')
            targets={k:label for k,label in view.routes.items() if k in view.chosen}
            autopilot.approve(self.studio,dict(id=view.job,archive=view.archive,targets=targets,confirm=True))
            self.sessions.pop(token,None)
        try:
            self.api.call('editMessageReplyMarkup',chat_id=self.owner,message_id=view.confirmation,
                          reply_markup=markup([[button('Статус отправок','s'),button('К очереди','q:0')]]))
        except TelegramError:pass
        self.send('Одобрено и поставлено в очередь.\n\n«'+job['title']+'»\n'+'\n'.join(target_label(k,v) for k,v in targets.items())+
                  '\n\nПроверим открытый доступ на каждой выбранной площадке. Результат — в /status.',
                  [[button('Статус отправок','s')]])

    def callback(self,q):
        message=q.get('message',{})
        if not self.owns(message,q.get('from',{})) or not positive(message.get('message_id')):
            self.api.call('answerCallbackQuery',callback_query_id=q['id'],text='Доступ только у владельца в личном чате.')
            return
        with suppress(TelegramError, OSError, http.client.HTTPException):
            self.api.call('answerCallbackQuery',callback_query_id=q['id'])
        data=q.get('data','')
        if not isinstance(data,str) or len(data)>64 or not data.startswith('k:'):return
        _,action,*parts=data.split(':')
        if action=='s' and not parts:
            self.status()
        elif action=='q' and len(parts)==1 and re.fullmatch(r'[0-9]{1,5}',parts[0]):
            self.pending(int(parts[0]))
        elif action=='v' and len(parts)==1:
            self.video(parts[0])
        elif action in ('p','t','c','d','r','f','a','x') and len(parts)=={'r':3,'f':2,'a':2,'x':2}.get(action,1):
            token=parts[0]
            view,job=self.session(token,message['message_id'],confirmation=action in ('a','x'))
            if action in ('r','f','a','x') and (not view.revision or parts[1]!=view.revision):
                raise ValueError('Список площадок изменился. Проверьте подтверждение заново.')
            if action in ('p','t','c'):self.verify_identity()
            if action in ('p','t'):
                text=job['data']['post'] if action=='p' else threads_copy.preview(job['data']['thread'])
                lines='«'+job['title']+'»\n\n'+text
                for pos in range(0,len(lines),1800):self.send(lines[pos:pos+1800])
            elif action=='c':self.cards(job)
            elif action=='a':self.approve(token,view)
            elif action=='x':self.cancel(token,view)
            elif action=='f':self.confirm(token,view,job)
            elif action=='d':self.choose(token,view,set())
            elif parts[2] in view.routes:self.choose(token,view,view.chosen ^ {parts[2]})

    def update(self,update):
        if 'callback_query' in update:
            callback=update['callback_query']
            try:self.callback(callback)
            except ValueError as exc:
                if self.owns(callback.get('message',{}),callback.get('from',{})):self.send(str(exc))
            return
        message=update.get('message',{})
        if not self.owns(message,message.get('from',{})):return
        command=message.get('text','').strip().split(maxsplit=1)
        command=command[0].split('@',1)[0] if command else ''
        if command in ('/start','/queue'):self.pending()
        elif command=='/status':self.status()


def status(studio):
    return studio.get(STATE,{})


def run(studio,stop):
    binding=studio.get(BINDING)
    if not binding:return
    delay=2
    while not stop.is_set():
        try:
            api=Telegram(channels.env('TELEGRAM_BOT_TOKEN'))
            review=Review(studio,api,binding)
            review.verify_identity()
            if api.call('getWebhookInfo').get('url'):
                studio.put(STATE,dict(username=binding['username'],phase='webhook'))
                stop.wait(60)
                continue
            studio.put(STATE,dict(username=binding['username'],phase='active'))
            offset_key='telegram:review:offset:'+str(binding['bot'])
            offset=studio.get(offset_key,0)
            until=time.monotonic()+300
            while not stop.is_set() and studio.get(BINDING)==binding:
                if time.monotonic()>=until:
                    review.verify_identity()
                    until=time.monotonic()+300
                updates=api.call('getUpdates',offset=offset,limit=30,timeout=20,allowed_updates=['message','callback_query'])
                delay=2
                for item in updates:
                    if stop.is_set() or studio.get(BINDING)!=binding:return
                    try:review.update(item)
                    except Exception:
                        # No provider messages/URLs in logs. Never retry an approval write.
                        pass
                    offset=item['update_id']+1
                    studio.put(offset_key,offset)
            return
        except (ValueError,TelegramError) as exc:
            phase='changed' if isinstance(exc,ValueError) else 'conflict' if exc.code==409 else 'unavailable'
        except Exception:
            phase='unavailable'
        studio.put(STATE,dict(username=binding['username'],phase=phase))
        stop.wait(delay)
        delay=min(60,delay*2)


def start(studio):
    stop=threading.Event()
    if studio.get(BINDING):
        threading.Thread(target=run,args=(studio,stop),daemon=True,name='telegram-review').start()
    return stop


def setup(studio, action):
    if action=='disable':
        studio.put(BINDING,None)
        studio.put(STATE,{})
        print('Личный просмотр отключён.')
        return
    api=Telegram(channels.env('TELEGRAM_BOT_TOKEN'))
    binding=identity(api,channels.env('TELEGRAM_CHAT_ID'))
    if api.call('getWebhookInfo').get('url'):
        raise ValueError('У бота работает webhook. Для просмотра через «Кадр» нужен отдельный режим получения сообщений.')
    if action=='enable':
        studio.put(BINDING,binding)
        studio.put(STATE,dict(username=binding['username'],phase='starting'))
        print('Подключён @'+binding['username']+'. Перезапустите «Кадр».')
    elif action=='hello':
        review=Review(studio,api,binding)
        review.verify_identity()
        review.send('Кадр готов к проверке выпусков. Откройте очередь, выберите ролик и адресатов.',
                    [[button('Открыть очередь','q:0')]],quiet=True)
        print('Меню доставлено в личный чат владельца.')
        try:
            api.call('setMyCommands',scope={'type':'chat','chat_id':binding['owner']},commands=[
                {'command':'queue','description':'Выпуски на проверке'},
                {'command':'status','description':'Статус отправок'},
            ])
        except TelegramError:pass


if __name__=='__main__':
    import argparse
    import connections

    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('enable','disable','hello'))
    args=parser.parse_args()
    connections.load()
    import studio

    try:setup(studio,args.action)
    except ValueError as exc:raise SystemExit(str(exc)) from None
    except TelegramError as exc:raise SystemExit('Telegram вернул '+str(exc.code)+'.') from None
    except Exception:raise SystemExit('Настройка личного просмотра не завершилась.') from None
