/**
 * pcb_preroute_matrix.js - Deterministic R x C LED/keypad matrix pre-router for `lceda-pro invoke`.
 *
 * Pre-routes regular row/column matrices cleanly BEFORE running `pcb_autoroute_clean.js`
 * (`existingPrimitiveMode: KEEP`), eliminating autorouter spaghetti on 64–256-node arrays:
 *   1. Reads exact pad `(x, y)` via `getAllPinsByPrimitiveId` for all matching array components
 *   2. Groups pads by `rowPrefix` (e.g. `L_COM`) -> straight locked horizontal tracks on L1 (`layer=1`)
 *   3. Groups pads by `colPrefix` (e.g. `L_ROW`) -> short clearance-safe offset stub + `12/24mil`
 *      fanout via + straight locked vertical bus on L4 (`layer=2`)
 *   4. Locks every created track & via (`primitiveLock: true`) so subsequent autorouting never disturbs it
 *
 * Configure via `globalThis.__MATRIX_ROUTE__`:
 *   {
 *     rowPrefix: 'L_COM',
 *     colPrefix: 'L_ROW',
 *     trackWidthMil: 8,
 *     viaHoleMil: 12,
 *     viaDiaMil: 24,
 *     colStubOffsetYMil: 28,
 *     rowLayer: 1,
 *     colLayer: 2
 *   }
 */
const cfg = globalThis.__MATRIX_ROUTE__ || {};
const ROW_PREFIX = String(cfg.rowPrefix || 'L_COM');
const COL_PREFIX = String(cfg.colPrefix || 'L_ROW');
const TRACK_W = Number(cfg.trackWidthMil ?? 8);
const VIA_HOLE = Number(cfg.viaHoleMil ?? 12);
const VIA_DIA = Number(cfg.viaDiaMil ?? 24);
const STUB_DY = Number(cfg.colStubOffsetYMil ?? 28);
const ROW_LAYER = Number(cfg.rowLayer ?? 1);
const COL_LAYER = Number(cfg.colLayer ?? 2);

const rowPads = {}; // net -> [{ x, y }]
const colPads = {}; // net -> [{ x, y }]

const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
for (const c of comps) {
  const pid = typeof c.getState_PrimitiveId === 'function' ? c.getState_PrimitiveId() : c.primitiveId;
  if (!pid || typeof eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId !== 'function') continue;
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(pid)) || [];
  for (const p of pins) {
    const net = String(typeof p.getState_Net === 'function' ? p.getState_Net() : (p.net || '')).trim();
    if (!net) continue;
    const px = Number(typeof p.getState_X === 'function' ? p.getState_X() : (p.x || 0));
    const py = Number(typeof p.getState_Y === 'function' ? p.getState_Y() : (p.y || 0));
    if (net.startsWith(ROW_PREFIX)) {
      (rowPads[net] = rowPads[net] || []).push({ x: px, y: py });
    } else if (net.startsWith(COL_PREFIX)) {
      (colPads[net] = colPads[net] || []).push({ x: px, y: py });
    }
  }
}

let rowTracksCreated = 0;
let colTracksCreated = 0;
let viasCreated = 0;

// 1. Horizontal locked row buses on ROW_LAYER (default L1)
for (const [net, pts] of Object.entries(rowPads)) {
  if (pts.length < 2) continue;
  pts.sort((a, b) => a.x - b.x);
  for (let i = 0; i + 1 < pts.length; i++) {
    const a = pts[i];
    const b = pts[i + 1];
    await eda.pcb_PrimitiveLine.create(net, ROW_LAYER, a.x, a.y, b.x, b.y, TRACK_W, true);
    rowTracksCreated++;
  }
}

// 2. Column fanout stubs + 12/24mil vias + vertical locked column buses on COL_LAYER (default L4)
for (const [net, pts] of Object.entries(colPads)) {
  if (pts.length < 2) continue;
  pts.sort((a, b) => a.y - b.y);
  const viaPts = [];
  for (const p of pts) {
    const vx = p.x;
    const vy = Math.round((p.y + STUB_DY) * 100) / 100;
    await eda.pcb_PrimitiveLine.create(net, ROW_LAYER, p.x, p.y, vx, vy, TRACK_W, true);
    colTracksCreated++;
    if (eda.pcb_PrimitiveVia && typeof eda.pcb_PrimitiveVia.create === 'function') {
      await eda.pcb_PrimitiveVia.create(net, vx, vy, VIA_HOLE, VIA_DIA, undefined, undefined, undefined, undefined, true);
      viasCreated++;
    }
    viaPts.push({ x: vx, y: vy });
  }
  for (let i = 0; i + 1 < viaPts.length; i++) {
    const a = viaPts[i];
    const b = viaPts[i + 1];
    await eda.pcb_PrimitiveLine.create(net, COL_LAYER, a.x, a.y, b.x, b.y, TRACK_W, true);
    colTracksCreated++;
  }
}

if (eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
  await eda.pcb_Document.save();
}

return {
  ok: true,
  rowNetsRouted: Object.keys(rowPads).length,
  colNetsRouted: Object.keys(colPads).length,
  rowTracksCreated,
  colTracksCreated,
  viasCreated,
};
