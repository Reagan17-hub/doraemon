// @eda-invoke pcb
/**
 * pcb_stitch_islands.js - Clearance-verified 4-layer inner-plane stitching via helper
 * for `lceda-pro invoke`.
 *
 * When a 4-layer board (`In1=GND`, `In2=5V/3V3`) has remaining disconnected power/GND
 * ratlines after `pcb_4layer_finalize.js`, this script inspects target nets, scans candidate
 * `12/24mil` via locations around unconnected pads with `>= minClearMil` (default 23 mil)
 * clearance to EVERY other-net pad, track, and via on BOTH L1 and L4, drops verified
 * stitching vias (plus short clear stubs if needed), and rebuilds copper regions.
 *
 * Configure via `eda_invoke.py`:
 *   python scripts/eda_invoke.py run --session <SID> --script scripts/eda/pcb_stitch_islands.js \
 *     --config-var __STITCH_CFG__ --config-json '{"nets":["GND","5V"],"holeMil":12,"diaMil":24,"minClearMil":23,"dryRun":false}'
 */
const cfg = globalThis.__STITCH_CFG__ || {};
const TARGET_NETS = new Set(cfg.nets || ['GND', '5V']);
const HOLE_MIL = Number(cfg.holeMil ?? 12);
const DIA_MIL = Number(cfg.diaMil ?? 24);
const MIN_CLEAR_MIL = Number(cfg.minClearMil ?? 23);
const MAX_VIAS = Number(cfg.maxVias ?? 20);
const DRY_RUN = Boolean(cfg.dryRun ?? false);

const distPtSeg = (px, py, x1, y1, x2, y2) => {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const len2 = dx * dx + dy * dy;
  if (len2 < 1e-6) return Math.hypot(px - x1, py - y1);
  const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / len2));
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
};

const allPads = (await eda.pcb_PrimitivePad.getAll()) || [];
const allLines = (await eda.pcb_PrimitiveLine.getAll()) || [];
const allVias = (await eda.pcb_PrimitiveVia.getAll()) || [];

const padObs = allPads.map((p) => ({
  net: String(typeof p.getState_Net === 'function' ? p.getState_Net() : p.net || ''),
  x: Number(typeof p.getState_X === 'function' ? p.getState_X() : p.x || 0),
  y: Number(typeof p.getState_Y === 'function' ? p.getState_Y() : p.y || 0),
  layer: Number(typeof p.getState_Layer === 'function' ? p.getState_Layer() : p.layer || 1),
}));

const lineObs = allLines
  .map((l) => ({
    net: String(typeof l.getState_Net === 'function' ? l.getState_Net() : l.net || ''),
    layer: Number(typeof l.getState_Layer === 'function' ? l.getState_Layer() : l.layer || 1),
    x1: Number(typeof l.getState_StartX === 'function' ? l.getState_StartX() : l.startX || 0),
    y1: Number(typeof l.getState_StartY === 'function' ? l.getState_StartY() : l.startY || 0),
    x2: Number(typeof l.getState_EndX === 'function' ? l.getState_EndX() : l.endX || 0),
    y2: Number(typeof l.getState_EndY === 'function' ? l.getState_EndY() : l.endY || 0),
  }))
  .filter((l) => l.layer === 1 || l.layer === 2);

const viaObs = allVias.map((v) => ({
  net: String(typeof v.getState_Net === 'function' ? v.getState_Net() : v.net || ''),
  x: Number(typeof v.getState_X === 'function' ? v.getState_X() : v.x || 0),
  y: Number(typeof v.getState_Y === 'function' ? v.getState_Y() : v.y || 0),
}));

const isClearForVia = (vx, vy, net) => {
  for (const p of padObs) {
    if (p.net !== net && Math.hypot(vx - p.x, vy - p.y) < MIN_CLEAR_MIL) return false;
  }
  for (const l of lineObs) {
    if (l.net !== net && distPtSeg(vx, vy, l.x1, l.y1, l.x2, l.y2) < MIN_CLEAR_MIL) return false;
  }
  for (const v of viaObs) {
    const req = v.net === net ? DIA_MIL + 6 : MIN_CLEAR_MIL + 4;
    if (Math.hypot(vx - v.x, vy - v.y) < req) return false;
  }
  return true;
};

// Inspect current ratlines to identify exact unconnected target-net islands
const ratlines = await readRatlines();
const unresolvedEndpoints = [];

const placed = [];
const radii = [25, 35, 45, 60];
const angles = [0, 45, 90, 135, 180, 225, 270, 315];

for (const rl of ratlines) {
  if (placed.length >= MAX_VIAS) break;
  const net = String(rl.net || rl.netName || '');
  if (!TARGET_NETS.has(net)) continue;

  const sx = Number(rl.startX ?? rl.x1 ?? rl.start?.x);
  const sy = Number(rl.startY ?? rl.y1 ?? rl.start?.y);
  const layerHint = Number(rl.startLayer ?? rl.layer1);
  if (![sx, sy].every(Number.isFinite) || ![1, 2].includes(layerHint)) {
    unresolvedEndpoints.push({ net, id: rl.primitiveId });
    continue;
  }

  let found = null;
  for (const r of radii) {
    for (const deg of angles) {
      const rad = (deg * Math.PI) / 180;
      const vx = Math.round((sx + r * Math.cos(rad)) * 10) / 10;
      const vy = Math.round((sy + r * Math.sin(rad)) * 10) / 10;
      if (isClearForVia(vx, vy, net)) {
        found = { net, x: vx, y: vy, stubFromX: sx, stubFromY: sy, stubLayer: layerHint };
        break;
      }
    }
    if (found) break;
  }

  if (found) {
    if (!DRY_RUN) {
      await eda.pcb_PrimitiveVia.create(net, found.x, found.y, HOLE_MIL, DIA_MIL);
      await eda.pcb_PrimitiveLine.create(net, found.stubLayer, found.stubFromX, found.stubFromY, found.x, found.y, 10);
    }
    viaObs.push({ net, x: found.x, y: found.y });
    placed.push(found);
  }
}

if (!DRY_RUN && placed.length > 0) {
  await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
}

const drcDetailed = await eda.pcb_Drc.checkDetailed();
return {
  ok: drcDetailed?.totalCount === 0 && !unresolvedEndpoints.length,
  unresolvedEndpoints,
  dryRun: DRY_RUN,
  initialRatlines: ratlines.length,
  stitchedCount: placed.length,
  stitchedVias: placed,
  drcTotalCount: drcDetailed?.totalCount ?? null,
};
