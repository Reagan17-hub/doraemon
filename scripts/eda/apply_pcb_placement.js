// @eda-invoke pcb
// Apply an explicit placement on a working copy. Refuse missing coordinates and
// mismatched locks before editing. Keep existing side / angle when unspecified.
const plan = globalThis.__PCB_PLACE__;
if (!Array.isArray(plan?.placements) || !plan.placements.length) throw new Error('Expected placements');
const active = await requirePcb(plan);
const ox = plan.origin_x_mm ?? 0, oy = plan.origin_y_mm ?? 0;
const toMil = value => Math.round(value / 0.0254 * 100) / 100;
const normalize = value => String(value || '').trim().toUpperCase();
const collect = async () => {
  const parts = new Map();
  for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
    const ref = normalize(c.getState_Designator?.() ?? c.designator);
    if (!ref) continue;
    if (parts.has(ref)) throw new Error('Ambiguous ' + ref);
    const footprint = c.getState_Footprint?.() ?? c.footprint;
    parts.set(ref, {
      id: c.getState_PrimitiveId?.() ?? c.primitiveId,
      lcsc: normalize(c.getState_SupplierId?.() ?? c.supplierId ?? c.otherProperty?.['Supplier Part']),
      mpn: c.getState_ManufacturerId?.() ?? c.manufacturerId ?? c.otherProperty?.['Manufacturer Part'],
      footprint: footprint?.name ?? c.otherProperty?.Footprint, localFootprint: footprint?.uuid,
      x: c.getState_X?.() ?? c.x, y: c.getState_Y?.() ?? c.y,
      layer: c.getState_Layer?.() ?? c.layer, rotation: c.getState_Rotation?.() ?? c.rotation,
      primitiveLock: c.getState_PrimitiveLock?.() ?? c.primitiveLock,
    });
  }
  return parts;
};
const samePose = (c, p) => c && c.layer === p.layer &&
  Math.abs(c.x - p.x) < 0.011 && Math.abs(c.y - p.y) < 0.011 &&
  Math.abs((c.rotation - p.rotation) - 360 * Math.round((c.rotation - p.rotation) / 360)) < 1e-5;
const before = await collect();
const targets = new Map(), moved = [], skippedLocked = [], unchanged = [], missing = [], conflicts = [];
const identityConflicts = [];
const report = () => ({ moved, skippedLocked, unchanged, missing, conflicts, identityConflicts,
  movedCount: moved.length, skippedLockedCount: skippedLocked.length, missingCount: missing.length });
for (const p of plan.placements) {
  const des = normalize(p.designator);
  if (!des || targets.has(des) || ![p.x_mm, p.y_mm, ox, oy].every(Number.isFinite) ||
      (p.lock !== undefined && typeof p.lock !== 'boolean')) throw new Error('Invalid or duplicate placement ' + des);
  const old = before.get(des);
  if (!old) { missing.push(des); continue; }
  // A project-local UUID is not a library UUID. Check the actual placed
  // identity before *any* edit and pin its local ID across both readbacks.
  if (p.lcsc || p.mpn || p.footprint || p.footprintSource || p.footprintUuid) {
    const expected = {lcsc: normalize(p.lcsc), mpn: p.mpn, footprint: p.footprint};
    if (!/^C(?!99)[1-9][0-9]*$/.test(expected.lcsc) || !old.localFootprint ||
        !old.footprint || (p.footprintSource && (!p.mpn || !p.footprint)) ||
        Object.entries(expected).some(([k,v]) => v && old[k] !== v)) {
      identityConflicts.push({designator: des, expected, actual: {
        lcsc: old.lcsc, mpn: old.mpn, footprint: old.footprint, localFootprint: old.localFootprint,
      }});
    }
  }
  const layer = p.layer === undefined ? old.layer : ({ TOP: 1, BOTTOM: 2 })[normalize(p.layer)];
  const rotation = p.rotation ?? old.rotation;
  if (!old.id || typeof old.primitiveLock !== 'boolean' || ![1, 2].includes(layer) || !Number.isFinite(rotation))
    throw new Error('Verify primitive, lock, side and rotation on ' + des);
  const target = { x: toMil(ox + p.x_mm), y: toMil(oy + p.y_mm), layer, rotation,
    primitiveLock: old.primitiveLock || p.lock === true };
  if (![target.x, target.y].every(Number.isFinite)) throw new Error('Invalid placement for ' + des);
  targets.set(des, target);
  if (old.primitiveLock) {
    skippedLocked.push(des);
    if (!samePose(old, target)) conflicts.push(des);
  } else if (samePose(old, target) && old.primitiveLock === target.primitiveLock) unchanged.push(des);
  else moved.push(des);
}
if (missing.length || conflicts.length || identityConflicts.length || plan.forceUnlock) {
  return { ...report(), ok: false, moved: [], movedCount: 0,
    error: identityConflicts.length ? 'Resolve LCSC / MPN / footprint conflicts before placement' :
      'Resolve missing parts or lock conflicts before placement' };
}
const verify = async () => {
  const actual = await collect();
  for (const [ref, target] of targets) {
    const c = actual.get(ref);
    if (!samePose(c, target) || c.primitiveLock !== target.primitiveLock ||
        ['id','lcsc','mpn','footprint','localFootprint'].some(k => c[k] !== before.get(ref)[k]))
      throw new Error('Placement verification failed for ' + ref);
  }
};
if (moved.length && !plan.dryRun) {
  await requirePcb({ pcbUuid: active.uuid, projectId: active.parentProjectUuid });
  await pcbGroup('Place components', async () => {
    for (const ref of moved) {
      const result = await eda.pcb_PrimitiveComponent.modify(before.get(ref).id, targets.get(ref));
      if (!result) throw new Error('Cannot place ' + ref);
    }
    await verify();
  });
  if (!await eda.pcb_Document.save()) throw new Error('Save failed. Inspect the working copy.');
  await verify();
}
if (plan.dryRun) return { ...report(), moved: [], movedCount: 0, proposed: moved, ok: true, dryRun: true };
return { ...report(), ok: true };
