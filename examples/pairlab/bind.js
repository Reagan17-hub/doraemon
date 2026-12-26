// @eda-invoke schematic
// Read-only. Bind one unmodified PairLab teaching input to the selected project and tab.
// Do not carry the output over to a different project directory or a later session.
const cfg = globalThis.__PAIRLAB_INPUT__;
const check = (ok, message) => { if (!ok) throw Error(message); };
check(cfg && typeof cfg === 'object' && !('projectId' in cfg) && !('pcbUuid' in cfg),
      'Use an unbound teaching input');
const project = await sch.project();
const active = () => eda.dmt_SelectControl.getCurrentDocumentInfo();
const tab = await active();
check(project.friendlyName === 'PairLab' && tab?.uuid && tab.parentProjectUuid === project.uuid,
      'Select the intended PairLab copy');
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const boards = await eda.dmt_Board.getAllBoardsInfo();
check(pages.length === 1 && pages[0].name === 'P1' && boards.length === 1 &&
      boards[0].pcb?.uuid && pages[0].parentSchematicUuid &&
      pages[0].parentSchematicUuid === boards[0].schematic?.uuid,
      'Use a single linked P1 page and PCB');
const scoped = { ...cfg, projectId: project.uuid };
if (cfg.pageName === 'P1' && cfg.createPageIfMissing === false && cfg.components?.length === 4) {
  check(tab.uuid === pages[0].uuid, 'Activate P1 first');
  const { parts, flags } = await sch.items();
  const wires = await eda.sch_PrimitiveWire.getAll();
  check(!parts.length && !flags.length && Array.isArray(wires) && !wires.length,
        'Use an empty P1. Do not repeat schematic creation');
} else {
  check(tab.documentType === 3 && tab.uuid === boards[0].pcb.uuid, 'Activate the linked PCB first');
  check((cfg.width_mm === 40.64 && cfg.height_mm === 25.4 && cfg.replaceExisting === false) ||
        cfg.placements?.length === 4, 'Use outline.json or placement.json');
  const parts = await eda.pcb_PrimitiveComponent.getAll();
  const refs = new Set(['J1', 'J2', 'J3', 'J4']);
  check(parts.length === 4 && parts.every(p => refs.delete(p.getState_Designator()) &&
        p.getState_SupplierId() === 'C49257'), 'Check imported headers');
  for (const api of [eda.pcb_PrimitiveLine, eda.pcb_PrimitiveVia, eda.pcb_PrimitivePour])
    check((await api.getAll()).length === 0, 'Use a fresh, unrouted board');
  scoped.pcbUuid = tab.uuid;
}
const after = await active();
check(after?.uuid === tab.uuid && after.tabId === tab.tabId && after.parentProjectUuid === project.uuid &&
      (await eda.dmt_Project.getCurrentProjectInfo())?.uuid === project.uuid,
      'Project or active tab changed. Read the copy again');
return scoped;
