/**
 * sch_auto_annotate_and_clean.js - Live EasyEDA Pro multi-page schematic hygiene, passive-label
 * declutter, designator integrity check & instant SCH DRC runner for `lceda-pro invoke`.
 *
 * Safe for EasyEDA Pro v4.1.x: strictly uses `updateAttribute()` (never raw `update()` that can
 * strip Device/Footprint bindings).
 *
 * Actions across all schematic pages:
 *   1. Detects unannotated (`*?`) and cross-page duplicate component designators
 *   2. Optionally hides verbose MPN `Name` text on dense passive arrays (`R*`, `C*`, `D*`, `L*`)
 *      to eliminate schematic label clutter while preserving `Designator` & `Value`
 *   3. Detects zero-length degenerate wires (`x1 === x2 && y1 === y2`)
 *   4. Executes `eda.sch_Drc.check(true, false, true)` and returns structured sign-off JSON
 *
 * Usage:
 *   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/sch_auto_annotate_and_clean.js --config-var __SCH_CLEAN_CFG__ --config-json '{"hidePassiveNames":true}' --save-value sch_clean.json
 */
const cfg = globalThis.__SCH_CLEAN_CFG__ || {};
const HIDE_PASSIVE_NAMES = cfg.hidePassiveNames !== false;
const PASSIVE_THRESHOLD = Number(cfg.passiveThreshold ?? 6);
const RUN_DRC = cfg.runDrc !== false;

const pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
const seenDesignators = new Map();
const duplicateDesignators = [];
const unannotatedDesignators = [];
const degenerateWires = [];
let hiddenNameCount = 0;
let totalComponents = 0;

for (let i = 0; i < pages.length; i++) {
  const pg = pages[i];
  const pageUuid = pg.uuid || pg.schematicPageUuid || pg.pageUuid;
  const pageName = pg.name || `P${i + 1}`;
  const ctx = { schematicPageUuid: pageUuid };

  const comps = (eda.sch_SourcePrimitiveComponent && typeof eda.sch_SourcePrimitiveComponent.getAll === 'function')
    ? ((await eda.sch_SourcePrimitiveComponent.getAll(ctx)) || [])
    : [];

  const passivesOnPage = comps.filter((c) => {
    const des = String(c.designator || c.Designator || '').trim();
    return /^(R|C|L|D)\d+/i.test(des);
  });

  for (const c of comps) {
    totalComponents++;
    const pid = c.primitiveId || c.id || '';
    const des = String(c.designator || c.Designator || '').trim();

    if (!des || des.includes('?')) {
      unannotatedDesignators.push({ pageName, primitiveId: pid, designator: des || '<EMPTY>' });
    } else if (seenDesignators.has(des)) {
      duplicateDesignators.push({ designator: des, firstPage: seenDesignators.get(des), duplicatePage: pageName });
    } else {
      seenDesignators.set(des, pageName);
    }

    // Safely declutter verbose MPN Name labels on dense passive pages
    if (
      HIDE_PASSIVE_NAMES &&
      passivesOnPage.length >= PASSIVE_THRESHOLD &&
      /^(R|C|L|D)\d+/i.test(des) &&
      eda.sch_SourcePrimitiveComponent &&
      typeof eda.sch_SourcePrimitiveComponent.updateAttribute === 'function'
    ) {
      try {
        await eda.sch_SourcePrimitiveComponent.updateAttribute({
          ...ctx,
          primitiveId: pid,
          key: 'Name',
          valueVisible: false,
        });
        hiddenNameCount++;
      } catch (_) {
        // Ignore components without explicit Name attribute
      }
    }
  }

  const wires = (eda.sch_SourcePrimitiveWire && typeof eda.sch_SourcePrimitiveWire.getAll === 'function')
    ? ((await eda.sch_SourcePrimitiveWire.getAll(ctx)) || [])
    : [];
  for (const w of wires) {
    const line = w.line || w.segments || [];
    const segs = Array.isArray(line[0]) ? line : (line.length >= 4 ? [line] : []);
    for (const seg of segs) {
      if (seg.length >= 4 && Math.hypot(Number(seg[2]) - Number(seg[0]), Number(seg[3]) - Number(seg[1])) < 1e-3) {
        degenerateWires.push({ pageName, primitiveId: w.primitiveId || w.id || '', net: w.net || '' });
      }
    }
  }
}

let drcPassed = true;
let drcViolationCount = 0;
if (RUN_DRC && eda.sch_Drc && typeof eda.sch_Drc.check === 'function') {
  try {
    const drcRes = await eda.sch_Drc.check(true, false, true);
    if (typeof drcRes === 'boolean') {
      drcPassed = drcRes;
      drcViolationCount = drcRes ? 0 : -1;
    } else if (drcRes && typeof drcRes === 'object') {
      drcViolationCount = Number(drcRes.violationCount ?? drcRes.totalCount ?? 0);
      drcPassed = Boolean(drcRes.passed ?? drcRes.drcPassed ?? drcViolationCount === 0);
    }
  } catch (_) {
    drcPassed = false;
    drcViolationCount = -1;
  }
}

const failures = [];
if (unannotatedDesignators.length > 0) failures.push(`${unannotatedDesignators.length} unannotated (*?) designator(s)`);
if (duplicateDesignators.length > 0) failures.push(`${duplicateDesignators.length} cross-page duplicate designator(s)`);
if (degenerateWires.length > 0) failures.push(`${degenerateWires.length} zero-length degenerate wire(s)`);
if (RUN_DRC && !drcPassed) failures.push(`SCH DRC failed (violationCount=${drcViolationCount})`);

return {
  ok: failures.length === 0,
  pageCount: pages.length,
  totalComponents,
  hiddenPassiveNameCount: hiddenNameCount,
  unannotatedDesignators,
  duplicateDesignators,
  degenerateWires,
  drc: { ran: RUN_DRC, passed: drcPassed, violationCount: drcViolationCount },
  failures,
};
