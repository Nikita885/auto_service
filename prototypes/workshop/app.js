'use strict';
const app=document.querySelector('#app'), dialog=document.querySelector('#dialog');
const dispatcher=document.documentElement.dataset.layout==='dispatcher';
const key='local-workshop-demo-1';
const saved=()=>{try{return JSON.parse(localStorage.getItem(key));}catch{return null;}};
let state=saved()?.state || seed();
DEMO_DAY=saved()?.day || INITIAL_DAY;
DEMO_TIME=saved()?.time ?? 690;
const ui={concept:0,section:'compare',date:DEMO_DAY,post:0,mode:'day',selected:null,scenario:'normal',filter:'all',query:'',scope:'catalog'};
document.documentElement.dataset.theme=saved()?.theme||'light';
const sections=[['work','Расписание'],['records','Записи'],['clients','Клиенты'],['services','Услуги'],['settings','Настройки'],['sync','Обмен с 1С']];
const scenarios=[['normal','Обычная смена'],['empty','Пустое расписание'],['busy','Много записей'],['loading','Загрузка'],['error','Ошибка загрузки'],['offline','Нет связи'],['conflict','Конфликт версий']];
let notifyTimer, loadTimer;
function persist() {
  localStorage.setItem(key,JSON.stringify({state:ui.restore||state,day:DEMO_DAY,time:DEMO_TIME,theme:document.documentElement.dataset.theme}));
}
function notify(text) {
  const toast=document.querySelector('#toast'); toast.textContent=text; toast.classList.add('visible');
  clearTimeout(notifyTimer); notifyTimer=setTimeout(()=>toast.classList.remove('visible'),3600);
}
function route() {
  const slug=location.hash.slice(1);
  ui.section=dispatcher||slug?'work':'compare';
  ui.concept=dispatcher?0:Math.min(4,Math.max(0,Number(slug)||1)-1);
  ui.selected=null; render();
}
function compare() {
  return `<main class="comparison">
    <div class="compare-hero"><span class="overline">ПОЛЕВАЯ 4 · ЛОКАЛЬНЫЕ ПРОТОТИПЫ</span><h1>Пять вариантов мастерской</h1>
    <p>Откройте любой макет и попробуйте одну и ту же смену. Записи, услуги и настройки сохраняются в этом браузере и доступны во всех вариантах.</p>
    <a class="button primary" href="dispatcher.html">Открыть выбранную диспетчерскую</a></div>
    <div class="concept-grid">${concepts.map(([name,desc],i)=>`<article class="panel concept"><div class="thumbnail t${i}"><i></i><i></i><i></i><i></i><i></i></div><h2>${name}</h2><p>${desc}</p><a class="button" href="#${i+1}">Открыть вариант <span aria-hidden="true">↗</span></a></article>`).join('')}</div>
    <section class="panel comparison-table"><h2>Сравнение типовых действий</h2><div class="table-wrap"><table><thead><tr><th>Вариант</th><th>Скорость</th><th>Читаемость</th><th>Обучаемость</th><th>Телефон</th></tr></thead><tbody>
    ${concepts.map(([name,,,speed,read,learn,mobile],i)=>`<tr><th><a href="#${i+1}">${name}</a></th><td>${speed}</td><td>${read}</td><td>${learn}</td><td>${mobile}</td></tr>`).join('')}</tbody></table></div>
    <p><strong>Рекомендация — рабочий стол.</strong> Мастер видит машину, занимающую каждый пост, следующее назначение и всю смену. Текущую работу можно завершить с карточки поста, а длинный ремонт и задержку видно без открытия записи.</p>
    <small>Оценка основана на устройстве сценариев и проверке интерфейса. Время работы мастеров не замерялось.</small></section>
    <section class="panel comparison-table comparison-notes">
      <details><summary>Что показали Excel и текущая мастерская</summary>
      <p>Excel задаёт два поста, 15-минутный шаг, цветовые подсказки, выделение свободного интервала и возврат ремонта после паузы. В мастерской уже есть интервальные карточки, резерв, подтверждение звонком, освобождение поста и настройка графика. Эти сценарии легли в основу макетов.</p>
      <ul><li>Панель действий показывает много команд одновременно. Клик выделяет запись, а для деталей требуется дополнительное действие.</li>
      <li>Календарь сжимает строки под доступную высоту. На коротких событиях исчезают подробности, а при большом числе записей сложнее заметить, что требует решения.</li>
      <li>Чтобы разобраться с задержкой, мастер сопоставляет предупреждение, занятую машину и будущие записи в разных частях экрана.</li></ul></details>
      <details><summary>Как устроена тестовая модель</summary>
      <p>У записи есть статус ремонта, назначение интервала, физическая занятость, состояние обмена и сведения об оплате из 1С. Истёкший резерв перестаёт блокировать время. Задержка удерживает пост, а раннее завершение освобождает его без сдвига следующих клиентов. Продолжение меняет интервал и сохраняет номер и историю ремонта.</p>
      <p>Подтверждение фиксирует состоявшийся звонок. Отмена хранит причину и ставит изменение в очередь. При встречном изменении мастер выбирает время сайта или 1С. Сведения об оплате и чеке доступны для чтения. Для финансовых операций нужен отдельный защищённый сценарий.</p></details>
      <details><summary>Что моделирует демо-обмен с 1С</summary>
      <p>В текущей мастерской видны номер заявки, реквизиты заказа-наряда, итог и ошибка обмена. В коде обмена предусмотрена сверка версий. Пользовательский выбор версии и таблица работ и материалов в карточке — предлагаемые интерфейсы на вымышленных данных. Демо-обмен меняет состояние в браузере.</p>
      <p>Для полной проверки создайте онлайн-запись в свободном интервале, подтвердите звонок, переведите часы демо к выбранному времени и начните работу. Освободите пост или завершите ремонт. Затем выполните демо-обмен и откройте «Работы и материалы».</p></details>
    </section>
  </main>`;
}
function topbar() {
  return `<header class="topbar"><a href="${dispatcher?'dispatcher.html':'#'}" class="brand"><span class="brandmark" aria-hidden="true">М</span><span>МойАвтоСервис<small>Мастерская · Полевая 4</small></span></a>
  ${ui.section==='compare'?'':`<nav aria-label="Разделы">${sections.map(([id,n])=>button(id==='work'?concepts[ui.concept][2]:n,'section',id,ui.section===id?'tab current':'tab',ui.section===id?'aria-current="page"':'')).join('')}</nav>`}
  <div class="top-actions">${dispatcher?`<button type="button" class="quiet" popovertarget="demo-tools">Демо</button>
    <div id="demo-tools" class="panel demo-popover" popover>${demoControls()}</div>`:ui.section==='compare'?'':'<a class="button quiet" href="#">Сравнить</a>'}
  ${button(document.documentElement.dataset.theme==='dark'?'☀':'☾','theme','','theme','aria-label="Переключить тему"')}</div></header>`;
}
function switcher() {
  return `<div class="switcher"><div class="concept-tabs" aria-label="Варианты">${concepts.map(([name],i)=>`<a href="#${i+1}" ${i===ui.concept?'aria-current="page"':''}>${name}</a>`).join('')}</div>
  <div class="demo-tools"><label class="sr" for="concept-mobile">Вариант</label><select id="concept-mobile" data-change="concept">${concepts.map(([name],i)=>`<option value="${i+1}" ${i===ui.concept?'selected':''}>${name}</option>`).join('')}</select>
  ${demoControls()}</div></div>`;
}
function demoControls() {
  return `<label class="sr" for="scenario">Состояние демо</label><select id="scenario" data-change="scenario">${scenarios.map(([id,n])=>`<option value="${id}" ${ui.scenario===id?'selected':''}>${n}</option>`).join('')}</select>
    ${button(clock(DEMO_TIME),'simulation','','quiet','aria-label="Изменить время демо" title="Изменить время демо"')}${button('Сброс','reset','','quiet')}`;
}
function workHead() {
  const [name,desc]=concepts[ui.concept];
  return `<div class="page-head"><div><div class="kicker"><span class="indicator"></span> Полевая 4 <span>·</span> Демо, ${clock(DEMO_TIME)}</div><h1>${name}</h1>
    <p>${dispatcher?'Выберите свободное время на нужном посту или откройте запись.':desc}</p></div><div class="actions">
    ${button('Вне поста <span class="counter">'+countOff()+'</span>','section','off')}${dispatcher?button('Резерв','new','reserve'):''}
    ${button('＋ Новая запись',ui.concept===3?'wizard':'new','booking','primary')}</div></div>
    <div class="toolbar panel">
      <div class="date-tools" aria-label="Период">${button('‹','date',-1,'arrow','aria-label="Предыдущий период"')}
      <label class="date-input ${ui.date===DEMO_DAY?'today':''}"><span>${ui.mode==='day'?e(dayLong(ui.date)):dayShort(week()[0])+'–'+dayShort(week()[6])}</span><input type="date" data-change="date" aria-label="Выбрать дату" value="${ui.date}"></label>
      ${button('›','date',1,'arrow','aria-label="Следующий период"')}${button('Сегодня','today','','quiet')}</div>
      <div class="segmented" aria-label="Масштаб">${['day','week'].map((m,i)=>button(i?'Неделя':'День','mode',m,ui.mode===m?'on':'','aria-pressed="'+(ui.mode===m)+'"')).join('')}</div>
      <div class="segmented posts" aria-label="Посты">${['Оба поста',...POST_NAMES].map((n,i)=>button(e(n),'post',i,ui.post===i?'on':'','aria-pressed="'+(ui.post===i)+'"')).join('')}</div></div>`;
}
function render() {
  for(const [name,value] of Object.entries(state.config.colors)){
    document.documentElement.style.setProperty('--'+name,value);
    const channels=value.slice(1).match(/../g).map(s=>parseInt(s,16)/255).map(v=>v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4);
    const light=channels[0]*0.2126+channels[1]*0.7152+channels[2]*0.0722;
    document.documentElement.style.setProperty('--ink-'+name,light>0.179?'#000000':'#ffffff');
  }
  app.dataset.concept=String(ui.concept);
  app.innerHTML=topbar()+(ui.section==='compare'?compare():(dispatcher?'':switcher())+`<main class="main ${ui.section==='work'?'work':''}">${ui.section==='work'?workPage():sectionPage()}</main>`);
}
function workPage() {
  let body=workspace();
  if(ui.scenario==='loading') body='<div class="panel unavailable" role="status"><div class="spinner"></div><h2>Загружаем расписание…</h2></div>';
  if(ui.scenario==='error') body='<div class="panel unavailable"><h2>Расписание не загрузилось</h2><p>Попробуйте ещё раз. Данные в этом браузере сохранены.</p>'+button('Повторить','scenario','loading','primary')+'</div>';
  const late=state.bookings.filter(overdue);
  let banner=ui.scenario==='offline'?'Связь с 1С отсутствует. Изменения сохраняются в очереди.':ui.scenario==='conflict'?'В демо есть встречное изменение в 1С. Откройте МА-107 для сверки.':null;
  if(!banner&&late.length&&ui.date===DEMO_DAY&&ui.concept!==4) banner=`${e(postLabel(late[0].span.post))} · задержка с ${clock(late[0].span.end)}. Пост физически занят.`;
  return workHead()+(banner?`<div class="banner" role="status"><span>▲</span><span>${banner}</span>
    ${!['offline','conflict'].includes(ui.scenario)?button('Разобрать','detail',late[0].id,'quiet'):button('Открыть обмен','section','sync','quiet')}</div>`:'')+
    body+`<footer class="work-foot"><div class="legend">${legend()}</div><span>Обновление 1С · ${e(state.lastSync)}</span></footer>`;
}
function heading(title,summary,actions='') {
  return `<div class="page-head"><div><div class="kicker"><span class="indicator"></span> Полевая 4 · локальное демо</div><h1>${title}</h1><p>${summary}</p></div><div class="actions">${actions}</div></div>`;
}
function matches(words) {
  const value=ui.query.toLowerCase().trim();
  return words.some(w=>{
    const term=String(w||'').toLowerCase();
    return term.includes(value)||(/[0-9]{3}/.test(value.replace(/\D/g,''))&&value.replace(/[0-9+()\s-]/g,'')===''&&term.replace(/\D/g,'').includes(value.replace(/\D/g,'')));
  });
}
function recordList() {
  const rows=state.bookings.filter(b=>b.status!=='reserve'&&(ui.filter==='all'||b.status===ui.filter||(ui.filter==='off'&&b.occupancy==='off'))&&
    matches([code(b),titleOf(b),clientOf(b)?.phone,carLine(b)])).sort((a,b)=>b.span.day.localeCompare(a.span.day)||a.span.start-b.span.start);
  return rows.length?`<div class="table-wrap"><table><thead><tr><th>Запись</th><th>Клиент и автомобиль</th><th>Дата и пост</th><th>Состояние</th><th>Обмен</th></tr></thead><tbody>
  ${rows.map(b=>`<tr><th>${button(code(b),'detail',b.id,'action-link')}</th><td><strong>${e(titleOf(b))}</strong><small>${e(carLine(b))} · ${e(clientOf(b)?.phone)}</small></td>
  <td>${dayShort(b.span.day)} · ${spanTime(b.span)}<small>${e(postLabel(b.span.post))}</small></td><td>${pill(b.status)}<small>${e(textState(b))}</small></td>
  <td>${e(syncLabel(b))}</td></tr>`).join('')}</tbody></table></div>`:empty('Записи не найдены');
}
function clientList() {
  const rows=state.clients.filter(c=>matches([c.name,c.phone,...c.cars.flatMap(v=>[v.car,v.plate]),...state.bookings.filter(b=>b.client===c.id).map(code)]));
  return rows.length?`<div class="client-grid">${rows.map(c=>`<article class="panel client"><h2>${e(c.name)}</h2><p>${e(c.phone)}</p><small>${e(c.cars.map(v=>v.car+' · '+v.plate).join(', '))}</small>${button('Карточка клиента','client',c.id,'action-link')}</article>`).join('')}</div>`:empty('Клиенты не найдены');
}
function searchbar(records=false) {
  return `<div class="search-panel panel"><input type="search" data-input="query" placeholder="Имя, телефон, код или автомобиль" aria-label="Поиск" value="${e(ui.query)}">
   ${records?`<select data-change="filter" aria-label="Статус">${[['all','Все статусы'],['off','Вне поста'],...Object.entries(labels).filter(([id])=>!['today','reserve'].includes(id))].map(([id,n])=>`<option value="${id}" ${id===ui.filter?'selected':''}>${n}</option>`).join('')}</select>`:''}</div>`;
}
function sectionPage() {
  if(ui.section==='records') return heading('Записи','Поиск, статусы и история посещений.',button('＋ Новая запись','new','booking','primary'))+searchbar(true)+`<section class="panel" id="results">${recordList()}</section>`;
  if(ui.section==='clients') return heading('Клиенты','Автомобили и история посещений.',button('Записать нового клиента','new','new-client','primary'))+searchbar()+`<section id="results">${clientList()}</section>`;
  if(ui.section==='off') return heading('Машины вне поста','Ремонт открыт. Физический пост свободен с момента освобождения.')+`<section class="client-grid">${state.bookings.filter(b=>b.occupancy==='off').map(b=>`<article class="panel client"><span class="overline">${code(b)}</span><h2>${e(carLine(b))}</h2><p>${e(titleOf(b))} · ${e(b.reason)}</p><div class="actions">${nextAction(b)}${button('Детали','detail',b.id)}</div></article>`).join('')||empty('Машин вне поста нет')}</section>`;
  if(ui.section==='services') return servicesPage();
  if(ui.section==='settings') return settingsPage();
  return syncPage();
}
function servicesPage() {
  const rows=state.services.filter(s=>ui.scope==='catalog'||s.published);
  return heading('Услуги','Тестовый справочник 1С и витрина онлайн-записи.',button('Получить новую услугу из демо 1С','import','','primary'))+
  `<section class="panel service-panel"><div class="actions">
  ${button('Справочник 1С · '+state.services.length,'scope','catalog',ui.scope==='catalog'?'primary':'')}
  ${button('Опубликовано · '+state.services.filter(s=>s.published).length,'scope','published',ui.scope==='published'?'primary':'')}</div>
  <div class="table-wrap"><table><thead><tr><th>Код 1С</th><th>Услуга</th><th>Цена</th><th>Онлайн-запись</th></tr></thead><tbody>
  ${rows.map(s=>`<tr><td>${e(s.id)}</td><th>${e(s.name)}</th><td>${money(s.price)}</td><td>${button(s.published?'Снять с публикации':'Опубликовать','publish',s.id,s.published?'':'action-link',`aria-label="${s.published?'Снять с публикации':'Опубликовать'}: ${e(s.name)}"`)}</td></tr>`).join('')}</tbody></table></div></section>`;
}
const field = (name,html) => `<label class="field"><span>${name}</span>${html}</label>`;
const input = (name,type='text',value='',extra='') => `<input name="${name}" type="${type}" value="${e(value)}" ${extra}>`;
const option = (value,label,selected=false) => `<option value="${e(value)}" ${selected?'selected':''}>${e(label)}</option>`;
const select = (name,options) => `<select name="${name}">${options.join('')}</select>`;
function settingsPage() {
  const c=state.config;
  return heading('Настройки точки','Изменения графика проверяются по существующим записям и резервам.')+`<form id="settings-form" class="settings-grid">
  <section class="panel settings"><h2>Рабочее время</h2><div class="days">${['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].map((d,i)=>`<label><input name="days" value="${i}" type="checkbox" ${c.days.includes(i)?'checked':''}>${d}</label>`).join('')}</div>
  <div class="form-grid">${field('Открытие',input('open','time',clock(c.open),'required'))}${field('Закрытие',input('close','time',clock(c.close),'required'))}
  ${field('Начало перерыва',input('breakStart','time',c.breakStart===c.breakEnd?'':clock(c.breakStart)))}${field('Конец перерыва',input('breakEnd','time',c.breakStart===c.breakEnd?'':clock(c.breakEnd)))}</div></section>
  <section class="panel settings"><h2>Посты и длительность</h2><div class="form-grid">${POST_NAMES.map((name,i)=>field(name+' · по умолчанию, мин',input('default'+i,'number',c.defaults[i],'min="15" max="480" step="5" required'))).join('')}
  ${field('Шаг длительности, мин',select('step',[15,30,45,60].map(n=>option(n,n,c.step===n))))}</div>
  <p>Длительность новых и изменённых интервалов должна быть кратна шагу.</p></section>
  <section class="panel settings"><h2>Цвета состояний</h2><div class="colors">${Object.entries(c.colors).map(([id,color])=>field(labels[id],input(id,'color',color))).join('')}</div>
  ${button('Восстановить стандартные','colors')}</section>
  <div class="settings-save"><p class="form-error" role="alert"></p><button class="primary">Сохранить настройки</button></div></form>`;
}
function syncPage() {
  const rows=state.bookings.filter(b=>['queued','error','conflict'].includes(b.sync));
  return heading('Обмен с 1С','Симуляция доставки заявок и чтения заказов-нарядов.',button('Провести демо-обмен','sync','','primary'))+
  `<section class="panel settings"><h2>${ui.scenario==='offline'?'Нет связи':'Последнее успешное обновление'}</h2><p>${e(state.lastSync)} · демо 1С</p>
  ${rows.map(b=>`<div class="sync-row"><span><strong>${code(b)} · ${e(titleOf(b))}</strong><small>${e(syncLabel(b))}</small></span>${button('Открыть','detail',b.id)}</div>`).join('')||empty('Очередь пуста')}</section>`;
}
function openDialog(title,body,save,handler,cls='') {
  const wasOpen=dialog.open;
  dialog.className=cls;
  dialog.innerHTML=`<form><header><h2 id="dialog-title">${e(title)}</h2>${button('×','close','','dialog-close','aria-label="Закрыть"')}</header>
    <div class="dialog-body">${body}<p class="form-error" role="alert"></p></div>
    ${save?`<footer>${button('Отмена','close')}<button class="primary" type="submit">${e(save)}</button></footer>`:''}</form>`;
  dialog.querySelector('form').onsubmit=event=>{
    event.preventDefault();
    if(handler){
      const error=handler(Object.fromEntries(new FormData(event.currentTarget)));
      if(error) dialog.querySelector('.form-error').textContent=error;
    }
  };
  updateSpanFields(dialog.querySelector('form'));
  if(!wasOpen) dialog.showModal();
  else (dialog.querySelector('input,select,textarea,.dialog-close'))?.focus();
}
function done(message) {
  dialog.close(); persist(); render(); notify(message);
}
function detail(b) {
  const client=clientOf(b), span=b.span;
  if(b.status==='reserve'){
    openDialog('Резерв · '+b.reason,`<p>${e(dayLong(span.day))} · ${spanTime(span)} · ${e(postLabel(span.post))}</p>
      <p>${isPast(span.day,span.end)?'Резерв истёк и не блокирует расписание.':'Время удерживается за мастером.'}</p>
      <div class="actions">${!isPast(span.day,span.end)?button('Записать в резерв','action','use:'+b.id,'primary'):''}${button('Снять резерв','action','unreserve:'+b.id)}</div>`,null,null,'drawer');
    return;
  }
  const actions=[];
  if(b.status==='pending') actions.push(['Подтвердить звонок','confirm']);
  if(['planned','resume'].includes(b.occupancy)&&['confirmed','active'].includes(b.status)) actions.push(['Начать работу','start']);
  if(b.occupancy==='occupied') actions.push(['Завершить работу','finish'],['Машина убрана с поста','release'],['Изменить длительность','edit']);
  if(b.occupancy==='off') actions.push(['Назначить продолжение','resume'],['Завершить ремонт','finish']);
  if(b.occupancy==='planned'||b.occupancy==='resume') actions.push(['Время и пост','edit']);
  if(!['cancelled','completed'].includes(b.status)&&b.occupancy!=='occupied') actions.push(['Отменить запись','cancel']);
  const order=b.order;
  openDialog('Запись '+code(b),`
    <div class="detail-title">${pill(b.status)}<h3>${e(titleOf(b))}</h3><p>${e(carLine(b))} · ${e(client?.phone)}</p>${button('Карточка клиента','client',b.client,'action-link')}</div>
    <dl><dt>Услуга</dt><dd>${e(serviceOf(b)?.name)} · ${money(serviceOf(b)?.price||0)}</dd>
    <dt>Интервал</dt><dd>${dayShort(span.day)} · ${spanTime(span)} · ${e(postLabel(span.post))}</dd>
    <dt>Пост</dt><dd>${e(({planned:'Запланирован',occupied:'Физически занят',off:'Машина вне поста',resume:'Продолжение назначено',released:'Освобождён'})[b.occupancy])}</dd>
    <dt>Оплата</dt><dd>${e(order?.payment||'Данные 1С пока отсутствуют')}</dd></dl>
    ${overdue(b)?`<p class="callout">Задержка с ${clock(span.end)}. ${e(b.reason||'Ремонт продолжается.')} Пост удерживается до завершения или физического освобождения.</p>`:''}
    ${b.reason&&!overdue(b)?`<p class="callout">${e(b.reason)}</p>`:''}
    <div class="actions detail-actions">${actions.map(([label,action],i)=>button(label,'action',action+':'+b.id,i===0?'primary':action==='cancel'?'danger':'')).join('')}</div>
    <section class="detail-section"><h3>Демо 1С</h3><p><strong>${e(syncLabel(b))}</strong> · заявка ${e('ЗАЯ-'+b.id)}</p><small>Последнее успешное обновление · ${e(state.lastSync)}</small>
    ${b.sync==='conflict'?'<p class="callout">Сайт и 1С изменили одну заявку. Перед отправкой требуется выбор версии.</p>'+button('Сверить версии','action','reconcile:'+b.id,'primary'):''}
    ${b.sync==='error'?'<p class="callout">Демо 1С не приняла последнюю отправку. Изменения сохранены в очереди.</p>'+button('Повторить отправку','sync') :''}
    ${order?`<p><b>${e(order.number)}</b> · ${e(order.state)} · ${money(order.lines.reduce((t,line)=>t+line[2]*line[4],0))}</p>${button('Работы и материалы','action','order:'+b.id)}`:'<p>Заказ-наряд пока не получен.</p>'}
    </section>
    <section class="detail-section"><h3>История</h3><ol class="history">${[...b.history].reverse().map(h=>`<li>${e(h.text)}${h.span?' · '+dayShort(h.span.day)+' '+spanTime(h.span)+' · '+e(postLabel(h.span.post)):''}</li>`).join('')}</ol></section>`,null,null,'drawer');
}
function clientCard(id) {
  const c=state.clients.find(x=>x.id===Number(id));
  const history=state.bookings.filter(b=>b.client===c.id).sort((a,b)=>b.span.day.localeCompare(a.span.day)||b.span.start-a.span.start);
  openDialog(c.name,`<p>${e(c.phone)}</p><h3>Автомобили</h3><ul>${c.cars.map(v=>`<li>${e(v.car+' · '+v.plate)}</li>`).join('')}</ul>
    ${button('Записать клиента','new','client:'+c.id,'primary')}<h3>Посещения и связанные записи</h3>
    ${history.map(b=>`<div class="sync-row"><span><strong>${dayShort(b.span.day)} · ${e(serviceOf(b)?.name)}</strong><small>${e(textState(b))} · ${code(b)}</small></span>${button('Открыть','detail',b.id)}</div>`).join('')||empty('Посещений пока нет')}`,null,null,'drawer');
}
function spanFields(span,{fixed=false,reserve=false,booking}={}) {
  const times=(name,value)=>select(name,[option(clock(value),clock(value))]);
  return `<div class="form-grid" data-span-fields data-fixed="${fixed}" data-reserve="${reserve}" data-booking="${booking?.id||''}">
    ${field('Дата',input('day','date',span.day,'required '+(fixed?'readonly':'')))}
    ${field('Пост',fixed?input('post','hidden',span.post)+'<strong>'+e(postLabel(span.post))+'</strong>':select('post',[1,2].map(p=>option(p,postLabel(p),p===span.post))))}
    ${field('Начало',times('start',span.start))}
    ${field('Окончание',times('end',span.end))}</div>
    <div class="duration-options actions" aria-label="Быстрая длительность"></div>
    <p id="interval-help" class="interval-help" aria-live="polite"></p>`;
}
const readSpan = d => interval(d.day,Number(d.post),mins(d.start),mins(d.end));
function bookingIntervalError(span,booking) {
  if(booking?.occupancy!=='occupied') return validate(state,span,booking?.id);
  const error=intervalError(state.config,span);
  if(error) return error;
  if(isPast(span.day,span.end)) return 'Плановое окончание должно быть позже текущего времени.';
  const start=span.day===DEMO_DAY?Math.max(span.start,DEMO_TIME):span.start;
  if(blockedBy(state,{...span,start},booking.id)) return 'Продление пересекает другую запись. Согласуйте перенос с клиентом.';
  return '';
}
function timeOptions(control,values,selected,emptyLabel) {
  const next=values.includes(selected)?selected:values[0];
  const html=values.length?values.map(value=>option(clock(value),clock(value),value===next)).join(''):option('',emptyLabel);
  if(control.dataset.options!==html){
    control.innerHTML=html;
    control.dataset.options=html;
  }
  control.value=Number.isFinite(next)?clock(next):'';
  control.setAttribute('aria-describedby','interval-help');
  return next;
}
function updateSpanFields(form,changed='') {
  const fields=form?.querySelector('[data-span-fields]');
  if(!fields) return;
  const {start,end}=form.elements;
  const {open,close,step,defaults,breakEnd}=state.config;
  const span=readSpan(Object.fromEntries(new FormData(form)));
  const booking=byId(fields.dataset.booking);
  const fixed=fields.dataset.fixed==='true', reserve=fields.dataset.reserve==='true';
  const rows=bookRows(span.day,span.post).filter(b=>b.id!==booking?.id);
  const ordered=values=>[...new Set(values.filter(Number.isFinite))].sort((a,b)=>a-b);
  const available=(from,to)=>!bookingIntervalError({...span,start:from,end:to},booking);
  const grid=Array.from({length:Math.floor((close-open)/step)+1},(_,i)=>open+i*step);
  const possibleStarts=ordered([...grid,span.start,breakEnd,...rows.map(row=>row.span.end),span.day===DEMO_DAY?DEMO_TIME:NaN]);
  const starts=fixed?[span.start]:possibleStarts.filter(from=>available(from,from+step));
  const from=timeOptions(start,starts,span.start,'Нет свободного времени');
  const lengths=ordered([step,30,45,60,90,120,defaults[span.post-1]]).filter(n=>n>=step&&n%step===0);
  const possibleEnds=Number.isFinite(from)?Array.from({length:Math.max(0,Math.floor((close-from)/step))},(_,i)=>from+(i+1)*step):[];
  const ends=reserve?[span.end]:possibleEnds.filter(to=>available(from,to));
  const preferred=changed==='start'||changed==='day'||changed==='post'
    ? ends.filter(to=>to<=from+defaults[span.post-1]).at(-1)
    : span.end;
  const to=timeOptions(end,ends,ends.includes(preferred)?preferred:ends.filter(t=>t<=from+defaults[span.post-1]).at(-1),'Нет доступного окончания');
  const error=Number.isFinite(from)&&Number.isFinite(to)?bookingIntervalError({...span,start:from,end:to},booking):
    fixed?'Для этой работы нет доступного окончания.':'На выбранную дату и пост нет доступных окон. Измените дату или пост.';
  const choices=form.querySelector('.duration-options');
  if(changed!=='end'||!choices.childElementCount) {
    choices.innerHTML=reserve?'':lengths.filter(n=>ends.includes(from+n)).map(n=>button(n+' мин','duration',clock(from+n),'',
      'aria-pressed="'+(from+n===to)+'"')).join('');
  } else {
    for(const choice of choices.children) choice.setAttribute('aria-pressed',String(choice.dataset.value===end.value));
  }
  const help=form.querySelector('#interval-help');
  help.classList.toggle('form-error',Boolean(error));
  help.textContent=error||'Длительность — '+(to-from)+' мин. Шаг — '+step+' мин.';
  for(const action of form.querySelectorAll('button[type="submit"], [data-do="range-next"]')) action.disabled=Boolean(error);
}
function initialSpan(day=ui.date,post=ui.post||1) {
  for(const p of ui.post?[post]:[post,3-post]){
    const gap=bands(day,p).gaps[0];
    if(gap) return interval(day,p,gap[0],Math.min(gap[1],gap[0]+state.config.defaults[p-1]));
  }
  return interval(day,post,state.config.open,state.config.open+state.config.defaults[post-1]);
}
function chooseRange(span) {
  openDialog('Свободный интервал',spanFields(span)+`<div class="actions">
    ${button('Записать клиента','range-next','booking','primary')}${button('Создать резерв','range-next','reserve')}
    ${countOff()?button('Продолжить ремонт','range-next','resume'):''}</div>`);
}
function bookingForm(kind,span,clientId=null,source=null) {
  const reserve=kind==='reserve';
  const clientFields=`<div class="form-grid">${field('Клиент',select('client',[option('new','Новый клиент',kind==='new-client'),...state.clients.map((c,i)=>option(c.id,c.name,Number(clientId)===c.id||(!clientId&&kind!=='new-client'&&i===0)))]))}
      <div id="car-choice"></div></div><div class="form-grid" id="new-client" hidden>
      ${field('Имя',input('name','text','','maxlength="100"'))}${field('Телефон',input('phone','tel','','maxlength="30"'))}
      ${field('Автомобиль',input('carName','text','','maxlength="80"'))}${field('Госномер',input('plate','text','','maxlength="20"'))}</div>
      ${field('Услуга',select('service',state.services.map(s=>option(s.id,s.name+' · '+money(s.price)))))}
      ${field('Канал',select('channel',[option('master','Мастер согласовал время'),option('online','Онлайн · ожидает звонка')]))}`;
  openDialog(reserve?'Новый резерв':kind==='wizard'?'2 из 2 · Клиент и услуга':'Новая запись',
    spanFields(span,{fixed:Boolean(source),reserve:Boolean(source),booking:source})+
    (reserve?field('Причина резерва',input('reason','text','','required maxlength="100" placeholder="Например, личные дела"')):clientFields),
    reserve?'Создать резерв':'Записать клиента',data=>{
      const proposed=readSpan(data);
      const error=validate(state,proposed,source?.id);
      if(error) return error;
      if(source&&(source.span.day!==proposed.day||source.span.post!==proposed.post||source.span.start!==proposed.start||source.span.end!==proposed.end)) return 'Используйте весь исходный резерв.';
      let client=Number(data.client)||null;
      if(!reserve&&data.client==='new'){
        if(!data.name.trim()||!data.carName.trim()||!data.plate.trim()||data.phone.replace(/\D/g,'').length<10) return 'Укажите имя, телефон, автомобиль и госномер.';
        client=Math.max(0,...state.clients.map(c=>c.id))+1;
        state.clients.push({id:client,name:data.name.trim(),phone:data.phone.trim(),cars:[{car:data.carName.trim(),plate:data.plate.trim()}]});
      }
      if(source){source.status='cancelled';source.history.push({text:'Резерв использован для записи',span:source.span});}
      const id=Math.max(100,...state.bookings.map(b=>b.id))+1;
      state.bookings.push({id,client,car:Number(data.carIndex)||0,service:data.service||null,status:reserve?'reserve':data.channel==='online'?'pending':'confirmed',
        span:proposed,occupancy:'planned',sync:reserve?'local':'queued',reason:data.reason?.trim()||'',revision:1,externalRevision:1,
        history:[{text:reserve?'Создан резерв':'Мастер создал запись',span:proposed}],order:null});
      ui.date=proposed.day; ui.selected=id;
      done(reserve?'Резерв создан':'Запись '+code({id})+' создана');
    });
  if(!reserve) updateClientFields();
}
function updateClientFields() {
  const form=dialog.querySelector('form');
  const id=form.elements.client.value;
  form.querySelector('#new-client').hidden=id!=='new';
  const c=state.clients.find(x=>x.id===Number(id));
  form.querySelector('#car-choice').innerHTML=c?field('Автомобиль',select('carIndex',c.cars.map((v,i)=>option(i,v.car+' · '+v.plate)))):'';
}
function wizard() {
  openDialog('1 из 2 · Выберите время',spanFields(initialSpan()),'Далее',data=>{
    const span=readSpan(data), error=validate(state,span);
    if(error) return error;
    bookingForm('wizard',span);
  });
}
function change(b,text,{queue=true}={}) {
  b.revision++;
  if(queue&&b.sync!=='local'&&b.sync!=='conflict') b.sync='queued';
  b.history.push({text,span:{...b.span}});
  done(text);
}
function revise(b,action,prefill) {
  const resume=action==='resume';
  openDialog(resume?'Назначить продолжение · '+code(b):'Время и пост · '+code(b),
    spanFields(prefill||(resume?initialSpan():b.span),{fixed:b.occupancy==='occupied',booking:b})+
    (resume?'<p>Исходный номер, клиент, автомобиль и история сохранятся.</p>':''),
    resume?'Назначить продолжение':'Сохранить',data=>{
      const span=readSpan(data);
      const err=bookingIntervalError(span,b);
      if(err) return err;
      b.history.push({text:'Предыдущий интервал',span:b.span});
      b.span=span;
      if(resume){b.occupancy='resume';b.reason='';}
      ui.date=span.day;
      change(b,resume?'Продолжение назначено':'Время изменено');
    });
}
function act(b,action) {
  if(action==='edit'||action==='resume') return revise(b,action);
  if(action==='use') return bookingForm('booking',b.span,null,b);
  if(action==='order') {
    const {number,state:status,lines}=b.order;
    return openDialog('Заказ-наряд '+number,`<p>Демо 1С · ${e(status)} · ${e(b.order.payment)}</p><div class="table-wrap"><table>
      <thead><tr><th>Позиция</th><th>Кол-во</th><th>Ед.</th><th>Цена</th><th>Сумма</th></tr></thead><tbody>
      ${lines.map(([type,name,q,unit,price])=>`<tr><th>${e(name)}<small>${e(type)}</small></th><td>${q}</td><td>${e(unit)}</td><td>${money(price)}</td><td>${money(price*q)}</td></tr>`).join('')}
      </tbody><tfoot><tr><th colspan="4">Итого</th><td>${money(lines.reduce((sum,line)=>sum+line[2]*line[4],0))}</td></tr></tfoot></table></div>`,null,null,'wide');
  }
  if(action==='reconcile'){
    const original=b.externalSpan||{...b.span,start:b.span.start+15,end:b.span.end+15};
    return openDialog('Сверка версий · '+code(b),`
      <dl><dt>Сайт</dt><dd>${spanTime(b.span)} · версия ${b.revision}</dd><dt>1С</dt><dd>${spanTime(original)} · версия ${b.externalRevision+1}</dd></dl>
      ${field('Какое время сохранить?',select('resolution',[option('site','Сохранить время сайта и отправить в 1С'),option('onec','Принять время из 1С')]))}
      <p>Перед применением система проверит график и пересечения.</p>`,'Применить решение',data=>{
        if(ui.scenario==='offline') return 'Для сверки нужна связь с 1С.';
        if(data.resolution==='onec'){
          const error=validate(state,original,b.id);
          if(error) return error;
          b.history.push({text:'Время сайта до сверки',span:b.span}); b.span=original;
        }
        b.externalRevision++; b.externalSpan=null; b.sync=data.resolution==='site'?'queued':'delivered';
        change(b,data.resolution==='site'?'Время сайта поставлено в очередь':'Принято время из 1С',{queue:false});
      });
  }
  const transitions={
    confirm:['Подтвердить звонок','Мастер уже поговорил с клиентом и согласовал время и услугу.','Клиент подтвердил',()=>{b.status='confirmed';}],
    start:['Начать работу','Подтвердите, что автомобиль занял выбранный пост.','Машина на посту',()=>{
      if(b.sync==='conflict') return 'Сначала сверьте встречные изменения 1С.';
      if(b.span.day!==DEMO_DAY || DEMO_TIME<b.span.start || DEMO_TIME>=b.span.end) return 'Начало работы доступно в пределах текущего демонстрационного интервала. При необходимости измените время.';
      const occupied=state.bookings.find(x=>x.id!==b.id&&x.occupancy==='occupied'&&x.span.post===b.span.post);
      if(occupied) return 'Пост удерживает '+code(occupied)+'. Сначала освободите его физически.';
      b.status='active'; b.occupancy='occupied';
    }],
    finish:['Завершить работу','Физический пост освободится сразу. Время следующей записи сохранится. Расчёт и чек ведутся отдельно в 1С.','Завершить работу',()=>{
      if(b.occupancy==='occupied'&&b.span.day===DEMO_DAY){b.history.push({text:'План работы до завершения',span:{...b.span}}); b.span.end=Math.max(b.span.start+1,DEMO_TIME);}
      b.status='completed';b.occupancy='released';
    }],
    release:['Освободить пост','Подтвердите, что автомобиль физически убран. Работа останется открытой. Оплата и чек ведутся отдельно.','Освободить пост',data=>{b.occupancy='off';b.reason=data.reason.trim()||'Ожидает продолжения';}],
    cancel:['Отменить запись','Запись сохранится в истории. Причина будет поставлена в очередь обмена с 1С.','Отменить запись',data=>{if(!data.reason.trim())return 'Укажите причину.';b.reason=data.reason.trim();b.status='cancelled';b.occupancy='released';}],
    unreserve:['Снять резерв','Интервал станет доступен для записи.','Снять резерв',()=>{b.status='cancelled';b.occupancy='released';}]
  };
  const [title,description,cta,apply]=transitions[action];
  openDialog(title,`<p>${e(description)}</p><p><strong>${e(titleOf(b))}</strong> · ${spanTime(b.span)}</p>
    ${['release','cancel'].includes(action)?field('Причина',input('reason','text','','maxlength="160" '+(action==='cancel'?'required':''))):''}`,cta,data=>{
    const err=apply(data);
    if(err) return err;
    change(b,['cancel','release'].includes(action)?title+': '+b.reason:cta);
  });
}
function demoSync() {
  if(ui.scenario==='offline'){notify('Связь отсутствует. Очередь сохранена.');return;}
  let sent=0;
  for(const b of state.bookings) {
    if(!['queued','error'].includes(b.sync)) continue;
    b.sync='delivered'; b.externalRevision++;
    if(b.status==='completed') {
      if(b.order) b.order.state='Работы завершены';
      else b.order=orderFor(b.id,serviceOf(b),'Работы завершены','Ожидает расчёта в 1С');
    }
    b.history.push({text:'Демо 1С приняла изменение',span:{...b.span}}); sent++;
  }
  state.lastSync=dayShort(DEMO_DAY)+'.'+DEMO_DAY.slice(0,4)+', '+clock(DEMO_TIME); done('Демо-обмен выполнен · обновлено '+sent);
}
function setScenario(mode) {
  clearTimeout(loadTimer);
  const destructivePreview=['empty','busy'].includes(mode);
  if(destructivePreview&&!ui.restore) ui.restore=state;
  if(!destructivePreview&&ui.restore){state=ui.restore;ui.restore=null;}
  if(mode==='empty'||mode==='busy'){
    state=seed();
    if(mode==='empty') state.bookings=[];
    else {
      state.bookings=state.bookings.filter(b=>b.span.day!==DEMO_DAY);
      for(const post of [1,2]) for(let i=0;i<32;i++){
        const start=540+i*15+(i>=16?30:0);
        const id=300+post*100+i;
        state.bookings.push({id,client:i%8+1,car:0,service:'01',status:i<8?'completed':i%3?'confirmed':'pending',
          span:interval(DEMO_DAY,post,start,start+15),occupancy:i<8?'released':'planned',
          sync:'delivered',reason:'',revision:1,externalRevision:1,history:[{text:'Добавлена тестовая запись'}],order:null});
      }
    }
  }
  if(mode==='conflict'){
    const example=byId(107)||state.bookings.find(b=>b.status==='confirmed');
    if(example){
      example.sync='conflict'; example.externalSpan={...example.span,start:example.span.start+15,end:example.span.end+15};
    }
  }
  ui.scenario=mode;ui.selected=null; render();
  if(mode==='loading') loadTimer=setTimeout(()=>setScenario('normal'),1700);
}
function saveSettings(form) {
  const data=new FormData(form), d=Object.fromEntries(data);
  const c={open:mins(d.open),close:mins(d.close),days:data.getAll('days').map(Number),
    defaults:[Number(d.default0),Number(d.default1)],step:Number(d.step),
    breakStart:d.breakStart?mins(d.breakStart):0,breakEnd:d.breakEnd?mins(d.breakEnd):0,
    colors:Object.fromEntries(Object.keys(colors).map(id=>[id,d[id]]))};
  let error='';
  if(c.close-c.open<60||!c.days.length) error='Укажите рабочие дни и смену длительностью от одного часа.';
  if(!error&&(Boolean(d.breakStart)!==Boolean(d.breakEnd)||d.breakStart&&(c.breakStart>=c.breakEnd||c.breakStart<c.open||c.breakEnd>c.close))) error='Перерыв должен начинаться и заканчиваться внутри смены.';
  if(!error&&c.defaults.some(n=>n<c.step||n>c.close-c.open)) error='Длительность записи должна быть в пределах смены и не меньше минимального интервала.';
  if(!error&&c.defaults.some(n=>n%c.step!==0)) error='Длительность по умолчанию должна быть кратна шагу. Проверьте оба поста.';
  if(!error){
    const affected=state.bookings.find(b=>{
      if(['completed','cancelled'].includes(b.status)||['off','released'].includes(b.occupancy)) return false;
      if(b.status==='reserve'&&isPast(b.span.day,b.span.end)) return false;
      const error=shiftError(c,b.span);
      return error&&error!==shiftError(state.config,b.span);
    });
    if(affected) error='График сделает невозможным интервал '+code(affected)+' ('+dayShort(affected.span.day)+' '+spanTime(affected.span)+'). Сначала согласуйте его перенос.';
  }
  if(error){form.querySelector('.form-error').textContent=error;return;}
  state.config=c; done('Настройки сохранены');
}
document.addEventListener('click',event=>{
  const trigger=event.target.closest('button[data-do]');
  if(!trigger) return;
  const action=trigger.dataset.do, value=trigger.dataset.value;
  if(action==='duration'){
    const form=trigger.form;
    form.elements.end.value=value;
    updateSpanFields(form,'end');
  }
  if(action==='theme'){
    document.documentElement.dataset.theme=document.documentElement.dataset.theme==='dark'?'light':'dark';
    persist();render();
  }
  if(action==='section'){ui.section=value;ui.filter='all';ui.query='';ui.selected=null;render();}
  if(action==='close') dialog.close();
  if(action==='date'){ui.date=addDays(ui.date,Number(value)*(ui.mode==='week'?7:1));ui.selected=null;render();}
  if(action==='today'){ui.date=DEMO_DAY;ui.selected=null;render();}
  if(action==='day'){ui.date=value;ui.mode='day';ui.selected=null;render();}
  if(action==='mode'){ui.mode=value;ui.selected=null;render();}
  if(action==='post'){ui.post=Number(value);ui.selected=null;render();}
  if(action==='deselect'){ui.selected=null;render();}
  if(action==='booking'){
    const b=byId(value);
    if(ui.mode==='day'&&[0,2].includes(ui.concept)&&innerWidth>850){ui.selected=b.id;render();app.querySelector('.context .actions button')?.focus();}
    else detail(b);
  }
  if(action==='detail') detail(byId(value));
  if(action==='client') clientCard(value);
  if(action==='action'){const [kind,id]=value.split(':');act(byId(id),kind);}
  if(action==='new'){
    const [kind,client]=value.split(':');
    bookingForm(kind,initialSpan(),client);
  }
  if(action==='wizard') wizard();
  if(action==='attention-list') openDialog('Очередь внимания',attentionItems().map(b=>`<div class="sync-row">
    <span><strong>${e(titleOf(b))}</strong><small>${e(overdue(b)?textState(b):b.sync==='conflict'||b.sync==='error'?syncLabel(b):labels[b.status])}</small></span>
    ${button('Открыть','detail',b.id)}</div>`).join(''),null,null,'drawer');
  if(action==='agenda'){
    const post=Number(value), {rows,gaps}=bands(ui.date,post);
    const items=[...rows.map(b=>[b.span.start,compactRow(b).replace('data-do="booking"','data-do="detail"')]),...gaps.map(([a,b])=>[a,rangeButton(ui.date,post,a,Math.min(b,a+state.config.defaults[post-1]),`＋ ${clock(a)}–${clock(b)} · свободно`,'full')])];
    openDialog(postLabel(post)+' · '+dayShort(ui.date),items.sort((a,b)=>a[0]-b[0]).map(x=>x[1]).join(''),null,null,'drawer');
  }
  if(action==='simulation') openDialog('Часы демонстрационной смены',
    '<p>Переведите часы к приезду клиента, чтобы начать работу, или вперёд, чтобы проверить задержку. Исходную смену можно восстановить кнопкой «Сброс».</p>'+
    field('Дата',input('day','date',DEMO_DAY,'required'))+field('Время',input('time','time',clock(DEMO_TIME),'required')),
    'Установить время',data=>{DEMO_DAY=data.day;DEMO_TIME=mins(data.time);ui.date=DEMO_DAY;ui.selected=null;done('Демонстрационные часы обновлены');});
  if(action==='range'){
    const [day,post,start,end]=value.split('|');
    chooseRange(start?interval(day,Number(post),Number(start),Number(end)):initialSpan(day,Number(post)));
  }
  if(action==='range-next'){
    const form=dialog.querySelector('form');
    if(!form.reportValidity())return;
    const span=readSpan(Object.fromEntries(new FormData(form))),error=validate(state,span);
    if(error){dialog.querySelector('.form-error').textContent=error;return;}
    if(value==='resume'){
      openDialog('Машина вне поста',state.bookings.filter(b=>b.occupancy==='off').map(b=>
        button(e(carLine(b))+' · '+code(b),'resume-range',[b.id,span.day,span.post,span.start,span.end].join('|'),'full')).join(''));
    } else bookingForm(value,span);
  }
  if(action==='resume-range'){
    const [id,day,p,start,end]=value.split('|');revise(byId(id),'resume',interval(day,Number(p),Number(start),Number(end)));
  }
  if(action==='scope'){ui.scope=value;render();}
  if(action==='publish'){
    const service=state.services.find(s=>s.id===value); service.published=!service.published;
    persist();render();notify(service.published?'Услуга опубликована':'Услуга снята с публикации');
  }
  if(action==='import'){
    const id=String(state.services.length+1).padStart(2,'0');
    state.services.push({id,name:'Демо 1С · Проверка тормозной жидкости '+id,price:650,published:false,duration:30});
    ui.scope='catalog';persist();render();notify('Услуга добавлена в справочник без публикации');
  }
  if(action==='colors'){
    for(const [id,color] of Object.entries(colors)) document.querySelector('#settings-form').elements[id].value=color;
    notify('Стандартные цвета подставлены в форму');
  }
  if(action==='sync') demoSync();
  if(action==='scenario') setScenario(value);
  if(action==='reset') openDialog('Сбросить демо?', '<p>Тестовые изменения в этом браузере будут удалены.</p>','Сбросить демо',()=>{
    ui.restore=null;DEMO_DAY=INITIAL_DAY;DEMO_TIME=690;state=seed();ui.scenario='normal';ui.date=DEMO_DAY;ui.selected=null;done('Демо сброшено');
  });
});
document.addEventListener('change',event=>{
  const {target}=event;
  const action=target.dataset.change;
  if(action==='concept') location.hash=target.value;
  if(action==='scenario') setScenario(target.value);
  if(action==='filter'){ui.filter=target.value;document.querySelector('#results').innerHTML=recordList();}
  if(action==='date'&&target.value){ui.date=target.value;ui.selected=null;render();}
  if(target.name==='client'&&dialog.open) updateClientFields();
});
document.addEventListener('input',event=>{
  if(event.target.closest('[data-span-fields]')){
    const form=event.target.form;
    form.querySelector('.dialog-body > .form-error').textContent='';
    updateSpanFields(form,event.target.name);
    return;
  }
  if(event.target.dataset.input!=='query') return;
  ui.query=event.target.value;
  document.querySelector('#results').innerHTML=ui.section==='records'?recordList():clientList();
});
document.addEventListener('submit',event=>{
  if(event.target.id!=='settings-form') return;
  event.preventDefault();saveSettings(event.target);
});
window.addEventListener('hashchange',route);
let drag=null;
function dragPosition(event,range) {
  const {rect,horizontal,start,end}=range;
  const offset=horizontal?(event.clientX-rect.x)/rect.width:(event.clientY-rect.y)/rect.height;
  const step=state.config.step;
  return Math.min(end-step,Math.max(start,start+Math.floor(offset*(end-start)/step)*step));
}
app.addEventListener('pointerdown',event=>{
  const button=event.target.closest('.gap[data-gap-end]');
  if(!button||event.button!==0||event.pointerType==='touch') return;
  const [day,post,start]=button.dataset.value.split('|');
  drag={button,day,post:Number(post),start:Number(start),end:Number(button.dataset.gapEnd),rect:button.getBoundingClientRect(),
    horizontal:button.parentElement.classList.contains('horizontal'),x:event.clientX,y:event.clientY};
  drag.anchor=dragPosition(event,drag);
  button.setPointerCapture(event.pointerId);
});
app.addEventListener('pointermove',event=>{
  if(!drag||Math.hypot(event.clientX-drag.x,event.clientY-drag.y)<6&&!drag.preview) return;
  const cursor=dragPosition(event,drag);
  drag.from=Math.min(drag.anchor,cursor);
  drag.to=Math.min(drag.end,Math.max(drag.anchor,cursor)+state.config.step);
  if(!drag.preview){
    drag.preview=document.createElement('span');
    drag.preview.className='range-preview';
    drag.button.append(drag.preview);
  }
  const offset=(drag.from-drag.start)*100/(drag.end-drag.start), size=(drag.to-drag.from)*100/(drag.end-drag.start);
  drag.preview.style.cssText=drag.horizontal?`top:0;bottom:0;left:${offset}%;width:${size}%`:`left:0;right:0;top:${offset}%;height:${size}%`;
});
app.addEventListener('pointerup',()=>{
  if(!drag) return;
  const range=drag; drag=null;
  if(!range.preview) return;
  range.preview.remove();
  range.button.addEventListener('click',event=>event.stopPropagation(),{once:true});
  chooseRange(interval(range.day,range.post,range.from,range.to));
});
app.addEventListener('pointercancel',()=>{drag?.preview?.remove();drag=null;});
route();
