'use strict';
/* Local only. Powered by the included ARM image, host transcript and a mock serial transport.
   No real Web Serial implementation is ever exposed to the tested page. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {pathToFileURL}=require('node:url');
const {chromium}=require('playwright-core');
const {Model,symbols,factory}=require('./browser-model.cjs');
const digest=x=>require('node:crypto').createHash('sha256').update(x).digest('hex');
const release=file=>fs.readFileSync(path.join(process.env.ORBIT_RELEASE,file));
const page=process.env.ORBIT_PAGE;
const url=pathToFileURL(page).href;
const snapshot=release('serial.txt').toString('ascii').trimEnd().replace(/\r/g,'').split(/^> /m).slice(1).map(section=>{
  const [cmd,...reply]=section.trimEnd().split('\n');return {cmd,reply};
});
const transcript=(cmd,idx=0)=>snapshot.filter(x=>x.cmd===cmd)[idx].reply;
const table=transcript('HISTORY 3');
const scope=transcript('WAVE',1);
const waveCSV=scope.slice(0,-1).join('\r\n')+'\r\n';
const logCSV=table.slice(0,-1).join('\r\n')+'\r\n';
const allTests={console:digest(fs.readFileSync(page)),firmware:digest(release('orbit-lab.bin')),
  transcript:digest(release('serial.txt')),externalRequests:0,hardware:false};
const WIDTHS=[1920,1440,1320,1280,1180,1070,1024,981,960,940,900,880,840,812,768,720,680,640,620,560,520,480,430,412,393,390,360,342,320];
const errors=[];
const fault=message=>{errors.push(message);console.error(message)};
function serial(){
  const bus=new EventTarget();
  window.qa={selected:0,commands:[],opened:0,closed:0,fragments:0,shock:'',buffered:''};
  const q=window.qa;
  bus.requestPort=async()=>{
     q.selected++;
     let rx;
     const port={
        async open(options){
           q.options=options;q.opened++;
           port.readable=new ReadableStream({start(c){rx=c}});
           q.unplug=()=>rx.close();
           port.writable=new WritableStream({async write(bytes){
             const data=new TextDecoder().decode(bytes);q.commands.push(data);
             let response=await window.__uart(data,q.shock);
             const packed=new TextEncoder().encode(response);
             let i=0,offset=0,sizes=[1,2,5,103,8,3,2,29,7,127,1,13,4];
             while(offset<packed.length){
                const end=offset+sizes[i++%sizes.length];
                rx.enqueue(packed.slice(offset,end));q.fragments++;offset=end;
             }
           }});
        },
        async close(){q.closed++;q.released=!port.readable.locked&&!port.writable.locked}
     };
     return port;
  };
  Object.defineProperty(navigator,'serial',{value:bus,configurable:true});
}
function layout(){
  const issues=[];
  if(document.documentElement.scrollWidth>innerWidth+1)issues.push('viewport '+document.documentElement.scrollWidth);
  for(const e of document.querySelectorAll('.navRow,.labTop,.lxFields,.lxCap,.lxBtns,.lxCircuit,.lxInfo,.traceRead,.instrument,.traceStats,.traceFoot,.powerMetrics,.lxActionRow,.historyReads,.flashCore,.lxTable td button,.lxAlert,.lxRisk,.lxPanel,.lxModal[open],.lxModal[open] .dialogBody')){
      if(e.clientWidth&&e.scrollWidth>e.clientWidth+2)issues.push((e.id||e.className)+' '+e.scrollWidth+'/'+e.clientWidth);
  }
  return issues;
}
async function setup(browser,bridge){
   const p=await browser.newPage({viewport:{width:1440,height:935},acceptDownloads:true});
   p.setDefaultTimeout(8100);
   p.on('pageerror',err=>fault(err.stack));
   p.on('console',m=>{if(m.type()==='error')fault(m.text())});
   p.on('request',r=>{if(!/^(?:file|data|blob):/.test(r.url())){allTests.externalRequests++;fault('Network '+r.url())}});
   await p.addInitScript(serial);await p.exposeFunction('__uart',bridge);
   await p.goto(url);
   const at=id=>p.locator('#lx-'+id);
   const click=id=>at(id).click();
   const val=id=>at(id).textContent();
   const changed=name=>p.evaluate(s=>{qa.shock=s},name);
   const commands=()=>p.evaluate(()=>qa.commands.map(q=>q.trim()));
   const state=name=>p.waitForFunction(k=>document.getElementById('state').dataset.phase===k,name);
   const ready=async()=>{await p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));await p.waitForFunction(()=>document.getElementById('state').dataset.phase==='ready'&&!document.getElementById('connect').disabled)};
   const waitLog=()=>p.waitForFunction(()=>!document.getElementById('lx-fileOpen').disabled);
   const sized=async(w,h=846)=>{await p.setViewportSize({width:w,height:h});await p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))};
   const check=async(label)=>assert.deepEqual(await p.evaluate(layout),[],label);
   const save=name=>require('./snap.cjs')(p,{path:path.join(__dirname,name+'.png'),fullPage:true});
   const load=async(data,name='example.csv')=>{
      await at('file').setInputFiles(typeof data==='object'&&data.path?data.path:{buffer:Buffer.from(data),name,mimeType:'text/csv'});
      await waitLog();
   };
   const download=async id=>{
      const d=p.waitForEvent('download');await click(id);
      const file=await d;return {name:file.suggestedFilename(),data:fs.readFileSync(await file.path(),'ascii')};
   };
   const authorize=async()=>{
      assert(await at('confirmDialog').isVisible());
      assert(await at('okay').isDisabled());
      await at('agree').check();await click('okay');await ready();
   };
   return {p,at,click,val,changed,commands,state,ready,waitLog,sized,check,save,load,download,authorize};
}
async function demo(browser){
   const {p,at,click,val,commands,sized,check,save,load,download}=await setup(browser,()=>{throw Error('No writes in demo')});
   try{
      assert.equal(await val('badge'),'合成输入');assert.equal(await val('hCount'),'720');
      assert.match(await val('hNote'),/缺测 9 条/);
      await save('lab-scope');
      for(const w of WIDTHS){await sized(w);await check('demo scope '+w)}
      await sized(390);await save('lab-mobile');
      await click('guide');await check('guide');await p.keyboard.press('Escape');
      await sized(1280);await at('trace').press('Home');await click('pin');await at('trace').press('ArrowRight');
      assert.match(await val('delta'),/Δt 100 μs/);await click('pin');
      await click('a');assert.equal(await at('a').getAttribute('aria-pressed'),'false');
      await click('b');assert.equal(await at('b').getAttribute('aria-pressed'),'true');
      await click('a');await click('b');assert.equal(await at('b').getAttribute('aria-pressed'),'false');
      await click('b');
      const first=await download('waveSave');
      assert.match(first.name,/wave-synthetic-128-/);assert.equal(first.data.trim().split('\r\n').length,129);
      for(const [hz,d] of [[0,50],[20001,50],[1.1,0],[3,-1],[4,101],[3,5.6]]){
         await at('hz').fill(String(hz));await at('duty').fill(String(d));await click('apply');
         assert.equal(await at('alert').getAttribute('data-severity'),'error');
      }
      await at('hz').fill('125');await at('duty').fill('41');await click('apply');
      assert.match(await val('pwmState'),/125 Hz · 41%/);
      for(const rate of [100,500,2000,10000]){
         await p.click('[data-rate="'+rate+'"]');await click('capture');
         const points=(await download('waveSave')).data.trim().split('\r\n').slice(1);
         assert.equal(points.length,128);
         for(let i=0;i<points.length;i++){
            const [idx,t,a,b,u,v]=points[i].split(',').map(Number);
            assert.deepEqual([idx,t,u,v],[i,i*1e6/rate,Math.round(a*6600/4095),Math.round(b*6600/4095)]);
         }
      }
      await click('off');assert.equal(await val('av'),'0.000');assert.equal(await val('bv'),'0.000');
      await click('resetEnergy');assert.equal(await val('energy'),'0.000');
      await click('energyHistory');await sized(1440);await save('lab-history');
      for(const w of WIDTHS){await sized(w);await check('demo history '+w)}
      await sized(390);await save('lab-history-mobile');await sized(1160);
      await at('trend').press('Home');await click('locate');assert.equal(await at('page').inputValue(),'1');
      await click('next');assert.equal(await at('page').inputValue(),'2');
      await click('back');await p.click('[data-cols="all"]');assert.equal(await p.locator('#lx-headRow th').count(),20);
      await click('download');assert.equal(await val('hCount'),'120');
      let result=await download('save');assert.match(result.name,/history-synthetic-120-/);
      await load(result.data,result.name);assert.equal((await download('save')).data,result.data);
      await load('\ufeff'+waveCSV,'host.csv');assert.equal((await download('waveSave')).data,waveCSV);assert.match(await val('waveOrigin'),/host\.csv/);
      await load(logCSV,'host.csv');assert.equal((await download('save')).data,logCSV);
      assert.equal(await val('hValue'),'-50');await at('field').selectOption('5');assert.equal(await val('hValue'),'—');
      await at('field').selectOption('13');assert.equal(await val('hMin'),'-10.000');
      await at('field').selectOption('14');
      const bad=[
         '', 'xyz', 'seq,date,time,rtc,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc\r\n',
         logCSV+'END 2\r\n',logCSV+'END 3\r\nEND 3\r\n',logCSV.replace('2028-02-29','2027-02-29'),
         logCSV.replace('25.00',''),logCSV.replace('25.00','1.234'),logCSV.replace('56.50','110.00'),
         logCSV.replace('100653','123'),logCSV.replace('3400','4096'),logCSV.replace('121500','-819201'),
         logCSV.replace('4980','-1'),logCSV.replace('125,50','0,50'),logCSV.replace('125,50','125,101'),
         logCSV.replace('2490','7000'),logCSV.replace('\r\n2,','\r\n1,'),logCSV.replace('25.00','=7+1'),logCSV.replace('OK','<script>'),
         logCSV.replace('5220','-900'),logCSV.replace('4980',''),logCSV.replace('10:10','24:60'),logCSV.replace('25.00','9'.repeat(400)),
         waveCSV.replace('\r\n1,','\r\n9,'),waveCSV.replace('\r\n1,500,','\r\n1,501,'),waveCSV.replace('\r\n0,0,','\r\n0,9,'),
         waveCSV.replace('\r\n0,0,','\r\n0,0,9000,'),waveCSV.trim().split('\r\n').slice(0,-1).join('\r\n'),
         waveCSV.replace(/^0,0,(\d+),(\d+),(\d+),/m,'0,0,$1,$2,9999,'),waveCSV+'END 127\r\n',
         Buffer.concat([Buffer.from(logCSV),Buffer.from([255,255])])
      ];
      for(const [i,txt] of bad.entries()){
         await load(txt);
         assert.equal(await at('alert').getAttribute('data-severity'),'error','invalid input '+i+' accepted');
         assert.equal(await val('hCount'),'3');
      }
      await load(logCSV.replace('\r\n1,','\r\n4294967295,').replace('\r\n2,','\r\n0,').replace('\r\n3,','\r\n1,'));
      assert.match(await val('hNote'),/中断 0/);
      const previous=await download('save');
      assert.match(previous.data,/4294967295,/);
      assert.equal(await p.evaluate(()=>qa.selected),0);assert.deepEqual(await commands(),[]);
      allTests.synthetic={widths:WIDTHS,malformed:bad.length,serialRequests:0,waveRoundtrip:true,historyRoundtrip:true,rollover:true};
      console.log('PASS local demo, host transcript and CSV validation');
   }finally{await p.close()}
}

(async()=>{
 const browser=await chromium.launch({executablePath:process.env.ORBIT_BROWSER,headless:true,args:['--no-first-run','--disable-background-networking','--disable-extensions']});
 const mode=process.argv[2]||'all';
 try{
    allTests.browser=browser.version();
    if(['demo','all'].includes(mode))await demo(browser);
    if(['real','all'].includes(mode))await real(browser);
    if(['files','all'].includes(mode))await files(browser);
    if(['faults','all'].includes(mode))await faults(browser);
    assert.deepEqual(errors,[]);
    if(mode==='all')fs.writeFileSync(path.join(__dirname,'lab-report.json'),JSON.stringify(allTests,null,2));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});

async function real(browser){
  const uc=await factory();
  const m=new Model(uc,release('orbit-lab.bin'),symbols(release('orbit-lab.elf')),'lab',62);
  m.aux.ee=Buffer.from(fs.readFileSync(path.join(__dirname,'memory.bin')));
  for(let t=0;t<4220;t++)m.step(0);
  const traces=[],pending=[],archives=[],waves=[];
  let polls=0,failure=false,halt='';
  function request(data){
     assert.match(data,/^[A-Z0-9 :-]{1,79}\r\n$/);
     const cmd=data.trim();traces.push(cmd);
     if(cmd==='LAB'&&m.lab.active&&polls++>0){
        for(let i=0;i<1400&&m.lab.active;i++)m.step(0);
     }
     if(cmd.startsWith('CAPTURE ')){m.lab.fail=failure?'te':'';polls=0}
     let text=m.command(cmd);
     if(halt&&cmd.startsWith(halt)){
         assert.ok(!text.includes('END ')&&!text.includes('ERR '),'expected incomplete export');
         return text;
     }
     if(cmd==='WAVE'||cmd.startsWith('HISTORY ')){
         for(let k=0;k<400&&!text.includes('ERR ')&&!text.includes('END ');k++){
             m.step(0);if(k%2===0)text+=m.drain();
         }
         if(!text.includes('ERR ')){
             assert.match(text,/\r\nEND \d+\r\n$/);
             (cmd==='WAVE'?waves:archives).push(text.replace(/END \d+\r\n$/,''));
         }
     }
     if(cmd.startsWith('CAPTURE '))pending.push(text.trim());
     assert.ok(text.endsWith('\r\n'));
     console.log('ARM '+cmd+'  '+text.trim().slice(0,76));
     return text;
  }
  const {p,at,click,val,commands,state,ready,sized,check,save,download,authorize}=await setup(browser,request);
  try{
     assert.deepEqual(await commands(),[]);
     await click('real');await state('ready');
     assert.deepEqual(traces,['STATUS']);assert(await at('apply').isDisabled());
     assert(await at('store').isDisabled());assert(await at('waveSave').isDisabled());
     assert.equal(await val('av'),'—');assert.equal(await val('current'),'—');
     assert.equal(await val('hCount'),'0');
     await click('refresh');await ready();
     assert.deepEqual(traces,['STATUS','LAB']);
     assert.equal(await val('vbus'),'4.980');assert.equal(await val('current'),'121.500');
     assert.equal(await val('mw'),'605');assert.equal(await val('pwmState'),'已关闭');
     await at('hz').fill('125');await at('duty').fill('50');
     await click('apply');await check('PWM dialog');
     await click('abort');assert.deepEqual(traces,['STATUS','LAB']);
     await click('apply');await authorize();assert.deepEqual(traces.slice(-2),['PWM 125 50','LAB']);
     assert.equal(m.get(0x40000400),129);assert.equal(m.get(0x40000420),4096);
     assert(await at('outputBar').isVisible());assert.match(await val('pwmState'),/125 Hz/);
     p.once('dialog',d=>d.dismiss());await p.click('#connect');await state('ready');
     assert(await at('outputBar').isVisible());
     for(const rate of [100,500,10000,2000]){
         await p.click('[data-rate="'+rate+'"]');await click('capture');await ready();
         assert.equal(traces.at(-1),'WAVE',await val('alertText'));
         assert.equal(waves.at(-1).trim().split('\r\n').length,129);
         const wave=await download('waveSave');
         assert.equal(wave.data,waves.at(-1));assert.match(wave.name,/device-128/);
         const q=wave.data.trim().split('\r\n')[128].split(',').map(Number);
         assert.deepEqual(q,[127,127e6/rate,2921,158,Math.round(2921*6600/4095),Math.round(158*6600/4095)]);
         assert.match(await val('alertText'),/断电/);
     }
     await click('last');await ready();assert.equal(waves.length,5);
     failure=true;await click('capture');await ready();failure=false;
     assert.match(await val('alertText'),/未完成/);assert.equal((await download('waveSave')).data,waves.at(-1));
     assert(await at('last').isDisabled());assert.equal(m.get(0x40000800),0);
     for(const w of WIDTHS){await sized(w);await check('device scope '+w)}
     await sized(390);await save('device-mobile');await sized(1440);await save('device-lab');
     await click('navHistory');assert(await at('riskOff').isVisible());
     await click('riskOff');await ready();assert.equal(m.get(0x40000400),0);assert.equal(await val('pwmState'),'已关闭');
     assert(!(await at('outputBar').isVisible()));
     await at('period').fill('0');await click('store');assert.match(await val('alertText'),/间隔/);
     await at('period').fill('1');await click('store');await authorize();assert.deepEqual(traces.slice(-2),['STORE ON 1','LAB']);
     assert.match(await val('flashStatus'),/每 1 秒/);
     for(let j=0;j<3;j++)m.jump(1000,100);
     await click('refresh');await ready();assert.match(await val('fill'),/^3 \/ 258,048/);
     await at('length').selectOption('custom');await at('number').fill('3');
     for(const w of WIDTHS){await sized(w);await check('device history '+w)}
     await sized(1440);await click('download');await ready();
     assert.equal(traces.at(-1),'HISTORY 3');assert.equal(await val('hCount'),'3');
     const log=await download('save');assert.equal(log.data,archives.at(-1));assert.match(log.name,/history-device-3/);
     await save('device-history');
     await at('length').selectOption('ALL');await click('download');
     assert(await at('confirmDialog').isVisible());await click('okay');await ready();
     assert.equal(traces.at(-1),'HISTORY ALL');assert.equal((await download('save')).data,log.data);
     await click('stopStore');await ready();assert.match(await val('flashStatus'),/记录已关/);
     await click('navScope');
     await p.click('[data-rate="10000"]');await click('capture');await ready();
     for(const which of ['HISTORY','WAVE','CSV']){
        await click('navScope');await click('apply');await authorize();assert.equal(m.get(0x40000400),129);
        halt=which;
        if(which==='HISTORY'){
           await click('navHistory');await click('download');await click('okay');
        }else if(which==='WAVE')await click('last');
        else{await click('navEnv');await p.click('#read')}
        await p.waitForFunction(()=>document.querySelector('#lx-riskOff')?.textContent.includes('中止'));
        await click('riskOff');await ready();halt='';
        assert.deepEqual(traces.slice(-2),['PWM OFF','LAB']);
        assert.equal(m.get(0x40000400),0);assert.equal(await val('pwmState'),'已关闭');
        assert.equal(await val('hCount'),'3');assert.equal(await p.locator('#source').textContent(),'内置示例');
        await click('navScope');assert.equal((await download('waveSave')).data,waves.at(-1));
     }
     await click('navScope');await click('resetEnergy');await authorize();assert.deepEqual(traces.slice(-2),['ENERGY RESET','LAB']);
     await click('controls');
     for(const page of ['SCOPE','POWER','STORE']){
       const item=p.locator('[data-cmd="PAGE '+page+'"]');
       await item.click();await ready();
       assert.deepEqual(traces.slice(-2),['PAGE '+page,'STATUS']);
       assert.equal(await item.getAttribute('aria-pressed'),'true');
     }
     await p.keyboard.press('Escape');
     await p.click('#connect');await state('off');assert.match(await val('waveOrigin'),/已断开/);
     assert.equal((await download('waveSave')).data,waves.at(-1));assert((await p.evaluate(()=>qa.released)));
     assert.equal(await p.evaluate(()=>qa.selected),1);
     allTests.arm={commands:traces,waveformRates:[100,500,10000,2000],dmaFailurePreserved:true,
         historyRows:3,waveSha256:digest(waves.at(-1)),historySha256:digest(log.data),
         rawFragments:await p.evaluate(()=>qa.fragments),actualTimerRegisters:true,confirmations:true,emergencyOff:['WAVE','HISTORY','CSV']};
     console.log('PASS browser + Web Serial stub + ARM release, '+traces.length+' commands');
  }catch(e){await save('lab-failure');throw e}
  finally{await p.close();m.close()}
}

async function files(browser){
  const {p,at,click,val,commands,sized,check,save,load,download}=await setup(browser,()=>{throw Error('Import must stay local')});
  const dest=path.join(__dirname,'capacity.csv');
  p.setDefaultTimeout(35000);
  const amount=258048;const fd=fs.openSync(dest,'w');
  fs.writeSync(fd,table[0]+'\r\n');
  const baseline=table[1].split(',');
  for(let base=0;base<amount;base+=2048){
     const rows=[];
     for(let j=base;j<Math.min(base+2048,amount);j++){
         const seq=j+1;const row=baseline.slice();
         row[0]=seq;row[4]=seq*1000;
         row[14]=seq===200001?2797:seq===200002?-347:300+Math.round(85*Math.sin(j*.00053));
         row[15]=seq===amount?-2147483648:seq*99;
         if(seq%4019===0){row[12]=row[13]=row[14]=''}
         rows.push(row.join(','));
     }
     fs.writeSync(fd,rows.join('\r\n')+'\r\n');
  }
  fs.closeSync(fd);
  try{
     const start=Date.now();await load({path:dest});const ms=Date.now()-start;
     assert.equal(await val('hCount'),'258,048');assert.equal(await val('hMin'),'-347');assert.equal(await val('hMax'),'2797');
     assert.equal(await at('page').inputValue(),'21504');assert.equal(await p.locator('#lx-rows tr').count(),12);
     await at('trend').press('Home');await click('locate');assert.equal(await at('page').inputValue(),'1');
     await at('trend').press('End');await click('locate');assert.equal(await at('page').inputValue(),'21504');
     const exported=await download('save'),file=fs.readFileSync(dest);
     assert.equal(digest(exported.data),digest(file));assert.match(exported.name,/history-file-258048-/);
     await save('capacity-history');
     await at('field').selectOption('15');assert.equal(await val('hMin'),'-2147483.648');
     await at('trend').press('End');assert.equal(await val('hValue'),'-2147483.648');
     for(const w of [1440,1070,751,501,390,320]){await sized(w);await check('capacity '+w)}
     await sized(1366);await at('field').selectOption('14');await check('capacity chart');
     fs.appendFileSync(dest,'258049,'+baseline.slice(1).join(',')+'\r\n');
     await load({path:dest});assert.equal(await at('alert').getAttribute('data-severity'),'error');
     assert.match(await val('alertText'),/超过请求条数/);assert.equal(await val('hCount'),'258,048');
     const pnd=load({path:dest});await p.waitForSelector('#lx-progress');await click('cancel');await pnd;
     assert.match(await val('alertText'),/已取消导入/);assert.equal(await val('hCount'),'258,048');
     fs.truncateSync(dest,64*1024*1024+1);
     await load({path:dest});assert.match(await val('alertText'),/64 MiB/);
     assert.deepEqual(await commands(),[]);
     allTests.capacity={generatedRows:amount,bytes:file.length,sha256:digest(file),importMs:ms,tableRows:12,roundTrip:true,extrema:true,interrupted:true};
     console.log('PASS offline full-depth archive '+amount+' readings, '+file.length+' bytes, '+ms+' ms');
  }finally{fs.unlinkSync(dest);await p.close()}
}

async function faults(browser){
   const status=transcript('STATUS')[0],lab=transcript('LAB',4)[0],opening=transcript('LAB',0)[0];
   const complete=lines=>lines.join('\r\n')+'\r\n';
   const bridge=(raw,mode)=>{
      const cmd=raw.trim();
      if(cmd==='STATUS')return status+'\r\n';
      if(cmd==='LAB'){
          if(mode==='protocol')return 'ERR CMD\r\n';
          const values={
            base:lab+' NEW_FIELD=42',
            foreign:lab.replace('NOR=READY','NOR=FOREIGN'),id:lab.replace('EF4018','ABCD45'),
            loss:lab.replace('INA=OK MV=4980 UA=-10000 MW=-50','INA=LOST MV=- UA=- MW=-'),
            sat:lab.replace('INA=OK MV=4980 UA=-10000 MW=-50','INA=SAT MV=- UA=- MW=-').replace('OVF=0','OVF=1'),
            duplicate:lab+' MV=5000',incomplete:lab.replace(' A_MV=1650',''),ready:lab.replace('N=128','N=127'),
            initial:opening.replace('NOR=READY','NOR=SCAN'),invalidPwm:lab.replace('PWM=OFF','PWM=20001,100'),
            active:transcript('LAB',2)[0],invalidRate:lab.replace('RATE=2000','RATE=3'),
            invalidCount:lab.replace('COUNT=3','COUNT=258049'),invalidId:lab.replace('EF4018','abc'),
            bad:lab.replace('BAD=0','BAD=5'),overflow:lab.replace('BAD=0','BAD=4097'),
            noBad:lab.replace(' BAD=0','')
          };
          return (values[mode]||lab)+'\r\n';
      }
      if(cmd==='CANCEL')return 'OK CANCEL\r\n';
      if(cmd==='PWM OFF')return 'OK\r\n';
      if(cmd==='WAVE'){
        if(mode==='badWave')return complete(scope.slice(0,-2).concat('END 127'));
        if(mode==='mismatch')return complete(scope).replace(/^0,0,(\d+),(\d+),(\d+),/m,'0,0,$1,$2,990,');
        return complete(scope);
      }
      if(cmd.startsWith('HISTORY ')){
        if(mode==='partial')return complete(table.slice(0,2));
        if(mode==='quiet')return '';
        if(mode==='end')return complete(table).replace('END 3','END 4');
        if(mode==='gap')return complete(table).replace('\n3,2028','\n9,2028');
        if(mode==='nor')return complete(table.slice(0,2).concat('ERR NOR'));
        return complete(table);
      }
      return 'ERR ARGS\r\n';
   };
   const {p,at,click,val,commands,changed,ready,state,save,download}=await setup(browser,bridge);
   const reconnect=async(mode='base')=>{await changed(mode);await p.click('#connect');await state('ready');await click('refresh');await ready()};
   try{
      await reconnect();
      assert.equal(await val('current'),'-10.000');
      assert.equal(await val('mw'),'-50');assert.equal(await val('energy'),'0.000');
      await changed('loss');await click('refresh');await ready();assert.equal(await val('current'),'—');
      await changed('sat');await click('refresh');await ready();assert.match(await val('powerNote'),/边界/);
      await click('navHistory');
      for(const kind of ['id','foreign','initial']){
        await changed(kind);await click('refresh');await ready();
        assert(await at('store').isDisabled());assert(await at('download').isDisabled());
      }
      await changed('bad');await click('refresh');await ready();assert.match(await val('memoryInfo'),/隔离扇区 5/);
      await changed('noBad');await click('refresh');await ready();assert.match(await val('memoryInfo'),/隔离扇区 未知/);
      await changed('base');await click('download');await ready();assert.equal(await val('hCount'),'3');
      await changed('nor');await click('download');await ready();assert.equal(await val('hCount'),'3');assert.match(await val('alertText'),/中断/);
      await changed('partial');await click('download');await p.waitForSelector('#lx-progress');await click('cancel');await ready();
      assert.equal((await commands()).at(-1),'CANCEL');assert.equal((await download('save')).data,logCSV);
      await changed('end');await click('download');await state('off');assert.equal((await download('save')).data,logCSV);
      await reconnect();await click('download');await ready();
      await changed('gap');await click('download');await state('off');assert.equal((await download('save')).data,logCSV);
      await reconnect();await click('download');await ready();
      await changed('quiet');await click('download');await p.waitForSelector('#lx-progress');
      await p.evaluate(()=>{const old=Date.now;window.qa.restore=()=>{Date.now=old};Date.now=()=>old()+17000});
      await state('off');await p.evaluate(()=>qa.restore());assert.equal((await download('save')).data,logCSV);
      await click('navScope');
      for(const shock of ['badWave','mismatch']){
        await reconnect();await click('last');await ready();
        assert.equal((await download('waveSave')).data,waveCSV);
        await changed(shock);await click('last');await state('off');assert.equal((await download('waveSave')).data,waveCSV);
      }
      await reconnect();await click('apply');
      await at('agree').check();const before=(await commands()).length;
      await p.evaluate(()=>qa.unplug());await state('off');assert(!(await at('confirmDialog').isVisible()));
      assert.equal((await commands()).length,before);
      await reconnect('active');assert(await at('outputBar').isVisible());
      await p.evaluate(()=>qa.unplug());await state('off');assert(await at('outputBar').isVisible());
      assert(await at('riskOff').isHidden());assert.match(await val('riskText'),/断电/);
      await reconnect('protocol');assert(await at('apply').isDisabled());assert.match(await val('alertText'),/LAB/);
      const invalid=['duplicate','incomplete','ready','invalidPwm','invalidRate','invalidCount','invalidId','overflow'];
      for(const mode of invalid){
         await changed(mode);await click('refresh');await state('off');assert(await at('apply').isDisabled());
         await changed('base');await p.click('#connect');await state('ready');
      }
      await click('refresh');await ready();
      const count=(await commands()).length;await at('live').check();
      await p.waitForFunction(n=>qa.commands.length>n,count);await ready();await at('live').uncheck();
      assert((await commands()).every(command=>/^(?:STATUS|LAB|HISTORY 120|WAVE|CANCEL)$/.test(command)));
      await p.click('#connect');await state('off');
      allTests.faults={invalidLabLines:invalid.length,readOnly:true,foreignMedia:true,missingSensor:true,negativePower:true,
          corruptWavePreserved:true,corruptHistoryPreserved:true,staleApprovalSuppressed:true,interruptedOutputWarning:true,
          idleTimeout:true,cancelledRead:true,oldFirmwareLocked:true,unknownKeyIgnored:true};
      console.log('PASS malformed status, media, dropped links, idle timeout, invalid waves, stream cancellation and read-only operation');
   }catch(e){await save('invalid-input-failure');throw e}finally{await p.close()}
}
