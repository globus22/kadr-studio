(()=>{
 const paths={
 home:'M4 4h16v16H4z M10 8l6 4-6 4z', ideas:'M9 18h6m-5 3h4M8 15c0-2-3-3-3-7a7 7 0 0 1 14 0c0 4-3 5-3 7Z',
 jobs:'M4 7h16v14H4z M7 3h10 M10 11l5 3-5 3Z',auto:'M3 5h18v15H3z M7 12l3 3 7-7',stats:'M4 3v17h17 M9 15V9m5 6V4m5 11v-4',
 profile:'M4 7h8m4 0h4M4 17h3m4 0h9M12 4h4v6h-4zM7 14h4v6H7z',
 research:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6',
 connect:'M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-14 0Zm7 10v4',
 arrow:'M5 12h14m-6-6 6 6-6 6',plus:'M12 5v14M5 12h14',clip:'M3 5h13v14H3z M16 10l5-3v10l-5-3',
 pen:'M4 16 16 4l4 4L8 20H4z M13 7l4 4', lock:'M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3',
 attach:'M7 13l8-8a4 4 0 0 1 6 6L10 22A6 6 0 0 1 2 13L13 2m4 6-9 9a1.5 1.5 0 0 1-2-2l8-8'
 };
 window.icon=k=>'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="'+paths[k]+'"/></svg>';
 const page=location.pathname.slice(1)||'home';
 const local=page==='home';
 const link=([k,title])=>{
  const direct=['auto','connect','research'].includes(k);
  const url=direct?'/'+k:'/?view='+k;
  const item=icon(k)+'<span>'+title+'</span>';
  return local&&!direct?'<button type="button" data-go="'+k+'">'+item+'</button>':'<a href="'+url+'" '+(page===k?'aria-current="page"':'')+'>'+item+'</a>';
 };
 const groups=[['Рабочая область',['home','Студия'],['auto','Автопилот'],['jobs','Выпуски'],['stats','Аналитика']],['Материалы',['ideas','Банк идей'],['research','Поиск тем']],['Настройки',['profile','Стиль автора'],['connect','Подключения']]];
 const root=document.createElement('aside');root.id='rail';
 root.innerHTML='<a class="k-logo" href="/"><svg width="34" height="34" viewBox="0 0 36 36" aria-hidden="true"><rect width="36" height="36" rx="10" fill="#5146e5"/><path d="M9 9v18M26 9H19L11 18l8 9h7L18 18Z" fill="white" stroke="white" stroke-width="2" stroke-linejoin="round"/></svg>Кадр</a><nav aria-label="Разделы">'+groups.map(([name,...items])=>'<div><small>'+name+'</small>'+items.map(link).join('')+'</div>').join('')+'</nav><div class="k-foot"><b id="channelName">Мой канал</b><span id="connection">Локальная студия</span></div>';
 document.body.prepend(root);
 const launch=document.createElement('button');
 launch.type='button';launch.className='k-launch';launch.innerHTML=window.icon('plus')+'Задача <kbd>Ctrl K</kbd>';launch.setAttribute('aria-haspopup','dialog');
 root.querySelector('nav').before(launch);
 const modal=document.createElement('dialog');
 modal.id='launcher';modal.setAttribute('aria-labelledby','task-title');
 const actions=[
  ['pen','Составить сценарий','Дать сценаристу исходный текст','home'],
  ['ideas','Выбрать тему','Перейти в банк идей','ideas'],
  ['research','Сравнить ролики','Найти темы по просмотрам','research'],
  ['clip','Смонтировать клип','Вырезать фрагмент из своего видео','cut'],
  ['auto','Проверить выпуски','Посмотреть очередь и выбрать площадки','auto']];
 modal.innerHTML='<div><h2 id="task-title">Новая задача</h2><button aria-label="Закрыть" type="button">×</button></div><input type="search" aria-label="Найти задачу" placeholder="Поиск по задачам" autofocus><section>'+actions.map(([i,title,sub,key])=>'<button type="button" data-task="'+key+'">'+window.icon(i)+'<span><b>'+title+'</b><small>'+sub+'</small></span>'+window.icon('arrow')+'</button>').join('')+'</section><p hidden>Такой задачи нет. Попробуйте «сценарий» или «клип».</p>';
 document.body.append(modal);
 const input=modal.querySelector('input'),rows=[...modal.querySelectorAll('[data-task]')];
 input.oninput=()=>{for(const r of rows)r.hidden=!r.textContent.toLowerCase().includes(input.value.trim().toLowerCase());modal.querySelector('p').hidden=rows.some(r=>!r.hidden)};
 launch.onclick=()=>{input.value='';input.oninput();modal.showModal();input.focus()};
 modal.querySelector('div button').onclick=()=>modal.close();
 document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&(e.code==='KeyK'||e.key.toLowerCase()==='k')){e.preventDefault();modal.open?modal.close():launch.click()}});
 modal.onkeydown=e=>{
  const list=[input,...rows.filter(r=>!r.hidden)];
  if(e.key==='Enter'&&e.target===input){e.preventDefault();list[1]?.click()}
  if(['ArrowUp','ArrowDown'].includes(e.key)){e.preventDefault();list[(list.indexOf(e.target)+(e.key==='ArrowDown'?1:-1)+list.length)%list.length].focus()}
 };
 function focusTask(key){
  if(!['home','cut'].includes(key))return;
  const ready=()=>{
   if(!document.getElementById('source'))return false;
   if(key==='cut'){document.getElementById('cut').open=true;document.getElementById('movie').focus()}
   else document.getElementById('source').focus();
   return true
  };
  if(!ready()){const obs=new MutationObserver(()=>{if(ready())obs.disconnect()});obs.observe(document.body,{childList:true,subtree:true});setTimeout(()=>obs.disconnect(),6000)}
 }
 rows.forEach(row=>row.onclick=()=>{
  modal.close();const key=row.dataset.task;
  if(key==='auto'||key==='research'){location.href='/'+key;return}
  if(!local){location.href='/?view='+(key==='cut'?'home':key)+'&task='+key;return}
  if(key==='ideas'||!document.getElementById('source'))root.querySelector('[data-go="'+(key==='cut'?'home':key)+'"]').click();
  focusTask(key)
 });
 if(local)focusTask(new URLSearchParams(location.search).get('task'));
 window.setChannel=v=>{document.getElementById('channelName').textContent=v?.name||'Кадр'};
 if(!local)fetch('/api/state').then(r=>r.json()).then(s=>window.setChannel(s.channel)).catch(()=>{document.getElementById('connection').textContent='Нет связи'});
})();
