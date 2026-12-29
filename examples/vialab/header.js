// @eda-invoke pcb
// C49257 includes LeadShapeLayer. The layer dialog blocks even a forced import on a fresh PCB.
const cfg=globalThis.__HEADER__;
const tab=await pinnedPcb(cfg), run=tab.call;
const project=await run(()=>eda.dmt_Project.getCurrentProjectInfo());
if (!cfg?.projectId || cfg.projectId!==project?.uuid || project.friendlyName!=='ViaLab' ||
    tab.scope.pcbUuid!==cfg.pcbUuid || (await run(()=>eda.pcb_PrimitiveComponent.getAll())).length)
  throw Error('Start with the empty ViaLab PCB');
const first=await run(()=>eda.pcb_Layer.getAllLayers());
// 4.1.126 includes the disabled Custom1 slot in getAllLayers().
if (first.some(l=>(l.id===71 && (l.layerStatus!==0 || l.type!=='CUSTOM' || l.locked)) ||
                  l.name==='LeadShapeLayer')) throw Error('Check occupied custom layer 71');
const id=await run(()=>eda.pcb_Layer.addCustomLayer());
if (id!==71 || !await run(()=>eda.pcb_Layer.modifyLayer(id,{name:'LeadShapeLayer'})))
  throw Error('Check the allocated layer');
const layers=await run(()=>eda.pcb_Layer.getAllLayers());
if (!layers.some(l=>l.id===71 && l.name==='LeadShapeLayer' && l.type==='CUSTOM' && l.layerStatus===1))
  throw Error('Verify the custom layer');
return {ok:await run(()=>eda.pcb_Document.save()),...tab.scope,layer:id};
