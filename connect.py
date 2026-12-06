"""Offline settings window. Existing credentials never enter widgets."""
import os, json, queue, threading, sys
from tkinter import filedialog, simpledialog
import account_check as ac
import tkinter as tk
from tkinter import ttk, messagebox
import connections as vault
import vk_auth

GROUPS = {
    "Telegram": ("Добавьте нового бота в администраторы канала с правом публикации. Вставьте токен в TELEGRAM_BOT_TOKEN и нажмите «Найти канал». Или введите @имя либо ID канала вручную.",
                 "TELEGRAM_CHAT_ID TELEGRAM_BOT_TOKEN"),
    "YouTube": ("Нажмите «Войти в YouTube через Google» и выберите JSON клиента Desktop app. Для аналитики сначала выберите «Читать аналитику». Ключ API нужен только для разведки. Для первого входа видео закрытые.",
                "YOUTUBE_API_KEY YOUTUBE_CHANNEL_ID YOUTUBE_PRIVACY YOUTUBE_ANALYTICS YOUTUBE_CLIENT_ID YOUTUBE_CLIENT_SECRET YOUTUBE_REFRESH_TOKEN YOUTUBE_ACCESS_TOKEN"),
    "VK": ("Укажите ID сообщества и нажмите «Войти через VK ID». Для приложения нужны права «Сообщества», «Стена» и «Видео». Можно также ввести пользовательский токен вручную. Проверка не публикует видео или записи.",
           "VK_GROUP_ID VK_ID_APP VK_ACCESS_TOKEN"),
    "Instagram": ("Вставьте токен Instagram API через Facebook Login. Нажмите «Найти профиль» и выберите профессиональный аккаунт, связанный со страницей Facebook. Для карусели нужен AWS S3.",
                  "INSTAGRAM_USER_ID INSTAGRAM_ACCESS_TOKEN"),
    "Threads": ("Вставьте токен Threads с правами threads_basic и threads_content_publish. Нажмите «Найти профиль» и проверьте имя пользователя.",
                "THREADS_USER_ID THREADS_ACCESS_TOKEN"),
    "AWS S3": ("Для карусели Instagram понадобится отдельная приватная корзина с удалением объектов kadr/. Карточки временно передаются в AWS. Возможны расходы.",
               "KADR_S3_BUCKET KADR_S3_REGION KADR_S3_ACCESS_KEY_ID KADR_S3_SECRET_ACCESS_KEY"),
    "OpenAI": ("Включайте только при согласии на передачу текста и возможные расходы. Для работы без облака оставьте выключенным. В автопилоте внешний сценарист включается отдельно.",
               "STUDIO_USE_AI OPENAI_API_KEY STUDIO_MODEL"),
    "HeyGen": ("Требуются готовый личный аватар и разрешённый голос. Включение двух переключателей означает согласие на платную генерацию и подтверждение прав на внешность и голос.",
               "STUDIO_USE_HEYGEN HEYGEN_CONSENT HEYGEN_API_KEY HEYGEN_AVATAR_ID HEYGEN_VOICE_ID")
}
CHOICES = {
    "YOUTUBE_ANALYTICS": {"Читать аналитику": "1", "Выключить": "0"},
    "YOUTUBE_PRIVACY": {"Закрытый": "private", "По ссылке": "unlisted", "Публичный": "public"},
    "STUDIO_USE_AI": {"Разрешить облачный ИИ": "1", "Выключить": "0"},
    "STUDIO_USE_HEYGEN": {"Разрешить платный рендер": "1", "Выключить": "0"},
    "HEYGEN_CONSENT": {"Подтверждаю права": "1", "Отозвать согласие": "0"}
}
assert {name for _, names in GROUPS.values() for name in names.split()} == vault.FIELDS - {vk_auth.SESSION, vk_auth.PENDING_SESSION}


def main(initial_tab="Telegram"):
    root = tk.Tk()
    title = 'Кадр  •  Подключение VK' if initial_tab == 'VK' else 'Кадр  •  Подключения'
    root.title(title)
    root.geometry("900x680")
    root.minsize(812, 630)
    root.option_add("*Font", "{Segoe UI} 10")
    style = ttk.Style()
    style.configure("Title.TLabel", font=("Segoe UI", 19, "bold"), foreground="#075c4c")
    style.configure("TButton", padding=(9, 6))
    mainbox = ttk.Frame(root, padding=16)
    mainbox.pack(fill="both", expand=True)
    ttk.Label(mainbox, text="Подключения Кадра", style="Title.TLabel").pack(anchor="w")
    ttk.Label(mainbox, text="Только на этом ПК. Пустое поле сохраняет старое значение. Для удаления поставьте галочку.").pack(anchor="w", pady=(2, 12))
    tabs = ttk.Notebook(mainbox)
    tabs.pack(fill="both", expand=True)
    try:
        stored = set(vault.read())
    except Exception:
        messagebox.showerror("Нет доступа", "Проверьте пользователя Windows и файл private.bin. Исходные данные не изменены.")
        root.destroy()
        return
    rows = {}
    for label, (tip, names) in GROUPS.items():
        panel = ttk.Frame(tabs, padding=12)
        tabs.add(panel, text=label)
        panel.columnconfigure(1, weight=1)
        ttk.Label(panel, text=tip, wraplength=714, justify="left").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 10))
        for c, word in enumerate(["Настройка", "Новое значение", "Состояние", "Стереть"]):
            ttk.Label(panel, text=word, foreground="#075c4c").grid(row=1, column=c, sticky="w", padx=5)
        for j, name in enumerate(names.split(), start=2):
            ttk.Label(panel, text=name, font=("Consolas", 10)).grid(row=j, column=0, sticky="w", padx=5)
            if name in CHOICES:
                widget = ttk.Combobox(panel, values=[""]+list(CHOICES[name]), state="readonly", width=26)
            else:
                widget = ttk.Entry(panel, width=26, show="•", exportselection=False)
            widget.grid(row=j, column=1, sticky="ew", padx=5, pady=4)
            status = "Среда Windows" if name in os.environ else "Сохранено" if name in stored else "Не задано"
            ttk.Label(panel, text=status).grid(row=j, column=2, sticky="w", padx=5)
            clear = tk.BooleanVar(value=False)
            ttk.Checkbutton(panel, variable=clear).grid(row=j, column=3)
            rows[name] = (widget, clear)
    ttk.Label(mainbox, text="Переменные среды имеют приоритет. После сохранения перезапустите сервер через Restart.cmd.", wraplength=775).pack(anchor="w", pady=(9, 3))

    def commit():
        changes, erase = {}, set()
        for key, (widget, clear) in rows.items():
            raw = widget.get().strip()
            if raw and clear.get():
                messagebox.showwarning("Выберите действие", "Снимите галочку удаления или очистите поле " + key)
                return
            if clear.get():
                erase.add(key)
            elif raw:
                changes[key] = CHOICES[key][raw] if key in CHOICES else raw
        if not changes and not erase:
            messagebox.showinfo("Подключения", "Изменений нет.")
            return
        prompt = "Записать настроек — " + str(len(changes)) + "."
        if erase:
            prompt += "\nУдалить из хранилища Windows DPAPI — " + ", ".join(sorted(erase))
        if any(changes.get(k) == "1" for k in CHOICES):
            prompt += "\nОблачные операции могут привести к расходам и передаче текста внешнему сервису."
        if not messagebox.askyesno("Сохранить изменения?", prompt, default="no"):
            return
        try:
            values = vault.read()
            for k in erase:
                values.pop(k, None)
            values.update(changes)
            vault.save(values)
        except Exception:
            messagebox.showerror("Ошибка", "Не удалось зашифровать или записать настройки. Проверьте поля, права и доступ к private.bin.")
            return
        messagebox.showinfo("Сохранено", "Сохранено локально. Для применения откройте Restart.cmd. Проверьте адресата перед одобрением.")
        root.destroy()

    def run_async(fn,done):
        pipe=queue.Queue()
        def task():
            try:pipe.put((True,fn()))
            except ac.Guidance as ex:pipe.put((False,str(ex)))
            except Exception:pipe.put((False,'Не удалось проверить доступ. Проверьте сеть, тип приложения, права и ключи.'))
        def poll():
            if pipe.empty():root.after(180,poll);return
            success,result=pipe.get()
            for b in bottom.winfo_children():b.state(['!disabled'])
            root.title(title)
            if success:done(result)
            else:messagebox.showwarning('Подключения',result)
        for b in bottom.winfo_children():b.state(['disabled'])
        root.title('Кадр  •  Ожидание ответа сервиса…')
        threading.Thread(target=task,daemon=True).start()
        root.after(180,poll)

    def current(label):
        stored_values=vault.read()
        d={}
        for k in GROUPS[label][1].split():
            w,clear=rows[k]
            if not clear.get():
                if w.get().strip() and k not in CHOICES:d[k]=w.get().strip()
                elif k in stored_values:d[k]=stored_values[k]
            if k in os.environ:d[k]=os.environ[k]
        return d

    def verify():
        label=tabs.tab(tabs.select(),'text')
        if label not in ('Telegram','YouTube','VK','Instagram','Threads'):
            messagebox.showinfo('Доступ','Выберите вкладку социальной площадки.');return
        d=current(label)
        def check():
            if label == 'VK' and not d.get('VK_ACCESS_TOKEN') and vault.read().get(vk_auth.SESSION):
                d['VK_ACCESS_TOKEN'] = vk_auth.current_token()
            return ac.check(label,d)
        run_async(check,lambda info:messagebox.showinfo('Проверка без публикаций',info+'\nПубликаций не было.'))

    def find_profile(label):
        field=ac.PROFILE_IDS[label]
        token_key=label.upper()+'_ACCESS_TOKEN'
        if field in os.environ or (token_key in os.environ and rows[token_key][0].get().strip()):
            messagebox.showwarning(label,'Переменные среды Windows имеют приоритет. Проверьте их перед выбором аккаунта.')
            return
        snapshot=current(label)
        token=snapshot.get(token_key,'')
        def unchanged():
            if tabs.tab(tabs.select(),'text')!=label or current(label)!=snapshot:
                messagebox.showwarning(label,'Данные изменились. Повторите поиск на нужной вкладке.')
                return False
            return True
        def select(options):
            if not unchanged():return
            dialog=tk.Toplevel(root)
            dialog.title(label+'  •  Выберите получателя')
            dialog.transient(root)
            dialog.resizable(True,False)
            box=ttk.Frame(dialog,padding=16)
            box.pack(fill='both',expand=True)
            ttk.Label(box,text='Выберите аккаунт для проверки. Ничего не будет опубликовано.').pack(anchor='w')
            choice=ttk.Combobox(box,state='readonly',width=64,values=[f'{name}   ·   ID {uid}' for uid,name in options])
            choice.pack(fill='x',pady=12)
            if len(options)==1:choice.current(0)
            def confirm():
                index=choice.current()
                if index<0:
                    choice.focus_set()
                    return
                uid,_=options[index]
                dialog.destroy()
                if not unchanged():return
                def apply(info):
                    if not unchanged():return
                    w,clear=rows[field]
                    clear.set(False);w.delete(0,'end');w.insert(0,uid)
                    messagebox.showinfo(label,info+'\nID подставлен. Нажмите «Сохранить и закрыть». Возможность публикации не проверялась.')
                run_async(lambda:ac.check(label,{field:uid,token_key:token}),apply)
            ttk.Button(box,text='Отмена',command=dialog.destroy).pack(side='right')
            accept=ttk.Button(box,text='Проверить и подставить ID',command=confirm)
            accept.pack(side='right',padx=6)
            if len(options)>1:accept.state(['disabled'])
            choice.bind('<<ComboboxSelected>>',lambda event:accept.state(['!disabled']))
            dialog.bind('<Escape>',lambda event:dialog.destroy())
            dialog.grab_set()
            choice.focus_set()
        run_async(lambda:ac.discover(label,token),select)

    def find_tg():
        import find_channel
        tabs.select(0)
        tok=rows["TELEGRAM_BOT_TOKEN"][0].get().strip() or vault.read().get("TELEGRAM_BOT_TOKEN","")
        tok=os.environ.get("TELEGRAM_BOT_TOKEN",tok)
        def apply(result):
            cid,info=result
            if messagebox.askyesno("Найден канал",info+"\nИспользовать этот канал в «Кадре»?"):
                w,clear=rows['TELEGRAM_CHAT_ID']
                clear.set(False);w.delete(0,'end');w.insert(0,cid)
        run_async(lambda:find_channel.find(tok),apply)

    def login():
        tabs.select(1)
        filename=filedialog.askopenfilename(title='Выберите JSON клиента Google типа Desktop app',filetypes=[('Google OAuth','*.json')])
        if not filename:return
        try:
            with open(filename,encoding='utf-8-sig') as src:client=json.load(src)['installed']
            if not isinstance(client,dict) or not client.get('client_id') or not client.get('client_secret'):raise ValueError()
        except Exception:
            messagebox.showerror('YouTube','Выберите файл учётных данных OAuth типа Desktop app из Google Cloud.');return
        analytics=rows['YOUTUBE_ANALYTICS'][0].get()=='Читать аналитику'
        def received(result):
            title,fields=result
            previous=vault.read()
            mode=ac.youtube_reconnect_privacy(previous,fields['YOUTUBE_CHANNEL_ID'])
            if previous.get('YOUTUBE_CHANNEL_ID')==fields['YOUTUBE_CHANNEL_ID']:
                choice,clear=rows['YOUTUBE_PRIVACY']
                mode='private' if clear.get() else CHOICES['YOUTUBE_PRIVACY'].get(choice.get(),mode)
            fields['YOUTUBE_PRIVACY']=mode
            caption=next(n for n,z in CHOICES['YOUTUBE_PRIVACY'].items() if z==mode)
            if not messagebox.askyesno('Выбран канал', 'Подставить данные канала «'+title+'» в форму? Режим после одобрения — «'+caption+'». Для записи нажмите «Сохранить и закрыть».'):return
            for k,v in fields.items():
                widget,clear=rows[k];clear.set(False)
                if k in CHOICES:widget.set(next(n for n,z in CHOICES[k].items() if z==v))
                else:widget.delete(0,'end');widget.insert(0,v)
        run_async(lambda:ac.google(client,analytics),received)

    def login_vk():
        snapshot = current('VK')
        gid = snapshot.get('VK_GROUP_ID', '')
        if not gid:
            messagebox.showinfo('VK', 'Сначала укажите числовой ID сообщества в поле VK_GROUP_ID.')
            return
        if os.environ.get('VK_ACCESS_TOKEN'):
            messagebox.showwarning('VK', 'Переменная среды VK_ACCESS_TOKEN имеет приоритет. Уберите её перед входом через VK ID.')
            return
        app_id = snapshot.get('VK_ID_APP') or simpledialog.askstring('VK ID', 'Введите числовой ID приложения из кабинета VK ID.', parent=root)
        if not app_id:
            return

        def authorize():
            session = vk_auth.login(app_id.strip())
            info = ac.check('VK', dict(VK_GROUP_ID=gid, VK_ACCESS_TOKEN=session['access_token']))
            return session, info

        def received(result):
            session, info = result
            if current('VK') != snapshot:
                messagebox.showwarning('VK', 'Настройки изменились во время входа. Повторите подключение.')
                return
            if not messagebox.askyesno('Проверка без публикаций', info+'\nСохранить это подключение для отправки одобренных выпусков?'):
                return
            try:
                values = vault.read()
                values.pop('VK_ACCESS_TOKEN', None)
                values.pop(vk_auth.PENDING_SESSION, None)
                values.update(VK_GROUP_ID=gid, VK_ID_APP=session['app_id'],
                              VK_ID_SESSION=json.dumps(session, separators=(',', ':')))
                vault.save(values)
            except (OSError, ValueError):
                messagebox.showerror('VK', 'Не удалось сохранить подключение в защищённом хранилище Windows.')
                return
            messagebox.showinfo('VK', 'Подключение сохранено. Публикаций не было. Перезапустите сервер «Кадра» для применения.')
            root.destroy()

        run_async(authorize, received)

    bottom = ttk.Frame(mainbox)
    bottom.pack(fill="x", pady=3)
    actions={'Telegram':('Найти канал',find_tg),'YouTube':('Войти в YouTube через Google',login)}
    for service in ac.PROFILE_IDS:
        actions[service]=('Найти сообщество' if service=='VK' else 'Найти профиль',lambda label=service:find_profile(label))
    primary=ttk.Button(bottom)
    vk_login=ttk.Button(bottom, text='Войти через VK ID', command=login_vk)
    def change_action(event=None):
        label=tabs.tab(tabs.select(),'text')
        item=actions.get(label)
        if item:
            primary.configure(text=item[0],command=item[1])
            primary.pack(side='left',padx=4,before=verify_button)
        else:primary.pack_forget()
        if label == 'VK':
            vk_login.pack(side='left',padx=4,before=primary)
        else:
            vk_login.pack_forget()
    verify_button=ttk.Button(bottom,text="Проверить доступ",command=verify)
    verify_button.pack(side="left")
    if initial_tab in GROUPS:
        tabs.select(list(GROUPS).index(initial_tab))
    tabs.bind('<<NotebookTabChanged>>',change_action)
    change_action()
    ttk.Button(bottom, text="Сохранить и закрыть", command=commit).pack(side="right")
    ttk.Button(bottom, text="Отмена", command=root.destroy).pack(side="right", padx=8)
    root.mainloop()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv)==2 else "Telegram")

