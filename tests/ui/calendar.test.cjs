const { test } = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const fs = require('node:fs/promises');
const path = require('node:path');
const http = require('node:http');

test('calendar selection, confirmation, reservations, paused repairs and hours', {
  skip: !process.env.MASTER_PREVIEW_HTML, timeout: 90000,
}, async () => {
  const root=path.resolve(__dirname,'../../apps/web/static');
  const html=await fs.readFile(process.env.MASTER_PREVIEW_HTML);
  const server=http.createServer(async(req,res)=>{
    const url=new URL(req.url,'http://localhost');
    if(url.pathname.startsWith('/reference/')){
      const target=path.resolve(__dirname,'../../prototypes/workshop',url.pathname.slice('/reference/'.length));
      const proto=path.resolve(__dirname,'../../prototypes/workshop');
      if(!target.startsWith(proto+path.sep)){res.writeHead(403);res.end();return;}
      res.setHeader('Content-Type',target.endsWith('.html')?'text/html; charset=utf-8':target.endsWith('.js')?'application/javascript':'text/css');
      res.end(await fs.readFile(target));return;
    }
    if(url.pathname==='/master/'){res.setHeader('Content-Type','text/html; charset=utf-8');res.end(html);return;}
    const file=path.resolve(root,url.pathname.replace(/^\/static\//,''));
    if(!file.startsWith(root+path.sep)){res.writeHead(403);res.end();return;}
    try {res.setHeader('Content-Type',file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':'image/svg+xml');res.end(await fs.readFile(file));}
    catch {res.writeHead(404);res.end();}
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const base=`http://127.0.0.1:${server.address().port}`;
  const browser=await chromium.launch({headless:true,executablePath:process.env.PW_EXECUTABLE});
  try {
    for(const {width,height} of [{width:1366,height:768},{width:1920,height:1080},{width:390,height:844}]){
      const page=await browser.newPage({viewport:{width,height}});
      const errors=[],unexpected=[],writes=[];
      page.on('pageerror',error=>errors.push(error.message));
      await page.clock.install({time:new Date('2026-12-01T04:00:00Z')});
      await page.addInitScript(()=>{localStorage.setItem('staff.access','test');localStorage.setItem('staff.refresh','test');});
      let config={id:'p1',name:'МойСервис',address:'Полевая улица, 4',timezone:'Asia/Yekaterinburg',
        opens_at:'10:00:00',closes_at:'19:00:00',workdays:[],calendar_step_minutes:15,
        break_start:null,break_end:null,call_confirmation_required:true,version:'2026-12-01T03:00:00Z'};
      const make=(id,post,start,end,status,extra={})=>({id,post_number:post,start_at:`2026-12-01T${start}:00+05:00`,end_at:`2026-12-01T${end}:00+05:00`,status,
        client_name:{pending:'Сергей',confirmed:'Женя',working:'Иван',paused:'Никита'}[id] || 'Виктория',
        client_phone:'+79005550021',car_model:'Lada Vesta',car_plate:'А123ВС74',service_title:'Шиномонтаж',user:'u1',
        code:id.toUpperCase(),version:'2026-12-01T03:00:00Z',visit_kind:'scheduled',confirmation_required:status==='pending',...extra});
      const bookings=[make('pending',1,'10:00','11:00','pending'),make('confirmed',1,'12:00','13:00','pending',{confirmation_required:false}),
        make('working',1,'11:00','12:00','in_progress'),make('done',1,'15:00','16:00','completed',{released_at:'2026-12-01T15:45:00+05:00'}),
        make('early-done',1,'16:30','19:00','completed',{released_at:'2026-12-01T08:30:00+05:00'})];
      let lateMode=false,offline=false;
      let paused=[make('paused',2,'10:00','11:00','in_progress',{released_at:'2026-12-01T08:00:00+05:00'})];
      let reservations=[{id:'r1',post_number:2,start_at:'2026-12-01T13:00:00+05:00',end_at:'2026-12-01T15:00:00+05:00',reason:'Резерв под ремонт'}];
      await page.route('**/api/v1/**',async route=>{
        const request=route.request(),url=new URL(request.url()),p=url.pathname.replace('/api/v1','');let data={};
        if(request.method()==='POST')writes.push({p,body:request.postDataJSON()});
        if(p==='/auth/me/')data={role:'master',full_name:'Тестовый мастер'};
        else if(p==='/service-points/')data=[{...config}];
        else if(p==='/master/bookings/')data={results:[]};
        else if(p==='/master/bookings/summary/')data={total:0,pending:0,in_progress:0,completed:0};
        else if(p==='/master/live-drafts/')data=[];
        else if(p==='/master/clients/')data=[{id:'u1',full_name:'Иван',phone:'+79005550021',car:'Lada Vesta'}];
        else if(p==='/master/service-categories/')data={points:[{...config,split_posts:true,posts_count:2,slot_minutes:30}],categories:[]};
        else if(p==='/master/walk-in/services/')data=[{id:'s1',name:'Шиномонтаж',category_title:'Услуги 1С',total_price:'900.00',available_quantity:null}];
        else if(p==='/master/workshop-settings/'){
          if(request.method()==='POST')config={...config,...request.postDataJSON(),version:'2026-12-01T04:01:00Z'};
          data=config;
        }
        else if(p==='/master/schedule/'){
          if(offline && request.method()==='GET'){await route.fulfill({status:503,json:{message:'Расписание временно недоступно'}});return;}
          if(request.method()==='POST'){
            const body=request.postDataJSON();
            if(body.confirm_call){const row=bookings.find(x=>x.id===body.booking);row.confirmation_required=false;row.confirmed_at='2026-12-01T04:00:00Z';data=row;}
            else if(body.booking){
              const row=[...paused,...bookings].find(x=>x.id===body.booking);
              data={...row,...body,id:body.booking,local_time:'01.12.2026 13:00'};
              if(body.booking==='paused')paused=[];
            }
            else {reservations.push({...body,id:'r2'});data={id:'r2'};}
          } else if(request.method()==='DELETE'){
            reservations=reservations.filter(x=>x.id!==request.postDataJSON().reservation);data={};
          } else data={enabled:true,posts_count:2,timezone:config.timezone,slot_minutes:30,settings:config,
            bookings,paused,reservations,conflicts:[],overdue:lateMode?['working']:[],busy:[...bookings.filter(x=>x.status!=='completed'),...reservations].map(x=>({id:x.id,post_number:x.post_number,start_at:x.start_at,end_at:lateMode && x.id==='working'?'2026-12-01T19:00:00+05:00':x.end_at}))};
        } else {unexpected.push(p);}
        await route.fulfill({json:data});
      });
      await page.goto(base+'/master/');
      await page.locator('.cal-post').first().waitFor({state:'attached'});
      const event=id=>width>850?page.locator(`.cal-event[data-id=${id}]`):page.locator(`[data-mobile-id=${id}]`);
      assert.equal(await page.locator('.cal-post').count(),2);
      assert.equal(await event('early-done').isVisible(),true);
      if(width>850){
        assert.match(await event('early-done').getAttribute('aria-label'),/16:30–19:00/);
        assert.match(await event('done').getAttribute('aria-label'),/15:00–15:45/);
      }
      if(width>850)assert.equal(await page.evaluate(()=>document.scrollingElement.scrollHeight<=innerHeight+1),true);
      if(width>850)for(const grid of await page.locator('.cal-grid').all()){const box=await grid.boundingBox();assert.ok(box.y+box.height<=height+1,'full shift fits viewport');}
      await page.locator('.dispatch-create').getByRole('button',{name:/Вне поста/}).click();
      assert.equal(await page.locator('#cal-paused-panel').isVisible(),true);
      await page.keyboard.press('Escape');
      assert.equal(await page.locator('.cal-event.cal-pending').count(),1);
      assert.match(await page.locator('#cal-paused').innerText(),/Никита/);
      await event('pending').click();
      assert.equal(await page.locator('#cal-start').isDisabled(),true);
      await page.locator('#cal-confirm').click();
      await page.getByRole('button',{name:'Позвонил — клиент подтвердил',exact:true}).click();
      await page.getByRole('button',{name:'Позвонил — клиент подтвердил',exact:true}).waitFor({state:'detached'});
      await page.locator('.workshop-calendar[aria-busy=false]').waitFor();
      assert.equal(await event('pending').evaluate(node=>node.classList.contains('cal-confirmed')),true);
      await event('working').click();
      assert.equal(await page.locator('#cal-release').isVisible(),true);
      await page.locator('#cal-duration').click();
      await page.locator('#cal-end').fill('2026-12-01T12:15');
      await page.getByRole('button',{name:'Сохранить время',exact:true}).click();
      await page.locator('#cal-end').waitFor({state:'detached'});
      await page.locator('.workshop-calendar[aria-busy=false]').waitFor();
      assert.equal(writes.find(x=>x.body.booking==='working').body.end_at,'2026-12-01T07:15:00.000Z');
      if(width>850){
      const lane=page.locator('.cal-day[data-post="2"][data-day="2026-12-01"]');
      const first=lane.locator('[data-minute="600"]');
      await first.focus();
      await page.keyboard.press('Enter');
      await page.keyboard.press('Shift+ArrowDown');
      assert.match(await page.locator('#cal-selection').innerText(),/10:00–10:30/);
      await page.keyboard.press('ArrowDown');
      assert.equal(await page.evaluate(()=>document.activeElement.dataset.minute),'630');
      await lane.locator('[data-minute="645"]').scrollIntoViewIfNeeded();
      await lane.locator('[data-minute="600"]').scrollIntoViewIfNeeded();
      const start=await lane.locator('[data-minute="600"]').boundingBox();
      const end=await lane.locator('[data-minute="645"]').boundingBox();
      await page.mouse.move(start.x+start.width/2,start.y+start.height/2);await page.mouse.down();
      await page.mouse.move(end.x+end.width/2,end.y+end.height/2,{steps:8});await page.mouse.up();
      assert.match(await page.locator('#cal-selection').innerText(),/10:00–11:00/);
      await page.locator('#cal-reserve').click();
      await page.locator('#cal-reason').fill('Диагностика');
      }else{
        await page.locator('#cal-new-reserve').click();
        await page.locator('#reserve-post').selectOption('2');
        await page.locator('#reserve-start').fill('10:00');await page.locator('#reserve-end').fill('11:00');
        await page.locator('#reserve-reason').fill('Диагностика');
      }
      await page.getByRole('button',{name:'Создать резерв',exact:true}).click();
      await event('r2').waitFor();
      assert.equal(writes.find(x=>x.body.reason==='Диагностика').body.post_number,2);
      await event('r1').click();
      await page.locator('#cal-book').click();
      assert.equal(await page.locator('#wi-post').inputValue(),'2');
      assert.equal(await page.locator('#wi-minutes').inputValue(),'120');
      assert.equal(await page.locator('#wi-date').inputValue(),'2026-12-01');
      await page.locator('#wi-continuation').selectOption('paused');
      assert.equal(await page.locator('#wi-phone').inputValue(),'+79005550021');
      await page.getByRole('button',{name:'Продолжить ремонт',exact:true}).click();
      await page.locator('#wi-continuation').waitFor({state:'detached'});
      assert.equal(writes.find(x=>x.body.booking==='paused').body.reservation_id,'r1');
      await event('r2').click();await page.locator('#cal-remove').click();
      await page.getByRole('dialog').getByRole('button',{name:'Снять резерв',exact:true}).click();
      await event('r2').waitFor({state:'detached'});
      await page.getByRole('tab',{name:'Настройки',exact:true}).click();
      await page.locator('#hours-opens_at').waitFor();
      assert.equal(await page.locator('#hours-calls').isChecked(),true);
      await page.locator('#hours-color-reserve').fill('#aabbcc');
      await page.locator('#hours-break_start').fill('16:00');await page.locator('#hours-break_end').fill('16:30');
      await page.getByRole('button',{name:'Сохранить режим работы',exact:true}).click();
      await page.getByRole('tab',{name:'Календарь',exact:true}).click();
      assert.equal(writes.find(x=>x.p==='/master/workshop-settings/').body.calendar_colors.reserve,'#aabbcc');
      if(width>850){
        const lane=page.locator('.cal-day[data-post="2"][data-day="2026-12-01"]');
        await lane.locator('[data-minute="960"]').waitFor({state:'visible'});
        assert.equal(await lane.locator('[data-minute="960"]').isDisabled(),true);
        const start=await lane.locator('[data-minute="900"]').boundingBox();
        const end=await lane.locator('[data-minute="1125"]').boundingBox();
        await page.mouse.move(start.x+start.width/2,start.y+start.height/2);
        await page.mouse.down();
        await page.mouse.move(end.x+end.width/2,end.y+end.height/2,{steps:20});
        await page.mouse.up();
        assert.match(await page.locator('#cal-selection').innerText(),/15:00–19:00/);
        assert.equal(await page.locator('#cal-reserve').isVisible(),false);
        await page.locator('#cal-book').click();
        assert.equal(await page.locator('#wi-minutes').inputValue(),'240');
        await page.getByRole('dialog').getByRole('button',{name:'Отмена',exact:true}).click();
      }
      await page.getByRole('tab',{name:'Клиенты',exact:true}).click();
      assert.equal(await page.getByRole('button',{name:'Найти клиента',exact:true}).isVisible(),true);
      assert.equal(await page.locator('#cal-boards').isVisible(),false);
      await page.locator('#people-query').fill('0021');await page.locator('#people-find').click();
      await page.locator('#people-results .dispatch-client').waitFor();
      assert.match(await page.locator('#people-results').innerText(),/Иван/);
      await page.getByRole('tab',{name:'Календарь',exact:true}).click();
      await page.locator('[data-post-filter="1"]').click();
      assert.equal(await page.locator('.cal-post').count(),1);
      await page.locator('[data-post-filter="all"]').click();
      await page.locator('[data-calendar-mode=week]').click();
      await page.locator('.dispatch-week').waitFor();
      assert.equal(await page.locator('.dispatch-week-day').count(),7);
      await page.locator('[data-calendar-mode=day]').click();
      await page.locator('.cal-day').first().waitFor({state:'attached'});
      await page.getByRole('tab',{name:'Обмен с 1С',exact:true}).click();
      assert.match(await page.locator('#exchange-results').innerText(),/Подтверждение доставки/);
      await page.getByRole('tab',{name:'Календарь',exact:true}).click();
      await page.locator('.toast button').evaluateAll(nodes=>nodes.forEach(node=>node.click()));
      await fs.mkdir('test-results',{recursive:true});
      await page.screenshot({path:`test-results/dispatcher-matched-${width}.png`,fullPage:true});
      assert.equal(await page.locator('.dispatch-free-label').count(),0);
      assert.doesNotMatch(await page.locator('.workshop-calendar').innerText(),/[+＋]\s*Свободно/);
      if(width>850){
        assert.equal(await page.locator('.dispatch-time-axis').count(),1);
        assert.match(await page.locator('.dispatch-time-axis').innerText(),/19:00/);
        const ref=await browser.newPage({viewport:{width,height}});
        await ref.goto(base+'/reference/dispatcher.html');
        await ref.evaluate(()=>{state.bookings=[];ui.selected=null;ui.scenario='normal';render();});
        const measure=(p,selectors)=>p.evaluate(list=>list.map(selector=>{const el=document.querySelector(selector),r=el.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,font:getComputedStyle(el).fontSize};}),selectors);
        const live=await measure(page,['.dispatch-head h1','.cal-boards','.dispatch-context','.dispatch-board-head']);
        const original=await measure(ref,['.page-head h1','.vertical-board','.workspace>.context','.board-head']);
        assert.equal(live[0].font,original[0].font,'heading size matches prototype');
        for(const [index,name] of [[1,'calendar'],[2,'context']]){
          assert.ok(Math.abs(live[index].x-original[index].x)<=4,name+' horizontal position');
          assert.ok(Math.abs(live[index].width-original[index].width)<=4,name+' width');
          assert.ok(Math.abs(live[index].y-original[index].y)<=5,name+' vertical position: '+JSON.stringify({live:live[index],reference:original[index]}));
        }
        assert.equal(live[3].height,original[3].height,'shared post header');
        await ref.close();
      }
      await page.locator('#theme-toggle').click();
      await page.screenshot({path:`test-results/dispatcher-dark-${width}.png`,fullPage:true});
      await page.locator('#theme-toggle').click();
      lateMode=true;
      Object.assign(bookings.find(row=>row.id==='working'),{start_at:'2026-11-30T09:00:00+05:00',end_at:'2026-11-30T11:00:00+05:00',checkout_state:'prepared'});
      await page.locator('#cal-refresh').click();
      await page.locator('#cal-alerts').filter({hasText:'Незавершённых'}).waitFor();
      await event('working').click();
      assert.equal(await page.locator('#cal-finish').isDisabled(),true);
      assert.equal(await page.locator('#cal-release').isEnabled(),true);
      assert.match(await page.locator('#cal-context-info').innerText(),/начат расчёт/);
      if(width>850){const box=await page.locator('.dispatch-context').boundingBox();assert.ok(box.y+box.height<=height);}
      await page.locator('#cal-context-close').click();
      offline=true;
      await page.locator('#cal-refresh').click();
      await page.locator('#cal-boards .hint-error').waitFor();
      assert.equal(await page.locator('#cal-new-reserve').isDisabled(),true);
      assert.equal(await page.locator('#cal-new-booking').isDisabled(),true);
      offline=false;await page.locator('#cal-refresh').click();
      await event('working').waitFor();
      assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);
      await page.close();
    }
  } finally {await browser.close();await new Promise(resolve=>server.close(resolve));}
});
