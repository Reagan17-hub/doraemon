// @eda-invoke pcb
// Internal to return-via demo. Transfer the P1 netlist only to its linked empty copy.
const cfg=globalThis.__UPDATE__;
const tab=await pinnedPcb(cfg), run=tab.call;
const project=await run(()=>eda.dmt_Project.getCurrentProjectInfo());
if(project?.friendlyName!=='ViaLab' || !cfg.projectId || project.uuid!==cfg.projectId)
  throw Error('Use a ViaLab copy');
const boards=await run(()=>eda.dmt_Board.getAllBoardsInfo());
if(boards.length!==1 || boards[0].pcb.uuid!==cfg.pcbUuid || !boards[0].schematic.uuid)
  throw Error('Linked board needed');
for (const api of [eda.pcb_PrimitiveComponent,eda.pcb_PrimitiveLine,eda.pcb_PrimitivePour,
                  eda.pcb_PrimitiveVia,eda.pcb_PrimitivePad,eda.pcb_PrimitiveArc,eda.pcb_PrimitiveFill]){
  if((await run(()=>api.getAll())).length) throw Error('Use a fresh board');
}
const edges=await run(()=>eda.pcb_PrimitivePolyline.getAll(undefined,11));
if(edges.length!==1 || JSON.stringify(edges[0].getState_Polygon().getSource())!==
    JSON.stringify([0,0,'L',0,1300,2000,1300,2000,0,0,0])) throw Error('Check ViaLab frame');
const layers=await run(()=>eda.pcb_Layer.getAllLayers());
if(!layers.some(l=>l.id===71 && l.type==='CUSTOM' && l.name==='LeadShapeLayer' && l.layerStatus===1))
  throw Error('Enable the header footprint layer in the clean copy first');
const imported=await run(()=>eda.pcb_Document.importChanges(boards[0].schematic.uuid,true));
const parts=await run(()=>eda.pcb_PrimitiveComponent.getAll());
const nets=await run(()=>eda.pcb_Net.getAllNetsName());
const refs=parts.map(c=>c.getState_Designator()).sort();
if(!imported || refs.join()!=='C1,C2,J1,J2,J3,R1,R2,R3,U1,U2' || !['GND','V3V3','IN','DRV_A','DRV_B','OUT_A','OUT_B'].every(n=>nets.includes(n)))
  throw Error('Verify the imported parts and nets');
const saved=await run(()=>eda.pcb_Document.save());
return {ok:saved,imported,saved,refs,nets};
