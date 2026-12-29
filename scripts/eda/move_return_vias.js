// @eda-invoke pcb
// Internal to return-via trial. Use the exact move list in a private copy.
const cfg=globalThis.__MOVE_RETURNS__;
const tab=await pinnedPcb(cfg), run=tab.call;
const need=(ok,msg)=>{ if(!ok) throw Error(msg); };
const moves=cfg?.moves;
need(cfg?.projectId===tab.scope.projectId && cfg?.pcbUuid===tab.scope.pcbUuid &&
    Array.isArray(moves) && moves.length>0 && moves.length<=64 && typeof cfg.dryRun==='boolean','Specify copy and moves');
const via=eda.pcb_PrimitiveVia;
const mm=mil=>Math.round(mil*.0254*1e5)/1e5;
const mil=val=>Math.round(val/.00254)/10;
const same=(v,p)=>mm(v.getState_X())===p[0] && mm(v.getState_Y())===p[1];
const check=(v,m)=>v.getState_Net()===cfg.reference && v.getState_PrimitiveLock()===false &&
  v.getState_ViaType()===0 && mm(v.getState_Diameter())===m.diameterMm &&
  mm(v.getState_HoleDiameter())===m.drillMm;
const initial=await run(()=>via.getAll()), chosen=[];
for (const move of moves) {
  need(cfg.reference && move.net===cfg.reference && [move.fromMm,move.toMm].every(p=>Array.isArray(p) &&
       p.length===2 && p.every(n=>Number.isFinite(n) && n>=0 && mm(mil(n))===n)),'Check net and grid');
  const match=initial.filter(v=>same(v,move.fromMm));
  need(match.length===1 && check(match[0],move) && !initial.some(v=>same(v,move.toMm)),'Check source or destination');
  const id=match[0].getState_PrimitiveId();
  need(id && !chosen.some(c=>c.id===id || c.toMm.join()===move.toMm.join()),'Duplicate source or destination');
  chosen.push({...move,id});
}
if (cfg.dryRun) return {ok:true,...tab.scope,chosen};
need(JSON.stringify(cfg.expected)===JSON.stringify(chosen),'Preview changed');
await pcbGroup('Trial reference via positions',async()=>{
  for (const m of chosen) {
    const v=await run(()=>via.modify(m.id,{x:mil(m.toMm[0]),y:mil(m.toMm[1])}));
    need(v && check(v,m) && same(v,m.toMm),'Check moved via');
  }
  await tab.verify();
});
const rebuilt=await run(()=>eda.pcb_PrimitivePour.rebuildAllCopperRegions());
const remaining=(await run(readRatlines)).length;
const drc=await run(()=>eda.pcb_Drc.checkDetailed());
const after=await run(()=>via.getAll());
need(rebuilt?.length===2 && after.length===initial.length && remaining===0 &&
    drc?.state==='passed' && drc.failedItems===0 && cleanPcbDrc(true,drc) &&
    chosen.every(m=>after.some(v=>v.getState_PrimitiveId()===m.id && check(v,m) && same(v,m.toMm))),
    'Trial failed. Review copper, via IDs, detailed DRC and ratlines.');
const saved=await run(()=>eda.pcb_Document.save());
return {ok:saved,...tab.scope,chosen,saved,reopenRequired:true};
