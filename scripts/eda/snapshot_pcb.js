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

const extractPolygonPoints = (poly) => {
  const arr = Array.isArray(poly)
    ? poly
    : (poly && typeof poly.getSource === 'function' ? poly.getSource() : (poly && poly.source ? poly.source : []));
  if (!Array.isArray(arr)) return;
  for (let i = 0; i < arr.length; i++) {
    const item = arr[i];
    if (Array.isArray(item)) {
      for (let j = 0; j + 1 < item.length; j += 2) {
        if (typeof item[j] === 'number' && typeof item[j + 1] === 'number') {
          absorbPoint(item[j], item[j + 1]);
        }
      }
    } else if (typeof item === 'number' && i + 1 < arr.length && typeof arr[i + 1] === 'number') {
      absorbPoint(item, arr[i + 1]);
      i++;
    }
  }
};

const polylines = (await eda.pcb_PrimitivePolyline.getAll(11)) || [];
for (const pl of polylines) {
  const poly = typeof pl.getState_Polygon === 'function' ? pl.getState_Polygon() : pl.polygon;
  extractPolygonPoints(poly);
}
if (!Number.isFinite(minX) && eda.pcb_PrimitiveLine && typeof eda.pcb_PrimitiveLine.getAll === 'function') {
  const lines = (await eda.pcb_PrimitiveLine.getAll(11)) || [];
  for (const ln of lines) {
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
const innerLayerMeta = {};
for (const ly of allLayers) {
  const id = ly.id ?? ly.layerId;
  if (id === 1 || id === 2 || (id >= 15 && id <= 46)) {
    if (ly.layerStatus === 1 || ly.status === 1 || ly.enable !== false) {
      copperLayerIds.add(id);
    }
    if (id >= 15 && id <= 46 && (ly.layerStatus === 1 || ly.status === 1 || ly.enable !== false)) {
      innerLayerMeta[id] = ly.name || `Inner${id - 14}`;
    }
  }
}

const pours = (await eda.pcb_PrimitivePour.getAll()) || [];
const inner_planes = {};
for (const p of pours) {
  const lid = typeof p.getState_Layer === 'function' ? p.getState_Layer() : p.layer;
  const net = typeof p.getState_Net === 'function' ? p.getState_Net() : p.net;
  if (lid >= 15 && lid <= 46 && net) {
    inner_planes[`In${lid - 14}`] = net;
  }
}

let inner_signal_track_count = 0;
const linesAll = (await eda.pcb_PrimitiveLine.getAll()) || [];
const netsSet = new Set();
const netTrackStats = {};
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
  if (net && (lid === 1 || lid === 2 || (lid >= 15 && lid <= 46))) {
    const x1 = Number(typeof t.getState_StartX === 'function' ? t.getState_StartX() : (t.startX || 0));
    const y1 = Number(typeof t.getState_StartY === 'function' ? t.getState_StartY() : (t.startY || 0));
    const x2 = Number(typeof t.getState_EndX === 'function' ? t.getState_EndX() : (t.endX || 0));
    const y2 = Number(typeof t.getState_EndY === 'function' ? t.getState_EndY() : (t.endY || 0));
    const wMil = Number(typeof t.getState_LineWidth === 'function' ? t.getState_LineWidth() : (t.lineWidth ?? t.width ?? 0));
    const lenMm = toMm(Math.hypot(x2 - x1, y2 - y1));
    const wMm = toMm(wMil);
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
    x_mm: toMm(x),
    y_mm: toMm(y),
    rotation: Number(rot || 0),
    primitiveLock: Boolean(locked),
  });
}
components.sort((a, b) => a.designator.localeCompare(b.designator, undefined, { numeric: true }));

// Collect pad nets too (so unrouted or single-plane nets appear in nets[])
if (eda.pcb_PrimitivePad && typeof eda.pcb_PrimitivePad.getAll === 'function') {
  const pads = (await eda.pcb_PrimitivePad.getAll()) || [];
  for (const pad of pads) {
    const net = typeof pad.getState_Net === 'function' ? pad.getState_Net() : pad.net;
    if (net) netsSet.add(net);
  }
}

// 4. DRC detailed summary
let drc = null;
try {
  const det = await eda.pcb_Drc.checkDetailed();
  drc = { totalCount: det?.totalCount ?? null, errorCount: det?.errorCount ?? null, warningCount: det?.warningCount ?? null };
} catch (err) {
  drc = { error: String(err) };
}

return {
  schema_version: '1.0',
  captured_at: new Date().toISOString(),
  board_outline,
  stackup: {
    copper_layers: copperLayerIds.size || 2,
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
