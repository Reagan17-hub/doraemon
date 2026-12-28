// A detail view of records read back by the same journal_read() as serial CSV.
// X is capture order. Missing readings and gaps in the sequence split the line.
let trendRows=[], trendMetric=0, trendAt=0, trendY=[], trendLast=null;
const trendUnit=['°C','%RH','hPa'];
function resetTrend() {
  trendLast=null;
  trendRows=[];
  trendY=[];
  trendMetric=trendAt=0;
  show('trend',false);
  $('tracePath').setAttribute('d','');
}
function traceValue(raw) { return raw===null?'—':(raw/100).toFixed(2); }
function traceX(i) { return trendRows.length===1 ? .5 : i/(trendRows.length-1); }
function highlightRecord(i) {
  if (!trendRows.length) return;
  trendAt=clamp(i,0,trendRows.length-1);
  const {seq,date,clock,values,el}=trendRows[trendAt];
  if (trendLast) trendLast.classList.remove('marked');
  trendLast=el;el.classList.add('marked');
  const value=values[trendMetric];
  const textValue=traceValue(value)+' '+trendUnit[trendMetric];
  const stamp='#'+seq+'  '+[date,clock].filter(Boolean).join(' ');
  label('traceValue',textValue);
  label('traceStamp',stamp);
  const range=$('traceIndex');
  range.value=trendAt;
  range.setAttribute('aria-valuetext',stamp+' '+(value===null?'无数据':textValue));
  $('traceCursor').style.left=(traceX(trendAt)*100)+'%';
  show('traceDot',value!==null);
  if(value!==null) $('traceDot').style.top=(trendY[trendAt]*100/130)+'%';
}
function plotTrend(rows,metric=trendMetric) {
  if (!rows.length) {resetTrend();return;}
  const wasLast=trendAt===trendRows.length-1;
  const previous=!wasLast&&trendRows[trendAt]?.seq;
  const priorIndex=rows.findIndex(p=>p.seq===previous);
  trendRows=rows;
  trendMetric=metric;
  const v=rows.map(p=>p.values[metric]);
  const present=v.filter(n=>n!==null);
  const lo=Math.min(...present),hi=Math.max(...present);
  const delta=hi-lo;
  trendY=v.map(n=>n===null?null:delta>0?5+120*(hi-n)/delta:65);
  let path='';
  for(let i=0;i<rows.length;i++) {
    if(v[i]===null)continue;
    const linked=i>0&&v[i-1]!==null&&((rows[i].seq-rows[i-1].seq)>>>0)===1;
    const next=i+1<rows.length&&v[i+1]!==null&&((rows[i+1].seq-rows[i].seq)>>>0)===1;
    path+=(linked?'L':'M')+(560*traceX(i)).toFixed(3)+' '+trendY[i].toFixed(3);
    if(!linked&&!next)path+='h0.01';
  }
  $('tracePath').setAttribute('d',path);
  show('trend',true);
  all('[data-trace]').forEach((btn,i)=>select(btn,i===metric));
  $('traceIndex').max=rows.length-1;
  show('traceEmpty',!present.length);
  show('traceCursor',!!present.length);
  label('traceMin',!present.length||hi===lo?'':traceValue(lo));
  label('traceMax',!present.length?'':traceValue(hi));
  $('tracePlot').classList.toggle('flat',hi===lo);
  label('traceLegend',present.length===v.length?'按记录顺序 · 拖动查看':'按记录顺序 · 缺 '+(v.length-present.length)+' 条');
  highlightRecord(priorIndex>=0?priorIndex:rows.length-1);
}
function demoRestriction() {
  if (o.count) return '已有模拟记录';
  if (o.memory!==1 || o.writing || o.exporting || o.capacity<12) return '等待存储器可以写入';
  if (o.runId || o.chime) return '请先结束或复位倒计时';
  if (!o.logEnabled) return '请先恢复自动记录';
  if (!o.sht) return '请先恢复温湿度输入';
  if (o.learning || o.edit || o.boot) return '请等当前操作结束再试';
  return '';
}
function prepareDemo() {
  show('tryLog',!o.count);
  if (o.count) return;
  const reason=demoRestriction();
  $('tryRun').disabled=!!reason;
  label('tryDescription',reason?reason+'。':'按 '+o.interval+' 分钟的记录间隔模拟温湿度和气压变化。时钟将推进约 '+(12*o.interval)+' 分钟，结束后恢复当前输入。');
}
function playLog() {
  if (demoRestriction()) return;
  // A deliberately synthetic 12-sample variation. These are sensor settings
  // only. The firmware sets the capture time, encodes and verifies each page.
  const samples=[
    [217,468,10141],[219,474,10138],[224,486,10131],[233,498,10126],
    [246,507,10121],[241,525,10115],[237,548,10112],[229,572,10117],
    [224,561,10119],[218,545,10124],[221,527,10125],[223,506,10129]
  ];
  const period=o.interval*60000;
  liveClock=false;preview=null;
  try {
    for(const [t,h,p] of samples) {
      const count=o.count;
      fw.air(t*10,h*10,p*10,1+2*Number(sim.bmp)+8*Number(sim.invalid));
      fw.elapse(Math.max(0,period-o.sampleAge)+100,1);
      read();
      if(o.count!==count+1 || o.writing || o.memory!==1) break;
    }
  } finally { sendAir();read(); }
  updateHistory();
  label('historyNotice',o.count===samples.length?'12 条示例已写入模拟存储，输入值已恢复。':'已写入 '+o.count+' 条，演示暂停。');
}
function registerTrend() {
  click('tryRun',playLog);
  allClicks('[data-trace]',el=>plotTrend(trendRows,+el.dataset.trace));
  const selector=$('traceIndex');
  selector.addEventListener('input',()=>highlightRecord(+selector.value));
  selector.addEventListener('pointermove',ev=>{
    if(ev.pointerType!=='mouse'||ev.buttons||!trendRows.length)return;
    const r=$('traceSurface').getBoundingClientRect();
    highlightRecord(Math.round((ev.clientX-r.left)*(trendRows.length-1)/r.width));
  });
  click('traceToRow',()=>{
    if(!trendLast)return;
    const list=$('journalList');
    const header=list.querySelector('.thead');
    const offset=window.matchMedia('(max-width:720px)').matches?0:header.getBoundingClientRect().height;
    list.scrollTop+=trendLast.getBoundingClientRect().top-list.getBoundingClientRect().top-offset-1;
    if(list.getBoundingClientRect().top+Math.min(list.clientHeight,140)>$('history').getBoundingClientRect().bottom)
      list.scrollIntoView({block:'nearest'});
    list.focus({preventScroll:true});
  });
}
