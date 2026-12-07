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
  return { ok: false, error: 'Provide globalThis.__CRIT_ROUTES__ = { routes: [...], diffPairs: [...] } before invoking.' };
}

// 1. Build live pad coordinate lookup across all PCB components
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const padMap = {}; // "DESIGNATOR.PIN" -> { x, y, layer, net }
for (const c of comps) {
  const des = String(typeof c.getState_Designator === 'function' ? c.getState_Designator() : (c.designator || '')).trim();
  const pid = typeof c.getState_PrimitiveId === 'function' ? c.getState_PrimitiveId() : c.primitiveId;
  if (!des || !pid) continue;
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(pid)) || [];
  for (const p of pins) {
    const num = String(typeof p.getState_Number === 'function' ? p.getState_Number() : (p.number ?? p.pinNumber ?? '')).trim().toUpperCase();
    const px = Number(typeof p.getState_X === 'function' ? p.getState_X() : (p.x ?? 0));
    const py = Number(typeof p.getState_Y === 'function' ? p.getState_Y() : (p.y ?? 0));
    const pl = Number(typeof p.getState_Layer === 'function' ? p.getState_Layer() : (p.layer ?? 1));
    const pnet = String(typeof p.getState_Net === 'function' ? p.getState_Net() : (p.net ?? '')).trim();
    if (num) padMap[`${des}.${num}`] = { x: px, y: py, layer: pl, net: pnet };
  }
}

const r2 = (v) => Math.round(v * 100) / 100;
let tracksCreated = 0;
let viasCreated = 0;
const errors = [];

for (const rt of routes) {
  const p1 = padMap[String(rt.from || '').toUpperCase()];
  const p2 = padMap[String(rt.to || '').toUpperCase()];
  if (!p1 || !p2) {
    errors.push(`Unresolved pad endpoint: ${rt.from} -> ${rt.to}`);
    continue;
  }
  const net = String(rt.net || p1.net || p2.net || '').trim();
  const layer = Number(rt.layer ?? (p1.layer === 2 ? 2 : 1));
  const width = Number(rt.widthMil ?? 8);
  const lock = rt.lock !== false;
  const style = String(rt.style || '45deg').toLowerCase();

  // Build clean 45-degree chamfered or orthogonal segments
  const dx = p2.x - p1.x;
  const dy = p2.y - p1.y;
  const segs = [];
  if (Math.abs(dx) < 0.1 || Math.abs(dy) < 0.1) {
    segs.push([p1.x, p1.y, p2.x, p2.y]);
  } else if (style === '45deg') {
    const dMin = Math.min(Math.abs(dx), Math.abs(dy));
    const mx = r2(p1.x + Math.sign(dx) * dMin);
    const my = r2(p1.y + Math.sign(dy) * dMin);
    segs.push([p1.x, p1.y, mx, my], [mx, my, p2.x, p2.y]);
  } else {
    segs.push([p1.x, p1.y, p2.x, p1.y], [p2.x, p1.y, p2.x, p2.y]);
  }

  for (const [x1, y1, x2, y2] of segs) {
    if (Math.hypot(x2 - x1, y2 - y1) < 0.1) continue;
    await eda.pcb_PrimitiveLine.create(net, layer, r2(x1), r2(y1), r2(x2), r2(y2), width, lock);
    tracksCreated++;
  }

  // Drop 12/24mil layer-transition via if an SMD pad sits on the opposite outer layer
  if (eda.pcb_PrimitiveVia?.create) {
    for (const pt of [p1, p2]) {
      if ((pt.layer === 1 || pt.layer === 2) && pt.layer !== layer) {
        await eda.pcb_PrimitiveVia.create(net, r2(pt.x), r2(pt.y), 12, 24, undefined, undefined, lock);
        viasCreated++;
      }
    }
  }
}

// 2. High-speed differential-pair pre-routing with automatic serpentine trombone length-tuning
const MIL_TO_MM = 0.0254;
const diffResults = [];
const build45Segs = (a, b) => {
  const dx = b.x - a.x, dy = b.y - a.y;
  if (Math.abs(dx) < 0.1 || Math.abs(dy) < 0.1) return [[a.x, a.y, b.x, b.y]];
  const dMin = Math.min(Math.abs(dx), Math.abs(dy));
  const mx = r2(a.x + Math.sign(dx) * dMin), my = r2(a.y + Math.sign(dy) * dMin);
  return [[a.x, a.y, mx, my], [mx, my, b.x, b.y]];
};
const segsLenMil = (segs) => segs.reduce((acc, s) => acc + Math.hypot(s[2] - s[0], s[3] - s[1]), 0);

const addTrombone = (segs, extraMil, ampMil = 25) => {
  if (extraMil <= 2 || !segs.length) return segs;
  // Insert a single clean rectangular meander on the longest horizontal/vertical segment
  let bestIdx = 0, bestLen = -1;
  segs.forEach((s, idx) => {
    const l = Math.hypot(s[2] - s[0], s[3] - s[1]);
    if ((Math.abs(s[1] - s[3]) < 0.1 || Math.abs(s[0] - s[2]) < 0.1) && l > bestLen) {
      bestLen = l; bestIdx = idx;
    }
  });
  const s = segs[bestIdx];
  const bump = Math.min(ampMil, extraMil / 2);
  const wBump = Math.min(bestLen * 0.4, 20);
  if (bestLen < 30) return segs;
  const out = segs.slice(0, bestIdx);
  if (Math.abs(s[1] - s[3]) < 0.1) {
    const mx = r2((s[0] + s[2]) / 2);
    const dir = s[2] >= s[0] ? 1 : -1;
    const xA = r2(mx - dir * wBump / 2), xB = r2(mx + dir * wBump / 2);
    out.push([s[0], s[1], xA, s[1]], [xA, s[1], xA, r2(s[1] + bump)], [xA, r2(s[1] + bump), xB, r2(s[1] + bump)], [xB, r2(s[1] + bump), xB, s[1]], [xB, s[1], s[2], s[3]]);
  } else {
    const my = r2((s[1] + s[3]) / 2);
    const dir = s[3] >= s[1] ? 1 : -1;
    const yA = r2(my - dir * wBump / 2), yB = r2(my + dir * wBump / 2);
    out.push([s[0], s[1], s[0], yA], [s[0], yA, r2(s[0] + bump), yA], [r2(s[0] + bump), yA, r2(s[0] + bump), yB], [r2(s[0] + bump), yB, s[0], yB], [s[0], yB, s[2], s[3]]);
  }
  return out.concat(segs.slice(bestIdx + 1));
};

for (const dp of diffPairs) {
  const pA = padMap[String(dp.posFrom || '').toUpperCase()], pB = padMap[String(dp.posTo || '').toUpperCase()];
  const nA = padMap[String(dp.negFrom || '').toUpperCase()], nB = padMap[String(dp.negTo || '').toUpperCase()];
  if (!pA || !pB || !nA || !nB) {
    errors.push(`Unresolved diffPair endpoints: ${dp.posFrom}->${dp.posTo} / ${dp.negFrom}->${dp.negTo}`);
    continue;
  }
  let posSegs = build45Segs(pA, pB);
  let negSegs = build45Segs(nA, nB);
  const lp0 = segsLenMil(posSegs), ln0 = segsLenMil(negSegs);
  const maxSkewMil = Number(dp.maxSkewMm ?? 0.5) / MIL_TO_MM;
  if (Math.abs(lp0 - ln0) > maxSkewMil) {
    if (lp0 < ln0) posSegs = addTrombone(posSegs, ln0 - lp0);
    else negSegs = addTrombone(negSegs, lp0 - ln0);
  }
  const layer = Number(dp.layer ?? 1), width = Number(dp.widthMil ?? 6), lock = dp.lock !== false;
  for (const [netName, segList] of [[dp.posNet || pA.net, posSegs], [dp.negNet || nA.net, negSegs]]) {
    for (const [x1, y1, x2, y2] of segList) {
      if (Math.hypot(x2 - x1, y2 - y1) < 0.1) continue;
      await eda.pcb_PrimitiveLine.create(netName, layer, r2(x1), r2(y1), r2(x2), r2(y2), width, lock);
      tracksCreated++;
    }
  }
  diffResults.push({
    posNet: dp.posNet || pA.net,
    negNet: dp.negNet || nA.net,
    skewBeforeMm: Math.round(Math.abs(lp0 - ln0) * MIL_TO_MM * 100) / 100,
    skewAfterMm: Math.round(Math.abs(segsLenMil(posSegs) - segsLenMil(negSegs)) * MIL_TO_MM * 100) / 100,
  });
}

if (eda.pcb_Document?.save) {
  await eda.pcb_Document.save();
}

return {
  ok: errors.length === 0,
  routesRequested: routes.length,
  diffPairsRouted: diffResults.length,
  diffResults,
  tracksCreated,
  viasCreated,
  errors,
};
