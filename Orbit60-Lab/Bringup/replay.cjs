// Read-only replay of the delivered WebAssembly. No serial or hardware calls.
'use strict';
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const at=(...parts)=>path.resolve(__dirname,...parts);
const web=fs.existsSync(at('../Simulator/source/model.cjs'))?'Simulator':'simulator';
const {device,binary}=require(at('..',web,'source','model.cjs'));
const sha=b=>createHash('sha256').update(b).digest('hex');
const wasm=sha(binary);
assert.equal(wasm,'6df9ab94f6a08831e89c4dd824da0af6750ec60bab70903363b1418d3500a9bd');

function session(label) {
  const {c,line,start,read}=device();
  start(true);
  const advance=ms=>c.elapse(ms,1);
  const entries=['# ORBIT-SIMULATED Rev.C '+label,'# ORBIT-SIMULATED WASM '+wasm];
  const ask=(request,reply)=>{
    const raw=line(request);
    if(reply)assert.equal(raw,reply+'\r\n');
    entries.push('› '+request,raw.trimEnd());
    return raw;
  };
  const text=()=>entries.join('\r\n')+'\r\n';
  const csv=raw=>raw.replace(/END [0-9]+\r\n$/,'');
  return {c,read,advance,ask,text,csv};
}

function healthy(){
  const {c,advance,ask,text,csv}=session('reference');
  advance(4700);
  ask('INTERVAL 1','OK');
  advance(180200);
  for(const page of 'CLOCK TIMER AIR LEVEL LOG DISPLAY POWER SCOPE STORE'.split(' ')) {
    ask('PAGE '+page,'OK');advance(120);ask('STATUS');
  }
  c.ir(0x00ff45ba);
  ask('IR');
  ask('STORE ON 1','OK');
  for(let n=0;n<12;n++) {
    c.supply(4980-n*2,121500+n*12500,0);
    advance(1000);
  }
  advance(210);
  ask('STORE OFF','OK');
  ask('PWM 125 50','OK');advance(404);
  ask('CAPTURE 2000','OK PENDING');advance(200);
  ask('LAB');
  const wave=csv(ask('WAVE'));
  ask('PWM OFF','OK');advance(120);
  const history=csv(ask('HISTORY 120'));
  const env=csv(ask('CSV 12'));
  advance(31500);
  ask('STATUS');ask('LAB');
  return {'reference.txt':text(),'synthetic-wave.csv':wave,
          'synthetic-environment.csv':env,'synthetic-history.csv':history};
}

function faults() {
  const {c,advance,ask,text}=session('fault injection. ADC ranks exchanged in simulated memory before WAVE.');
  advance(4800);
  ask('STORE ON 1','OK');
  c.air(2200,6000,100000,7);  // bad SHT CRC
  c.pose(0,0,0,0);           // no LIS3DH response
  c.supply(4980,121500,1);    // missing INA226 ACK
  c.rtc(2026,12,27,38100,0,0);
  advance(3800);ask('STATUS');ask('LAB');
  c.supply(4980,121500,2);    // saturation
  advance(1800);ask('LAB');
  c.inputPair(1,0,0,1);      // DMA failure
  ask('CAPTURE 2000','OK PENDING');advance(120);ask('LAB');ask('WAVE','ERR SCOPE');
  c.supply(4980,-25000,0);
  c.inputPair(1,0,0,0);
  advance(1450);
  ask('PWM 125 50','OK');
  advance(407);
  ask('CAPTURE 2000','OK PENDING');
  advance(120);
  // Isolated fault injection only. The 7 us sampling skew is preserved from
  // the original burst. C still validates, formats and terminates the stream.
  assert.ok(c.wave());
  const raw=new Uint16Array(c.memory.buffer,c.wave(),256);
  for(let i=0;i<256;i+=2)[raw[i],raw[i+1]]=[raw[i+1],raw[i]];
  ask('LAB');ask('WAVE');ask('PWM OFF','OK');advance(145);
  ask('STORE OFF','OK');advance(260);
  ask('HISTORY 120');ask('STATUS');ask('LAB');
  return {'faults.txt':text()};
}

function folded(){
  const {advance,ask,text}=session('alias. 9750 Hz at 10000 pairs/s.');
  advance(4800);
  ask('PWM 9750 50','OK');advance(140);
  ask('CAPTURE 10000','OK PENDING');advance(125);
  ask('LAB');ask('WAVE');ask('PWM OFF','OK');advance(200);ask('LAB');
  return {'alias.txt':text()};
}

function examples() {return {...healthy(),...faults(),...folded()};}
module.exports={examples};
if (require.main===module) {
  for(const [name,body] of Object.entries(examples())) {
    const saved=fs.readFileSync(at('samples',name));
    assert.ok(saved.equals(Buffer.from(body)),name+' does not match the fresh firmware replay');
    console.log('Reproduced',name,sha(saved));
  }
}
