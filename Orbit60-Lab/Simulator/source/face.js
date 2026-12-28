// Render the original artwork as an unmodified image. The configured disk is the
// coordinate system for both the LED overlay and the transparent control targets.
const board = JSON.parse($('boardConfig').textContent);
let artwork = null, selectedAsset = null, customURL = '', loadToken=0;
function geometry(record,image) {
  const w=image.naturalWidth,h=image.naturalHeight;
  const x=record.x??w/2, y=record.y??h/2, d=record.d??Math.min(w,h);
  if (![x,y,d].every(v=>Number.isFinite(v) && v>0) ||
      x-d/2 < -2 || y-d/2 < -2 || x+d/2>w+2 || y+d/2>h+2) throw Error('请核对圆心和板直径，圆形板框应位于图片内。');
  return {x,y,d,w,h};
}
function switchSkin(useBoard) {
  const active=!!(useBoard && artwork);
  $('device').classList.toggle('isBoard',active);
  $('coverChoice').setAttribute('aria-pressed',String(!active));
  $('pcbChoice').setAttribute('aria-pressed',String(active));
  $('pcbChoice').disabled=!artwork;
  $('pcbFace').hidden=!active;
  $('pcbControls').hidden=!(active && !customURL);
  $('boardHelp').hidden=!board.src;
  $('faceDescription').textContent=active ?
    (customURL ? '当前使用你选择的本地图片。' : '当前显示 PCB 正面渲染图。')+
    '灯光与屏幕来自模拟器，可直接点按板上按键。' :
    artwork ? '当前显示保护面板设计示意。切换外观不会影响运行状态。' :
    '当前显示保护面板设计示意。载入正视图后可以切换 PCB 外观。';
}
function alignFace(record,img,activate) {
  const {x,y,d,w,h}=geometry(record,img);
  const face=$('pcbFace');
  face.src=img.src;
  face.style.width=(100*w/d)+'%';
  face.style.height=(100*h/d)+'%';
  face.style.left=(50-100*x/d)+'%';
  face.style.top=(50-100*y/d)+'%';
  $('alignX').value=x;
  $('alignY').value=y;
  $('alignD').value=d;
  $('keepMargin').checked=record.margin===true;
  $('device').classList.toggle('keepMargin',record.margin===true);
  $('faceAlign').disabled=false;
  $('faceError').textContent='';
  artwork=img;
  switchSkin(activate);
}
function loadFace(config,activate) {
  const version=++loadToken;
  $('faceError').textContent='';
  if (!config.src) {
    selectedAsset=artwork=null;
    $('faceAlign').disabled=true;
    $('keepMargin').checked=false;
    $('device').classList.remove('keepMargin');
    $('pcbFace').removeAttribute('src');
    for (const id of ['alignX','alignY','alignD']) $(id).value='';
    switchSkin(false);
    return;
  }
  if (!/^data:image\/(?:png|jpeg|webp);base64,/.test(config.src) && config.src!==customURL) return;
  const img=new Image();
  img.onload=()=>{
    if (version!==loadToken) return;
    selectedAsset=img;
    $('faceAlign').disabled=false;
    try { alignFace(config,img,activate); }
    catch(e) { $('faceError').textContent=e.message; }
  };
  img.onerror=()=>{
    if (version===loadToken) $('faceError').textContent='图片无法读取，请使用有效的 PNG、JPEG 或 WebP 文件。';
  };
  img.src=config.src;
}
function initAppearance() {
  $('coverChoice').addEventListener('click',()=>switchSkin(false));
  $('pcbChoice').addEventListener('click',()=>switchSkin(true));
  $('faceUpload').addEventListener('change',ev=>{
    const file=ev.target.files[0];
    if (!file) return;
    if (!['image/png','image/jpeg','image/webp'].includes(file.type)) {
      $('faceError').textContent='请选择 PNG、JPEG 或 WebP 图片。';
      return;
    }
    if (customURL) URL.revokeObjectURL(customURL);
    customURL=URL.createObjectURL(file);
    loadFace({src:customURL},true);
  });
  $('faceAlign').addEventListener('click',()=>{
    if (!selectedAsset) return;
    try {
      alignFace({x:+$('alignX').value,y:+$('alignY').value,d:+$('alignD').value,
        margin:$('keepMargin').checked},selectedAsset,true);
    } catch(e) { $('faceError').textContent=e.message; }
  });
  $('faceClear').addEventListener('click',()=>{
    if (customURL) URL.revokeObjectURL(customURL);
    customURL='';
    $('faceUpload').value='';
    loadFace(board,!!board.src);
  });
  switchSkin(false);
  loadFace(board,new URLSearchParams(location.search).get('face')!=='cover');
}
