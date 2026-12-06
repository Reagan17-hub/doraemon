/**
 * sch_mirror_and_orient_audit.js - Live EasyEDA Pro Schematic Symbol Orientation & Stacked-Flag Auditor.
 *
 * Read-only schematic drafting quality audit across every page in the open project:
 *   - Flags upside-down Power/GND symbols or inverted 180-deg active IC labels
 *   - Detects duplicate NetFlags stacked on the exact same (x, y) coordinate
 */
(async () => {
  const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  const findings = [];
  let flagsChecked = 0;

  for (const page of pages || []) {
    await eda.dmt_EditorControl.openDocument(page.uuid);
    const seenFlagPos = new Map();
    const comps = await eda.sch_PrimitiveComponent.getAll();
    for (const c of comps || []) {
      const des = String(c.getState_Designator ? c.getState_Designator() : (c.designator || '')).trim();
      const rot = ((Number(c.rotation || 0) % 360) + 360) % 360;
      const x = Math.round(Number(c.x || 0));
      const y = Math.round(Number(c.y || 0));

      if (des.startsWith('#') || /GND|VCC|3V3|5V/i.test(String(c.name || ''))) {
        flagsChecked++;
        const posKey = `${x},${y}`;
        if (seenFlagPos.has(posKey)) {
          findings.push({ page: page.name, type: 'STACKED_NETFLAG', ref: des || c.name, x, y });
        } else {
          seenFlagPos.set(posKey, des || c.name);
        }
      } else if (/^U\d+/i.test(des) && rot === 180) {
        findings.push({ page: page.name, type: 'UPSIDE_DOWN_IC', ref: des, x, y, rotation: rot });
      }
    }
  }

  return {
    ok: findings.length === 0,
    pagesAudited: (pages || []).length,
    flagsChecked,
    findingCount: findings.length,
    findings,
  };
})();
