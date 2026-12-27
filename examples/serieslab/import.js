// @eda-invoke pcb
// Internal to series-trial demo. Transfer the P1 netlist only to its linked empty copy.
const cfg=globalThis.__UPDATE__;
const tab=await pinnedPcb(cfg), run=tab.call;
const project=await run(()=>eda.dmt_Project.getCurrentProjectInfo());
if(project?.friendlyName!=='SeriesLab' || !cfg.projectId || project.uuid!==cfg.projectId)
  throw Error('Use a SeriesLab copy');
const boards=await run(()=>eda.dmt_Board.getAllBoardsInfo());
if(boards.length!==1 || boards[0].pcb.uuid!==cfg.pcbUuid || !boards[0].schematic.uuid)
  throw Error('Linked board needed');
for (const api of [eda.pcb_PrimitiveComponent,eda.pcb_PrimitiveLine,eda.pcb_PrimitivePour,
                  eda.pcb_PrimitiveVia,eda.pcb_PrimitivePad,eda.pcb_PrimitiveArc,eda.pcb_PrimitiveFill]){
  if((await run(()=>api.getAll())).length) throw Error('Use a fresh board');
}
if((await run(()=>eda.pcb_PrimitivePolyline.getAll(undefined,11))).length)
  throw Error('Use a blank board without an outline');
const imported=await run(()=>eda.pcb_Document.importChanges(boards[0].schematic.uuid,true));
const parts=await run(()=>eda.pcb_PrimitiveComponent.getAll());
const nets=await run(()=>eda.pcb_Net.getAllNetsName());
const refs=parts.map(c=>c.getState_Designator()).sort();
if(!imported || refs.join()!=='C1,C2,J1,J2,R1,R2,U1,U2' || !['GND','V3V3','IN','DRV','LINK','OUT'].every(n=>nets.includes(n)))
  throw Error('Verify the imported parts and nets');
const saved=await run(()=>eda.pcb_Document.save());
return {ok:saved,imported,saved,refs,nets};
