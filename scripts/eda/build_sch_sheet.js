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
const alignAnchor = (v, parity) => (parity === 'odd5' ? snap10(v) + 5 : snap10(v));

// 1. Resolve (or safely create) target schematic page UUID — NEVER clobber P1 when targeting P2+
const pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
let targetPage = plan.pageName
  ? pages.find((p) => (p.name || '') === plan.pageName)
  : pages[0];
let pageCreated = false;
if (!targetPage && plan.pageName && plan.createPageIfMissing !== false) {
  if (typeof eda.dmt_Schematic.createSchematicPage === 'function') {
    const created = await eda.dmt_Schematic.createSchematicPage(plan.pageName);
    const refreshed = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
    targetPage = refreshed.find((p) => (p.name || '') === plan.pageName)
      || (created?.uuid ? { uuid: created.uuid, name: plan.pageName } : refreshed[refreshed.length - 1]);
    pageCreated = Boolean(targetPage);
  }
}
if (!targetPage) {
  if (!plan.pageName && pages[0]) {
    targetPage = pages[0];
  } else {
    return {
      ok: false,
      error: `Target schematic page '${plan.pageName}' not found and could not be auto-created (existing: ${pages.map((p) => p.name).join(', ')}).`,
    };
  }
}
const pageUuid = targetPage.uuid || targetPage.schematicPageUuid || targetPage.pageUuid;
if (typeof eda.dmt_EditorControl?.openDocument === 'function') {
  try {
    await eda.dmt_EditorControl.openDocument(pageUuid);
  } catch (_) {}
}
const ctx = { schematicPageUuid: pageUuid };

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
  if (tb.title) tbFields.Title = { showTitle: true, showValue: true, value: String(tb.title) };
  if (tb.revision) tbFields.Revision = { showTitle: true, showValue: true, value: String(tb.revision) };
  if (tb.author) tbFields.Author = { showTitle: true, showValue: true, value: String(tb.author) };
  if (tb.sheet) tbFields.Sheet = { showTitle: true, showValue: true, value: String(tb.sheet) };
  if (tb.date) tbFields.Date = { showTitle: true, showValue: true, value: String(tb.date) };
  await eda.dmt_Schematic.modifySchematicPageTitleBlock(true, tbFields);
}

// 2. Draw framed functional blocks + section titles
let blocksDrawn = 0;
for (const blk of (plan.blocks || [])) {
  if (eda.sch_SourcePrimitiveRectangle && typeof eda.sch_SourcePrimitiveRectangle.add === 'function') {
    await eda.sch_SourcePrimitiveRectangle.add({
      ...ctx,
      topLeftX: snap10(blk.x),
      topLeftY: snap10(blk.y + blk.height),
      width: snap10(blk.width),
      height: snap10(blk.height),
    });
  }
  if (eda.sch_SourcePrimitiveText && typeof eda.sch_SourcePrimitiveText.add === 'function' && blk.title) {
    await eda.sch_SourcePrimitiveText.add({
      ...ctx,
      x: snap10(blk.x + 10),
      y: snap10(blk.y + blk.height - 20),
      content: String(blk.title),
      fontSize: 14,
    });
  }
  blocksDrawn++;
}

// 3. Batch-resolve LCSC devices and place components in safe chunks of 20
const uniqueLcsc = Array.from(new Set(plan.components.map((c) => String(c.lcsc || '').toUpperCase()).filter(Boolean)));
const devs = (await eda.lib_Device.getByLcscIds(uniqueLcsc)) || [];
const devByLcsc = {};
for (const d of devs) {
  const code = String(d.supplierId || d.lcscId || d.supplierPart || '').toUpperCase();
  if (code) devByLcsc[code] = d;
}

const placedMap = {}; // designator -> { primitiveId, pins: { key -> { x, y, pinId, pinNumber, pinName } } }
const errors = [];
const CHUNK = 20;

for (let i = 0; i < plan.components.length; i += CHUNK) {
  const batch = plan.components.slice(i, i + CHUNK);
  for (const c of batch) {
    const code = String(c.lcsc || '').toUpperCase();
    const dev = devByLcsc[code];
    if (!dev) {
      errors.push(`Unresolved LCSC device '${code}' for ${c.designator}`);
      continue;
    }
    const ax = alignAnchor(c.x, c.anchorParityX || 'even10');
    const ay = alignAnchor(c.y, c.anchorParityY || 'even10');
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
      errors.push(`Failed to place ${c.designator} (${code})`);
      continue;
    }
    if (c.hideName && typeof eda.sch_SourcePrimitiveComponent.updateAttribute === 'function') {
      await eda.sch_SourcePrimitiveComponent.updateAttribute({
        ...ctx,
        primitiveId: pid,
        key: 'Name',
        valueVisible: false,
      });
    }

    // Read back exact placed pin coordinates
    const pinLookup = {};
    if (eda.sch_SourcePin && typeof eda.sch_SourcePin.getGeometry === 'function') {
      const geom = await eda.sch_SourcePin.getGeometry({ ...ctx, primitiveId: pid });
      const rawPins = Array.isArray(geom) ? geom : (geom?.pins || []);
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
    placedMap[c.designator] = { primitiveId: pid, x: ax, y: ay, pins: pinLookup };
  }
}

const resolvePin = (ref) => {
  const [des, pinKey] = String(ref || '').split('.');
  const comp = placedMap[des];
  if (!comp || !pinKey) return null;
  return comp.pins[pinKey.toUpperCase()] || null;
};

let wireGroupsCreated = 0;
let autoWiredIntraBlockNets = 0;

// Helper: build HV / VH / HVH / VHV orthogonal segments & split T-junctions on merged same-net wire groups
const buildOrthoSegs = (p1, p2, route = 'HV', midCoord = null) => {
  const x1 = snap10(p1.x);
  const y1 = snap10(p1.y);
  const x2 = snap10(p2.x);
  const y2 = snap10(p2.y);
  if (x1 === x2 && y1 === y2) return [];
  const mode = String(route || 'HV').toUpperCase();
  if (mode === 'HVH') {
    const mx = midCoord !== null && midCoord !== undefined ? snap10(midCoord) : snap10((x1 + x2) / 2);
    const s = [];
    if (x1 !== mx) s.push([x1, y1, mx, y1]);
    if (y1 !== y2) s.push([mx, y1, mx, y2]);
    if (mx !== x2) s.push([mx, y2, x2, y2]);
    return s;
  }
  if (mode === 'VHV') {
    const my = midCoord !== null && midCoord !== undefined ? snap10(midCoord) : snap10((y1 + y2) / 2);
    const s = [];
    if (y1 !== my) s.push([x1, y1, x1, my]);
    if (x1 !== x2) s.push([x1, my, x2, my]);
    if (my !== y2) s.push([x2, my, x2, y2]);
    return s;
  }
  if (x1 === x2 || y1 === y2) return [[x1, y1, x2, y2]];
  if (mode === 'VH') return [[x1, y1, x1, y2], [x1, y2, x2, y2]];
  return [[x1, y1, x2, y1], [x2, y1, x2, y2]];
};

const splitTjunctionSegs = (rawSegs) => {
  const pts = [];
  for (const s of rawSegs) {
    pts.push([snap10(s[0]), snap10(s[1])], [snap10(s[2]), snap10(s[3])]);
  }
  const out = [];
  const seen = new Set();
  for (const s of rawSegs) {
    const x1 = snap10(s[0]);
    const y1 = snap10(s[1]);
    const x2 = snap10(s[2]);
    const y2 = snap10(s[3]);
    if (x1 === x2 && y1 === y2) continue;
    if (y1 === y2) {
      const lo = Math.min(x1, x2);
      const hi = Math.max(x1, x2);
      const sp = Array.from(new Set([lo, hi, ...pts.filter((p) => p[1] === y1 && p[0] > lo && p[0] < hi).map((p) => p[0])])).sort((a, b) => a - b);
      for (let i = 0; i + 1 < sp.length; i++) {
        const k = `H:${sp[i]},${y1},${sp[i + 1]},${y1}`;
        if (!seen.has(k)) { seen.add(k); out.push([sp[i], y1, sp[i + 1], y1]); }
      }
    } else if (x1 === x2) {
      const lo = Math.min(y1, y2);
      const hi = Math.max(y1, y2);
      const sp = Array.from(new Set([lo, hi, ...pts.filter((p) => p[0] === x1 && p[1] > lo && p[1] < hi).map((p) => p[1])])).sort((a, b) => a - b);
      for (let i = 0; i + 1 < sp.length; i++) {
        const k = `V:${x1},${sp[i]},${x1},${sp[i + 1]}`;
        if (!seen.has(k)) { seen.add(k); out.push([x1, sp[i], x1, sp[i + 1]]); }
      }
    } else {
      out.push([x1, y1, x2, y2]);
    }
  }
  return out;
};

// 4. Orthogonal pin-to-pin connections (auto-merged per named net with T-junction splitting -> 0 SHOWFLOATING)
const groupedNetSegs = {};
const anonConns = [];
for (const conn of (plan.connections || [])) {
  const p1 = resolvePin(conn.from);
  const p2 = resolvePin(conn.to);
  if (!p1 || !p2) {
    errors.push(`Unresolved connection endpoint: ${conn.from} -> ${conn.to}`);
    continue;
  }
  const mid = conn.midX !== undefined ? conn.midX : (conn.midY !== undefined ? conn.midY : null);
  const segs = buildOrthoSegs(p1, p2, conn.route || 'HV', mid);
  if (segs.length === 0) continue;
  if (conn.net) {
    if (!groupedNetSegs[conn.net]) groupedNetSegs[conn.net] = [];
    groupedNetSegs[conn.net].push(...segs);
  } else {
    anonConns.push(segs);
  }
}
for (const [netName, rawSegs] of Object.entries(groupedNetSegs)) {
  const merged = splitTjunctionSegs(rawSegs);
  if (merged.length > 0) {
    await eda.sch_SourcePrimitiveWire.add({ ...ctx, line: merged, net: netName });
    wireGroupsCreated++;
  }
}
for (const segs of anonConns) {
  await eda.sch_SourcePrimitiveWire.add({ ...ctx, line: segs });
  wireGroupsCreated++;
}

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
      await eda.sch_SourcePrimitiveWire.add({ ...ctx, line: merged, net: netName });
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

// 5. Merged T-junction-split buses + single upright Power/GND flag
for (const bus of (plan.buses || [])) {
  const axis = String(bus.axis || 'H').toUpperCase();
  const fixed = snap10(bus.fixed);
  const branches = [];
  for (const t of (bus.taps || [])) {
    const pt = resolvePin(t);
    if (!pt) {
      errors.push(`Unresolved bus '${bus.net}' tap: ${t}`);
      continue;
    }
    branches.push(axis === 'H' ? { pos: pt.x, tap: pt.y } : { pos: pt.y, tap: pt.x });
  }
  let flagPt = null;
  if (bus.flag) {
    const fpos = snap10(bus.flag.pos);
    const fdir = Number(bus.flag.dir || 1);
    const flen = snap10(bus.flag.stubLen || 30);
    const ftap = snap10(fixed + fdir * flen);
    branches.push({ pos: fpos, tap: ftap });
    flagPt = axis === 'H' ? { x: fpos, y: ftap } : { x: ftap, y: fpos };
  }
  const uniquePos = Array.from(new Set(branches.map((b) => b.pos))).sort((a, b) => a - b);
  const segs = [];
  for (let i = 0; i + 1 < uniquePos.length; i++) {
    if (axis === 'H') segs.push([uniquePos[i], fixed, uniquePos[i + 1], fixed]);
    else segs.push([fixed, uniquePos[i], fixed, uniquePos[i + 1]]);
  }
  for (const b of branches) {
    if (b.tap === fixed) continue;
    if (axis === 'H') segs.push([b.pos, fixed, b.pos, b.tap]);
    else segs.push([fixed, b.pos, b.tap, b.pos]);
  }
  if (segs.length > 0) {
    await eda.sch_SourcePrimitiveWire.add({ ...ctx, line: splitTjunctionSegs(segs), net: bus.net });
    wireGroupsCreated++;
  }
  if (flagPt && eda.sch_SourcePrimitiveNetFlag && typeof eda.sch_SourcePrimitiveNetFlag.add === 'function') {
    await eda.sch_SourcePrimitiveNetFlag.add({
      ...ctx,
      identification: bus.flag.type || 'Power',
      net: bus.net,
      x: flagPt.x,
      y: flagPt.y,
      rotation: 0,
    });
  }
}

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
    await eda.sch_SourcePrimitiveWire.add({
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
    await eda.sch_SourcePrimitiveWire.add({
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
    await eda.sch_SourcePin.setNoConnect({ ...ctx, primitiveId: comp.primitiveId, pinId: pt.pinId, noConnect: true });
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
    await eda.sch_SourcePrimitiveText.add({
      ...ctx,
      x: snap10(n.x ?? 50),
      y: snap10(n.y ?? 170),
      content: String(n.text),
      fontSize: Number(n.fontSize ?? 11),
    });
    notesDrawn++;
  }
}

await eda.sch_Document.save();
if (typeof eda.sch_Document.waitForAllDocsConsistent === 'function') {
  await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
}

return {
  ok: errors.length === 0,
  pageName: plan.pageName || targetPage.name,
  pageCreated,
  sheetSize: sheetKey,
  blocksDrawn,
  notesDrawn,
  componentsPlaced: Object.keys(placedMap).length,
  wireGroupsCreated,
  autoWiredIntraBlockNets,
  sideStubCount,
  staircaseCount,
  noConnectCount,
  errors,
};
