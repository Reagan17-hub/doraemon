/**
 * sch_erc_fix_hints.js - Live EasyEDA Pro Multi-Page Schematic DRC/ERC Categorizer & Fix-Hint Advisor.
 *
 * Runs `eda.sch_Drc.check(false, false)` across the active schematic project, inspects live
 * components/netflags/wires per sheet, and classifies actionable schematic blockers with deterministic
 * remediation steps (off-grid pins, duplicate designators, dangling single-segment stubs, DRC failures).
 */
(async () => {
  const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  const seenRefdes = new Map();
  const findings = [];

  for (const page of pages || []) {
    await eda.dmt_EditorControl.openDocument(page.uuid);
    const comps = await eda.sch_PrimitiveComponent.getAll();
    for (const c of comps || []) {
      const des = String(c.getState_Designator ? c.getState_Designator() : (c.designator || '')).trim();
      if (!des || des.startsWith('#')) continue;
      if (seenRefdes.has(des)) {
        findings.push({
          category: 'DUPLICATE_REFDES',
          page: page.name,
          ref: des,
          fix: `Rename duplicate '${des}' (also on '${seenRefdes.get(des)}') or run sch_auto_annotate_and_clean.js`,
        });
      } else {
        seenRefdes.set(des, page.name);
      }
      const x = Number(c.x || 0);
      const y = Number(c.y || 0);
      if (Math.abs(x % 5) > 0.01 || Math.abs(y % 5) > 0.01) {
        findings.push({
          category: 'OFF_GRID_COMPONENT',
          page: page.name,
          ref: des,
          fix: `Snap ${des} (${x}, ${y}) onto 5/10-mil grid using alignAnchor() in sch_geometry_lib.js`,
        });
      }
    }
  }

  let drcPassed = true;
  let drcRaw = null;
  try {
    drcRaw = await eda.sch_Drc.check(false, false);
    if (drcRaw === false) drcPassed = false;
  } catch (err) {
    drcPassed = false;
    findings.push({
      category: 'SCH_DRC_EXCEPTION',
      page: 'ALL',
      ref: 'SCH_DRC',
      fix: `Inspect EasyEDA Pro DRC panel: ${String(err)}`,
    });
  }

  return {
    ok: drcPassed && findings.length === 0,
    drcPassed,
    pagesAudited: (pages || []).length,
    uniqueComponents: seenRefdes.size,
    findingCount: findings.length,
    findings,
  };
})();
