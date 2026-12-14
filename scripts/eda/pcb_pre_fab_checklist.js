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
const REQUIRE_FIDUCIALS = cfg.requireFiducials === true;
const MIN_SILK_HEIGHT_MIL = Number(cfg.minSilkHeightMil ?? 28.0);
const MIN_SILK_STROKE_MIL = Number(cfg.minSilkStrokeMil ?? 5.5);

const failures = [];
const warnings = [];

// 1. Board Outline (layerId === 11)
const allLines = (eda.pcb_PrimitiveLine && typeof eda.pcb_PrimitiveLine.getAll === 'function')
  ? ((await eda.pcb_PrimitiveLine.getAll()) || [])
  : [];
const outlineSegs = [];
let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
for (const ln of allLines) {
  const lid = Number(typeof ln.getState_Layer === 'function' ? ln.getState_Layer() : ln.layer);
  if (lid !== 11) continue;
  outlineSegs.push(ln);
  const sx = Number(typeof ln.getState_StartX === 'function' ? ln.getState_StartX() : (ln.startX ?? NaN));
  const sy = Number(typeof ln.getState_StartY === 'function' ? ln.getState_StartY() : (ln.startY ?? NaN));
  const ex = Number(typeof ln.getState_EndX === 'function' ? ln.getState_EndX() : (ln.endX ?? NaN));
  const ey = Number(typeof ln.getState_EndY === 'function' ? ln.getState_EndY() : (ln.endY ?? NaN));
  for (const x of [sx, ex]) { if (Number.isFinite(x)) { minX = Math.min(minX, x); maxX = Math.max(maxX, x); } }
  for (const y of [sy, ey]) { if (Number.isFinite(y)) { minY = Math.min(minY, y); maxY = Math.max(maxY, y); } }
}
const boardWmm = Number.isFinite(minX) ? Number(((maxX - minX) * 0.0254).toFixed(2)) : 0;
const boardHmm = Number.isFinite(minY) ? Number(((maxY - minY) * 0.0254).toFixed(2)) : 0;
if (outlineSegs.length < 4 || boardWmm <= 0 || boardHmm <= 0) {
  failures.push(`Board outline on layer 11 incomplete (segments=${outlineSegs.length}, bbox=${boardWmm}x${boardHmm}mm)`);
}

// 2. Component Designator Integrity & Fiducial Detection
const comps = (eda.pcb_PrimitiveComponent && typeof eda.pcb_PrimitiveComponent.getAll === 'function')
  ? ((await eda.pcb_PrimitiveComponent.getAll()) || [])
  : [];
const seenDes = new Set();
const dupDes = [];
const unannotated = [];
let topCount = 0, botCount = 0, fiducialCount = 0;

for (const c of comps) {
  const des = String(typeof c.getState_Designator === 'function' ? c.getState_Designator() : (c.designator ?? '')).trim();
  const lid = Number(typeof c.getState_Layer === 'function' ? c.getState_Layer() : (c.layer ?? 1));
  if (lid === 2) botCount++; else topCount++;
  if (!des || des.includes('?')) {
    unannotated.push(des || '<EMPTY>');
  } else {
    if (seenDes.has(des)) dupDes.push(des);
    seenDes.add(des);
    if (/^(FID|MARK)/i.test(des)) fiducialCount++;
  }
}
if (unannotated.length > 0) failures.push(`Unannotated component designators: ${unannotated.slice(0, 10).join(', ')}`);
if (dupDes.length > 0) failures.push(`Duplicate PCB component designators: ${dupDes.slice(0, 10).join(', ')}`);

// Also check standalone fiducial pads (no net, ~39mil pad)
const pads = (eda.pcb_PrimitivePad && typeof eda.pcb_PrimitivePad.getAll === 'function')
  ? ((await eda.pcb_PrimitivePad.getAll()) || [])
  : [];
for (const p of pads) {
  const net = String(typeof p.getState_Net === 'function' ? p.getState_Net() : (p.net ?? '')).trim();
  const w = Number(typeof p.getState_Width === 'function' ? p.getState_Width() : (p.width ?? 0));
  const hole = Number(typeof p.getState_HoleDiameter === 'function' ? p.getState_HoleDiameter() : (p.holeDiameter ?? 0));
  if (!net && hole === 0 && w >= 35 && w <= 45) fiducialCount++;
}
if (fiducialCount < 3) {
  const msg = `Only ${fiducialCount} SMT optical fiducial(s) detected (< 3 recommended for JLCPCB SMT — run scripts/eda/pcb_add_fiducials.js)`;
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
  const r = await eda.pcb_Drc?.getRatlines?.();
  ratlines = Array.isArray(r) ? r.length : null;
} catch (_) {}
if (ratlines !== 0) failures.push(`Unrouted ratlines: ${ratlines ?? 'unknown'}`);

let drcTotal = null;
try {
  const passed = await eda.pcb_Drc?.check?.(true, false, false);
  const drcDet = await eda.pcb_Drc?.checkDetailed?.();
  drcTotal = drcDet?.totalCount ?? null;
  if (passed !== true || drcTotal !== 0 ||
      [drcDet?.errorCount, drcDet?.warningCount].some(n => n != null && n !== 0)) {
    failures.push(`PCB DRC failed or incomplete (totalCount=${drcTotal ?? 'unknown'})`);
  }
} catch (err) {
  failures.push(`PCB DRC unavailable: ${err}`);
}

return {
  ok: failures.length === 0,
  board: { widthMm: boardWmm, heightMm: boardHmm, outlineSegments: outlineSegs.length },
  components: { total: comps.length, top: topCount, bottom: botCount, duplicateCount: dupDes.length, unannotatedCount: unannotated.length },
  fiducials: fiducialCount,
  silkscreen: { totalStrings: strings.length, belowDfmCount: tinySilkCount },
  copperPours: pours.length,
  ratlines,
  drcViolations: drcTotal,
  failures,
  warnings,
};
