/**
 * pcb_autoroute_clean.js - Turnkey 2L/4L `ULTRA_FAST` autorouting orchestrator for `lceda-pro invoke`.
 *
 * Implements the proven EasyEDA Pro v4.1.x 4-layer `ULTRA_FAST` layer-swap workaround automatically:
 *   1. For 4-layer boards (`targetLayers === 4`): temporarily clears inner pours/tracks on layers
 *      15 & 16 and switches to 2 copper layers so `ULTRA_FAST` routes strictly on L1 (H) & L4 (V)
 *      without mis-mapping Bottom tracks onto layer 16
 *   2. Launches `startAutoRouting` with `optimization: ULTRA_FAST` and `existingPrimitiveMode: KEEP`
 *      (preserving locked pre-routed arrays and locked Mode B ECO tracks)
 *   3. Polls `getAutoJobStatus(jobId)` until completion or timeout
 *   4. Immediately restores `targetLayers` (4L), names `In1` (`GND`) & `In2` (`5V`/`3V3`), pours solid
 *      inset copper regions, rebuilds copper, and reports ratlines & DRC status
 *
 * Configure via `globalThis.__ROUTE_CFG__`:
 *   { targetLayers: 4, in1Net: 'GND', in2Net: '5V', insetMm: 0.5, keepExisting: true, timeoutMs: 180000 }
 */
const cfg = globalThis.__ROUTE_CFG__ || {};
const TARGET_LAYERS = Number(cfg.targetLayers ?? 4);
const IN1_NET = String(cfg.in1Net ?? 'GND');
const IN2_NET = String(cfg.in2Net ?? '5V');
const INSET_MM = Number(cfg.insetMm ?? 0.5);
const KEEP_EXISTING = cfg.keepExisting !== false;
const TIMEOUT_MS = Number(cfg.timeoutMs ?? 180000);
const POLL_MS = Number(cfg.pollMs ?? 2000);
const MIL_PER_MM = 39.37007874;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Step 1: If targeting 4 layers, clear inner pours/tracks & temporarily drop to 2 copper layers
let clearedInnerPours = 0;
let clearedInnerTracks = 0;
if (TARGET_LAYERS >= 4) {
  const pours = (await eda.pcb_PrimitivePour.getAll()) || [];
  const innerPourIds = pours
    .filter((p) => {
      const lid = Number(typeof p.getState_Layer === 'function' ? p.getState_Layer() : p.layer);
      return lid >= 15 && lid <= 46;
    })
    .map((p) => (typeof p.getState_PrimitiveId === 'function' ? p.getState_PrimitiveId() : p.primitiveId))
    .filter(Boolean);
  if (innerPourIds.length > 0) {
    await eda.pcb_PrimitivePour.delete(innerPourIds);
    clearedInnerPours = innerPourIds.length;
  }

  const lines = (await eda.pcb_PrimitiveLine.getAll()) || [];
  const innerLineIds = lines
    .filter((l) => {
      const lid = Number(typeof l.getState_Layer === 'function' ? l.getState_Layer() : l.layer);
      return lid >= 15 && lid <= 46;
    })
    .map((l) => (typeof l.getState_PrimitiveId === 'function' ? l.getState_PrimitiveId() : l.primitiveId))
    .filter(Boolean);
  if (innerLineIds.length > 0) {
    await eda.pcb_PrimitiveLine.delete(innerLineIds);
    clearedInnerTracks = innerLineIds.length;
  }

  if (eda.pcb_Layer && typeof eda.pcb_Layer.setTheNumberOfCopperLayers === 'function') {
    await eda.pcb_Layer.setTheNumberOfCopperLayers(2);
  }
}

// Step 2: Launch ULTRA_FAST autorouter strictly on L1 (H) & L4 (V)
const router = eda.pcb_AutoRouting || eda.pcb_Document;
if (!router || typeof router.startAutoRouting !== 'function') {
  return { ok: false, error: 'pcb_AutoRouting.startAutoRouting API not available in active client.' };
}

const routeOpts = {
  layers: [
    { id: 1, dir: 'H' },
    { id: 2, dir: 'V' },
  ],
  optimization: 'ULTRA_FAST',
  existingPrimitiveMode: KEEP_EXISTING ? 'KEEP' : 'OVERWRITE',
};
const startRes = await router.startAutoRouting(routeOpts);
const jobId = startRes?.jobId || startRes?.id || startRes;

// Step 3: Poll until completed
let finalState = 'unknown';
const t0 = Date.now();
while (jobId && typeof router.getAutoJobStatus === 'function' && Date.now() - t0 < TIMEOUT_MS) {
  await sleep(POLL_MS);
  const st = await router.getAutoJobStatus(jobId);
  finalState = String(st?.state || st?.status || '').toLowerCase();
  if (finalState === 'completed' || finalState === 'done' || finalState === 'failed' || finalState === 'error') {
    break;
  }
}

// Step 4: Restore 4L inner planes OR pour real 2L Top/Bottom GND copper planes
let innerPoursCreated = 0;
let outerPoursCreated = 0;
const getOutlineBbox = async () => {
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
  return Number.isFinite(minX) ? { minX, maxX, minY, maxY } : null;
};

const bbox = await getOutlineBbox();
if (TARGET_LAYERS >= 4 && eda.pcb_Layer) {
  await eda.pcb_Layer.setTheNumberOfCopperLayers(4);
  if (typeof eda.pcb_Layer.modifyLayer === 'function') {
    await eda.pcb_Layer.modifyLayer(15, { name: IN1_NET, type: 'SIGNAL' });
    await eda.pcb_Layer.modifyLayer(16, { name: IN2_NET, type: 'SIGNAL' });
  }
  if (bbox && eda.pcb_MathPolygon && eda.pcb_PrimitivePour) {
    const ins = INSET_MM * MIL_PER_MM;
    const rectPts = [
      bbox.minX + ins, bbox.minY + ins, 'L',
      bbox.maxX - ins, bbox.minY + ins,
      bbox.maxX - ins, bbox.maxY - ins,
      bbox.minX + ins, bbox.maxY - ins,
    ];
    for (const [lid, netName, pourName] of [[15, IN1_NET, `In1_${IN1_NET}`], [16, IN2_NET, `In2_${IN2_NET}`]]) {
      const poly = eda.pcb_MathPolygon.createPolygon(rectPts);
      await eda.pcb_PrimitivePour.create(netName, lid, poly, pourName);
      innerPoursCreated++;
    }
    if (typeof eda.pcb_PrimitivePour.rebuildAllCopperRegions === 'function') {
      await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
    }
  }
} else if (TARGET_LAYERS === 2 && cfg.pour2LGnd !== false && bbox && eda.pcb_MathPolygon && eda.pcb_PrimitivePour) {
  const ins = Math.min(INSET_MM, 0.35) * MIL_PER_MM;
  const rectPts = [
    bbox.minX + ins, bbox.minY + ins, 'L',
    bbox.maxX - ins, bbox.minY + ins,
    bbox.maxX - ins, bbox.maxY - ins,
    bbox.minX + ins, bbox.maxY - ins,
  ];
  for (const [lid, pourName] of [[2, 'Bottom_GND'], [1, 'Top_GND']]) {
    const poly = eda.pcb_MathPolygon.createPolygon(rectPts);
    await eda.pcb_PrimitivePour.create('GND', lid, poly, pourName);
    outerPoursCreated++;
  }
  if (typeof eda.pcb_PrimitivePour.rebuildAllCopperRegions === 'function') {
    await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  }
}

let ratlines = null;
try {
  if (eda.pcb_Drc && typeof eda.pcb_Drc.getRatlines === 'function') {
    const r = (await eda.pcb_Drc.getRatlines()) || [];
    ratlines = Array.isArray(r) ? r.length : null;
  }
} catch (_) {}

const drcDet = (eda.pcb_Drc && typeof eda.pcb_Drc.checkDetailed === 'function')
  ? await eda.pcb_Drc.checkDetailed()
  : null;

if (eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
  await eda.pcb_Document.save();
}

return {
  ok: finalState !== 'failed' && finalState !== 'error',
  targetLayers: TARGET_LAYERS,
  jobId,
  finalState,
  elapsedSec: Math.round((Date.now() - t0) / 100) / 10,
  clearedInnerPours,
  clearedInnerTracks,
  innerPoursCreated,
  outerPoursCreated,
  ratlinesRemaining: ratlines,
  drcTotalCount: drcDet?.totalCount ?? null,
};
