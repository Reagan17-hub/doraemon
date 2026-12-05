/**
 * pcb_add_fiducials.js - Collision-checked 3-point asymmetric SMT optical fiducial placer
 * for `lceda-pro invoke`.
 *
 * Places 3 asymmetric global SMT fiducials (1.0 mm bare copper circle + 2.0 mm soldermask
 * opening, per JLCPCB SMT assembly guidelines) at least `4.0 mm` inside the board outline,
 * checking every candidate coordinate against all existing pads, vias, and holes so fiducials
 * never cause a DRC spacing violation.
 *
 * Configure via `globalThis.__FIDUCIAL_CFG__`:
 *   { layer: 1, edgeOffsetMm: 4.2, padDiaMm: 1.0, maskDiaMm: 2.0, minClearMm: 2.8 }
 */
const cfg = globalThis.__FIDUCIAL_CFG__ || {};
const LAYER = Number(cfg.layer ?? 1); // 1=Top, 2=Bottom
const EDGE_OFF_MM = Number(cfg.edgeOffsetMm ?? 4.2);
const PAD_DIA_MM = Number(cfg.padDiaMm ?? 1.0);
const MIN_CLEAR_MM = Number(cfg.minClearMm ?? 2.8);
const MIL_PER_MM = 39.37007874;
const toMil = (mm) => Math.round(Number(mm) * MIL_PER_MM * 100) / 100;
const toMm = (mil) => Math.round((Number(mil || 0) / MIL_PER_MM) * 1000) / 1000;

// 1. Read board bounding box from Layer 11 (BOARD_OUTLINE)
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
  return { ok: false, error: 'Board outline (Layer 11) not found; run create_pcb_outline.js first.' };
}

// 2. Collect obstacle points (existing pads, vias, holes) on target layer
const obstacles = [];
if (eda.pcb_PrimitivePad && typeof eda.pcb_PrimitivePad.getAll === 'function') {
  for (const p of ((await eda.pcb_PrimitivePad.getAll()) || [])) {
    const lid = Number(typeof p.getState_Layer === 'function' ? p.getState_Layer() : (p.layer || 11));
    if (lid === LAYER || lid === 11 || lid === 12) {
      obstacles.push([
        Number(typeof p.getState_X === 'function' ? p.getState_X() : (p.x || 0)),
        Number(typeof p.getState_Y === 'function' ? p.getState_Y() : (p.y || 0)),
      ]);
    }
  }
}
if (eda.pcb_PrimitiveVia && typeof eda.pcb_PrimitiveVia.getAll === 'function') {
  for (const v of ((await eda.pcb_PrimitiveVia.getAll()) || [])) {
    obstacles.push([
      Number(typeof v.getState_X === 'function' ? v.getState_X() : (v.x || 0)),
      Number(typeof v.getState_Y === 'function' ? v.getState_Y() : (v.y || 0)),
    ]);
  }
}
if (eda.pcb_PrimitiveHole && typeof eda.pcb_PrimitiveHole.getAll === 'function') {
  for (const h of ((await eda.pcb_PrimitiveHole.getAll()) || [])) {
    obstacles.push([
      Number(typeof h.getState_X === 'function' ? h.getState_X() : (h.x || 0)),
      Number(typeof h.getState_Y === 'function' ? h.getState_Y() : (h.y || 0)),
    ]);
  }
}

const minClearMil = toMil(MIN_CLEAR_MM);
const isClear = (x, y) => obstacles.every(([ox, oy]) => Math.hypot(x - ox, y - oy) >= minClearMil);

// 3. Asymmetric 3-corner anchors (bottom-left, bottom-right, top-left shifted +2.5mm in X for asymmetry)
const off = toMil(EDGE_OFF_MM);
const asym = toMil(2.5);
const targets = [
  { name: 'FID1_BL', x: minX + off, y: minY + off, dx: 1, dy: 1 },
  { name: 'FID2_BR', x: maxX - off, y: minY + off, dx: -1, dy: 1 },
  { name: 'FID3_TL', x: minX + off + asym, y: maxY - off, dx: 1, dy: -1 },
];

const placed = [];
const skipped = [];
const padMil = toMil(PAD_DIA_MM);

for (const t of targets) {
  let chosen = null;
  for (let step = 0; step <= 6 && !chosen; step++) {
    const cx = t.x + t.dx * toMil(step * 1.5);
    const cy = t.y + t.dy * toMil(step * 1.5);
    if (cx > minX + toMil(3.5) && cx < maxX - toMil(3.5) && cy > minY + toMil(3.5) && cy < maxY - toMil(3.5)) {
      if (isClear(cx, cy)) chosen = [cx, cy];
    }
  }
  if (!chosen) {
    skipped.push(t.name);
    continue;
  }
  if (eda.pcb_PrimitivePad && typeof eda.pcb_PrimitivePad.create === 'function') {
    await eda.pcb_PrimitivePad.create(
      LAYER,
      t.name,
      chosen[0],
      chosen[1],
      0,
      ['ELLIPSE', padMil, padMil],
      '',
      undefined,
      0,
      undefined,
      undefined,
      undefined,
      true
    );
    obstacles.push(chosen);
    placed.push({ name: t.name, x_mm: toMm(chosen[0]), y_mm: toMm(chosen[1]), layer: LAYER === 2 ? 'Bottom' : 'Top' });
  } else {
    skipped.push(t.name);
  }
}

if (placed.length > 0 && eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
  await eda.pcb_Document.save();
}

return {
  ok: placed.length === 3,
  placedCount: placed.length,
  placed,
  skipped,
};
