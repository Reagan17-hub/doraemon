const assert=require('assert/strict');
const {device}=require('./model.cjs');
const {c,data,read,line,start,leds}=device();
let n=0;
const eq=(a,b,k='')=>{n++;assert.deepEqual(a,b,k+' '+JSON.stringify(a)+' vs '+JSON.stringify(b));};
start();
eq(line('INTERVAL 1').trim(),'OK');
c.elapse(60080,1);
eq(line('START').trim(),'OK');
const state=read(),pins=Buffer.from(leds()),csv=line('CSV');
const sample=(mask,fault)=>{
 const ptr=c.capture(mask,fault);
 const count=data[ptr];
 eq(count>=3&&count<=63,true);
 eq(data[ptr+2],0);
 const events=[];
 for(let i=0;i<count;i++){
   const p=ptr+16*(1+i);
   const [at,addr,nw,nr,ok,valid]=data.subarray(p,p+6);
   const w=data.subarray(p+6,p+6+nw).toString('hex');
   const r=ok?data.subarray(p+8,p+8+nr).toString('hex'):'fail';
   if(i)eq(at>events[i-1].at,true,'one transaction per ms');
   events.push({at,addr,nw,nr,ok,valid,w,r});
 }
 return {events,seen:data[ptr+1]};
};
const {events,seen}=sample(7,0);
eq(seen,7);
const readings=events.map(e=>[e.at,e.addr,e.w,e.r]);
eq(readings,[
 [20,0x44,'fd',''],[21,0x46,'01','50'],[22,0x46,'28','03'],[23,0x46,'7eb6',''],
 [24,0x18,'0f','33'],[25,0x18,'2388',''],[26,0x18,'2057',''],[28,0x46,'27','1003'],[29,0x46,'37f0',''],
 [32,0x44,'','640f796e9717'],[34,0x46,'1501',''],[35,0x46,'14','3501'],[36,0x46,'3658',''],
 [37,0x46,'37f2',''],[53,0x46,'27','0103'],[54,0x46,'20','00f262'],
 [106,0x18,'a7','080000603c3010'],[116,0x18,'a7','080000603c3010'],[126,0x18,'a7','080000603c3010']
]);
for(let mask=0;mask<8;mask++)for(let fault=0;fault<5;fault++){
 const {events,seen}=sample(mask,fault);
 eq(seen,mask&(fault>1?5:7),'devices '+mask+', case '+fault);
 const bar=events.filter(e=>e.addr===0x46);
 eq(bar.some(e=>e.nw===2&&e.w.startsWith('14')),false,'INT_CONFIG must never be written');
 if(mask&2){
   if(!fault)eq(bar.at(-1).at,54);
   if(fault===1)eq(bar.at(-1).at,63);
   if(fault===2){eq(bar.at(-1).at,74);eq(bar.at(-1).r,'0003');}
   if(fault===3){eq(bar.length,1);eq(bar[0].r,'51');}
   if(fault===4)eq(bar.at(-1).r,'3d01');
 }
}
eq(read(),state,'probe must not disturb running timer');
eq(leds(),pins,'latched LEDs');
eq(line('CSV'),csv,'log bytes');
c.air(2250,6880,92000,15);
eq(sample(7,0).seen,4);
console.log('PASS',n,'isolated sensor trace checks, normal startup and 40 address/fault combinations');
