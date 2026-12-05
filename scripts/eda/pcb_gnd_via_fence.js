/**
 * pcb_gnd_via_fence.js - Clearance-verified EMI perimeter GND via-fence stitcher
 * for `lceda-pro invoke`.
 *
 * Places a uniform Faraday-cage ring of `12/24mil` `GND` stitching vias around the PCB
 * perimeter (`insetMm = 1.5`, `pitchMm = 5.0` < lambda/20 @ 2.4GHz), automatically checking:
 *   - Distance to every existing pad, via, hole, and copper track segment (`>= minClearMil`)
 *   - Optional `rfKeepouts` bounding boxes (never intrudes into Wi-Fi/BLE PCB antenna zones)
 *
 * Configure via optional `globalThis.__FENCE_CFG__`:
 *   {
 *     net: 'GND', insetMm: 1.5, pitchMm: 5.0, viaHoleMil: 12, viaDiaMil: 24,
 *     minClearMil: 24, rfKeepouts: [{ minX_mm: 25, maxX_mm: 45, minY_mm: 43, maxY_mm: 50 }]
 *   }
 */
const cfg = globalThis.__FENCE_CFG__ || {};
const NET = String(cfg.net || 'GND');
const INSET_MM = Number(cfg.insetMm ?? 1.5);
const PITCH_MM = Number(cfg.pitchMm ?? 5.0);
const VIA_HOLE = Number(cfg.viaHoleMil ?? 12);
const VIA_DIA = Number(cfg.viaDiaMil ?? 24);
const MIN_CLEAR = Number(cfg.minClearMil ?? 24);
const RF_KEEPOUTS = Array.isArray(cfg.rfKeepouts) ? cfg.rfKeepouts : [];
const MIL_PER_MM = 39.37007874;
const toMil = (mm) => Math.round(Number(mm) * MIL_PER_MM * 100) / 100;

// 1. Read board outline bounding box (Layer 11)
let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
const pls = (await eda.pcb_PrimitivePolyline.getAll(11)) || [];
for (const pl of pls) {
  const poly = typeof pl.getState_Polygon === 'function' ? pl.getState_Polygon() : pl.polygon;
  const src = Array.isArray(poly) ? poly : (poly?.getSource ? poly.getSource() : (poly?.source || []));
  const flat = Array.isArray(src) ? src.flat(2) : [];
  for (let i = 0; i + 1 < flat.length; i += 2) {
    if (typeof flat[i] === 'number' && typeof flat[i + 1] === 'number') {
      if (flat[i] < minX) minX = flat[i];
      if (flat[i] > maxX) maxX = flat[i];
      if (flat[i + 1] < minY) minY = flat[i + 1];
      if (flat[i + 1] > maxY) maxY = flat[i + 1];
    }
  }
}
if (!Number.isFinite(minX)) {
  return { ok: false, error: 'Board outline (Layer 11) not found.' };
}

// 2. Collect obstacle points (pads, vias, holes) & copper track segments
const obsPts = [];
if (eda.pcb_PrimitivePad && typeof eda.pcb_PrimitivePad.getAll === 'function') {
  for (const p of ((await eda.pcb_PrimitivePad.getAll()) || [])) {
    obsPts.push([
      Number(typeof p.getState_X === 'function' ? p.getState_X() : (p.x || 0)),
      Number(typeof p.getState_Y === 'function' ? p.getState_Y() : (p.y || 0)),
    ]);
  }
}
if (eda.pcb_PrimitiveVia && typeof eda.pcb_PrimitiveVia.getAll === 'function') {
  for (const v of ((await eda.pcb_PrimitiveVia.getAll()) || [])) {
    obsPts.push([
      Number(typeof v.getState_X === 'function' ? v.getState_X() : (v.x || 0)),
      Number(typeof v.getState_Y === 'function' ? v.getState_Y() : (v.y || 0)),
    ]);
  }
}
if (eda.pcb_PrimitiveHole && typeof eda.pcb_PrimitiveHole.getAll === 'function') {
  for (const h of ((await eda.pcb_PrimitiveHole.getAll()) || [])) {
    obsPts.push([
      Number(typeof h.getState_X === 'function' ? h.getState_X() : (h.x || 0)),
      Number(typeof h.getState_Y === 'function' ? h.getState_Y() : (h.y || 0)),
    ]);
  }
}

const segs = [];
for (const ln of ((await eda.pcb_PrimitiveLine.getAll()) || [])) {
  const lid = Number(typeof ln.getState_Layer === 'function' ? ln.getState_Layer() : ln.layer);
  if (!(lid === 1 || lid === 2 || (lid >= 15 && lid <= 46))) continue;
  segs.push([
    Number(typeof ln.getState_StartX === 'function' ? ln.getState_StartX() : (ln.startX || 0)),
    Number(typeof ln.getState_StartY === 'function' ? ln.getState_StartY() : (ln.startY || 0)),
    Number(typeof ln.getState_EndX === 'function' ? ln.getState_EndX() : (ln.endX || 0)),
    Number(typeof ln.getState_EndY === 'function' ? ln.getState_EndY() : (ln.endY || 0)),
  ]);
}

const ptSegDist = (px, py, x1, y1, x2, y2) => {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const l2 = dx * dx + dy * dy;
  if (l2 === 0) return Math.hypot(px - x1, py - y1);
  const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / l2));
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
};

const inRfKeepout = (x, y) => RF_KEEPOUTS.some(
  (b) => x >= toMil(b.minX_mm) && x <= toMil(b.maxX_mm) && y >= toMil(b.minY_mm) && y <= toMil(b.maxY_mm)
);

const isClear = (x, y) => {
  if (inRfKeepout(x, y)) return false;
  for (const [ox, oy] of obsPts) {
    if (Math.hypot(x - ox, y - oy) < MIN_CLEAR) return false;
  }
  for (const [x1, y1, x2, y2] of segs) {
    if (ptSegDist(x, y, x1, y1, x2, y2) < MIN_CLEAR) return false;
  }
  return true;
};

// 3. Walk 4 perimeter edges inset by INSET_MM at PITCH_MM spacing
const ins = toMil(INSET_MM);
const pitch = toMil(PITCH_MM);
const x0 = minX + ins;
const x1 = maxX - ins;
const y0 = minY + ins;
const y1 = maxY - ins;

const candidates = [];
for (let x = x0; x <= x1; x += pitch) {
  candidates.push([x, y0], [x, y1]);
}
for (let y = y0 + pitch; y < y1; y += pitch) {
  candidates.push([x0, y], [x1, y]);
}

let viasPlaced = 0;
let skippedObstacles = 0;
for (const [cx, cy] of candidates) {
  const rx = Math.round(cx * 100) / 100;
  const ry = Math.round(cy * 100) / 100;
  if (!isClear(rx, ry)) {
    skippedObstacles++;
    continue;
  }
  if (eda.pcb_PrimitiveVia && typeof eda.pcb_PrimitiveVia.create === 'function') {
    await eda.pcb_PrimitiveVia.create(NET, rx, ry, VIA_HOLE, VIA_DIA, undefined, undefined, undefined, undefined, true);
    obsPts.push([rx, ry]);
    viasPlaced++;
  }
}

if (viasPlaced > 0) {
  if (eda.pcb_PrimitivePour && typeof eda.pcb_PrimitivePour.rebuildAllCopperRegions === 'function') {
    await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  }
  if (eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
    await eda.pcb_Document.save();
  }
}

return {
  ok: true,
  net: NET,
  candidatesEvaluated: candidates.length,
  viasPlaced,
  skippedObstacles,
};
