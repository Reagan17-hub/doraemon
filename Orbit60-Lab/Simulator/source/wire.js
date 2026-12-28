// Isolated 128 ms sensor-service capture. Never call serial or operate the live clock here.
let wireStamp='';
function wireCapture() {
  if(!$('wirePanel').open || !$('inputs').open)return;
  const mask=Number(sim.sht)+2*Number(sim.bmp)+4*Number(sim.lis);
  const fault=+$('wireCase').value;
  const key=[mask,fault,sim.temp,sim.hum,sim.press,sim.roll,sim.pitch,sim.crc,sim.invalid].join(',');
  if(key===wireStamp)return;
  wireStamp=key;
  const start=fw.capture(mask,fault);
  const size=bytes[start], valid=bytes[start+1];
  const data=$('wireData');
  data.replaceChildren();
  if (size>63 || bytes[start+2]) {
    label('wireResult','回放记录超过缓冲上限。');return;
  }
  const source=['wireSht','wireBmp','wireLis'];
  for(let i=0;i<3;i++){
    const bit=1<<i;
    label(source[i],'U'+(i+6)+' '+(valid&bit?'已读取':mask&bit?'未通过':'已断开'));
    $(source[i]).classList.toggle('invalid',!(valid&bit));
  }
  $('wireCase').disabled=!sim.bmp;
  const fmt=arr=>Array.from(arr,n=>n.toString(16).toUpperCase().padStart(2,'0')).join(' ');
  const events=[];
  for(let i=1;i<=size;i++) {
    const offset=start+16*i;
    const [ms,addr,nw,nr,ok,seen]=bytes.subarray(offset,offset+6);
    const w=bytes.subarray(offset+6,offset+6+nw);
    const r=bytes.subarray(offset+8,offset+8+nr);
    const tag=addr===0x44?1:addr===0x46?2:4;
    const sample=addr===0x44?!nw:addr===0x46?w[0]===0x20:w[0]===0xa7;
    const title=addr===0x44?(nw?'启动测量':'温湿度与 CRC'):
      addr===0x18?({15:'芯片标识',35:'设置量程',32:'设置采样率',167:'状态与三轴数据'})[w[0]]:
      ({1:'芯片标识',40:'检查 NVM',126:'软复位',39:r[0]&16?'检查上电状态':r[0]&1?'数据就绪':'等待数据',
        55:w[1]===0xf0?'进入待机':'触发测量',21:'选择就绪事件',20:'检查中断配置',54:'设置过采样',32:'气压数据'})[w[0]];
    const rejected=!ok || (sample&&!(seen&tag)) ||
      (addr===0x46 && ((w[0]===1&&r[0]!==0x50)||(w[0]===0x14&&(r[0]&8))));
    events.push({ms,tag,addr,nw,nr,ok,seen,title,sample,rejected,w,r});
  }
  const steps=events.filter(e=>e.tag===2);
  const last=steps.at(-1);
  const first=steps.find(e=>e.sample&&(e.seen&2));
  const timeout=last&&last.w[0]===0x27&&!(last.r[0]&1)&&!(valid&2);
  if(timeout)last.rejected=true;
  const answer=!sim.bmp?'U7 已断开。':first?'U7 在第 '+first.ms+' ms 读出有效气压。':timeout?'U7 数据等待超时。':
    fault===3?'U7 标识不匹配，固件停止本轮初始化。':
    fault===4?'U7 中断配置异常，固件停止本轮初始化。':'U7 气压超出解码范围。';
  label('wireResult',size+' 次模拟读写。'+answer);
  for(const e of events){
    const row=document.createElement('tr');
    if(e.rejected)row.className='invalid';
    const cell=txt=>{
      const el=document.createElement('td');el.textContent=txt;row.append(el);return el;
    };
    cell(e.ms);cell('0x'+fmt([e.addr]));
    const detail=cell(!e.ok?'通信失败':e.title+(e.rejected?' · 拒收':''));
    const code=document.createElement('code');
    code.textContent=[e.nw?'W '+fmt(e.w):'',e.ok&&e.nr?'R '+fmt(e.r):''].filter(Boolean).join('  /  ');
    detail.append(code);
    data.append(row);
  }
  $('wireLog').scrollTop=0;
}
