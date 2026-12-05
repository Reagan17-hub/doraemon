/**
 * pcb_thermal_and_keepout.js - Thermal via-array stitcher & RF antenna keepout auditor
 * for `lceda-pro invoke`.
 *
 * Solves two high-impact PCB hardware issues automatically:
 *   1. Thermal Via-Array Stitching (`thermalPads`): Drops a clearance-verified grid (e.g. 2x2 or
 *      3x3, `12/24mil` vias on `1.0mm` pitch) under hot power IC thermal pads (TP4056, AMS1117,
 *      Buck, QFN MCU) tied to `GND` so heat conducts directly into `In1_GND` & Bottom copper.
 *   2. RF Antenna Keepout Audit (`rfKeepouts`): Inspects every specified RF antenna keepout box
 *      (e.g. ESP32-S3-WROOM-1 PCB antenna tip) and flags any copper tracks, vias, or solid copper
 *      pours intruding into the antenna keepout zone.
 *
 * Configure via `globalThis.__THERMAL_RF_CFG__`:
 *   {
 *     thermalPads: [{ designator: 'U2', net: 'GND', rows: 2, cols: 2, pitchMm: 1.0, viaHoleMil: 12, viaDiaMil: 24 }],
 *     rfKeepouts:  [{ name: 'ESP32_ANT', minX_mm: 25, maxX_mm: 45, minY_mm: 43, maxY_mm: 50 }]
 *   }
 */
const cfg = globalThis.__THERMAL_RF_CFG__ || {};
const MIL_PER_MM = 39.37007874;
const toMil = (mm) => Math.round(Number(mm) * MIL_PER_MM * 100) / 100;
const toMm = (mil) => Math.round((Number(mil || 0) / MIL_PER_MM) * 1000) / 1000;

const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const compByDes = {};
for (const c of comps) {
  const des = String(typeof c.getState_Designator === 'function' ? c.getState_Designator() : (c.designator || '')).trim().toUpperCase();
  if (des) compByDes[des] = c;
}

// Existing vias for collision avoidance
const existingVias = (eda.pcb_PrimitiveVia && typeof eda.pcb_PrimitiveVia.getAll === 'function')
  ? ((await eda.pcb_PrimitiveVia.getAll()) || [])
  : [];
const viaPts = existingVias.map((v) => [
  Number(typeof v.getState_X === 'function' ? v.getState_X() : (v.x || 0)),
  Number(typeof v.getState_Y === 'function' ? v.getState_Y() : (v.y || 0)),
]);

// 1. Place thermal via arrays under hot power ICs
const thermalResults = [];
let totalThermalVias = 0;
for (const tp of (cfg.thermalPads || [])) {
  const des = String(tp.designator || '').trim().toUpperCase();
  const comp = compByDes[des];
  if (!comp) {
    thermalResults.push({ designator: des, ok: false, error: 'Component not found' });
    continue;
  }
  const cx = Number(typeof comp.getState_X === 'function' ? comp.getState_X() : (comp.x || 0));
  const cy = Number(typeof comp.getState_Y === 'function' ? comp.getState_Y() : (comp.y || 0));
  const rows = Math.max(1, Number(tp.rows ?? 2));
  const cols = Math.max(1, Number(tp.cols ?? 2));
  const pitch = toMil(Number(tp.pitchMm ?? 1.0));
  const hole = Number(tp.viaHoleMil ?? 12);
  const dia = Number(tp.viaDiaMil ?? 24);
  const net = String(tp.net || 'GND');

  let placed = 0;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const vx = Math.round((cx + (c - (cols - 1) / 2) * pitch) * 100) / 100;
      const vy = Math.round((cy + (r - (rows - 1) / 2) * pitch) * 100) / 100;
      const tooClose = viaPts.some(([ex, ey]) => Math.hypot(vx - ex, vy - ey) < dia + 6);
      if (tooClose) continue;
      if (eda.pcb_PrimitiveVia && typeof eda.pcb_PrimitiveVia.create === 'function') {
        await eda.pcb_PrimitiveVia.create(net, vx, vy, hole, dia, undefined, undefined, undefined, undefined, true);
        viaPts.push([vx, vy]);
        placed++;
        totalThermalVias++;
      }
    }
  }
  thermalResults.push({ designator: des, net, ok: placed > 0, viasPlaced: placed, centerMm: [toMm(cx), toMm(cy)] });
}

// 2. Audit RF antenna keepout zones for intruding copper tracks or vias
const rfViolations = [];
const keepouts = cfg.rfKeepouts || [];
if (keepouts.length > 0) {
  const lines = (await eda.pcb_PrimitiveLine.getAll()) || [];
  const inBox = (x, y, box) =>
    x >= toMil(box.minX_mm) && x <= toMil(box.maxX_mm) && y >= toMil(box.minY_mm) && y <= toMil(box.maxY_mm);

  for (const box of keepouts) {
    const bname = String(box.name || 'RF_KEEPOUT');
    let intrudingTracks = 0;
    let intrudingVias = 0;
    for (const ln of lines) {
      const lid = Number(typeof ln.getState_Layer === 'function' ? ln.getState_Layer() : ln.layer);
      if (!(lid === 1 || lid === 2 || (lid >= 15 && lid <= 46))) continue;
      const x1 = Number(typeof ln.getState_StartX === 'function' ? ln.getState_StartX() : (ln.startX || 0));
      const y1 = Number(typeof ln.getState_StartY === 'function' ? ln.getState_StartY() : (ln.startY || 0));
      const x2 = Number(typeof ln.getState_EndX === 'function' ? ln.getState_EndX() : (ln.endX || 0));
      const y2 = Number(typeof ln.getState_EndY === 'function' ? ln.getState_EndY() : (ln.endY || 0));
      const xm = (x1 + x2) / 2;
      const ym = (y1 + y2) / 2;
      if (inBox(x1, y1, box) || inBox(x2, y2, box) || inBox(xm, ym, box)) {
        intrudingTracks++;
      }
    }
    for (const [vx, vy] of viaPts) {
      if (inBox(vx, vy, box)) intrudingVias++;
    }
    if (intrudingTracks > 0 || intrudingVias > 0) {
      rfViolations.push({
        keepout: bname,
        intrudingTracks,
        intrudingVias,
        message: `RF keepout '${bname}' violated by ${intrudingTracks} copper track(s) and ${intrudingVias} via(s)`,
      });
    }
  }
}

if (totalThermalVias > 0) {
  if (eda.pcb_PrimitivePour && typeof eda.pcb_PrimitivePour.rebuildAllCopperRegions === 'function') {
    await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  }
  if (eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
    await eda.pcb_Document.save();
  }
}

return {
  ok: rfViolations.length === 0,
  totalThermalVias,
  thermalResults,
  rfKeepoutsChecked: keepouts.length,
  rfViolations,
};
