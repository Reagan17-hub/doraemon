// Read-only project inventory. A headless CLI session can appear before its project tree.
// python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/eprj3_project_bootstrap.js --save-value live.json
const project = eda.dmt_Project;
if (!project?.getCurrentProjectInfo) return { ok: false, error: 'Project inventory API unavailable' };
const info = await project.getCurrentProjectInfo();
// The CLI session can exist before a project is bound. Poll only this state on the host.
if (!info?.uuid) return { ok: false, code: 'PROJECT_LOADING', error: 'Project not ready. Check the session.' };
if (project.waitForReady && !await project.waitForReady(info.uuid, 30000))
  return { ok: false, error: 'Project not ready. Check the working copy and retry.' };

const pages = await eda.dmt_Schematic?.getAllSchematicPagesInfo?.();
const getPcbs = eda.dmt_Pcb?.getAllPcbsInfo ?? eda.dmt_Pcb?.getAllPcbInfo;
const boards = await getPcbs?.call(eda.dmt_Pcb);
if (!Array.isArray(pages) || !Array.isArray(boards))
  return { ok: false, error: 'Schematic or PCB inventory unavailable' };
const active = await eda.dmt_SelectControl?.getCurrentDocumentInfo?.();

let pcbSummary = null;
if (active?.uuid && boards.some(p => p.uuid === active.uuid)) {
  // Summary is optional. Never translate an unsupported count into a zero.
  const count = async api => {
    const rows = await api?.getAll?.();
    return Array.isArray(rows) ? rows.length : null;
  };
  pcbSummary = {
    components: await count(eda.pcb_PrimitiveComponent),
    tracks: await count(eda.pcb_PrimitiveLine),
    vias: await count(eda.pcb_PrimitiveVia),
    pours: await count(eda.pcb_PrimitivePour),
  };
}
const after = await eda.dmt_SelectControl?.getCurrentDocumentInfo?.();
if ((await project.getCurrentProjectInfo())?.uuid !== info.uuid ||
    (active?.parentProjectUuid && active.parentProjectUuid !== info.uuid) || after?.uuid !== active?.uuid ||
    after?.tabId !== active?.tabId ||
    (after?.parentProjectUuid && after.parentProjectUuid !== info.uuid))
  return { ok: false, error: 'Project or active tab changed while reading inventory. Retry on the copy.' };

return {
  ok: true,
  activeDocumentUuid: active?.uuid || null,
  project: { name: info.friendlyName || info.name || '', uuid: info.uuid },
  schematicPages: pages.map(p => ({ name: p.name || '', uuid: p.uuid || p.schematicPageUuid || '' })),
  pcbDocuments: boards.map(p => ({ name: p.name || '', uuid: p.uuid || '' })),
  pcbSummary,
};
