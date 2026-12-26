// @eda-invoke pcb
// Internal step for trace-trial and plane-trial. Invoke only in a new headless copy.
// The host verifies the complete board before this edit and after saving and reopening.
const cfg = globalThis.__TRACE_TRIAL__;
if (!cfg?.projectId || !cfg.pcbUuid || !cfg.copyName || !cfg.net ||
    ![1,2].includes(cfg.layer) || !Number.isFinite(cfg.widthMm) || cfg.widthMm <= 0 ||
    !Array.isArray(cfg.source) || !Array.isArray(cfg.remove) || !cfg.remove.length ||
    !Array.isArray(cfg.add) || !(cfg.slide === true ? [2,3] : [1,2]).includes(cfg.add.length))
  throw Error('Missing trace trial plan');
const scope = await pinnedPcb(cfg);
const project = await eda.dmt_Project.getCurrentProjectInfo();
if (project?.uuid !== cfg.projectId || project.friendlyName !== cfg.copyName)
  throw Error('Unexpected project for trace trial');
const key = t => {
  const ends = [[t.x1_mm,t.y1_mm],[t.x2_mm,t.y2_mm]].map(pt=>pt.map(x=>Math.round(x*1e7))).sort();
  return JSON.stringify([t.net,t.layer,t.primitiveLock,Math.round(t.width_mm*1e7),...ends]);
};
for (const t of [...cfg.remove, ...cfg.add]) {
  if (t.net !== cfg.net || t.layer !== cfg.layer || t.primitiveLock !== false ||
      ![t.x1_mm,t.y1_mm,t.x2_mm,t.y2_mm,t.width_mm].every(Number.isFinite) ||
      Math.abs(t.width_mm - cfg.widthMm) > 1e-8 || (t.x1_mm === t.x2_mm && t.y1_mm === t.y2_mm))
    throw Error('Trace net, lock, layer, width or endpoints changed');
}
const lines = eda.pcb_PrimitiveLine;
const current = new Map();
for (const l of await scope.call(() => lines.getAll())) {
  if (l.getState_Net() !== cfg.net) continue;
  const k = key({net:cfg.net,layer:l.getState_Layer(),primitiveLock:l.getState_PrimitiveLock(),
    x1_mm:l.getState_StartX()*.0254,y1_mm:l.getState_StartY()*.0254,
    x2_mm:l.getState_EndX()*.0254,y2_mm:l.getState_EndY()*.0254,width_mm:l.getState_LineWidth()*.0254});
  if (current.has(k) || !l.getState_PrimitiveId()) throw Error('Ambiguous source trace');
  current.set(k, l.getState_PrimitiveId());
}
if (JSON.stringify([...current.keys()].sort()) !== JSON.stringify(cfg.source.map(key).sort()))
  throw Error('Source copper changed since planning');
const ids = cfg.remove.map(t => current.get(key(t)));
if (!ids.every(Boolean) || new Set(ids).size !== ids.length) throw Error('Source trace missing or repeated');
if (cfg.slide === true) {
  const ends = segments => {
    const graph = new Map();
    const link = (a,b) => {
      if (!graph.has(a)) graph.set(a, new Set());
      const adjacent = graph.get(a);
      if (a === b || adjacent.has(b) || adjacent.size >= 2) throw Error('Repeated or branched slide');
      adjacent.add(b);
    };
    for (const t of segments) {
      const [a,b] = [1,2].map(i => [t['x'+i+'_mm'],t['y'+i+'_mm']].map(x => Math.round(x*1e7)).join(','));
      link(a,b);
      link(b,a);
    }
    const tips = [...graph.keys()].filter(p => graph.get(p).size === 1);
    const seen = new Set(tips.slice(0,1));
    for (const p of seen) for (const q of graph.get(p)) seen.add(q);
    if (tips.length !== 2 || graph.size !== seen.size) throw Error('Disconnected slide');
    return tips.sort();
  };
  const length = a => a.reduce((s,t) => s+Math.hypot(t.x2_mm-t.x1_mm,t.y2_mm-t.y1_mm),0);
  const original = ends(cfg.remove);
  if (cfg.layer !== 1 || ids.length !== current.size ||
      JSON.stringify(original) !== JSON.stringify(ends(cfg.add)) ||
      Math.abs(length(cfg.add)-length(cfg.remove)) > 0.00001)
    throw Error('A slide must preserve the two endpoints, layer and total length');
}
const checks = async () => {
  const ratlines = await scope.call(async () => (await readRatlines()).length);
  const drc = await scope.call(() => eda.pcb_Drc.checkDetailed());
  const clean = drc?.state === 'passed' && drc.failedItems === 0 && cleanPcbDrc(true, drc);
  return {ok:clean && ratlines === 0,ratlines,state:drc?.state,totalCount:drc?.totalCount,
          failedItems:drc?.failedItems,violations:drc?.violations?.slice(0,8)};
};
const before = await checks();
if (!before.ok) return {ok:false, before, error:'Baseline not clean', saved:false};
const mm = n => n / .0254;
await scope.verify();
await pcbGroup(cfg.slide === true ? 'Move a bend on a trial copy' : 'Shorten one trace on a trial copy', async () => {
  if (!await scope.call(() => lines.delete(ids))) throw Error('Trace deletion failed');
  for (const t of cfg.add) {
    const result = await scope.call(() => lines.create(cfg.net,cfg.layer,mm(t.x1_mm),mm(t.y1_mm),
                                                       mm(t.x2_mm),mm(t.y2_mm),mm(t.width_mm),false));
    if (!result) throw Error('Trace creation failed');
  }
  await scope.verify();
});
const pours = eda.pcb_PrimitivePour;
if ((await scope.call(() => pours.getAll())).length &&
    !(await scope.call(() => pours.rebuildAllCopperRegions()))?.length) throw Error('Verify copper fill');
const after = await checks();
if (!after.ok) return {ok:false, before, after, saved:false, error:'DRC or ratlines on trial copy'};
if (!await scope.call(() => eda.pcb_Document.save())) throw Error('Trial copy save failed');
return {ok:true, before, after, saved:true, ...scope.scope, removed:ids.length, added:cfg.add.length};
