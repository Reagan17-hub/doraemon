'use strict';
/* Local WebGL2 renderer for the released board, in model millimetres. */
async function bootGraphics(canvas) {
 const gl=canvas.getContext('webgl2',{alpha:true,antialias:true,premultipliedAlpha:true,preserveDrawingBuffer:true});
 if(!gl||!window.DecompressionStream)throw Error('此浏览器未开启 WebGL 2 或 gzip 解码');
 await new Promise((resolve,reject)=>{
   const tag=document.createElement('script');tag.src='../Assets/mesh.js';tag.onload=resolve;tag.onerror=()=>reject(Error('缺少 Assets/mesh.js'));document.head.append(tag);
 });
 const {blocks,mats,data}=window.ORB_CAD;
 const packed=typeof Uint8Array.fromBase64==='function'?Uint8Array.fromBase64(data):(()=>{const x=atob(data),p=new Uint8Array(x.length);for(let i=0;i<x.length;i++)p[i]=x.charCodeAt(i);return p})();
 const buf=await new Response(new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
 window.ORB_CAD=null;
 function shader(type,source){
   const id=gl.createShader(type);
   gl.shaderSource(id,source);gl.compileShader(id);
   if(!gl.getShaderParameter(id,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(id));
   return id;
 }
 const vs=[
 '#version 300 es',
 'precision highp float;',
 'layout(location=0) in vec3 v;',
 'layout(location=1) in vec4 nn;',
 'layout(location=2) in vec4 place;',
 'layout(location=3) in vec2 refColor;',
 'uniform vec4 viewport;',
 'uniform vec3 X,Y,Z;',
 'uniform float delta;',
 'uniform int lamps;',
 'out vec3 pos;out vec3 norm;flat out int mat;flat out int ref;',
 'void main(){',
 'mat= int(nn.w);ref=int(refColor.x);',
 'if (lamps==1 && refColor.y>0. && mat=='+mats.findIndex(a=>a[0]==='lens')+')mat=int(refColor.y);',
 'mat2 r=mat2(place.z,place.w,-place.w,place.z);',
 'vec3 p=vec3(r*(v.xy/400.)+place.xy,v.z/2000.+delta);',
 'mat3 cam=transpose(mat3(X,Y,Z));',
 'norm=cam*vec3(r*nn.xy,nn.z)/127.;pos=cam*p;',
 'gl_Position=vec4(pos.xy*viewport.xy+viewport.zw,-pos.z/184.,1.);',
 '}'].join('\n');
 const fs=[
 '#version 300 es',
 'precision highp float;',
 'in vec3 pos;in vec3 norm;flat in int mat;flat in int ref;',
 'uniform int picked;',
 'uniform vec4 colors['+mats.length+'];',
 'uniform vec2 surface['+mats.length+'];',
 'out vec4 answer;',
 'void main(){',
 'vec4 c=colors[mat];vec2 d=surface[mat];',
 'vec3 grad=normalize(cross(dFdx(pos),dFdy(pos)));',
 'vec3 n=dot(norm,norm)>.01?normalize(norm):grad;',
 'n=n.z<0.?-n:n;',
 'vec3 key=normalize(vec3(-.58,.38,.80));vec3 belt=normalize(vec3(.65,.77,.20));',
 'float ks=max(dot(n,key),0.);float fill=max(dot(n,belt),0.);',
 'float rim=pow(clamp(1.-n.z,0.,1.),3.);',
 'float warm=pow(max(dot(n,normalize(key+vec3(0.,0.,1.))),0.),mix(170.,8.,d.x));',
 'float soft=pow(max(dot(n,normalize(belt+vec3(0.,0.,1.))),0.),17.);',
 'vec3 rgb=c.rgb*(.39+ks*.64+fill*.255)*(1.0-0.095*clamp(-pos.x/90.+pos.y/190.,-1.,1.));',
 'rgb+=vec3(1.,.96,.84)*warm*(.114+d.y*.44)+vec3(.85,.96,1.)*(soft*.215+rim*.16);',
 'rgb+=c.rgb*c.a;',
 'if(ref==picked&&ref>0)rgb=mix(rgb,vec3(1.,.74,.25),.57);',
 'answer=vec4(rgb,1.);',
 '}'].join('\n');
 const prog=gl.createProgram();gl.attachShader(prog,shader(gl.VERTEX_SHADER,vs));gl.attachShader(prog,shader(gl.FRAGMENT_SHADER,fs));
 gl.linkProgram(prog);if(!gl.getProgramParameter(prog,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(prog));
 gl.useProgram(prog); const u=n=>gl.getUniformLocation(prog,n);
 const handles=Object.fromEntries(['viewport','X','Y','Z','delta','lamps','picked'].map(k=>[k,u(k)]));
 gl.uniform4fv(u('colors[0]'),new Float32Array(mats.flatMap(([name,hex])=>[...hex.match(/../g).map(h=>parseInt(h,16)/255),({pixel:.7,amber:.5,cyan:.48,red:.3,blue:.14,tail:.06})[name]||0])));
 gl.uniform2fv(u('surface[0]'),new Float32Array(mats.flatMap(m=>m.slice(2))));
 gl.clearColor(0,0,0,0);gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);
 function store(kind,b){const id=gl.createBuffer();gl.bindBuffer(kind,id);gl.bufferData(kind,b,gl.STATIC_DRAW);return id}
 const combined=store(gl.ARRAY_BUFFER,new Uint8Array(buf));
 const elements=store(gl.ELEMENT_ARRAY_BUFFER,new Uint8Array(buf));
 const all=blocks.map(([part,vo,no,io,n,count,group])=>{
   const vao=gl.createVertexArray();gl.bindVertexArray(vao);gl.bindBuffer(gl.ARRAY_BUFFER,combined);
   function attr(i,n,t,stride,offset,divisor=0){
      gl.enableVertexAttribArray(i);gl.vertexAttribPointer(i,n,t,false,stride,offset);gl.vertexAttribDivisor(i,divisor)
   }
   attr(0,3,gl.SHORT,6,vo);attr(1,4,gl.BYTE,4,no);
   store(gl.ARRAY_BUFFER,new Float32Array(group.flat()));attr(2,4,gl.FLOAT,24,0,1);attr(3,2,gl.FLOAT,24,16,1);
   gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,elements);
   return {part,render(z=0){gl.bindVertexArray(vao);gl.uniform1f(handles.delta,z);gl.drawElementsInstanced(gl.TRIANGLES,count,gl.UNSIGNED_INT,io,group.length)}}
 });
 const planes=all.filter(b=>b.part.match(/^L/));
 if(planes.length!==6||window.ORBIT.z.length!==6)throw Error("六层数据不完整");
 const under=all.find(b=>b.part==='under');
 function render(s){
   const W=Math.round(s.w*s.dpr),H=Math.round(s.h*s.dpr);
   if(canvas.width!==W||canvas.height!==H){canvas.width=W;canvas.height=H}
   gl.viewport(0,0,W,H);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
   gl.useProgram(prog);gl.uniform4f(handles.viewport,2*s.s/s.w,2*s.s/s.h,2*s.x/s.w-1.,1.-2*s.y/s.h);
   for(const k of ['X','Y','Z'])gl.uniform3fv(handles[k],s[k]);
   gl.uniform1i(handles.lamps,+s.glass);gl.uniform1i(handles.picked,s.picked||0);
   if(s.mode==='model'){
     for(const block of all){
       const id=block.part;
       if(id==='body'||s.chips&&(id==='pcba'||id==='solder')||id==='display'&&s.glass&&s.chips)block.render()
     }
   }else if(s.mode==='stack'){
     for(const layer of planes){
       const num=+layer.part[1];
       if(s.deck&&s.deck!==num)continue;
       const z=s.deck?0:(3.5-num)*18;
       const m=window.ORBIT.z[num-1];
       under.render(z-(s.Z[2]>=0?.075:-.075));layer.render(z-m);
     }
   }
   gl.bindVertexArray(null)
 }
 return render
}

const $=id=>document.getElementById(id),qsa=s=>[...document.querySelectorAll(s)],esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const {items,nets}=window.ORBIT,ref=name=>items.find(p=>p.r===name);
const stage=$('stage'),glcan=$('gl'),art=$('art'),plane=$('plane'),tip=$('tip'),q=$('query');
const labels=['L1 · 顶层信号','L2 · GND 地平面','L3 · 3.3 V 电源面','L4 · V5P 电源面','L5 · GND 地平面','L6 · 底层信号'];
const s={mode:'model',chips:true,glass:true,picked:0,zoom:1,dx:0,dy:0,deck:0,spin:0,elev:0,tilt:0,x:0,y:0,s:1,dpr:1};
let part=null,active='',draw3=null,no3=false,frame=0,netDirty=false;
const commands=['J5','U13','U14','U15','U1','J1','J4','D1','TP1'];
const callout={
 U1:'48 MHz。PA8 驱动灯环，PA0 读取光敏分压，PB0 控制提示音。',U2:'R3 为 56.0 kΩ，典型限流约 469 mA。蜂鸣时固件先限制灯环负载。',U3:'V5P 降至 3.3 V，给主控、时钟、显示和蜂鸣器供电。',U4:'I²C 地址 0x68。5 至 12 脚按器件手册接地。CR1220 只给 U4 备电。',U5:'将 3.3 V 逻辑信号转换为 5 V 灯链输入。R10 接首颗灯的 4 脚。',J1:'5 V 供电专用。数据线未接，CC1、CC2 各自通过 5.1 kΩ 下拉。',J2:'正面从左到右为 GND、3V3、SCL、SDA。可选屏幕需要单独核对针序和高度。',J3:'正面从下到上为 VTREF、SWDIO、GND、SWCLK、NRST。1 脚仅用于检测目标电压。',D1:'12 点方向的首颗灯。数据从左侧 4 脚 DIN 进入，按器件封装顶视编号核对。',D60:'链尾的 2 脚 DOUT 有意留空，无回接。',BT1:'正极朝丝印 +。使用一次性 CR1220，电路不对电池充电。',R19:'PA0 电压随光照增加而升高。安装时避开灯环直射。',BZ1:'1 脚为正极接 3.3 V，2 脚由 Q1 下拉。注意壳体的极性标志。',SW1:'降低亮度、切换计时阶段或减小编辑值。',SW2:'短按切换页面，长按 0.8 秒执行当前页的附加功能。',SW3:'提高亮度、启动计时或增加编辑值。'};
Object.assign(callout,{
 U6:'SHT40，I²C2 地址 0x44。按厂图只保留四角焊盘，中央不开锡膏窗。感测口避开助焊剂和涂覆。',
 U7:'BMP581，I²C2 地址 0x46。10 个焊盘、一个连续阻焊窗。检查 1 脚方向和顶面通气孔。',
 U8:'LIS3DH 加速度计。先完成六面校验，再装屏。板面 X 向右，Y 向上。',
 U9:'32 KiB I²C EEPROM，存储设置与短日志。另有 U14 用于长期记录。',
 U10:'TSOP38238 红外接收器，接 PA1。三维视图采用弯脚安装姿态，透镜朝向面板外。',
 U11:'CH340N 将 USB 数据转换为 115200 波特串口。下载固件请用 J3 的 SWD。',
 U12:'TXU0202 转换主板与串口桥的逻辑电平。两侧共地，不提供电气隔离。',
 U13:'INA226，I²C2 地址 0x40。IN+、IN− 独立接到 R29 两端，VBUS 在负载侧。J4 的独立供电不计入读数。',
 U14:'W25Q128JVSIQ，16 MiB SPI NOR。使用 208 mil 宽体，注意与 U9、U15 的 150 mil 窄体区分。',
 U15:'MCP6002 双通道跟随器。每路 100 kΩ + 100 kΩ 分压，缓冲后经 1 kΩ、10 nF 接入 ADC。两路顺序采样。',
 J4:'电脑数据口，115200 8N1。HOST5 仅给串口侧供电。主板从 J1 独立供电。',
 J5:'1 至 6 脚从上往下分别是地、A、B、地、方波和滤波。仅接共地 0 至 5 V 输入。断电后接 5→2、6→3 做回环，不允许向输出脚施加电压。',
 R29:'U2 之后的 100 mΩ 分流器。V5_SW 进入 1 端，V5P 从 2 端输出。两个采样端各串联 10 Ω，C43 滤波。',
 R35:'33 Ω 靠近 PA5，至 U14 的时钟路径全程在顶层。选择下方 SPI_CLK 或 MEM_CLK 可看串阻前后的走线。'
});
function notes(p){
 if(callout[p.r])return callout[p.r];
 if(p.r.startsWith('TP'))return '背面裸露的圆形测试点，无锡膏。测量电源电压时以 TP2 为地，不从测试点向板内供电。';
 if(p.r[0]==='F')return '顶面定位标记。1 mm 铜盘、2 mm 阻焊开窗、无孔、无网、无锡膏。';
 if(p.pair&&p.r[0]==='D')return '从 12 点起顺时针 '+((+p.r.slice(1)-1)*6)+'°。1 脚 VDD，2 脚 DOUT，3 脚 GND，4 脚 DIN。';
 if(p.pair)return '每颗 RGB 灯配有一颗本地旁路电容，位号印在背面，器件装在正面。';
 return ''
}
function current(){
 s.picked=part?items.indexOf(part)+1:0;
 $('quick').innerHTML=commands.map(r=>'<button '+(part?.r===r?'class="on"':'')+' data-ref="'+r+'">'+r+'</button>').join('');
 if(!part){
   $('detail').innerHTML='<div class="title"><h1>Ø 150</h1><span>六层实验时钟</span></div><p class="pn">255 个器件 · 123 个网络 · 388 个过孔</p><p class="sub">从上方输入位号，或点选板上的器件。选择引脚旁的网络名称，可查看对应走线和连接点。</p><div class="path"><a class="pill" href="../Footprints/index.html">封装核对 ↗</a><button class="pill" data-set="all">浏览全部位号</button><button class="pill" data-set="tp">背面测试点</button><button class="pill" data-set="f">定位点</button></div>';
 }else{
   const p=part, pins=new Map();
   for(const pin of p.pins){
     const label=pin[1]||'NC';
     if(!pins.has(label))pins.set(label,new Set());pins.get(label).add(pin[0])
   }
   const selected=active&&nets[active],netparts=selected?items.filter(r=>r.pins.some(pin=>pin[1]===active)):[];
   const total=selected?selected.lines.reduce((v,t)=>v+Math.hypot(t[1]-t[3],t[2]-t[4]),0):0;
   const grid=[['封装',p.package],['位置 X  /  Y',p.x.toFixed(2)+'  /  '+p.y.toFixed(2)+' mm'],['装配 / 角度',p.mount+'  /  '+p.a+'°']];
   if(p.code)grid.unshift(['立创料号',p.code],['库存快照',p.availability==='lot'?'需另询小批':p.stock?'普通 '+Number(p.qty).toLocaleString('zh-CN')+' 颗':'普通渠道待补'],['焊盘依据',p.local?'按厂图改盘':'原库铜盘']);
   const chipvol=p.val&&p.val!==p.part?p.val+'  ·  ':'';
   $('detail').innerHTML='<div class="title"><h1>'+p.r+'</h1><span>'+esc(p.label)+'</span><button class="exit" data-close aria-label="清空选择">×</button></div><div class="pn">'+esc(chipvol+p.part)+'</div><dl class="stats">'+grid.map(([a,b])=>'<dt>'+a+'</dt><dd>'+esc(b)+'</dd>').join('')+'</dl><p class="sub">'+esc(notes(p))+'</p><div class="path"><button class="pill" data-spot>居中放大</button>'+(p.pair?'<button class="pill" data-ref="'+p.pair+'">配对 '+p.pair+'</button>':'')+(p.code?'<a class="pill" href="../Footprints/index.html#'+p.r+'">对照焊盘 ↗</a><a class="pill" target="_blank" rel="noopener" href="'+esc(p.shop)+'">立创商城 ↗</a>':'')+(p.sheet?'<a class="pill" target="_blank" href="../Schematic/Orbit60Lab-Schematic.pdf#page='+p.sheet+'">原理图 P'+p.sheet+' ↗</a>':'')+'</div>'+
   (p.pins.some(pin=>pin[1])?'<h2>引脚 / 网络</h2><div class="netlist">'+[...pins].map(([net,nums])=>'<button data-net="'+esc(net)+'" class="'+(net===active?'on':'')+'" '+(net==='NC'?'disabled':'')+'><small>'+esc([...nums].join('·'))+'</small>'+esc(net)+'</button>').join('')+'</div>':'')+
   (selected?'<button id="fitnet" data-fit>显示完整走线 ↗</button><h2>'+esc(active)+'　·　'+netparts.length+' 个位号</h2><div class="sub">'+selected.lines.length+' 段线 · '+total.toFixed(2)+' mm · '+selected.vias.length+' 个过孔<br>线长为线段之和，未计铺铜与过孔深度。</div><div class="chain">'+netparts.map(i=>'<button data-ref="'+i.r+'">'+i.r+'</button>').join('')+'</div>':'')
 }
 if(s.mode==='stack'){
   $('legend').innerHTML='<h2>叠层顺序</h2>'+labels.map((label,i)=>'<button class="line" data-deck="'+(i+1)+'" style="width:100%"><span><i style="background:'+(i>0&&i<5?'#be7750':'#dea64a')+'"></i>'+label+'</span><b>'+(i>0&&i<5?'15.2':'35')+' μm</b></button>').join('')+'<p class="sub">俯视以正面为准。分解视图放大了层间距，单层取自实际 Gerber。</p>';
 }else{
   $('legend').innerHTML='<h2>'+(active?'网络高亮':'查看提示')+'</h2>'+(active?'<div class="line"><span><i style="background:#de8e29"></i>顶面走线与焊盘</span><b>L1</b></div><div class="line"><span><i style="background:#299f9d"></i>底面走线与焊盘</span><b>L6</b></div><p class="sub">圆环为过孔。相反面的走线以虚线显示。内层与大面积铺铜请切换到六层分解查看。</p>':'<p class="sub">'+(s.mode==='model'?'当前带屏效果采用配套固件在 10:09:36 的画面。关闭板载器件查看裸板。':'正面与背面均按成品观察。背面视图左右翻转，坐标仍从正面读取。')+'</p>')+'<p class="sub">坐标原点在板心，+X 向右，+Y 指向 J1。对应生产坐标为 X、Y 各加 75 mm。</p>'
 }
 traceMenu();netDirty=true;schedule()
}
function search(which){
 let text=q.value.trim().toUpperCase();
 let results=items.filter(a=>[a.r,a.label,a.code,a.package,a.part,a.val,...a.pins.map(p=>p[1])].join(' ').toUpperCase().includes(text));
 if(which==='tp'||which==='f')results=items.filter(a=>a.r.startsWith(which.toUpperCase()));
 if(text)results.sort((a,b)=>score(a)-score(b));
 function score(a){return a.r===text?-4:a.code===text?-3:a.r.startsWith(text)?-2:a.pins.some(p=>p[1]===text)?-1:0}
 $('matches').hidden=!which&&!text;
 $('matches').innerHTML='<em>'+results.length+' 项'+(results.length?'　/　回车选择第一项':'　换个关键词试试')+'</em>'+results.map(a=>'<button data-ref="'+a.r+'"><strong>'+a.r+'</strong><span>'+esc(a.label+'　'+(a.val||a.part))+'</span></button>').join('');
 $('matches').scrollTop=0;
}
function select(r,focus=false,keep=false,preserveTour=false){
 if(!preserveTour)tour=step=-1;
 part=ref(r)||null;const old=active;
 if(!keep||!part?.pins.some(a=>a[1]===old))active='';
 q.value='';$('matches').hidden=true;
 if(!part){current();options();return}
 const tp=part.r.startsWith('TP');
 if(tp&&s.mode!=='rear')set('rear');
 else if(s.mode==='stack'||s.mode==='rear'&&part.pins.every(a=>a[4]===1))set('face');
 else if(s.mode==='model'){s.chips=true;if(s.glass&&['U8','C32','C33','C34','R20','R21','SW4'].includes(part.r))s.glass=false;if(s.Z?.[2]<0&&part.pins.every(a=>a[4]===1))home()}
 current();options();
 if(focus||s.zoom>1.25)spot();
 if(innerWidth>900)document.querySelector('aside').scrollTop=0;
 else if(stage.getBoundingClientRect().bottom<120)stage.scrollIntoView({block:'start'});
}
function set(mode){
 if(mode==='model'||mode==='stack'){tour=step=-1;}
 if(no3&&mode==='model')mode='face';
 s.mode=mode;if(mode==='stack')s.deck=no3?1:0;
 if(!['face','rear'].includes(mode))active='';
 qsa('#tabs button').forEach(b=>{b.classList.toggle('on',b.dataset.mode===mode);b.setAttribute('aria-pressed',String(b.dataset.mode===mode))});
 const flat=mode==='face'||mode==='rear'||(mode==='stack'&&no3);
 if(flat)art.src='../Assets/'+(mode==='stack'?'L'+s.deck:mode)+'.svg';
 else needGraphics();
 plane.hidden=!flat;glcan.hidden=flat;
 $('wait').hidden=flat||!!draw3;
 $('options').hidden=mode!=='model';$('layers').hidden=mode!=='stack';
 $('hint').textContent=flat?'拖动平移  ·  滚轮缩放  ·  点选元件':mode==='stack'?'拖动旋转 · 选择单层可俯视':'拖动旋转 · 滚轮缩放 · 点选器件';
 if(no3)$('hint').textContent='当前使用二维图层';
 home();options();current()
}
function options(){
 qsa('[data-option]').forEach(b=>{b.classList.toggle('on',s[b.dataset.option]);b.setAttribute('aria-pressed',String(s[b.dataset.option]))});
 qsa('[data-deck]').forEach(b=>{const on=(+b.dataset.deck||0)===s.deck;b.classList.toggle('on',on);b.setAttribute('aria-pressed',String(on))});
}
function home(){
 const is3=s.mode==='model',pile=s.mode==='stack'&&!s.deck;
 Object.assign(s,{zoom:1,dx:0,dy:0,spin:is3?-.33:pile?.28:0,elev:is3?-.43:pile?-1.15:0,tilt:is3?-.12:0});schedule();
}
function schedule(){if(!frame)frame=requestAnimationFrame(update)}
function basis(){
 const cos=Math.cos,sin=Math.sin,ex=cos(s.elev),ey=sin(s.elev),sx=cos(s.spin),sy=sin(s.spin),ax=cos(s.tilt),ay=sin(s.tilt);
 s.X=[sx*ax-sy*ey*ay,-sy*ex,sx*ay+sy*ey*ax];
 s.Y=[sy*ax+sx*ey*ay,sx*ex,sy*ay-sx*ey*ax];
 s.Z=[-ex*ay,ey,ex*ax];
}
function project(x,y,z=0){
 if(s.mode==='rear')x=-x;
 const dot=b=>b[0]*x+b[1]*y+b[2]*z;
 return [s.x+s.s*dot(s.X),s.y-s.s*dot(s.Y),dot(s.Z)]
}
function screen(p){
 if(s.mode!=='model')return project(p.x,p.y);
 return project(p.x,p.y,s.chips?(p.r==='J2'&&s.glass?12.4:p.size[5]):1.61)
}
function spot(){
 if(!part)return;
 if(s.mode==='stack')set('face');
 if(s.mode==='model'&&s.Z?.[2]<0)home();
 s.zoom=Math.max(s.zoom,part.r==='U1'||part.r==='U4'||part.r==='J1'||part.r==='BT1'?5.6:7.6);
 s.dx=0;s.dy=0;measures();
 const [x,y]=screen(part);s.dx=(s.w/2-x)/s.w;s.dy=(s.h/2-y)/s.h;schedule();
}
function measures(){
 basis();s.w=stage.clientWidth;s.h=stage.clientHeight;s.dpr=Math.min(2,Math.max((s.w<1550&&s.h<1100)?1.5:1,devicePixelRatio||1));
 const pile=s.mode==='stack'&&!s.deck;const base=Math.max(.4,Math.min((s.w-(pile?42:28))/158,(s.h-92)/(pile?162:155)));
 s.s=base*s.zoom;s.x=s.w*(.5+s.dx);s.y=s.h*(.5+s.dy)+11;
}
function netSVG(){
 const group=nets[active];let out='';
 if(group){
  const flip=s.mode==='rear',l=flip?2:1,opp=l===1?2:1;
  out='<g transform="scale('+(flip?-1:1)+' -1)"><circle cx="0" cy="0" r="75" fill="#061313" opacity=".56"/>';
  for(const side of [opp,l])for(const [L,x,y,u,v,w]of group.lines)if(L===side)out+='<line x1="'+x+'" y1="'+y+'" x2="'+u+'" y2="'+v+'" stroke-width="'+Math.max(w,.36)+'" stroke-linecap="round" stroke="'+(L===1?'#ffb643':'#40ebd7')+'" '+(L!==l?'stroke-dasharray="0.65 0.35" opacity=".8"':'')+'/>';
  for(const r of items)for(const [pn,name,x,y,L,oval,w,h,t]of r.pins)if(name===active){
    out+='<g transform="translate('+x+' '+y+') rotate('+t+')" fill="'+(L===2?'#4af2dc':'#ffbd53')+'" stroke="#fff1c6" stroke-width=".08">'+(oval?'<rect x="'+(-w/2)+'" y="'+(-h/2)+'" width="'+w+'" height="'+h+'" rx="'+(Math.min(w,h)/2)+'"/>':'<rect x="'+(-w/2)+'" y="'+(-h/2)+'" width="'+w+'" height="'+h+'"/>')+'</g>';
  }
  for(const [x,y]of group.vias)out+='<circle cx="'+x+'" cy="'+y+'" r=".34" stroke="#f9ffef" stroke-width=".18" fill="#0f2828"/>';
  out+='</g>';
 }
 $('wires').innerHTML=out;netDirty=false
}
function marker(){
 const font='font-size="12" fill="#102524"';
 if(s.mode==='stack'){
   if(s.deck){tip.innerHTML='';return}
   tip.innerHTML=labels.map((label,i)=>{
     const [x,y]=project(72,0,(2.5-i)*18);
     const u=Math.min(s.w-51,x+29);
     return '<path d="M'+x+','+y+'H'+u+'" stroke="#dff4e7"/><rect x="'+u+'" y="'+(y-10)+'" width="34" height="20" rx="6" fill="#d6f4e7"/><text x="'+(u+17)+'" y="'+(y+4)+'" text-anchor="middle" '+font+'>L'+(i+1)+'</text>'
   }).join('');return
 }
 if(!part||s.mode==='model'&&s.Z[2]<0&&part.pins.every(q=>q[4]!==12)){tip.innerHTML='';return}
 let [x,y]=screen(part);const box=part.size;
 let r=Math.max(7,Math.min(62,Math.max(box[3]-box[0],box[4]-box[1])*s.s*.62+3));
 const toRight=x<s.w-132,pathLen=r+18,dy=y>122?-1:1;
 const u=x+(toRight?1:-1)*pathLen,b=y+dy*pathLen,w=part.r.length*8+21;
 const l=toRight?u:u-w;
 tip.innerHTML='<g stroke="#ffcf73" fill="none" stroke-width="1.6"><circle cx="'+x+'" cy="'+y+'" r="'+r+'"/><path d="M'+(x+(toRight?1:-1)*r*.707)+' '+(y+dy*r*.707)+'L'+u+' '+b+'"/></g><rect fill="#ffcf73" x="'+l+'" y="'+(b-12)+'" rx="5" width="'+w+'" height="24"/><text '+font+' x="'+(l+w/2)+'" y="'+(b+4)+'" text-anchor="middle">'+part.r+'</text>'
}
function update(){
 frame=0;measures();
 if(!plane.hidden){
   const size=s.s*150;
   Object.assign(plane.style,{width:size+'px',height:size+'px',left:s.x-size/2+'px',top:s.y-size/2+'px'});
   if(netDirty)netSVG()
 }else if(draw3)draw3(s);
 marker();
 const name=s.mode==='model'?s.chips?s.glass?'3D  ·  选配屏幕':'3D  ·  板载器件':'3D  ·  裸板':s.mode==='stack'?s.deck?labels[s.deck-1]:'L1 - L6  ·  分解':s.mode==='rear'?'背面  ·  GERBER':'正面  ·  GERBER';
 $('stageName').textContent=name+'   /   '+s.zoom.toFixed(1)+'×'
}
function zoom(factor,x=s.w/2,y=s.h/2){
 const z=Math.max(.6,Math.min(24,s.zoom*factor)),f=z/s.zoom;
 s.dx+=(x-s.x)*(1-f)/s.w;s.dy+=(y-s.y)*(1-f)/s.h;s.zoom=z;schedule()
}
function pick(mx,my){
 if(s.mode==='stack')return;
 const rear=s.mode==='rear'||s.mode==='model'&&s.Z[2]<0;
 let best=null,cost=Infinity;
 for(const a of items){
   if(a.r.startsWith('TP')&&!rear||rear&&a.r[0]==='F')continue;
   const pinOnly=rear&&a.pins.every(p=>p[4]===1);
   const [x,y]=screen(a),d=Math.hypot(x-mx,y-my);
   const w=a.size[3]-a.size[0],h=a.size[4]-a.size[1];
   let c=d/Math.max(9,Math.hypot(w,h)*.47*s.s);
   if(pinOnly)continue;
   for(const p of a.pins)if(!rear||p[4]!==1){
      const [u,v]=project(p[2],p[3],s.mode==='model'?1.606:0);
      c=Math.min(c,Math.hypot(u-mx,v-my)/Math.max(6,Math.max(p[6],p[7])*s.s*.55));
   }
   if(s.mode==='model'&&s.chips&&s.glass&&s.Z[2]>.25){const [xx,yy]=project(0,14,13.4);if(Math.hypot(mx-xx,my-yy)<12.3*s.s){best='J2';break}}
   if(c<1.25&&c<cost){best=a.r;cost=c}
 }
 if(best)select(best,false,!!active);else select(null)
}

// All highlighted geometry comes from the PCB snapshot. The captions describe the signal path.
const routes=[
 ['双路 A',[
 ['J5','PROBE_A','J5.2 接入低频信号，D69 靠近插针。'],
 ['R36','DIV_A','R36、R37 各 100 kΩ，理想低阻源输入减半。'],
 ['U15','BUF_A','U15 的 A 路作电压跟随器，输出接回反相端。'],
 ['U1','ADC_A','R40 和 C47 滤波后进入 PA2，整个通道沿 L1 走线。']]],
 ['双路 B',[
 ['J5','PROBE_B','J5.3 输入，D70 静电防护。仅限已供电的低压共地电路。'],
 ['R38','DIV_B','R38、R39 各 100 kΩ。信号源内阻会改变分压。'],
 ['U15','BUF_B','U15 第 7 脚送出 B 路缓冲信号。'],
 ['U1','ADC_B','R41 和 C48 后进入 PA3。与 A 路依次采样。']]],
 ['PWM 回环',[
 ['U1','LAB_PWM','PB1 使用 TIM3 CH4。输出经 R42、R43 分成两路。'],
 ['J5','SQUARE','J5.5 原始方波。断电后用跳线将 5 脚接到 2 脚。'],
 ['J5','SMOOTH','J5.6 滤波输出。另用跳线将 6 脚接到 3 脚。输出均只接高阻负载。'],
 ['U1','ADC_A','上电并开启回环测试，A 路观察方波。'],
 ['U1','ADC_B','B 路观察低通后的充放电。外部跳线未画在 PCB 铜层。']]],
 ['电源计量',[
 ['J1','VBUS','J1 提供受控的 5 V 直流输入。TP3 量输入端。'],
 ['U2','V5_SW','U2 限流后到 R29 第 1 脚。'],
 ['R29','V5P','第 2 脚送往负载。L4 铺铜分配电流，TP1 量电压。'],
 ['U13','IS_P','R30 从分流器正端独立取样到 IN+。'],
 ['U13','IS_N','R31 对应低电位端，C43 跨 IN+ 和 IN−。'],
 ['U13','SDA2','从地址 0x40 读取。U13 的电压输入接 V5P。']]],
 ['SPI 存储',[
 ['U1','MEM_CS','PA4 选中 U14，R32 保持复位期间不选中。'],
 ['U1','SPI_CLK','PA5 输出时钟，先经过近端 R35。'],
 ['U14','MEM_CLK','R35 到 U14 第 6 脚保持在顶层。'],
 ['U14','MEM_DI','PA7 发往闪存 DI，保持在顶层。'],
 ['U1','MEM_DO','闪存 DO 返回 PA6。两个过孔之间在底层走线。']]],
 ['USB 串口',[
 ['J4','USB_P','J4 可翻转，D+ 的两面触点并联。'],
 ['D66','USB_N','D− 与 D+ 同过低电容防护器件，至 CH340N。'],
 ['U11','HOST_TX','电脑发送时，串口桥输出 5 V 域信号。'],
 ['U12','MCU_RX','经 U12 转换至 3.3 V 域的 PA10。'],
 ['U1','MCU_TX','PA9 回传给电平转换器。'],
 ['U12','HOST_RX','串口桥接收。J1、J4 两侧只共地。']]],
 ['60 颗灯',[
 ['U1','PIX_OUT','PA8 定时器输出，源端串联 R8。'],
 ['U5','PIX_IN','输入下拉防止上电毛刺。'],
 ['U5','PIX_BUF','U5 把数据电平转换为 5 V。'],
 ['D1','LED00','串联 R10 后到 12 点位置 D1。'],
 ...Array.from({length:59},(_,i)=>['D'+(i+2),'LED'+String(i+1).padStart(2,'0'),'从 D'+(i+1)+' 第 2 脚到 D'+(i+2)+' 第 4 脚。'+(i===58?'D60 的输出悬空。':'顺时针级联。')])]]
];
let step=-1,tour=-1;
function traceMenu(){
 const now=routes[tour],list=now?.[1],here=list?.[step];
 $('paths').innerHTML='<div class="labelrow"><strong>沿信号找器件</strong>'+(now?'<button data-end>收起 ×</button>':'<small>按段高亮</small>')+'</div><div id="routebuttons">'+routes.map(([name],i)=>'<button data-tour="'+i+'" aria-pressed="'+(i===tour)+'">'+name+'</button>').join('')+'</div>'+
 (now?'<div id="walk"><div><button data-dir="-1" aria-label="上一步" '+(step===0?'disabled':'')+'>←</button><b>'+esc(here[1])+'</b><small>'+(step+1)+' / '+list.length+'</small><button data-dir="1" aria-label="下一步" '+(step+1===list.length?'disabled':'')+'>→</button></div><p aria-live="polite">'+esc(here[2])+'</p></div>':'');
}
function fitNet(){
 const z=nets[active];if(!z)return;
 let ps=items.flatMap(r=>r.pins.filter(p=>p[1]===active).map(p=>[p[2],p[3]]));
 for(const p of z.lines)ps.push([p[1],p[2]],[p[3],p[4]]);
 if(!ps.length)return;
 const x=ps.map(v=>v[0]),y=ps.map(v=>v[1]),l=Math.min(...x),b=Math.min(...y),r=Math.max(...x),t=Math.max(...y);
 home();measures();
 s.zoom=Math.max(1,Math.min(9,(s.w-64)/((r-l+12)*s.s),(s.h-103)/((t-b+12)*s.s)));measures();
 const [u,v]=project((r+l)/2,(b+t)/2);
 s.dx=(s.w/2-u)/s.w;s.dy=(s.h/2-v)/s.h;schedule()
}
function trace(i,k){
 const here=routes[i]?.[1]?.[k];if(!here)return;
 const [r,n]=here;if(!nets[n]||!ref(r).pins.some(v=>v[1]===n))throw Error('缺少对应网络 '+n);
 tour=i;step=k;
 if(!['face','rear'].includes(s.mode)||s.mode==='rear')set('face');
 select(r,false,false,true);active=n;current();fitNet();
 if(innerWidth>900)document.querySelector('aside').scrollTop=0;
}
function layer(k){
 if(s.mode!=='stack')set('stack');
 s.deck=no3&&!k?1:k;
 if(no3)art.src='../Assets/L'+s.deck+'.svg';
 home();current();options()
}

document.addEventListener('click',e=>{
 const b=e.target.closest('button');if(!b)return;const d=b.dataset;
 if(d.tour!==undefined){trace(+d.tour,0);return}
 if(d.dir){trace(tour,step+Number(d.dir));return}
 if(d.end!==undefined){tour=step=-1;select(null);home();return}
 if(d.fit!==undefined){fitNet();return}
 if(d.mode){set(d.mode);return}
 if(d.ref){select(d.ref,false,!!b.closest('.chain'));return}
 if(d.net){
   tour=step=-1;
   const next=d.net===active?'':d.net;
   if(s.mode==='model'||s.mode==='stack')set(part.r.startsWith('TP')?'rear':'face');
   active=next;current();return
 }
 if(d.close!==undefined){select(null);home();return}
 if(d.set){
   q.value=d.set==='all'?'':d.set.toUpperCase();search(d.set);q.focus();return
 }
 if(d.spot!==undefined){spot();if(innerWidth<=900)stage.scrollIntoView({block:'center'});return}
 if(d.deck){layer(+d.deck||0);return}
 if(d.option){
   s[d.option]=!s[d.option];
   if(!s.chips&&d.option==='chips')s.glass=false;
   if(s.glass)s.chips=true;options();schedule();return
 }
 if(!d.view)return;
 if(d.view==='up')zoom(1.32);
 if(d.view==='down')zoom(1/1.32);
 if(d.view==='home')home();
 if(['front','back'].includes(d.view)){
   if(no3&&s.mode==='stack'){layer(d.view==='front'?1:6);return}
   if(plane.hidden){home();s.spin=s.elev=0;s.tilt=d.view==='front'?0:Math.PI;schedule()}
   else{const old=active;set(d.view==='front'?'face':'rear');active=old;current()}
 }
});
q.addEventListener('input',()=>search());
q.addEventListener('keydown',e=>{
 if(e.key==='Enter'){e.preventDefault();const b=$('matches').querySelector('[data-ref]');if(b&&!$('matches').hidden){select(b.dataset.ref);q.blur()}}
 if(e.key==='Escape'){q.value='';search();q.blur();e.stopPropagation()}
 if(e.key==='ArrowDown'){e.preventDefault();$('matches').querySelector('button')?.focus()}
});
window.addEventListener('keydown',e=>{
 if(e.target===q||e.metaKey||e.ctrlKey||e.altKey)return;
 if(e.key==='/'){q.focus();q.select();e.preventDefault()}
 if(e.key==='0')home();
 if(e.key==='+'||e.key==='=')zoom(1.32);
 if(e.key==='-')zoom(1/1.32);
 if(e.key==='Escape'){q.value='';search();select(null);home()}
 if(e.target===stage&&e.key.startsWith('Arrow')){
   const x=(e.key==='ArrowRight')-(e.key==='ArrowLeft'),y=(e.key==='ArrowDown')-(e.key==='ArrowUp');
   if(plane.hidden){s.elev+=y*.10;s.tilt+=x*.12}else{s.dx+=x*.03;s.dy+=y*.03}
   e.preventDefault();schedule()
 }
});
const down=new Map();let moved=false,distance=0;
function gap(){const [a,b]=[...down.values()];return Math.hypot(a[0]-b[0],a[1]-b[1])}
stage.addEventListener('contextmenu',e=>e.preventDefault());
stage.addEventListener('pointerdown',e=>{
 if(e.button!==0&&e.button!==2)return;
 stage.setPointerCapture(e.pointerId);
 if(!down.size)moved=false;
 down.set(e.pointerId,[e.clientX,e.clientY,e.clientX,e.clientY]);
 if(down.size===2){moved=true;distance=gap()}
 stage.classList.add('moving')
});
stage.addEventListener('pointermove',e=>{
 const prev=down.get(e.pointerId);if(!prev)return;
 const dx=e.clientX-prev[0],dy=e.clientY-prev[1];
 if(Math.hypot(e.clientX-prev[2],e.clientY-prev[3])>3)moved=true;
 prev[0]=e.clientX;prev[1]=e.clientY;
 if(!moved)return;
 if(down.size===2){
   const next=gap();if(distance>2)zoom(next/distance);
   distance=next;s.dx+=dx*.5/s.w;s.dy+=dy*.5/s.h;
 }else if(!plane.hidden||e.shiftKey||e.buttons===2){s.dx+=dx/s.w;s.dy+=dy/s.h}
 else{s.tilt+=dx*.009;s.elev+=dy*.009}
 schedule()
});
for(const t of ['pointerup','pointercancel','lostpointercapture'])stage.addEventListener(t,e=>{
 if(!down.has(e.pointerId))return;
 down.delete(e.pointerId);
 if(!down.size)stage.classList.remove('moving');
 if(!moved&&t==='pointerup'&&e.button===0){const r=stage.getBoundingClientRect();pick(e.clientX-r.x,e.clientY-r.y)}
});
stage.addEventListener('wheel',e=>{
 e.preventDefault();const r=stage.getBoundingClientRect();
 zoom(Math.exp(-Math.max(-275,Math.min(275,e.deltaY))*.0016),e.clientX-r.left,e.clientY-r.top)
},{passive:false});
new ResizeObserver(schedule).observe(stage);
let started=false;
function needGraphics(){
 if(started||no3)return;
 started=true;
 bootGraphics(glcan).then(render=>{if(no3)return;draw3=render;$('wait').hidden=true;schedule()}).catch(fallback);
}
function visit(){
 tour=step=-1;part=null;active="";q.value="";$("matches").hidden=true;
 const tag=location.hash.slice(1),r=tag.toUpperCase();
 if(/^L[1-6]$/.test(r)){set('stack');layer(Number(r[1]));return}
 if(/^PATH[0-6]$/.test(r)){set('face');trace(+r[4],0);return}
 const state=tag.toLowerCase();
 set(['rear','face','stack','model'].includes(state)?state:ref(r)?'face':'model');
 if(ref(r))select(r,true)
}
window.addEventListener('hashchange',visit);
function fallback(reason){
 no3=true;draw3=null;
 for(const tab of qsa('#tabs button'))if(tab.dataset.mode==='model'){
    tab.disabled=true;tab.style.opacity='.45';tab.title='浏览器不支持 WebGL 2，改用二维视图'
 }
 document.querySelector('[data-deck="all"]').hidden=true;
 if(s.mode==='stack'){const keep=s.deck;set('stack');layer(keep||1)}else if(plane.hidden)set('face');
 $('hint').textContent='浏览器三维不可用 · 二维图层';
 $('wait').hidden=true;console.warn('3D fallback',String(reason))
}
glcan.addEventListener('webglcontextlost',e=>{e.preventDefault();fallback('context lost')});
visit();
