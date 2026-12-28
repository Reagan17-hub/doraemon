// Verify a complete offline delivery or build a candidate in source/build.
// Pure Node.js for verification. No downloads or in-place release replacement.
'use strict';
const fs=require('node:fs'), path=require('node:path'), cp=require('node:child_process');
const crypto=require('node:crypto'), assert=require('node:assert/strict');
const src=__dirname;
const p=(...names)=>path.resolve(src,...names);
const fw=fs.existsSync(p('../../Firmware/include/lab.h'))?p('../../Firmware'):p('../../fw');
const read=f=>fs.readFileSync(p(f),'utf8').trimEnd();
const hash=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const js=['runtime.js','render.js','face.js','view.js','trend.js','wire.js','control.js','lab.js','tools.js'];
const css=['style.css','pro.css','lab.css'];
const modules=['logic','calendar','ring','display','sensors','infrared','journal','console','outputs','lab','archive'];
const files=['pro.tpl',...js,...css,'simboard.c','labboard.inc','capture.inc','orbit.cjs',
  'test-model.cjs','test-lab.cjs','storage-depth.cjs','model.cjs','frames.cjs','wire.cjs','README.md'];
const firmware=[...modules.map(name=>'src/'+name+'.c'),
  ...['board','pro','orbit','lab','outputs','devices'].map(name=>'include/'+name+'.h')];
function decode(page) {
  const get=id=>page.match(new RegExp('id="'+id+'">([^<]+)<'))[1];
  return {config:JSON.parse(get('boardConfig')),bytes:Buffer.from(get('firmware'),'base64')};
}
function compose(config,bytes) {
  const mod=new WebAssembly.Module(bytes);
  assert.equal(WebAssembly.Module.imports(mod).length,0,'External WASM dependency');
  if (config.src) assert.match(config.src,/^data:image\/(png|jpeg|webp);base64,[a-z0-9+/=]+$/i);
  const html=read('pro.tpl')
    .replace('/*CSS*/',()=>css.map(read).join('\n\n'))
    .replace('/*BOARD*/',()=>JSON.stringify(config).replaceAll('<','\\u003c'))
    .replace('/*PROWASM*/',()=>bytes.toString('base64'))
    .replace('/*JS*/',()=>js.map(read).join('\n\n'))+'\n';
  assert(!/\b(?:src|href)=['"](?:https?:|\/\/)/i.test(html),'Unexpected remote resource');
  return html;
}
function summary(config,bytes,page) {
  const hashes=(root,names)=>Object.fromEntries(names.map(f=>[f,hash(fs.readFileSync(path.join(root,f)))]));
  return {
    product:'ORBIT / 60 LAB Rev.C',simulatedOnly:true,compiler:'Zig 0.14.1',
    modules,wasmBytes:bytes.length,wasmSha256:hash(bytes),htmlSha256:hash(page),
    boardSha256:config.src?hash(Buffer.from(config.src.split(',')[1],'base64')):null,
    source:hashes(src,files),firmware:hashes(fw,firmware)
  };
}
function compile(build) {
  fs.mkdirSync(build,{recursive:true});
  const env={...process.env,TEMP:build,TMP:build,TMPDIR:build,ZIG_GLOBAL_CACHE_DIR:path.join(build,'global-cache'),ZIG_LOCAL_CACHE_DIR:path.join(build,'local-cache')};
  const zig=process.env.ZIG||'zig';
  const ver=cp.execFileSync(zig,['version'],{env,encoding:'utf8'}).trim();
  const file=path.join(build,'orbit-lab.wasm');
  cp.execFileSync(zig,['cc','-target','wasm32-freestanding','-std=c11','-Oz','-Wall','-Wextra','-Werror',
    '-ffreestanding','-fno-builtin','-nostdlib','-Wl,--no-entry','-Wl,--strip-all','-I',path.join(fw,'include'),
    ...modules.map(n=>path.join(fw,'src',n+'.c')),p('simboard.c'),'-o',file],{env,cwd:src,stdio:'inherit'});
  const bytes=fs.readFileSync(file);
  console.log('Zig',ver,'WASM',bytes.length,'bytes',hash(bytes));
  return bytes;
}
function cli() {
  process.chdir(src);
  const action=process.argv[2]||'check';
  assert(['check','rebuild'].includes(action),'node orbit.cjs check | node orbit.cjs rebuild');
  const page=fs.readFileSync('../index.html','utf8');
  const reference=JSON.parse(read('verification.json'));
  const {config,bytes}=decode(page);
  if (action==='check') {
    assert.deepEqual(summary(config,bytes,page),reference,'Release content changed');
    assert.equal(hash(compose(config,bytes)),hash(page),'Template reassembly mismatch');
    console.log('PASS source, firmware, HTML, image and WASM digests. Page assembled byte-for-byte.');
  } else {
    const build=p('build');
    const candidate=compile(build);
    const html=compose(config,candidate);
    fs.writeFileSync(path.join(build,'index.html'),html);
    console.log('HTML',hash(html)===reference.htmlSha256?'byte-identical to release':'differs from release');
  }
  for(const test of ['./test-model.cjs','./test-lab.cjs','./frames.cjs','./wire.cjs'])require(test);
  console.log('PASS',action,'offline firmware checks');
}
module.exports={compile,compose,summary,decode};
if(require.main===module) cli();
