// @eda-invoke pcb
// LoopLab only. Coordinates below are mil. Start with a placed, unrouted two-layer copy.
const cfg = globalThis.__LOOPLAB__ || {};
const tab = await pinnedPcb(cfg), run = tab.call;
const need = (condition, message) => { if (!condition) throw Error(message); };
const project = await run(() => eda.dmt_Project.getCurrentProjectInfo());
need(project?.uuid===tab.scope.projectId && project.friendlyName==='LoopLab','Use a fresh LoopLab copy');
need(['preview','apply'].includes(cfg.action ?? 'preview') &&
     (cfg.dryRun===undefined || typeof cfg.dryRun==='boolean') &&
     (cfg.valueMark===undefined || typeof cfg.valueMark==='boolean') &&
     (cfg.largeType===undefined || typeof cfg.largeType==='boolean') && !(cfg.largeType && cfg.valueMark),'Check preview options');
const {pcb_PrimitiveLine:line,pcb_PrimitiveComponent:part,pcb_PrimitiveVia:via,
       pcb_PrimitiveAttribute:attr,pcb_PrimitiveString:label,pcb_PrimitivePour:pour} = eda;
const map = {
  J1:['C49257',100,400,90,['GND','IN','V3V3']],
  J2:['C49257',1100,400,90,['GND','OUT','V3V3']],
  U1:['C7836',600,400,180,['','IN','GND','OUT','V3V3']],
  C1:['C14663',623.6,620,180,['V3V3','GND']],
  R1:['C25804',300,300,270,['IN','GND']]
};
const tips = {}, todo = new Set(Object.keys(map));
const devices = await run(() => part.getAll());
for (const c of devices) {
  const ref = c.getState_Designator();
  need(todo.delete(ref),'Unknown or duplicate device');
  const [stock,x,y,rot,nets] = map[ref];
  need(c.getState_Layer()===1 && c.getState_SupplierId()===stock &&
    c.getState_PrimitiveLock()===(ref!=='C1') && Math.abs(c.getState_X()-x)<.1 &&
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
    JSON.stringify([0,0,'L',0,800,1200,800,1200,0,0,0]), 'Unexpected board outline');
need((await run(()=>eda.pcb_PrimitivePad.getAll())).length===15,'Unexpected pads');
for (const api of [line,via,pour,label,eda.pcb_PrimitiveArc,eda.pcb_PrimitiveFill])
  need((await run(()=>api.getAll())).length===0,'Check existing copper or labels');
const tags=(await run(()=>attr.getAll())).filter(a=>a.getState_Key()==='Designator');
need(tags.map(a=>a.getState_Value()).sort().join()==='C1,J1,J2,R1,U1','Check designators');
need((await run(readRatlines)).length===10,'Expected a fully unrouted board');
const feed=tips['U1.5'], g=tips['U1.3'], c=tips['C1.2'], y=tips['U1.4'];
const segments=[];
function wire(net,width,locked,...points) {
  for (let i=1;i<points.length;i++) segments.push([net,1,...points[i-1],...points[i],width,locked]);
}
// Save intact trunks before adding T junctions. v4.1.126 splits them on contact.
wire('V3V3',14,true,tips['J1.3'],[100,645],[175,720],[1025,720],[1100,645],tips['J2.3']);
wire('V3V3',14,true,feed,[745,feed[1]],[800,feed[1]+55]);
wire('IN',10,true,tips['J1.2'],tips['U1.2']);
const branches=[['V3V3',1,800,feed[1]+55,800,720,14,true],['IN',1,300,400,...tips['R1.1'],10,true]];
wire('OUT',10,true,y,[745,y[1]],[745+400-y[1],400],tips['J2.2']);
wire('GND',12,true,tips['R1.2'],[230,tips['R1.2'][1]],[230+tips['R1.2'][1]-300,300],tips['J1.1']);
wire('GND',12,true,g,[g[0],300]);
// Only these two leads are editable. The bottom via and the branches at U1 stay in place.
wire('V3V3',12,false,feed,tips['C1.1']);
wire('GND',12,false,c,[c[0],g[1]+12],[c[0]-12,g[1]],g);
const where=cfg.largeType
  ? {J1:[65,573],J2:[1065,573],C1:[449,587],R1:[363,268],U1:[415,368]}
  : {J1:[83,585],J2:[1083,585],C1:[494,609],R1:[361,289],U1:[449,391]};
const marks=cfg.largeType ? [
  [352,692,'L O O P L A B',62],[445,149,'A  >  Y',70],
  [189,43,'SN74LVC1G17  /  REV A',62],[237,151,'10K',62],
  [178,467,'3V3',62],[178,367,'IN',62],[178,267,'0V',62],
  [901,467,'3V3',62],[901,367,'OUT',62],[901,267,'0V',62]
] : [[425,684,'L O O P L A B',50],[491,162,'A  >  Y',49],
  [392,83,'SN74LVC1G17  /  REV A',32],[269,180,'10K',34],
  [190,489,'3V3',32],[190,389,'IN',32],[190,289,'GND',32],
  [950,489,'3V3',32],[950,389,'OUT',32],[950,289,'GND',32]];
if(cfg.valueMark) marks.push([704,500,'100N',32]);
const result={...tab.scope,segments:segments.length+branches.length,expectedTracks:23,
              pins:Object.keys(tips).length,labels:marks.length};
if (cfg.action!=='apply' || cfg.dryRun!==false) return {ok:true,preview:true,...result,tips};
need(cfg.projectId===tab.scope.projectId && cfg.pcbUuid===tab.scope.pcbUuid,'Use the preview IDs');
await pcbGroup('LoopLab fixed feeds and two local leads',async()=>{
  for (const args of segments) need(await run(()=>line.create(...args)),'Missing segment on '+args[0]);
  need(await run(()=>via.create('GND',g[0],300,12,24,undefined,undefined,undefined,true)),'Missing via');
  const poly=eda.pcb_MathPolygon.createPolygon([20,20,'L',20,780,1180,780,1180,20,20,20]);
  need(await run(()=>pour.create('GND',2,poly,'solid',false,'GND_RETURN',1,8,false)),'Missing GND plane');
  for (const a of tags) {
    const [x,y]=where[a.getState_Value()];
    need(await run(()=>attr.modify(a.getState_PrimitiveId(),{x,y,rotation:0,alignMode:3,fontSize:cfg.largeType?62:34,
         lineWidth:cfg.largeType?7:6,keyVisible:false,valueVisible:true})),'Check label');
  }
  for (const [x,y,s,size] of marks)
    need(await run(()=>label.create(3,x,y,s,'default',size,size>40?7:6,3,0,false,0,false,false)),'Missing '+s);
  await tab.verify();
});
need(await run(()=>eda.pcb_Document.save()),'Could not save intact trunks. Discard this copy.');
await pcbGroup('Attach the two branches',async()=>{
  for(const args of branches) need(await run(()=>line.create(...args)),'Missing branch');
  await tab.verify();
});
need((await run(()=>line.getAll())).length===result.expectedTracks,'Check the two splits');
need((await run(()=>pour.rebuildAllCopperRegions()))?.length,'Could not fill GND');
const remaining=(await run(readRatlines)).length;
const detail=await run(()=>eda.pcb_Drc.checkDetailed());
const clean=remaining===0 && detail.state==='passed' && detail.failedItems===0 && cleanPcbDrc(true,detail);
const saved=clean && await run(()=>eda.pcb_Document.save());
return {ok:clean && saved,...result,saved,remaining,drc:detail,reopenRequired:true};
