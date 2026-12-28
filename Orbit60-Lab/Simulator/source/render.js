// The product housing is a drawing. All coordinates below use millimetres on
// an illustrative 150 mm face, positive y down, 0 at the centre of the dial.
const tau = Math.PI * 2;
const radius = 58.42;
function point(i,r=radius) {
  const angle = i * tau / 60;
  return [Math.sin(angle)*r,-Math.cos(angle)*r];
}
function makeSurface(id, size) {
  const canvas = id ? $(id) : document.createElement('canvas');
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext('2d');
  ctx.setTransform(size/150,0,0,size/150,size/2,size/2);
  return ctx;
}
function stops(g,list) {
  for (const [x,color] of list) g.addColorStop(x,color);
  return g;
}
function circle(ctx,x,y,r,paint,weight=0) {
  ctx.beginPath();
  ctx.arc(x,y,r,0,tau);
  if (weight) {
    ctx.lineWidth = weight;
    ctx.strokeStyle = paint;
    ctx.stroke();
  } else {
    ctx.fillStyle = paint;
    ctx.fill();
  }
}
function skin() {
  const size = 1650, c = makeSurface(null,size);
  const linear = (x,y,u,v,list) => stops(c.createLinearGradient(x,y,u,v),list);
  const radial = (x,y,r,list) => stops(c.createRadialGradient(x,y,0,x,y,r),list);
  const disk = (r,paint) => circle(c,0,0,r,paint);
  const border = (r,paint,w) => circle(c,0,0,r,paint,w);
  const steel = (dark,mid,light,shine,start=-2.24) => {
    const list = [[0,light],[.046,shine],[.09,mid],[.159,dark],[.27,mid],[.328,light],[.42,mid],
      [.52,dark],[.576,mid],[.616,light],[.7,dark],[.82,mid],[.93,light],[1,light]];
    return typeof c.createConicGradient === 'function'
      ? stops(c.createConicGradient(start,0,0),list)
      : linear(-62,-62,62,62,[[0,shine],[.34,mid],[1,dark]]);
  };
  function line(x,y,u,v,color,w) {
    c.beginPath();
    c.moveTo(x,y);
    c.lineTo(u,v);
    c.lineWidth = w;
    c.strokeStyle = color;
    c.stroke();
  }
  function box(x,y,w,h,r,paint) {
    c.beginPath();
    if (c.roundRect) c.roundRect(x,y,w,h,r);
    else {
      c.moveTo(x+r,y);
      c.arcTo(x+w,y,x+w,y+h,r);
      c.arcTo(x+w,y+h,x,y+h,r);
      c.arcTo(x,y+h,x,y,r);
      c.arcTo(x,y,x+w,y,r);
    }
    c.fillStyle = paint;
    c.fill();
  }
  function etch(text,x,y,h,space,color,weight=600) {
    c.save();
    c.translate(x,y);
    c.scale(h/100,h/100);
    c.font = weight + ' 100px Bahnschrift, "Segoe UI", Arial, sans-serif';
    c.textBaseline = 'alphabetic';
    const chars = Array.from(text);
    const inc = chars.map(letter => c.measureText(letter).width+space*100/h);
    let dx = -(inc.reduce((sum,n)=>sum+n,0)-space*100/h)/2;
    chars.forEach((ch,i) => {
      c.fillStyle = '#040f0ebd';
      c.fillText(ch,dx,40);
      c.fillStyle = color;
      c.fillText(ch,dx,35);
      dx += inc[i];
    });
    c.restore();
  }
  // Reflective machined rim and fine seam around a powder-coated plate.
  disk(75,'#06100f');
  disk(74.88,steel('#111e1d','#44534e','#798683','#adb8af'));
  disk(74.54,linear(-43,-53,58,60,[[0,'#53615e'],[.42,'#293532'],[.84,'#131d1b'],[1,'#090f10']]));
  disk(74.13,steel('#162323','#475550','#62716e','#9da9a4'));
  disk(73.78,'#030b0a');
  disk(73.36,steel('#15201e','#34433e','#56625c','#6e8179'));
  disk(73.05,radial(-46,-65,154,[[0,'#34453f'],[.4,'#1e302b'],[.87,'#0c1917'],[1,'#16241f']]));
  border(72.65,'#e7fff70f',.19);
  border(63.28,'#07120fd4',.26);
  border(62.97,'#829b8c44',.17);
  disk(62.47,linear(-24,-46,24,46,[[0,'#08110f'],[1,'#536760']]));
  disk(62.12,'#030907');
  disk(61.74,radial(0,0,62,[[.81,'#0b1714'],[.887,'#121e1a'],[.949,'#0a1311'],[1,'#040a09']]));
  disk(55.15,linear(-26,-41,26,41,[[0,'#5e7069'],[1,'#0b1010']]));
  disk(54.78,'#0b1210');
  disk(54.58,radial(-33,-63,132,[[0,'#314840'],[.4,'#243832'],[.74,'#182a25'],[1,'#101f1b']]));
  border(54.21,'#a4baac26',.095);
  border(50.06,'#0c15133d',.12);
  // A subtle woven desk grain, and a separate, finer grain in the finish.
  let seed = 843;
  const random = () => ((seed = (Math.imul(seed,1664525)+1013904223)>>>0)/4294967296)-.5;
  const noise = document.createElement('canvas');
  noise.width = noise.height = 176;
  const nc = noise.getContext('2d');
  const bits = nc.createImageData(176,176);
  for (let x=0; x<bits.data.length; x+=4) {
    const n = 127 + random()*242;
    bits.data[x] = bits.data[x+1] = bits.data[x+2] = n;
    bits.data[x+3] = 255;
  }
  nc.putImageData(bits,0,0);
  document.documentElement.style.setProperty('--grain','url(' + noise.toDataURL() + ')');
  const pixels = c.getImageData(0,0,size,size), data = pixels.data;
  for (let i=0; i<data.length; i+=4) {
    if (!data[i+3]) continue;
    const x = (random()+random())*9.5;
    data[i] += x;
    data[i+1] += x;
    data[i+2] += x;
  }
  c.putImageData(pixels,0,0);
  // Recessed LED lenses and etched minute graduations.
  for (let i=0; i<60; ++i) {
    const [x,y] = point(i);
    const major = i%5===0;
    const a = point(i,53.25), b = point(i,major ? 50.4 : 52.04);
    line(...a,...b,major ? '#c1c8b7' : '#899a90',major ? .5 : .235);
    if (i===0) {
      line(-.82,-53.25,-.82,-50.4,'#c1c8b7',.28);
      line(.82,-53.25,.82,-50.4,'#c1c8b7',.28);
    }
    circle(c,x,y,2.19,linear(x-1,y-1,x+1,y+2,[[0,'#050906'],[.57,'#19221f'],[1,'#424e45']]));
    circle(c,x,y,1.99,'#030806');
    circle(c,x,y,1.78,radial(x-.47,y-.74,2.88,[[0,'#4a5852'],[.44,'#23322c'],[.79,'#101b19'],[1,'#31403c']]));
    c.beginPath();
    c.arc(x,y,1.44,-2.89,-1.29);
    c.strokeStyle = '#e2fff32e';
    c.lineWidth = .16;
    c.stroke();
  }
  // Four fasteners at radius 67 mm.
  for (let i=0; i<4; ++i) {
    const [x,y] = point(7.5+15*i,67);
    c.save();
    c.translate(x,y);
    disk(3.61,linear(-1,-2,1,2,[[0,'#101b19'],[1,'#57655e']]));
    disk(3.35,'#060b0b');
    disk(2.97,steel('#1e2a28','#5c6863','#7c8680','#b9c0b9'));
    disk(2.6,linear(-1,-2,1,2,[[0,'#56645e'],[.57,'#36413e'],[1,'#2c3634']]));
    border(2.29,'#1c272576',.09);
    c.rotate(i*.73);
    c.beginPath();
    for (let step=0; step<72; ++step) {
      const a = step*tau/72, r = 1.38+Math.cos(6*a)*.2;
      c.lineTo(r*Math.cos(a),r*Math.sin(a));
    }
    c.closePath();
    c.strokeStyle = '#82918c';
    c.lineWidth = .23;
    c.stroke();
    c.fillStyle = '#071210';
    c.fill();
    c.restore();
  }
  for (const [i,n] of [[0,'12'],[15,'3'],[30,'6'],[45,'9']]) {
    etch(n,...point(i,46.55),3.65,.18,'#bbc7ba',500);
  }
  // Sensor, glass and grille. The active display is drawn separately at 22 × 11 mm.
  c.save();
  c.translate(-34,25);
  disk(1.95,linear(0,-2,0,2,[[0,'#050d0b'],[1,'#576860']]));
  disk(1.6,'#050a09');
  disk(1.15,radial(-.28,-.4,1.5,[[0,'#b2bab1'],[.17,'#465551'],[.58,'#122422'],[1,'#283c39']]));
  c.restore();
  c.save();
  c.translate(32,-9);
  for (const [r,n] of [[0,1],[1.65,6],[3.3,12]]) {
    for (let i=0; i<n; ++i) {
      const [x,y] = point(60*i/n,r);
      circle(c,x,y+.11,.49,'#45554e');
      circle(c,x,y,.46,'#040c0a');
    }
  }
  c.restore();
  box(-15.36,-23.88,30.72,19.76,2.77,linear(0,-23.8,0,-4.3,[[0,'#07110f'],[1,'#54645e']]));
  box(-15.13,-23.57,30.26,19.14,2.57,'#050908');
  box(-14.64,-23.11,29.28,18.22,2.1,linear(-10,-21,4,-6,[[0,'#53625f'],[.38,'#1f2927'],[1,'#0e1715']]));
  box(-14.34,-22.81,28.68,17.62,1.88,linear(-9,-22,11,-4,[[0,'#162221'],[.17,'#0b1214'],[.63,'#030607'],[1,'#0f1718']]));
  box(-11.4,-19.88,22.8,11.76,.38,'#020708');
  box(-10.88,-19.57,21.76,10.88,.11,'#060e10');
  c.beginPath();
  c.moveTo(-14.2,-11.6);
  c.lineTo(-14.2,-20.6);
  c.quadraticCurveTo(-14.1,-22.65,-12.4,-22.65);
  c.lineTo(9.8,-22.65);
  c.closePath();
  c.fillStyle = linear(-13,-23,-7,-12,[[0,'#d3fff912'],[1,'#d3fff902']]);
  c.fill();
  // Silkscreen on the cover, with corresponding key names.
  etch('ORBIT',-6.03,7.2,5.12,.95,'#d2ddd3',650);
  etch('/',5.45,7.2,4.65,0,'#8a9a8f',300);
  etch('60',11.96,7.2,5,.32,'#d2ddd3',500);
  etch('LAB',0,14.2,2.8,.95,'#b1cfbf',600);
  line(-9.5,14.2,-5.8,14.2,'#749487',.22);
  line(5.8,14.2,9.5,14.2,'#749487',.22);
  for (const [i,word] of [[-16,'MINUS'],[0,'MODE'],[16,'PLUS']]) {
    etch(word,i,41.52,2.16,.32,'#bdcabe',550);
  }
  // Resolve the fine circular edge once per resize, at the actual device scale.
  const target = $('face');
  function resolve() {
    const n = Math.max(1,Math.min(size,Math.round($('device').clientWidth*window.devicePixelRatio)));
    if (target.width === n && target.height === n) return;
    target.width = target.height = n;
    const out = target.getContext('2d');
    out.imageSmoothingQuality = 'high';
    out.drawImage(c.canvas,0,0,n,n);
  }
  resolve();
  if ('ResizeObserver' in window) new ResizeObserver(resolve).observe($('device'));
  window.addEventListener('resize',resolve,{passive:true});
}
const lights = makeSurface('lights',1200);
let lastLeds;
function drawLights() {
  const frame = visibleRing();
  const signature = Number(night()) + '|' + frame.join('|');
  if (signature === lastLeds) return;
  lastLeds = signature;
  lights.clearRect(-75,-75,150,150);
  lights.globalCompositeOperation = 'lighter';
  frame.forEach((rgb,i) => {
    const peak = Math.max(...rgb);
    if (!peak) return;
    const [x,y] = point(i);
    // Transfer the low-range PWM codes into a legible illustration. These are
    // artistic light falloff and camera exposure, not photometric predictions.
    const hue = rgb.map(n => Math.round(255*Math.pow(n/peak,.75)));
    const color = (alpha,w=0) => 'rgba(' + hue.map(n => Math.round(n+(255-n)*w)).join(',') + ',' + Math.min(1,alpha) + ')';
    const strength = Math.pow(peak/38,night() ? .31 : .47);
    const r = 5.4 + 8.5*strength;
    const halo = stops(lights.createRadialGradient(x,y,0,x,y,r),[
      [0,color(.78*strength)],[.135,color(.52*strength)],[.29,color(.28*strength)],
      [.5,color(.114*strength)],[.78,color(.032*strength)],[1,color(0)]
    ]);
    circle(lights,x,y,r,halo);
    const gain = Math.pow(strength,.8);
    const core = stops(lights.createRadialGradient(x,y,0,x,y,2.43),[
      [0,color(1.31*gain,.67*gain)],[.39,color(1.15*gain,.4*gain)],
      [.68,color(.98*gain,.17*gain)],[.76,color(.64*gain)],[.97,color(0)]
    ]);
    circle(lights,x,y,2.43,core);
  });
}
