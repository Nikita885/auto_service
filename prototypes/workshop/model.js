'use strict';
const INITIAL_DAY = '2026-12-03';
const POST_NAMES = ['Пост 1','Пост 2'];
let DEMO_DAY = INITIAL_DAY;
let DEMO_TIME = 690;
const labels = {
  reserve:'Резерв', pending:'Ожидает звонка', confirmed:'Подтверждена',
  active:'В работе', completed:'Завершена', cancelled:'Отменена', today:'Сегодня'
};
const colors = {reserve:'#D9E3F0',pending:'#FCE8AC',confirmed:'#D3E5FF',active:'#C8EBDC',completed:'#E4E8EF',today:'#E8DCFF'};
const serviceSeed = [
  ['01','Замена масла и фильтра',1800,true,60], ['02','Диагностика ходовой',2400,true,90],
  ['03','Замена тормозных колодок',3200,true,90], ['04','Ремонт системы охлаждения',7800,true,180],
  ['05','Компьютерная диагностика',2600,true,60], ['06','Шиномонтаж',2800,true,60],
  ['07','Проверка аккумулятора',850,false,30], ['08','Промывка радиатора',4600,false,90],
  ['09','Замена ремня ГРМ',8900,false,180], ['10','Регулировка фар',1200,false,30],
  ['11','Обслуживание кондиционера',3500,false,90], ['12','Замена ступичного подшипника',4900,false,120]
].map(([id,name,price,published,duration])=>({id,name,price,published,duration}));
const clientSeed = [
  ['Анна Морозова','+7 900 000-01-01','Kia Rio','А101АА'],['Илья Ветров','+7 900 000-01-02','Hyundai Solaris','А102АА'],
  ['Олег Нестеров','+7 900 000-01-03','Lada Vesta','А103АА'],['Марина Орлова','+7 900 000-01-04','Škoda Rapid','А104АА'],
  ['Дмитрий Волков','+7 900 000-01-05','Renault Duster','А105АА'],['Елена Лебедева','+7 900 000-01-06','Toyota RAV4','А106АА'],
  ['Виктор Астахов','+7 900 000-01-07','Volkswagen Polo','А107АА'],['Софья Константиновна Александрова-Воронцова','+7 900 000-01-08','Mercedes-Benz E-Class All-Terrain','А108АА']
].map(([name,phone,car,plate],i)=>({id:i+1,name,phone,cars:[{car,plate},...(i===0?[{car:'Lada Granta',plate:'А201АА'}]:[])]}));
const clock = n => [Math.floor(n/60),n%60].map(v=>String(v).padStart(2,'0')).join(':');
const mins = value => /^([01]\d|2[0-3]):[0-5]\d$/.test(value)
  ? value.split(':').reduce((n,v)=>n*60+Number(v),0)
  : NaN;
const asDate = day => new Date(day+'T12:00:00Z');
const fmtDate = (day,options) => new Intl.DateTimeFormat('ru',{...options,timeZone:'UTC'}).format(asDate(day));
function addDays(day,n) {
  const d=asDate(day); d.setUTCDate(d.getUTCDate()+n); return d.toISOString().slice(0,10);
}
const weekday = day => (asDate(day).getUTCDay()+6)%7;
const interval = (day,post,start,end) => ({day,post,start,end});
const overlaps = (a,b) => a.day===b.day && a.post===b.post && a.start<b.end && b.start<a.end;
const isPast = (day,time) => day<DEMO_DAY || (day===DEMO_DAY && time<=DEMO_TIME);
function seed() {
  const bookings=[];
  function add(id,client,service,status,span,occupancy='planned',sync='delivered',reason='') {
    const serviceRow=serviceSeed.find(s=>s.id===service);
    const order=status==='completed'?orderFor(id,serviceRow,'Закрыт','Оплачено · чек выдан'):
      status==='active'?orderFor(id,serviceRow,'Открыт',id===110?'Оплачено · чек выдан':'Ожидает расчёта в 1С'):null;
    bookings.push({id,client,car:0,service,status,span,occupancy,sync,reason,revision:1,externalRevision:1,
      history:[{text:'Запись создана',span}],order});
  }
  add(101,1,'01','completed',interval(DEMO_DAY,1,540,600),'released');
  add(102,2,'03','active',interval(DEMO_DAY,1,615,735),'occupied');
  add(103,null,null,'reserve',interval(DEMO_DAY,1,810,855),'planned','local','Личные дела');
  add(104,3,'01','pending',interval(DEMO_DAY,1,900,960),'planned','delivered');
  add(105,4,'06','confirmed',interval(DEMO_DAY,1,990,1050),'planned','queued');
  add(106,5,'04','active',interval(DEMO_DAY,2,540,660),'occupied','delivered','Ожидается проверка герметичности');
  add(107,6,'02','confirmed',interval(DEMO_DAY,2,690,735),'planned','conflict');
  add(108,7,'05','confirmed',interval(DEMO_DAY,2,840,930),'planned','error');
  add(109,8,'04','confirmed',interval(DEMO_DAY,2,960,1110));
  add(110,1,'04','active',interval(addDays(DEMO_DAY,-1),2,900,1050),'off','delivered','Ожидаем патрубок');
  for(const [offset,ids] of [[-2,[1,3]],[-1,[2,6]],[1,[5,7]],[2,[1,4]],[3,[3,8]]]) {
    ids.forEach((client,i)=>add(111+bookings.length,client,i?'02':'01',offset<0?'completed':'confirmed',
      interval(addDays(DEMO_DAY,offset),i+1,i?810:600,i?930:690),offset<0?'released':'planned'));
  }
  return {bookings,clients:structuredClone(clientSeed),services:structuredClone(serviceSeed),lastSync:'03.12.2026, 11:24',
    config:{open:540,close:1140,breakStart:780,breakEnd:810,days:[0,1,2,3,4,5],
      defaults:[60,90],step:15,colors:{...colors}}};
}
function orderFor(id,service,state,payment) {
  return {number:'ЗН-'+String(id).padStart(5,'0'),state,payment,
    lines:[['Работа',service.name,1,'усл.',service.price],['Материал','Расходные материалы',2,'шт.',350]]};
}
function shiftError(config,span) {
  if(!config.days.includes(weekday(span.day))) return 'Точка закрыта в этот день.';
  if(span.start<config.open || span.end>config.close) return 'Укажите интервал в пределах смены.';
  if(config.breakEnd>config.breakStart && span.start<config.breakEnd && span.end>config.breakStart) return 'Интервал пересекает перерыв.';
  return '';
}
function intervalError(config,span) {
  if(!span.day||!POST_NAMES[span.post-1]||!Number.isFinite(span.start)||!Number.isFinite(span.end)) {
    return 'Укажите дату, пост, начало и окончание.';
  }
  if(span.end<=span.start) return 'Окончание должно быть позже начала.';
  if(span.end-span.start<config.step) return 'Минимальная длительность — '+config.step+' мин.';
  if((span.end-span.start)%config.step!==0) return 'Длительность должна быть кратна '+config.step+' мин.';
  return shiftError(config,span);
}
function blockedBy(state,span,ignore) {
  return state.bookings.find(b=>{
    if(b.id===ignore || ['completed','cancelled'].includes(b.status) || ['off','released'].includes(b.occupancy)) return false;
    if(b.status==='reserve' && isPast(b.span.day,b.span.end)) return false;
    if(b.occupancy==='occupied' && isPast(b.span.day,b.span.end) && b.span.day<=span.day && span.day===DEMO_DAY) {
      return b.span.post===span.post && span.end>b.span.start;
    }
    return overlaps(b.span,span);
  });
}
function validate(state,span,ignore) {
  const base=intervalError(state.config,span);
  if(base) return base;
  if(isPast(span.day,span.start-1)) return 'Выберите время после ' + clock(DEMO_TIME) + ' демонстрационного дня.';
  const block=blockedBy(state,span,ignore);
  if(!block) return '';
  if(block.occupancy==='occupied' && isPast(block.span.day,block.span.end)) {
    return 'Пост удерживает незавершённый ремонт МА-'+block.id+'. Завершите работу или освободите пост физически.';
  }
  return 'Пересечение с '+(block.status==='reserve'?'резервом':'записью МА-'+block.id)+'.';
}
function syncLabel(b) {
  return ({delivered:'Доставлена в 1С',queued:'Ожидает отправки',error:'Ошибка обмена',conflict:'Конфликт версий',local:'Только в расписании'})[b.sync];
}
const money = n => new Intl.NumberFormat('ru-RU').format(n)+' ₽';
