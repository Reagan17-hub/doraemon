// @eda-invoke pcb
/**
 * audit_pcb_rules.js - Read-only pre-export live PCB copper, via, ratline & categorized DRC
 * auditor for `lceda-pro invoke`.
 *
 * Inspects the active PCB document right before Gerber export to report:
 *   1. Track counts by copper layer (flags any illegal signal tracks on In1=15 / In2=16)
 *   2. Min track width (mil) and min via hole / outer diameter (mil) against JLC standard rules
 *   3. Exact unrouted ratline count (`getRatlines()`)
 *   4. Detailed PCB DRC violations grouped by rule category (`Safe Spacing`, `Unconnected`, etc.)
 *
 * Usage:
 *   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/audit_pcb_rules.js --save-value pcb_rules_audit.json
 */
const cfg = globalThis.__PCB_AUDIT_CFG__ || {};
const target = await pinnedPcb(cfg);
const MIN_VIA_HOLE_MIL = Number(cfg.minViaHoleMil ?? 11.5);
const MIN_VIA_DIA_MIL = Number(cfg.minViaDiaMil ?? 19.5);
const MIN_TRACK_MIL = Number(cfg.minTrackMil ?? 4.8);
const FORBID_INNER_TRACKS = cfg.forbidInnerTracks !== false;

const lines = (await eda.pcb_PrimitiveLine.getAll()) || [];
const tracksByLayer = {};
let minTrackWidthMil = Infinity;

for (const ln of lines) {
  const lid = Number(typeof ln.getState_Layer === 'function' ? ln.getState_Layer() : ln.layer);
  if (lid === 1 || lid === 2 || (lid >= 15 && lid <= 46)) {
    tracksByLayer[lid] = (tracksByLayer[lid] || 0) + 1;
    const w = Number(typeof ln.getState_LineWidth === 'function' ? ln.getState_LineWidth() : (ln.lineWidth ?? ln.width ?? 0));
    if (w > 0 && w < minTrackWidthMil) minTrackWidthMil = w;
  }
}

const innerSignalTrackCount = Object.entries(tracksByLayer)
  .filter(([k]) => Number(k) >= 15 && Number(k) <= 46)
  .reduce((acc, [, v]) => acc + v, 0);

const vias = (eda.pcb_PrimitiveVia && typeof eda.pcb_PrimitiveVia.getAll === 'function')
  ? ((await eda.pcb_PrimitiveVia.getAll()) || [])
  : [];
let minViaHoleMil = Infinity;
let minViaDiaMil = Infinity;

for (const v of vias) {
  const h = Number(typeof v.getState_HoleDiameter === 'function' ? v.getState_HoleDiameter() : (v.holeDiameter ?? 0));
  const d = Number(typeof v.getState_Diameter === 'function' ? v.getState_Diameter() : (v.diameter ?? 0));
  if (h > 0 && h < minViaHoleMil) minViaHoleMil = h;
  if (d > 0 && d < minViaDiaMil) minViaDiaMil = d;
}

let ratlinesCount = null;
try {
  ratlinesCount = (await readRatlines()).length;
} catch (_) {
  ratlinesCount = null;
}

const drcPass = await eda.pcb_Drc.check(true, false, false);
const drcDet = await eda.pcb_Drc.checkDetailed();
const drcByType = {};
const items = drcDet?.list || drcDet?.items || drcDet?.violations || [];
if (Array.isArray(items)) {
  for (const it of items) {
    const cat = String(it.ruleType || it.type || it.errorType || it.name || 'Other');
    drcByType[cat] = (drcByType[cat] || 0) + 1;
  }
}

const pours = (eda.pcb_PrimitivePour && typeof eda.pcb_PrimitivePour.getAll === 'function')
  ? ((await eda.pcb_PrimitivePour.getAll()) || [])
  : [];
const poursByLayer = {};
for (const p of pours) {
  const lid = Number(typeof p.getState_Layer === 'function' ? p.getState_Layer() : p.layer);
  poursByLayer[lid] = (poursByLayer[lid] || 0) + 1;
}

const failures = [];
if (cfg.requirePours !== false && pours.length === 0) {
  failures.push('PCB has 0 real copper pours (run scripts/eda/pcb_pour_planes.js)');
}
if (FORBID_INNER_TRACKS && innerSignalTrackCount > 0) {
  failures.push(`Inner plane layers contain ${innerSignalTrackCount} signal track(s)`);
}
if (Number.isFinite(minTrackWidthMil) && minTrackWidthMil < MIN_TRACK_MIL) {
  failures.push(`Min copper track width ${minTrackWidthMil.toFixed(2)}mil < ${MIN_TRACK_MIL}mil`);
}
if (Number.isFinite(minViaHoleMil) && minViaHoleMil < MIN_VIA_HOLE_MIL) {
  failures.push(`Min via drill ${minViaHoleMil.toFixed(2)}mil < ${MIN_VIA_HOLE_MIL}mil`);
}
if (Number.isFinite(minViaDiaMil) && minViaDiaMil < MIN_VIA_DIA_MIL) {
  failures.push(`Min via outer diameter ${minViaDiaMil.toFixed(2)}mil < ${MIN_VIA_DIA_MIL}mil`);
}
if (ratlinesCount === null) {
  failures.push('Could not verify unrouted ratlines');
} else if (ratlinesCount > 0) {
  failures.push(`${ratlinesCount} unrouted ratline(s) remain`);
}
if (!cleanPcbDrc(drcPass, drcDet)) {
  failures.push(`PCB DRC not clean (totalCount=${drcDet?.totalCount ?? 'unknown'})`);
}

await target.verify();
return {
  ...target.scope, ok: failures.length === 0,
  tracksByLayer,
  innerSignalTrackCount,
  minTrackWidthMil: Number.isFinite(minTrackWidthMil) ? Math.round(minTrackWidthMil * 100) / 100 : null,
  viaCount: vias.length,
  pourCount: pours.length,
  poursByLayer,
  minViaHoleMil: Number.isFinite(minViaHoleMil) ? Math.round(minViaHoleMil * 100) / 100 : null,
  minViaDiaMil: Number.isFinite(minViaDiaMil) ? Math.round(minViaDiaMil * 100) / 100 : null,
  ratlinesCount,
  drc: {
    passed: cleanPcbDrc(drcPass, drcDet), state: drcDet?.state, failedItems: drcDet?.failedItems,
    totalCount: drcDet?.totalCount ?? null,
    errorCount: drcDet?.errorCount ?? null,
    warningCount: drcDet?.warningCount ?? null,
    byCategory: drcByType,
  },
  failures,
};
