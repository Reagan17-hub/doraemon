// @eda-invoke pcb
/**
 * pcb_pre_fab_checklist.js - Read-only final pre-Gerber manufacturing readiness gate for `lceda-pro invoke`.
 *
 * Runs right before `export_fab_bundle.js` to catch the most common factory rejection / PCBA yield defects:
 *   1. Board outline (`layerId = 11`) presence and bounding box dimensions (mm)
 *   2. Component designator integrity (flags unannotated `*?` or duplicate designators)
 *   3. SMT optical fiducial check (warns if < 3 fiducials for automated pick-and-place)
 *   4. Silkscreen DFM check (flags stroke < 5.5 mil or height < 28 mil on silk layers 3/4)
 *   5. Copper pour presence, zero unrouted ratlines, and zero PCB DRC violations
 *
 * Usage:
 *   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/pcb_pre_fab_checklist.js --save-value pre_fab_check.json
 */
const cfg = globalThis.__PRE_FAB_CFG__ || {};
const target = await pinnedPcb(cfg);
const REQUIRE_FIDUCIALS = cfg.requireFiducials === true;
const MIN_SILK_HEIGHT_MIL = Number(cfg.minSilkHeightMil ?? 28.0);
const MIN_SILK_STROKE_MIL = Number(cfg.minSilkStrokeMil ?? 5.5);

const failures = [];
const warnings = [];

// 1. Board Outline (layerId === 11)
const allLines = (eda.pcb_PrimitiveLine && typeof eda.pcb_PrimitiveLine.getAll === 'function')
  ? ((await eda.pcb_PrimitiveLine.getAll()) || [])
  : [];
const outlineSegs = [], degree = new Map();
let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
function edge(x, y, u, v) {
  if (![x,y,u,v].every(Number.isFinite) || (x === u && y === v)) {
    failures.push('Invalid outline segment');
    return;
  }
  outlineSegs.push([x,y,u,v]);
  for (const [a,b] of [[x,y],[u,v]]) {
    const key = a.toFixed(5) + ',' + b.toFixed(5);
    degree.set(key, (degree.get(key) || 0) + 1);
    minX = Math.min(minX, a); maxX = Math.max(maxX, a);
    minY = Math.min(minY, b); maxY = Math.max(maxY, b);
  }
}
for (const ln of allLines) {
  if ((ln.getState_Layer?.() ?? ln.layer) !== 11) continue;
  edge(ln.getState_StartX?.() ?? ln.startX, ln.getState_StartY?.() ?? ln.startY,
       ln.getState_EndX?.() ?? ln.endX, ln.getState_EndY?.() ?? ln.endY);
}
for (const path of (await readPcbOutline(target.call)).paths) {
  let xy;
  if (path[0] === 'R' && !path[5]) {
    const [,x,y,w,h] = path;
    xy = [x,y,x+w,y,x+w,y-h,x,y-h,x,y];
  } else if (path[0] === 'CIRCLE') {
    const [,x,y,r] = path;
    xy = [x-r,y,x,y+r,x+r,y,x,y-r,x-r,y];
  } else {
    xy = path.filter(v => v !== 'L');
  }
  if (xy.length < 8 || xy.length % 2 !== 0 || !xy.every(Number.isFinite)) {
    failures.push('Verify unsupported or incomplete board contour in EDA');
    continue;
  }
  for (let i = 0; i + 3 < xy.length; i += 2) edge(xy[i],xy[i+1],xy[i+2],xy[i+3]);
}
if ([...degree.values()].some(n => n !== 2)) failures.push('Open or branching board outline');
const boardWmm = Number.isFinite(minX) ? Number(((maxX - minX) * 0.0254).toFixed(2)) : 0;
const boardHmm = Number.isFinite(minY) ? Number(((maxY - minY) * 0.0254).toFixed(2)) : 0;
if (outlineSegs.length < 3 || boardWmm <= 0 || boardHmm <= 0) {
  failures.push(`Board outline on layer 11 incomplete (segments=${outlineSegs.length}, bbox=${boardWmm}x${boardHmm}mm)`);
}

// 2. Component Designator Integrity & Fiducial Detection
const componentRows = await eda.pcb_PrimitiveComponent?.getAll?.();
const comps = Array.isArray(componentRows) ? componentRows : [];
const seenDes = new Set();
const dupDes = [];
const unannotated = [];
let topCount = 0, botCount = 0;
const componentMarks = new Set();
const markName = /^(FID|MARK)\d+(?:_[BT][LR])?$/i;

for (const c of comps) {
  const des = String(typeof c.getState_Designator === 'function' ? c.getState_Designator() : (c.designator ?? '')).trim();
  const lid = Number(typeof c.getState_Layer === 'function' ? c.getState_Layer() : (c.layer ?? 1));
  if (lid === 2) botCount++; else topCount++;
  if (!des || des.includes('?')) {
    unannotated.push(des || '<EMPTY>');
  } else {
    if (seenDes.has(des)) dupDes.push(des);
    seenDes.add(des);
    if (markName.test(des)) componentMarks.add(c);
  }
}
if (unannotated.length > 0) failures.push(`Unannotated component designators: ${unannotated.slice(0, 10).join(', ')}`);
if (dupDes.length > 0) failures.push(`Duplicate PCB component designators: ${dupDes.slice(0, 10).join(', ')}`);

// A free F1 pad and a BGA terminal named F1 can have identical copper.
// Match ownership using both primitive identity and the physical pad center.
const idOf = p => p.getState_PrimitiveId?.() ?? p.primitiveId;
const padNumber = p => String(p.getState_PadNumber?.() ?? p.padNumber ?? p.number ?? '').trim();
const markNumber = name => /^F\d+$/i.test(name) || markName.test(name);
const center = p => {
  const layer = p.getState_Layer?.() ?? p.layer;
  const x = p.getState_X?.() ?? p.x, y = p.getState_Y?.() ?? p.y;
  return [layer, x, y].every(Number.isFinite) ? [layer, x.toFixed(3), y.toFixed(3)].join('/') : null;
};
const candidates = (await eda.pcb_PrimitivePad?.getAll?.() || []).filter(p => markNumber(padNumber(p)));
const needsCenters = candidates.some(p => !idOf(p));
const terminalIds = new Set(), terminalCenters = new Set(), marks = [];
let ownershipKnown = Array.isArray(componentRows);
for (const c of comps) {
  if (!candidates.length && !componentMarks.has(c)) continue;
  const id = idOf(c);
  const pins = id && await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId?.(id);
  if (!Array.isArray(pins)) { ownershipKnown = false; continue; }
  for (const pin of pins) {
    const pid = idOf(pin), xy = center(pin);
    if (pid) terminalIds.add(pid);
    if (xy) terminalCenters.add(xy);
    if (!xy && (!pid || needsCenters)) ownershipKnown = false;
  }
  if (componentMarks.has(c) && pins.length === 1) {
    const number = padNumber(pins[0]);
    if (/^\d*$/.test(number) || markNumber(number)) marks.push(pins[0]);
  }
}
if (ownershipKnown) {
  for (const p of candidates) if (!terminalIds.has(idOf(p)) && !terminalCenters.has(center(p))) marks.push(p);
} else if (candidates.length) warnings.push('Cannot verify pad ownership. Standalone fiducials were excluded.');

const markIds = new Set(), markCenters = new Set();
const fiducialsBySide = { top: 0, bottom: 0 };
for (const p of marks) {
  const id = idOf(p), xy = center(p), layer = p.getState_Layer?.() ?? p.layer;
  if (!xy || ![1, 2].includes(layer) || markIds.has(id) || markCenters.has(xy)) continue;
  const shape = p.getState_Pad?.() ?? p.pad;
  if (!Array.isArray(shape) || shape[0] !== 'ELLIPSE' || !Number.isFinite(shape[1]) ||
      shape[1] !== shape[2] || shape[1] < 35 || shape[1] > 45) continue;
  const net = p.getState_Net?.() ?? p.net;
  const hole = p.getState_Hole?.() ?? p.hole;
  const drill = p.getState_HoleDiameter?.() ?? p.holeDiameter;
  if ((!p.getState_Net && net === undefined) || String(net ?? '').trim()) continue;
  const holeKnown = typeof p.getState_Hole === 'function' || hole !== undefined || drill === 0;
  if (!holeKnown || hole != null || (drill != null && drill !== 0)) continue;
  if (id) markIds.add(id);
  markCenters.add(xy);
  fiducialsBySide[layer === 1 ? 'top' : 'bottom']++;
}
const fiducialCount = markCenters.size;
if (Math.max(fiducialsBySide.top, fiducialsBySide.bottom) < 3) {
  const msg = `Check SMT optical fiducials (top ${fiducialsBySide.top}, bottom ${fiducialsBySide.bottom}). Verify three marks on one assembly side and review mask and paste artwork.`;
  if (REQUIRE_FIDUCIALS) failures.push(msg); else warnings.push(msg);
}

// 3. Silkscreen Text DFM Check (layers 3=TopSilk, 4=BotSilk)
const strings = (eda.pcb_PrimitiveString && typeof eda.pcb_PrimitiveString.getAll === 'function')
  ? ((await eda.pcb_PrimitiveString.getAll()) || [])
  : [];
let tinySilkCount = 0;
for (const st of strings) {
  const lid = Number(typeof st.getState_Layer === 'function' ? st.getState_Layer() : (st.layer ?? 0));
  if (lid !== 3 && lid !== 4) continue;
  const h = Number(typeof st.getState_FontSize === 'function' ? st.getState_FontSize() : (st.fontSize ?? st.height ?? 40));
  const sw = Number(typeof st.getState_LineWidth === 'function' ? st.getState_LineWidth() : (st.lineWidth ?? 6));
  if ((h > 0 && h < MIN_SILK_HEIGHT_MIL) || (sw > 0 && sw < MIN_SILK_STROKE_MIL)) tinySilkCount++;
}
if (tinySilkCount > 0) {
  warnings.push(`${tinySilkCount} silkscreen string(s) below ${MIN_SILK_HEIGHT_MIL}/${MIN_SILK_STROKE_MIL} mil — run scripts/eda/pcb_silk_and_orient.js`);
}

// 4. Copper Pours, Ratlines & DRC
const pours = (eda.pcb_PrimitivePour && typeof eda.pcb_PrimitivePour.getAll === 'function')
  ? ((await eda.pcb_PrimitivePour.getAll()) || [])
  : [];
if (pours.length === 0) warnings.push('No copper pours detected on PCB (check GND/Power plane pours)');

let ratlines = null;
try {
  ratlines = (await readRatlines()).length;
} catch (_) {}
if (ratlines !== 0) failures.push(`Unrouted ratlines: ${ratlines ?? 'unknown'}`);

let drcTotal = null;
try {
  const passed = await eda.pcb_Drc?.check?.(true, false, false);
  const drcDet = await eda.pcb_Drc?.checkDetailed?.();
  drcTotal = drcDet?.totalCount ?? null;
  if (!cleanPcbDrc(passed, drcDet)) {
    failures.push(`PCB DRC failed or incomplete (totalCount=${drcTotal ?? 'unknown'})`);
  }
} catch (err) {
  failures.push(`PCB DRC unavailable: ${err}`);
}

await target.verify();
return {
  ...target.scope, ok: failures.length === 0,
  board: { widthMm: boardWmm, heightMm: boardHmm, outlineSegments: outlineSegs.length },
  components: { total: comps.length, top: topCount, bottom: botCount, duplicateCount: dupDes.length, unannotatedCount: unannotated.length },
  fiducials: fiducialCount, fiducialsBySide,
  silkscreen: { totalStrings: strings.length, belowDfmCount: tinySilkCount },
  copperPours: pours.length,
  ratlines,
  drcViolations: drcTotal,
  failures,
  warnings,
};
