// Read-only live EasyEDA Pro PCB net copper-track length (mm) & via-count profiler.
// Invoked via: python scripts/eda_invoke.py run --session <SID> --script scripts/eda/pcb_net_length_report.js
const cfg = typeof __LEN_CFG__ !== 'undefined' ? __LEN_CFG__ : {};
const topN = Number(cfg.topN || 25);

const MIL_TO_MM = 0.0254;
const stats = {};

function ensureNet(net) {
  const key = (net || 'NO_NET').trim() || 'NO_NET';
  if (!stats[key]) stats[key] = { net: key, lengthMm: 0, trackSegments: 0, viaCount: 0 };
  return stats[key];
}

const tracks = await eda.pcb_PrimitiveLine.getAll();
for (const t of tracks || []) {
  const net = typeof t.getState_Net === 'function' ? t.getState_Net() : (t.net || '');
  const sx = typeof t.getState_StartX === 'function' ? t.getState_StartX() : Number(t.startX || 0);
  const sy = typeof t.getState_StartY === 'function' ? t.getState_StartY() : Number(t.startY || 0);
  const ex = typeof t.getState_EndX === 'function' ? t.getState_EndX() : Number(t.endX || 0);
  const ey = typeof t.getState_EndY === 'function' ? t.getState_EndY() : Number(t.endY || 0);
  const lenMm = Math.hypot(ex - sx, ey - sy) * MIL_TO_MM;
  const rec = ensureNet(net);
  rec.lengthMm += lenMm;
  rec.trackSegments += 1;
}

const vias = await eda.pcb_PrimitiveVia.getAll();
for (const v of vias || []) {
  const net = typeof v.getState_Net === 'function' ? v.getState_Net() : (v.net || '');
  ensureNet(net).viaCount += 1;
}

const ranked = Object.values(stats)
  .map((r) => ({ ...r, lengthMm: Math.round(r.lengthMm * 100) / 100 }))
  .sort((a, b) => b.lengthMm - a.lengthMm);

return {
  ok: true,
  totalNets: ranked.length,
  totalTracks: (tracks || []).length,
  totalVias: (vias || []).length,
  topLongestNets: ranked.slice(0, topN),
};
