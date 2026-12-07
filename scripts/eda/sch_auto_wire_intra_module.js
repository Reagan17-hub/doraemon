// Live EasyEDA Pro intra-module real-wire auto-repairer.
// Finds any same-block, same-net component pins not yet physically joined by continuous WIRE
// geometry and connects them with ONE unified T-junction-split orthogonal WIRE group per net.
// Invoked via: python scripts/eda_invoke.py run --session <SID> --script scripts/eda/sch_auto_wire_intra_module.js
const cfg = typeof __AUTO_WIRE_CFG__ !== 'undefined' ? __AUTO_WIRE_CFG__ : {};
const dryRun = Boolean(cfg.dryRun);

const snap10 = (v) => Math.round(Number(v) / 10) * 10;
const ptKey = (x, y) => `${snap10(x)},${snap10(y)}`;

const splitTjunctionSegs = (rawSegs) => {
  const pts = [];
  for (const s of rawSegs) {
    pts.push([snap10(s[0]), snap10(s[1])], [snap10(s[2]), snap10(s[3])]);
  }
  const out = [];
  const seen = new Set();
  for (const s of rawSegs) {
    const x1 = snap10(s[0]), y1 = snap10(s[1]), x2 = snap10(s[2]), y2 = snap10(s[3]);
    if (x1 === x2 && y1 === y2) continue;
    if (y1 === y2) {
      const lo = Math.min(x1, x2), hi = Math.max(x1, x2);
      const sp = Array.from(new Set([lo, hi, ...pts.filter((p) => p[1] === y1 && p[0] > lo && p[0] < hi).map((p) => p[0])])).sort((a, b) => a - b);
      for (let i = 0; i + 1 < sp.length; i++) {
        const k = `H:${sp[i]},${y1},${sp[i + 1]},${y1}`;
        if (!seen.has(k)) { seen.add(k); out.push([sp[i], y1, sp[i + 1], y1]); }
      }
    } else if (x1 === x2) {
      const lo = Math.min(y1, y2), hi = Math.max(y1, y2);
      const sp = Array.from(new Set([lo, hi, ...pts.filter((p) => p[0] === x1 && p[1] > lo && p[1] < hi).map((p) => p[1])])).sort((a, b) => a - b);
      for (let i = 0; i + 1 < sp.length; i++) {
        const k = `V:${x1},${sp[i]},${x1},${sp[i + 1]}`;
        if (!seen.has(k)) { seen.add(k); out.push([x1, sp[i], x1, sp[i + 1]]); }
      }
    } else {
      out.push([x1, y1, x2, y2]);
    }
  }
  return out;
};

const rects = (await eda.sch_SourcePrimitiveRectangle?.getAll?.()) || [];
const blocks = rects.map((r, idx) => {
  const x = Number(r.topLeftX ?? r.x ?? 0);
  const w = Number(r.width ?? 0);
  const h = Number(r.height ?? 0);
  const topY = Number(r.topLeftY ?? r.y ?? 0);
  return { id: `BLK_${idx + 1}`, x1: x, x2: x + w, y1: topY - h, y2: topY };
});

const adjByNet = {};
const wires = (await eda.sch_SourcePrimitiveWire?.getAll?.()) || [];
for (const w of wires) {
  const net = String(w.net || w.getState_Net?.() || '').trim();
  const lines = Array.isArray(w.line) ? w.line : (Array.isArray(w.getState_Line?.()) ? w.getState_Line() : []);
  if (!net || !lines.length) continue;
  if (!adjByNet[net]) adjByNet[net] = new Map();
  const adj = adjByNet[net];
  const segs = Array.isArray(lines[0]) ? lines : [lines];
  for (const s of segs) {
    if (!Array.isArray(s) || s.length < 4) continue;
    const a = ptKey(s[0], s[1]), b = ptKey(s[2], s[3]);
    if (!adj.has(a)) adj.set(a, new Set());
    if (!adj.has(b)) adj.set(b, new Set());
    adj.get(a).add(b);
    adj.get(b).add(a);
  }
}

const comps = (await eda.sch_SourcePrimitiveComponent?.getAll?.()) || [];
const blockNetPins = {};
for (const c of comps) {
  const des = String(c.designator || c.getState_Designator?.() || '').trim();
  const cx = Number(c.x ?? c.getState_X?.() ?? 0);
  const cy = Number(c.y ?? c.getState_Y?.() ?? 0);
  const pid = c.primitiveId || c.getState_PrimitiveId?.() || '';
  if (!des || !pid) continue;
  let blk = '__SHEET__';
  for (const b of blocks) {
    if (cx >= b.x1 && cx <= b.x2 && cy >= b.y1 && cy <= b.y2) { blk = b.id; break; }
  }
  const geom = await eda.sch_SourcePin?.getGeometry?.({ primitiveId: pid });
  const pins = Array.isArray(geom) ? geom : (geom?.pins || []);
  for (const p of pins) {
    const net = String(p.net || '').trim();
    if (!net) continue;
    const px = snap10(p.x ?? p.endX ?? cx);
    const py = snap10(p.y ?? p.endY ?? cy);
    const key = `${blk}:::${net}`;
    if (!blockNetPins[key]) blockNetPins[key] = [];
    blockNetPins[key].push({ ref: `${des}.${p.pinNumber || p.number || ''}`, x: px, y: py, pt: ptKey(px, py), net, blk });
  }
}

const repaired = [];
for (const items of Object.values(blockNetPins)) {
  if (items.length < 2) continue;
  const net = items[0].net;
  const adj = adjByNet[net] || new Map();
  const visited = new Set([items[0].pt]);
  const q = [items[0].pt];
  while (q.length) {
    const cur = q.shift();
    for (const nxt of (adj.get(cur) || [])) {
      if (!visited.has(nxt)) { visited.add(nxt); q.push(nxt); }
    }
  }
  if (items.every((it) => visited.has(it.pt))) continue;

  const sorted = items.slice().sort((a, b) => (a.x - b.x) || (a.y - b.y));
  const rawSegs = [];
  for (let i = 0; i + 1 < sorted.length; i++) {
    const a = sorted[i], b = sorted[i + 1];
    if (a.x === b.x || a.y === b.y) {
      rawSegs.push([a.x, a.y, b.x, b.y]);
    } else {
      rawSegs.push([a.x, a.y, b.x, a.y], [b.x, a.y, b.x, b.y]);
    }
  }
  const merged = splitTjunctionSegs(rawSegs);
  if (!dryRun && merged.length > 0 && eda.sch_SourcePrimitiveWire?.add) {
    await eda.sch_SourcePrimitiveWire.add({ line: merged, net });
  }
  repaired.push({ block: items[0].blk, net, pins: sorted.map((s) => s.ref), segmentsAdded: merged.length });
}

if (!dryRun && repaired.length > 0 && eda.sch_Document?.save) {
  await eda.sch_Document.save();
}

return {
  ok: true,
  dryRun,
  repairedNetsCount: repaired.length,
  repaired,
};
