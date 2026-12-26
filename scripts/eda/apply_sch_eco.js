// @eda-invoke schematic
// Apply a reviewed sch-diff patch on a working copy. No implicit page selection,
// retry, wire removal, component recreation or direct writes to project files.
const eco = globalThis.__SCH_ECO__;
if (!eco?.pageName) throw new Error('Provide __SCH_ECO__ and an exact pageName');
const { replace = [], addComponents = [], removeDesignators = [], addConnections = [], addBuses = [] } = eco;
if (![replace, addComponents, removeDesignators, addConnections, addBuses].every(Array.isArray))
  throw new Error('Expected ECO arrays');
const code = c => String(c.lcsc || '').trim().toUpperCase();
const devs = await sch.devices([...replace, ...addComponents]);
const { page } = await sch.target(eco);
if (eco.pageUuid && eco.pageUuid !== page.uuid) throw new Error('ECO page UUID mismatch');
const ctx = await sch.open(page);
await sch.sync(ctx);
const inventory = async () => {
  const parts = new Map(), uids = new Set();
  for (const p of (await sch.items()).parts) {
    if (!p.designator || parts.has(p.designator) || !p.primitiveId || !p.uniqueId || uids.has(p.uniqueId))
      throw new Error('Verify designators and Unique IDs before ECO');
    parts.set(p.designator, p);
    uids.add(p.uniqueId);
  }
  return parts;
};
const before = await inventory(), touched = new Set(), ids = new Map();
for (const [ref, part] of before) ids.set(ref, part.primitiveId);
for (const c of [...replace, ...addComponents, ...removeDesignators.map(designator => ({designator}))]) {
  const ref = c.designator;
  if (typeof ref !== 'string' || !ref.trim() || touched.has(ref)) throw new Error('Conflicting ECO ' + ref);
  touched.add(ref);
  const prior = before.get(ref);
  if (addComponents.includes(c)) {
    if (prior || ![c.x,c.y,c.rotation ?? 0].every(Number.isFinite)) throw new Error('Check new ' + ref);
    ids.set(ref, null);
  } else if (!prior || (c.fromLcsc && prior.supplierPart !== String(c.fromLcsc).trim().toUpperCase()) ||
      (c.uniqueId && c.uniqueId !== prior.uniqueId)) throw new Error('ECO baseline mismatch on ' + ref);
}
for (const ref of removeDesignators) ids.delete(ref);
const needs = new Set();
for (const pair of addConnections) needs.add(pair.from).add(pair.to);
for (const bus of addBuses) {
  if (!Array.isArray(bus.taps) || !bus.taps.length || !bus.net ||
      !['H','V'].includes(String(bus.axis || 'H').toUpperCase()) || !Number.isFinite(bus.fixed) ||
      (bus.flag && !Number.isFinite(bus.flag.pos))) throw new Error('Check ECO bus');
  for (const tap of bus.taps) needs.add(tap);
}
for (const tap of needs) {
  const [ref,pin,...rest] = String(tap).split('.');
  if (!ids.has(ref) || !pin || rest.length) throw new Error('Check ECO endpoint ' + tap);
}
if (eco.dryRun === true) return { ok: true, dryRun: true, pageUuid: page.uuid,
  existing: before.size, changed: [...touched], endpoints: [...needs] };
const replaced = [], added = [], removed = [];
for (const c of replace) {
  const ref = c.designator, dev = devs[code(c)];
  sch.check(await eda.sch_SourcePrimitiveComponent.replace({
    ...ctx, primitiveId: ids.get(ref), libraryUuid: dev.libraryUuid, name: dev.name
  }), 'Replace ' + ref);
  const saved = sch.check(await eda.sch_SourcePrimitiveComponent.get({ ...ctx, designator: ref }), ref);
  if (saved.properties['Unique ID'] !== before.get(ref).uniqueId || !saved.properties.Footprint ||
      !saved.properties.Device || saved.properties['Supplier Part'] !== code(c)) throw new Error('Verify swap of ' + ref);
  ids.set(ref, saved.primitiveId);
  replaced.push({ designator: ref, lcsc: code(c), name: dev.name });
}
for (const ref of removeDesignators) {
  sch.check(await eda.sch_SourcePrimitiveComponent.remove({
    ...ctx, primitiveId: before.get(ref).primitiveId, withWires: false
  }), 'Remove ' + ref);
  removed.push(ref);
}
for (const c of addComponents) {
  const part = await sch.add(ctx, c, devs[code(c)], eco.restoreValueNames);
  ids.set(c.designator, part.primitiveId);
  added.push(c.designator);
}
const pins = new Map(), points = new Map();
for (const tap of needs) {
  const [ref,pin] = tap.split('.');
  if (!pins.has(ref)) {
    const value = sch.check(await eda.sch_SourcePin.getGeometry({ ...ctx, primitiveId: ids.get(ref) }), ref);
    pins.set(ref, Array.isArray(value) ? value : value.pins);
  }
  const lookup = field => pins.get(ref).filter(p => String(p[field] ?? '').toUpperCase() === pin.toUpperCase());
  let found = lookup('pinNumber');
  if (!found.length) found = lookup('pinName');
  if (found.length !== 1 || ![found[0].x, found[0].y].every(v => Number.isFinite(v) && Math.abs(v-sch.align(v)) < 0.001))
    throw new Error('Check physical pin and grid at ' + tap);
  points.set(tap, found[0]);
}
const wiresAdded = await sch.connect(ctx, { connections: addConnections, buses: addBuses }, tap => points.get(tap));
await sch.sync(ctx, true);
const after = await inventory(), uidDrift = [], errors = [];
for (const [ref, prior] of before) {
  const now = after.get(ref);
  if (removed.includes(ref)) {
    if (now) errors.push('Removal incomplete on ' + ref);
    continue;
  }
  if (!now || prior.uniqueId !== now.uniqueId)
    uidDrift.push({ designator: ref, beforeUid: prior.uniqueId, afterUid: now?.uniqueId ?? null });
  if (now && !touched.has(ref) && ['primitiveId','supplierPart','footprint','x','y'].some(k => prior[k] !== now[k]))
    errors.push('Unexpected change on ' + ref);
}
for (const c of [...replace, ...addComponents]) {
  const part = after.get(c.designator);
  if (!part?.footprint || part.supplierPart !== code(c)) errors.push('Verify saved ' + c.designator);
}
if (after.size !== ids.size) errors.push('Unexpected component count after ECO');
return { ok: !errors.length && !uidDrift.length, pageName: ctx.pageName, pageUuid: page.uuid,
  replaced, added, removed, wiresAdded, uidDrift, errors };
