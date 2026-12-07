// Read-only live EasyEDA Pro intra-module real-wire connectivity auditor.
// Verifies that components inside the same functional block rectangle sharing a net
// are physically connected by continuous WIRE geometry (not disconnected floating stubs).
// Invoked via: python scripts/eda_invoke.py run --session <SID> --script scripts/eda/sch_intra_module_wire_audit.js
const snap10 = (v) => Math.round(Number(v) / 10) * 10;
const ptKey = (x, y) => `${snap10(x)},${snap10(y)}`;

const rects = (await eda.sch_SourcePrimitiveRectangle?.getAll?.()) || [];
const blocks = rects.map((r, idx) => {
  const x = Number(r.topLeftX ?? r.x ?? 0);
  const w = Number(r.width ?? 0);
  const h = Number(r.height ?? 0);
  const topY = Number(r.topLeftY ?? r.y ?? 0);
  return { id: `BLK_${idx + 1}`, x1: x, x2: x + w, y1: topY - h, y2: topY };
});

// Build wire endpoint graph per net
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
    const a = ptKey(s[0], s[1]);
    const b = ptKey(s[2], s[3]);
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
    if (cx >= b.x1 && cx <= b.x2 && cy >= b.y1 && cy <= b.y2) {
      blk = b.id;
      break;
    }
  }
  const geom = await eda.sch_SourcePin?.getGeometry?.({ primitiveId: pid });
  const pins = Array.isArray(geom) ? geom : (geom?.pins || []);
  for (const p of pins) {
    const net = String(p.net || '').trim();
    if (!net) continue;
    const pk = ptKey(p.x ?? p.endX ?? cx, p.y ?? p.endY ?? cy);
    const key = `${blk}:::${net}`;
    if (!blockNetPins[key]) blockNetPins[key] = [];
    blockNetPins[key].push({ ref: `${des}.${p.pinNumber || p.number || ''}`, pt: pk, net, blk });
  }
}

let totalIntra = 0;
let realWired = 0;
const disconnected = [];

for (const items of Object.values(blockNetPins)) {
  if (items.length < 2) continue;
  totalIntra++;
  const adj = adjByNet[items[0].net] || new Map();
  // BFS from first pin point
  const visited = new Set([items[0].pt]);
  const q = [items[0].pt];
  while (q.length) {
    const cur = q.shift();
    for (const nxt of (adj.get(cur) || [])) {
      if (!visited.has(nxt)) {
        visited.add(nxt);
        q.push(nxt);
      }
    }
  }
  const allReached = items.every((it) => visited.has(it.pt));
  if (allReached) {
    realWired++;
  } else {
    disconnected.push({
      block: items[0].blk,
      net: items[0].net,
      pins: items.map((it) => it.ref),
    });
  }
}

const coveragePct = totalIntra === 0 ? 100 : Math.round((realWired / totalIntra) * 1000) / 10;
return {
  ok: disconnected.length === 0,
  blocksDetected: blocks.length,
  totalIntraModuleNets: totalIntra,
  realWiredNets: realWired,
  coveragePct,
  disconnectedIslands: disconnected,
};
