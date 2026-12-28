// Exercise the same SHT40 and BMP581 decoding paths used in the MCU firmware.
const assert=require('assert/strict');
const {device}=require('./model.cjs');
const {c,fields,data,line,start,read,leds}=device();
let n=0;
const eq=(a,b,title='')=>{n++;assert.deepEqual(a,b,title+' '+JSON.stringify(a)+' vs '+JSON.stringify(b));};
start();
const raw=data.subarray(c.payload(),c.payload()+9);
const vec=new Int32Array(c.memory.buffer,c.values(),fields.length);
const idx=Object.fromEntries(fields.map((f,i)=>[f,i]));
eq(raw.toString('hex'),'640f796e971700f262');
const low=30000*64,high=125000*64;
for(let x=0;x<2**24;x++){
  raw[6]=x;raw[7]=x>>8;raw[8]=x>>16;c.decode(2);c.values();
  const valid=Number(x>=low&&x<=high);
  if (vec[idx.bmp]!==valid || (valid&&vec[idx.press]!==Math.round(x/64))) throw Error('invalid BMP581 '+x);
}
console.log('PASS',2**24,'Q18.6 pressure words including fractional and out-of-range samples');
for(let i=0;i<=16500;i++){
  const t=i-4000,r=i%10001,p=i*5+30000;
  c.air(t,r,p,3);c.values();
  if (!vec[idx.sht]||!vec[idx.bmp]||vec[idx.temp]!==t||vec[idx.hum]!==r||vec[idx.press]!==p||raw.readUIntLE(6,3)!==p*64)
      throw Error('round-trip at temperature='+t+' RH='+r+' pressure='+p);
}
for(let bit=0;bit<48;bit++){
  c.air(-553,7766,95000,3);
  raw[Math.floor(bit/8)]^=1<<(bit%8);c.decode(3);eq(read().sht,0,'CRC bit '+bit);eq(read().bmp,1);
}
for(let f=0;f<=15;f++){
  c.air(2340,4800,101320,f);
  eq(read().sht,+((f&5)===1));eq(read().bmp,+((f&10)===2));
}
eq(line('STATUS').includes('TEMP_C=- RH_PCT=- PA=-'),true);
eq(line('INTERVAL 1').trim(),'OK');
c.elapse(120080,1);eq(read().count,0);
c.air(12500,10000,125000,11);c.elapse(100,1);
eq(read().count,1);
eq(line('CSV').includes(',125.00,100.00,,0,966,259,'),true);
c.air(-4000,0,125000,3);c.elapse(60080,1);
eq(line('CSV').includes(',-40.00,0.00,125000,0,966,259,'),true);
start(false);eq(read().count,2);eq(line('CSV').includes(',-40.00,0.00,125000,0,966,259,'),true);
eq(line('VIEW PRESS').trim(),'OK');
for (const [pa,lamp] of [[30000,38],[95000,38],[100000,0],[105000,22],[125000,22]]) {
  c.air(2500,5300,pa,3);c.elapse(120,1);
  const colors=leds().subarray(lamp*3,lamp*3+3);
  eq(colors[0]>0&&colors[2]>0,true,'pressure marker at '+lamp);
}
console.log('PASS all 16,501 temperature and 10,001 RH settings, plus',n,'payload, CRC, storage and lamp checks');
