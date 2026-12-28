const commands=[], irCodes=[0x00ff45ba,0x00ff46b9,0x00ff47b8,0x00ff44bb];
const irFunctions=['翻页','减键','加键','长按 MODE'];
let historyCursor=0, uartText='', logTag='', irMessage='', irBefore=0, eraseIrAt=-5000;
const encode=new TextEncoder();
function appendSerial(s) {
  if (!s) return;
  uartText=(uartText+s).slice(-120000);
  const out=$('console');
  out.textContent=uartText;
  out.scrollTop=out.scrollHeight;
}
function serialPoll() {
  const n=fw.readSize();
  if (!n) return '';
  const data=decoder.decode(bytes.subarray(fw.readPtr(),fw.readPtr()+n));
  if (fileJob) acceptFile(data);
  else appendSerial(data);
  return data;
}
function uartSend(message,echo=true) {
  const s=message.trim();
  if (!s) return '';
  if (fileJob) {
    if (/^(?:PWM\s+OFF|CANCEL)$/i.test(s)) cancelFile(false);
    else {notify('正在导出，请先取消或等待完成');return 'ERR EXPORT';}
  }
  serialPoll();
  if (echo) appendSerial('› '+s+'\n');
  for (const byte of encode.encode(s+'\r\n')) fw.writeByte(byte);
  fw.service();read();
  return serialPoll();
}
function submit(line) {
  if (!line.trim()) return;
  if (commands[commands.length-1]!==line) commands.push(line);
  if (commands.length>100) commands.shift();
  historyCursor=commands.length;
  uartSend(line);
  $('line').value='';
  $('line').focus({preventScroll:true});
}
function updateHistory() {
  prepareDemo();
  const tag=[o.memory,o.logSeq,o.count,o.writing,o.exporting,o.skipPages,o.capacity].join('|');
  if (logTag===tag) return;
  logTag=tag;
  label('historyCount',o.count+' / '+o.capacity+' 条 · 模拟记录');
  $('downloadCsv').disabled=!o.count || o.writing || (o.memory!==1 && o.memory!==4);
  if (o.writing) {
    label('historyNotice',o.memory===0?'正在扫描存储器…':o.memory===2||o.memory===3?'存储器不可用':o.exporting?'导出中…':'写入中…');
    return;
  }
  label('historyNotice',o.skipPages?'已隔离 '+o.skipPages+' 个异常存储页。'+(o.memory===4?'存储器处于只读保护状态。':''):
    o.count?'':'还没有记录。可回到日志页，点击“推进”写入第一条模拟数据。');
  const list=$('journalList');
  list.replaceChildren();
  if (!o.count) { resetTrend();return; }
  const points=[];
  const table=document.createElement('table');
  const columns=['序号','模拟日期','时间','°C','%RH','hPa','X / Y / Z (mg)','PA0'];
  const row=(cells,th=false)=>{
    const tr=document.createElement('tr');
    tr.className=th?'thead':'recordRow';
    cells.forEach((v,j)=>{
      const el=document.createElement(th?'th':'td');
      if (th) el.scope='col';
      else el.dataset.column=columns[j];
      el.textContent=v;
      tr.append(el);
    });
    table.append(tr);
    return tr;
  };
  row(columns,true);
  for (let i=0;i<496;++i) {
    const p=fw.record((o.head+496-i)%496);
    if (!p) continue;
    const [seq,wall,y,m,d,t,h,pressure,valid,x,yy,z,adc]=new Int32Array(fw.memory.buffer,p,14);
    const date=y?y+'-'+pad(m)+'-'+pad(d):'',clock=wall<0?'':formatClock(wall);
    const el=row([seq>>>0,date,clock,(t/100).toFixed(2),(h/100).toFixed(2),
      pressure<0?'':(pressure/100).toFixed(2),valid?[x,yy,z].join(' / '):'',adc<0?'':adc]);
    points.push({seq:seq>>>0,date,clock,values:[t,h,pressure<0?null:pressure],el});
  }
  list.append(table);
  plotTrend(points.reverse());
}
function saveCsv() {
  if (!o.count || o.writing || (o.memory!==1 && o.memory!==4)) return;
  let output=uartSend('CSV');
  for (let i=0;i<500 && o.exporting;i++) { fw.service();read(); }
  output+=serialPoll();
  const lines=output.trim().split(/\r?\n/);
  const end=lines.pop()||'';
  if (!lines[0]?.startsWith('seq,date,time,rtc,') || end!=='END '+(lines.length-1) || lines.length<=1) {
    label('historyNotice','本次导出未完成，请检查串口状态。');
    return;
  }
  const blob=new Blob([lines.join('\r\n')+'\r\n'],{type:'text/csv;charset=utf-8'});
  const href=URL.createObjectURL(blob);
  const a=document.createElement('a');
  a.href=href;
  a.download='orbit-60-lab-simulated-'+o.logSeq+'.csv';
  document.body.append(a);
  a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(href),1500);
  label('historyNotice','已生成 '+(lines.length-1)+' 条模拟记录的 CSV。');
}
function updateIr() {
  const now=performance.now();
  for (const [i,el] of all('[data-learn]').entries()) {
    const code=o['ir'+i]>>>0;
    const k=irCodes.indexOf(code);
    select(el,o.learning===i+1);
    label('irBind'+i,k>=0?'键 '+String.fromCharCode(65+k):code?'0x'+code.toString(16).padStart(8,'0'):'未学习');
  }
  if (o.learning) {
    const left=Math.ceil(Math.max(0,10000-elapsed(o.learnAt))/1000);
    irMessage='正在学习“'+irFunctions[o.learning-1]+'” · 剩余 '+left+' 秒';
  } else if (irBefore) {
    const k=irCodes.indexOf(o['ir'+(irBefore-1)]>>>0);
    irMessage=k>=0 && elapsed(o.irAt)<500?
      '已绑定键 '+String.fromCharCode(65+k)+' · '+irFunctions[irBefore-1]:'本次学习已结束';
  }
  irBefore=o.learning;
  label('learnMsg',irMessage || '选择上方功能开始学习');
  label('clearIr',now-eraseIrAt<3000?'再次点击确认清空':'清空映射');
}
function sendRemote(i) {
  const was=o, code=irCodes[i], letter=String.fromCharCode(65+i);
  const repeat=(o.irLast>>>0)===code && elapsed(o.irAt)<210;
  fw.ir(code);read();
  const bound=irFunctions.findIndex((v,k)=>(o['ir'+k]>>>0)===code);
  if (repeat) irMessage='重复码已忽略，请稍后再试';
  else if (was.learning && !o.learning) irMessage='已绑定键 '+letter+' · '+irFunctions[was.learning-1];
  else irMessage=bound===-1?'键 '+letter+' 还未绑定功能':'键 '+letter+' · '+irFunctions[bound]+' · '+cn[o.page]+'页';
  irBefore=o.learning;
  const remote=document.querySelector('.controller');
  remote.classList.add('flash');
  setTimeout(()=>remote.classList.remove('flash'),180);
}
function flushTools(clear=false) {
  resetTrend();
  $('wireCase').value='0';
  wireStamp='';
  logTag='';irMessage='';irBefore=0;eraseIrAt=-5000;
  if (clear) { uartText='';label('console','');commands.length=0;historyCursor=0; }
  $('line').value='';
}
function registerTools() {
  for (const id of ['serialOpen','returnSerial']) click(id,()=>{
    displayDialog('serial');
    if (!uartText) uartSend('STATUS');
    const out=$('console');out.scrollTop=out.scrollHeight;
    if (window.innerWidth>=860) $('line').focus({preventScroll:true});
  });
  for (const id of ['irOpen','openRemote']) click(id,()=>{
    irMessage='';irBefore=0;eraseIrAt=-5000;
    displayDialog('infrared');
  });
  $('command').addEventListener('submit',ev=>{ ev.preventDefault();use(()=>submit($('line').value)); });
  $('line').addEventListener('keydown',ev=>{
    if (ev.key!=='ArrowUp' && ev.key!=='ArrowDown') return;
    ev.preventDefault();
    historyCursor=clamp(historyCursor+(ev.key==='ArrowUp'?-1:1),0,commands.length);
    $('line').value=commands[historyCursor]||'';
  });
  allClicks('[data-cmd]',el=>submit(el.dataset.cmd));
  click('clearConsole',()=>{uartText='';label('console','');});
  click('downloadCsv',saveCsv);
  registerTrend();
  allClicks('[data-learn]',el=>{
    const same=o.learning && ['MODE','MINUS','PLUS','HOLD'][o.learning-1]===el.dataset.learn;
    const reply=uartSend(same?'CANCEL':'LEARN '+el.dataset.learn);
    irMessage=reply.startsWith('ERR')?'设备繁忙，请结束编辑或导出后重试':same?'已取消学习':'';
    irBefore=o.learning;
  });
  allClicks('[data-ir]',el=>sendRemote(+el.dataset.ir));
  click('clearIr',()=>{
    const now=performance.now();
    if (now-eraseIrAt>=3000) { eraseIrAt=now;irMessage='再次确认将清空本页的所有遥控映射';return; }
    eraseIrAt=-5000;
    const reply=uartSend('IR CLEAR');
    irMessage=reply.startsWith('OK')?'遥控映射已清空':'设备繁忙，请结束编辑或导出后重试';
    irBefore=o.learning;
  });
}
registerControls();
registerTools();
registerLab();
skin();
initAppearance();
resetDevice(true,2,false);
// Optional deep links select only a view. The URL cannot send arbitrary UART
// commands, start any timer, change inputs, write a log or enable sound.
const pageKey=(new URLSearchParams(location.search).get('page')||'').toLowerCase();
const landing=new Map([
  ['clock',[0]],['timer',[1]],['air',[2,0]],['temp',[2,0]],['rh',[2,1]],
  ['press',[2,2]],['pressure',[2,2]],['level',[3]],['log',[4]],['display',[5]],
  ['power',[6]],['scope',[7]],['wave',[7]],['store',[8]]
]).get(pageKey);
if (landing) {
  visit(landing[0]);
  if(landing[0]===2)stepTo('airView',landing[1],3);
}
paint(true);
nextFrame();
