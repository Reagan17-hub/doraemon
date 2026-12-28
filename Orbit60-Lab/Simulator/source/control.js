// Semantic actions are forwarded to the portable firmware; no second state machine.
let audioContext=null, audioOn=false;
const voices=new Set();
function stopSound() {
  for (const voice of voices) { voice.disconnect();voice.stop(); }
  voices.clear();
}
function syncSound() {
  if (!audioOn || !o.buzz || !o.known || o.night || !o.chime) {
    stopSound();
    lastAlert=o.buzzSeq;
    return;
  }
  if (lastAlert===o.buzzSeq || !audioContext) return;
  lastAlert=o.buzzSeq;
  const ac=audioContext;
  const length=Math.min(80-elapsed(o.buzzAt),(22*3600-o.wall)*1000-o.sub)/1000;
  if (length<=0) return;
  const osc=ac.createOscillator(),volume=ac.createGain();
  const t=ac.currentTime,edge=Math.min(.004,length/2);
  osc.frequency.value=1870;
  volume.gain.setValueAtTime(0,t);
  volume.gain.linearRampToValueAtTime(.033,t+edge);
  volume.gain.setValueAtTime(.033,t+length-edge);
  volume.gain.linearRampToValueAtTime(0,t+length);
  osc.connect(volume).connect(ac.destination);
  voices.add(osc);
  osc.onended=()=>voices.delete(osc);
  osc.start(t);osc.stop(t+length);
}
function keyClass(k,cls,on) {
  for (const el of keyButtons) if (el.dataset.key===k) el.classList.toggle(cls,on);
}
const mask=()=>[...pressed.values()].reduce((m,k)=>m|keyMasks[k],0);
function dispatchKeys(cancel=false) {
  const prior=o;
  fw.keys(mask(),+cancel);
  read();
  if (prior.edit && !o.edit && !cancel) {
    if (o.saved!==prior.saved) notify(o.rtcId===3?'已校时，本次上电有效':'已校时，秒归零');
    else if (prior.edit==='BREAK' && prior.keys===1 && !o.keys) notify('时长已更新');
  }
  if (o.page===3 && !prior.keys && o.keys===4 && !o.stable) notify('姿态稳定后再置零');
  paint(true);
}
function down(id,k) {
  if (pressed.has(id)) return;
  advance();
  pressed.set(id,k);
  keyClass(k,'is-pressed',true);
  dispatchKeys();
}
function up(id,cancel=false) {
  const k=pressed.get(id);
  if (!k) return;
  if (!cancel) advance();
  pressed.delete(id);
  if (![...pressed.values()].includes(k)) keyClass(k,'is-pressed',false);
  dispatchKeys(cancel);
}
function release() {
  if (pressed.size) {
    pressed.clear();
    dispatchKeys(true);
  }
  for (const button of keyButtons) button.classList.remove('is-over','is-pressed');
}
function use(fn) {
  release();
  advance();
  fn();
  read();
  paint(true);
}
function click(id,fn) { $(id).addEventListener('click',()=>use(fn)); }
function allClicks(selector,fn) {
  for (const el of all(selector)) el.addEventListener('click',()=>use(()=>fn(el)));
}
function displayDialog(id) {
  for (const dialog of all('dialog[open]')) if (dialog.id!==id) dialog.close();
  const el=$(id);
  if (!el.open) el.showModal();
  el.scrollTop=0;
}
function registerKeys() {
  for (const button of keyButtons) {
    const k=button.dataset.key;
    button.addEventListener('pointerdown',ev=>{
      if (ev.button!==0) return;
      ev.preventDefault();
      button.setPointerCapture(ev.pointerId);
      down(ev.pointerId,k);
    });
    button.addEventListener('pointerup',ev=>up(ev.pointerId));
    for (const type of ['pointercancel','lostpointercapture'])
      button.addEventListener(type,ev=>up(ev.pointerId,true));
    button.addEventListener('pointerenter',ev=>{ if (ev.pointerType==='mouse') keyClass(k,'is-over',true); });
    button.addEventListener('pointerleave',()=>keyClass(k,'is-over',false));
    button.addEventListener('contextmenu',ev=>ev.preventDefault());
    button.addEventListener('click',ev=>{
      if (ev.detail===0&&!pressed.size) { down('activate',k);up('activate'); }
    });
  }
  document.addEventListener('keydown',ev=>{
    if (ev.altKey || ev.ctrlKey || ev.metaKey || ev.isComposing || document.querySelector('dialog[open]:not(#screenDialog)')) return;
    if (ev.key==='Escape' && o.edit && !$('screenDialog').open) {
      ev.preventDefault();if (!ev.repeat) use(()=>act('hold'));return;
    }
    const focus=document.activeElement;
    if (['SELECT','INPUT','TEXTAREA'].includes(focus.tagName) || focus.id==='wavePlot') return;
    const k=['Enter',' '].includes(ev.key)?focus.dataset.key:
      ({'-':'minus','_':'minus','ArrowLeft':'minus','+':'plus','=':'plus','ArrowRight':'plus','m':'mode','M':'mode'})[ev.key];
    if (!k) return;
    ev.preventDefault();
    if (!ev.repeat) down(ev.code||ev.key,k);
  });
  document.addEventListener('keyup',ev=>up(ev.code||ev.key));
  window.addEventListener('blur',release);
  document.addEventListener('visibilitychange',()=>{ if (document.hidden) release();tick(); });
}
function registerControls() {
  registerKeys();
  for (const [part,control] of [['pcbReset','reset'],['pcbSerial','serialOpen'],['pcbIr','irOpen']]) {
    $(part).addEventListener('click',()=>$(control).click());
  }
  // Sensor chips are active in the built-in artwork only. A custom photo may
  // place the parts elsewhere, so the normal controls remain the common fallback.
  for (const [part,page,air] of [['pcbClimate',2,0],['pcbPressure',2,2],['pcbMemory',4],['pcbClock',0],['pcbLight',0],['pcbMeter',6],['pcbProbe',7],['pcbBuffer',7],['pcbFlash',8]]) {
    click(part,()=>{
      if (o.edit) { notify('请先完成或取消当前设置');return; }
      visit(page);
      if (page===2 && o.page===2) stepTo('airView',air,3);
      if (part==='pcbLight' && !o.page) {
        notify(o.brightness?'选择自动亮度后可调模拟环境光':'拖动亮度滑块模拟 R19 的环境光');
      }
    });
  }
  if (document.body.dataset.embed==='1' || location.hash==='#embed' ||
      new URLSearchParams(location.search).get('embed')==='1') document.body.classList.add('embedded');
  for (const dialog of all('dialog')) {
    dialog.addEventListener('close',release);
    dialog.addEventListener('click',ev=>{
      if (ev.target!==dialog) return;
      const box=dialog.getBoundingClientRect();
      if (ev.clientX<box.left || ev.clientX>box.right || ev.clientY<box.top || ev.clientY>box.bottom) dialog.close();
    });
    dialog.querySelectorAll('.close').forEach(button=>button.addEventListener('click',()=>dialog.close()));
  }
  for (const [id,which] of Object.entries({help:'guide',faces:'appearance',inspect:'screenDialog',inspectText:'screenDialog',
    reset:'resetDialog',helpReset:'resetDialog',showLog:'history'})) click(id,()=>{
      if (which==='resetDialog') {
        $('blankMemory').checked=false;
        label('restartState',o.dirty?'有设置仍待写入，立即重启会丢失这些更改。':'已写入的配置和记录会保留到刷新或关闭页面。');
      }
      displayDialog(which);
    });
  for (const [id,kind] of [['confirmReset',2],['lost',0],['unset',1]]) click(id,()=>{
    $('resetDialog').close();
    const erase=$('blankMemory').checked;
    if (erase) audioOn=false;
    stopSound();
    flushTools(erase);
    resetDevice(erase,kind,true);
    show('notice',false);
  });
  click('audio',async()=>{
    if (audioOn) { audioOn=false;stopSound();notify('已关闭到点提示音'); }
    else try {
      const Audio=window.AudioContext||window.webkitAudioContext;
      audioContext ||= new Audio();
      await audioContext.resume();
      audioOn=true;
      notify(!o.known || o.night?'提示音已开启，夜间和待校时期间保持静音':'已开启到点提示音');
    } catch { notify('浏览器暂时无法启用提示音'); }
    paint(true);
  });
  allClicks('[data-page]',el=>visit(+el.dataset.page));
  click('edit',()=>act('hold'));
  click('sync',()=>{ liveClock=true;preview=null;syncHost();notify('已同步本机时间'); });
  click('twilight',dayNight);
  click('auto',()=>brightnessTo(0));
  click('manual',()=>brightnessTo(o.brightness||o.autoLevel));
  $('intensity').addEventListener('input',ev=>use(()=>{
    if (o.brightness) brightnessTo(+ev.target.value);
    else {sim.ambient=+ev.target.value;sendLight();}
  }));
  $('adjust').addEventListener('input',ev=>use(()=>adjustTo(+ev.target.value)));
  allClicks('[data-speed]',el=>{ speed=+el.dataset.speed; });
  click('demo',()=>{
    if (o.runId===1 && speed===300) speed=1;
    else { speed=300;if (o.runId!==1) act('plus'); }
  });
  allClicks('[data-hand]',el=>{
    clearTimeout(locateId);
    locateKey=el.dataset.hand;
    locate();
    locateId=setTimeout(()=>{locateKey='';locate();},3000);
  });
  allClicks('[data-air]',el=>stepTo('airView',+el.dataset.air,3));
  click('unitButton',()=>act('hold'));
  $('airRange').addEventListener('input',ev=>use(()=>{
    sim[airInput[o.airView]]=+ev.target.value;
    sendAir();
  }));
  allClicks('[data-inputs]',()=>displayDialog('inputs'));
  allClicks('[data-sensor]',el=>{
    const k=el.dataset.sensor;
    sim[k]=!sim[k];
    if (k==='lis') sendPose();
    else sendAir();
  });
  for (const el of sampleControls) el.addEventListener('input',()=>use(()=>{
    const k=el.dataset.input;
    sim[k]=+el.value;
    if (k==='roll'||k==='pitch') sendPose();
    else sendAir();
  }));
  for (const [id,k] of [['crcError','crc'],['rangeError','invalid']]) {
    const input=$(id);
    input.addEventListener('change',()=>use(()=>{sim[k]=input.checked;sendAir();}));
  }
  click('defaultInputs',()=>{sim=defaultInputs();$('wireCase').value='0';applyInputs();});
  $('wirePanel').addEventListener('toggle',()=>wireCapture());
  $('wireCase').addEventListener('change',()=>wireCapture());
  click('centerPose',()=>{sim.roll=sim.pitch=0;sendPose();});
  click('zeroButton',()=>act('plus'));
  click('toggleKnock',()=>act('hold'));
  click('knock',()=>fw.knock());
  const bubble=$('bubble');
  function tilt(ev) {
    if (!sim.lis) return;
    const r=bubble.getBoundingClientRect();
    const x=(ev.clientX-r.left)/r.width-.5;
    const y=(ev.clientY-r.top)/r.height-.5;
    sim.roll=clamp(Math.round(450*x/.42)+(o.zeroSet?o.zeroRoll:0),-450,450);
    sim.pitch=clamp(Math.round(-450*y/.42)+(o.zeroSet?o.zeroPitch:0),-450,450);
    use(sendPose);
  }
  bubble.addEventListener('pointerdown',ev=>{
    if (ev.button!==0) return;
    ev.preventDefault();bubble.setPointerCapture(ev.pointerId);tilt(ev);
  });
  bubble.addEventListener('pointermove',ev=>{if (bubble.hasPointerCapture(ev.pointerId)) tilt(ev);});
  click('logToggle',()=>act('hold'));
  allClicks('[data-interval]',el=>stepTo('interval',+el.dataset.interval,5));
  click('skipLog',()=>{
    if (!o.logEnabled || o.memory!==1 || !o.sht) return;
    const prior=o.logSeq;
    liveClock=false;preview=null;
    fw.elapse(o.interval*60000+80,speed);
    read();
    notify(prior===o.logSeq?'已推进模拟时间，请检查采样状态':'已推进模拟时间，新增模拟记录');
  });
  click('showAll',()=>act('hold'));
  click('ringPower',()=>act('minus'));
  click('oledPower',()=>act('plus'));
  click('setLight',()=>visit(0));
}
function updateInputs() {
  for (const input of sampleControls) {
    const k=input.dataset.input;
    const suffix=({temp:' °C',hum:' %',press:' hPa',roll:'°',pitch:'°'})[k];
    label(k+'Label',fixed(sim[k])+suffix);
    range(input,+input.min,+input.max,sim[k]);
    input.disabled=!(k==='roll'||k==='pitch'?sim.lis:k==='press'?sim.bmp:sim.sht);
  }
  for (const b of all('[data-sensor]')) select(b,sim[b.dataset.sensor]);
  const frame=bytes.subarray(fw.payload(),fw.payload()+9);
  const hex=(lo,hi)=>Array.from(frame.subarray(lo,hi),n=>n.toString(16).toUpperCase().padStart(2,'0')).join(' ');
  $('crcError').checked=!!sim.crc;
  $('rangeError').checked=!!sim.invalid;
  $('crcError').disabled=!sim.sht;
  $('rangeError').disabled=!sim.bmp;
  label('packetSht',sim.sht?hex(0,3)+'  ·  '+hex(3,6):'—');
  label('packetBmp',sim.bmp?hex(6,9):'—');
  label('verdictSht',!sim.sht?'未连接，暂停写入新日志。':o.sht?'两组 CRC 均通过。':'固件拒收此帧，温湿度不可用，暂停写入新日志。');
  label('verdictBmp',!sim.bmp?'未连接，日志的气压列留空。':o.bmp?'固件读数为 '+o.press+' Pa。':'固件拒收此帧，日志的气压列留空。');
  $('verdictSht').classList.toggle('invalid',!o.sht);
  $('verdictBmp').classList.toggle('invalid',!o.bmp);
  wireCapture();
}
function tick() { advance();paint(); }
function nextFrame() {
  tick();
  const fast=pressed.size || o.chime || o.hit || (o.runId===1&&speed>1) || o.exporting || o.scope===1;
  // Self-test advances by one light every 20 ms. Read between bank changes,
  // so a short latch transition is not repeatedly sampled as an entire frame.
  const wait=o.boot ? 20-(o.stamp+8)%20 : fast?16:40;
  setTimeout(nextFrame,wait);
}
