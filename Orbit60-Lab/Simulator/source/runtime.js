// Browser board: the embedded freestanding C build has no URL, host imports or network I/O.
const $ = id => document.getElementById(id);
const all = selector => Array.from(document.querySelectorAll(selector));
const pad = v => String(v).padStart(2,'0');
const clamp = (n,lo,hi) => Math.max(lo,Math.min(hi,n));
const cn = ['时钟','计时','环境','水平','日志','显示','能源','波形','现场'];
const rtc = ['RTC LOST','SET TIME','RTC OK','SOFT'];
const modes = ['', 'HOUR', 'MIN', 'FOCUS', 'BREAK'];
const limits = {
  HOUR: ['小时',0,23,'a','MIN'], MIN: ['分钟',0,59,'b',''],
  FOCUS: ['专注时长',1,90,'a','BREAK'], BREAK: ['休息时长',1,30,'b','']
};
const runNames = ['就绪','计时中','已暂停'];
const pressed = new Map();
const keyMasks = {mode:1,minus:2,plus:4};
const codeEvents = {mode:1,hold:2,minus:3,plus:4};
const keyButtons = all('[data-key]');
const decoder = new TextDecoder();
const binary = Uint8Array.from(atob($('firmware').textContent), c=>c.charCodeAt(0));
const fw = new WebAssembly.Instance(new WebAssembly.Module(binary)).exports;
const bytes = new Uint8Array(fw.memory.buffer);
const fields = decoder.decode(bytes.subarray(fw.fields(),bytes.indexOf(0,fw.fields()))).trim().split(' ');
const uiState = new Int32Array(fw.memory.buffer,fw.values(),fields.length);
const ledCodes = new Uint8Array(fw.memory.buffer,fw.leds(),180);
const oledFrame = new Uint8Array(fw.memory.buffer,fw.oled(),1024);
const defaultInputs = () => ({temp:234,hum:480,press:10132,roll:0,pitch:150,sht:true,bmp:true,lis:true,crc:false,invalid:false,ambient:76});
let sim = defaultInputs(), speed=1, liveClock=true, preview=null;
let lastNow=0, lastSync=0, lastAlert=0, o={};
const sourceTime = d => (d.getHours()*60+d.getMinutes())*60+d.getSeconds();
function syncHost(d=new Date()) {
  const year=d.getFullYear();
  fw.rtc(year>=2000 && year<=2099 ? year:0,d.getMonth()+1,d.getDate(),sourceTime(d),d.getMilliseconds(),2);
  lastSync = performance.now();
}
function wallDate() {
  const t = o.year ? Date.UTC(o.year,o.month-1,o.day) : 0;
  return t + o.wall*1000 + o.sub;
}
function restorePreview() {
  if (!preview) return;
  liveClock=preview.live;
  if (liveClock) syncHost();
  else {
    const d = new Date(preview.epoch+performance.now()-preview.since);
    fw.rtc(preview.hasDate?d.getUTCFullYear():0,d.getUTCMonth()+1,d.getUTCDate(),
      (d.getUTCHours()*60+d.getUTCMinutes())*60+d.getUTCSeconds(),d.getUTCMilliseconds(),preview.rtc);
  }
  preview=null;
}
function dayNight() {
  if (preview) { restorePreview(); return; }
  if (!o.known) return;
  preview={epoch:wallDate(),hasDate:!!o.year,since:performance.now(),rtc:o.rtcId,live:liveClock};
  liveClock=false;
  fw.rtc(o.year,o.month,o.day,(o.night?14:22)*3600 + o.wall%3600,o.sub,o.rtcId);
}
function sendAir() {
  fw.air(sim.temp*10,sim.hum*10,sim.press*10,Number(sim.sht)+2*Number(sim.bmp)+4*Number(sim.crc)+8*Number(sim.invalid));
}
function sendPose() {
  const r=sim.roll*Math.PI/1800, p=sim.pitch*Math.PI/1800;
  const length=Math.cos(p)*1000;
  fw.pose(Math.round(Math.sin(r)*length),Math.round(Math.cos(r)*length),Math.round(Math.sin(p)*1000),Number(sim.lis));
}
function sendLight() { fw.light(Math.round(sim.ambient*4095/100)); }
function applyInputs() { sendAir();sendPose();sendLight(); }
function snapshot() {
  fw.values();
  const next={};
  fields.forEach((name,i)=>next[name]=uiState[i]);
  for (const k of ['stamp','runtime','loggedAt','logSeq','learnAt','irAt','buzzAt','latest','nvAt','dropped']) next[k] >>>= 0;
  next.sampleAge=(next.runtime-next.loggedAt)>>>0;
  next.clock=next.page===0;
  next.edit=modes[next.editId];
  next.rtc=rtc[next.rtcId];
  next.h=Math.floor(next.wall/3600);
  next.m=Math.floor(next.wall/60)%60;
  next.s=next.wall%60;
  return next;
}
function read(ticking=false) {
  const was=o;
  o=snapshot();
  if (o.saved!==was.saved) { liveClock=false; preview=null; }
  if (o.alarms!==was.alarms && was.alarms!==undefined) {
    notify(o.onBreak?'专注结束，按 + 开始休息':'休息结束，按 + 开始专注');
  }
  if (ticking && was.edit && !o.edit && !o.keys && o.alarms===was.alarms) notify('设置已超时，改动未保存');
}
function resetDevice(blank=true,mode=2,selfTest=false) {
  if (blank) sim=defaultInputs();
  speed=1; preview=null; liveClock=mode===2; lastAlert=0;
  fw.reset(+blank,+selfTest);
  resetLab();
  if (liveClock) syncHost();
  else fw.rtc(0,0,0,0,0,mode);
  applyInputs();
  fw.service();
  lastNow=Math.floor(performance.now());
  o=snapshot();
}
function advance() {
  const now=Math.floor(performance.now());
  let dt=Math.max(0,now-lastNow);
  lastNow=now;
  while (dt>0) {
    const step=Math.min(86400000,dt);
    fw.elapse(step,speed);
    dt-=step;
  }
  read(true);
  if (liveClock && now-lastSync>=1000) { syncHost(); read(); }
}
function act(key) { fw.act(codeEvents[key]); read(); }
function visit(page) { fw.visit(page); read(); }
function adjustTo(value) {
  if (!o.edit) return;
  const [,lo,hi,slot]=limits[o.edit], target=clamp(Math.round(value),lo,hi);
  const step = target>o[slot] ? 'plus' : 'minus';
  for (let i=0;i<=hi-lo && o.edit && o[slot]!==target;i++) act(step);
}
function brightnessTo(n) {
  if (o.page!==0 || o.edit) return;
  for (let i=0;i<6 && o.brightness!==n;i++) act('plus');
}
function stepTo(field,target,n) {
  for (let i=0;i<n && o[field]!==target;i++) act('plus');
}
function hands() {
  return {hour:(o.h%12)*5+Math.floor(o.m/12),minute:o.m,second:o.s};
}
function digits() {
  if (o.clock) return o.edit?[o.a,o.b]:[o.h,o.m];
  if (o.edit) return [o[limits[o.edit][3]],0];
  const seconds=Math.ceil(o.remaining/1000);
  return [Math.floor(seconds/60),seconds%60];
}
const night = () => !!o.night;
const visibleRing = () => Array.from({length:60},(_,i)=>[ledCodes[i*3],ledCodes[i*3+1],ledCodes[i*3+2]]);
const elapsed = stamp => (o.stamp-stamp)>>>0;
const cfgLevel = () => o.brightness?'L'+o.brightness:'AUTO';
const status = () => !o.known?'SAFE':o.night?'NIGHT':cfgLevel();
const readingDate = () => o.year ? o.month+' 月 '+o.day+' 日　星期'+'日一二三四五六'[new Date(Date.UTC(o.year,o.month-1,o.day)).getUTCDay()] : '日期未设';
const formatClock = wall => pad(Math.floor(wall/3600))+':'+pad(Math.floor(wall/60)%60)+':'+pad(wall%60);
const timePair = sec => pad(Math.floor(sec/60))+':'+pad(sec%60);
function airValue(i) {
  if (i===2) return o.bmp ? Math.floor((o.press+5)/10) : null;
  if (!o.sht) return null;
  if (i===1) return Math.floor((o.hum+5)/10);
  const t=o.fahrenheit ? Math.trunc((o.temp*9+(o.temp<0?-2:2))/5)+3200 : o.temp;
  return Math.trunc((t+(t<0?-5:5))/10);
}
const units = i => i===0?(o.fahrenheit?'°F':'°C'):i===1?'%':'hPa';
const fixed = n => n===null?'—':(n/10).toFixed(1);
const metric = i => fixed(airValue(i))+(airValue(i)===null?'':' '+units(i));
