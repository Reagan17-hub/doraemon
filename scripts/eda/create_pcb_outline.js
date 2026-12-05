/**
 * create_pcb_outline.js - Declarative PCB board outline, stackup layer count & mounting-hole
 * initializer for `lceda-pro invoke`.
 *
 * Accepts either a full `design_spec.json` (reading `mechanical_and_stackup`) or a compact
 * config object via `globalThis.__BOARD_SPEC__`:
 *   {
 *     width_mm: 70, height_mm: 50, copper_layers: 4, corner_radius_mm: 2.0,
 *     origin_x_mm: 0, origin_y_mm: 0,
 *     mounting_holes: [{ x_mm: 4, y_mm: 4, diameter_mm: 3.2 }]
 *   }
 *
 * Usage:
 *   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/create_pcb_outline.js \
 *     --config-var __BOARD_SPEC__ --config-file design_spec.json --save-evidence evidence/pcb_outline.json
 */
const rawSpec = globalThis.__BOARD_SPEC__;
if (!rawSpec) {
  return { ok: false, error: 'Provide globalThis.__BOARD_SPEC__ (design_spec.json or board object) before invoking.' };
}

const mech = rawSpec.mechanical_and_stackup || rawSpec;
const widthMm = Number(mech.width_mm || 0);
const heightMm = Number(mech.height_mm || 0);
if (!(widthMm > 0 && heightMm > 0)) {
  return { ok: false, error: `Invalid board dimensions: width_mm=${widthMm}, height_mm=${heightMm}` };
}

const MIL_PER_MM = 39.37007874;
const toMil = (mm) => Math.round(Number(mm) * MIL_PER_MM * 100) / 100;

const ox = Number(mech.origin_x_mm || 0);
const oy = Number(mech.origin_y_mm || 0);
const copperLayers = Number(mech.copper_layers || 2);
const cornerR = Math.max(0, Math.min(Number(mech.corner_radius_mm || 0), Math.min(widthMm, heightMm) / 4));
const replaceExisting = mech.replaceExisting !== false;

// 1. Configure copper layer count (2 or 4)
if (eda.pcb_Layer && typeof eda.pcb_Layer.setTheNumberOfCopperLayers === 'function') {
  await eda.pcb_Layer.setTheNumberOfCopperLayers(copperLayers);
}

// 2. Optionally clear existing board outline polylines on Layer 11 (BOARD_OUTLINE)
let removedOld = 0;
if (replaceExisting && eda.pcb_PrimitivePolyline && typeof eda.pcb_PrimitivePolyline.getAll === 'function') {
  const existing = (await eda.pcb_PrimitivePolyline.getAll(11)) || [];
  const ids = existing
    .map((p) => (typeof p.getState_PrimitiveId === 'function' ? p.getState_PrimitiveId() : p.primitiveId))
    .filter(Boolean);
  if (ids.length > 0 && typeof eda.pcb_PrimitivePolyline.delete === 'function') {
    await eda.pcb_PrimitivePolyline.delete(ids);
    removedOld = ids.length;
  }
}

// 3. Build closed outline polygon (chamfered corners when corner_radius_mm > 0)
const x0 = toMil(ox);
const y0 = toMil(oy);
const x1 = toMil(ox + widthMm);
const y1 = toMil(oy + heightMm);
const cr = toMil(cornerR);

const pts = cr > 0
  ? [
      x0 + cr, y0,
      x1 - cr, y0,
      x1, y0 + cr,
      x1, y1 - cr,
      x1 - cr, y1,
      x0 + cr, y1,
      x0, y1 - cr,
      x0, y0 + cr,
      x0 + cr, y0,
    ]
  : [x0, y0, x1, y0, x1, y1, x0, y1, x0, y0];

let outlineCreated = false;
if (eda.pcb_MathPolygon && typeof eda.pcb_MathPolygon.createPolygon === 'function' && eda.pcb_PrimitivePolyline) {
  const poly = eda.pcb_MathPolygon.createPolygon(pts);
  await eda.pcb_PrimitivePolyline.create('', 11, poly, 10, true);
  outlineCreated = true;
} else if (eda.pcb_PrimitiveLine && typeof eda.pcb_PrimitiveLine.create === 'function') {
  for (let i = 0; i + 3 < pts.length; i += 2) {
    await eda.pcb_PrimitiveLine.create('', 11, pts[i], pts[i + 1], pts[i + 2], pts[i + 3], 10, true);
  }
  outlineCreated = true;
}

// 4. Create non-plated mounting holes (NPTH)
let holesCreated = 0;
const holes = Array.isArray(mech.mounting_holes) ? mech.mounting_holes : [];
if (holes.length > 0 && eda.pcb_PrimitiveHole && typeof eda.pcb_PrimitiveHole.create === 'function') {
  for (const h of holes) {
    const hx = toMil(ox + Number(h.x_mm || 0));
    const hy = toMil(oy + Number(h.y_mm || 0));
    const dia = toMil(Number(h.diameter_mm || 3.2));
    await eda.pcb_PrimitiveHole.create(hx, hy, dia, true);
    holesCreated++;
  }
}

if (eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
  await eda.pcb_Document.save();
}

return {
  ok: outlineCreated,
  width_mm: widthMm,
  height_mm: heightMm,
  copperLayers,
  corner_radius_mm: cornerR,
  removedOldOutlines: removedOld,
  outlineCreated,
  holesCreated,
};
