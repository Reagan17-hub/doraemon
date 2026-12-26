// @eda-invoke pcb
// Read the pour and manufacturing files in the very same scoped document.
const cfg = globalThis.__PLANE_EXPORT__;
if (!cfg?.projectId || !cfg.pcbUuid || !cfg.net) throw Error('Expected project, PCB and reference net');
const target = await pinnedPcb(cfg);
async function readPour() {
  const pours = await target.call(() => eda.pcb_PrimitivePour.getAll());
  if (pours.length !== 1) throw Error('Use one solid bottom pour');
  const p = pours[0], id = p.getState_PrimitiveId();
  if (!id || p.getState_Layer() !== 2 || p.getState_Net() !== cfg.net ||
      p.getState_PreserveSilos() !== false || p.getState_PourFillMethod() !== 'solid')
    throw Error('Check bottom reference, islands and fill');
  const region = await target.call(() => p.getCopperRegion());
  if (!region || region.getState_PourPrimitiveId() !== id || region.getState_Layer() !== 2)
    throw Error('Rebuild the reference pour');
  const fills = region.getState_PourFills().map(f => ({
    fill:f.fill, strokeWidth:f.lineWidth, path:f.path.getSource()
  }));
  if (!fills.length) throw Error('Empty fill');
  return {id, net:cfg.net, fills};
}
const pour = await readPour();
const blob = await target.call(() => eda.pcb_ManufactureData.getGerberFile('Plane'));
if (!blob?.size || blob.size > 32*1024*1024) throw Error('Missing or oversized Gerber ZIP');
const zip = await new Promise((resolve,reject) => {
  const r = new FileReader();
  r.onload = () => resolve(String(r.result).split(',')[1]);
  r.onerror = () => reject(Error('Gerber read failed'));
  r.readAsDataURL(blob);
});
if (!zip || JSON.stringify(pour) !== JSON.stringify(await readPour()))
  throw Error('Pour changed during export');
await target.verify();
return {ok:true, ...target.scope, pour, zip};
