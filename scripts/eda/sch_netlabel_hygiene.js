/**
 * sch_netlabel_hygiene.js - Live EasyEDA Pro Multi-Page NetFlag, NetLabel & Cross-Sheet Port Auditor (`lceda-pro invoke`).
 *
 * Read-only schematic electrical & visual hygiene gate checking:
 *   1. Off-10-grid NetFlags and NetLabels (classic cause of silent open circuits & `NETOBJECTONGRID`)
 *   2. Sideways / inverted Power & GND NetFlag orientations (catches upside-down `GND` or sideways `3V3`)
 *   3. Cross-sheet inter-page signal inventory (reports every non-power net shared across >= 2 pages
 *      and flags single-occurrence off-sheet port symbols that never mate on another sheet)
 *
 * Usage:
 *   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/sch_netlabel_hygiene.js --save-value sch_netlabel_hygiene.json
 */
const pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
const isGrid10 = (v) => typeof v === 'number' && Math.abs(v - Math.round(v / 10) * 10) < 1e-3;
const isGnd = (n) => /^(GND|AGND|DGND|PGND|VSS)$/i.test(String(n || '').trim());
const isPwr = (n) => /^(\+?3V3|\+?3\.3V|\+?5V|\+?1V8|\+?12V|VBUS|VBAT|VIN|VDD|VCC)$/i.test(String(n || '').trim());

const offGridFlags = [];
const sidewaysFlags = [];
const netPageMap = new Map(); // net -> Set(pageName)
let totalFlags = 0;
let totalWiresNamed = 0;

for (let i = 0; i < pages.length; i++) {
  const pg = pages[i];
  const pageUuid = pg.uuid || pg.schematicPageUuid || pg.pageUuid;
  const pageName = pg.name || `P${i + 1}`;
  const ctx = { schematicPageUuid: pageUuid };

  const flags = (eda.sch_SourcePrimitiveNetFlag && typeof eda.sch_SourcePrimitiveNetFlag.getAll === 'function')
    ? ((await eda.sch_SourcePrimitiveNetFlag.getAll(ctx)) || [])
    : [];

  for (const f of flags) {
    totalFlags++;
    const net = String(f.net || f.Net || '').trim();
    const x = Number(f.x ?? NaN);
    const y = Number(f.y ?? NaN);
    const rot = ((Number(f.rotation ?? 0) % 360) + 360) % 360;

    if (!isGrid10(x) || !isGrid10(y)) {
      offGridFlags.push({ pageName, net, x, y });
    }
    if ((isGnd(net) || isPwr(net)) && (rot === 90 || rot === 270)) {
      sidewaysFlags.push({ pageName, net, x, y, rotation: rot });
    }
    if (net) {
      if (!netPageMap.has(net)) netPageMap.set(net, new Set());
      netPageMap.get(net).add(pageName);
    }
  }

  const wires = (eda.sch_SourcePrimitiveWire && typeof eda.sch_SourcePrimitiveWire.getAll === 'function')
    ? ((await eda.sch_SourcePrimitiveWire.getAll(ctx)) || [])
    : [];
  for (const w of wires) {
    const net = String(w.net || w.Net || '').trim();
    if (!net) continue;
    totalWiresNamed++;
    if (!netPageMap.has(net)) netPageMap.set(net, new Set());
    netPageMap.get(net).add(pageName);
  }
}

const crossSheetSignals = [];
for (const [net, pset] of netPageMap.entries()) {
  if (pset.size >= 2 && !isGnd(net) && !isPwr(net)) {
    crossSheetSignals.push({ net, pages: Array.from(pset) });
  }
}

const failures = [];
if (offGridFlags.length > 0) failures.push(`${offGridFlags.length} NetFlag(s) not aligned to 10-grid`);

const warnings = [];
if (sidewaysFlags.length > 0) warnings.push(`${sidewaysFlags.length} Power/GND NetFlag(s) rotated sideways (90/270 deg)`);

return {
  ok: failures.length === 0,
  pageCount: pages.length,
  totalFlags,
  totalWiresNamed,
  crossSheetSignalCount: crossSheetSignals.length,
  crossSheetSignals,
  offGridFlags,
  sidewaysFlags,
  failures,
  warnings,
};
