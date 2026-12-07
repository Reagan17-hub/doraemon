// Live JLCEDA Pro `.eprj3` opened-project status & inventory bootstrapper.
// Run immediately after opening an `.eprj3` project in JLCEDA Pro:
//   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/eprj3_project_bootstrap.js --save-value eprj3_live_status.json
const projInfo = (eda.dmt_Project && typeof eda.dmt_Project.getCurrentProjectInfo === 'function')
  ? (await eda.dmt_Project.getCurrentProjectInfo())
  : null;

const schPages = (eda.dmt_Schematic && typeof eda.dmt_Schematic.getAllSchematicPagesInfo === 'function')
  ? ((await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [])
  : [];

const pcbDocs = (eda.dmt_Pcb && typeof eda.dmt_Pcb.getAllPcbInfo === 'function')
  ? ((await eda.dmt_Pcb.getAllPcbInfo()) || [])
  : [];

let pcbSummary = null;
try {
  if (eda.pcb_PrimitiveComponent && typeof eda.pcb_PrimitiveComponent.getAll === 'function') {
    const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
    const tracks = (await eda.pcb_PrimitiveLine?.getAll?.()) || [];
    const vias = (await eda.pcb_PrimitiveVia?.getAll?.()) || [];
    const pours = (await eda.pcb_PrimitivePour?.getAll?.()) || [];
    pcbSummary = {
      components: comps.length,
      tracks: tracks.length,
      vias: vias.length,
      pours: pours.length,
    };
  }
} catch (_) {}

return {
  ok: Boolean(projInfo || schPages.length || pcbDocs.length),
  project: projInfo ? { name: projInfo.friendlyName || projInfo.name || '', uuid: projInfo.uuid || '' } : null,
  schematicPages: schPages.map((p) => ({ name: p.name || '', uuid: p.uuid || p.schematicPageUuid || '' })),
  pcbDocuments: pcbDocs.map((p) => ({ name: p.name || '', uuid: p.uuid || '' })),
  pcbSummary,
};
