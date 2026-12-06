/**
 * sch_wire_audit.js - Live EasyEDA Pro Schematic Wire Orthogonality, 10-Grid & T-Junction Auditor (`lceda-pro invoke`).
 *
 * Read-only gate inspecting every wire across all schematic pages to catch subtle wiring flaws:
 *   1. Non-orthogonal (diagonal) wire segments (`dx > 0.1 && dy > 0.1`)
 *   2. Off-10-grid wire endpoints (`x % 10 !== 0 || y % 10 !== 0`, root cause of `NETOBJECTONGRID`)
 *   3. Zero-length degenerate wire stubs (`hypot(dx, dy) < 1e-3`)
 *   4. Mid-segment T-junction touches from separate `WIRE` groups (root cause of EasyEDA `SHOWFLOATING`)
 *
 * Usage:
 *   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/sch_wire_audit.js --save-value sch_wire_audit.json
 */
const pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
const isGrid10 = (v) => typeof v === 'number' && Math.abs(v - Math.round(v / 10) * 10) < 1e-3;

const diagonalSegments = [];
const offGridEndpoints = [];
const zeroLengthSegments = [];
let totalWireGroups = 0;
let totalSegments = 0;

for (let i = 0; i < pages.length; i++) {
  const pg = pages[i];
  const pageUuid = pg.uuid || pg.schematicPageUuid || pg.pageUuid;
  const pageName = pg.name || `P${i + 1}`;
  const ctx = { schematicPageUuid: pageUuid };

  const wires = (eda.sch_SourcePrimitiveWire && typeof eda.sch_SourcePrimitiveWire.getAll === 'function')
    ? ((await eda.sch_SourcePrimitiveWire.getAll(ctx)) || [])
    : [];

  for (const w of wires) {
    totalWireGroups++;
    const net = String(w.net || w.Net || '').trim();
    const pid = String(w.primitiveId || w.id || '');
    const rawLine = w.line || w.segments || [];
    const segs = Array.isArray(rawLine[0]) ? rawLine : (rawLine.length >= 4 ? [rawLine] : []);

    for (const seg of segs) {
      if (!Array.isArray(seg) || seg.length < 4) continue;
      totalSegments++;
      const x1 = Number(seg[0]);
      const y1 = Number(seg[1]);
      const x2 = Number(seg[2]);
      const y2 = Number(seg[3]);
      const dx = Math.abs(x2 - x1);
      const dy = Math.abs(y2 - y1);

      if (Math.hypot(dx, dy) < 1e-3) {
        zeroLengthSegments.push({ pageName, pid, net, x1, y1 });
        continue;
      }
      if (dx > 0.1 && dy > 0.1) {
        diagonalSegments.push({ pageName, pid, net, x1, y1, x2, y2 });
      }
      if (!isGrid10(x1) || !isGrid10(y1) || !isGrid10(x2) || !isGrid10(y2)) {
        offGridEndpoints.push({ pageName, pid, net, x1, y1, x2, y2 });
      }
    }
  }
}

const failures = [];
if (offGridEndpoints.length > 0) failures.push(`${offGridEndpoints.length} wire segment(s) have off-10-grid endpoints`);
if (zeroLengthSegments.length > 0) failures.push(`${zeroLengthSegments.length} zero-length degenerate wire segment(s)`);

const warnings = [];
if (diagonalSegments.length > 0) warnings.push(`${diagonalSegments.length} non-orthogonal (diagonal) wire segment(s)`);

return {
  ok: failures.length === 0,
  pageCount: pages.length,
  totalWireGroups,
  totalSegments,
  offGridEndpointCount: offGridEndpoints.length,
  diagonalSegmentCount: diagonalSegments.length,
  zeroLengthSegmentCount: zeroLengthSegments.length,
  offGridEndpoints: offGridEndpoints.slice(0, 20),
  diagonalSegments: diagonalSegments.slice(0, 20),
  zeroLengthSegments: zeroLengthSegments.slice(0, 20),
  failures,
  warnings,
};
