/** Build inset copper pours for 2L, 4L and 6L boards via __POUR_CFG__. */
const cfg = globalThis.__POUR_CFG__ || {};
const LAYERS = Number(cfg.layers ?? 4);
const IN1_NET = String(cfg.in1Net ?? 'GND');
const IN2_NET = String(cfg.in2Net ?? '5V');
const OUTER_GND_POUR = cfg.outerGndPour !== undefined ? Boolean(cfg.outerGndPour) : (LAYERS <= 2);
const OUTER_INSET = Number(cfg.outerInsetMm ?? cfg.insetMm ?? 0.35);
const INNER_INSET = Number(cfg.innerInsetMm ?? cfg.insetMm ?? 0.50);
const INSET_MM = LAYERS >= 4 ? INNER_INSET : OUTER_INSET;
const RF_KEEPOUT = cfg.rfKeepout || null;
const MIL_PER_MM = 39.37007874;
const mmToMil = (v) => v * MIL_PER_MM;

// 1. Derive board outline bounding box from Layer 11 (or explicit cfg bounds)
let minX = cfg.originXMm !== undefined ? mmToMil(cfg.originXMm) : Infinity;
let minY = cfg.originYMm !== undefined ? mmToMil(cfg.originYMm) : Infinity;
let maxX = (cfg.originXMm !== undefined && cfg.widthMm !== undefined) ? mmToMil(cfg.originXMm + cfg.widthMm) : -Infinity;
let maxY = (cfg.originYMm !== undefined && cfg.heightMm !== undefined) ? mmToMil(cfg.originYMm + cfg.heightMm) : -Infinity;

if (![minX, minY, maxX, maxY].every(Number.isFinite)) {
  const absorb = (x, y) => {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    minX = Math.min(minX, x); maxX = Math.max(maxX, x);
    minY = Math.min(minY, y); maxY = Math.max(maxY, y);
  };
  const visit = arr => {
    if (!Array.isArray(arr)) return;
    for (let i = 0; i < arr.length; i++) {
      if (Array.isArray(arr[i])) visit(arr[i]);
      else if (typeof arr[i] === 'number' && typeof arr[i + 1] === 'number') absorb(arr[i], arr[++i]);
    }
  };
  for (const pl of await eda.pcb_PrimitivePolyline?.getAll?.(undefined, 11) || []) {
    if (Number(pl.getState_Layer?.() ?? pl.layer ?? 11) !== 11) continue;
    const poly = pl.getState_Polygon?.() ?? pl.polygon;
    visit(poly?.getSource?.() ?? poly?.source ?? poly);
  }
  if (![minX, minY, maxX, maxY].every(Number.isFinite)) {
    for (const l of await eda.pcb_PrimitiveLine?.getAll?.(undefined, 11) || []) {
      if (Number(l.getState_Layer?.() ?? l.layer ?? 11) !== 11) continue;
      absorb(l.getState_StartX?.() ?? l.startX, l.getState_StartY?.() ?? l.startY);
      absorb(l.getState_EndX?.() ?? l.endX, l.getState_EndY?.() ?? l.endY);
    }
  }
}

const createdPours = [], errors = [];
let removedStalePours = 0, splitPlanesCreated = 0, ratlinesAfter = null;
let rfKeepoutApplied = false;
const result = () => ({ ok: !errors.length, layers: LAYERS, insetMm: INSET_MM,
  rfKeepoutApplied, removedStalePours, createdPours, splitPlanesCreated, ratlinesAfter, errors,
  ...(errors.length ? { error: errors[0] } : {}) });
if (![minX, minY, maxX, maxY].every(Number.isFinite) || maxX <= minX || maxY <= minY) {
  errors.push('Could not determine board outline bounds from Layer 11.');
  return result();
}

const targets = [];
if (LAYERS >= 4) {
  targets.push({ lid: 15, net: IN1_NET, name: `In1_${IN1_NET}` },
    { lid: 16, net: IN2_NET, name: `In2_${IN2_NET}` });
}
if (LAYERS >= 6) {
  const in3 = String(cfg.in3Net ?? 'GND'), in4 = String(cfg.in4Net ?? 'GND');
  targets.push({ lid: 17, net: in3, name: `In3_${in3}` },
    { lid: 18, net: in4, name: `In4_${in4}` });
}
if (OUTER_GND_POUR) {
  targets.push({ lid: 2, net: 'GND', name: 'Bottom_GND' });
  if (cfg.topGndPour !== false) targets.push({ lid: 1, net: 'GND', name: 'Top_GND' });
}
const split = Array.isArray(cfg.splitPlanes) ? cfg.splitPlanes : [];
const splitLayers = new Set(split.map(p => Number(p.layer)));
const activeLayers = new Set([1, 2, ...(LAYERS >= 4 ? [15, 16] : []), ...(LAYERS >= 6 ? [17, 18] : [])]);
const targetIds = new Set([...targets.map(t => t.lid), ...splitLayers]);
const rect = p => [p.x1Mm, p.y1Mm, p.x2Mm, p.y2Mm].map(Number).map(mmToMil);
const valid = b => b.every(Number.isFinite) && b[0] < b[2] && b[1] < b[3];
const intersect = (a, b) => [Math.max(a[0], b[0]), Math.max(a[1], b[1]), Math.min(a[2], b[2]), Math.min(a[3], b[3])];
const bounds = lid => {
  const inset = mmToMil(lid <= 2 ? OUTER_INSET : INNER_INSET);
  const box = [minX + inset, minY + inset, maxX - inset, maxY - inset];
  const d = mmToMil(Number(RF_KEEPOUT?.depthMm));
  const edge = ['left', 'bottom', 'right', 'top'].indexOf(String(RF_KEEPOUT?.edge).toLowerCase());
  if (edge >= 0 && d > 0) {
    box[edge] += edge < 2 ? d : -d;
    rfKeepoutApplied = true;
  }
  return box;
};
const exclusions = (cfg.keepouts || []).map(p => ({ box: rect(p), layers: p.layers?.map(Number) }));
if (exclusions.some(k => !valid(k.box))) errors.push('Invalid keepout bounds.');
const gap = Number(cfg.splitGapMm ?? 0.40) * MIL_PER_MM;
if (![OUTER_INSET, INNER_INSET, gap].every(n => Number.isFinite(n) && n >= 0)) errors.push('Invalid inset or split gap.');
const plans = targets.filter(t => !splitLayers.has(t.lid)).map(t => ({ ...t, box: bounds(t.lid) }));
for (const p of split) {
  const lid = Number(p.layer), net = String(p.net ?? '').trim();
  const box = intersect(bounds(lid), rect(p));
  if (!net || !activeLayers.has(lid) || !valid(box)) {
    errors.push(`Invalid split plane '${p.name || net}' on layer ${lid} after clamping.`);
    continue;
  }
  plans.push({ lid, net, box, name: p.name || `Split_${lid}_${net}`, split: true });
}
for (const [i, a] of plans.entries()) {
  if (!valid(a.box)) errors.push(`Invalid pour bounds for '${a.name}' after inset/rfKeepout pullback.`);
  for (const b of plans.slice(i + 1)) {
    if (a.lid !== b.lid || a.net.toUpperCase() === b.net.toUpperCase()) continue;
    const dx = Math.max(0, a.box[0] - b.box[2], b.box[0] - a.box[2]);
    const dy = Math.max(0, a.box[1] - b.box[3], b.box[1] - a.box[3]);
    if (valid(intersect(a.box, b.box)) || Math.hypot(dx, dy) + 1e-6 < gap) {
      errors.push(`Split planes '${a.name}' and '${b.name}' overlap or violate splitGapMm on layer ${a.lid}.`);
    }
  }
}

// Subtract keepouts as disjoint rectangles. Each fragment has an auditable
// bounding box and works with the polygon API on older builds.
const subtract = (a, b) => {
  const [x1, y1, x2, y2] = intersect(a, b);
  if (x1 >= x2 || y1 >= y2) return [a];
  return [[a[0], a[1], x1, a[3]], [x2, a[1], a[2], a[3]],
    [x1, a[1], x2, y1], [x1, y2, x2, a[3]]].filter(valid);
};
for (const p of plans) {
  p.fragments = exclusions.filter(k => !k.layers || k.layers.includes(p.lid))
    .reduce((pieces, k) => pieces.flatMap(a => subtract(a, k.box)), [p.box]);
  if (!p.fragments.length) errors.push(`Keepouts fully exclude pour '${p.name}'.`);
}
if (errors.length) return result();

try {
  if (LAYERS >= 4) {
    await eda.pcb_Layer?.setTheNumberOfCopperLayers?.(LAYERS >= 6 ? 6 : 4);
    for (const t of targets.filter(t => t.lid >= 15)) {
      await eda.pcb_Layer?.modifyLayer?.(t.lid, { name: t.net, type: 'SIGNAL' });
    }
  }
  const existing = (await eda.pcb_PrimitivePour.getAll()) || [];
  const staleIds = existing.filter(p => targetIds.has(Number(p.getState_Layer?.() ?? p.layer)))
    .map(p => p.getState_PrimitiveId?.() ?? p.primitiveId).filter(Boolean);
  if (staleIds.length) {
    await eda.pcb_PrimitivePour.delete(staleIds);
    removedStalePours = staleIds.length;
  }
  for (const p of plans) {
    for (const [i, [x1, y1, x2, y2]] of p.fragments.entries()) {
      const polygon = eda.pcb_MathPolygon.createPolygon([x1, y1, 'L', x2, y1, x2, y2, x1, y2]);
      const name = i ? `${p.name}_${i + 1}` : p.name;
      await eda.pcb_PrimitivePour.create(p.net, p.lid, polygon, 'solid', false, name);
      createdPours.push({ layer: p.lid, net: p.net, name });
    }
    if (p.split) splitPlanesCreated++;
  }
  await eda.pcb_PrimitivePour.rebuildAllCopperRegions?.();
  try {
    const r = await eda.pcb_Drc?.getRatlines?.();
    ratlinesAfter = Array.isArray(r) ? r.length : null;
  } catch (_) {}
  await eda.pcb_Document?.save?.();
} catch (err) {
  errors.push(String(err));
}
return result();
