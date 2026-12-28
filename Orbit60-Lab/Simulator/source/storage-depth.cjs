// Optional longer check of the single-page emulator's complete NOR volume.
// Only uses the inline WASM and virtual RAM. No network, files or peripherals.
'use strict';
const assert=require('node:assert/strict');
const {device}=require('./model.cjs');
const {c,line,start,read,rx}=device();
const step=ms=>c.elapse(ms,1);
const cmd=s=>assert.equal(line(s),'OK\r\n',s);
const sectors=4096, slots=63, capacity=sectors*slots;
function checkState(last,count) {
  const state=read();
  assert.deepEqual([state.nor,state.dropped,state.bad,state.latest,state.totalRows],[1,0,0,last,count]);
}
function verify(first,last) {
  const block=line('HISTORY ALL',false).split('\r\n');
  assert.equal(block.shift(),'seq,date,time,rtc,uptime_ms,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc,bus_mv,current_ua,power_mw,energy_uwh,a_mv,b_mv,pwm_hz,duty_pct');
  let seq=first, prev=0, ended=false;
  const accept=fields=>{
    for(const row of fields) {
      if (!row) continue;
      assert.ok(!ended);
      if (row.startsWith('END ')) {
        assert.equal(row,'END '+(last-first+1));
        ended=true;continue;
      }
      const cells=row.split(',');
      assert.equal(cells.length,20);
      assert.equal(+cells[0],seq++);
      if (prev) assert.equal(+cells[4]-prev,1000);
      prev=+cells[4];
      assert.equal(cells[12],'4980');
      assert.equal(cells[13],'121500');
      assert.equal(cells[14],'605');
    }
  };
  accept(block);
  for(let pass=0;read().exporting && pass<=capacity/256+1;pass++) {
    for(let n=0;n<256;n++)c.service();
    accept(rx().split('\r\n'));
  }
  assert.ok(ended);
  assert.equal(read().exporting,0);
  assert.equal(seq,last+1);
  console.log('PASS checked every live row, from',first,'through',last);
}
start();step(4200);cmd('STORE ON 1');
for (let n=0;n<8;n++) {
  step(capacity/8*1000+(n===0?200:0));
  const expected=capacity/8*(n+1);
  checkState(expected,expected);
  console.log('PASS virtual volume',expected,'of',capacity);
}
verify(1,capacity);
step(1000);
checkState(capacity+1,capacity-slots+1);
step(slots*1000);
const end=capacity+slots+1, first=2*slots+1;
checkState(end,end-first+1);
cmd('STORE OFF');step(2000);
// Persisting a setting deliberately waits at least 2.5 s after changes.
assert.ok(read().dirty);step(1600);assert.equal(read().dirty,0);
start(false);step(14500);
checkState(end,end-first+1);
assert.equal(read().store,0);
verify(first,end);
console.log('PASS 16 MiB, sector wrap, simulated restart and history stream');
