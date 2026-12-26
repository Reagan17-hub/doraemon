// Internal read-only activation for a CLI-created trial copy. Never switch projects.
const cfg = globalThis.__OPEN_TRIAL_PCB__;
const current = await eda.dmt_Project.getCurrentProjectInfo();
if (!cfg?.projectId || current?.uuid !== cfg.projectId || !cfg.pcbUuid) throw Error('Wrong trial project');
const boards = await eda.dmt_Board.getAllBoardsInfo();
if (boards?.length !== 1 || !boards[0].schematic || boards[0].pcb?.uuid !== cfg.pcbUuid)
  throw Error('Choose an indexed project with one linked board');
const control = eda.dmt_EditorControl;
const tab = await control.openDocument(cfg.pcbUuid);
if (!tab || !await control.waitForDocumentReady(tab, 30000)) throw Error('PCB not ready');
const active = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (active?.documentType !== 3 || active.uuid !== cfg.pcbUuid || active.parentProjectUuid !== cfg.projectId)
  throw Error('Trial board identity changed');
return {ok:true, projectId:current.uuid, pcbUuid:active.uuid};
