'use strict';
const concepts = [
  ['Диспетчерская','Два календаря и действия по выбранной записи.','Календарь','Открыть, затем действие','Высокая в режиме дня','Нужна практика с сеткой','Карточки выбранного поста'],
  ['Рабочий стол','Текущая работа и следующий приезд на каждом посту.','Посты','Действие сразу на посту','Хорошая для текущей смены','Понятно с первого экрана','Карточки текущих работ'],
  ['Планировщик','Общая шкала времени для переноса и поиска свободных окон.','Шкала','Открыть интервал, изменить','Высокая при сравнении постов','Нужно освоить шкалу','Дневная лента'],
  ['Простая мастерская','Расписание дня и пошаговое создание записи.','Мастерская','Последовательно по шагам','Крупные подписи и действия','Самая низкая нагрузка','Удобная лента и форма'],
  ['Очередь внимания','Задержки, звонки и сбои обмена перед расписанием.','Очередь','Сразу из очереди','Приоритет по срочности','Нужно понять приоритеты','Компактная очередь']
];
const postLabel = post => POST_NAMES[post-1];
const byId = id => state.bookings.find(b=>b.id===Number(id));
const clientOf = b => state.clients.find(c=>c.id===b.client);
const serviceOf = b => state.services.find(s=>s.id===b.service);
const vehicle = b => clientOf(b)?.cars[b.car];
const carLine = b => vehicle(b) ? vehicle(b).car+' · '+vehicle(b).plate : '';
const titleOf = b => b.status==='reserve'?b.reason:clientOf(b)?.name || 'Запись';
const code = b => 'МА-'+b.id;
const spanTime = span => clock(span.start)+'–'+clock(span.end);
const dayLong = day => fmtDate(day,{weekday:'long',day:'numeric',month:'long'});
const dayShort = day => fmtDate(day,{day:'2-digit',month:'2-digit'});
const getPosts = () => ui.post?[ui.post]:[1,2];
const week = () => Array.from({length:7},(_,i)=>addDays(ui.date,i-weekday(ui.date)));
const overdue = b => b.occupancy==='occupied' && isPast(b.span.day,b.span.end);
const bookRows = (day,post) => state.bookings.filter(b=>b.span.day===day && b.span.post===post && !['cancelled'].includes(b.status) && b.occupancy!=='off').sort((a,b)=>a.span.start-b.span.start);
const countOff = () => state.bookings.filter(b=>b.occupancy==='off').length;
const escapeHtml = value => String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
const e = escapeHtml;
function button(label,action,value='',classes='',extra='') {
  return `<button type="button" class="${classes}" data-do="${action}" data-value="${e(value)}" ${extra}>${label}</button>`;
}
const pill = status => `<span class="pill ${status}">${e(labels[status])}</span>`;
const textState = b => overdue(b)?'Задержка':b.occupancy==='off'?'Вне поста':b.occupancy==='resume'?'Продолжение назначено':labels[b.status];
const empty = text => `<div class="empty">${e(text)}</div>`;
const postTitle = post => `<strong>${e(postLabel(post))}</strong>`;
const rangeButton = (day,post,start='',end='',label='Выбрать интервал',classes='') =>
  button(label,'range',[day,post,start,end].join('|'),classes);
function card(b,cls='',style='') {
  const name=titleOf(b), desc=[spanTime(b.span),textState(b),name,carLine(b),serviceOf(b)?.name].filter(Boolean).join(' · ');
  const symbols={reserve:'▰',pending:'!',confirmed:'✓',active:'▸',completed:'–'};
  const content=cls==='symbol'?`<b aria-hidden="true">${symbols[b.status]}</b>`:
    `<strong>${e(b.status==='reserve'?'Резерв · '+name:name)}</strong><span>${e(spanTime(b.span)+' · '+textState(b))}</span><small>${e(carLine(b) || name)}</small>`;
  return button(content,
    'booking',b.id,`event ${b.status} ${cls} ${ui.selected===b.id?'selected':''}`,
    `title="${e(desc)}" aria-label="${e(desc)}" style="${style}"`);
}
function bands(day,post) {
  const {open,close,breakStart,breakEnd}=state.config;
  const rows=bookRows(day,post);
  const cuts=rows.filter(b=>b.status!=='completed' && (b.status!=='reserve'||!isPast(day,b.span.end))).map(b=>b.span);
  const late=state.bookings.find(b=>overdue(b)&&b.span.post===post&&b.span.day<=day&&day===DEMO_DAY);
  if(late) cuts.push({start:late.span.end,end:close});
  if(breakStart<breakEnd) cuts.push({start:breakStart,end:breakEnd});
  let cursor=Math.max(open,day===DEMO_DAY?DEMO_TIME:open);
  const gaps=[];
  if(!state.config.days.includes(weekday(day))||day<DEMO_DAY) return {rows,gaps,late};
  for(const block of cuts.sort((a,b)=>a.start-b.start)) {
    if(block.start-cursor>=state.config.step) gaps.push([cursor,block.start]);
    cursor=Math.max(cursor,block.end);
  }
  if(close-cursor>=state.config.step) gaps.push([cursor,close]);
  return {rows,gaps,late};
}
const percent = t => (t-state.config.open)*100/(state.config.close-state.config.open);
function hours() {
  const {open,close}=state.config;
  const output=[open];
  const stride=close-open>840?120:60;
  for(let t=Math.ceil((open+35)/stride)*stride;t<close-35;t+=stride) output.push(t);
  return [...output,close];
}
function gridLane(day,post,horizontal=false) {
  const {open,close,breakStart,breakEnd}=state.config, {rows,gaps,late}=bands(day,post);
  const axis=(a,b)=>horizontal?`left:${percent(a)}%;width:${percent(b)-percent(a)}%`:`top:${percent(a)}%;height:${percent(b)-percent(a)}%`;
  const breakMark=breakEnd>breakStart?`<div class="break" style="${axis(breakStart,breakEnd)}" title="Перерыв"><span>Перерыв</span></div>`:'';
  const blocked=late?`<div class="blocked" style="${axis(late.span.day<day?open:Math.min(close,Math.max(open,late.span.end)),close)}" title="Пост занят до завершения или физического освобождения"></div>`:'';
  const now=day===DEMO_DAY && DEMO_TIME>open && DEMO_TIME<close?`<div class="now" style="${horizontal?'left':'top'}:${percent(DEMO_TIME)}%" title="Сейчас ${clock(DEMO_TIME)}"></div>`:'';
  return `<div class="lane ${horizontal?'horizontal':''}">
    ${hours().slice(1,-1).map(t=>`<i class="gridline" style="${horizontal?'left':'top'}:${percent(t)}%"></i>`).join('')}
    ${breakMark}${blocked}
    ${gaps.map(([start,end])=>rangeButton(day,post,start,Math.min(end,start+state.config.defaults[post-1]),end-start>=35?'＋ <span>Свободно</span>':'＋','gap '+((end-start)<35?'brief':'' )).replace(' data-do=',` style="${axis(start,end)}" data-gap-end="${end}" title="Свободно ${clock(start)}–${clock(end)}" aria-label="Выбрать время на посту ${e(postLabel(post))}, ${clock(start)}–${clock(end)}" data-do=`)).join('')}
    ${rows.map(b=>{
      const duration=b.span.end-b.span.start;
      const compact=horizontal?duration<85:duration<65;
      const variant=duration<35||(horizontal&&duration<40)?'symbol':compact?'compact':'';
      return card(b,variant,axis(b.span.start,b.span.end));
    }).join('')}${now}</div>`;
}
function timeAxis(horizontal=false) {
  return `<div class="axis ${horizontal?'xaxis':''}" aria-label="Время смены">${hours().map(t=>`<span style="${horizontal?'left':'top'}:${percent(t)}%">${clock(t)}</span>`).join('')}</div>`;
}
function calendarDay() {
  return `<div class="vertical-board panel" style="--post-count:${getPosts().length}">
    <div class="board-head"><span>Время</span>${getPosts().map(post=>`<div>${postTitle(post)}</div>`).join('')}</div>
    <div class="board-body">${timeAxis()}${getPosts().map(post=>gridLane(ui.date,post)).join('')}</div></div>`;
}
function weekBoard() {
  return `<div class="week-board panel">
    <div class="week-title"><strong>Обзор недели</strong><span>${clock(state.config.open)}–${clock(state.config.close)} · выберите день для расписания</span></div>
    <div class="week-grid">${week().map(day=>{
      const working=state.config.days.includes(weekday(day));
      return `<article class="week-day ${day===DEMO_DAY?'today':''}">
        ${button(`<strong>${e(fmtDate(day,{weekday:'short'}))}</strong><span>${dayShort(day)}</span>`,'day',day,'day-chip')}
        ${getPosts().map(post=>{
          const {rows,gaps,late}=bands(day,post);
          return `<div class="week-post"><strong>${e(postLabel(post))}</strong><small>${!working?'Закрыто':late?'Пост удерживается':rows.length+' в расписании'}</small>
          ${rows.slice(0,2).map(b=>button(`${clock(b.span.start)} <span>${e(textState(b))}</span>`,'booking',b.id,'mini '+b.status)).join('')}
          ${rows.length>2?button('Ещё '+(rows.length-2),'day',day,'quiet'):''}
          ${gaps.length?rangeButton(day,post,gaps[0][0],Math.min(gaps[0][1],gaps[0][0]+state.config.defaults[post-1]),'＋ Интервал','quiet'):''}</div>`;
        }).join('')}
      </article>`;
    }).join('')}</div></div>`;
}
function horizontalBoard() {
  return `<div class="panel timeline-board">
    <div class="timeline-heading"><h2>Шкала смены</h2><span>${clock(state.config.open)}–${clock(state.config.close)}</span></div>
    <div class="timeline-axis">${timeAxis(true)}</div>
    ${getPosts().map(post=>`<section class="timeline-row"><header>${postTitle(post)}</header>${gridLane(ui.date,post,true)}</section>`).join('')}
  </div>`;
}
function mobileAgenda(limit=10) {
  return `<div class="mobile-agenda">${getPosts().map(post=>{
    const {rows,gaps,late}=bands(ui.date,post);
    const items=[...rows.map(b=>[b.span.start,card(b)]),...gaps.map(([a,b])=>[a,rangeButton(ui.date,post,a,Math.min(b,a+state.config.defaults[post-1]),`＋ Свободно ${clock(a)}–${clock(b)}`,'mobile-gap')])].sort((a,b)=>a[0]-b[0]);
    return `<section class="panel agenda"><h2>${postTitle(post)}</h2>${late?`<p class="callout">Пост удерживает ${code(late)} после ${clock(late.span.end)}.</p>`:''}${items.slice(0,limit).map(x=>x[1]).join('')||empty('В расписании ничего нет')}
    ${items.length>limit?button('Вся смена · '+items.length+' интервалов','agenda',post):''}</section>`;
  }).join('')}</div>`;
}
function nextAction(b) {
  if(b.sync==='conflict') return button('Сверить изменения','booking',b.id,'primary');
  if(b.status==='pending') return button('Зафиксировать звонок','action','confirm:'+b.id,'primary');
  if(b.occupancy==='off') return button('Назначить продолжение','action','resume:'+b.id,'primary');
  if(b.occupancy==='occupied') return button('Завершить работу','action','finish:'+b.id,'primary');
  if(b.status==='confirmed') return button('Начать работу','action','start:'+b.id,'primary');
  return button('Открыть запись','booking',b.id);
}
function workDesk() {
  return `<div class="desk-grid" style="--post-count:${getPosts().length}">${getPosts().map(post=>{
    const {rows,gaps}=bands(ui.date,post);
    const current=ui.date===DEMO_DAY?state.bookings.find(b=>b.occupancy==='occupied'&&b.span.post===post):null;
    const upcoming=rows.filter(b=>b.id!==current?.id && b.span.start>=DEMO_TIME && !['reserve','completed'].includes(b.status));
    const later=ui.date===DEMO_DAY?upcoming:rows;
    return `<section class="panel desk-post">
      <header>${postTitle(post)}<span>${clock(state.config.open)}–${clock(state.config.close)}</span></header>
      <div class="live-card ${current?'active':''}"><span class="overline">${current?(overdue(current)?'НУЖНО РЕШЕНИЕ':'НА ПОСТУ'):'СОСТОЯНИЕ ПОСТА'}</span>
      <h2>${current?e(vehicle(current)?.car):ui.date===DEMO_DAY?'Свободен':'План смены'}</h2>
      <p>${current?(overdue(current)?'Задержка с '+clock(current.span.end)+' · ':spanTime(current.span)+' · ')+e(serviceOf(current).name):'Выберите время, чтобы добавить запись или резерв.'}</p>
      <div class="actions">${current?nextAction(current):rangeButton(ui.date,post,gaps[0]?.[0],gaps[0]?Math.min(gaps[0][1],gaps[0][0]+state.config.defaults[post-1]):'','Выбрать время','primary')}
      ${current?button('Детали','booking',current.id):''}</div></div>
      <div class="desk-next"><strong>${ui.date===DEMO_DAY?'Следом по плану':'График дня'}</strong>
      ${later.slice(0,2).map(b=>compactRow(b)).join('')||empty('Нет запланированных работ')}</div>
    </section>`;
  }).join('')}</div>`;
}
function compactRow(b) {
  return button(`<time>${clock(b.span.start)}</time><span><strong>${e(titleOf(b))}</strong><small>${e(serviceOf(b)?.name||labels[b.status])}</small></span><span class="dot ${b.status}" title="${e(textState(b))}"></span><span aria-hidden="true">›</span>`,'booking',b.id,'compact-row',
    `aria-label="${e(clock(b.span.start)+' '+titleOf(b)+' '+textState(b))}"`);
}
function simpleDay() {
  return `<div class="simple-wrap">
   <div class="panel simple-start"><span class="overline">НОВАЯ ЗАПИСЬ</span><h2>Кого запишем?</h2><p>Выберите время, клиента и услугу. Для резерва достаточно времени и причины.</p>${button('Начать запись','wizard','','primary')}${button('Резерв','new','reserve')}</div>
   <div class="simple-list panel"><div class="section-head"><h2>Расписание дня</h2><span>${clock(state.config.open)}–${clock(state.config.close)}</span></div>
   <div class="simple-shift">${horizontalBoard()}</div>${mobileAgenda(3)}</div>
  </div>`;
}
function attentionItems() {
  return state.bookings.filter(b=>getPosts().includes(b.span.post) && (overdue(b)||b.sync==='conflict'||b.sync==='error'||b.status==='pending'))
    .sort((a,b)=>Number(overdue(b))-Number(overdue(a)) || Number(b.sync==='conflict')-Number(a.sync==='conflict') || a.span.start-b.span.start);
}
function attentionPanel() {
  const items=attentionItems();
  return `<aside class="panel attention"><div class="section-head"><h2>Требуют внимания</h2><span class="counter">${items.length}</span></div>
  ${items.slice(0,3).map(b=>{
    const tag=overdue(b)?'Задержка':b.sync==='conflict'?'Конфликт версий':b.sync==='error'?'Ошибка отправки':'Ожидает звонка';
    return `<article class="attention-item"><span class="attention-tag">${tag}</span><strong>${e(vehicle(b)?.car||titleOf(b))}</strong><small>${e(postLabel(b.span.post))} · ${spanTime(b.span)} · ${code(b)}</small>
      ${button(overdue(b)?'Разобрать задержку':b.sync==='conflict'?'Сверить версии':b.sync==='error'?'Открыть обмен':'Подтвердить звонок',b.status==='pending'?'action':'booking',b.status==='pending'?'confirm:'+b.id:b.id,'action-link')}</article>`;
  }).join('')||empty('Нет задач для мастера')}
  ${items.length>3?button('Вся очередь · '+items.length,'attention-list'):''}</aside>`;
}
function selectedPanel(b,closable=false) {
  if(!b) return `<aside class="panel context">
    <span class="overline">КОНТЕКСТ</span><h2>Запись или интервал</h2>
    <p>Откройте карточку, чтобы увидеть клиента, автомобиль и доступные действия.</p>
    <hr><h3>На контроле</h3>${attentionItems().slice(0,3).map(compactRow).join('')||empty('Срочных задач нет')}
    <hr>${button('Вне поста · '+countOff(),'section','off','full')}</aside>`;
  return `<aside class="panel context context-selected">${closable?button('×','deselect','','close-context','aria-label="Закрыть сведения"'):''}
    <span class="overline">${code(b)} · ${e(postLabel(b.span.post))}</span>
    <h2>${e(titleOf(b))}</h2><p>${e(carLine(b)||b.reason)}</p>
    ${pill(b.status)}<p><b>${spanTime(b.span)}</b> · ${dayShort(b.span.day)}<br>${e(serviceOf(b)?.name||'Блокировка времени')}</p>
    ${overdue(b)?'<p class="callout">Пост занят до завершения или физического освобождения.</p>':''}
    <div class="actions">${b.status==='reserve'?button('Открыть резерв','detail',b.id,'primary'):nextAction(b).replace('data-do="booking"','data-do="detail"')}
    ${b.occupancy==='occupied'?button('Освободить пост','action','release:'+b.id):''}
    ${['planned','resume'].includes(b.occupancy)&&['confirmed','pending','active'].includes(b.status)?button('Время и пост','action','edit:'+b.id):''}
    ${button('Все детали','detail',b.id)}</div>
    <hr><small class="context-sync">${e(syncLabel(b))}</small>
  </aside>`;
}
function workspace() {
  if(ui.mode==='week') return weekBoard();
  const chosen=byId(ui.selected);
  if(ui.concept===0) return `<div class="workspace split">${calendarDay()}${mobileAgenda()}${selectedPanel(chosen,true)}</div>`;
  if(ui.concept===1) return `<div class="workspace desk">${workDesk()}${horizontalBoard()}${mobileAgenda(5)}</div>`;
  if(ui.concept===2) return `<div class="workspace planner">${horizontalBoard()}${mobileAgenda()}<div class="planner-detail">${selectedPanel(chosen,true)}<aside class="panel planner-legend"><h2>Как читать шкалу</h2><p>Длина карточки соответствует длительности. Полосы под карточками отмечают время, которое удерживает незавершённый ремонт.</p>${legend()}</aside></div></div>`;
  if(ui.concept===3) return simpleDay();
  return `<div class="workspace triage">${attentionPanel()}${calendarDay()}${mobileAgenda()}</div>`;
}
function legend() {
  return Object.keys(colors).map(pill).join('');
}
