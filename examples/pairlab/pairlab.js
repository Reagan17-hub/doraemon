// @eda-invoke pcb
// PairLab only. Run on an empty, placed, two-layer teaching copy. All coordinates in mil.
// Preview first. A remains open when action is "prepare" for the native auto-routing experiment.
const cfg = globalThis.__PAIRLAB__ || {};
const active = await pinnedPcb(cfg);
const read = active.call;
const check = (ok, message) => { if (!ok) throw Error(message); };
check(cfg.dryRun === undefined || typeof cfg.dryRun === 'boolean', 'Set dryRun to a boolean');
check(['preview','apply','prepare'].includes(cfg.action ?? 'preview'), 'Check action');
const sample = cfg.sample ?? (cfg.action==='prepare' ? 'open' : 'wide');
const samples = ['wide','tight','skew','slot','stagger','nearLong','nearShort','nearSplit','nearFar'];
check(cfg.action==='prepare' ? sample==='open' : samples.includes(sample), 'Choose a built-in PairLab control');
const project = await read(() => eda.dmt_Project.getCurrentProjectInfo());
check(project?.uuid === active.scope.projectId && project.friendlyName === 'PairLab', 'Use a fresh PairLab only');
const pts = {J1:[125,740],J2:[1475,740],J3:[125,300],J4:[1475,300]};
const {pcb_PrimitiveLine: lines, pcb_PrimitivePour: pours, pcb_Drc: drc, pcb_PrimitiveComponent: parts,
       pcb_PrimitiveAttribute: attributes, pcb_PrimitiveString: text} = eda;
const devices = await read(() => parts.getAll());
const unused = new Set(Object.keys(pts));
for (const c of devices) {
  const ref = c.getState_Designator();
  check(unused.delete(ref) && c.getState_SupplierId() === 'C49257' && c.getState_PrimitiveLock() === true &&
        c.getState_Layer() === 1, 'Check locked headers and stock numbers');
  const [x,y] = pts[ref];
  const pads = await read(() => parts.getAllPinsByPrimitiveId(c.getState_PrimitiveId()));
  const pins = new Set([1,2,3]);
  for (const p of pads) {
    const k = Number(p.getState_PadNumber());
    const net = k === 1 ? 'GND' : (y === 740 ? 'A_' : 'B_') + (k === 2 ? 'P' : 'N');
    check(pins.delete(k) && p.getState_Layer() === 12 && p.getState_Net() === net &&
          Math.abs(p.getState_X()-x) < .001 && Math.abs(p.getState_Y()-(y + (2-k)*100)) < .001,
          'Check pad number, coordinate, side or net on ' + ref);
  }
  check(!pins.size, 'Incomplete header');
}
check(!unused.size, 'Missing headers');
const outline = await read(() => eda.pcb_PrimitivePolyline.getAll(undefined,11));
check(outline.length === 1 && JSON.stringify(outline[0].getState_Polygon().getSource()) ===
      JSON.stringify([0,0,'L',0,1000,1600,1000,1600,0,0,0]), 'Unexpected board outline');
const stack = await read(() => eda.pcb_Layer.getStackup());
check(stack.layers.filter(l=>l.kind==='copper').map(l=>l.layerId).join() === '1,2', 'Expected two copper layers');
check((await read(() => eda.pcb_PrimitivePad.getAll())).length === 12, 'Unexpected extra pads');
for (const api of [lines,pours,text,eda.pcb_PrimitiveVia,eda.pcb_PrimitiveArc,eda.pcb_PrimitiveFill]) {
  const rows = await read(() => api.getAll());
  check(Array.isArray(rows) && rows.length===0,'Check existing copper, pads or labels');
}
const refs = (await read(() => attributes.getAll())).filter(a=>a.getState_Key()==='Designator');
check(refs.map(a=>a.getState_Value()).sort().join() === 'J1,J2,J3,J4', 'Check designators');
const allPairs = async () => Object.values(await read(() => drc.getAllDifferentialPairs()));
check(!(await allPairs()).length && (await read(readRatlines)).length===7, 'Expected unrouted board');
const segments = [];
for (const [name,y,other] of [['B_P',300,260],['B_N',200,240]]) {
  const path = [[125,y],[175,y],[215,other],[1385,other],[1425,y],[1475,y]];
  for (let i=1;i<path.length;i++) segments.push([name,...path[i-1],...path[i],true]);
}
// The controls intentionally include geometries that pass the editor DRC but miss a design goal.
function channel(top) {
  const y=top ? 740 : 640;
  if (sample==='wide') return [[125,y],[1475,y]];
  const sign=top ? 1 : -1, h=y-40*sign;
  const points=[[125,y],[175,y],[215,h]];
  if (sample==='skew' && top) points.push([480,h],[490,h+10],[780,h+10],[790,h]);
  if (sample==='stagger') {
    const x=top ? 400 : 1000;
    points.push([x,h],[x+35,h+35*sign],[x+125,h+35*sign],[x+160,h]);
  }
  if (sample==='slot') points.push([750,h],[760,h+10*sign],[840,h+10*sign],[850,h]);
  if (sample.startsWith('near')) {
    const end=({nearShort:780,nearLong:970,nearSplit:960,nearFar:970})[sample];
    const v=top ? 8 : 0, low=(sample==='nearFar' ? 310 : 280)+(top ? 20 : 0);
    const d=h-low;
    points.push([300+v,h],[300+d+v,low]);
    if (sample==='nearSplit') points.push([785-v,low],[810-v,low+25],[850+v,low+25],[875+v,low]);
    points.push([end-v,low],[end+d-v,h]);
  }
  return [...points,[1385,h],[1425,y],[1475,y]];
}
if (cfg.action!=='prepare') for (const net of ['A_P','A_N']) {
  const path=channel(net==='A_P');
  for (let i=1;i<path.length;i++) segments.push([net,...path[i-1],...path[i],false]);
}
const marks = [[800,888,'P A I R   L A B',55],[800,799,'A   /   TEST',36],
               [800,518,'TOP    +    GND  BELOW',36],[800,360,'B   /   FIXED',36],
               [800,102,'GEOMETRY   |   REV  A',32]];
for (const [x,y] of Object.values(pts)) {
  for (const [k,code] of ['G','P','N'].entries()) marks.push([x===125?245:1355,y+(1-k)*100,code,38]);
}
const preview = { ...active.scope, sample, padCount:12, segments:segments.length, markings:marks.length };
if (!cfg.action || cfg.action==='preview' || cfg.dryRun!==false) return {ok:true,preview:true,...preview};
check(['apply','prepare'].includes(cfg.action) && cfg.projectId===active.scope.projectId &&
      cfg.pcbUuid===active.scope.pcbUuid, 'Missing PairLab preview IDs');
for (const pair of ['A','B']) {
  check(await read(() => drc.createDifferentialPair('PAIR_'+pair,pair+'_P',pair+'_N')), 'Cannot create pair '+pair);
}
const pairs = await allPairs();
check(pairs.length===2 && ['A','B'].every(k=>pairs.some(p=>p.name==='PAIR_'+k &&
      p.positiveNet===k+'_P' && p.negativeNet===k+'_N')), 'Check native pair polarity');
await pcbGroup('PairLab headers, labels, routes and reference plane', async()=>{
  for (const [net,x1,y1,x2,y2,lock] of segments)
    check(await read(() => lines.create(net,1,x1,y1,x2,y2,10,lock)), 'Missing segment on '+net);
  const poly = eda.pcb_MathPolygon.createPolygon([20,20,'L',20,980,1580,980,1580,20,20,20]);
  check(await read(() => pours.create('GND',2,poly,'solid',false,'GND_RETURN',1,8,false)), 'Missing GND');
  for (const a of refs) {
    const [x,y]=pts[a.getState_Value()];
    check(await read(() => attributes.modify(a.getState_PrimitiveId(),
      {x,y:y===740?930:490,rotation:0,alignMode:3,fontSize:39,lineWidth:6,keyVisible:false,valueVisible:true})),
      'Check reference position');
  }
  for (const [x,y,s,size] of marks)
    check(await read(() => text.create(3,x,y,s,'default',size,size>45?8:6,3,0,false,0,false,false)), 'Missing '+s);
  await active.verify();
});
check((await read(() => pours.rebuildAllCopperRegions()))?.length, 'Could not fill GND');
const remaining = (await read(readRatlines)).length;
const detail = await read(() => drc.checkDetailed());
const clean = remaining===0 && detail.state==='passed' && detail.failedItems===0 && cleanPcbDrc(true,detail);
check(cfg.action==='prepare' ? remaining===2 : clean, 'Unexpected ratlines or DRC. Discard this teaching copy.');
const saved = await read(() => eda.pcb_Document.save());
return { ok:saved && (cfg.action==='prepare' ? remaining===2 : clean), ...preview, pairs,
         saved, remaining, complete:clean, drc:detail };
