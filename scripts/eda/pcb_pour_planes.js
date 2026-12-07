/**
 * pcb_pour_planes.js - Universal 2L/4L Real Copper Pour Builder with RF Keepout Exclusion
 * for `lceda-pro invoke`.
 *
 * Replaces stale pours idempotently and builds real solid inset copper pours + rebuilds all regions:
 *   - 2-Layer default: Bottom (2) = 'GND' + Top (1) = 'GND' (inset 0.35 mm)
 *   - 4-Layer default: In1 (15) = 'GND' + In2 (16) = '5V' (inset 0.50 mm), plus optional outer L1/L4 GND pours
 *   - RF Keepout support: pass `rfKeepout: { edge: 'top'|'bottom'|'left'|'right', depthMm: 12 }` to pull
 *     ALL copper pours back from an edge PCB antenna automatically!
 *
 * Configure via `globalThis.__POUR_CFG__`:
 *   { layers: 4, in1Net: 'GND', in2Net: '5V', outerGndPour: true, insetMm: 0.5, rfKeepout: { edge: 'top', depthMm: 12 } }
 */
const cfg = globalThis.__POUR_CFG__ || {};
const LAYERS = Number(cfg.layers ?? 4);
const IN1_NET = String(cfg.in1Net ?? 'GND');
const IN2_NET = String(cfg.in2Net ?? '5V');
const OUTER_GND_POUR = cfg.outerGndPour !== undefined ? Boolean(cfg.outerGndPour) : (LAYERS <= 2);
const INSET_MM = Number(cfg.insetMm ?? (LAYERS >= 4 ? 0.5 : 0.35));
const RF_KEEPOUT = cfg.rfKeepout || null;
const MIL_PER_MM = 39.37007874;
const mmToMil = (v) => Math.round(v * MIL_PER_MM * 100) / 100;

// 1. Derive board outline bounding box from Layer 11 (or explicit cfg bounds)
let minX = cfg.originXMm !== undefined ? mmToMil(cfg.originXMm) : Infinity;
let minY = cfg.originYMm !== undefined ? mmToMil(cfg.originYMm) : Infinity;
let maxX = (cfg.originXMm !== undefined && cfg.widthMm !== undefined) ? mmToMil(cfg.originXMm + cfg.widthMm) : -Infinity;
let maxY = (cfg.originYMm !== undefined && cfg.heightMm !== undefined) ? mmToMil(cfg.originYMm + cfg.heightMm) : -Infinity;

if (!Number.isFinite(minX) || !Number.isFinite(maxX)) {
  const absorb = (x, y) => {
    if (typeof x === 'number' && typeof y === 'number') {
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
  };
  const pls = (await eda.pcb_PrimitivePolyline.getAll(11)) || [];
  for (const pl of pls) {
    const poly = typeof pl.getState_Polygon === 'function' ? pl.getState_Polygon() : pl.polygon;
    const arr = Array.isArray(poly) ? poly : (poly && typeof poly.getSource === 'function' ? poly.getSource() : []);
    for (let i = 0; i < arr.length; i++) {
      const it = arr[i];
      if (Array.isArray(it)) {
        for (let j = 0; j + 1 < it.length; j += 2) absorb(it[j], it[j + 1]);
      } else if (typeof it === 'number' && i + 1 < arr.length && typeof arr[i + 1] === 'number') {
        absorb(it, arr[i + 1]);
        i++;
      }
    }
  }
}

if (!Number.isFinite(minX) || !Number.isFinite(maxX)) {
  return { ok: false, error: 'Could not determine board outline bounds from Layer 11.' };
}

// 2. Compute inset pour rectangle with optional RF antenna keepout pullback
const ins = mmToMil(INSET_MM);
let x1 = minX + ins;
let y1 = minY + ins;
let x2 = maxX - ins;
let y2 = maxY - ins;

if (RF_KEEPOUT && Number(RF_KEEPOUT.depthMm) > 0) {
  const d = mmToMil(Number(RF_KEEPOUT.depthMm));
  const edge = String(RF_KEEPOUT.edge || '').toLowerCase();
  if (edge === 'top') y2 -= d;
  else if (edge === 'bottom') y1 += d;
  else if (edge === 'right') x2 -= d;
  else if (edge === 'left') x1 += d;
}

if (x2 <= x1 || y2 <= y1) {
  return { ok: false, error: 'Invalid pour bounds after inset/rfKeepout pullback.' };
}

// 3. Determine target layers & nets
const targets = [];
if (LAYERS >= 4) {
  if (eda.pcb_Layer?.setTheNumberOfCopperLayers) {
    await eda.pcb_Layer.setTheNumberOfCopperLayers(4);
  }
  if (eda.pcb_Layer?.modifyLayer) {
    await eda.pcb_Layer.modifyLayer(15, { name: IN1_NET, type: 'SIGNAL' });
    await eda.pcb_Layer.modifyLayer(16, { name: IN2_NET, type: 'SIGNAL' });
  }
  targets.push({ lid: 15, net: IN1_NET, name: `In1_${IN1_NET}` });
  targets.push({ lid: 16, net: IN2_NET, name: `In2_${IN2_NET}` });
}
if (OUTER_GND_POUR) {
  targets.push({ lid: 2, net: 'GND', name: 'Bottom_GND' });
  if (cfg.topGndPour !== false) {
    targets.push({ lid: 1, net: 'GND', name: 'Top_GND' });
  }
}

// 4. Delete stale pours on target layers for idempotency
const targetIds = new Set(targets.map((t) => t.lid));
const existing = (await eda.pcb_PrimitivePour.getAll()) || [];
const staleIds = [];
for (const p of existing) {
  const lid = Number(typeof p.getState_Layer === 'function' ? p.getState_Layer() : p.layer);
  if (targetIds.has(lid)) {
    const pid = typeof p.getState_PrimitiveId === 'function' ? p.getState_PrimitiveId() : p.primitiveId;
    if (pid) staleIds.push(pid);
  }
}
if (staleIds.length > 0) {
  await eda.pcb_PrimitivePour.delete(staleIds);
}

// 5. Create real solid copper pours using proven `'L'` polygon syntax & rebuild all copper regions
const rectPoly = eda.pcb_MathPolygon.createPolygon([x1, y1, 'L', x2, y1, x2, y2, x1, y2]);
const created = [];
for (const t of targets) {
  await eda.pcb_PrimitivePour.create(t.net, t.lid, rectPoly, t.name);
  created.push({ layer: t.lid, net: t.net, name: t.name });
}
if (typeof eda.pcb_PrimitivePour.rebuildAllCopperRegions === 'function') {
  await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
}

let ratlinesAfter = null;
try {
  if (eda.pcb_Drc?.getRatlines) {
    const r = (await eda.pcb_Drc.getRatlines()) || [];
    ratlinesAfter = Array.isArray(r) ? r.length : null;
  }
} catch (_) {}

if (eda.pcb_Document?.save) {
  await eda.pcb_Document.save();
}

return {
  ok: created.length === targets.length,
  layers: LAYERS,
  insetMm: INSET_MM,
  rfKeepoutApplied: Boolean(RF_KEEPOUT),
  removedStalePours: staleIds.length,
  createdPours: created,
  ratlinesAfter,
};
