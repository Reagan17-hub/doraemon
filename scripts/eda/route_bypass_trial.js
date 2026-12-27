// @eda-invoke pcb
// Internal to bypass-trial. Only the host creates and owns the temporary file project.
const cfg = globalThis.__BYPASS_TRIAL__;
const check = (ok, message) => { if (!ok) throw Error(message); };
const pair = v => Array.isArray(v) && v.length===2 && v.every(Number.isFinite);
check(cfg?.projectId && cfg.pcbUuid && cfg.copyName && cfg.cap?.primitiveId && cfg.ic?.primitiveId &&
      cfg.cap.designator?.toUpperCase().startsWith('C') && cfg.cap.supplierPart &&
      cfg.cap.primitiveLock===false && cfg.ic.primitiveLock===true &&
      pair(cfg.originMil) && pair(cfg.targetMil) && pair(cfg.offsetMil) &&
      cfg.offsetMil.every((d,i)=>Math.abs(d)<=5000 && Math.abs(d*10-Math.round(d*10))<1e-7 &&
        Math.abs(cfg.originMil[i]+d-cfg.targetMil[i])<1e-7) &&
      Array.isArray(cfg.pins) && cfg.pins.length===4 &&
      Array.isArray(cfg.nets) && cfg.nets.length===2 && cfg.nets.every(Boolean) &&
      cfg.nets[0]!==cfg.nets[1] && Array.isArray(cfg.remove) && cfg.remove.length>=2 &&
      cfg.remove.length<=48 && Array.isArray(cfg.add) && cfg.add.length>=2 && cfg.add.length<=6,
      'Incomplete bypass trial');
const tab=await pinnedPcb(cfg), run=tab.call;
const project=await run(()=>eda.dmt_Project.getCurrentProjectInfo());
check(project?.uuid===cfg.projectId && project.friendlyName===cfg.copyName,'Wrong trial copy');
const {pcb_PrimitiveLine:lines,pcb_PrimitiveComponent:parts,pcb_PrimitivePour:pours,pcb_Drc:drc}=eda;
const tick=v=>Math.round(v*1e7);
const pt=(t,i)=>[tick(t['x'+i+'_mm']),tick(t['y'+i+'_mm'])];
const key=t=>JSON.stringify([t.net,t.layer,t.primitiveLock,tick(t.width_mm),...[pt(t,1),pt(t,2)].sort()]);
const keys=rows=>JSON.stringify(rows.map(key).sort());
const mil=mm=>mm/.0254;
const current=async()=>(await run(()=>lines.getAll())).map(t=>({
  id:t.getState_PrimitiveId(),net:t.getState_Net(),layer:t.getState_Layer(),
  primitiveLock:t.getState_PrimitiveLock(),width_mm:t.getState_LineWidth()*.0254,
  x1_mm:t.getState_StartX()*.0254,y1_mm:t.getState_StartY()*.0254,
  x2_mm:t.getState_EndX()*.0254,y2_mm:t.getState_EndY()*.0254
}));
const gate=async()=>{
  const ratlines=(await run(readRatlines)).length;
  const detail=await run(()=>drc.checkDetailed());
  const {state,failedItems,totalCount,violations}=detail;
  const ok=!ratlines && state==='passed' && failedItems===0 && cleanPcbDrc(true,detail);
  return {ok,ratlines,state,failedItems,totalCount,violations:violations?.slice(0,8)};
};
async function terminals(moved) {
  const devices=await run(()=>parts.getAll());
  const coords=[];
  for (const part of [cfg.ic,cfg.cap]) {
    const cap=part===cfg.cap;
    const list=devices.filter(c=>c.getState_Designator()===part.designator);
    const c=list[0];
    check(list.length===1 && c.getState_PrimitiveId()===part.primitiveId &&
          c.getState_Layer()===1 && c.getState_PrimitiveLock()===part.primitiveLock &&
          c.getState_SupplierId()===part.supplierPart && c.getState_UniqueId()===part.uniqueId &&
          Math.abs((c.getState_Rotation()-part.rotation+720)%360)<.00001,'Component identity or pose changed');
    const pins=await run(()=>parts.getAllPinsByPrimitiveId(part.primitiveId));
    if (cap) {
      const [x,y]=moved ? cfg.targetMil : cfg.originMil;
      check(pins.length===2 && Math.abs(c.getState_X()-x)<1e-6 && Math.abs(c.getState_Y()-y)<1e-6,
            'Read back the two-pad capacitor location');
    }
    for(const i of cap ? [1,2]:[0,3]) {
      const expected=cfg.pins[i];
      const match=pins.filter(p=>String(p.getState_PadNumber())===expected.pin);
      const p=match[0];
      check(expected.ref===part.designator && match.length===1 &&
            p.getState_Layer()===1 && p.getState_Net()===cfg.nets[i>>1],'Wrong pad or net');
      coords[i]=[p.getState_X(),p.getState_Y()].map(v=>tick(v*.0254));
    }
  }
  return coords;
}
function confirmLeads(rows, pads) {
  const close=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1])<=11000;
  for (const [i,net] of cfg.nets.entries()) {
    const edges=rows.filter(t=>t.net===net), width=cfg.remove.find(t=>t.net===net)?.width_mm;
    check(edges.length && width>0,'Missing lead on '+net);
    const graph=new Map();
    const link=(a,b)=>{
      const k=String(a), ends=graph.get(k) || [];
      check(ends.length<2 && !ends.some(v=>String(v)===String(b)),'Branch or repeated edge');
      graph.set(k,[...ends,b]);
    };
    for(const t of edges) {
      check(t.layer===1 && t.primitiveLock===false && Math.abs(t.width_mm-width)<1e-9 &&
          [t.x1_mm,t.y1_mm,t.x2_mm,t.y2_mm,t.width_mm].every(Number.isFinite) &&
          String(pt(t,1))!==String(pt(t,2)),'Unexpected lead width, layer or lock');
      link(pt(t,1),pt(t,2)); link(pt(t,2),pt(t,1));
    }
    const ends=[...graph.keys()].filter(k=>graph.get(k).length===1);
    const seen=new Set(ends.slice(0,1));
    for(const k of seen) for(const v of graph.get(k)) seen.add(String(v));
    const [a,b]=ends.map(k=>k.split(',').map(Number));
    const start=pads[2*i], end=pads[2*i+1];
    check(ends.length===2 && seen.size===graph.size &&
          ((close(a,start)&&close(b,end))||(close(b,start)&&close(a,end))),'Wrong endpoints on '+net);
  }
}
for (const fn of [()=>drc.getAllDifferentialPairs(),()=>drc.getAllEqualLengthNetGroups(),
                  ()=>drc.getAllPadPairGroups()]) {
  const rows=await run(fn);
  check(rows && typeof rows==='object' && !Object.keys(rows).length,'Review routing groups');
}
check([...cfg.remove,...cfg.add].every(t=>cfg.nets.includes(t.net)),'Unexpected net');
const before=await gate();
check(before.ok,'Use a DRC-clean, fully connected copy');
const tips=await terminals(false);
confirmLeads(cfg.remove,tips);
const future=tips.map((p,i)=>i===1||i===2 ? p.map((n,k)=>n+tick(cfg.offsetMil[k]*.0254)) : p);
confirmLeads(cfg.add,future);
const inventory=await current(), remove=new Set(cfg.remove.map(key));
const rows=inventory.filter(t=>remove.has(key(t))), ids=rows.map(t=>t.id);
const untouched=inventory.filter(t=>!remove.has(key(t)));
check(ids.every(Boolean) && new Set(ids).size===ids.length && keys(rows)===keys(cfg.remove),
      'Original leads have changed');
await tab.verify();
await pcbGroup('Bypass trial / '+cfg.cap.designator,async()=>{
  check(await run(()=>lines.delete(ids)),'Cannot remove original leads');
  if(cfg.offsetMil.some(Boolean)) {
    const [x,y]=cfg.targetMil;
    check(await run(()=>parts.modify(cfg.cap.primitiveId,{x,y})),'Cannot translate the capacitor');
  }
  check(JSON.stringify(await terminals(true))===JSON.stringify(future),'Pad offsets changed');
  for(const t of cfg.add)
    check(await run(()=>lines.create(t.net,1,mil(t.x1_mm),mil(t.y1_mm),mil(t.x2_mm),mil(t.y2_mm),
                                     mil(t.width_mm),false)),'Could not draw lead');
  await tab.verify();
});
check((await run(()=>pours.rebuildAllCopperRegions()))?.length,'Check ground fill');
const after=await gate();
if(!after.ok) return {ok:false,before,after,saved:false};
check(keys(await current())===keys([...untouched,...cfg.add]),'Unexpected copper change');
check(await run(()=>eda.pcb_Document.save()),'Save failed');
return {ok:true,before,after,saved:true,...tab.scope,removed:ids.length,added:cfg.add.length};
