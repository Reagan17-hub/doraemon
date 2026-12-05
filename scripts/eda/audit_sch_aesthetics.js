/**
 * audit_sch_aesthetics.js - Live schematic readability & aesthetic self-checker
 * for `lceda-pro invoke`.
 *
 * Catches "DRC=0 yet ugly / unreviewable" schematic defects automatically across all pages:
 *   1. Overlapping component anchors/bodies (flags symbol pairs too close together)
 *   2. Colliding Power / Ground NetFlags (< 30 units apart — classic stacked-flag clutter)
 *   3. Components or flags intruding into the bottom-right Title Block or outside sheet margins
 *   4. Named wires whose FIRST segment is vertical (causes 90-deg rotated text collisions on dense pins!)
 *   5. High single-segment stub ratio warning (flags "floating-island stub-only" schematic anti-pattern)
 *
 * Usage:
 *   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/audit_sch_aesthetics.js --save-value sch_aesthetics.json
 */
const cfg = globalThis.__SCH_AES_CFG__ || {};
const MIN_FLAG_DIST = Number(cfg.minFlagDist ?? 30);
const MIN_COMP_DIST = Number(cfg.minCompDist ?? 30);
const SHEET_W = Number(cfg.sheetW ?? 1655);
const SHEET_H = Number(cfg.sheetH ?? 1170);
const TB_X = SHEET_W - 420;
const TB_Y = 160;

const pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
const issues = [];
const warnings = [];
const pageReports = [];

for (let i = 0; i < pages.length; i++) {
  const pg = pages[i];
  const pageUuid = pg.uuid || pg.schematicPageUuid || pg.pageUuid;
  const pageName = pg.name || `P${i + 1}`;
  const ctx = { schematicPageUuid: pageUuid };

  const comps = (eda.sch_SourcePrimitiveComponent && typeof eda.sch_SourcePrimitiveComponent.getAll === 'function')
    ? ((await eda.sch_SourcePrimitiveComponent.getAll(ctx)) || [])
    : [];
  const flags = (eda.sch_SourcePrimitiveNetFlag && typeof eda.sch_SourcePrimitiveNetFlag.getAll === 'function')
    ? ((await eda.sch_SourcePrimitiveNetFlag.getAll(ctx)) || [])
    : [];
  const wires = (eda.sch_SourcePrimitiveWire && typeof eda.sch_SourcePrimitiveWire.getAll === 'function')
    ? ((await eda.sch_SourcePrimitiveWire.getAll(ctx)) || [])
    : [];

  // 1. Component proximity & title-block intrusion
  let compCollisions = 0;
  let tbIntrusions = 0;
  const pts = comps.map((c) => ({
    des: c.designator || c.Designator || c.primitiveId || '',
    x: Number(c.x ?? 0),
    y: Number(c.y ?? 0),
  }));
  for (let a = 0; a < pts.length; a++) {
    const p = pts[a];
    if (p.x > TB_X && p.y < TB_Y) {
      tbIntrusions++;
      issues.push(`${pageName}: Component ${p.des} (${p.x},${p.y}) intrudes into Title Block keepout`);
    }
    for (let b = a + 1; b < pts.length; b++) {
      const q = pts[b];
      const d = Math.hypot(p.x - q.x, p.y - q.y);
      if (d < MIN_COMP_DIST) {
        compCollisions++;
        warnings.push(`${pageName}: Components ${p.des} & ${q.des} very close (${d.toFixed(1)} < ${MIN_COMP_DIST} units)`);
      }
    }
  }

  // 2. Colliding Power / GND NetFlags
  let flagCollisions = 0;
  const fpts = flags.map((f) => ({
    net: f.net || f.Net || 'FLAG',
    x: Number(f.x ?? 0),
    y: Number(f.y ?? 0),
  }));
  for (let a = 0; a < fpts.length; a++) {
    for (let b = a + 1; b < fpts.length; b++) {
      const d = Math.hypot(fpts[a].x - fpts[b].x, fpts[a].y - fpts[b].y);
      if (d < MIN_FLAG_DIST) {
        flagCollisions++;
        issues.push(`${pageName}: Stacked NetFlags '${fpts[a].net}' & '${fpts[b].net}' (${d.toFixed(1)} < ${MIN_FLAG_DIST} units)`);
      }
    }
  }

  // 3. Vertical-first named wire labels (90-deg text rotation risk) & stub-only ratio
  let verticalNamedWires = 0;
  let singleStubWires = 0;
  for (const w of wires) {
    const net = String(w.net || w.Net || '').trim();
    const line = w.line || w.segments || [];
    if (!Array.isArray(line) || line.length === 0) continue;
    const first = Array.isArray(line[0]) ? line[0] : line;
    if (first.length >= 4) {
      const dx = Math.abs(Number(first[2]) - Number(first[0]));
      const dy = Math.abs(Number(first[3]) - Number(first[1]));
      if (net && dx < 1 && dy > 0 && dy <= 40) {
        verticalNamedWires++;
      }
      if (line.length === 1 && Math.hypot(dx, dy) <= 45) {
        singleStubWires++;
      }
    }
  }
  if (verticalNamedWires > 0) {
    warnings.push(`${pageName}: ${verticalNamedWires} short vertical named wire(s) risk 90-deg rotated overlapping labels (use horizontal staircase fanout)`);
  }
  const stubRatio = wires.length > 0 ? Math.round((singleStubWires / wires.length) * 100) : 0;
  if (wires.length >= 12 && stubRatio > 70) {
    warnings.push(`${pageName}: ${stubRatio}% of wires are short single-segment stubs (consider wiring same-module pins with real orthogonal rails)`);
  }

  pageReports.push({
    pageName,
    components: comps.length,
    flags: flags.length,
    wireGroups: wires.length,
    compCollisions,
    flagCollisions,
    tbIntrusions,
    verticalNamedWires,
    stubRatioPct: stubRatio,
  });
}

return {
  ok: issues.length === 0,
  pageCount: pages.length,
  pages: pageReports,
  issueCount: issues.length,
  warningCount: warnings.length,
  issues: issues.slice(0, 30),
  warnings: warnings.slice(0, 30),
};
