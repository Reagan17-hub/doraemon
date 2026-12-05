/**
 * pcb_4layer_finalize.js - Idempotent 4-layer stackup restore, inner plane pour builder,
 * and post-route hygiene verifier for `lceda-pro invoke`.
 *
 * Run immediately after 2-layer `ULTRA_FAST` (`KEEP`) autorouting completes:
 *   1. Restores 4 copper layers (`L1 Signal / In1 / In2 / L4 Signal`).
 *   2. Configures `In1` (layer 15) and `In2` (layer 16) layer names.
 *   3. Replaces any stale inner-layer pours with clean inset solid copper pours (default 0.5mm inset).
 *   4. Calls `rebuildAllCopperRegions()`.
 *   5. Audits illegal signal tracks on layers 15/16, remaining ratlines, and detailed PCB DRC.
 *
 * Optional config (prepend before running):
 *   globalThis.__L4_CFG__ = { in1Net: 'GND', in2Net: '5V', insetMm: 0.5, widthMm: 96.5, heightMm: 49.5, originXMm: 0, originYMm: 0 };
 */
const cfg = globalThis.__L4_CFG__ || {};
const IN1_NET = cfg.in1Net || 'GND';
const IN2_NET = cfg.in2Net || '5V';
const INSET_MM = Number(cfg.insetMm ?? 0.5);
const MIL_PER_MM = 39.37007874;
const mmToMil = (v) => Math.round(v * MIL_PER_MM * 100) / 100;

// 1. Determine board bounding box (from config or layer-11 BoardOutLine)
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
  return { ok: false, error: 'Could not determine board outline bounds (pass globalThis.__L4_CFG__ or draw layer-11 outline first)' };
}

// 2. Restore 4 copper layers and label inner planes
await eda.pcb_Layer.setTheNumberOfCopperLayers(4);
await eda.pcb_Layer.modifyLayer(15, { name: IN1_NET, type: 'SIGNAL' });
await eda.pcb_Layer.modifyLayer(16, { name: IN2_NET, type: 'SIGNAL' });

// 3. Remove stale pours on layers 15/16 for idempotency
const existingPours = (await eda.pcb_PrimitivePour.getAll()) || [];
const staleIds = [];
for (const p of existingPours) {
  const lid = Number(typeof p.getState_Layer === 'function' ? p.getState_Layer() : p.layer);
  if (lid === 15 || lid === 16) {
    staleIds.push(typeof p.getState_PrimitiveId === 'function' ? p.getState_PrimitiveId() : p.primitiveId);
  }
}
if (staleIds.length > 0) {
  await eda.pcb_PrimitivePour.delete(staleIds);
}

// 4. Create full inset solid pours on In1 (15) and In2 (16)
const insetMil = mmToMil(INSET_MM);
const x1 = minX + insetMil;
const y1 = minY + insetMil;
const x2 = maxX - insetMil;
const y2 = maxY - insetMil;
const rectPoly = eda.pcb_MathPolygon.createPolygon([x1, y1, 'L', x2, y1, x2, y2, x1, y2]);

await eda.pcb_PrimitivePour.create(IN1_NET, 15, rectPoly, `In1_${IN1_NET}`);
await eda.pcb_PrimitivePour.create(IN2_NET, 16, rectPoly, `In2_${IN2_NET}`);
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();

// 5. Audit tracks by layer, remaining ratlines, and DRC
const allLines = (await eda.pcb_PrimitiveLine.getAll()) || [];
const tracksByLayer = {};
for (const ln of allLines) {
  const lid = Number(typeof ln.getState_Layer === 'function' ? ln.getState_Layer() : ln.layer);
  if (lid === 1 || lid === 2 || lid === 15 || lid === 16) {
    tracksByLayer[lid] = (tracksByLayer[lid] || 0) + 1;
  }
}
const illegalInnerTracks = (tracksByLayer[15] || 0) + (tracksByLayer[16] || 0);

let ratlinesCount = null;
try {
  if (eda.pcb_Drc && typeof eda.pcb_Drc.getRatlines === 'function') {
    const r = await eda.pcb_Drc.getRatlines();
    ratlinesCount = Array.isArray(r) ? r.length : null;
  }
} catch (_) {
  ratlinesCount = null;
}

const drcOk = await eda.pcb_Drc.check(true, false, false);
const drcDetailed = await eda.pcb_Drc.checkDetailed();

return {
  ok: illegalInnerTracks === 0 && Boolean(drcOk) && (drcDetailed?.totalCount ?? 0) === 0,
  in1Net: IN1_NET,
  in2Net: IN2_NET,
  insetMm: INSET_MM,
  tracksByLayer,
  illegalInnerTracks,
  ratlinesCount,
  drc: {
    passed: Boolean(drcOk),
    totalCount: drcDetailed?.totalCount ?? null,
    errorCount: drcDetailed?.errorCount ?? null,
    warningCount: drcDetailed?.warningCount ?? null,
  },
};
