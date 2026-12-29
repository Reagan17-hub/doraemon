// @eda-invoke pcb
// Read only. Pair the actual rebuilt copper with the two manufacturing witnesses.
const cfg=globalThis.__RETURN_EXPORT__;
if (!cfg?.projectId || !cfg.pcbUuid || !cfg.reference) throw Error('Expected project, PCB and reference net');
const target=await pinnedPcb(cfg), run=target.call;
async function inspect() {
  const pours=await run(()=>eda.pcb_PrimitivePour.getAll());
  if (pours.length!==2) throw Error('Expected two reference pours');
  const result=[];
  for (const layer of [15,16]) {
    const p=pours.find(row=>row.getState_Layer()===layer);
    const id=p?.getState_PrimitiveId();
    if (!id || p.getState_Net()!==cfg.reference || p.getState_PreserveSilos()!==false ||
        p.getState_PourFillMethod()!=='solid') throw Error('Check inner layer, reference net and island settings');
    const region=await run(()=>p.getCopperRegion());
    if (!region || region.getState_PourPrimitiveId()!==id || region.getState_Layer()!==layer)
      throw Error('Rebuild both reference pours and save the source');
    const fills=region.getState_PourFills().map(f=>({
      fill:f.fill,strokeWidth:f.lineWidth,path:f.path.getSource()
    }));
    if (!fills.length) throw Error('Missing reference copper');
    result.push({id,layer,net:cfg.reference,fills});
  }
  return result;
}
async function encode(blob,limit) {
  if (!blob?.size || blob.size>limit*1024*1024) throw Error('Empty or oversized export');
  return await new Promise((resolve,reject)=>{
    const r=new FileReader();
    r.onload=()=>resolve(String(r.result).split(',')[1]);
    r.onerror=()=>reject(Error('Could not read export'));
    r.readAsDataURL(blob);
  });
}
const pours=await inspect();
const zip=await encode(await run(()=>eda.pcb_ManufactureData.getGerberFile('Return')),32);
const ipc=await encode(await run(()=>eda.pcb_ManufactureData.getIpcD356AFile('Return')),8);
const drc=await run(()=>eda.pcb_Drc.checkDetailed({includeGroups:true}));
const remaining=(await run(readRatlines)).length;
if (remaining || drc?.state!=='passed' || drc.failedItems!==0 || !cleanPcbDrc(true,drc) ||
    !zip || !ipc || JSON.stringify(pours)!==JSON.stringify(await inspect()))
  throw Error('Check DRC, ratlines and stability of the saved pours');
await target.verify();
return {ok:true,...target.scope,pours,zip,ipc,drc,remaining};
