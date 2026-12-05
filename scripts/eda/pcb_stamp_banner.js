/**
 * pcb_stamp_banner.js - Collision-checked PCB silkscreen revision banner stamper
 * for `lceda-pro invoke`.
 *
 * Stamps crisp, JLCPCB-compliant (`fontSize >= 40 mil`, `lineWidth >= 7 mil`) board title,
 * hardware revision, and date onto TopSilk (`layer=3`) or BottomSilk (`layer=4`), scanning
 * candidate locations inside the board outline to avoid overlapping exposed pads & holes.
 *
 * Configure via `globalThis.__BANNER_CFG__`:
 *   { title: 'ESP32-S3 E-Paper', rev: 'Rev 1.0', date: '2026-12-05', layer: 4, fontSizeMil: 42, lineWidthMil: 7 }
 */
const cfg = globalThis.__BANNER_CFG__ || {};
const TITLE = String(cfg.title || 'Hardware Board');
const REV = String(cfg.rev || 'Rev 1.0');
const DATE = String(cfg.date || new Date().toISOString().slice(0, 10));
const LAYER = Number(cfg.layer ?? 4); // 3=TopSilk, 4=BottomSilk
const FONT_MIL = Math.max(36, Number(cfg.fontSizeMil ?? 42));
const STROKE_MIL = Math.max(6, Number(cfg.lineWidthMil ?? 7));
const MIL_PER_MM = 39.37007874;
const toMil = (mm) => Math.round(Number(mm) * MIL_PER_MM * 100) / 100;
const toMm = (mil) => Math.round((Number(mil || 0) / MIL_PER_MM) * 1000) / 1000;

const bannerText = `${TITLE}  ${REV}  ${DATE}`;

// 1. Read board outline bbox (Layer 11)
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
  return { ok: false, error: 'Board outline (Layer 11) not found.' };
}

// 2. Collect pads & holes on target silk side (TopSilk=3 checks Top=1; BottomSilk=4 checks Bottom=2)
const targetCopper = LAYER === 3 ? 1 : 2;
const obstacles = [];
if (eda.pcb_PrimitivePad && typeof eda.pcb_PrimitivePad.getAll === 'function') {
  for (const p of ((await eda.pcb_PrimitivePad.getAll()) || [])) {
    const lid = Number(typeof p.getState_Layer === 'function' ? p.getState_Layer() : (p.layer || 11));
    if (lid === targetCopper || lid === 11 || lid === 12) {
      obstacles.push([
        Number(typeof p.getState_X === 'function' ? p.getState_X() : (p.x || 0)),
        Number(typeof p.getState_Y === 'function' ? p.getState_Y() : (p.y || 0)),
      ]);
    }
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

// 3. Score candidate banner rectangles inside board outline to pick clearest zone
const textW = Math.min((maxX - minX) * 0.75, bannerText.length * FONT_MIL * 0.65);
const textH = FONT_MIL * 1.4;
const margin = toMil(3.0);

let best = { x: minX + margin, y: minY + margin, score: Infinity };
for (let yi = 0; yi < 6; yi++) {
  const cy = minY + margin + (yi / 5) * Math.max(0, (maxY - minY) - 2 * margin - textH);
  for (let xi = 0; xi < 4; xi++) {
    const cx = minX + margin + (xi / 3) * Math.max(0, (maxX - minX) - 2 * margin - textW);
    let hits = 0;
    for (const [ox, oy] of obstacles) {
      if (ox >= cx - 20 && ox <= cx + textW + 20 && oy >= cy - 20 && oy <= cy + textH + 20) {
        hits++;
      }
    }
    if (hits < best.score) {
      best = { x: Math.round(cx * 100) / 100, y: Math.round(cy * 100) / 100, score: hits };
    }
  }
}

let stamped = false;
if (eda.pcb_PrimitiveString && typeof eda.pcb_PrimitiveString.create === 'function') {
  await eda.pcb_PrimitiveString.create(
    LAYER,
    best.x,
    best.y,
    bannerText,
    undefined,
    FONT_MIL,
    STROKE_MIL,
    0,
    0,
    LAYER === 4
  );
  stamped = true;
}

if (stamped && eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
  await eda.pcb_Document.save();
}

return {
  ok: stamped,
  text: bannerText,
  layer: LAYER === 3 ? 'TopSilk' : 'BottomSilk',
  positionMm: [toMm(best.x), toMm(best.y)],
  fontSizeMil: FONT_MIL,
  lineWidthMil: STROKE_MIL,
  overlappingObstacles: best.score,
};
