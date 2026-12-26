// @eda-invoke pcb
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

const active = await requirePcb(rawSpec);
const mech = rawSpec.mechanical_and_stackup || rawSpec;
const widthMm = mech.width_mm, heightMm = mech.height_mm;
const ox = mech.origin_x_mm ?? 0, oy = mech.origin_y_mm ?? 0;
const cornerR = mech.corner_radius_mm ?? 0;
const replaceExisting = mech.replaceExisting === true;
const holes = mech.mounting_holes ?? [];
const toMil = mm => Math.round(mm / 0.0254 * 100) / 100;
const stack = async () => (await eda.pcb_Layer.getStackup()).layers.filter(l => l.kind === 'copper').length;
const currentLayers = await stack();
const copperLayers = mech.copper_layers ?? mech.layers ?? currentLayers;
if ((mech.copper_layers != null && mech.layers != null && mech.copper_layers !== mech.layers) ||
    !Number.isInteger(copperLayers) || copperLayers < 2 || copperLayers > 32 || copperLayers % 2)
  throw new Error('Check copper_layers and layers');
if (![ox, oy, widthMm, heightMm, cornerR].every(Number.isFinite) ||
    widthMm <= 0 || heightMm <= 0 || cornerR < 0 || cornerR * 2 > Math.min(widthMm, heightMm) ||
    !Array.isArray(holes)) throw new Error('Invalid board size, radius, origin or mounting hole list');
const x0 = toMil(ox), y0 = toMil(oy), x1 = toMil(ox + widthMm), y1 = toMil(oy + heightMm);
if (![x0,y0,x1,y1].every(Number.isFinite) || x0 >= x1 || y0 >= y1)
  throw new Error('Board dimensions outside editor precision');
const cr = toMil(cornerR);
if (cornerR > 0 && !cr) throw new Error('Corner is smaller than editor precision');
const outlinePolys = await eda.pcb_PrimitivePolyline.getAll(undefined, 11);
const outlineLines = await eda.pcb_PrimitiveLine.getAll(undefined, 11);
if (outlineLines.length || outlinePolys.length > 1 || (outlinePolys.length && !replaceExisting))
  throw new Error('Board outline already exists. Review the contour and cutouts on a copy.');
const oldIds = outlinePolys.map(p => {
  const id = p.getState_PrimitiveId?.() ?? p.primitiveId;
  if (!id || (p.getState_Layer?.() ?? p.layer) !== 11) throw new Error('Outline layer mismatch');
  return id;
});
if (holes.length && !eda.pcb_PrimitiveHole?.create && !eda.pcb_PrimitivePad?.create)
  throw new Error('Unable to create NPTH drills with this editor');
const drills = [];
for (const h of holes) {
  const r = (h.diameter_mm ?? 3.2) / 2;
  const x = h.x_mm, y = h.y_mm;
  const dx = Math.min(x, widthMm - x), dy = Math.min(y, heightMm - y);
  if (![x, y, h.diameter_mm ?? 3.2].every(Number.isFinite) || !(toMil(2*r) > 0) ||
      Math.min(dx, dy) < r || (dx < cornerR && dy < cornerR && Math.hypot(cornerR-dx, cornerR-dy) + r > cornerR) ||
      drills.some(d => Math.hypot(d.x-x,d.y-y) < d.r + r))
    throw new Error('Check mounting hole coordinates and edge clearance');
  drills.push({x,y,r});
}
if (drills.length && oldIds.length) throw new Error('Review existing holes separately before outline replacement');
// R uses the upper left corner. Its height extends toward smaller Y in the native board.
const points = cr > 0 ? ['R',x0,y1,toMil(widthMm),toMil(heightMm),0,cr]
  : [x0,y0,'L',x1,y0,x1,y1,x0,y1,x0,y0];
const polygon = eda.pcb_MathPolygon.createPolygon(points);
if (!polygon) throw new Error('Unsupported outline geometry');
const scope = { projectId: active.parentProjectUuid, pcbUuid: active.uuid };
if (currentLayers !== copperLayers) {
  if (oldIds.length || (await eda.pcb_PrimitivePour.getAll()).length ||
      (await eda.pcb_PrimitiveLine.getAll()).length || (await eda.pcb_PrimitiveVia.getAll()).length ||
      (await eda.pcb_PrimitivePolyline.getAll()).length || currentLayers > copperLayers)
    throw new Error('Do not change an existing stack with the outline initializer');
  await requirePcb(scope);
  if (!await eda.pcb_Layer.setTheNumberOfCopperLayers(copperLayers))
    throw new Error('Unable to change copper stack on this blank copy');
  if (await stack() !== copperLayers) {
    // 4.1.126 can activate inner layers before its physical stack has refreshed.
    // Do not place the contour until a fresh read confirms the physical layer count.
    const saved = await eda.pcb_Document.save();
    return { ok: false, ...scope, reopenRequired: true, saved, outlineCreated: false,
      requestedLayers: copperLayers, observedLayers: await stack(),
      error: saved ? 'Reopen the saved working copy and verify its stack before creating the outline.'
                   : 'Stack save failed. Inspect the copy before retrying.' };
  }
}
await requirePcb(scope);
await pcbGroup('Board outline and mounting holes', async () => {
  if (!await eda.pcb_PrimitivePolyline.create('',11,polygon,10,true)) throw new Error('Outline creation failed');
  if (oldIds.length && !await eda.pcb_PrimitivePolyline.delete(oldIds)) throw new Error('Old outline still present');
  for (const drill of drills) {
    const x = toMil(ox + drill.x), y = toMil(oy + drill.y), d = toMil(drill.r * 2);
    const hole = eda.pcb_PrimitiveHole?.create
      ? await eda.pcb_PrimitiveHole.create(x, y, d, true)
      : await eda.pcb_PrimitivePad.create(12, '', x, y, 0, ['ELLIPSE', d, d], '', ['ROUND', d], 0, 0, 0, false, 0);
    if (!hole) throw new Error('Drill creation failed');
  }
  await requirePcb(scope);
  if ((await eda.pcb_PrimitivePolyline.getAll(undefined, 11)).length !== 1)
    throw new Error('Check the resulting outline');
});
if (!await eda.pcb_Document.save()) throw new Error('PCB save failed');
return { ok: true, ...scope, width_mm: widthMm, height_mm: heightMm, copperLayers, corner_radius_mm: cornerR,
  removedOldOutlines: oldIds.length, outlineCreated: true, holesCreated: drills.length };
