const fs=require('fs');
const assert=require('assert/strict');
const page=fs.readFileSync(require('path').resolve(__dirname,process.argv[2]==='rebuild'?'build/index.html':'../index.html'),'utf8');
const binary=Buffer.from(page.match(/id="firmware">([^<]+)</)[1],'base64');
assert(binary.includes(Buffer.from('BMP581'))&&!binary.includes(Buffer.from('BMP280')),'Wrong barometer in embedded display');
assert(page.includes('BMP581 · 气压')&&!page.includes('BMP280 · 气压'),'Wrong barometer in UI');
if(process.argv[2]==='rebuild')assert(binary.equals(fs.readFileSync('build/orbit-lab.wasm')));
const mod=new WebAssembly.Module(binary);
assert.equal(WebAssembly.Module.imports(mod).length,0);
function device(){
  const c=new WebAssembly.Instance(mod).exports;
  const data=Buffer.from(c.memory.buffer);
  const fields=data.subarray(c.fields(),data.indexOf(0,c.fields())).toString().trim().split(' ');
  const read=()=> {
    const state=new Int32Array(c.memory.buffer,c.values(),fields.length);
    return Object.fromEntries(fields.map((k,i)=>[k,state[i]]));
  };
  const rx=()=>data.subarray(c.readPtr(),c.readPtr()+c.readSize()).toString();
  const line=(s,flush=true)=>{
    for(const byte of Buffer.from(s+'\n'))c.writeByte(byte);
    c.service();
    let output=rx();
    if (flush){
      for(let n=0;n<260000&&read().exporting;n++){ c.service(); if (n%256===255) output+=rx(); }
      output+=rx();
    }
    return output;
  };
  const start=(blank=true,rtc=2,wall=36480+37)=>{
    c.reset(+blank,0);c.rtc(2026,12,27,wall,0,rtc);
    c.light(3112);c.air(2340,4800,101320,3);c.pose(0,966,259,1);
    c.service();c.elapse(650,1);
    assert.equal(read().memory,1);
  };
  const leds=()=>data.subarray(c.leds(),c.leds()+180);
  return {c,data,fields,read,rx,line,start,leds};
}
module.exports={device,binary};
