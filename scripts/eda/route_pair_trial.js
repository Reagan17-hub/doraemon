// @eda-invoke pcb
// Internal to pair-trial. The host owns the temporary file project and reopens it after saving.
const cfg = globalThis.__PAIR_TRIAL__;
const check = (condition, message) => { if (!condition) throw Error(message); };
check(cfg?.projectId && cfg.pcbUuid && cfg.copyName && cfg.pair &&
      Array.isArray(cfg.nets) && cfg.nets.length === 2 && cfg.nets.every(Boolean) &&
      cfg.nets[0] !== cfg.nets[1] && Array.isArray(cfg.remove) && cfg.remove.length >= 2 &&
      Array.isArray(cfg.add) && cfg.add.length === 10, 'Incomplete pair trial');
const tab = await pinnedPcb(cfg);
const run = tab.call;
const project = await run(() => eda.dmt_Project.getCurrentProjectInfo());
check(project?.uuid === cfg.projectId && project.friendlyName === cfg.copyName, 'Wrong copy for pair trial');
const {pcb_Drc: drc, pcb_PrimitiveLine: lines, pcb_PrimitivePour: pours} = eda;
const groups = async fn => {
  const value = await run(fn);
  check(value && typeof value === 'object', 'Missing group inventory');
  return Object.values(value);
};
async function requirePair() {
  const pairs = await groups(() => drc.getAllDifferentialPairs());
  const selected = pairs.filter(p => p.name === cfg.pair ||
     cfg.nets.includes(p.positiveNet) || cfg.nets.includes(p.negativeNet));
  check(selected.length === 1 && selected[0].name === cfg.pair &&
      selected[0].positiveNet === cfg.nets[0] && selected[0].negativeNet === cfg.nets[1],
      'Pair assignment or polarity changed');
  check(!(await groups(() => drc.getAllEqualLengthNetGroups())).length &&
        !(await groups(() => drc.getAllPadPairGroups())).length, 'Review matching groups in the editor');
}
const tick = v => Math.round(v*1e7);
const point = (row, end) => [tick(row['x'+end+'_mm']),tick(row['y'+end+'_mm'])];
const key = row => JSON.stringify([row.net,row.layer,row.primitiveLock,tick(row.width_mm),
                                   ...[point(row,1),point(row,2)].sort()]);
const keys = items => JSON.stringify(items.map(key).sort());
const width = cfg.remove[0].width_mm;
for (const t of [...cfg.remove,...cfg.add]) {
  check(cfg.nets.includes(t.net) && t.layer === 1 && t.primitiveLock === false &&
    [t.x1_mm,t.x2_mm,t.y1_mm,t.y2_mm,t.width_mm].every(Number.isFinite) && width > 0 &&
    Math.abs(t.width_mm-width) < 1e-9 && String(point(t,1)) !== String(point(t,2)),
    'Only unlocked, constant width L1 pair segments are permitted');
}
function ends(items) {
  const graph = new Map();
  const link = (a,b) => {
    if (!graph.has(a)) graph.set(a,new Set());
    const edges = graph.get(a);
    check(edges.size < 2 && !edges.has(b), 'Branch or repeated line');
    edges.add(b);
  };
  for (const t of items) {
    const a = String(point(t,1)), b = String(point(t,2));
    link(a,b); link(b,a);
  }
  const terminals = [...graph.keys()].filter(k=>graph.get(k).size === 1);
  const visited = new Set(terminals.slice(0,1));
  for (const a of visited) for (const b of graph.get(a)) visited.add(b);
  check(terminals.length === 2 && visited.size === graph.size, 'Disconnected pair leg');
  return JSON.stringify(terminals.sort());
}
for (const net of cfg.nets) {
  const target = cfg.add.filter(t=>t.net===net);
  check(target.length === 5 && ends(target) === ends(cfg.remove.filter(t=>t.net===net)),
        'Keep both original endpoints on ' + net);
}
const current = async () => (await run(()=>lines.getAll())).map(l=>({
  net:l.getState_Net(), layer:l.getState_Layer(), primitiveLock:l.getState_PrimitiveLock(),
  id:l.getState_PrimitiveId(), width_mm:l.getState_LineWidth()*.0254,
  x1_mm:l.getState_StartX()*.0254, x2_mm:l.getState_EndX()*.0254,
  y1_mm:l.getState_StartY()*.0254, y2_mm:l.getState_EndY()*.0254
}));
const gate = async () => {
  const ratlines=(await run(readRatlines)).length;
  const detail=await run(()=>drc.checkDetailed());
  const {state,failedItems,totalCount,violations} = detail;
  const ok=ratlines===0 && state==='passed' && failedItems===0 && cleanPcbDrc(true,detail);
  return {ok,ratlines,state,failedItems,totalCount,violations:violations?.slice(0,8)};
};
await requirePair();
const before = await gate();
check(before.ok, 'Pair copy must start with a clean DRC and no airwires');
const inventory = await current();
const source = inventory.filter(t=>cfg.nets.includes(t.net));
const untouched = inventory.filter(t=>!cfg.nets.includes(t.net));
const ids = source.map(t=>t.id);
check(keys(source)===keys(cfg.remove) && ids.every(Boolean) && new Set(ids).size===ids.length,
      'Copper differs from the approved source pair');
const mil = x => x/.0254;
await tab.verify();
await pcbGroup('Pair trial / ' + cfg.pair, async () => {
  check(await run(()=>lines.delete(ids)), 'Cannot remove trial segments');
  for (const t of cfg.add) {
    check(await run(()=>lines.create(t.net,1,mil(t.x1_mm),mil(t.y1_mm),mil(t.x2_mm),mil(t.y2_mm),
                                       mil(t.width_mm),false)), 'Cannot create pair segment');
  }
  await tab.verify();
});
check((await run(()=>pours.rebuildAllCopperRegions()))?.length, 'Check ground fill');
const after=await gate();
if (!after.ok) return {ok:false,before,after,saved:false};
await requirePair();
check(keys(await current())===keys([...untouched,...cfg.add]), 'Unexpected other copper or pair geometry');
check(await run(()=>eda.pcb_Document.save()), 'Could not save pair trial');
return {ok:true,before,after,saved:true,...tab.scope,removed:ids.length,added:cfg.add.length};
