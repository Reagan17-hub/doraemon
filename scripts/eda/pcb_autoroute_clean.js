// @eda-invoke pcb
// Use __ROUTE_CFG__ = { targetLayers: 2, routeLayers: [1,2], dryRun: true } first.
// mode "legacy-rebuild" below can delete and recreate copper. Only for disposable copies.
const cfg = globalThis.__ROUTE_CFG__ || {};
// Current JLCEDA Pro. Route in the existing stack. Never replace copper, synthesize
// planes or shrink the stack as a fallback. Keep legacy reconstruction explicitly opt-in.
if (cfg.mode !== 'legacy-rebuild') {
  const allowed = new Set(['mode','projectId','pcbUuid','targetLayers','routeLayers','nets','ignoreNets',
    'keepExisting','optimization','dryRun']);
  if (!globalThis.__ROUTE_CFG__ || ![undefined, 'native'].includes(cfg.mode) ||
      Object.keys(cfg).some(key => !allowed.has(key)) || cfg.keepExisting === false)
    throw new Error('Supply a native route plan. Plane creation and legacy layer rebuild are separate operations.');
  const active = await requirePcb(cfg);
  const doc = eda.pcb_Document;
  if (!doc?.autoRouting) throw new Error('Native autoRouting is unavailable');
  const stack = (await eda.pcb_Layer.getStackup()).layers.filter(l => l.kind === 'copper').map(l => l.layerId);
  const layers = cfg.routeLayers ?? [1, 2];
  const opt = cfg.optimization ?? 1;
  // 4.1.126 only accepts ULTRA_FAST through startAutoRouting. There,
  // RoutingNets, ignoreNets and layers are ignored. Never silently widen scope.
  if (opt === 2) throw new Error('ULTRA_FAST requires startAutoRouting with explicit engineConfig. Use optimization 0 or 1 for native scoped routing.');
  if (!Number.isInteger(cfg.targetLayers) || cfg.targetLayers !== stack.length ||
      !Array.isArray(layers) || !layers.length || new Set(layers).size !== layers.length ||
      layers.some(id => !stack.includes(id)) || ![0, 1].includes(opt))
    throw new Error('Check targetLayers against the existing stack, routeLayers and optimization');
  const props = { cornerStyle: 0, existingPrimitiveMode: 'keep', optimization: opt, layers };
  const names = new Set(await eda.pcb_Net.getAllNetsName());
  for (const [key, field] of [['nets', 'RoutingNets'], ['ignoreNets', 'ignoreNets']]) {
    if (cfg[key] === undefined) continue;
    const nets = cfg[key];
    if (!Array.isArray(nets) || !nets.length || new Set(nets).size !== nets.length ||
        nets.some(n => typeof n !== 'string' || !n.trim() || !names.has(n)))
      throw new Error('Verify every requested network in ' + key);
    props[field] = nets;
  }
  if (cfg.nets?.some(n => cfg.ignoreNets?.includes(n))) throw new Error('Conflicting net lists');
  const before = (await readRatlines()).length;
  const scope = { pcbUuid: active.uuid, projectId: active.parentProjectUuid, stack, props, before };
  if (cfg.dryRun === true) return { ok: true, dryRun: true, ...scope };
  if (cfg.dryRun !== undefined && cfg.dryRun !== false) throw new Error('dryRun must be boolean');
  if (!before) throw new Error('No unrouted nets. Check the current copy before routing.');
  await requirePcb(scope);
  const result = await doc.autoRouting(props);
  await requirePcb(scope);
  const layersAfter = (await eda.pcb_Layer.getStackup()).layers.filter(l => l.kind === 'copper').map(l => l.layerId);
  if (JSON.stringify(stack) !== JSON.stringify(layersAfter)) throw new Error('Stack changed. Inspect the copy.');
  if (result?.success !== true || !Number.isInteger(result.totalNetsCount) || result.totalNetsCount < 1 ||
      result.successNetsCount !== result.totalNetsCount || !Array.isArray(result.failedNets) || result.failedNets.length)
    return { ok: false, ...scope, result, error: 'Incomplete native routing. Inspect the copy before saving.' };
  if ((await eda.pcb_PrimitivePour.getAll()).length && !(await eda.pcb_PrimitivePour.rebuildAllCopperRegions())?.length)
    throw new Error('Verify copper rebuild on the copy');
  if (!await doc.save()) throw new Error('Save failed. Check this copy before retrying.');
  const ratlinesRemaining = (await readRatlines()).length;
  const drc = await eda.pcb_Drc.checkDetailed();
  await requirePcb(scope);
  const complete = ratlinesRemaining === 0 && drc?.state === 'passed' &&
    drc.failedItems === 0 && cleanPcbDrc(true, drc);
  const ok = complete || Boolean(cfg.nets || cfg.ignoreNets);
  return { ok, ...scope, result, complete, ratlinesRemaining, drc,
    ...(ok ? {} : { error: 'Check DRC and remaining ratlines on the working copy' }) };
}
if (![2,4].includes(cfg.targetLayers)) throw new Error('Specify the legacy stack explicitly');
const TARGET_LAYERS = cfg.targetLayers;
const IN1_NET = String(cfg.in1Net ?? 'GND');
const IN2_NET = String(cfg.in2Net ?? '5V');
const INSET_MM = Number(cfg.insetMm ?? 0.5);
const KEEP_EXISTING = cfg.keepExisting !== false;
const TIMEOUT_MS = Number(cfg.timeoutMs ?? 180000);
const POLL_MS = Number(cfg.pollMs ?? 2000);
const MIL_PER_MM = 39.37007874;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const router = eda.pcb_AutoRouting || eda.pcb_Document;
if (!router || typeof router.startAutoRouting !== 'function' || typeof router.getAutoJobStatus !== 'function') {
  return { ok: false, error: 'The active client must support routing and job status queries.' };
}
if (![2, 4].includes(TARGET_LAYERS)) {
  return { ok: false, error: 'Only 2 and 4 layer routing plans are supported.' };
}
// Step 1: If targeting 4 layers, clear inner pours/tracks & temporarily drop to 2 copper layers
let clearedInnerPours = 0;
let clearedInnerTracks = 0;
if (TARGET_LAYERS >= 4) {
  if (typeof eda.pcb_Layer?.setTheNumberOfCopperLayers !== 'function') {
    return { ok: false, error: 'The client cannot switch copper layers for this routing plan.' };
  }
  const pours = (await eda.pcb_PrimitivePour.getAll()) || [];
  const lines = (await eda.pcb_PrimitiveLine.getAll()) || [];
  const lockedInner = [...pours, ...lines].some(item => {
    const layer = Number(item.getState_Layer?.() ?? item.layer);
    return layer >= 15 && layer <= 46 && (item.getState_PrimitiveLock?.() ?? item.primitiveLock);
  });
  if (lockedInner) return { ok: false, error: 'Locked inner-layer copper prevents the layer swap.' };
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

if (finalState !== 'done' && finalState !== 'completed') {
  return { ok: false, finalState, jobId, clearedInnerPours, clearedInnerTracks,
    error: 'Routing did not complete. Check the job and working-copy stackup before retrying.' };
}

// Step 4: Restore 4L inner planes OR pour real 2L Top/Bottom GND copper planes
let innerPoursCreated = 0;
let outerPoursCreated = 0;
const getOutlineBbox = async () => {
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  const absorb = (x, y) => {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    minX = Math.min(minX, x); minY = Math.min(minY, y);
    maxX = Math.max(maxX, x); maxY = Math.max(maxY, y);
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
  if (!Number.isFinite(minX)) {
    for (const l of await eda.pcb_PrimitiveLine?.getAll?.(undefined, 11) || []) {
      if (Number(l.getState_Layer?.() ?? l.layer ?? 11) !== 11) continue;
      absorb(l.getState_StartX?.() ?? l.startX, l.getState_StartY?.() ?? l.startY);
      absorb(l.getState_EndX?.() ?? l.endX, l.getState_EndY?.() ?? l.endY);
    }
  }
  return minX < maxX && minY < maxY ? { minX, maxX, minY, maxY } : null;
};

const bbox = await getOutlineBbox();
const errors = [];
const inner = TARGET_LAYERS >= 4;
const targets = inner ? [[15, IN1_NET, `In1_${IN1_NET}`], [16, IN2_NET, `In2_${IN2_NET}`]] :
  TARGET_LAYERS === 2 && cfg.pour2LGnd !== false ? [[2, 'GND', 'Bottom_GND'], [1, 'GND', 'Top_GND']] : [];
if (inner) {
  await eda.pcb_Layer?.setTheNumberOfCopperLayers?.(4);
  for (const [lid, net] of targets) await eda.pcb_Layer?.modifyLayer?.(lid, { name: net, type: 'SIGNAL' });
}
let stitchBounds = null, rfKeepoutApplied = false;
if (targets.length && bbox && eda.pcb_MathPolygon && eda.pcb_PrimitivePour) {
  const ins = (inner ? INSET_MM : Math.min(INSET_MM, 0.35)) * MIL_PER_MM;
  const bounds = [bbox.minX + ins, bbox.minY + ins, bbox.maxX - ins, bbox.maxY - ins];
  const depth = Number(cfg.rfKeepout?.depthMm) * MIL_PER_MM;
  const edge = ['left', 'bottom', 'right', 'top'].indexOf(String(cfg.rfKeepout?.edge).toLowerCase());
  if (edge >= 0 && depth > 0) {
    bounds[edge] += edge < 2 ? depth : -depth;
    rfKeepoutApplied = true;
  }
  const [x1, y1, x2, y2] = bounds;
  if (!(x1 < x2 && y1 < y2)) {
    errors.push('Invalid pour bounds after inset/rfKeepout pullback.');
  } else {
    const targetIds = new Set(targets.map(([lid]) => lid));
    const stale = ((await eda.pcb_PrimitivePour.getAll?.()) || [])
      .filter(p => targetIds.has(Number(p.getState_Layer?.() ?? p.layer)))
      .map(p => p.getState_PrimitiveId?.() ?? p.primitiveId).filter(Boolean);
    if (stale.length) await eda.pcb_PrimitivePour.delete(stale);
    for (const [lid, net, name] of targets) {
      const poly = eda.pcb_MathPolygon.createPolygon([x1, y1, 'L', x2, y1, x2, y2, x1, y2]);
      await eda.pcb_PrimitivePour.create(net, lid, poly, 'solid', false, name);
      if (inner) innerPoursCreated++;
      else outerPoursCreated++;
    }
    await eda.pcb_PrimitivePour.rebuildAllCopperRegions?.();
    stitchBounds = bounds;
  }
}

let stitchedViasCreated = 0;
if (cfg.autoStitchRatlines && stitchBounds &&
    eda.pcb_PrimitiveVia?.create && eda.pcb_PrimitiveLine?.create) {
  const read = (p, key, fallback) => p[`getState_${key}`]?.() ?? p[key[0].toLowerCase() + key.slice(1)] ?? fallback;
  const copper = l => l === 1 || l === 2 || (l >= 15 && l <= 46);
  const pads = [...(await eda.pcb_PrimitivePad?.getAll?.() || [])];
  for (const c of await eda.pcb_PrimitiveComponent?.getAll?.() || []) {
    const id = read(c, 'PrimitiveId');
    if (!id) continue;
    for (const pad of await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId?.(id) || []) pads.push(pad);
  }
  const tracks = await eda.pcb_PrimitiveLine.getAll?.() || [];
  const vias = await eda.pcb_PrimitiveVia.getAll?.() || [];
  const obstacles = [];
  const add = (p, layer, x, y, u, v, radius, via = false) => {
    if ([x, y, u, v, radius].every(Number.isFinite)) {
      obstacles.push({ net: read(p, 'Net'), layer, x, y, u, v, radius, via });
    }
  };
  for (const p of pads) {
    const x = Number(read(p, 'X')), y = Number(read(p, 'Y')), shape = read(p, 'Pad', []);
    let radius;
    if (shape[0] === 'POLYGON') {
      // Bound the local source, including offset and size parameters.
      const scalars = Array.isArray(shape[1]) ? shape[1].flat(Infinity).filter(Number.isFinite) : [];
      radius = scalars.reduce((sum, value) => sum + Math.abs(value), 0) || 17;
    } else {
      const w = shape[1] ?? read(p, 'Width', 24);
      const h = shape[0] === 'NGON' ? w : shape[2] ?? read(p, 'Height', 24);
      radius = Math.hypot(w, h) / 2 || 17;
    }
    add(p, Number(read(p, 'Layer')), x, y, x, y, radius);
  }
  for (const p of tracks) {
    const layer = Number(read(p, 'Layer'));
    if (copper(layer)) add(p, layer, Number(read(p, 'StartX')), Number(read(p, 'StartY')),
      Number(read(p, 'EndX')), Number(read(p, 'EndY')), Number(read(p, 'LineWidth', p.width ?? 8)) / 2);
  }
  for (const p of vias) {
    const x = Number(read(p, 'X')), y = Number(read(p, 'Y'));
    add(p, 0, x, y, x, y, Number(read(p, 'Diameter', 24)) / 2, true);
  }
  const distance = (x, y, o) => {
    const dx = o.u - o.x, dy = o.v - o.y;
    const t = Math.max(0, Math.min(1, ((x - o.x) * dx + (y - o.y) * dy) / (dx * dx + dy * dy || 1)));
    return Math.hypot(x - o.x - t * dx, y - o.y - t * dy);
  };
  const clearance = Math.max(0, Number(cfg.stitchClearanceMil ?? 6));
  const [x1, y1, x2, y2] = stitchBounds;
  const inside = (x, y, r) => x >= x1 + r && y >= y1 + r && x <= x2 - r && y <= y2 - r;
  const endpointKeys = new Set();
  for (const rl of await readRatlines()) {
    const net = rl.net ?? rl.netName;
    if (rl.startLayer == null && rl.layer1 == null || rl.endLayer == null && rl.layer2 == null) {
      errors.push('Cannot stitch without both endpoint layers: ' + net);
      continue;
    }
    for (const [x, y, layer] of [
      [Number(rl.startX ?? rl.x1 ?? rl.start?.x), Number(rl.startY ?? rl.y1 ?? rl.start?.y), Number(rl.startLayer ?? rl.layer1)],
      [Number(rl.endX ?? rl.x2 ?? rl.end?.x), Number(rl.endY ?? rl.y2 ?? rl.end?.y), Number(rl.endLayer ?? rl.layer2 ?? 1)],
    ]) {
      const key = JSON.stringify([net, x, y, layer]);
      if (stitchedViasCreated >= Number(cfg.maxStitchVias ?? 20) || endpointKeys.has(key) ||
          !copper(layer) || !inside(x, y, 5) || !targets.some(([lid, n]) => n === net && lid !== layer)) continue;
      // Require a same-net source at the ratline endpoint before adding a stub.
      if (!obstacles.some(o => o.net === net && (!copper(o.layer) || o.layer === layer) && distance(x, y, o) < 0.1)) continue;
      const foreign = obstacles.filter(o => o.net !== net);
      let found;
      for (const r of [25, 35, 45, 60]) {
        for (let step = 0; step < 8; step++) {
          const a = step * Math.PI / 4;
          const vx = Math.round((x + r * Math.cos(a)) * 100) / 100;
          const vy = Math.round((y + r * Math.sin(a)) * 100) / 100;
          if (!inside(vx, vy, 12) || obstacles.some(o => (o.net !== net || o.via) &&
              distance(vx, vy, o) <= o.radius + 12 + clearance)) continue;
          // Samples are at most 2 mil apart. A 1 mil margin covers the interval.
          const steps = Math.ceil(Math.hypot(vx - x, vy - y) / 2);
          let clear = true;
          for (let i = 0; i <= steps && clear; i++) {
            const sx = x + (vx - x) * i / steps, sy = y + (vy - y) * i / steps;
            clear = !foreign.some(o => (!copper(o.layer) || o.layer === layer) &&
              distance(sx, sy, o) <= o.radius + 5 + clearance + 1);
          }
          if (clear) { found = [vx, vy]; break; }
        }
        if (found) break;
      }
      if (!found) continue;
      const [vx, vy] = found;
      await eda.pcb_PrimitiveVia.create(net, vx, vy, 12, 24);
      await eda.pcb_PrimitiveLine.create(net, layer, x, y, vx, vy, 10);
      add({ net }, 0, vx, vy, vx, vy, 12, true);
      add({ net }, layer, x, y, vx, vy, 5);
      endpointKeys.add(key);
      stitchedViasCreated++;
    }
  }
  await eda.pcb_PrimitivePour.rebuildAllCopperRegions?.();
}

let ratlines = null;
try {
  ratlines = (await readRatlines()).length;
} catch (_) {}

const drcDet = (eda.pcb_Drc && typeof eda.pcb_Drc.checkDetailed === 'function')
  ? await eda.pcb_Drc.checkDetailed()
  : null;

if (eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
  await eda.pcb_Document.save();
}

return {
  ok: !errors.length && finalState !== 'failed' && finalState !== 'error',
  targetLayers: TARGET_LAYERS,
  jobId,
  finalState,
  elapsedSec: Math.round((Date.now() - t0) / 100) / 10,
  clearedInnerPours,
  clearedInnerTracks,
  innerPoursCreated,
  outerPoursCreated,
  errors, rfKeepoutApplied, stitchedViasCreated,
  ratlinesRemaining: ratlines,
  drcTotalCount: drcDet?.totalCount ?? null,
};
