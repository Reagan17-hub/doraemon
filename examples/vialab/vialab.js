// @eda-invoke pcb
// ViaLab. Use a disposable, placed copy only. API coordinates and hole diameters are mil.
const cfg=globalThis.__VIALAB__ || {};
const tab=await pinnedPcb(cfg), run=tab.call;
const need=(ok,msg)=>{ if (!ok) throw Error(msg); };
const variant=cfg.variant ?? 'paired';
const returns={far:[640,640], single:[440,640], paired:[440,440], notch:[360,440], rescue:[440,440]};
need(Object.hasOwn(returns,variant) && ['preview','apply'].includes(cfg.action ?? 'preview') &&
     (cfg.dryRun===undefined || typeof cfg.dryRun==='boolean'),'Check case and options');
const project=await run(()=>eda.dmt_Project.getCurrentProjectInfo());
need(project?.uuid===cfg.projectId && project.friendlyName==='ViaLab' && tab.scope.pcbUuid===cfg.pcbUuid,'Check ViaLab IDs');
const {pcb_PrimitiveLine:line,pcb_PrimitiveComponent:part,pcb_PrimitiveVia:via,
       pcb_PrimitiveAttribute:attr,pcb_PrimitiveString:label,pcb_PrimitivePour:pour}=eda;
const map={
  J1:['C49257',100,650,90,['GND','IN','V3V3']],
  J2:['C49257',1900,900,90,['GND','OUT_A','GND']],
  J3:['C49257',1900,400,90,['GND','OUT_B','GND']],
  U1:['C7836',600,937.4,180,['','IN','GND','DRV_A','V3V3']],
  U2:['C7836',600,437.4,180,['','IN','GND','DRV_B','V3V3']],
  C1:['C14663',623.6,1057.4,180,['V3V3','GND']],
  C2:['C14663',623.6,557.4,180,['V3V3','GND']],
  R1:['C25804',270,620.3,270,['IN','GND']],
  R2:['C23140',770,900,0,['DRV_A','OUT_A']],
  R3:['C23140',770,400,0,['DRV_B','OUT_B']]
};
const tips={}, todo=new Set(Object.keys(map));
for (const c of await run(()=>part.getAll())) {
  const ref=c.getState_Designator();
  need(todo.delete(ref),'Unexpected or duplicate device');
  const [stock,x,y,rot,nets]=map[ref];
  need(c.getState_Layer()===1 && c.getState_SupplierId()===stock &&
    c.getState_PrimitiveLock()===true && Math.abs(c.getState_X()-x)<.1 &&
    Math.abs(c.getState_Y()-y)<.1 && Math.abs((c.getState_Rotation()+360)%360-rot)<.001,'Review '+ref);
  const pins=await run(()=>part.getAllPinsByPrimitiveId(c.getState_PrimitiveId()));
  need(pins.length===nets.length,'Pin count '+ref);
  for (const p of pins) {
    const n=Number(p.getState_PadNumber()), id=ref+'.'+n;
    need(!tips[id] && Number.isInteger(n) && n>=1 && n<=nets.length && (p.getState_Net()??'')===nets[n-1] &&
      p.getState_Layer()===(ref[0]==='J'?12:1),'Review pad '+id);
    tips[id]=[p.getState_X(),p.getState_Y()];
  }
}
const stack=await run(()=>eda.pcb_Layer.getStackup());
const layers=stack.layers.filter(l=>l.kind!=='other');
need(!todo.size && stack.unit==='mil' && layers.map(l=>l.layerId).join()==='1,361,15,362,16,363,2' &&
  layers.every((l,i)=>Math.abs(l.thickness*.0254-[.035,.2104,.0152,1.065,.0152,.2104,.035][i])<.0001),
  'Check the four-layer stack or devices');
const outline=await run(()=>eda.pcb_PrimitivePolyline.getAll(undefined,11));
need(outline.length===1 && JSON.stringify(outline[0].getState_Polygon().getSource())===
  JSON.stringify([0,0,'L',0,1300,2000,1300,2000,0,0,0]),'Unexpected board outline');
need((await run(()=>eda.pcb_PrimitivePad.getAll())).length===29,'Unexpected pads');
for (const api of [line,via,pour,label,eda.pcb_PrimitiveArc,eda.pcb_PrimitiveFill])
  need((await run(()=>api.getAll())).length===0,'Check existing copper or labels');
const tags=(await run(()=>attr.getAll())).filter(a=>a.getState_Key()==='Designator');
need(tags.map(a=>a.getState_Value()).sort().join()===Object.keys(map).sort().join(),'Check designators');
need((await run(readRatlines)).length===20,'Use a fully unrouted board');

const trunk=[], taps=[], vias=[];
function path(group,net,layer,width,...pts) {
  for (let i=1;i<pts.length;i++) {
    const [ax,ay]=pts[i-1], [bx,by]=pts[i];
    need(ax===bx || ay===by || Math.abs(Math.abs(ax-bx)-Math.abs(ay-by))<.001,'Check segment '+net);
    group.push([net,layer,ax,ay,bx,by,width,true]);
  }
}
const top=(net,width,...pts)=>path(trunk,net,1,width,...pts);
const ground=(pin,x,y)=>{ top('GND',12,pin,[x,y]); vias.push(['GND',x,y,true]); };
for (const i of [1,2]) {
  const feed=tips['U'+i+'.5'], g=tips['U'+i+'.3'], cap=tips['C'+i+'.1'], c=tips['C'+i+'.2'];
  const drive=i===1?'DRV_A':'DRV_B';
  top(drive,10,tips['U'+i+'.4'],tips['R'+(i+1)+'.1']);
  top('V3V3',16,feed,cap,[735,cap[1]]);
  vias.push(['V3V3',735,cap[1],true]);
  ground(g,g[0],g[1]-65);
  ground(c,525,c[1]);
}
path(trunk,'V3V3',2,16,[735,tips['C2.1'][1]],[735,tips['C1.1'][1]]);
path(taps,'V3V3',2,16,tips['J1.3'],[735,750]);
const lower=tips['U2.2'], upper=tips['U1.2'];
top('IN',10,lower,[420,lower[1]],[360,lower[1]+60],[360,upper[1]-60],[420,upper[1]],upper);
path(taps,'IN',1,10,tips['J1.2'],tips['R1.1'],[360,650]);
ground(tips['R1.2'],270,510);
top('OUT_A',10,tips['R2.2'],tips['J2.2']);
const x1=1040, x2=1600, a=[x1,400], b=[x2,400];
top('OUT_B',10,tips['R3.2'],a);
path(trunk,'OUT_B',2,10,a,b);
top('OUT_B',10,b,tips['J3.2']);
for (const [i,x] of [x1,x2].entries()) {
  vias.push(['OUT_B',x,400,true],['GND',x,returns[variant][i],false]);
}
const where={J1:[65,836],J2:[1865,1070],J3:[1865,570],C1:[585,1126],C2:[585,626],
  R1:[236,410],R2:[735,757],R3:[735,257],U1:[577,742],U2:[577,242]};
const marks=[
  [72,1120,'VIALAB',100],[978,1148,'4L  /  3V3  /  HI-Z',67],
  [978,965,'A / L1 ONLY',73],[978,524,'B / L1 > L4 > L1',70],
  [1004,252,'V1',62],[1564,252,'V2',62],[1283,252,'L4',62],
  [74,82,'SN74LVC1G17 x2',63],[978,82,'L2 + L3  GND',63],[1685,82,'REV A',63],
  [168,719,'3V3',62],[168,619,'IN',62],[168,519,'G',62]
];
for (const [y,s] of [[900,'A'],[400,'B']])
  for (const [dy,text] of [[100,'G'],[0,s],[-100,'G']]) marks.push([1796,y+dy-31,text,62]);
const result={...tab.scope,variant,expectedTracks:trunk.length+taps.length+2,expectedVias:vias.length,
  pins:Object.keys(tips).length,labels:marks.length};
if (cfg.action!=='apply' || cfg.dryRun!==false) return {ok:true,preview:true,...result,tips};
// In 4.1.126, creating both collinear tracks before the OUT_B via gave false opens.
await pcbGroup('ViaLab / through vias',async()=>{
  for (const [net,x,y,locked] of vias)
    need(await run(()=>via.create(net,x,y,12,24,undefined,undefined,undefined,locked)),'Missing via '+net);
  await tab.verify();
});
need(await run(()=>eda.pcb_Document.save()),'Cannot save vias. Discard this copy.');
await pcbGroup('ViaLab / fixed traces and inner fills',async()=>{
  for (const args of trunk) need(await run(()=>line.create(...args)),'Missing segment '+args[0]);
  for (const l of [15,16]) {
    const notch=l===16 && ['notch','rescue'].includes(variant);
    const rim=[20,20,'L',20,1280,1980,1280,1980,20,...(notch?[1100,20,1100,380,980,380,980,20]:[]),20,20];
    const polygon=eda.pcb_MathPolygon.createPolygon(rim);
    need(await run(()=>pour.create('GND',l,polygon,'solid',false,'GND_L'+(l-13),1,8,false)),'Missing plane');
  }
  for (const tag of tags) {
    const [x,y]=where[tag.getState_Value()];
    need(await run(()=>attr.modify(tag.getState_PrimitiveId(),{x,y,rotation:0,alignMode:3,fontSize:62,
      lineWidth:7,keyVisible:false,valueVisible:true})),'Check label');
  }
  for (const [x,y,s,size] of marks)
    need(await run(()=>label.create(3,x,y,s,'default',size,7,3,0,false,0,false,false)),'Missing '+s);
  await tab.verify();
});
need(await run(()=>eda.pcb_Document.save()),'Cannot save trunks. Discard this copy.');
await pcbGroup('Connect the input and supply taps',async()=>{
  for (const args of taps) need(await run(()=>line.create(...args)),'Missing branch');
  await tab.verify();
});
const count=(await run(()=>line.getAll())).length;
const holes=(await run(()=>via.getAll())).length;
const rebuilt=await run(()=>pour.rebuildAllCopperRegions());
const remaining=(await run(readRatlines)).length;
const detail=await run(()=>eda.pcb_Drc.checkDetailed({includeGroups:true}));
const clean=count===result.expectedTracks && holes===result.expectedVias && rebuilt?.length===2 &&
    remaining===0 && detail.state==='passed' && detail.failedItems===0 && cleanPcbDrc(true,detail);
const saved=clean && await run(()=>eda.pcb_Document.save());
return {ok:clean && saved,...result,saved,count,holes,rebuilt:rebuilt?.length,remaining,drc:detail,reopenRequired:true};
