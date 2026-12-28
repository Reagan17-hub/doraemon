// LAB actuators and readings are linked to the same C state as the OLED.
// Purely local inputs; no browser device, storage or network permissions.
const uaToMa=ua=>(ua/1000).toFixed(ua%100?3:1)+' mA';
const volts=mv=>(mv/1000).toFixed(3)+' V';
const demoSignals=[[125,50,2000],[1000,50,10000],[250,20,10000]];
const waveHeader='sample,t_us,a_raw,b_raw,a_mv,b_mv';
const nvHeader='seq,date,time,rtc,uptime_ms,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc,bus_mv,current_ua,power_mw,energy_uwh,a_mv,b_mv,pwm_hz,duty_pct';
let virtual, tracePower=[], cursor=15, traceKey='', waveData=null, storeKey='', recent=[], fileJob=null;
function sendSupply() { fw.supply(virtual.voltage,virtual.current,virtual.ina); }
function sendPair() { fw.inputPair(+virtual.loop,virtual.a,virtual.b,virtual.dma); }
function resetLab() {
  virtual={voltage:4980,current:121500,ina:0,a:1200,b:3400,loop:true,dma:0};
  cursor=15; tracePower=[]; waveData=null; traceKey=storeKey=''; recent=[]; fileJob=null;
  sendSupply();sendPair();
}
function labMarker() {
  return [o.ina,o.busMv,o.microamps,o.net,o.limited,o.readyPair,o.mvA,o.mvB,
    o.pwmHz,o.duty,o.scope,o.groupRate,o.burst,o.nor,o.store,o.every,o.totalRows,
    o.latest,o.dropped,o.bad,o.nvBusy,o.loop,
    (o.page===6||o.page===8||fileJob)?Math.floor(o.stamp/100):0,
    fileJob?fileJob.count:-1].join(',');
}
function samplePower() {
  const last=tracePower.at(-1);
  if (last && elapsed(last.at)<100) return;
  tracePower.push({at:o.stamp,mw:o.ina===1?o.mw:null});
  while (tracePower.length>1 && elapsed(tracePower[0].at)>12000) tracePower.shift();
}
function displaySupply() {
  label('virtualVLabel',volts(virtual.voltage));
  label('virtualILabel',uaToMa(virtual.current));
  label('modelLoad',o.ina===1?o.mw+' mW':o.ina===2?'SAT':'LOST');
  label('modelEnergy',o.net+' µWh');
}
function syncSupplyForm() {
  slider('virtualV',4500,5250,virtual.voltage);
  slider('virtualI',-100000,400000,virtual.current);
  $('powerCase').value=String(virtual.ina);
  displaySupply();
}
function setLoad(current) {
  virtual.current=current;virtual.voltage=4980;virtual.ina=0;
  sendSupply();syncSupplyForm();
}
function powerPanel() {
  const ok=o.ina===1;
  label('mwNow',ok?o.mw:'—');
  $('mwNow').classList.toggle('long',ok&&String(o.mw).length>4);
  label('uwhNow',o.limited?'累计饱和':o.net+' µWh');
  label('v5Reading',ok?volts(o.busMv):'—');
  label('a5Reading',ok?uaToMa(o.microamps):'—');
  label('powerState','INA226 · '+(ok?'正常':o.ina===2?'饱和':'等待应答'));
  label('loadHint',!ok?'积分已暂停':o.limited?'请先归零':o.microamps<0?'反向电流模拟':'本次启动累计');
  for (const el of all('[data-load]')) select(el,!virtual.ina&&virtual.voltage===4980&&+el.dataset.load===virtual.current);
  let curve='',area='',prev=null;
  for (const p of tracePower) {
    if (p.mw===null) {prev=null;continue;}
    const x=432-elapsed(p.at)*.036,y=clamp(49-p.mw*.021,2,66);
    const point=x.toFixed(2)+' '+y.toFixed(2);
    if (prev && ((p.at-prev.at)>>>0)<=500) {
      area+='M'+prev.x+' 49 L'+prev.x+' '+prev.y+' L'+point+' V49Z';
      curve+='L'+point;
    } else curve+='M'+point;
    prev={at:p.at,x:x.toFixed(2),y:y.toFixed(2)};
  }
  $('powerArea').setAttribute('d',area);
  $('powerPath').setAttribute('d',curve);
}
function sendLab(line) {
  if (o.exporting && !/^(PWM OFF|CANCEL)$/.test(line)) { notify('请先结束串口导出');return false; }
  const result=uartSend(line);
  if (!result.startsWith('OK')) { notify(result.trim()||'串口暂忙，请稍后重试');return false; }
  return true;
}
function chosenRate() { return +$('sampleRate').value; }
function setupInfo() {
  const loop=$('signalKind').value==='1', hz=+$('freq').value, rate=chosenRate();
  show('pwmSettings',loop);show('dcSettings',!loop);
  $('freq').disabled=!loop;
  label('pctLabel',$('percent').value+'%');
  label('dcALabel',volts(+$('dcA').value));
  label('dcBLabel',volts(+$('dcB').value));
  for (const [name,lo,hi] of [['percent',0,100],['dcA',0,5000],['dcB',0,5000]]) slider(name,lo,hi,+$(name).value);
  const warn=loop && hz>0 && rate/hz<5;
  $('scopeCheck').classList.toggle('warn',warn);
  label('scopeCheck',warn?'每周期不足 5 组，波形可能失真或混叠。建议提高采样组率或降低 PWM 频率。':
      '128 组 · 窗口约 '+(128000/rate).toFixed(1)+' ms'+(loop&&hz>0?' · 每周期 '+(rate/hz).toFixed(1)+' 组':''));
}
function openSetup() {
  $('signalKind').value=String(+virtual.loop);
  $('freq').value=String(o.pwmHz||125);
  $('percent').value=String(o.pwmHz?o.duty:50);
  $('dcA').value=String(virtual.a);$('dcB').value=String(virtual.b);
  $('sampleRate').value=String(o.groupRate);$('dmaCase').value=String(virtual.dma);
  setupInfo();displayDialog('scopeDialog');
}
function captureSetup(loop,hz,duty,rate,mode,a,b) {
  if (o.scope===1 || o.exporting) {notify('采样或串口导出尚未结束');return false;}
  if (!sendLab(loop?'PWM '+hz+' '+duty:'PWM OFF')) return false;
  Object.assign(virtual,{loop,a,b,dma:mode}); sendPair();
  return sendLab('CAPTURE '+rate);
}
function scopePreset(index) {
  const [hz,duty,rate]=demoSignals[index];
  captureSetup(true,hz,duty,rate,0,virtual.a,virtual.b);
}
function mvAt(i,ch) { return Math.round(waveData[i*2+ch]*6600/4095); }
const waveY=mv=>Math.max(0,128-mv*128/5000).toFixed(3);
function pointAt(n) {
  if (!waveData||o.scope!==2) return;
  cursor=clamp(Math.round(n),0,127);
  const us=cursor*1000000/o.groupRate,x=cursor*4;
  const a=mvAt(cursor,0),b=mvAt(cursor,1),time=(us/1000).toFixed(us%1000?1:0)+' ms';
  label('oscA',volts(a));label('oscB',volts(b));label('scopeTime',time);
  $('probe').setAttribute('d','M'+x+' 0V128');
  for(const [name,value] of [['pointA',a],['pointB',b]]) {
    $(name).setAttribute('cx',x);$(name).setAttribute('cy',waveY(value));
  }
  $('wavePlot').setAttribute('aria-valuenow',cursor);
  $('wavePlot').setAttribute('aria-valuetext',time+'，A '+volts(a)+'，B '+volts(b));
}
function scopePanel() {
  const ok=o.scope===2,busy=o.scope===1,pwm=o.pwmHz>0;
  const state=[o.burst,o.scope,o.groupRate].join();
  if (traceKey!==state) {
    traceKey=state;waveData=null;
    const plot=$('wavePlot');
    plot.setAttribute('aria-disabled',String(!ok));
    plot.tabIndex=ok?0:-1;
    plot.querySelector('svg').style.visibility=ok?'visible':'hidden';
    show('oscBlank',!ok);
    if (ok) {
      waveData=new Uint16Array(fw.memory.buffer,fw.wave(),256);
      for (let ch=0;ch<2;ch++) {
        let points='';
        for(let n=0;n<128;n++) points+=(n?'L':'M')+4*n+' '+waveY(mvAt(n,ch));
        $(ch?'lineB':'lineA').setAttribute('d',points);
      }
      pointAt(cursor);
    } else {
      label('oscA','—');label('oscB','—');label('scopeTime','J5');
      label('oscTitle',busy?'正在采样…':o.scope===3?'采样失败，已释放 ADC':'选择上方实验，开始采样');
      label('oscLead',busy?'128 组 · A 先采，B 后采':o.scope===3?'选择预设可恢复正常模式':virtual.loop?'虚拟跳线 · J5 的 5 接 2，6 接 3':'独立输入 · 0–5 V');
    }
  }
  for(const el of all('[data-demo]')) {
    const [hz,duty,rate]=demoSignals[+el.dataset.demo];
    select(el,virtual.loop&&pwm&&!virtual.dma&&hz===o.pwmHz&&duty===o.duty&&rate===o.groupRate);
    el.disabled=busy||!!o.exporting;
  }
  label('pulseReadout',pwm?'PWM '+o.pwmHz+' Hz · '+o.duty+'%':'PWM 关闭');
  label('waveRate',o.groupRate+' 组/秒');
  $('saveWave').disabled=!ok||!!o.exporting;
  $('capture').disabled=busy||!!o.exporting;
  $('scopeSetup').disabled=busy||!!o.exporting;
  $('stopPwm').disabled=!pwm;
  const alias=virtual.loop&&pwm&&o.groupRate<5*o.pwmHz;
  $('waveHint').parentElement.classList.toggle('warn',alias);
  label('waveHint',alias?'每周期不足 5 组，可能失真或混叠':ok?'128 组 · 最近一次捕获 · 拖动光标读数':
    virtual.loop&&!pwm?'空闲输出为低 · 选预设启用模拟 PWM':'A 先采，B 晚约 7 µs');
}
function previewRows() {
  const key=[o.totalRows,o.latest,o.nor,o.bad].join();
  if (key===storeKey || o.nvBusy || o.exporting) return;
  if(o.nor!==1) { recent=[];storeKey=key;return; }
  const ptr=fw.recent();
  if (!ptr) return;
  const v=new Int32Array(fw.memory.buffer,ptr,97);
  recent=Array.from({length:v[0]},(_,i)=>{
    const j=1+4*i;
    return [v[j]>>>0,v[j+1]===-2147483648?null:v[j+1],v[j+2]===-2147483648?null:v[j+2],v[j+3]<0?null:v[j+3]];
  });
  storeKey=key;
  const bars=$('flashPlot');
  bars.replaceChildren();
  for (const [i,r] of recent.entries()) {
    const rect=document.createElementNS('http://www.w3.org/2000/svg','rect');
    const h=Math.min(46,Math.max(2,Math.abs(r[1]||0)*.021));
    for (const [k,value] of Object.entries({x:2+18*(i+24-recent.length),width:14,rx:2,
       height:h,y:r[1]<0?49:49-h,fill:r[1]===null?'var(--sub)':r[1]<0?'var(--hot)':'currentColor'}))
      rect.setAttribute(k,value);
    const title=document.createElementNS('http://www.w3.org/2000/svg','title');
    title.textContent='#'+r[0]+' · '+(r[1]===null?'缺测':r[1]+' mW');
    rect.append(title);bars.append(rect);
  }
  const table=$('archiveRows');
  table.replaceChildren();
  for (const r of recent.slice().reverse()) {
    const tr=document.createElement('tr');
    for (const n of r) {const cell=document.createElement('td');cell.textContent=n??'—';tr.append(cell);}
    table.append(tr);
  }
}
function updateArchive() {
  previewRows();
  label('archiveNote',o.nor!==1?'请等待 U14 就绪':recent.length?'共 '+o.totalRows+' 条，缺测项留空。':'还没有记录。');
}
function storePanel() {
  previewRows();
  const ready=o.nor===1, enabled=!!o.store, writing=!!o.nvBusy, locked=!!o.exporting;
  const mode=['扫描中',enabled?'记录中':'已暂停','未知格式','失联','校验异常'][o.nor];
  label('nvCount',o.totalRows);
  label('nvProgress',ready?mode:mode+(o.nor===0?' '+Math.min(99,Math.floor(o.scanning*100/4096))+'%':''));
  label('flashState','W25Q128 · 16 MiB');
  label('storeToggle',enabled?'暂停记录':'开启记录');
  $('storeToggle').disabled=(!ready && !enabled)||locked;
  const options=$('storePeriod');
  if (!Array.from(options.options).some(el=>+el.value===o.every)) {
    options.querySelector('[data-custom]')?.remove();
    const extra=new Option(o.every+' 秒',String(o.every));extra.dataset.custom='1';options.add(extra);
  }
  options.value=String(o.every);options.disabled=!ready||locked;
  $('sampleStore').disabled=!ready||locked||!!o.runId||writing;
  $('saveStore').disabled=$('recentStore').disabled=!ready||locked||writing||!o.totalRows;
  $('storeInspect').disabled=!ready||locked;
  show('flashEmpty',!recent.length);
  label('flashEmpty',!ready?'正在回读存储头':o.store?'等待首条提交':'选“12 秒实验”模拟负载变化');
  label('flashRange',recent.length?'最近 '+recent.length+' 条功率':'理论容量 258048 条');
  label('lastPower',recent.length?'#'+recent.at(-1)[0]+' · '+(recent.at(-1)[1]===null?'缺测':recent.at(-1)[1]+' mW'):'');
  show('cancelFile',!!fileJob);
  label('nvHint',fileJob?'已接收 '+fileJob.count+' 条':locked?'串口输出中':!ready?'扫描期间可切换其他页面':
    o.runId?'请先结束计时再运行 12 秒实验':o.store?'每 '+o.every+' 秒一条 · 漏记 '+o.dropped+' · '+(o.dirty?'配置待保存':'配置已保存'):
    o.dirty?'已暂停 · 等待配置保存后再重启':'实验将开启每秒记录，并推进约 12 秒');
}
function sampleStore() {
  if (o.runId||o.exporting||o.nor!==1||o.nvBusy) return;
  if (!sendLab('STORE ON 1')) return;
  const saved={...virtual}, first=o.latest;
  liveClock=false;preview=null;
  const series=[46000,73000,121500,178000,254000,335000,372000,245000,145000,98000,53000,121500];
  for (let i=0;i<series.length;i++) {
    const v=series[i];
    fw.supply(5010-Math.round(v*.00028),v,0);
    fw.elapse(1000,1);
  }
  fw.elapse(120,1);
  virtual=saved;sendSupply();
  read();
  notify('已写入 '+((o.latest-first)>>>0)+' 条 · 保持每秒记录');
}
// Serial downloads never use a second document, a second firmware instance,
// a generated CSV or a guessed END count. Drain the actual stream in chunks.
function startFile(cmd) {
  if (fileJob||o.exporting) return;
  serialPoll();
  fileJob={cmd,header:cmd==='WAVE'?waveHeader:nvHeader,count:0,parts:[],last:null};
  for(const b of encode.encode(cmd+'\r\n')) fw.writeByte(b);
  fw.service();read();serialPoll();
}
function cancelFile(send=true) {
  if (!fileJob) return;
  fileJob=null;
  fw.readSize();
  if (send) {
    for(const b of encode.encode('CANCEL\r\n'))fw.writeByte(b);
    fw.service();read();fw.readSize();
  }
}
function pumpExport() {
  if (!fileJob || !o.exporting) return;
  // Each row is generated by console_service. The 98 KiB mailbox holds
  // well over one batch. Empty it once per frame and yield to the browser.
  for (let i=0;i<300;i++) fw.service();
  read();
}
function acceptFile(data) {
  const job=fileJob, lines=data.split('\r\n');
  const broken=()=>{cancelFile();notify('导出中断，已丢弃未完成的数据');};
  if (lines.pop()!=='') return broken();
  if (!job.parts.length && lines.shift()!==job.header) return broken();
  const last=lines.at(-1)?.startsWith('END ')?lines.pop():null;
  for (const line of lines) {
    const row=line.split(','), seq=Number(row[0]);
    if (row.length!==(job.cmd==='WAVE'?6:20) || !Number.isInteger(seq) ||
        (job.cmd==='WAVE' ? seq!==job.count : job.last!==null&&seq!==((job.last+1)>>>0))) return broken();
    job.last=seq;job.count++;
  }
  if(!job.parts.length)job.parts.push(job.header+'\r\n');
  if (lines.length) job.parts.push(lines.join('\r\n')+'\r\n');
  if (!last && o.exporting) return;
  if (last!=='END '+job.count || (job.cmd==='WAVE' && job.count!==128)) return broken();
  fileJob=null;
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob(job.parts,{type:'text/csv;charset=utf-8'}));
  a.download='orbit-60-lab-'+(job.cmd==='WAVE'?'wave-'+o.burst:'history-'+o.latest)+'.csv';
  document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),2000);
  notify('已导出 '+job.count+' 行模拟数据');
}
function registerLab() {
  click('powerReset',()=>sendLab('ENERGY RESET'));
  click('powerMore',()=>{syncSupplyForm();displayDialog('powerDialog');});
  click('loadDefault',()=>setLoad(121500));
  allClicks('[data-load]',el=>setLoad(+el.dataset.load));
  for (const id of ['virtualV','virtualI','powerCase']) {
    $(id).addEventListener(id==='powerCase'?'change':'input',()=>use(()=>{
      Object.assign(virtual,{voltage:+$('virtualV').value,current:+$('virtualI').value,ina:+$('powerCase').value});
      sendSupply();syncSupplyForm();
    }));
  }
  allClicks('[data-demo]',el=>scopePreset(+el.dataset.demo));
  click('scopeSetup',openSetup);
  for (const id of ['signalKind','freq','percent','sampleRate','dcA','dcB']) $(id).addEventListener('input',setupInfo);
  $('setupScope').addEventListener('submit',e=>{
    e.preventDefault();
    use(()=>{
      if(captureSetup(+$('signalKind').value===1,+$('freq').value,+$('percent').value,
         chosenRate(),+$('dmaCase').value,+$('dcA').value,+$('dcB').value))
        $('scopeDialog').close();
    });
  });
  click('setupOff',()=>{sendLab('PWM OFF');$('scopeDialog').close();});
  click('capture',()=>sendLab('CAPTURE '+o.groupRate));
  click('stopPwm',()=>{if(sendLab('PWM OFF')) notify('输出已关闭，保留最近一次捕获');});
  click('saveWave',()=>startFile('WAVE'));
  const plot=$('wavePlot');
  const move=e=>{const r=plot.getBoundingClientRect();pointAt((e.clientX-r.left)*127/r.width);};
  plot.addEventListener('pointerdown',e=>{
    if(e.button!==0||!waveData)return;
    plot.setPointerCapture(e.pointerId);move(e);
  });
  plot.addEventListener('pointermove',e=>{if(plot.hasPointerCapture(e.pointerId)) move(e);});
  plot.addEventListener('keydown',e=>{
    const nav={ArrowLeft:cursor-1,ArrowDown:cursor-1,ArrowRight:cursor+1,ArrowUp:cursor+1,Home:0,End:127};
    if(Object.hasOwn(nav,e.key)){e.preventDefault();pointAt(nav[e.key]);}
  });
  click('storeToggle',()=>sendLab(o.store?'STORE OFF':'STORE ON '+o.every));
  $('storePeriod').addEventListener('change',()=>use(()=>{
    const target=+$('storePeriod').value;
    if (!o.store) {
      for(let i=0;i<8 && o.every!==target;i++) act('plus');
    } else sendLab('STORE ON '+target);
  }));
  click('sampleStore',sampleStore);
  click('storeInspect',()=>{updateArchive();displayDialog('archiveDialog');});
  click('saveStore',()=>startFile('HISTORY ALL'));
  click('recentStore',()=>startFile('HISTORY 120'));
  click('cancelFile',()=>{cancelFile();notify('已取消导出');});
}
