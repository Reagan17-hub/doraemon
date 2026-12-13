/**
 * snapshot_pcb.js - Ready-to-run `lceda-pro invoke` read-only PCB snapshotter.
 *
 * Returns a JSON object matching the exact schema expected by `scripts/lock_diff_guard.py`
 * (`board_outline`, `stackup`, `components`, `nets`, `drc`, `summary`), and can also be
 * used to bootstrap an initial `design_lock.json` on an existing project before ECO.
 *
 * Usage (PowerShell):
 *   $res = lceda-pro invoke --session <SID> --file "<skill_dir>/scripts/eda/snapshot_pcb.js" | Out-String | ConvertFrom-Json
 *   $res.value | ConvertTo-Json -Depth 10 | Set-Content "<outDir>/pcb_snapshot.json" -Encoding UTF8
 */
const MIL_PER_MM = 39.37007874;
const toMm = (mil) => Math.round((Number(mil || 0) / MIL_PER_MM) * 1000) / 1000;

// 1. Board outline bounding box from layer 11 (BOARD_OUTLINE)
let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
const absorbPoint = (x, y) => {
  if (typeof x === 'number' && typeof y === 'number' && Number.isFinite(x) && Number.isFinite(y)) {
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
  }
};

const extractPolygonPoints = (poly, absorb = absorbPoint) => {
  const arr = Array.isArray(poly) ? poly : poly?.getSource?.() ?? poly?.source;
  if (!Array.isArray(arr)) return;
  if (arr[0] === 'R') {
    const [, x, y, w, h, rot = 0] = arr;
    const a = rot * Math.PI / 180;
    for (const dx of [0, w]) for (const dy of [0, h]) {
      absorb(x + dx * Math.cos(a) - dy * Math.sin(a), y + dx * Math.sin(a) + dy * Math.cos(a));
    }
    return;
  }
  if (arr[0] === 'CIRCLE') {
    const [, x, y, r] = arr;
    absorb(x - r, y - r); absorb(x + r, y + r);
    return;
  }
  for (let i = 0; i < arr.length; i++) {
    if (Array.isArray(arr[i])) extractPolygonPoints(arr[i], absorb);
    else if (typeof arr[i] === 'number' && typeof arr[i + 1] === 'number') {
      absorb(arr[i], arr[++i]);
    }
  }
};

const polylines = (await eda.pcb_PrimitivePolyline?.getAll?.(undefined, 11)) || [];
for (const pl of polylines) {
  if (Number(pl.getState_Layer?.() ?? pl.layer ?? 11) !== 11) continue;
  const poly = typeof pl.getState_Polygon === 'function' ? pl.getState_Polygon() : pl.polygon;
  extractPolygonPoints(poly);
}
if (!Number.isFinite(minX) && eda.pcb_PrimitiveLine && typeof eda.pcb_PrimitiveLine.getAll === 'function') {
  const lines = (await eda.pcb_PrimitiveLine.getAll(undefined, 11)) || [];
  for (const ln of lines) {
    if (Number(ln.getState_Layer?.() ?? ln.layer ?? 11) !== 11) continue;
    absorbPoint(
      typeof ln.getState_StartX === 'function' ? ln.getState_StartX() : ln.startX,
      typeof ln.getState_StartY === 'function' ? ln.getState_StartY() : ln.startY
    );
    absorbPoint(
      typeof ln.getState_EndX === 'function' ? ln.getState_EndX() : ln.endX,
      typeof ln.getState_EndY === 'function' ? ln.getState_EndY() : ln.endY
    );
  }
}

const board_outline = Number.isFinite(minX)
  ? {
      min_x_mm: toMm(minX),
      max_x_mm: toMm(maxX),
      min_y_mm: toMm(minY),
      max_y_mm: toMm(maxY),
      width_mm: Math.round((toMm(maxX) - toMm(minX)) * 1000) / 1000,
      height_mm: Math.round((toMm(maxY) - toMm(minY)) * 1000) / 1000,
    }
  : null;

// 2. Stackup, inner planes & inner signal track audit
const allLayers = (await eda.pcb_Layer.getAllLayers()) || [];
const copperLayerIds = new Set();
for (const ly of allLayers) {
  const id = Number(ly.id ?? ly.layerId);
  if (id === 1 || id === 2 || (id >= 15 && id <= 46)) {
    const enabled = ly.layerStatus ?? ly.status ?? ly.enable ?? true;
    if (enabled === 1 || enabled === 2 || enabled === true) {
      copperLayerIds.add(id);
    }
  }
}

const rawPours = (await eda.pcb_PrimitivePour.getAll()) || [];
let filledIds = null;
try {
  const filled = await eda.pcb_PrimitivePoured?.getAll?.();
  if (Array.isArray(filled)) filledIds = new Set(filled
    .filter(p => (p.getState_PourFills?.() ?? p.pourFills ?? [true]).length)
    .map(p => p.getState_PourPrimitiveId?.() ?? p.pourPrimitiveId));
} catch (_) {}
const pours = rawPours.map(p => {
  let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
  const poly = p.getState_ComplexPolygon?.() ?? p.getState_Polygon?.() ?? p.complexPolygon ?? p.polygon;
  extractPolygonPoints(poly, (x, y) => {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    x1 = Math.min(x1, x); y1 = Math.min(y1, y);
    x2 = Math.max(x2, x); y2 = Math.max(y2, y);
  });
  const bbox = [x1, y1, x2, y2].every(Number.isFinite);
  const id = p.getState_PrimitiveId?.() ?? p.primitiveId;
  return {
    net: p.getState_Net?.() ?? p.net ?? '',
    layer: Number(p.getState_Layer?.() ?? p.layer),
    name: p.getState_PourName?.() ?? p.getState_Name?.() ?? p.pourName ?? p.name ?? '',
    bbox_mm: bbox ? { x1: toMm(x1), y1: toMm(y1), x2: toMm(x2), y2: toMm(y2) } : null,
    inset_mm: bbox && board_outline ? toMm(Math.min(x1 - minX, y1 - minY, maxX - x2, maxY - y2)) : null,
    rebuilt: p.getState_Rebuilt?.() ?? p.rebuilt ?? (filledIds && id ? filledIds.has(id) : null),
  };
});
const inner_planes = {};
for (const p of pours) {
  const { layer: lid, net } = p;
  if (lid >= 15 && lid <= 46 && net) {
    inner_planes[`In${lid - 14}`] = net;
  }
}

let inner_signal_track_count = 0;
const linesAll = (await eda.pcb_PrimitiveLine.getAll()) || [];
const netsSet = new Set();
const netTrackStats = Object.create(null);
const tracks = [], vias = [];
const ensureNetStat = (net) => {
  if (!netTrackStats[net]) {
    netTrackStats[net] = {
      length_mm: 0,
      min_width_mm: Infinity,
      max_width_mm: 0,
      track_count: 0,
      via_count: 0,
      layers: [],
    };
  }
  return netTrackStats[net];
};
for (const t of linesAll) {
  const lid = Number(typeof t.getState_Layer === 'function' ? t.getState_Layer() : t.layer);
  const net = typeof t.getState_Net === 'function' ? t.getState_Net() : t.net;
  if (net) netsSet.add(net);
  if (lid >= 15 && lid <= 46) inner_signal_track_count++;
  if (lid === 1 || lid === 2 || (lid >= 15 && lid <= 46)) {
    const x1 = Number(typeof t.getState_StartX === 'function' ? t.getState_StartX() : (t.startX || 0));
    const y1 = Number(typeof t.getState_StartY === 'function' ? t.getState_StartY() : (t.startY || 0));
    const x2 = Number(typeof t.getState_EndX === 'function' ? t.getState_EndX() : (t.endX || 0));
    const y2 = Number(typeof t.getState_EndY === 'function' ? t.getState_EndY() : (t.endY || 0));
    const wMil = Number(typeof t.getState_LineWidth === 'function' ? t.getState_LineWidth() : (t.lineWidth ?? t.width ?? 0));
    const lenMm = toMm(Math.hypot(x2 - x1, y2 - y1));
    const wMm = toMm(wMil);
    tracks.push({ net: net ?? '', layer: lid, width_mm: wMil * 0.0254,
      length_mm: Math.hypot(x2 - x1, y2 - y1) * 0.0254,
      x1_mm: x1 * 0.0254, y1_mm: y1 * 0.0254, x2_mm: x2 * 0.0254, y2_mm: y2 * 0.0254 });
    if (!net) continue;
    const st = ensureNetStat(net);
    st.length_mm = Math.round((st.length_mm + lenMm) * 1000) / 1000;
    if (wMm > 0 && wMm < st.min_width_mm) st.min_width_mm = wMm;
    if (wMm > st.max_width_mm) st.max_width_mm = wMm;
    st.track_count++;
    if (!st.layers.includes(lid)) st.layers.push(lid);
  }
}
if (eda.pcb_PrimitiveVia && typeof eda.pcb_PrimitiveVia.getAll === 'function') {
  const viasAll = (await eda.pcb_PrimitiveVia.getAll()) || [];
  for (const v of viasAll) {
    const net = typeof v.getState_Net === 'function' ? v.getState_Net() : v.net;
    vias.push({ net: net ?? '', x_mm: toMm(v.getState_X?.() ?? v.x), y_mm: toMm(v.getState_Y?.() ?? v.y) });
    if (net) {
      netsSet.add(net);
      ensureNetStat(net).via_count++;
    }
  }
}
for (const st of Object.values(netTrackStats)) {
  if (!Number.isFinite(st.min_width_mm)) st.min_width_mm = 0;
  st.layers.sort((a, b) => a - b);
}

// 3. Components with exact mm coordinates, layer, rotation, lock state
const rawComps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const components = [];
for (const c of rawComps) {
  const des = typeof c.getState_Designator === 'function' ? c.getState_Designator() : c.designator;
  const layer = typeof c.getState_Layer === 'function' ? c.getState_Layer() : c.layer;
  const x = typeof c.getState_X === 'function' ? c.getState_X() : c.x;
  const y = typeof c.getState_Y === 'function' ? c.getState_Y() : c.y;
  const rot = typeof c.getState_Rotation === 'function' ? c.getState_Rotation() : c.rotation;
  const locked = typeof c.getState_PrimitiveLock === 'function' ? c.getState_PrimitiveLock() : !!c.primitiveLock;
  const pid = typeof c.getState_PrimitiveId === 'function' ? c.getState_PrimitiveId() : c.primitiveId;
  components.push({
    designator: des || '',
    primitiveId: pid || '',
    layer: Number(layer),
    x_mm: x == null || x === '' ? null : toMm(x),
    y_mm: y == null || y === '' ? null : toMm(y),
    rotation: rot == null || rot === '' ? null : Number(rot),
    primitiveLock: Boolean(locked),
  });
}
components.sort((a, b) => a.designator.localeCompare(b.designator, undefined, { numeric: true }));

const padCounts = new Map();
const seenPads = new Set();
const collectPad = pad => {
  const id = pad.getState_PrimitiveId?.() ?? pad.primitiveId;
  const net = pad.getState_Net?.() ?? pad.net;
  const key = id || JSON.stringify([net, pad.getState_X?.() ?? pad.x, pad.getState_Y?.() ?? pad.y,
    pad.getState_Layer?.() ?? pad.layer, pad.getState_PadNumber?.() ?? pad.padNumber ?? pad.number]);
  if (!net || seenPads.has(key)) return;
  seenPads.add(key);
  netsSet.add(net);
  padCounts.set(net, (padCounts.get(net) || 0) + 1);
};
for (const pad of await eda.pcb_PrimitivePad?.getAll?.() || []) collectPad(pad);
for (const component of components) {
  if (!component.primitiveId) continue;
  for (const pad of await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId?.(component.primitiveId) || []) collectPad(pad);
}

// 4. DRC detailed summary
let drc = null;
try {
  const det = await eda.pcb_Drc.checkDetailed();
  drc = { totalCount: det?.totalCount ?? null, errorCount: det?.errorCount ?? null, warningCount: det?.warningCount ?? null };
} catch (err) {
  drc = { error: String(err) };
}

let ratlines = null;
try {
  const r = await eda.pcb_Drc?.getRatlines?.();
  ratlines = Array.isArray(r) ? r.length : null;
} catch (_) {}
const layers = copperLayerIds.size || 2;
return {
  board: { layers, width_mm: board_outline?.width_mm ?? null, height_mm: board_outline?.height_mm ?? null },
  ratlines, tracks, vias, pours,
  expected_nets: Array.from(padCounts).filter(([, count]) => count > 1).map(([net]) => net).sort(),
  schema_version: '1.0',
  captured_at: new Date().toISOString(),
  board_outline,
  stackup: {
    copper_layers: layers,
    inner_planes,
    inner_signal_track_count,
  },
  components,
  nets: Array.from(netsSet).sort(),
  netTrackStats,
  drc,
  summary: {
    componentCount: components.length,
    trackCount: linesAll.length,
    pourCount: pours.length,
    netCount: netsSet.size,
  },
};
