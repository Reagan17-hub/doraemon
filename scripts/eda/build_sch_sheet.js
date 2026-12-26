// @eda-invoke schematic
/**
 * build_sch_sheet.js - Declarative, data-driven EasyEDA Pro schematic page builder
 * for `lceda-pro invoke`.
 *
 * Consumes a pre-linted `sch_page_plan.json` (validated via `scripts/sch_plan_lint.py`)
 * via `globalThis.__SCH_PLAN__` and builds a clean, human-readable schematic page:
 *   1. Resizes the active/target schematic page to exact A4 (1170x825) or A3 (1655x1170)
 *   2. Draws framed functional block rectangles + crisp block titles
 *   3. Resolves all unique LCSC IDs via `LIB_Device.getByLcscIds` and places components in
 *      safe 20-part batches with exact `odd5`/`even10` 10-grid parity alignment
 *   4. Hides verbose MPN `Name` attributes when `hideName: true` (for dense LED/resistor arrays)
 *   5. Reads back exact placed pin coordinates (`SCH_SourcePin.getGeometry`)
 *   6. Draws orthogonal pin-to-pin wires, T-junction-split unified buses + upright Power/GND flags,
 *      horizontal staircase fanouts (horizontal segment FIRST), and `setNoConnect` markers
 *
 * Usage:
 *   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/build_sch_sheet.js \
 *     --config-var __SCH_PLAN__ --config-file sch_page_plan.json --save-evidence evidence/build_P1.json
 */
const plan = globalThis.__SCH_PLAN__;
if (!plan || !Array.isArray(plan.components)) {
  return { ok: false, error: 'Provide globalThis.__SCH_PLAN__ (validated by sch_plan_lint.py) before invoking.' };
}

const SHEETS = {
  A4: { width: 1170, height: 825 },
  A3: { width: 1655, height: 1170 },
};
const snap10 = (v) => Math.round(Number(v) / 10) * 10;
const alignAnchor = sch.align;
const devByLcsc = await sch.devices(plan.components);
const restoredValueNames = [];
const designators = new Set();
for (const c of plan.components) {
  if (!c.designator || designators.has(c.designator) || ![c.x, c.y].every(Number.isFinite))
    throw new Error('Check coordinates and unique designator: ' + c.designator);
  designators.add(c.designator);
}
const resume = plan.resumeFrom;
const { page: targetPage, created: pageCreated } = await sch.target(plan, !resume && plan.createPageIfMissing !== false);
const ctx = await sch.open(targetPage);
await sch.sync(ctx);
const { parts: present, flags } = await sch.items();
const conflicts = present.filter(c => designators.has(c.designator));
const reuse = new Map();
// Resume only a pre-wiring interruption on a verified copy. Reject drift before any writes.
if (resume) {
  if (resume.pageUuid !== targetPage.uuid || !Array.isArray(resume.components) ||
      !present.length || present.length !== resume.components.length ||
      flags.length || (await eda.sch_PrimitiveWire.getAll()).length)
    throw new Error('Resume requires the same page, component list and no flags or wires');
  for (const c of present) {
    const expected = resume.components.find(r => r.designator === c.designator);
    const requested = plan.components.find(r => r.designator === c.designator);
    const saved = sch.check(await eda.sch_SourcePrimitiveComponent.get({ ...ctx, primitiveId: c.primitiveId }), 'Resume read');
    if (!expected || !requested || reuse.has(c.designator) ||
        ['uniqueId', 'primitiveId', 'footprint', 'supplierPart'].some(k => !c[k] || c[k] !== expected[k]) ||
        expected.pageUuid !== targetPage.uuid || c.supplierPart !== String(requested.lcsc).trim().toUpperCase() ||
        c.x !== expected.x || c.y !== expected.y ||
        c.x !== alignAnchor(requested.x, requested.anchorParityX) ||
        c.y !== alignAnchor(requested.y, requested.anchorParityY) ||
        !saved.properties?.Device || saved.properties.Footprint !== c.footprint ||
        saved.properties['Unique ID'] !== c.uniqueId || saved.rotation !== Number(requested.rotation || 0) || saved.mirror !== false)
      throw new Error('Resume mismatch for ' + c.designator);
    reuse.set(c.designator, c);
  }
} else if (conflicts.length) {
  throw new Error('Designators already present, read back before retry: ' + conflicts.map(c => c.designator).join(', '));
}
const writeWire = async opts => sch.check(await eda.sch_SourcePrimitiveWire.add(opts), 'wire ' + (opts.net || ''));

const placedMap = {}; // designator -> { primitiveId, pins: { key -> { x, y, pinId, pinNumber, pinName } } }
const errors = [];
const CHUNK = 20;

for (let i = 0; i < plan.components.length; i += CHUNK) {
  const batch = plan.components.slice(i, i + CHUNK);
  for (const c of batch) {
    const code = String(c.lcsc || '').trim().toUpperCase();
    const dev = devByLcsc[code];
    if (!dev) {
      errors.push(`Unresolved LCSC device '${code}' for ${c.designator}`);
      continue;
    }
    const ax = alignAnchor(c.x, c.anchorParityX || 'even10');
    const ay = alignAnchor(c.y, c.anchorParityY || 'even10');
    const previous = reuse.get(c.designator);
    const { primitiveId: pid, show } = previous || await sch.add(ctx, c, dev, plan.restoreValueNames);
    if (show) restoredValueNames.push(c.designator);

    // Read back exact placed pin coordinates
    const pinLookup = {};
    if (eda.sch_SourcePin && typeof eda.sch_SourcePin.getGeometry === 'function') {
      const geom = sch.check(await eda.sch_SourcePin.getGeometry({ ...ctx, primitiveId: pid }), c.designator);
      const rawPins = Array.isArray(geom) ? geom : (geom?.pins || []);
      if (!rawPins.length) throw new Error('No pin geometry for ' + c.designator);
      for (const p of rawPins) {
        const x = p.x ?? p.endX;
        const y = p.y ?? p.endY;
        if (![x, y].every(v => Number.isFinite(v) && Math.abs(v - snap10(v)) < 1e-3)) {
          const pin = p.pinNumber ?? p.number ?? p.pinName ?? p.name ?? '?';
          errors.push(`Invalid or off-grid pin coordinates for ${c.designator}.${pin}: (${x}, ${y})`);
          continue;
        }
        const info = {
          x: snap10(x),
          y: snap10(y),
          pinId: p.pinId || p.id || '',
          pinNumber: String(p.pinNumber ?? p.number ?? ''),
          pinName: String(p.pinName ?? p.name ?? ''),
        };
        if (info.pinNumber) pinLookup[info.pinNumber.toUpperCase()] = info;
        if (info.pinName && !pinLookup[info.pinName.toUpperCase()]) pinLookup[info.pinName.toUpperCase()] = info;
      }
    }
    if (!Object.keys(pinLookup).length) errors.push('No usable pins for ' + c.designator);
    placedMap[c.designator] = { primitiveId: pid, x: ax, y: ay, pins: pinLookup };
  }
}

if (errors.length) return { ok: false, errors, componentsPlaced: Object.keys(placedMap).length };
// Resize sheet & stamp optional Title Block metadata
const sheetKey = String(plan.sheetSize || 'A3').toUpperCase();
if (SHEETS[sheetKey] && eda.dmt_Schematic.modifySchematicPageTitleBlock) {
  const sh = SHEETS[sheetKey];
  const tb = plan.titleBlock || {};
  const tbFields = {
    'Page Size': { showTitle: false, showValue: false, value: sheetKey },
    Size: { showTitle: false, showValue: false, value: sheetKey },
    Width: { showTitle: false, showValue: false, value: sh.width },
    Height: { showTitle: false, showValue: false, value: sh.height },
  };
  if (tb.title) tbFields.Name = { showTitle: true, showValue: true, value: String(tb.title) };
  if (tb.revision) tbFields.Version = { showTitle: true, showValue: true, value: String(tb.revision) };
  if (tb.author) tbFields.Drawed = { showTitle: true, showValue: true, value: String(tb.author) };
  if (tb.sheet) tbFields.Sheet = { showTitle: true, showValue: true, value: String(tb.sheet) };
  if (tb.date) tbFields.Date = { showTitle: true, showValue: true, value: String(tb.date) };
  sch.check(await eda.dmt_Schematic.modifySchematicPageTitleBlock(true, tbFields), 'Title block');
}

// 2. Draw framed functional blocks + section titles
let blocksDrawn = 0;
for (const blk of (plan.blocks || [])) {
  if (eda.sch_SourcePrimitiveRectangle && typeof eda.sch_SourcePrimitiveRectangle.add === 'function') {
    sch.check(await eda.sch_SourcePrimitiveRectangle.add({
      ...ctx,
      x: snap10(blk.x),
      y: snap10(blk.y),
      width: snap10(blk.width),
      height: snap10(blk.height),
    }), 'sch_SourcePrimitiveRectangle.add');
  }
  if (eda.sch_SourcePrimitiveText && typeof eda.sch_SourcePrimitiveText.add === 'function' && blk.title) {
    sch.check(await eda.sch_SourcePrimitiveText.add({
      ...ctx,
      x: snap10(blk.x + 10),
      y: snap10(blk.y + blk.height - 20),
      text: String(blk.title),
    }), 'sch_SourcePrimitiveText.add');
  }
  blocksDrawn++;
}

const resolvePin = (ref) => {
  const [des, pinKey] = String(ref || '').split('.');
  const comp = placedMap[des];
  if (!comp || !pinKey) return null;
  return comp.pins[pinKey.toUpperCase()] || null;
};

let wireGroupsCreated = 0;
let autoWiredIntraBlockNets = 0;

const { buildOrthoSegs, splitTjunctionSegs } = sch;
wireGroupsCreated += await sch.connect(ctx, { connections: plan.connections }, resolvePin);

// 4b. Auto-wire any intra-block same-net sideStubs/staircases into REAL orthogonal wires
const suppressedStubKeys = new Set();
if (plan.autoWireIntraBlock !== false && Array.isArray(plan.blocks) && plan.blocks.length > 0) {
  const blockOfComp = (des) => {
    const c = placedMap[des];
    if (!c) return '__SHEET__';
    for (let i = 0; i < plan.blocks.length; i++) {
      const b = plan.blocks[i];
      if (c.x >= b.x && c.x <= b.x + b.width && c.y >= b.y && c.y <= b.y + b.height) {
        return String(b.id || b.title || `BLK_${i + 1}`);
      }
    }
    return '__SHEET__';
  };
  const blkNetPins = {};
  const netBlocks = {};
  const collectStub = (des, pinKey, netName) => {
    const pt = placedMap[des]?.pins[String(pinKey).toUpperCase()];
    if (!pt || !netName) return;
    const blk = blockOfComp(des);
    const key = `${blk}:::${netName}`;
    if (!blkNetPins[key]) blkNetPins[key] = [];
    blkNetPins[key].push({ des, pinKey: String(pinKey).toUpperCase(), net: netName, x: pt.x, y: pt.y });
    if (!netBlocks[netName]) netBlocks[netName] = new Set();
    netBlocks[netName].add(blk);
  };
  for (const ss of (plan.sideStubs || [])) {
    for (const item of (ss.pins || [])) collectStub(ss.comp, item.pin, item.net);
  }
  for (const sc of (plan.staircases || [])) {
    for (const item of (sc.pins || [])) collectStub(sc.comp, item.pin, item.net);
  }
  for (const [k, items] of Object.entries(blkNetPins)) {
    if (items.length < 2) continue;
    const netName = items[0].net;
    const sorted = items.slice().sort((a, b) => (a.x - b.x) || (a.y - b.y));
    const rawSegs = [];
    for (let i = 0; i + 1 < sorted.length; i++) {
      rawSegs.push(...buildOrthoSegs(sorted[i], sorted[i + 1], 'HV'));
    }
    const merged = splitTjunctionSegs(rawSegs);
    if (merged.length > 0) {
      await writeWire({ ...ctx, line: merged, net: netName });
      wireGroupsCreated++;
      autoWiredIntraBlockNets++;
      const crossesOut = (netBlocks[netName]?.size || 0) > 1;
      const keepIdx = crossesOut ? sorted.length - 1 : -1;
      sorted.forEach((it, idx) => {
        if (idx !== keepIdx) suppressedStubKeys.add(`${it.des}.${it.pinKey}::${netName}`);
      });
    }
  }
}

wireGroupsCreated += await sch.connect(ctx, { buses: plan.buses }, resolvePin);

// 6. Horizontal side stubs for Left/Right IC pins (crisp horizontal net labels, zero rotation)
let sideStubCount = 0;
for (const ss of (plan.sideStubs || [])) {
  const comp = placedMap[ss.comp];
  if (!comp) {
    errors.push(`Unresolved sideStubs component: ${ss.comp}`);
    continue;
  }
  const dirX = Number(ss.dirX ?? 1);
  const stubLen = snap10(ss.stubLen ?? 70);
  for (const item of (ss.pins || [])) {
    if (suppressedStubKeys.has(`${ss.comp}.${String(item.pin).toUpperCase()}::${item.net}`)) continue;
    const pt = comp.pins[String(item.pin).toUpperCase()];
    if (!pt) {
      errors.push(`Unresolved sideStub pin: ${ss.comp}.${item.pin}`);
      continue;
    }
    const xEnd = snap10(pt.x + dirX * stubLen);
    await writeWire({
      ...ctx,
      net: item.net,
      line: [[pt.x, pt.y, xEnd, pt.y]],
    });
    wireGroupsCreated++;
    sideStubCount++;
  }
}

// 7. Horizontal staircase fanouts for IC top/bottom pins (horizontal segment FIRST)
let staircaseCount = 0;
for (const sc of (plan.staircases || [])) {
  const comp = placedMap[sc.comp];
  if (!comp) {
    errors.push(`Unresolved staircase component: ${sc.comp}`);
    continue;
  }
  const dirY = Number(sc.dirY ?? 1);
  const dirX = Number(sc.dirX ?? 1);
  const startOff = snap10(sc.startOffset ?? 20);
  const pitchY = snap10(sc.pitchY ?? 20);
  const stubX = snap10(sc.stubLenX ?? 70);
  const pinItems = sc.pins || [];
  for (let idx = 0; idx < pinItems.length; idx++) {
    const item = pinItems[idx];
    if (suppressedStubKeys.has(`${sc.comp}.${String(item.pin).toUpperCase()}::${item.net}`)) continue;
    const pt = comp.pins[String(item.pin).toUpperCase()];
    if (!pt) {
      errors.push(`Unresolved staircase pin: ${sc.comp}.${item.pin}`);
      continue;
    }
    const yStair = snap10(pt.y + dirY * (startOff + idx * pitchY));
    const xEnd = snap10(pt.x + dirX * stubX);
    await writeWire({
      ...ctx,
      net: item.net,
      line: [
        [xEnd, yStair, pt.x, yStair],
        [pt.x, yStair, pt.x, pt.y],
      ],
    });
    wireGroupsCreated++;
    staircaseCount++;
  }
}

// 8. Explicit No-Connect markers
let noConnectCount = 0;
for (const ncRef of (plan.noConnects || [])) {
  const [des, pinKey] = String(ncRef).split('.');
  const comp = placedMap[des];
  const pt = comp && pinKey ? comp.pins[pinKey.toUpperCase()] : null;
  if (comp && pt && pt.pinId && eda.sch_SourcePin && typeof eda.sch_SourcePin.setNoConnect === 'function') {
    sch.check(await eda.sch_SourcePin.setNoConnect({ ...ctx, primitiveId: comp.primitiveId, pinId: pt.pinId, noConnect: true }), 'sch_SourcePin.setNoConnect');
    noConnectCount++;
  } else {
    errors.push(`Unresolved noConnect pin: ${ncRef}`);
  }
}

// 9. Optional engineering design-intent callout notes (e.g. "90R USB Diff", "Keep C1 < 3mm from U1")
let notesDrawn = 0;
if (eda.sch_SourcePrimitiveText && typeof eda.sch_SourcePrimitiveText.add === 'function') {
  for (const n of (plan.notes || [])) {
    if (!n || !n.text) continue;
    sch.check(await eda.sch_SourcePrimitiveText.add({
      ...ctx,
      x: snap10(n.x ?? 50),
      y: snap10(n.y ?? 170),
      text: String(n.text),
    }), 'sch_SourcePrimitiveText.add');
    notesDrawn++;
  }
}

await sch.sync(ctx, true);
const result = (await sch.items()).parts;
for (const c of plan.components) {
  const matches = result.filter(p => p.designator === c.designator);
  if (matches.length !== 1 ||
      (reuse.has(c.designator) && reuse.get(c.designator).uniqueId !== matches[0].uniqueId) ||
      !matches[0].uniqueId || !matches[0].footprint ||
      matches[0].supplierPart !== String(c.lcsc).trim().toUpperCase()) {
    errors.push('Check saved identity and footprint for ' + c.designator);
  }
}

return {
  ok: errors.length === 0,
  schematicName: ctx.schematicName,
  pageName: plan.pageName || targetPage.name,
  pageCreated,
  sheetSize: sheetKey,
  blocksDrawn,
  notesDrawn,
  componentsPlaced: Object.keys(placedMap).length - reuse.size,
  componentsReused: [...reuse.keys()],
  restoredValueNames,
  wireGroupsCreated,
  autoWiredIntraBlockNets,
  sideStubCount,
  staircaseCount,
  noConnectCount,
  errors,
};
