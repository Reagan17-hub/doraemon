/**
 * pcb_silk_and_orient.js - Edge-connector orientation & JLCPCB silkscreen DFM verifier
 * for `lceda-pro invoke`.
 *
 * Catches two classic real-world PCB manufacturing mistakes before Gerber export:
 *   1. Edge-Connector Orientation Check: For every `J*` connector placed within `6 mm` of any
 *      board outline edge, inspects its actual pads via `getAllPinsByPrimitiveId()` and verifies
 *      whether the SMD signal pads sit INWARD of the connector center (meaning the mating mouth
 *      faces OUTWARD toward the board edge — catching backwards USB-C/JST plugs immediately!).
 *   2. Silkscreen DFM Hygiene: Audits all silkscreen text (`TopSilk` = 3, `BottomSilk` = 4) for
 *      JLCPCB minimum printable stroke width (`>= 6 mil` / `0.15 mm`), minimum height (`>= 32 mil` /
 *      `0.8 mm`), and out-of-board clipping; optionally auto-normalizes undersized silkscreen when
 *      `globalThis.__SILK_CFG__ = { autoFix: true }`.
 *
 * Usage:
 *   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/pcb_silk_and_orient.js --save-value pcb_silk_orient.json
 */
const cfg = globalThis.__SILK_CFG__ || {};
const EDGE_BAND_MM = Number(cfg.edgeBandMm ?? 6.5);
const MIN_SILK_STROKE_MIL = Number(cfg.minSilkStrokeMil ?? 5.9);
const MIN_SILK_HEIGHT_MIL = Number(cfg.minSilkHeightMil ?? 31.5);
const AUTO_FIX = Boolean(cfg.autoFix || false);
const MIL_PER_MM = 39.37007874;
const toMm = (mil) => Math.round((Number(mil || 0) / MIL_PER_MM) * 1000) / 1000;

// 1. Determine board bounding box from Layer 11 (BOARD_OUTLINE)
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
const hasOutline = Number.isFinite(minX);
const cxBoard = hasOutline ? (minX + maxX) / 2 : 0;
const cyBoard = hasOutline ? (minY + maxY) / 2 : 0;

// 2. Edge-Connector Orientation Check (SMD signal pads should face INWARD from nearest edge)
const edgeChecks = [];
const orientationWarnings = [];
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
for (const c of comps) {
  const des = String(typeof c.getState_Designator === 'function' ? c.getState_Designator() : (c.designator || '')).trim();
  if (!/^J\d+/i.test(des) || !hasOutline) continue;
  const cx = Number(typeof c.getState_X === 'function' ? c.getState_X() : c.x);
  const cy = Number(typeof c.getState_Y === 'function' ? c.getState_Y() : c.y);
  const pid = typeof c.getState_PrimitiveId === 'function' ? c.getState_PrimitiveId() : c.primitiveId;

  const dists = {
    left: toMm(cx - minX),
    right: toMm(maxX - cx),
    bottom: toMm(cy - minY),
    top: toMm(maxY - cy),
  };
  const nearest = Object.entries(dists).sort((a, b) => a[1] - b[1])[0];
  if (nearest[1] > EDGE_BAND_MM) continue;

  let pins = [];
  if (typeof eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId === 'function' && pid) {
    pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(pid)) || [];
  }
  const smdPins = pins.filter((p) => {
    const hole = Number(typeof p.getState_HoleDiameter === 'function' ? p.getState_HoleDiameter() : (p.holeDiameter || 0));
    return hole === 0;
  });
  const sample = smdPins.length > 0 ? smdPins : pins;
  if (sample.length === 0) continue;

  const avgX = sample.reduce((s, p) => s + Number(typeof p.getState_X === 'function' ? p.getState_X() : (p.x || cx)), 0) / sample.length;
  const avgY = sample.reduce((s, p) => s + Number(typeof p.getState_Y === 'function' ? p.getState_Y() : (p.y || cy)), 0) / sample.length;

  const edge = nearest[0];
  let padsFaceInward = true;
  if (edge === 'top') padsFaceInward = avgY <= cy;
  else if (edge === 'bottom') padsFaceInward = avgY >= cy;
  else if (edge === 'left') padsFaceInward = avgX >= cx;
  else if (edge === 'right') padsFaceInward = avgX <= cx;

  const rec = {
    designator: des,
    nearestEdge: edge,
    edgeDistMm: nearest[1],
    centerMm: [toMm(cx), toMm(cy)],
    avgSmdPadMm: [toMm(avgX), toMm(avgY)],
    padsFaceInward,
  };
  edgeChecks.push(rec);
  if (!padsFaceInward) {
    orientationWarnings.push(
      `Connector ${des} near ${edge} edge (${nearest[1]}mm) has SMD pads facing OUTWARD — possible 180deg reversed connector!`
    );
  }
}

// 3. Silkscreen DFM stroke-width, height & board-bounds check
const silkIssues = [];
let silkChecked = 0;
let silkFixed = 0;
if (eda.pcb_PrimitiveString && typeof eda.pcb_PrimitiveString.getAll === 'function') {
  const strings = (await eda.pcb_PrimitiveString.getAll()) || [];
  for (const st of strings) {
    const lid = Number(typeof st.getState_Layer === 'function' ? st.getState_Layer() : st.layer);
    if (lid !== 3 && lid !== 4) continue; // TopSilk=3, BottomSilk=4
    silkChecked++;
    const pid = typeof st.getState_PrimitiveId === 'function' ? st.getState_PrimitiveId() : st.primitiveId;
    const stroke = Number(typeof st.getState_LineWidth === 'function' ? st.getState_LineWidth() : (st.lineWidth || 0));
    const height = Number(typeof st.getState_FontSize === 'function' ? st.getState_FontSize() : (st.fontSize || 0));
    const sx = Number(typeof st.getState_X === 'function' ? st.getState_X() : (st.x || 0));
    const sy = Number(typeof st.getState_Y === 'function' ? st.getState_Y() : (st.y || 0));
    const text = String(typeof st.getState_Text === 'function' ? st.getState_Text() : (st.text || ''));

    const tooThin = stroke > 0 && stroke < MIN_SILK_STROKE_MIL;
    const tooSmall = height > 0 && height < MIN_SILK_HEIGHT_MIL;
    const outside = hasOutline && (sx < minX || sx > maxX || sy < minY || sy > maxY);

    if (tooThin || tooSmall) {
      if (AUTO_FIX && typeof eda.pcb_PrimitiveString.modify === 'function' && pid) {
        await eda.pcb_PrimitiveString.modify(pid, {
          ...(tooThin ? { lineWidth: 6 } : {}),
          ...(tooSmall ? { fontSize: 32 } : {}),
        });
        silkFixed++;
      } else {
        silkIssues.push(`Silk '${text}' (L${lid}): stroke=${stroke.toFixed(1)}mil, height=${height.toFixed(1)}mil (< JLC min 6/32mil)`);
      }
    }
    if (outside) {
      silkIssues.push(`Silk '${text}' (L${lid}) at (${toMm(sx)}, ${toMm(sy)})mm lies outside board outline`);
    }
  }
}

if (silkFixed > 0 && eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
  await eda.pcb_Document.save();
}

return {
  ok: orientationWarnings.length === 0 && silkIssues.length === 0,
  boardCenterMm: hasOutline ? [toMm(cxBoard), toMm(cyBoard)] : null,
  edgeConnectorChecks: edgeChecks,
  orientationWarnings,
  silkChecked,
  silkFixed,
  silkIssues,
};
