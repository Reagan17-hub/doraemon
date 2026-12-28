// Numerical cross-checks of the embedded LAB firmware. All peripherals are simulated.
'use strict';
const assert=require('node:assert/strict');
const {device}=require('./model.cjs');
const {c,line,start,read,data}=device();
const cmd=(s,reply='OK')=>assert.equal(line(s),reply+'\r\n',s);
const step=n=>c.elapse(n,1);
const wave=()=>{
  const lines=line('WAVE').trim().split('\r\n');
  assert.equal(lines.shift(),'sample,t_us,a_raw,b_raw,a_mv,b_mv');
  assert.equal(lines.pop(),'END 128');
  assert.equal(lines.length,128);
  return lines.map(s=>s.split(',').map(Number));
};
const history=(count='ALL')=>{
  const lines=line('HISTORY '+count).trim().split('\r\n');
  const ending=lines.pop();
  assert.equal(lines.shift(),'seq,date,time,rtc,uptime_ms,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc,bus_mv,current_ua,power_mw,energy_uwh,a_mv,b_mv,pwm_hz,duty_pct');
  assert.equal(ending,'END '+lines.length);
  return lines.map(s=>s.split(','));
};
start();
assert.match(line('LAB'),/INA=OK MV=4980 UA=121500 MW=605 UWH=\d+ .*PWM=OFF SCOPE=EMPTY .*NOR=SCAN ID=EF4018 STORE=OFF,60/);
cmd('STORE ON 1','ERR BUSY');cmd('HISTORY 1','ERR BUSY');cmd('WAVE','ERR SCOPE');
step(4000);
assert.equal(read().nor,1);
cmd('ENERGY RESET');
step(36002);
assert.ok(Math.abs(read().net-6050)<24);
const net=read().net;
c.supply(5000,-25000,0);step(4000);
assert.equal(read().mw,-125);assert.ok(read().net<net-100);
for (const mode of [1,2]) {
  c.supply(5000,120000,mode);step(1200);
  assert.match(line('LAB'),new RegExp('INA='+(mode===1?'LOST':'SAT')+' MV=- UA=- MW=-'));
  const capped=read().net;
  step(2500);
  assert.equal(read().net,capped);
  c.supply(4980,121500,0);step(1200);
  assert.equal(read().ina,1);
  assert.ok(read().net-capped<210);
}
cmd('PAGE POWER');c.act(2);c.service();assert.equal(read().net,0);
console.log('PASS LAB energy direction, dropout, saturation, restart and reset');

// Independent exponential reference. The freestanding C build deliberately
// uses a rational approximation requiring no libm import.
function sampled(hz,duty,us,channel) {
  const div=Math.ceil(48e6/(65535*hz)), top=Math.round(48e6/(div*hz));
  const cycle=div*top/48,high=div*Math.round(top*duty/100)/48;
  const t=(us*48%(div*top))/48;
  const solve=tau=>{
    const peak=Math.expm1(-high/tau)/Math.expm1(-cycle/tau);
    return t>=high ? peak*Math.exp(-(t-high)/tau) :
       1-(1-peak*Math.exp(-(cycle-high)/tau))*Math.exp(-t/tau);
  };
  const a=solve(10),tau=1000*200/210;
  const mv=channel ? (solve(tau)*tau-a*10)/(tau-10)*3300*200/210 : a*3300*200/201;
  return Math.round(mv*4095/6600);
}
cmd('PAGE SCOPE');
let pairs=0,worst=0;
for (const [hz,duty,rate] of [[125,50,2000],[1000,50,10000],[250,20,10000],[1,33,100],
       [999,99,500],[20000,75,10000],[125,0,500],[125,100,2000]]) {
  cmd('PWM '+hz+' '+duty);cmd('CAPTURE '+rate,'OK PENDING');
  cmd('WAVE','ERR BUSY');cmd('CAPTURE 100','ERR BUSY');
  assert.equal(c.wave(),0);
  step(Math.ceil(128000/rate));
  assert.equal(read().scope,2);
  const buf=new Uint16Array(c.memory.buffer,c.wave(),256);
  const rows=wave();
  for(let i=0;i<rows.length;++i) {
    const [k,time,a,b,mvA,mvB]=rows[i];
    assert.equal(k,i);assert.equal(time,i*1e6/rate);
    assert.equal(a,buf[2*i]);assert.equal(b,buf[2*i+1]);
    assert.equal(mvA,Math.round(6600*a/4095));assert.equal(mvB,Math.round(6600*b/4095));
    worst=Math.max(worst,Math.abs(a-sampled(hz,duty,time+1,0)),Math.abs(b-sampled(hz,duty,time+8,1)));
    ++pairs;
  }
}
assert.ok(worst<=1);
cmd('PWM OFF');c.inputPair(0,1000,4500,0);step(220);
cmd('CAPTURE 2000','OK PENDING');step(70);
const dc=wave();
assert.ok(dc.every(([k,t,a,b,ma,mb])=>Math.abs(ma-1000)<=1&&Math.abs(mb-4500)<=1));
for(const fault of [1,2]) {
  c.inputPair(1,0,0,fault);cmd('CAPTURE 10000','OK PENDING');
  step(14);
  if(fault===2){assert.equal(read().scope,1);step(25);}
  assert.equal(read().scope,3);cmd('WAVE','ERR SCOPE');
}
c.inputPair(1,0,0,0);cmd('PWM 125 50');cmd('CAPTURE 2000','OK PENDING');step(65);
line('WAVE',false);assert.equal(read().exporting,1);
cmd('PWM OFF');assert.equal(read().pwmHz,0);assert.equal(read().exporting,0);
console.log('PASS LAB',pairs,'periodic ADC pairs vs independent RC reference. Worst error',worst,'LSB. DC, DMA faults, stop and retry');

start();step(4200);
assert.deepEqual(history(),[]);
cmd('STORE ON 1');step(132150);
assert.equal(read().totalRows,132);
assert.equal(read().latest,132);
assert.equal(read().every,1);
assert.equal(read().dirty,0);
const initial=history();
assert.equal(initial.length,132);
assert.equal(history(120)[0][0],'13');
const recent=new Int32Array(data.buffer,c.recent(),97);
assert.equal(recent[0],24);assert.equal(recent[1],109);
for(let i=0;i<132;i++) {
  const row=initial[i];
  assert.equal(row.length,20);assert.equal(+row[0],i+1);
  if(i)assert.equal(+row[4]-(+initial[i-1][4]),1000);
  assert.deepEqual(row.slice(12,15),['4980','121500','605']);
}
start(false);assert.equal(read().store,1);assert.equal(read().every,1);step(4200);
assert.deepEqual(history(),initial);
cmd('PWM 888 60');
line('HISTORY ALL',false);
assert.equal(c.recent(),0);assert.equal(read().exporting,1);
cmd('PWM OFF');assert.equal(read().exporting,0);assert.equal(read().pwmHz,0);
cmd('STORE OFF');step(2050);assert.equal(read().totalRows,132);
assert.deepEqual(history(),initial);
start(true);step(4200);assert.deepEqual(history(),[]);
assert.equal(read().store,0);
console.log('PASS LAB 132 records, three sectors, 24-row preview, full and recent exports, emergency stop and cold restart');
