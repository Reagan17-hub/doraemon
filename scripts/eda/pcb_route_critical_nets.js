/**
 * pcb_route_critical_nets.js - Deterministic Pre-Router for Critical PCB Copper Traces
 * (Crystal, Decoupling Caps, Power Trunks & Diff Pairs) for `lceda-pro invoke`.
 *
 * Reads live exact pad coordinates (`getAllPinsByPrimitiveId`) and draws real locked
 * 45-degree / orthogonal copper tracks (`pcb_PrimitiveLine.create`) + 12/24mil transition vias
 * BEFORE running `pcb_autoroute_clean.js` (`KEEP`), guaranteeing critical nets are routed
 * with real short copper traces at exact specified trace widths.
 *
 * Configure via `globalThis.__CRIT_ROUTES__`:
 *   {
 *     routes: [
 *       { net: '3V3', from: 'U1.3', to: 'C1.1', layer: 1, widthMil: 12, lock: true },
 *       { net: 'XTAL_IN', from: 'U1.5', to: 'Y1.1', layer: 1, widthMil: 6, style: '45deg', lock: true }
 *     ]
 *   }
 */
const cfg = globalThis.__CRIT_ROUTES__ || {};
const routes = Array.isArray(cfg.routes) ? cfg.routes : [];
const diffPairs = Array.isArray(cfg.diffPairs) ? cfg.diffPairs : [];
if (routes.length === 0 && diffPairs.length === 0) {
  const error = 'Provide globalThis.__CRIT_ROUTES__ = { routes: [...], diffPairs: [...] } before invoking.';
  return { ok: false, error, errors: [error], routesRequested: 0, diffPairsRouted: 0, diffResults: [],
    tracksCreated: 0, viasCreated: 0, returnViasCreated: 0, collisionAvoidedCount: 0, plannedTracks: [], plannedVias: [] };
}

// 1. Build live pad coordinate lookup across all PCB components
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const componentPads = [];
const padMap = Object.create(null); // "DESIGNATOR.PIN" -> { x, y, layer, net }
for (const c of comps) {
  const des = String(typeof c.getState_Designator === 'function' ? c.getState_Designator() : (c.designator || '')).trim();
  const pid = typeof c.getState_PrimitiveId === 'function' ? c.getState_PrimitiveId() : c.primitiveId;
  if (!des || !pid) continue;
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(pid)) || [];
  for (const p of pins) {
    const number = p.getState_PadNumber?.() ?? p.getState_Number?.() ?? p.padNumber ?? p.number ?? p.pinNumber;
    const num = String(number ?? '').trim().toUpperCase();
    const px = Number(typeof p.getState_X === 'function' ? p.getState_X() : (p.x ?? 0));
    const py = Number(typeof p.getState_Y === 'function' ? p.getState_Y() : (p.y ?? 0));
    const pl = Number(typeof p.getState_Layer === 'function' ? p.getState_Layer() : (p.layer ?? 1));
    const pnet = String(typeof p.getState_Net === 'function' ? p.getState_Net() : (p.net ?? '')).trim();
    const entry = { x: px, y: py, layer: pl, net: pnet, pin: p };
    componentPads.push(entry);
    if (num) padMap[`${des.toUpperCase()}.${num}`] = entry;
  }
}

const read = (p, key, fallback) => p?.[`getState_${key}`]?.() ?? p?.[key[0].toLowerCase() + key.slice(1)] ?? fallback;
const round = n => Math.round(n * 100) / 100;
const requestedClearance = Number(cfg.clearanceMil ?? 6);
const clearance = Number.isFinite(requestedClearance) ? Math.max(0, requestedClearance) : 6;
const obstacles = [];
const padKeys = new Set();
// Custom pad source coordinates are local to the pad origin. A radial
// envelope stays conservative after footprint and pad rotation.
const polygonRadius = source => {
  if (!Array.isArray(source)) return 0;
  if (source[0] === 'CIRCLE') return Math.hypot(source[1], source[2]) + Math.abs(source[3]);
  if (source[0] === 'R') return Math.hypot(source[1], source[2]) + Math.hypot(source[3], source[4]);
  let max = 0;
  for (let i = 0; i < source.length; i++) {
    if (Array.isArray(source[i])) max = Math.max(max, polygonRadius(source[i]));
    else if (Number.isFinite(source[i]) && Number.isFinite(source[i + 1])) {
      max = Math.max(max, Math.hypot(source[i], source[++i]));
    }
  }
  return max;
};
const addPad = (p, fallback = {}) => {
  const x = Number(read(p, 'X', fallback.x)), y = Number(read(p, 'Y', fallback.y));
  if (!Number.isFinite(x) || !Number.isFinite(y)) return;
  const net = read(p, 'Net', fallback.net), layer = Number(read(p, 'Layer', fallback.layer));
  const key = JSON.stringify([x, y, layer, net]);
  if (padKeys.has(key)) return;
  padKeys.add(key);
  const shape = read(p, 'Pad', []);
  if (shape[0] === 'POLYGON') {
    const r = polygonRadius(shape[1]) || 12;
    obstacles.push({ net, layer, box: [x - r, y - r, x + r, y + r] });
    return;
  }
  const w = Math.abs(Number(shape[1] ?? read(p, 'Width', 24))) / 2 || 12;
  const h = shape[0] === 'NGON' ? w : Math.abs(Number(shape[2] ?? read(p, 'Height', 24))) / 2 || 12;
  const angle = (Number(read(p, 'Rotation', 0)) || 0) * Math.PI / 180;
  const a = Math.abs(Math.cos(angle)), b = Math.abs(Math.sin(angle));
  const rx = w * a + h * b, ry = w * b + h * a;
  obstacles.push({ net, layer, box: [x - rx, y - ry, x + rx, y + ry] });
};
for (const p of await eda.pcb_PrimitivePad?.getAll?.() || []) addPad(p);
for (const pt of componentPads) addPad(pt.pin, pt);
const addStroke = (net, layer, seg, radius) => {
  const [x1, y1, x2, y2] = seg;
  if (!seg.every(Number.isFinite)) return;
  obstacles.push({ net, layer, seg, radius, box: [
    Math.min(x1, x2) - radius, Math.min(y1, y2) - radius,
    Math.max(x1, x2) + radius, Math.max(y1, y2) + radius,
  ] });
};
for (const p of await eda.pcb_PrimitiveVia?.getAll?.() || []) {
  const x = Number(read(p, 'X')), y = Number(read(p, 'Y'));
  addStroke(read(p, 'Net'), 0, [x, y, x, y], Number(read(p, 'Diameter', 24)) / 2);
}
const copper = l => l === 1 || l === 2 || (l >= 15 && l <= 46);
const liveLines = await eda.pcb_PrimitiveLine?.getAll?.() || [];
for (const p of liveLines) {
  const layer = Number(read(p, 'Layer'));
  if (copper(layer)) addStroke(read(p, 'Net'), layer,
    ['StartX', 'StartY', 'EndX', 'EndY'].map(k => Number(read(p, k))), Number(read(p, 'LineWidth', p.width ?? 8)) / 2);
}

// Use the available outline envelope to keep detours and vias on-board.
const outlinePoints = [];
const collectPoints = arr => {
  if (!Array.isArray(arr)) return;
  for (let i = 0; i < arr.length; i++) {
    if (Array.isArray(arr[i])) collectPoints(arr[i]);
    else if (Number.isFinite(arr[i]) && Number.isFinite(arr[i + 1])) outlinePoints.push([arr[i], arr[++i]]);
  }
};
for (const p of await eda.pcb_PrimitivePolyline?.getAll?.(undefined, 11) || []) {
  if (Number(read(p, 'Layer', 11)) !== 11) continue;
  const poly = read(p, 'Polygon');
  collectPoints(poly?.getSource?.() ?? poly?.source ?? poly);
}
for (const p of liveLines) {
  if (Number(read(p, 'Layer')) === 11) {
    outlinePoints.push([Number(read(p, 'StartX')), Number(read(p, 'StartY'))],
      [Number(read(p, 'EndX')), Number(read(p, 'EndY'))]);
  }
}
const board = outlinePoints.reduce(([x1, y1, x2, y2], [x, y]) => Number.isFinite(x) && Number.isFinite(y) ?
  [Math.min(x1, x), Math.min(y1, y), Math.max(x2, x), Math.max(y2, y)] : [x1, y1, x2, y2],
  [Infinity, Infinity, -Infinity, -Infinity]);
const inside = (x, y, margin) => board[0] >= board[2] || board[1] >= board[3] ||
  (x >= board[0] + margin && y >= board[1] + margin && x <= board[2] - margin && y <= board[3] - margin);
const onBoard = (segs, width) => segs.every(([x, y, u, v]) => inside(x, y, width / 2) && inside(u, v, width / 2));

const pointDistance = (x, y, [a, b, c, d]) => {
  const dx = c - a, dy = d - b;
  const t = Math.max(0, Math.min(1, ((x - a) * dx + (y - b) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(x - a - t * dx, y - b - t * dy);
};
const hitsBox = ([x, y, u, v], [a, b, c, d], margin) => {
  let lo = 0, hi = 1;
  for (const [start, delta, min, max] of [[x, u - x, a, c], [y, v - y, b, d]]) {
    if (!delta) {
      if (start < min - margin || start > max + margin) return false;
    } else {
      const t1 = (min - margin - start) / delta, t2 = (max + margin - start) / delta;
      lo = Math.max(lo, Math.min(t1, t2));
      hi = Math.min(hi, Math.max(t1, t2));
    }
  }
  return lo <= hi;
};
const strokeDistance = (s, t) => {
  const cross = (x, y, [a, b, c, d]) => (c - a) * (y - b) - (d - b) * (x - a);
  if (cross(s[0], s[1], t) * cross(s[2], s[3], t) < 0 &&
      cross(t[0], t[1], s) * cross(t[2], t[3], s) < 0) return 0;
  return Math.min(pointDistance(s[0], s[1], t), pointDistance(s[2], s[3], t),
    pointDistance(t[0], t[1], s), pointDistance(t[2], t[3], s));
};
const relevant = (net, layer) => obstacles.filter(o =>
  (!net || o.net !== net) && (!layer || !copper(o.layer) || layer === o.layer));
const countHits = (segs, obs, radius) => obs.filter(o => segs.some(s =>
  hitsBox(s, o.box, radius + clearance) &&
  (!o.seg || strokeDistance(s, o.seg) <= radius + clearance + o.radius))).length;
const length = segs => segs.reduce((sum, [x, y, u, v]) => sum + Math.hypot(u - x, v - y), 0);
const segments = points => points.slice(1).map((p, i) => [...points[i], ...p].map(round))
  .filter(([x, y, u, v]) => x !== u || y !== v);
let collisionAvoidedCount = 0;
const errors = [], diffResults = [], plannedTracks = [], plannedVias = [];
const candidates = (a, b, obs, width, style) => {
  const start = [a.x, a.y], end = [b.x, b.y];
  const dx = b.x - a.x, dy = b.y - a.y, d = Math.min(Math.abs(dx), Math.abs(dy));
  const diag = [Math.sign(dx) * d, Math.sign(dy) * d];
  const paths = [
    ['45deg-A', [a.x + diag[0], a.y + diag[1]]],
    ['45deg-B', [b.x - diag[0], b.y - diag[1]]],
    ['HV', [b.x, a.y]], ['VH', [a.x, b.y]],
  ];
  if (style && style !== '45deg') paths.push(...paths.splice(0, 2));
  const score = ([topology, ...mid]) => {
    const segs = segments([start, ...mid, end]);
    return { topology, segs, collisions: countHits(segs, obs, width / 2), onBoard: onBoard(segs, width), length: length(segs) };
  };
  const ranked = paths.map(score);
  collisionAvoidedCount += ranked.filter(p => p.collisions).length;
  if (ranked.every(p => p.collisions || !p.onBoard)) {
    const margin = width / 2 + clearance + 0.1;
    const xs = new Set(), ys = new Set();
    for (const o of obs) {
      xs.add(o.box[0] - margin).add(o.box[2] + margin);
      ys.add(o.box[1] - margin).add(o.box[3] + margin);
    }
    for (const x of xs) ranked.push(score(['HVH', [x, a.y], [x, b.y]]));
    for (const y of ys) ranked.push(score(['VHV', [a.x, y], [b.x, y]]));
  }
  return ranked.sort((a, b) => Number(b.onBoard) - Number(a.onBoard) || a.collisions - b.collisions || a.length - b.length);
};
const record = (net, layer, widthMil, lock, plan) => {
  for (const seg of plan.segs) {
    const [x1, y1, x2, y2] = seg;
    plannedTracks.push({ net, layer, widthMil, lock, x1, y1, x2, y2,
      topology: plan.topology, collisions: plan.collisions });
    addStroke(net, layer, seg, widthMil / 2);
  }
};
const viaClear = (net, x, y) => inside(x, y, 12) && !countHits([[x, y, x, y]], relevant(net, 0), 12);
const recordVia = (net, x, y, lock, isReturn = false) => {
  plannedVias.push({ net, x, y, lock, isReturn });
  addStroke(net, 0, [x, y, x, y], 12);
};
const lookup = key => padMap[String(key || '').toUpperCase()];
const validPad = p => p && Number.isFinite(p.x) && Number.isFinite(p.y);
const validWidth = w => Number.isFinite(w) && w > 0;
const transitionPoints = (a, b, layer) => [a, b].filter((p, i) =>
  (p.layer === 1 || p.layer === 2) && p.layer !== layer &&
  (i === 0 || p.x !== a.x || p.y !== a.y || a.layer === layer))
  .map(p => ({ x: round(p.x), y: round(p.y) }));
const transitionsClear = (net, points) => (!points.length || cfg.dryRun || eda.pcb_PrimitiveVia?.create) &&
  points.every(p => viaClear(net, p.x, p.y));
for (const rt of routes) {
  const a = lookup(rt.from), b = lookup(rt.to);
  if (!validPad(a) || !validPad(b)) {
    errors.push(`Unresolved pad endpoint: ${rt.from} -> ${rt.to}`);
    continue;
  }
  const net = String(rt.net || a.net || b.net || '').trim();
  const layer = Number(rt.layer ?? (a.layer === 2 ? 2 : 1)), width = Number(rt.widthMil ?? 8);
  const lock = rt.lock !== false;
  if (!copper(layer) || !validWidth(width)) {
    errors.push(`Invalid copper layer or width for ${rt.from} -> ${rt.to}`);
    continue;
  }
  const transitions = transitionPoints(a, b, layer);
  const [plan] = candidates(a, b, relevant(net, layer), width, String(rt.style || '45deg').toLowerCase());
  if (!plan.onBoard || plan.collisions || !transitionsClear(net, transitions)) {
    errors.push(`No clearance-safe route for ${rt.from} -> ${rt.to} (${plan.collisions} track collisions)`);
    continue;
  }
  record(net, layer, width, lock, plan);
  for (const { x, y } of transitions) {
    recordVia(net, x, y, lock);
    if (!rt.addReturnVia || net.toUpperCase() === 'GND') continue;
    let placed = false;
    for (const radius of [30, 40, 50, 65]) {
      for (let step = 0; step < 8; step++) {
        const angle = step * Math.PI / 4;
        const gx = round(x + radius * Math.cos(angle)), gy = round(y + radius * Math.sin(angle));
        if (!viaClear('GND', gx, gy)) continue;
        recordVia('GND', gx, gy, lock, true);
        placed = true;
        break;
      }
      if (placed) break;
    }
    if (!placed) errors.push(`No clearance-safe GND return via near (${x}, ${y})`);
  }
}

// Four 45-degree chamfers replace part of each rectangular bump. Their
// known length contribution lets the amplitude solve directly for the skew.
const addTrombone = (segs, extra, amp, side, width, placement) => {
  const pitchGap = width + clearance + 0.1;
  const chamferLoss = 4 * (2 - Math.SQRT2);
  const maxChamfer = Math.min(amp / 4, 4);
  const count = Math.max(1, Math.ceil(extra / (2 * amp - chamferLoss * maxChamfer)));
  const chamfer = Math.min(maxChamfer, extra / count / 8);
  const height = (extra / count + chamferLoss * chamfer) / 2;
  const bumpWidth = pitchGap + 4 * chamfer;
  const span = count * (bumpWidth + pitchGap);
  return segs.flatMap((s, index) => {
    const len = length([s]);
    if (len < span + pitchGap) return [];
    const ux = (s[2] - s[0]) / len, uy = (s[3] - s[1]) / len;
    const offset = pitchGap + (len - span - pitchGap) * placement;
    const points = [[s[0], s[1]]];
    const push = (x, y) => points.push([s[0] + ux * x - uy * side * y, s[1] + uy * x + ux * side * y]);
    for (let i = 0; i < count; i++) {
      const a = offset + i * (bumpWidth + pitchGap), b = a + bumpWidth;
      push(a, 0); push(a + chamfer, chamfer); push(a + chamfer, height - chamfer);
      push(a + 2 * chamfer, height); push(b - 2 * chamfer, height);
      push(b - chamfer, height - chamfer); push(b - chamfer, chamfer); push(b, 0);
    }
    points.push([s[2], s[3]]);
    return [{ segs: [...segs.slice(0, index), ...segments(points), ...segs.slice(index + 1)], count }];
  });
};

for (const dp of diffPairs) {
  const pa = lookup(dp.posFrom), pb = lookup(dp.posTo), na = lookup(dp.negFrom), nb = lookup(dp.negTo);
  if (![pa, pb, na, nb].every(validPad)) {
    errors.push(`Unresolved diffPair endpoints: ${dp.posFrom}->${dp.posTo} / ${dp.negFrom}->${dp.negTo}`);
    continue;
  }
  const posNet = dp.posNet || pa.net, negNet = dp.negNet || na.net;
  const layer = Number(dp.layer ?? 1), width = Number(dp.widthMil ?? 6), lock = dp.lock !== false;
  const tolerance = Number(dp.maxSkewMm ?? 0.5) / 0.0254;
  const amp = Math.max(1, Number(dp.ampMil ?? 25));
  if (!copper(layer) || !validWidth(width) || !Number.isFinite(amp) ||
      !Number.isFinite(tolerance) || tolerance < 0 || posNet === negNet) {
    errors.push(`Invalid differential pair configuration: ${posNet}/${negNet}`);
    continue;
  }
  const posVias = transitionPoints(pa, pb, layer), negVias = transitionPoints(na, nb, layer);
  if (!transitionsClear(posNet, posVias) || !transitionsClear(negNet, negVias) ||
      posVias.some(p => negVias.some(n => Math.hypot(p.x - n.x, p.y - n.y) <= 24 + clearance))) {
    errors.push(`No clearance-safe differential pair transitions: ${posNet}/${negNet}`);
    continue;
  }
  const viaObstacles = points => points.map(({ x, y }) => ({
    seg: [x, y, x, y], radius: 12, box: [x - 12, y - 12, x + 12, y + 12],
  }));
  const posObs = [...relevant(posNet, layer), ...viaObstacles(negVias)];
  const negObs = [...relevant(negNet, layer), ...viaObstacles(posVias)];
  const posPlans = candidates(pa, pb, posObs, width).filter(p => p.onBoard && !p.collisions);
  const negPlans = candidates(na, nb, negObs, width).filter(p => p.onBoard && !p.collisions);
  let best;
  for (const pos of posPlans) for (const neg of negPlans) {
    const before = Math.abs(pos.length - neg.length);
    const shorterPos = pos.length < neg.length;
    const [short, long, obs] = shorterPos ? [pos, neg, posObs] : [neg, pos, negObs];
    const mate = long.segs.map(seg => ({ seg, radius: width / 2, box: [
      Math.min(seg[0], seg[2]) - width / 2, Math.min(seg[1], seg[3]) - width / 2,
      Math.max(seg[0], seg[2]) + width / 2, Math.max(seg[1], seg[3]) + width / 2,
    ] }));
    const options = before <= tolerance ? [{ segs: short.segs, count: 0 }] :
      [0.5, 0.25, 0.75].flatMap(at => [1, -1].flatMap(side => addTrombone(short.segs, before, amp, side, width, at)));
    for (const option of options) {
      const after = Math.abs(length(option.segs) - long.length);
      const hits = countHits(option.segs, [...obs, ...mate], width / 2);
      if (hits) collisionAvoidedCount++;
      if (hits || !onBoard(option.segs, width) || after > tolerance + 1e-6) continue;
      const total = length(option.segs) + long.length;
      if (best && total >= best.total) continue;
      const tuned = { ...short, segs: option.segs };
      best = { pos: shorterPos ? tuned : pos, neg: shorterPos ? neg : tuned,
        before, after, total, bumps: option.count };
    }
  }
  if (!best) {
    errors.push(`No clearance-safe differential pair within skew tolerance: ${posNet}/${negNet}`);
    continue;
  }
  record(posNet, layer, width, lock, best.pos);
  record(negNet, layer, width, lock, best.neg);
  for (const p of posVias) recordVia(posNet, p.x, p.y, lock);
  for (const p of negVias) recordVia(negNet, p.x, p.y, lock);
  diffResults.push({ posNet, negNet, skewBeforeMm: best.before * 0.0254,
    skewAfterMm: best.after * 0.0254, bumps: best.bumps });
}

let tracksCreated = 0, viasCreated = 0, returnViasCreated = 0;
if (!cfg.dryRun) {
  for (const t of plannedTracks) {
    await eda.pcb_PrimitiveLine.create(t.net, t.layer, t.x1, t.y1, t.x2, t.y2, t.widthMil, t.lock);
    tracksCreated++;
  }
  for (const v of plannedVias) {
    await eda.pcb_PrimitiveVia.create(v.net, v.x, v.y, 12, 24, undefined, undefined, undefined, v.lock);
    viasCreated++;
    if (v.isReturn) returnViasCreated++;
  }
  await eda.pcb_Document?.save?.();
}
return { ok: !errors.length, routesRequested: routes.length, diffPairsRouted: diffResults.length,
  diffResults, tracksCreated, viasCreated, returnViasCreated, collisionAvoidedCount, plannedTracks, plannedVias, errors };
