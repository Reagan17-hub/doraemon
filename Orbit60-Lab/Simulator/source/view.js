const select = (el,pressed) => {
  const s=String(!!pressed);
  if (el.getAttribute('aria-pressed')!==s) el.setAttribute('aria-pressed',s);
};
const text = (el,s) => { if (el.textContent!==String(s)) el.textContent=s; };
const label = (id,s) => text($(id),s);
const show = (id,visible) => { $(id).hidden=!visible; };
const icon = (id,name) => {
  const use=$(id).querySelector('use');
  if (use.getAttribute('href')!=='#i-'+name) use.setAttribute('href','#i-'+name);
};
function range(el,min,max,val,name) {
  if (+el.min!==min || !el.min) el.min=min;
  if (+el.max!==max || !el.max) el.max=max;
  if (+el.value!==val) el.value=val;
  if (name) el.setAttribute('aria-label',name);
  el.style.setProperty('--pct', (100*(val-min)/(max-min))+'%');
}
function slider(id,min,max,value,name) { range($(id),min,max,value,name); }
const tabs=all('[data-page]'), rates=all('[data-speed]'), bars=all('.bars i');
const nextLabels=['计时','环境','水平','日志','显示','能源','波形','现场','时钟'];
const editorLabel=$('edit').querySelector('span');
const twilightLabel=$('twilight').querySelector('span');
const unitLabel=$('unitButton').querySelector('span');
const timerDot=$('timerLegend').querySelector('i');
const timerKey=$('timerLegend').querySelector('span');
const airNames=['空气温度','相对湿度','大气压力'];
const airInput=['temp','hum','press'];
const airColors=['hour','minute','press'];
const airSliders=[[-100,500,'−10 °C','50 °C'],[0,1000,'0 %','100 %'],[9500,10500,'950 hPa','1050 hPa']];
const sampleControls=all('[data-input]');
const featureIds=['','','airCard','levelCard','logCard','displayCard','powerCard','scopeCard','storeCard'];
const screenData=new ImageData(128,64);
const lastDisplay=new Uint8Array(1024);
const hwContrast=[0,8,20,48,82,126];
let locateKey='', locateId, toastId;
function notify(message) {
  clearTimeout(toastId);
  label('notice',message);
  show('notice',true);
  toastId=setTimeout(()=>show('notice',false),2350);
}
function locate() {
  if (!locateKey || o.page!==0 || o.edit || o.boot || !o.ring || o.learning || (!o.oled&&o.feedback)) {
    locateKey='';
    show('locator',false);
    return;
  }
  const [x,y]=point(hands()[locateKey]);
  $('locator').style.left=(50+x/1.5)+'%';
  $('locator').style.top=(50+y/1.5)+'%';
  show('locator',true);
}
function drawOLED() {
  fw.oled();
  let changed=false;
  for (let i=0;i<1024;i++) {
    const byte=o.oled?oledFrame[i]:0;
    if (byte===lastDisplay[i]) continue;
    changed=true;
    lastDisplay[i]=byte;
    let p=4*((i>>7)*1024 + (i&127));
    for (let j=0;j<8;j++,p+=512) {
      screenData.data[p]=209;
      screenData.data[p+1]=248;
      screenData.data[p+2]=255;
      screenData.data[p+3]=(byte&(1<<j))?255:0;
    }
  }
  if (changed) {
    $('oled').getContext('2d').putImageData(screenData,0,0);
    $('zoom').getContext('2d').putImageData(screenData,0,0);
  }
}
function meter() {
  const [a,b]=digits(), edit=!!o.edit, step=limits[o.edit], done=!o.runId;
  const background=o.runId?(o.onBreak?'休息':'专注')+(o.runId===2?'已暂停':'计时中'):'';
  show('sec',o.clock && !edit);
  show('state',!o.clock || edit);
  show('edit',o.clock || edit || done);
  show('sync',o.clock && !edit && !liveClock && !preview);
  show('twilight',o.clock && !edit && o.known);
  show('runningDetail',!o.clock && !edit);
  label('context',edit?'设置'+step[0]:o.clock?readingDate():(o.onBreak?'休息':'专注')+'倒计时');
  text(editorLabel,edit?'取消设置':o.clock?'校准时间':'调整时长');
  icon('edit',edit?'x':'edit');
  text(twilightLabel,preview?'结束预览':o.night?'预览白天':'预览夜间');
  icon('twilight',preview?'undo':o.night?'sun':'moon');
  label('a',pad(a));label('b',pad(b));label('sec',pad(o.s));
  label('state',edit?(step[4]?'1 / 2':'2 / 2'):runNames[o.runId]);
  $('a').classList.toggle('chosen',edit && o.edit!=='MIN');
  $('b').classList.toggle('chosen',o.edit==='MIN');
  $('reading').setAttribute('aria-label',o.clock ?
    a+' 时 '+b+' 分'+(edit?'':' '+o.s+' 秒') :
    a+' 分 '+b+' 秒 '+(edit?'':runNames[o.runId]));
  label('runningDetail',speed+'×');
  const source=['RTC 失联 · 待校时','时间未设',preview?(o.night?'夜间预览':'白天预览'):
    liveClock?'本机时间':'模拟时间','软件时钟'][o.rtcId];
  label('sub',edit?(o.clock?'保存后秒归零':step[4]?'下一项为休息时长':'保存后回到就绪状态'):
    o.clock?source+(background && !preview && o.known?' · '+background:''):
    (o.onBreak?'下一段专注 '+o.focus:'下一段休息 '+o.rest)+' 分钟');
  if (edit) {
    const [name,lo,hi,slot]=step;
    label('field',name);
    label('fieldRange',lo+' – '+hi+(o.edit==='HOUR'?' 时':' 分'));
    slider('adjust',lo,hi,o[slot],name);
    label('lo',pad(lo));label('hi',pad(hi));
    label('editNote','按住加减键可连续调整，也可拖动滑块');
  } else if (o.clock) {
    const auto=!o.brightness;
    select($('auto'),auto);select($('manual'),!auto);
    const name=auto?'模拟环境光':'手动亮度';
    slider('intensity',auto?0:1,auto?100:5,auto?sim.ambient:o.brightness,name);
    label('ambientLabel',name+'  '+(auto?sim.ambient+'%':o.brightness+' 档'));
    label('levelText',!o.known?'保护模式 1 档':o.night?'夜间锁定 1 档':'当前 '+o.level+' 档');
    bars.forEach((el,i)=>el.classList.toggle('on',i<o.level));
  } else {
    rates.forEach(el=>select(el,+el.dataset.speed===speed));
    label('speedNote',speed===1?'快进只影响倒计时':
      (done?'约 ':'还需约 ')+Math.ceil(o.remaining/(1000*speed))+' 秒'+(done?'完成':o.runId===2?'（已暂停）':''));
    const fast=o.runId===1 && speed===300;
    $('demo').lastChild.nodeValue=fast?'恢复正常':'快速体验';
    $('demo').title=fast?'恢复正常计时速度':'直接按 300 倍速运行当前倒计时';
  }
}
function airPanel() {
  const i=o.airView;
  const v=airValue(i);
  label('airHeading',airNames[i]);
  label('airMain',fixed(v));
  label('airUnit',units(i));
  $('airMain').parentNode.classList.toggle('wide',i===2);
  const connected=i===2?sim.bmp:sim.sht;
  label('airSource',(i===2?'BMP581':'SHT40')+' · '+(v!==null?'模拟读数':!connected?'已断开':i===2?'超量程':'校验失败'));
  text(unitLabel,o.fahrenheit?'切至 °C':'切至 °F');
  all('[data-air]').forEach((button,j)=>{
    select(button,i===j);
    label('metric'+j,metric(j));
  });
  const [lo,hi,left,right]=airSliders[i];
  label('airLow',left);label('airHigh',right);
  const setting=sim[airInput[i]];
  const edge=setting<lo||setting>hi;
  slider('airRange',lo,hi,clamp(setting,lo,hi),'模拟'+airNames[i]);
  $('airRange').setAttribute('aria-valuetext',v===null?'没有读数':metric(i)+(edge?'，超过灯环刻度':''));
  $('airRange').disabled=v===null;
  const caption=$('airRange').previousElementSibling.children[1];
  text(caption,v===null?(connected?'请取消故障模拟':'请启用传感器'):edge?'已达刻度端点':i===0&&o.fahrenheit?'输入单位为 °C':'拖动模拟数值');
}
function posePanel() {
  const r=o.roll, p=o.pitch;
  label('rollVal',o.levelOk?fixed(r)+'°':'—');
  label('pitchVal',o.levelOk?fixed(p)+'°':'—');
  const scale=42/Math.max(450,Math.hypot(r,p));
  $('drop').style.left=(50+r*scale)+'%';
  $('drop').style.top=(50-p*scale)+'%';
  show('drop',o.levelOk);
  $('bubble').classList.toggle('moving',!o.stable);
  $('bubble').setAttribute('aria-disabled',String(!o.lis));
  const zero=o.zeroSet?'相对零点':'绝对角度';
  label('poseStatus',!o.lis?'LIS3DH 已断开':!o.levelOk?'姿态无效':zero+' · '+(o.stable?'已稳定':'等待稳定'));
  label('axisReadout',o.lis?'XYZ  '+[o.x,o.y,o.z].join(' / ')+' mg':'未收到重力数据');
  $('zeroButton').disabled=!o.stable || !o.levelOk;
  label('zeroButton',o.zeroSet?'重设零点':'设为零点');
  select($('toggleKnock'),o.tapping);
  $('knock').disabled=!o.tapping || !o.lis || o.hit || o.lock || o.learning || o.chime;
  $('knock').title=o.lock?'待轻敲保护间隔结束':'注入两次相隔 280 ms 的冲击';
}
function logPanel() {
  const ready=o.memory===1;
  label('logCount',o.count);
  label('logCapacity','/ '+o.capacity+' 条');
  label('logSource','AT24C256C · '+['扫描中',o.exporting?'导出中':o.writing?'写入中':o.logEnabled?'自动记录':'已暂停','未连接','校验异常','只读保护'][o.memory]);
  label('logToggle',o.logEnabled?'暂停记录':'恢复记录');
  $('capacity').style.width=(o.capacity?o.count*100/o.capacity:0)+'%';
  const secs=Math.max(0,Math.ceil((60000*o.interval-o.sampleAge)/1000));
  label('nextLog',o.memory===4?'存储只读':!ready?'等待存储就绪':!o.logEnabled?'记录已暂停':!o.sht?'温湿度不可用':secs?'下次 '+timePair(secs):'准备写入');
  all('[data-interval]').forEach(b=>select(b,+b.dataset.interval===o.interval));
  text($('skipLog').querySelector('span'),'推进 '+o.interval+' 分');
  $('skipLog').disabled=!ready || !o.logEnabled || o.exporting || !o.sht;
}
function displayPanel() {
  select($('ringPower'),o.ring);
  select($('oledPower'),o.oled);
  label('displayLevel',(!o.known?'保护模式':o.night?'夜间模式':o.brightness?'手动亮度':'自动亮度')+' · '+o.level+' 档');
}
function renderLegend() {
  const lightFeedback=o.clock && !o.oled && o.feedback && !o.edit;
  const normal=o.clock && !o.edit && o.ring && !o.learning && !o.boot && !lightFeedback;
  show('clockLegend',normal);
  show('timerLegend',!normal);
  let key='';
  let color='minute';
  if (!o.ring) {key='灯环已关闭';color='off';}
  else if (o.boot) key='开机自检';
  else if (o.learning) key='红外学习中';
  else if (lightFeedback) {
    key=o.brightness?'预设亮度 '+o.brightness+' 档':'自动亮度';
    color=o.brightness?'hour':'minute';
  }
  else if (o.edit) {
    key=o.edit==='HOUR'?(o.a<12?'红点表示上午':'红点表示下午'):o.edit==='MIN'?'分针位置':'十位与个位';
    if (o.edit==='HOUR') color='second';
  } else if (o.page===1) {
    key=(o.onBreak?'休息':'专注')+'进度';
    color=o.runId===2?'second':o.onBreak?'hour':'minute';
  } else if (o.page===2) {
    key=airNames[o.airView]+'示值';
    color=airColors[o.airView];
    if (airValue(o.airView)===null){key='没有读数';color='second';}
  } else if (o.page===3) {
    const zero=o.roll*o.roll+o.pitch*o.pitch<=25;
    color=!o.levelOk?'second':zero?'level':'hour';
    key=!o.levelOk?'姿态无效':zero?'接近零点':'倾斜方向';
  } else if (o.page===4) {
    key=o.memory===0?'扫描存储器':o.memory!==1?'存储异常':o.logEnabled?'存储用量':'暂停记录';
    color=o.memory!==1?'second':o.logEnabled?'minute':'hour';
  } else if (o.page===5) key='亮度 '+o.level+' 档';
  else if (o.page===6) { key=o.ina===1?'电流 · 10 mA/格':'测量无效';color=o.ina!==1?'second':o.microamps<0?'minute':'hour'; }
  else if (o.page===7) { key='A 顺时针 · B 逆时针';color='hour'; }
  else if (o.page===8) { key=o.nor===1?'现场记录用量':'存储未就绪';color=o.nor!==1?'second':o.store?'minute':'hour'; }
  text(timerKey,key);timerDot.className='pip '+color;
  locate();
}
function keyLabels() {
  const step=limits[o.edit], ready=!o.runId;
  const lightLabel=up=>{
    const target=(o.brightness+(up?1:5))%6;
    return (!o.known||o.night?'预设':'切至')+(target?' '+target+' 档':'自动');
  };
  const labels=step?['减少','增加','长按 MODE 取消，30 秒无操作自动退出']:[
    [lightLabel(false),lightLabel(true),'长按 MODE 0.8 秒校时'],
    [ready?(o.onBreak?'切到专注':'切到休息'):'复位',ready?'开始':o.runId===1?'暂停':'继续',
      ready?'长按 MODE 0.8 秒调整计时时长':'切换页面后保留计时状态'],
    [['气压','温度','湿度'][o.airView],['湿度','气压','温度'][o.airView],'长按 MODE 切换 °C 和 °F'],
    ['恢复绝对值','设为零点','拖动圆盘调姿态，长按 MODE 切换轻敲翻页'],
    ['上个间隔','下个间隔','长按 MODE '+(o.logEnabled?'暂停':'恢复')+'自动记录'],
    [o.ring?'关闭灯环':'开启灯环',o.oled?'关闭屏幕':'开启屏幕','长按 MODE 同时开启灯环和屏幕'],
    ['保留','保留','长按 MODE 清零本次净能耗'],
    ['切换组率','采样一次','长按 MODE 关闭 PWM 测试输出'],
    ['上个间隔','下个间隔','长按 MODE '+(o.store?'暂停':'开启')+'现场记录']
  ][o.page];
  label('minusAction',labels[0]);
  label('modeAction',step?(step[4]?'下一项':'保存'):'切至'+nextLabels[o.page]);
  label('plusAction',labels[1]);label('hint',labels[2]);
  for (const button of keyButtons) {
    const k=button.dataset.key;
    button.classList.toggle('main',k===(o.page===1&&!o.edit?'plus':'mode'));
    if (!button.closest('.buttons')) {
      const desc=k.toUpperCase()+' · '+$(k+'Action').textContent;
      button.setAttribute('aria-label',desc);
      button.title=desc;
    }
  }
}
function panel() {
  const edit=!!o.edit;
  document.body.classList.toggle('night',!!o.night);
  document.body.style.setProperty('--sun',o.night?'.67':String(.64+.45*sim.ambient/100));
  $('oled').style.opacity=(.46+.54*Math.sqrt(hwContrast[o.level]/126)).toFixed(3);
  $('inspect').classList.toggle('screenOff',!o.oled);
  show('oledOff',!o.oled);
  for (const b of tabs) { select(b,+b.dataset.page===o.page); b.disabled=edit; }
  show('running',o.page!==1 && o.runId);
  show('meter',o.page<2);
  show('brightness',o.clock&&!edit);
  show('speed',o.page===1&&!edit);
  show('setting',edit);
  for (let i=2;i<featureIds.length;++i) show(featureIds[i],o.page===i);
  if (o.page<2) meter();
  else [airPanel,posePanel,logPanel,displayPanel,powerPanel,scopePanel,storePanel][o.page-2]();
  keyLabels();
  renderLegend();
  label('pixelInfo',o.oled?status()+' · PA0 '+o.adc:'OLED OFF');
  select($('audio'),audioOn);
  icon('audio',audioOn?'sound':'muted');
  $('audio').title=audioOn?'关闭提示音':'开启提示音';
  $('audio').setAttribute('aria-label',$('audio').title);
  if ($('inputs').open) updateInputs();
  if ($('infrared').open) updateIr();
  if ($('history').open) updateHistory();
  if ($('powerDialog').open) displaySupply();
  if ($('archiveDialog').open) updateArchive();
}
let lastView='',lastOLED='';
function paint(force=false) {
  syncSound();
  pumpExport();
  serialPoll();
  samplePower();
  const remaining=Math.ceil(o.remaining/1000);
  const marker=[o.year,o.month,o.day,o.wall,o.rtcId,o.known,o.boot,o.page,o.editId,o.runId,o.a,o.b,
    o.focus,o.rest,o.onBreak,remaining,o.brightness,o.level,o.adc,o.sht,o.bmp,o.lis,o.airView,
    o.fahrenheit,o.roll,o.pitch,o.x,o.y,o.z,o.zeroSet,o.stable,o.levelOk,o.tapping,o.memory,o.count,
    o.logEnabled,o.interval,o.logSeq,o.writing,o.exporting,o.dirty,o.ring,o.oled,o.learning,o.irLast,
    labMarker(),o.hit,o.lock,o.chime,o.feedback,o.skipPages,o.capacity,Math.floor(o.sampleAge/1000),o.learning?Math.floor(elapsed(o.learnAt)/100):0].join('|');
  if (force || marker!==lastView) {lastView=marker;panel();}
  const f=marker+'|'+Math.ceil(o.remaining*72/o.total);
  if (force || f!==lastOLED) {lastOLED=f;drawOLED();}
  if (o.page===1 && !o.edit) $('progress').style.width=(o.remaining*100/o.total)+'%';
  drawLights();
}
