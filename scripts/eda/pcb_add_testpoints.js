/**
 * pcb_add_testpoints.js - Automated DFT SMD test-point placer for `lceda-pro invoke`.
 *
 * When `dft_bringup_audit.py` flags critical nets (`3V3`, `5V`, `GND`, `NRST`, `SWDIO`,
 * `SWCLK`, `I2C1_SCL`, `I2C1_SDA`) without probeable access, this script scans existing
 * pads/vias on each requested net, finds a clearance-verified (`>= 1.8 mm`) spot on the
 * target probe side (default Bottom `layer=2`), places a `1.0 mm` SMD probe pad (`TP*`),
 * and connects it with a short `8 mil` trace stub.
 *
 * Configure via `globalThis.__TP_CFG__`:
 *   { nets: ['3V3', '5V', 'GND', 'NRST', 'SWDIO', 'SWCLK'], layer: 2, padDiaMm: 1.0, minClearMm: 1.8 }
 */
const cfg = globalThis.__TP_CFG__ || {};
const TARGET_NETS = Array.isArray(cfg.nets) ? cfg.nets.map((n) => String(n)) : ['3V3', '5V', 'GND', 'NRST'];
const LAYER = Number(cfg.layer ?? 2); // 2=Bottom for clean bench/pogo-pin probing
const PAD_DIA_MM = Number(cfg.padDiaMm ?? 1.0);
const MIN_CLEAR_MM = Number(cfg.minClearMm ?? 1.8);
const TRACK_W_MIL = Number(cfg.trackWidthMil ?? 8);
const MIL_PER_MM = 39.37007874;
const toMil = (mm) => Math.round(Number(mm) * MIL_PER_MM * 100) / 100;
const toMm = (mil) => Math.round((Number(mil || 0) / MIL_PER_MM) * 1000) / 1000;

// 1. Collect existing anchors by net and obstacles on target layer
const netAnchors = {}; // net -> [{ x, y }]
const obstacles = [];

const pads = (eda.pcb_PrimitivePad && typeof eda.pcb_PrimitivePad.getAll === 'function')
  ? ((await eda.pcb_PrimitivePad.getAll()) || [])
  : [];
for (const p of pads) {
  const x = Number(typeof p.getState_X === 'function' ? p.getState_X() : (p.x || 0));
  const y = Number(typeof p.getState_Y === 'function' ? p.getState_Y() : (p.y || 0));
  const lid = Number(typeof p.getState_Layer === 'function' ? p.getState_Layer() : (p.layer || 11));
  const net = String(typeof p.getState_Net === 'function' ? p.getState_Net() : (p.net || '')).trim();
  if (lid === LAYER || lid === 11 || lid === 12) {
    obstacles.push([x, y]);
    if (net) (netAnchors[net] = netAnchors[net] || []).push({ x, y });
  }
}

const vias = (eda.pcb_PrimitiveVia && typeof eda.pcb_PrimitiveVia.getAll === 'function')
  ? ((await eda.pcb_PrimitiveVia.getAll()) || [])
  : [];
for (const v of vias) {
  const x = Number(typeof v.getState_X === 'function' ? v.getState_X() : (v.x || 0));
  const y = Number(typeof v.getState_Y === 'function' ? v.getState_Y() : (v.y || 0));
  const net = String(typeof v.getState_Net === 'function' ? v.getState_Net() : (v.net || '')).trim();
  obstacles.push([x, y]);
  if (net) (netAnchors[net] = netAnchors[net] || []).push({ x, y });
}

const minClearMil = toMil(MIN_CLEAR_MM);
const padMil = toMil(PAD_DIA_MM);
const isClear = (x, y) => obstacles.every(([ox, oy]) => Math.hypot(x - ox, y - oy) >= minClearMil);

const placed = [];
const failed = [];
let tpIdx = 1;

for (const net of TARGET_NETS) {
  const anchors = netAnchors[net] || [];
  if (anchors.length === 0) {
    failed.push({ net, reason: 'No pad or via found on target layer for net' });
    continue;
  }

  let chosen = null;
  let anchor = null;
  for (const a of anchors) {
    for (const rMm of [2.0, 2.8, 3.6, 4.5]) {
      const rMil = toMil(rMm);
      for (let k = 0; k < 12; k++) {
        const ang = (2 * Math.PI * k) / 12;
        const cx = Math.round((a.x + rMil * Math.cos(ang)) * 100) / 100;
        const cy = Math.round((a.y + rMil * Math.sin(ang)) * 100) / 100;
        if (isClear(cx, cy)) {
          chosen = [cx, cy];
          anchor = a;
          break;
        }
      }
      if (chosen) break;
    }
    if (chosen) break;
  }

  if (!chosen || !anchor) {
    failed.push({ net, reason: `No collision-free test-point slot (>= ${MIN_CLEAR_MM}mm) near net anchors` });
    continue;
  }

  const tpName = `TP${tpIdx++}`;
  if (eda.pcb_PrimitivePad && typeof eda.pcb_PrimitivePad.create === 'function') {
    await eda.pcb_PrimitivePad.create(
      LAYER, tpName, chosen[0], chosen[1], 0, ['ELLIPSE', padMil, padMil], net,
      undefined, 0, undefined, undefined, undefined, true
    );
    await eda.pcb_PrimitiveLine.create(net, LAYER, anchor.x, anchor.y, chosen[0], chosen[1], TRACK_W_MIL, true);
    obstacles.push(chosen);
    placed.push({ name: tpName, net, x_mm: toMm(chosen[0]), y_mm: toMm(chosen[1]), layer: LAYER === 2 ? 'Bottom' : 'Top' });
  }
}

if (placed.length > 0 && eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
  await eda.pcb_Document.save();
}

return {
  ok: failed.length === 0,
  placedCount: placed.length,
  placed,
  failed,
};
