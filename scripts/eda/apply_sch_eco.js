/**
 * apply_sch_eco.js - Surgical Mode B schematic ECO patcher for `lceda-pro invoke`.
 *
 * Applies minimal targeted schematic changes WITHOUT touching unaffected pages/components:
 *   1. `replace`: Swaps pin-compatible parts via `SCH_SourcePrimitiveComponent.replace()`
 *      (preserves `Unique ID` so PCB footprints & routing remain linked!), then waits 1.5s
 *      for async netlist/DRC worker refresh per EasyEDA Pro v4.1.83+ API spec.
 *   2. `addComponents` / `addConnections` / `addBuses`: Appends new circuits onto spare space.
 *   3. `removeDesignators`: Removes only explicitly deprecated components.
 *   4. Captures before/after `Unique ID` map and verifies 0 unaffected components mutated UID.
 *
 * Configure via `eda_invoke.py`:
 *   globalThis.__SCH_ECO__ = {
 *     pageName: 'P1',
 *     replace: [{ designator: 'R5', lcsc: 'C25900' }],
 *     addComponents: [{ designator: 'BZ1', lcsc: 'C95299', x: 1320, y: 320, rotation: 0 }],
 *     addConnections: [{ net: 'BUZZ_PWM', from: 'U1.15', to: 'BZ1.1' }],
 *     addBuses: [],
 *     removeDesignators: []
 *   };
 */
const eco = globalThis.__SCH_ECO__;
if (!eco) {
  return { ok: false, error: 'Provide globalThis.__SCH_ECO__ before invoking apply_sch_eco.js.' };
}

const snap10 = (v) => Math.round(Number(v) / 10) * 10;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
const targetPage = pages.find((p) => (p.name || '') === eco.pageName) || pages[0];
if (!targetPage) return { ok: false, error: 'Target schematic page not found.' };
const pageUuid = targetPage.uuid || targetPage.schematicPageUuid || targetPage.pageUuid;
const ctx = { schematicPageUuid: pageUuid };

// 1. Capture pre-ECO components & Unique IDs on target page
const beforeComps = (await eda.sch_SourcePrimitiveComponent.getAll(ctx)) || [];
const compByDes = {};
const beforeUid = {};
for (const c of beforeComps) {
  const des = String(c.designator || c.Designator || '').trim();
  if (!des) continue;
  compByDes[des] = c;
  beforeUid[des] = String(c.uniqueId || c['Unique ID'] || '');
}

const errors = [];
const replaced = [];
const added = [];
const removed = [];

// Resolve all LCSC IDs referenced in replace & addComponents
const neededLcsc = Array.from(
  new Set([
    ...(eco.replace || []).map((r) => String(r.lcsc || '').toUpperCase()),
    ...(eco.addComponents || []).map((a) => String(a.lcsc || '').toUpperCase()),
  ].filter(Boolean))
);
const devByLcsc = {};
if (neededLcsc.length > 0) {
  const devs = (await eda.lib_Device.getByLcscIds(neededLcsc)) || [];
  for (const d of devs) {
    const code = String(d.supplierId || d.lcscId || d.supplierPart || '').toUpperCase();
    if (code) devByLcsc[code] = d;
  }
}

// 2. Surgical in-place part swaps via replace() (preserves Unique ID!)
for (const rep of (eco.replace || [])) {
  const existing = compByDes[rep.designator];
  const dev = devByLcsc[String(rep.lcsc || '').toUpperCase()];
  if (!existing) {
    errors.push(`replace: component '${rep.designator}' not found on page '${targetPage.name}'`);
    continue;
  }
  if (!dev) {
    errors.push(`replace: LCSC '${rep.lcsc}' not resolved for '${rep.designator}'`);
    continue;
  }
  const res = await eda.sch_SourcePrimitiveComponent.replace({
    ...ctx,
    primitiveId: existing.primitiveId || existing.id,
    libraryUuid: dev.libraryUuid || 'lcsc',
    name: dev.name,
  });
  if (res && res.ok === false) {
    errors.push(`replace rejected for '${rep.designator}' -> '${rep.lcsc}': ${JSON.stringify(res.error)}`);
  } else {
    replaced.push({ designator: rep.designator, lcsc: rep.lcsc, name: dev.name });
  }
}

// 3. Remove explicitly deprecated components
for (const des of (eco.removeDesignators || [])) {
  const existing = compByDes[des];
  if (!existing) {
    errors.push(`remove: component '${des}' not found`);
    continue;
  }
  await eda.sch_SourcePrimitiveComponent.remove({ ...ctx, primitiveId: existing.primitiveId || existing.id });
  removed.push(des);
}

// 4. Add new ECO components on spare space
const pinCache = {};
const loadPins = async (des, pid) => {
  const map = {};
  if (eda.sch_SourcePin && typeof eda.sch_SourcePin.getGeometry === 'function') {
    const geom = await eda.sch_SourcePin.getGeometry({ ...ctx, primitiveId: pid });
    const raw = Array.isArray(geom) ? geom : (geom?.pins || []);
    for (const p of raw) {
      const pt = { x: snap10(p.x ?? p.endX ?? 0), y: snap10(p.y ?? p.endY ?? 0) };
      if (p.pinNumber) map[String(p.pinNumber).toUpperCase()] = pt;
      if (p.pinName && !map[String(p.pinName).toUpperCase()]) map[String(p.pinName).toUpperCase()] = pt;
    }
  }
  pinCache[des] = map;
};

for (const c of (eco.addComponents || [])) {
  const dev = devByLcsc[String(c.lcsc || '').toUpperCase()];
  if (!dev) {
    errors.push(`add: LCSC '${c.lcsc}' not resolved for '${c.designator}'`);
    continue;
  }
  const ax = c.anchorParityX === 'odd5' ? snap10(c.x) + 5 : snap10(c.x);
  const ay = c.anchorParityY === 'odd5' ? snap10(c.y) + 5 : snap10(c.y);
  const res = await eda.sch_SourcePrimitiveComponent.add({
    ...ctx,
    component: { libraryUuid: dev.libraryUuid || 'lcsc', uuid: dev.uuid },
    x: ax,
    y: ay,
    rotation: Number(c.rotation || 0),
    designator: c.designator,
  });
  const pid = res?.value?.primitiveId || res?.primitiveId || '';
  if (!pid) {
    errors.push(`add failed for '${c.designator}'`);
    continue;
  }
  await loadPins(c.designator, pid);
  added.push(c.designator);
}

const resolvePin = async (ref) => {
  const [des, pinKey] = String(ref || '').split('.');
  if (!des || !pinKey) return null;
  if (!pinCache[des] && compByDes[des]) {
    await loadPins(des, compByDes[des].primitiveId || compByDes[des].id);
  }
  return pinCache[des] ? (pinCache[des][pinKey.toUpperCase()] || null) : null;
};

// 5. Wire new ECO connections
let wiresAdded = 0;
for (const conn of (eco.addConnections || [])) {
  const p1 = await resolvePin(conn.from);
  const p2 = await resolvePin(conn.to);
  if (!p1 || !p2) {
    errors.push(`addConnection unresolved: ${conn.from} -> ${conn.to}`);
    continue;
  }
  const segs = (p1.x === p2.x || p1.y === p2.y)
    ? [[p1.x, p1.y, p2.x, p2.y]]
    : [[p1.x, p1.y, p2.x, p1.y], [p2.x, p1.y, p2.x, p2.y]];
  await eda.sch_SourcePrimitiveWire.add({ ...ctx, line: segs, ...(conn.net ? { net: conn.net } : {}) });
  wiresAdded++;
}

// 6. Save & honor v4.1.83+ async replace settle window (~1.5s + waitForAllDocsConsistent)
await eda.sch_Document.save();
if (replaced.length > 0) await sleep(1500);
if (typeof eda.sch_Document.waitForAllDocsConsistent === 'function') {
  await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
}

// 7. Re-read Unique IDs to prove 0 unaffected components mutated UID
const afterComps = (await eda.sch_SourcePrimitiveComponent.getAll(ctx)) || [];
const uidDrift = [];
const removedSet = new Set(removed);
for (const c of afterComps) {
  const des = String(c.designator || c.Designator || '').trim();
  const uid = String(c.uniqueId || c['Unique ID'] || '');
  if (des in beforeUid && !removedSet.has(des) && beforeUid[des] && uid && beforeUid[des] !== uid) {
    uidDrift.push({ designator: des, beforeUid: beforeUid[des], afterUid: uid });
  }
}

return {
  ok: errors.length === 0 && uidDrift.length === 0,
  pageName: targetPage.name,
  replaced,
  added,
  removed,
  wiresAdded,
  uidDrift,
  errors,
};
