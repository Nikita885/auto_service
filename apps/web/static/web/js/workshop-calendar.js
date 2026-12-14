/* Календарь смены. Сервер повторно проверяет каждый выбранный интервал. */
(function () {
  "use strict";
  const $ = (selector) => document.querySelector(selector);
  let ctx, points = [], data, pointId, mode = "day";
  let date, selected = null, resumeTarget = null, dragging = null, requestId = 0;
  let busy = false, started = false, dialogOpen = false;
  const visiblePosts = new Set([1, 2]);
  const weekdays = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
  const labels = { reserve: "Резерв", pending: "Ожидает звонка", confirmed: "Подтверждена",
    in_progress: "В работе", completed: "Завершена", hold: "Клиент записывается" };
  const E = (...args) => ctx.el(...args);
  const button = (text, click, primary = false) => E("button", {
    type: "button", class: "btn btn-sm" + (primary ? " btn-primary" : ""), text, onClick: click,
  });
  const addDays = (value, n) => {
    const d = new Date(value + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n);
    return d.toISOString().slice(0, 10);
  };
  const monday = value => addDays(value, -((new Date(value + "T12:00Z").getUTCDay() + 6) % 7));
  const localDay = value => new Intl.DateTimeFormat("sv-SE", {
    timeZone: data?.timezone || points.find(p => p.id === pointId)?.timezone || "Asia/Yekaterinburg",
    year: "numeric", month: "2-digit", day: "2-digit",
  }).format(new Date(value));
  function localInput(value) {
    return new Intl.DateTimeFormat("sv-SE", { timeZone: data.timezone, year: "numeric",
      month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).format(new Date(value)).replace(" ", "T");
  }
  function iso(value) {
    const guess = new Date(value + "Z");
    const reflected = new Date(localInput(guess) + "Z");
    return new Date(guess.getTime() * 2 - reflected.getTime()).toISOString();
  }
  const minutes = value => Number(value.slice(0, 2)) * 60 + Number(value.slice(3, 5));
  const clock = value => String(Math.floor(value / 60)).padStart(2, "0") + ":" + String(value % 60).padStart(2, "0");
  const time = value => localInput(value).slice(11);
  const dayLabel = value => new Intl.DateTimeFormat("ru-RU", {
    day: "2-digit", month: "2-digit", timeZone: "UTC",
  }).format(new Date(value + "T12:00Z"));
  const defaultColors={reserve:"#e2e8f0",pending:"#fef3c7",confirmed:"#dbeafe",in_progress:"#d1fae5",completed:"#e5e7eb",today:"#ede9fe"};
  function applyColors(values={}) {
    const root=$(".workshop-calendar");
    for(const [key,fallback] of Object.entries(defaultColors)) {
      const color=/^#[0-9a-f]{6}$/i.test(values?.[key])?values[key]:fallback;
      const rgb=[1,3,5].map(i=>parseInt(color.slice(i,i+2),16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);
      const luminance=rgb[0]*.2126+rgb[1]*.7152+rgb[2]*.0722;
      root.style.setProperty("--cal-"+key,color);
      root.style.setProperty("--cal-"+key+"-text",luminance>.179?"#142033":"#ffffff");
    }
  }
  function state(row) {
    if (row.kind === "reserve" || row.kind === "hold") return row.kind;
    if (row.status === "pending") return row.confirmation_required ? "pending" : "confirmed";
    return row.status;
  }
  const checkoutHeld=row=>["prepared","acquiring","acquired","fiscalizing","review"].includes(row?.checkout_state);
  function syncLabel(row) {
    if(row.kind === "reserve")return "Резерв блокирует время на сайте; обмен резервами с 1С пока не подключён.";
    if(row.onec?.last_error)return "Ошибка обмена: "+row.onec.last_error;
    if(row.onec?.delivery === "confirmed")return "Изменения подтверждены 1С · заявка "+row.onec.request_number;
    if(row.onec?.request_number)return "Заявка 1С: "+row.onec.request_number+" · последнее изменение ожидает подтверждения";
    return "Подтверждение доставки заявки в 1С ещё не получено";
  }
  function renderContext() {
    if(!data)return;
    const root=$("#cal-context-info"), row=selected?.row;
    $("#cal-context-close").hidden=!selected;
    $("#cal-selection").hidden=selected?.kind !== "range" && !resumeTarget;
    const sync=$("#cal-context-sync");sync.hidden=!row;
    sync.textContent=row?syncLabel({...row,kind:selected.kind}):"";
    root.replaceChildren(E("small",{class:"dispatch-kicker",text:row?(row.code || "Резерв")+" · Пост "+row.post_number:"Контекст"}));
    root.append(E("h2",{text:row?(selected.kind === "reserve"?row.reason:row.client_name || row.client_phone):selected?.kind === "range"?"Свободный интервал":"Запись или интервал"}));
    if(row){
      root.append(E("p",{class:"hint",text:[row.car_model,row.car_plate].filter(Boolean).join(" · ") || "Блокировка времени"}),
        E("span",{class:"cal-key cal-"+state({...row,kind:selected.kind}),text:labels[state({...row,kind:selected.kind})] || row.status_display}),
        E("p",{},[E("b",{text:`${time(row.start_at)}–${time(row.end_at)}`}),document.createTextNode(" · "+dayLabel(localDay(row.start_at))),E("br"),document.createTextNode(row.service_title || row.reason || "Блокировка времени")]));
      if(data.overdue.includes(row.id))root.append(E("p",{class:"dispatch-callout",text:"Пост физически занят. Завершите ремонт или временно уберите машину с поста."}));
      if(checkoutHeld(row))root.append(E("p",{class:"dispatch-callout",text:"По записи начат расчёт. Пост можно освободить отдельно; для завершения ремонта сначала завершите или штатно отмените расчёт."}));
      if(row.onec?.order_number)root.append(button("Состав заказ-наряда",()=>showComposition(row)));
    }else root.append(E("p",{class:"hint",text:resumeTarget?"Выберите свободное время для продолжения того же ремонта.":"Откройте карточку, чтобы увидеть клиента, автомобиль и доступные действия."}));
    const attention=$("#cal-attention");attention.replaceChildren();
    if(!row && selected?.kind !== "range"){
      attention.append(E("h3",{text:"На контроле"}));
      const rows=data.bookings.filter(item=>data.overdue.includes(item.id)||item.confirmation_required||item.onec?.last_error);
      for(const item of rows.slice(0,3)){
        const pick=button("",()=>{selected={kind:"booking",row:item};paintSelection(true);});pick.classList.add("dispatch-control-row");
        pick.append(E("time",{text:time(item.start_at)}),E("span",{},[E("strong",{text:item.client_name || item.code}),E("small",{text:item.service_title})]),E("span",{class:"dispatch-status-dot cal-"+state(item)}),E("span",{text:"›","aria-hidden":"true"}));attention.append(pick);
      }
      if(!rows.length)attention.append(E("p",{class:"hint",text:"Срочных задач нет"}));
    }
  }
  function renderExchange() {
    const root=$("#exchange-results");if(!root || !data)return;
    root.replaceChildren();
    const rows=[...new Map([...(data.exchange || data.bookings),...data.paused].map(row=>[row.id,row])).values()];
    for(const row of rows)root.append(E("article",{class:"card dispatch-exchange-row"},[
      E("strong",{text:row.code+" · "+row.client_name}),E("p",{text:row.status_display || labels[state(row)] || row.status}),E("p",{text:syncLabel(row)}),
      row.onec?.order_number?E("p",{text:"Заказ-наряд "+row.onec.order_number+" · "+row.onec.order_state+" · итог "+(row.onec.order_total ?? "не получен")+" ₽"}):null,
      button("Открыть запись",()=>details(row)),
    ]));
    if(!rows.length)root.append(E("p",{class:"hint",text:"За период календаря записей нет."}));
  }
  function reserveTime() {
    const input=(key,type,value)=>E("input",{id:"reserve-"+key,type,value});
    const day=input("day","date",date),start=input("start","time",data.point.opens_at.slice(0,5));
    const end=input("end","time",clock(Math.min(minutes(data.point.closes_at),minutes(data.point.opens_at)+60)));
    const reason=input("reason","text","");reason.placeholder="Отдых или другая машина";
    const post=E("select",{id:"reserve-post"},Array.from({length:data.posts_count},(_,i)=>E("option",{value:String(i+1),text:"Пост "+(i+1)})));
    post.value=String([...visiblePosts][0] || 1);
    const body=E("div",{class:"form-grid"});
    for(const [label,control] of [["Дата",day],["Пост",post],["Начало",start],["Окончание",end],["Причина",reason]])body.append(E("div",{class:"field"},[E("label",{for:control.id,text:label}),control]));
    modal("Резерв времени",body,"Создать резерв",()=>{
      if(!day.value || !start.value || !end.value){ctx.toast("Укажите дату, начало и окончание.","error");return false;}
      return ctx.api.post("/master/schedule/",{service_point:pointId,post_number:Number(post.value),start_at:iso(day.value+"T"+start.value),end_at:iso(day.value+"T"+end.value),reason:reason.value.trim() || "Резерв мастера"});
    });
  }
  function weekBoard(root,days) {
    const board=E("div",{class:"dispatch-week"});
    for(const day of days){
      const column=E("section",{class:"dispatch-week-day"+(localDay(new Date()) === day?" is-today":"")});
      column.append(button(dayLabel(day),()=>{date=day;mode="day";$("#cal-date").value=day;$("#cal-mode").value=mode;reset();reload();}));
      for(const post of visiblePosts){
        const rows=rowsFor(post,day).filter(row=>row.kind !== "hold");
        column.append(E("h3",{text:"Пост "+post}),E("small",{text:rows.length+" в расписании"}));
        for(const row of rows.slice(0,2))column.append(button(time(row.start_at)+" · "+(row.client_name || row.reason),()=>{selected={kind:row.kind,row};paintSelection(true);}));
        if(rows.length>2)column.append(E("small",{text:"Ещё "+(rows.length-2)+" · откройте день"}));
      }
      board.append(column);
    }
    root.append(board);
  }
  function freeRanges(post,day) {
    const opens=minutes(data.point.opens_at),closes=minutes(data.point.closes_at),step=data.point.calendar_step_minutes;
    const ranges=[];let start=null;
    for(let minute=opens;minute<=closes;minute+=step){
      const free=minute+step<=closes && canSelect(post,day,minute,minute+step);
      if(free && start===null)start=minute;
      if(!free && start!==null){ranges.push([start,minute]);start=null;}
    }
    return ranges;
  }
  function mobileAgenda(root,day) {
    const agenda=E("div",{class:"dispatch-mobile-agenda"});
    for(const post of visiblePosts){
      const section=E("section",{class:"card"},[E("h2",{text:"Пост "+post})]);
      const items=rowsFor(post,day).map(row=>{
        const late=data.overdue.includes(row.id)?" · задержка":"";
        const node=button(`${time(row.start_at)}–${time(row.end_at)}${late} · ${row.client_name || row.reason || labels[state(row)]}`,()=>{selected={kind:row.kind,row};paintSelection(true);});
        node.classList.add("dispatch-agenda-event","cal-"+state(row));node.dataset.mobileId=row.id;
        node.disabled=row.kind === "hold";
        return {at:new Date(row.start_at),node};
      });
      for(const [from,to] of freeRanges(post,day))items.push({at:new Date(iso(day+"T"+clock(from))),node:button(`Записать на ${clock(from)}–${clock(to)}`,()=>{selected={kind:"range",post,day,from,to:Math.min(to,from+data.slot_minutes)};paintSelection(true);})});
      for(const item of items.sort((a,b)=>a.at-b.at))section.append(item.node);
      if(!items.length)section.append(E("p",{class:"hint",text:"Нет доступных интервалов"}));
      agenda.append(section);
    }
    root.append(agenda);
  }
  const overlap = (left, right, a, b) => new Date(left) < new Date(b) && new Date(right) > new Date(a);
  function displayEnd(row) {
    // Completion can arrive from 1C before the scheduled appointment begins.
    if (row.status === "completed" && row.released_at
      && new Date(row.released_at) > new Date(row.start_at)) return row.released_at;
    return row.end_at;
  }
  function selectionText() {
    if (!selected) return "Выделите свободное время на одном посту";
    if (selected.kind === "range") return `Пост ${selected.post} · ${dayLabel(selected.day)} · ${clock(selected.from)}–${clock(selected.to)}`;
    return `${selected.kind === "reserve" ? "Резерв" : selected.row.client_name || "Запись"} · ${time(selected.row.start_at)}–${time(selected.row.end_at)}`;
  }
  function toolbar() {
    const info = $("#cal-selection");
    info.textContent = resumeTarget ? `Продолжение: ${resumeTarget.client_name}. ${selectionText()}` : selectionText();
    const row = selected?.row, range = selected?.kind === "range";
    const canReserve = range && !overlapsBreak(selected.from, selected.to);
    const active = row && ["pending", "in_progress"].includes(row.status);
    $("#cal-book").disabled = busy || !(range || selected?.kind === "reserve");
    $("#cal-book").hidden=!(range || selected?.kind === "reserve");
    $("#cal-reserve").hidden=!canReserve;
    $("#cal-reserve").disabled = busy || !canReserve;
    $("#cal-duration").hidden=!active;
    $("#cal-duration").disabled=busy || !active || checkoutHeld(row);
    $("#cal-remove").disabled = busy || !(selected?.kind === "reserve" || active) || checkoutHeld(row);
    $("#cal-details").disabled = busy || !row || selected.kind !== "booking";
    $("#cal-confirm").disabled = busy || !row || row.status !== "pending" || !row.confirmation_required;
    $("#cal-resume").disabled = busy || !range || !resumeTarget;
    $("#cal-start").disabled = busy || !row || row.status !== "pending" || row.confirmation_required || checkoutHeld(row);
    $("#cal-finish").disabled = busy || !row || row.status !== "in_progress" || checkoutHeld(row);
    $("#cal-release").disabled = busy || !row || row.status !== "in_progress" || row.released_at;
    $("#cal-details").hidden = !row || selected.kind !== "booking";
    $("#cal-remove").hidden = !(selected?.kind === "reserve" || active);
    $("#cal-confirm").hidden = !row || row.status !== "pending" || !row.confirmation_required;
    $("#cal-start").hidden = !row || row.status !== "pending" || row.confirmation_required;
    $("#cal-finish").hidden = !row || row.status !== "in_progress";
    $("#cal-finish").title = checkoutHeld(row)?"Сначала завершите или отмените расчёт в рабочем месте":"Завершить ремонт";
    $("#cal-release").hidden = !row || row.status !== "in_progress" || row.released_at;
    $("#cal-resume").hidden = !resumeTarget;
    $("#cal-remove").textContent=selected?.kind === "reserve"?"Снять резерв":"Отменить запись";
    renderContext();
  }
  function reset() { selected = null; dragging = null; toolbar(); }
  async function act(operation) {
    if (busy) return;
    busy = true; toolbar();
    try { return await ctx.guard(operation); }
    finally { busy = false; toolbar(); }
  }
  async function reload() {
    if (!started || !ctx.api.isAuthorized || dragging || dialogOpen || document.querySelector(".modal-backdrop")) return;
    const token = ++requestId;
    $(".workshop-calendar").setAttribute("aria-busy","true");
    const from = mode === "week" ? monday(date) : date;
    if(!data){$("#cal-new-booking").disabled=true;$("#cal-new-reserve").disabled=true;}
    if(!data)$("#cal-boards").replaceChildren(E("p",{class:"hint",text:"Загружаем расписание…"}));
    const response = await ctx.guard(() => ctx.api.get(`/master/schedule/?service_point=${pointId}&date=${from}&days=${mode === "week" ? 7 : 1}`));
    if(token !== requestId)return;
    $(".workshop-calendar").setAttribute("aria-busy","false");
    if(dragging || document.querySelector(".modal-backdrop"))return;
    if(!response){
      data=null;selected=null;resumeTarget=null;
      $("#cal-boards").replaceChildren(E("p",{class:"hint-error",text:"Расписание не загрузилось. Нажмите обновление."}));
      $("#cal-context-info").replaceChildren();$("#cal-attention").replaceChildren();
      $("#cal-new-booking").disabled=true;$("#cal-new-reserve").disabled=true;
      toolbar();return;
    }
    data = response;
    data.point = response.settings;
    $("#cal-new-booking").disabled=false;$("#cal-new-reserve").disabled=!response.enabled;
    applyColors(data.point.calendar_colors);
    if (selected?.row) {
      const current = [...data.bookings, ...data.reservations].find(x => x.id === selected.row.id);
      selected = current ? { ...selected, row:current } : null;
    }
    render();
    $("#cal-updated").textContent = "Расписание обновлено " + new Date().toLocaleTimeString("ru-RU", {hour:"2-digit", minute:"2-digit"});
    renderExchange();
  }
  function rowsFor(post, day) {
    const start = iso(day + "T00:00"), end = iso(addDays(day, 1) + "T00:00");
    const rows = data.bookings.filter(row => !row.released_at || row.status === "completed")
      .filter(row => row.post_number === post || row.post_number == null)
      .map(row => ({...row, kind:"booking"}));
    rows.push(...data.reservations.filter(row => row.post_number === post).map(row => ({...row,kind:"reserve"})));
    const known = new Set(rows.map(row => row.id));
    rows.push(...data.busy.filter(row => !known.has(row.id) && (row.post_number === post || row.post_number == null))
      .map(row => ({...row,kind:"hold"})));
    return rows.filter(row => {
      const physicalEnd=data.overdue.includes(row.id)?data.busy.find(item=>item.id === row.id)?.end_at:row.end_at;
      return overlap(row.start_at,physicalEnd || row.end_at,start,end);
    });
  }
  function overlapsBreak(from, to) {
    return Boolean(data.point.break_start && data.point.break_end
      && from < minutes(data.point.break_end) && to > minutes(data.point.break_start));
  }
  function canSelect(post, day, from, to) {
    if(from < minutes(data.point.opens_at) || to > minutes(data.point.closes_at))return false;
    const weekday=(new Date(day+"T12:00Z").getUTCDay()+6)%7;
    if(data.point.workdays.length && !data.point.workdays.includes(weekday))return false;
    if(overlapsBreak(from,to) && !(from < minutes(data.point.break_start)
      && to >= minutes(data.point.break_end)))return false;
    const start = iso(day + "T" + clock(from)), end = iso(day + "T" + clock(to));
    if (new Date(end) <= new Date()) return false;
    return !data.busy.some(row => (row.post_number == null || row.post_number === post)
      && overlap(start, end, row.start_at, row.end_at));
  }
  function paintSelection(open=false) {
    document.querySelectorAll(".cal-selection-block").forEach(node => node.remove());
    document.querySelectorAll(".cal-event").forEach(node => node.classList.toggle("is-selected", node.dataset.id === selected?.row?.id));
    if (selected?.kind === "range") {
      const column = document.querySelector(`.cal-day[data-post="${selected.post}"][data-day="${selected.day}"]`);
      if (column) column.append(E("div", {class:"cal-selection-block", "aria-hidden":"true", style:
        `top:calc(${(selected.from - minutes(data.point.opens_at)) / data.point.calendar_step_minutes} * var(--row-height));height:calc(${(selected.to-selected.from) / data.point.calendar_step_minutes} * var(--row-height))` }));
    }
    toolbar();
    const panel=$(".dispatch-context");
    if(open && innerWidth<=850 && selected && panel.hasAttribute("popover") && !dialogOpen){
      if(!panel.matches(":popover-open")){panel.showPopover();$("#cal-context-close").focus({preventScroll:true});}
    }
  }
  function chooseCell(cell, extend = false) {
    if (!cell || (!extend && cell.disabled)) return;
    const post = Number(cell.dataset.post), day = cell.dataset.day, from = Number(cell.dataset.minute);
    if (extend && (post !== dragging.post || day !== dragging.day)) return;
    const left = extend ? Math.min(dragging.from, from) : from;
    const right = (extend ? Math.max(dragging.from, from) : from) + data.point.calendar_step_minutes;
    if (!canSelect(post, day, left, right)) return;
    selected = {kind:"range",post,day,from:left,to:right}; paintSelection(true);
  }
  function render() {
    if(!data)return;
    const boards = $("#cal-boards"); boards.replaceChildren();
    boards.classList.toggle("single-post", visiblePosts.size === 1);
    boards.classList.toggle("is-week", mode === "week");
    if (!data.enabled) { boards.append(E("p", {class:"hint",text:"Раздельное расписание для точки ещё не включено."})); return; }
    const first = mode === "week" ? monday(date) : date;
    const days = Array.from({length:mode === "week" ? 7 : 1}, (_,i) => addDays(first,i));
    $("#cal-period").textContent = mode === "week" ? `${dayLabel(first)} — ${dayLabel(days[6])}` : new Intl.DateTimeFormat("ru-RU",{weekday:"long",day:"numeric",month:"long",timeZone:"UTC"}).format(new Date(first+"T12:00Z"));
    $("#cal-point-label").textContent=[data.point.name,data.point.address].filter(Boolean).join(" · ");
    $(".workshop-calendar").classList.toggle("is-week",mode === "week");
    document.querySelectorAll("[data-calendar-mode]").forEach(field=>field.setAttribute("aria-pressed",String(field.dataset.calendarMode===mode)));
    const brand=$("#cal-brand-point");if(brand)brand.textContent=["Мастерская",data.point.address || data.point.name].filter(Boolean).join(" · ");
    $(".dispatch-date").classList.toggle("is-today",date===localDay(new Date()));
    const opens = minutes(data.point.opens_at), closes = minutes(data.point.closes_at);
    const step = data.point.calendar_step_minutes, count = Math.ceil((closes-opens)/step);
    let body;
    if(mode === "day"){
      const head=E("div",{class:"dispatch-board-head",style:`--post-count:${visiblePosts.size}`},[E("span",{text:"Время"})]);
      for(const post of visiblePosts)head.append(E("strong",{text:"Пост "+post}));
      body=E("div",{class:"dispatch-board-body",style:`--post-count:${visiblePosts.size}`});
      const axis=E("div",{class:"dispatch-time-axis","aria-label":"Время смены"});
      const times=[opens];const stride=closes-opens>840?120:60;
      for(let t=Math.ceil((opens+35)/stride)*stride;t<closes-35;t+=stride)times.push(t);
      times.push(closes);
      for(const t of times)axis.append(E("span",{text:clock(t),style:`top:${(t-opens)/(closes-opens)*100}%`}));
      body.append(axis);boards.append(head,body);
    }
    if(mode === "week")weekBoard(boards,days);
    else for (let post = 1; post <= data.posts_count; post++) {
      if (!visiblePosts.has(post)) continue;
      const section = E("section", {class:"cal-post", "aria-label":"Расписание поста " + post});
      const scroll = E("div", {class:"cal-scroll",tabindex:"0"});
      const grid = E("div", {class:"cal-grid",style:`--days:${days.length};--rows:${count};--row-height:36px`});
      for (const day of days) {
        const today = localDay(new Date()) === day;
        const weekday = (new Date(day + "T12:00Z").getUTCDay()+6)%7;
        const workday = !data.point.workdays.length || data.point.workdays.includes(weekday);
        const lane = E("div", {class:"cal-lane"});
        const column = E("div", {class:"cal-day", "data-post":String(post),"data-day":day,style:`height:calc(${count} * var(--row-height))`});
        for(let i=0;i<count;i++) {
          const minute = opens+i*step;
          const inBreak = overlapsBreak(minute, minute+step);
          const closed = !workday || inBreak || minute+step > closes;
          const cell = E("button", {type:"button",class:"cal-cell"+(closed?" is-closed":""),
            "data-post":String(post),"data-day":day,"data-minute":String(minute),
            "aria-label":`Пост ${post}, ${dayLabel(day)} ${clock(minute)}${closed?", нерабочее время":""}`,
            disabled:closed,style:`top:calc(${i} * var(--row-height));height:var(--row-height)`,
          });
          cell.onpointerdown = event => {
            if (event.button !== 0 || busy) return;
            if (!canSelect(post, day, minute, Math.min(minute+step,closes))) return;
            dragging = {post,day,from:minute}; chooseCell(cell); event.preventDefault();
          };
          cell.onclick = () => { if (!dragging && !busy) chooseCell(cell); };
          cell.onkeydown = event => {
            if (busy || !["ArrowDown","ArrowUp"].includes(event.key)) return;
            event.preventDefault();
            const stride = event.key === "ArrowDown" ? step : -step;
            let next = minute + stride;
            while (next >= opens && next < closes && !canSelect(post, day, next, next + step)) next += stride;
            const target = column.querySelector(`[data-minute="${next}"]`);
            if (!target || target.disabled) return;
            if (event.shiftKey) {
              const same = selected?.kind === "range" && selected.post === post && selected.day === day;
              const anchor = same && selected.from === minute ? selected.to - step
                : same && selected.to === minute + step ? selected.from : minute;
              if (!canSelect(post, day, Math.min(anchor, next), Math.max(anchor, next) + step)) return;
              dragging = { post, day, from: anchor };
              chooseCell(target, true);
              dragging = null;
            }
            target.focus();
          };
          column.append(cell);
        }
        for(let t=Math.ceil(opens/60)*60;t<closes;t+=60)if(t>opens)column.append(E("i",{class:"dispatch-gridline",style:`top:calc(${(t-opens)/step} * var(--row-height))`}));
        if(data.point.break_start)column.append(E("span",{class:"dispatch-break-label",text:"Перерыв",style:`top:calc(${(minutes(data.point.break_start)-opens)/step} * var(--row-height))`}));
        for (const row of rowsFor(post,day)) {
          const left = localDay(row.start_at) < day ? opens : minutes(time(row.start_at));
          const overdue=data.overdue.includes(row.id);
          const actualEnd = displayEnd(row);
          if(overdue){
            const heldEnd=data.busy.find(item=>item.id === row.id)?.end_at || row.end_at;
            const from=localDay(row.end_at)<day?opens:Math.max(opens,minutes(time(row.end_at)));
            const to=localDay(heldEnd)>day?closes:Math.min(closes,minutes(time(heldEnd)));
            if(to>from)column.append(E("div",{class:"dispatch-overdue-hold",title:"Пост физически занят до завершения или освобождения",style:`top:calc(${(from-opens)/step} * var(--row-height));height:calc(${(to-from)/step} * var(--row-height))`}));
          }
          const right = overdue && localDay(row.end_at)<day?opens+Math.min(30,closes-opens):localDay(actualEnd) > day ? closes : minutes(time(actualEnd));
          if (right <= opens || left >= closes) continue;
          const y = Math.max(left,opens), finish = Math.min(Math.max(right,y+5),closes);
          const kind = state(row), title = row.kind === "reserve" ? row.reason : row.kind === "hold" ? labels.hold : row.client_name || row.code;
          const card = E("button", {type:"button", class:"cal-event cal-"+kind,
            "data-id":row.id,"aria-label":`${labels[kind] || kind}: ${title}, ${time(row.start_at)}–${time(actualEnd)}`,
            title:[title,row.car_model,row.car_plate,row.service_title,labels[kind]].filter(Boolean).join(" · "),
            style:`top:calc(${(y-opens)/step} * var(--row-height));height:calc(${(finish-y)/step} * var(--row-height))`,
          }, [E("strong",{text:title}),E("span",{text:`${time(row.start_at)}–${time(row.end_at)} · ${overdue?"Задержка":labels[kind] || row.status_display}`}),
            E("small",{text:[row.car_model,row.car_plate].filter(Boolean).join(" · ") || row.service_title})]);
          if(data.conflicts.includes(row.id)) card.classList.add("has-conflict");
          card.onclick = () => { selected={kind:row.kind,row}; paintSelection(true); };
          card.ondblclick = () => { if(row.kind === "booking") details(row); };
          if(row.kind === "hold") card.disabled = true;
          column.append(card);
        }
        const nowMinutes=minutes(time(new Date()));
        if(today && nowMinutes>=opens && nowMinutes<closes) column.append(E("div",{
          class:"cal-now",title:"Текущее время",style:`top:calc(${(nowMinutes-opens)/step} * var(--row-height))`,
        }));
        lane.append(column);grid.append(lane);
      }
      scroll.append(grid);section.append(scroll);body.append(section);
    }
    if(mode === "day")mobileAgenda(boards,first);
    if (!boards.children.length) boards.append(E("p",{class:"hint",text:"Выберите хотя бы один пост."}));
    const paused = $("#cal-paused");paused.replaceChildren();
    for(const row of data.paused) paused.append(E("article",{class:"cal-paused-card"},[
      E("strong",{text:row.client_name || row.client_phone}), E("span",{text:[row.car_model,row.car_plate].filter(Boolean).join(" · ")}),
      E("small",{text:row.service_title}),
      button("Выбрать время продолжения",()=>{$("#cal-paused-panel").hidePopover();resumeTarget=row;selected=null;paintSelection();ctx.toast("Выделите свободный интервал на нужном посту.","info");}),
      button("Карточка клиента",()=>{$("#cal-paused-panel").hidePopover();ctx.onClient(row.user);}),
      button("Завершить ремонт",()=>{$("#cal-paused-panel").hidePopover();ctx.onFinish(row);}),
      button("Отменить запись",()=>{$("#cal-paused-panel").hidePopover();selected={kind:"booking",row};remove();}),
    ]));
    if(!data.paused.length) paused.append(E("p",{class:"hint",text:"Машин вне поста нет"}));
    $("#cal-paused-count").textContent=String(data.paused.length);
    $("#cal-context-paused").textContent="Вне поста · "+data.paused.length;
    $("#cal-alerts").textContent=data.overdue.length?`Незавершённых работ с истёкшим временем: ${data.overdue.length}. Пост занят, пока мастер не завершит работу или не уберёт машину с поста.`:data.conflicts.length?"Есть пересечения интервалов. Требуется решение мастера.":"";
    for(const id of data.overdue){const row=data.bookings.find(x=>x.id===id);if(row)$("#cal-alerts").append(button("Разобрать: "+(row.client_name || row.code)+" · пост "+(row.post_number || "не назначен"),()=>{selected={kind:"booking",row};paintSelection();}));}
    fitScreen();
    paintSelection();
  }
  function fitScreen() {
    const boards=$("#cal-boards");
    const panel=$(".dispatch-context");
    if(innerWidth<=850){panel.setAttribute("popover","auto");panel.setAttribute("role","dialog");}
    else if(panel.hasAttribute("popover")){if(panel.matches(":popover-open"))panel.hidePopover();panel.removeAttribute("popover");panel.removeAttribute("role");}
    const available=Math.max(100,innerHeight-boards.getBoundingClientRect().top-$(".dispatch-foot").getBoundingClientRect().height-22);
    if(innerWidth>850)boards.style.height=available+"px";else boards.style.removeProperty("height");
    boards.style.setProperty("--week-height",available+"px");
    if(innerWidth>850)panel.style.maxHeight=available+"px";else panel.style.removeProperty("max-height");
    for(const grid of boards.querySelectorAll(".cal-grid")){
      const count=Number(grid.style.getPropertyValue("--rows"));
      const height=Math.max(2,(available-64)/count);
      grid.style.setProperty("--row-height",height+"px");
      grid.classList.toggle("cal-dense",height<17);
      for(const event of grid.querySelectorAll(".cal-event"))event.classList.toggle("is-small",event.getBoundingClientRect().height<42);
    }
  }
  function rangePayload() {
    if(selected.kind === "reserve") return {
      pointId, post:selected.row.post_number, start:selected.row.start_at,end:selected.row.end_at,
      reservationId:selected.row.id,
    };
    return {pointId,post:selected.post,start:iso(selected.day+"T"+clock(selected.from)),end:iso(selected.day+"T"+clock(selected.to))};
  }
  function modal(title, body, saveText, save) {
    const context=$(".dispatch-context");if(context.matches(":popover-open"))context.hidePopover();
    dialogOpen=true;
    const yes=button(saveText,async()=>{yes.disabled=true;const ok=await act(save);yes.disabled=false;if(ok){close();reset();await reload();}},true);
    const no=button("Отмена",()=>close());
    const dlg=window.App.dialog({title,body,actions:[no,yes],wide:true});
    const close=()=>{dialogOpen=false;dlg.close();};
    // Escape/клик за окном также должны разрешать последующее обновление.
    const observer=new MutationObserver(()=>{if(!document.body.contains(yes)){dialogOpen=false;observer.disconnect();}});
    observer.observe(document.body,{childList:true,subtree:true});
  }
  function details(row) {
    const body=E("div",{class:"stack"},[
      E("strong",{text:[row.client_name,row.client_phone].filter(Boolean).join(" · ")}),
      E("span",{text:[row.car_model,row.car_plate,row.car_vin].filter(Boolean).join(" · ")}),
      E("p",{text:row.service_title}),E("p",{text:`${time(row.start_at)}–${time(row.end_at)} · пост ${row.post_number || "не назначен"}`}),
      E("p",{text:`${labels[state(row)] || row.status_display} · код ${row.code}`}),
      E("p",{text:row.onec?.request_number?"Заявка 1С: "+row.onec.request_number:"Заявка ещё не подтверждена обменом с 1С"}),
      row.onec?.order_number?E("p",{text:"Заказ-наряд "+row.onec.order_number+" · "+row.onec.order_state+" · итог: "+(row.onec.order_total ?? "не получен")+" ₽"}):null,
      row.onec?.last_error?E("p",{class:"hint-error",text:"Ошибка обмена: "+row.onec.last_error}):null,
      row.onec?.order_number?button("Состав заказ-наряда",()=>showComposition(row)):null,
      button("Карточка клиента — вся информация",()=>ctx.onClient(row.user)),
      button("Изменить запись",()=>ctx.onEdit(row.id)),
    ]);
    const close=button("Закрыть",()=>dlg.close());
    const dlg=window.App.dialog({title:"Запись "+row.code,body,actions:[close],wide:true});
  }
  async function showComposition(row) {
    const data = await ctx.guard(() => ctx.api.get("/master/bookings/" + row.id + "/order-composition/"));
    if (!data) return;
    const body = E("div", {class:"stack"});
    for (const order of data.orders) {
      body.append(E("h3", {text:[order.number, order.deleted ? "Помечен на удаление" : order.state,
        order.total == null ? "Итог не получен" : App.fmt.money(order.total)].filter(Boolean).join(" · ")}));
      const list = E("ul");
      for (const line of order.lines) {
        const work = order.lines.find(item => line.work_id && item.line_id === "work:" + line.work_id);
        const parts = [line.name, work && "для работы «" + work.name + "»",
          line.quantity == null ? null : [line.quantity, line.unit].filter(Boolean).join(" "),
          line.amount == null ? null : App.fmt.money(line.amount),
          Number(line.material_total) > 0 ? "Материалы к работе: " + App.fmt.money(line.material_total) : null,
          line.performers?.join(", ")];
        list.append(E("li", {text:parts.filter(Boolean).join(" · ")}));
      }
      if (order.lines.length) body.append(list);
      else body.append(E("p", {text:"Состав ещё не получен."}));
    }
    if (!data.orders.length) body.append(E("p", {text:"Состав ещё не получен."}));
    const close = button("Закрыть", () => dlg.close());
    const dlg = App.dialog({title:"Заказ-наряды · " + row.code, body, actions:[close], wide:true});
  }
  function changeDuration() {
    const row=selected.row;
    const start=E("input",{type:"datetime-local",id:"cal-start-time",value:localInput(row.start_at),disabled:row.status === "in_progress" && !row.released_at});
    const end=E("input",{type:"datetime-local",id:"cal-end",value:localInput(row.end_at)});
    const post=E("select",{id:"cal-edit-post"},Array.from({length:data.posts_count},(_,i)=>E("option",{value:String(i+1),text:"Пост "+(i+1)})));
    post.value=String(row.post_number || 1);
    post.disabled=row.status === "in_progress" && !row.released_at;
    modal("Время и пост · "+row.code,E("div",{class:"form-grid"},[
      E("div",{class:"field"},[E("label",{for:"cal-edit-post",text:"Пост"}),post]),
      E("div",{class:"field"},[E("label",{for:"cal-start-time",text:"Начало"}),start]),
      E("div",{class:"field"},[E("label",{for:"cal-end",text:"Плановое окончание"}),end]),
      E("p",{class:"hint field-wide",text:"Запись может проходить через весь перерыв, если пост свободен."}),
    ]),"Сохранить время",()=>ctx.api.post("/master/schedule/",{
      booking:row.id,expected_version:row.version,post_number:Number(post.value),
      start_at:iso(start.value),end_at:iso(end.value),visit_kind:row.visit_kind,
    }));
  }
  function reserve() {
    const range=rangePayload(), input=E("input",{id:"cal-reason",maxlength:"240",placeholder:"Отдых, другая машина или другая причина"});
    modal("Резерв · "+selectionText(),E("div",{class:"field"},[
      E("label",{for:"cal-reason",text:"Причина"}),input,
    ]),"Создать резерв",()=>ctx.api.post("/master/schedule/",{
      service_point:pointId,post_number:range.post,start_at:range.start,end_at:range.end,
      reason:input.value.trim() || "Резерв мастера",
    }));
  }
  function remove() {
    const selection=selected;
    const input=E("input",{id:"cal-cancel-reason",maxlength:"500",placeholder:"Причина отмены для клиента"});
    const reserve=selection.kind === "reserve";
    modal(reserve?"Снять резерв?":"Удалить запись из расписания?",E("div",{class:"stack"},[
      E("p",{text:reserve?"Выбранное время станет свободным.":"Запись будет отменена. История сохранится; уведомление отправится по настроенному каналу."}),
      reserve?null:input,
    ]),reserve?"Снять резерв":"Отменить запись",async()=>{
      if(reserve){await ctx.api.request("/master/schedule/",{method:"DELETE",body:{service_point:pointId,reservation:selection.row.id}});return true;}
      if(!input.value.trim()){ctx.toast("Укажите причину отмены.","error");return false;}
      return ctx.api.post(`/master/bookings/${selection.row.id}/cancel/`,{reason:input.value.trim()});
    });
  }
  function confirm() {
    const row=selected.row;
    modal("Подтверждение записи звонком",E("div",{class:"stack"},[
      E("p",{text:row.client_name}),E("a",{href:"tel:"+row.client_phone,text:row.client_phone}),
      E("p",{text:"Нажмите подтверждение после разговора: клиент согласовал услугу и время приезда."}),
    ]),"Позвонил — клиент подтвердил",()=>ctx.api.post("/master/schedule/",{booking:row.id,confirm_call:true}));
  }
  async function release() {
    const row=selected.row;
    modal("Машина физически убрана с поста?",E("p",{text:"Ремонт останется незавершённым. Машина появится в разделе «Вне поста», откуда можно назначить продолжение сейчас или позднее."}),"Освободить пост",async()=>{
      const result=await ctx.api.post("/master/schedule/",{booking:row.id,release:true});
      resumeTarget=result;return result;
    });
  }
  function resume() {
    const range=rangePayload(), row=resumeTarget;
    modal("Продолжить ремонт · "+selectionText(),E("p",{text:[row.client_name,row.car_model,row.car_plate].filter(Boolean).join(" · ")}),"Назначить продолжение",async()=>{
      const result=await ctx.api.post("/master/schedule/",{booking:row.id,expected_version:row.version,
        post_number:range.post,start_at:range.start,end_at:range.end,visit_kind:row.visit_kind});
      resumeTarget=null;return result;
    });
  }
  async function settings() {
    const point=await ctx.guard(()=>ctx.api.get("/master/workshop-settings/?service_point="+pointId));
    if(!point)return;
    const root=$("#hours-form");root.replaceChildren();
    $("#hours-point-name").textContent=point.name+" · "+point.address;
    const controls={};
    for(const [key,label,type,value] of [
      ["opens_at","Открытие","time",point.opens_at.slice(0,5)],
      ["closes_at","Закрытие","time",point.closes_at.slice(0,5)],
      ["break_start","Начало общего перерыва","time",point.break_start?.slice(0,5) || ""],
      ["break_end","Конец общего перерыва","time",point.break_end?.slice(0,5) || ""],
    ]){
      const field=E("input",{id:"hours-"+key,type,value});controls[key]=field;
      root.append(E("div",{class:"field"},[E("label",{for:field.id,text:label}),field]));
    }
    const days=E("div",{class:"choice-row hours-days"});
    weekdays.forEach((name,index)=>{
      const field=E("input",{type:"checkbox",value:String(index),checked:!point.workdays.length || point.workdays.includes(index)});
      days.append(E("label",{class:"check"},[field,document.createTextNode(name)]));
    });
    root.append(E("div",{class:"field field-wide"},[E("span",{class:"label",text:"Рабочие дни"}),days]));
    const step=E("select",{id:"hours-step"},[5,10,15,30,60].map(n=>E("option",{value:String(n),text:n+" минут"})));
    step.value=String(point.calendar_step_minutes);
    root.append(E("div",{class:"field"},[E("label",{for:"hours-step",text:"Шаг календаря"}),step]));
    const calls=E("input",{type:"checkbox",id:"hours-calls",checked:point.call_confirmation_required});
    root.append(E("label",{class:"check field-wide"},[calls,document.createTextNode("Подтверждать онлайн-записи звонком клиенту")]));
    root.append(E("p",{class:"hint field-wide",text:"Время указано в поясе точки: "+point.timezone+". Новый график применяется к онлайн-записи и обоим постам. Настройки календаря 1С проверяются отдельно."}));
    const palette={...defaultColors,...point.calendar_colors},colorInputs={};
    root.append(E("h3",{class:"field-wide",text:"Цвета календаря"}));
    for(const key of Object.keys(defaultColors)){
      const input=E("input",{type:"color",id:"hours-color-"+key,value:palette[key]});colorInputs[key]=input;
      root.append(E("div",{class:"field"},[E("label",{for:input.id,text:labels[key] || "Сегодня"}),input]));
    }
    root.append(button("Вернуть стандартные цвета",()=>{for(const key of Object.keys(defaultColors))colorInputs[key].value=defaultColors[key];}));
    const save=button("Сохранить режим работы",async()=>{
      const payload={service_point:pointId,expected_version:point.version,calendar_step_minutes:Number(step.value),
        calendar_colors:Object.fromEntries(Object.entries(colorInputs).map(([key,input])=>[key,input.value])),
        workdays:[...days.querySelectorAll("input:checked")].map(x=>Number(x.value)),call_confirmation_required:calls.checked};
      for(const key of Object.keys(controls))payload[key]=controls[key].value || null;
      save.disabled=true;
      const ok=await ctx.guard(()=>ctx.api.post("/master/workshop-settings/",payload));
      save.disabled=false;if(ok){ctx.toast("Режим работы сохранён.","ok");reset();await settings();await reload();}
    },true);root.append(save);
  }
  async function init(context) {
    if(started)return;
    ctx=context;
    const catalog=await ctx.guard(()=>ctx.api.get("/master/service-categories/"));
    if(!catalog?.points?.length)return;
    points=catalog.points;pointId=points[0].id;date=localDay(new Date());started=true;
    const point=$("#cal-point");point.replaceChildren(...points.map(p=>E("option",{value:p.id,text:p.name})));
    point.onchange=()=>{pointId=point.value;data=null;resumeTarget=null;reset();reload();};
    $("#cal-date").value=date;$("#cal-date").onchange=event=>{date=event.target.value || date;reset();reload();};
    $("#cal-mode").value=mode;$("#cal-mode").onchange=event=>{mode=event.target.value;reset();reload();};
    document.querySelectorAll("[data-calendar-mode]").forEach(field=>field.onclick=()=>{mode=field.dataset.calendarMode;$("#cal-mode").value=mode;reset();reload();});
    $("#cal-prev").onclick=()=>{date=addDays(date,mode === "week"?-7:-1);$("#cal-date").value=date;reset();reload();};
    $("#cal-next").onclick=()=>{date=addDays(date,mode === "week"?7:1);$("#cal-date").value=date;reset();reload();};
    $("#cal-today").onclick=()=>{date=localDay(new Date());$("#cal-date").value=date;reset();reload();};
    $("#cal-refresh").onclick=reload;
    window.addEventListener("resize",fitScreen);
    $(".cal-actions").addEventListener("click",()=>{const panel=$(".dispatch-context");if(panel.matches(":popover-open"))panel.hidePopover();},true);
    document.querySelectorAll("[data-post-filter]").forEach(field=>field.onclick=()=>{
      visiblePosts.clear();(field.dataset.postFilter === "all"?[1,2]:[Number(field.dataset.postFilter)]).forEach(n=>visiblePosts.add(n));
      document.querySelectorAll("[data-post-filter]").forEach(node=>node.setAttribute("aria-pressed",String(node===field)));
      reset();render();
    });
    $("#cal-new-booking").onclick=()=>ctx.onBook({pointId,paused:data?.paused || []});
    $("#cal-new-reserve").onclick=()=>selected?.kind === "range" &&
      !overlapsBreak(selected.from,selected.to)?reserve():reserveTime();
    $("#cal-book").onclick=()=>{const prefill={...rangePayload(),paused:data.paused};reset();ctx.onBook(prefill);};$("#cal-reserve").onclick=reserve;
    $("#cal-context-close").onclick=()=>{const panel=$(".dispatch-context");if(panel.matches(":popover-open"))panel.hidePopover();reset();};
    $("#cal-remove").onclick=remove;$("#cal-details").onclick=()=>details(selected.row);
    $("#cal-duration").onclick=changeDuration;
    $("#cal-confirm").onclick=confirm;$("#cal-release").onclick=release;$("#cal-resume").onclick=resume;
    $("#cal-start").onclick=async()=>{const ok=await act(()=>ctx.api.post(`/master/bookings/${selected.row.id}/start/`,{}));if(ok)reload();};
    $("#cal-finish").onclick=()=>ctx.onFinish(selected.row);
    document.addEventListener("pointermove",event=>{
      if(!dragging)return;
      const cell=document.elementFromPoint(event.clientX,event.clientY)?.closest(".cal-cell");chooseCell(cell,true);
    });
    document.addEventListener("pointerup",()=>{dragging=null;});
    document.addEventListener("pointercancel",()=>{dragging=null;});
    document.addEventListener("keydown",event=>{if(event.key === "Escape" && !dialogOpen){selected=null;resumeTarget=null;paintSelection();}});
    await reload();
  }
  window.WorkshopCalendar={init,reload,settings};
})();
