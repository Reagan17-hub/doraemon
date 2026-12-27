// @eda-invoke pcb
// Width-only edit of one existing line. The host owns this temporary project.
const cfg = globalThis.__WIDTH_TRIAL__;
const need = (ok,message) => { if (!ok) throw Error(message); };
const { pcb_PrimitiveLine:lines, pcb_Drc:drc, pcb_PrimitivePour:pours } = eda;
need(cfg?.projectId && cfg.pcbUuid && cfg.copyName && Array.isArray(cfg.remove) &&
     cfg.remove.length===1 && Array.isArray(cfg.add) && cfg.add.length===1 &&
     Array.isArray(cfg.pins) && cfg.pins.length===2 && typeof cfg.net==='string' && cfg.net.trim() &&
     Array.isArray(cfg.ends) && cfg.ends.length===2 && new Set(cfg.ends).size===2 &&
     Array.isArray(cfg.coverage) && cfg.coverage.length &&
     cfg.pins.every((p,i)=>p?.ref && p.pin && p.id && p.net===cfg.net && p.layer===1 &&
       cfg.ends[i]===p.ref+'.'+p.pin && [p.x_mm,p.y_mm].every(Number.isFinite)) &&
     [cfg.fromMil,cfg.toMil,cfg.maxChangeMm].every(v=>Number.isFinite(v)&&v>0&&v<=1000) &&
     [cfg.fromMil,cfg.toMil].every(v=>Number.isInteger(v*10)) &&
     cfg.fromMil<cfg.toMil,'Unbound width trial');
const tab=await pinnedPcb(cfg), run=tab.call;
const project=await run(()=>eda.dmt_Project.getCurrentProjectInfo());
need(project?.uuid===cfg.projectId && project.friendlyName===cfg.copyName,'Wrong width-trial copy');
const tick=v=>{
  const n=Math.round(v*1e7);
  need(Number.isFinite(v) && Number.isSafeInteger(n),'Invalid width or coordinate');
  return n;
};
const order=(a,b)=>a[0]-b[0] || a[1]-b[1];
const ends=t=>[[tick(t.x1_mm),tick(t.y1_mm)],[tick(t.x2_mm),tick(t.y2_mm)]].sort(order);
const shape=t=>JSON.stringify([t.net,t.layer,t.primitiveLock,...ends(t)]);
const key=t=>JSON.stringify([shape(t),tick(t.width_mm)]);
const original=cfg.remove[0], next=cfg.add[0];
const span=Math.hypot(original.x2_mm-original.x1_mm,original.y2_mm-original.y1_mm);
const lengthOK=t=>Number.isFinite(t.length_mm) && t.length_mm>0 &&
  Math.abs(t.length_mm-Math.hypot(t.x2_mm-t.x1_mm,t.y2_mm-t.y1_mm))<1e-7;
need(original.layer===1 && original.net===cfg.net && original.primitiveLock===false &&
     lengthOK(original) && lengthOK(next) &&
     Number.isFinite(original.width_mm) && Number.isFinite(next.width_mm) &&
     shape(original)===shape(next) && span>0 && span<=cfg.maxChangeMm+1e-10 &&
     Math.abs(original.width_mm-cfg.fromMil*.0254)<1e-9 &&
     Math.abs(next.width_mm-cfg.toMil*.0254)<1e-9,'Only widen the approved top segment');
const keys=rows=>JSON.stringify(rows.map(key).sort());
need(cfg.coverage.every(t=>t.net===cfg.net && t.layer===1 && lengthOK(t)) &&
     cfg.coverage.filter(t=>key(t)===key(original)).length===1,'Check the complete target leg');
const contact=(pt,pin)=>Math.hypot(pt[0]/1e7-pin.x_mm,pt[1]/1e7-pin.y_mm)<.0011;
let joint=null;
for(const t of cfg.coverage){
  const [a,b]=ends(t);
  const match=p=>joint ? order(p,joint)===0 : contact(p,cfg.pins[0]);
  need(match(a)!==match(b),'Unexpected leg endpoints or ambiguous connection');
  joint=match(a) ? b : a;
}
need(contact(joint,cfg.pins[1]),'Unexpected end of leg');
if(cfg.merge!==undefined){
  const m=cfg.merge;
  need(m && Array.isArray(m.remove) && m.remove.length===3 && Array.isArray(m.add) &&
    m.add.length===1 && keys(m.remove)===keys(cfg.coverage) && m.remove.every(lengthOK) &&
    key(cfg.coverage[1])===key(original),'Unexpected merge inventory');
  const merged=m.add[0], [a,b]=ends(merged);
  need(merged.net===cfg.net && merged.layer===1 && merged.primitiveLock===false &&
    merged.width_mm===next.width_mm && order(a,b)<0 && lengthOK(merged) &&
    ((contact(a,cfg.pins[0])&&contact(b,cfg.pins[1])) ||
      (contact(a,cfg.pins[1])&&contact(b,cfg.pins[0]))),'Unexpected merge target');
  const onLine=p=>(BigInt(b[0])-BigInt(a[0]))*(BigInt(p[1])-BigInt(a[1]))===
    (BigInt(b[1])-BigInt(a[1]))*(BigInt(p[0])-BigInt(a[0]));
  let cursor=a;
  const tiles=m.remove.map(t=>{
    need(t.primitiveLock===false && (key(t)===key(original) || t.width_mm===next.width_mm),
      'Cannot change a neighbour');
    return ends(t);
  }).sort((x,y)=>order(x[0],y[0]));
  for(const [start,end] of tiles){
    need(order(cursor,start)===0 && order(start,end)<0 && onLine(end),'Gap, overlap or bend in merge');
    cursor=end;
  }
  need(order(cursor,b)===0,'Merge changes the endpoints');
}
function row(t) {
  return {net:t.getState_Net(),layer:t.getState_Layer(),primitiveLock:t.getState_PrimitiveLock(),
    x1_mm:t.getState_StartX()*.0254,y1_mm:t.getState_StartY()*.0254,
    x2_mm:t.getState_EndX()*.0254,y2_mm:t.getState_EndY()*.0254,width_mm:t.getState_LineWidth()*.0254};
}
async function inventory(){
  const linesNow=await run(()=>lines.getAll());
  const map=new Map(), leg=[];
  for(const t of linesNow){
    const id=t.getState_PrimitiveId();
    need(id && !map.has(id),'Missing or repeated line ID');
    const current=row(t);
    map.set(id,key(current));
    if(current.net===cfg.net)leg.push(id);
  }
  return {map,leg};
}
async function gate(){
  const ratlines=(await run(readRatlines)).length;
  const detail=await run(()=>drc.checkDetailed());
  const {state,failedItems,totalCount,violations}=detail;
  const ok=ratlines===0 && state==='passed' && failedItems===0 && cleanPcbDrc(true,detail);
  return {ok,ratlines,state,failedItems,totalCount,violations:violations?.slice(0,8)};
}
async function scope(){
  const all=await run(()=>eda.pcb_PrimitivePad.getAll());
  const pads=all.filter(p=>p.getState_Net()===cfg.net);
  const vias=await run(()=>eda.pcb_PrimitiveVia.getAll());
  need(pads.length===2 && !vias.some(v=>v.getState_Net()===cfg.net),'Check the selected two-pad net');
  const devices=await run(()=>eda.pcb_PrimitiveComponent.getAll());
  for(const pin of cfg.pins){
    const parts=devices.filter(p=>p.getState_Designator()===pin.ref);
    need(parts.length===1 && parts[0].getState_PrimitiveId()===pin.id,'Changed component');
    const pins=await run(()=>eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(pin.id));
    need(pins.filter(p=>String(p.getState_PadNumber())===pin.pin && p.getState_Net()===cfg.net &&
      p.getState_Layer()===1 && Math.hypot(pin.x_mm-p.getState_X()*.0254,pin.y_mm-p.getState_Y()*.0254)<.0011
    ).length===1,'Changed top terminal');
  }
  for(const get of [()=>drc.getAllDifferentialPairs(),()=>drc.getAllEqualLengthNetGroups(),()=>drc.getAllPadPairGroups()]){
    const result=await run(get);
    need(result && typeof result==='object' && !Object.keys(result).length,'Review routing groups');
  }
}
const before=await gate();
need(before.ok,'Use a fully routed DRC-clean copy');
await scope();
const {map:old,leg}=await inventory(), hits=[...old].filter(([id,k])=>k===key(original));
need(hits.length===1 && JSON.stringify(leg.map(id=>old.get(id)).sort())===keys(cfg.coverage),
     'Missing or ambiguous width target');
const id=hits[0][0];
async function confirm(){
  const {map:now}=await inventory();
  if(!cfg.merge){
    need(now.size===old.size && [...old].every(([k,v])=>now.get(k)===(k===id ? key(next) : v)),
         'Unplanned line changes during width edit');
    return 1;
  }
  const extra=[...now].filter(([k])=>!old.has(k));
  need(extra.length===1 && extra[0][1]===key(cfg.merge.add[0]) &&
       [...old].every(([k,v])=>leg.includes(k) ? !now.has(k) : now.get(k)===v),
       'Unplanned split, merge or other line change');
  return 3;
}
let removed;
await tab.verify();
await pcbGroup('Width trial / '+cfg.net,async()=>{
  if(cfg.merge){
    // A Pro 4.1.126 auto-merge looked correct in memory but reverted on reopen.
    // Recreate only the exact prechecked union on this disposable copy.
    const t=cfg.merge.add[0], mil=mm=>mm/.0254;
    need(await run(()=>lines.delete(leg)),'Cannot remove the approved three lines');
    need(await run(()=>lines.create(t.net,1,mil(t.x1_mm),mil(t.y1_mm),mil(t.x2_mm),mil(t.y2_mm),
                                    cfg.toMil,false)),'Cannot rebuild the straight leg');
  }else{
    need(await run(()=>lines.modify(id,{lineWidth:cfg.toMil})),'Width edit failed');
  }
  const actual=await run(()=>lines.get(id));
  removed=await confirm();
  need(removed===3 ? !actual : actual && key(row(actual))===key(next),'Line changed after width update');
  await tab.verify();
});
need((await run(()=>pours.rebuildAllCopperRegions()))?.length,'No ground fill after edit');
const after=await gate();
if(!after.ok)return {ok:false,before,after,saved:false};
await scope();
need((await confirm())===removed,'Line changes after commit');
need(await run(()=>eda.pcb_Document.save()),'Width trial save failed');
return {ok:true,before,after,saved:true,...tab.scope,removed,added:1};
