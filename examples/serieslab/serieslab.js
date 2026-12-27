// @eda-invoke pcb
// SeriesLab only. Coordinates below are mil. Start with a placed, unrouted two-layer copy.
const cfg = globalThis.__SERIESLAB__ || {};
const tab = await pinnedPcb(cfg), run = tab.call;
const need = (condition, message) => { if (!condition) throw Error(message); };
const project = await run(() => eda.dmt_Project.getCurrentProjectInfo());
need(project?.uuid===tab.scope.projectId && project.friendlyName==='SeriesLab','Use a fresh SeriesLab copy');
need(['preview','apply'].includes(cfg.action ?? 'preview') &&
     (cfg.dryRun===undefined || typeof cfg.dryRun==='boolean') &&
     ['straight','dogleg','inline','neck20','neck120','hook'].includes(cfg.variant ?? 'straight'),'Check preview options');
const variant=cfg.variant ?? 'straight', inline=variant==='inline';
const {pcb_PrimitiveLine:line,pcb_PrimitiveComponent:part,pcb_PrimitiveVia:via,
       pcb_PrimitiveAttribute:attr,pcb_PrimitiveString:label,pcb_PrimitivePour:pour} = eda;

const map = {
  J1:['C49257',100,400,90,['GND','IN','V3V3']],
  J2:['C49257',1900,400,90,['GND','OUT','V3V3']],
  U1:['C7836',550,400,180,['','IN','GND','DRV','V3V3']],
  U2:['C7836',1450,362.6,180,['','LINK','GND','OUT','V3V3']],
  C1:['C14663',573.6,520,180,['V3V3','GND']],
  C2:['C14663',1473.6,482.6,180,['V3V3','GND']],
  R1:['C25804',300,inline?370.3:300,270,['IN','GND']],
  R2:['C23140',1280,362.6,0,['DRV','LINK']]
};
const tips = {}, todo = new Set(Object.keys(map));
const devices = await run(() => part.getAll());
for (const c of devices) {
  const ref = c.getState_Designator();
  need(todo.delete(ref),'Unknown or duplicate device');
  const [stock,x,y,rot,nets] = map[ref];
  need(c.getState_Layer()===1 && c.getState_SupplierId()===stock &&
    c.getState_PrimitiveLock()===(ref!=='R2') && Math.abs(c.getState_X()-x)<.1 &&
    Math.abs(c.getState_Y()-y)<.1 && Math.abs((c.getState_Rotation()+360)%360-rot)<.001,'Review '+ref);
  const pads = await run(() => part.getAllPinsByPrimitiveId(c.getState_PrimitiveId()));
  need(pads.length===nets.length, 'Pin count '+ref);
  for (const p of pads) {
    const n=Number(p.getState_PadNumber()), id=ref+'.'+n;
    need(!tips[id] && n>=1 && n<=nets.length && (p.getState_Net()??'')===nets[n-1] &&
       p.getState_Layer()===(ref[0]==='J'?12:1),'Review pad '+id);
    tips[id]=[p.getState_X(),p.getState_Y()];
  }
}
const stack = await run(() => eda.pcb_Layer.getStackup());
need(!todo.size && stack.layers.filter(l=>l.kind==='copper').map(l=>l.layerId).join()==='1,2','Check stack or devices');
const outline = await run(() => eda.pcb_PrimitivePolyline.getAll(undefined,11));
need(outline.length===1 && JSON.stringify(outline[0].getState_Polygon().getSource())===
    JSON.stringify([0,0,'L',0,800,2000,800,2000,0,0,0]), 'Unexpected board outline');
need((await run(()=>eda.pcb_PrimitivePad.getAll())).length===24,'Unexpected pads');
for (const api of [line,via,pour,label,eda.pcb_PrimitiveArc,eda.pcb_PrimitiveFill])
  need((await run(()=>api.getAll())).length===0,'Check existing copper or labels');
const tags=(await run(()=>attr.getAll())).filter(a=>a.getState_Key()==='Designator');
need(tags.map(a=>a.getState_Value()).sort().join()==='C1,C2,J1,J2,R1,R2,U1,U2','Check designators');
need((await run(readRatlines)).length===16,'Expected a fully unrouted board');

const segments=[], branches=[], grounds=[];
function wire(net,width,locked,...pts) {
  for (let i=1;i<pts.length;i++) segments.push([net,1,...pts[i-1],...pts[i],width,locked]);
}
function branch(net,width,...pts) {
  for (let i=1;i<pts.length;i++) branches.push([net,1,...pts[i-1],...pts[i],width,true]);
}
// Each saved trunk split at a T junction adds one line. Attach the taps in a second command group.
wire('V3V3',14,true,tips['J1.3'],[100,645],[175,720],[1825,720],[1900,645],tips['J2.3']);
for (const i of [1,2]) {
  const feed=tips['U'+i+'.5'], g=tips['U'+i+'.3'], c=tips['C'+i+'.2'];
  const corner=[feed[0]+125,feed[1]+50], viaAt=[g[0],g[1]-65];
  wire('V3V3',14,true,feed,[feed[0]+75,feed[1]],corner);
  branch('V3V3',14,corner,[corner[0],720]);
  wire('V3V3',12,true,feed,tips['C'+i+'.1']);
  wire('GND',12,true,c,[c[0],g[1]+14],[c[0]-14,g[1]],g);
  wire('GND',12,true,g,viaAt);
  grounds.push(viaAt);
}
const a=tips['U1.4'], b=tips['R2.1'], r=tips['R1.1'], g=tips['R1.2'];
need(b[1]===a[1] && tips['U2.2'][1]===b[1],'Check the horizontal link');
if (inline) {
  need(r[1]===400,'Check the inline land');
  wire('IN',10,true,tips['J1.2'],r,tips['U1.2']);
} else {
  wire('IN',10,true,tips['J1.2'],tips['U1.2']);
  if (variant==='dogleg') branch('IN',10,[365,400],[365,r[1]+35],[330,r[1]],r);
  else branch('IN',10,[300,400],r);
}
wire('GND',12,true,g,[230,g[1]],[230-Math.abs(g[1]-300),300],tips['J1.1']);
if (variant==='neck20' || variant==='neck120') {
  const q=[805,a[1]], u=[805+(variant==='neck20'?20:120),a[1]];
  wire('DRV',10,false,a,q);
  wire('DRV',8,false,q,u);
  wire('DRV',10,false,u,b);
} else if (variant==='hook') {
  wire('DRV',10,false,a,[805,a[1]],[890,a[1]+85],[960,a[1]+85],[1045,a[1]],b);
} else wire('DRV',10,false,a,b);
wire('LINK',10,false,tips['R2.2'],tips['U2.2']);
const out=tips['U2.4'];
wire('OUT',10,true,out,[1650,out[1]],[1650+400-out[1],400],tips['J2.2']);
const where={J1:[65,573],J2:[1865,573],C1:[535,580],C2:[1435,548],
  R1:[265,165],R2:[1245,239],U1:[514,228],U2:[1414,189]};
const marks=[
  [706,679,'S E R I E S L A B',66],[733,74,'U1  >  R2  >  U2',65],
  [846,522,'DRV  /  LINK',62],[1670,77,'REV A',62],
  [170,467,'3V3',62],[170,367,'IN',62],[170,267,'0V',62],
  [1710,467,'3V3',62],[1710,367,'OUT',62],[1710,267,'0V',62]
];
const result={...tab.scope,variant,expectedTracks:segments.length+branches.length+(inline?2:3),
              pins:Object.keys(tips).length,labels:marks.length};
if (cfg.action!=='apply' || cfg.dryRun!==false) return {ok:true,preview:true,...result,tips};
need(cfg.projectId===tab.scope.projectId && cfg.pcbUuid===tab.scope.pcbUuid,'Use the preview IDs');
await pcbGroup('SeriesLab / fixed feeds and series link',async()=>{
  for (const args of segments) need(await run(()=>line.create(...args)),'Missing segment on '+args[0]);
  for (const [x,y] of grounds) need(await run(()=>via.create('GND',x,y,12,24,undefined,undefined,undefined,true)),'Missing via');
  const poly=eda.pcb_MathPolygon.createPolygon([20,20,'L',20,780,1980,780,1980,20,20,20]);
  need(await run(()=>pour.create('GND',2,poly,'solid',false,'GND_RETURN',1,8,false)),'Missing GND plane');
  for (const a of tags) {
    const [x,y]=where[a.getState_Value()];
    need(await run(()=>attr.modify(a.getState_PrimitiveId(),{x,y,rotation:0,alignMode:3,fontSize:62,
         lineWidth:7,keyVisible:false,valueVisible:true})),'Check label');
  }
  for (const [x,y,s,size] of marks)
    need(await run(()=>label.create(3,x,y,s,'default',size,7,3,0,false,0,false,false)),'Missing '+s);
  await tab.verify();
});
need(await run(()=>eda.pcb_Document.save()),'Could not save intact trunks. Discard this copy.');
await pcbGroup('Attach the branches',async()=>{
  for(const args of branches) need(await run(()=>line.create(...args)),'Missing branch');
  await tab.verify();
});
need((await run(()=>line.getAll())).length===result.expectedTracks,'Check the splits');
need((await run(()=>pour.rebuildAllCopperRegions()))?.length,'Could not fill GND');
const remaining=(await run(readRatlines)).length;
const detail=await run(()=>eda.pcb_Drc.checkDetailed());
const clean=remaining===0 && detail.state==='passed' && detail.failedItems===0 && cleanPcbDrc(true,detail);
const saved=clean && await run(()=>eda.pcb_Document.save());
return {ok:clean && saved,...result,saved,remaining,drc:detail,reopenRequired:true};
