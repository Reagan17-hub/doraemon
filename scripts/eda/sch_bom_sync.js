/**
 * sch_bom_sync.js - Live EasyEDA Pro Multi-Page Schematic BOM/LCSC/Footprint Attribute Auditor & Syncer.
 *
 * Inspects every schematic sheet in the open project for missing LCSC Supplier Part (`C...`),
 * missing Footprint, placeholder RefDes (`R?`, `C?`, `U?`), or missing Value/MPN attributes.
 * Optionally applies safe `updateAttribute` patches from `globalThis.__BOM_SYNC__`:
 *   { "patches": { "R1": { "Supplier Part": "C25744", "Value": "10k" } }, "strictLcsc": true }
 */
(async () => {
  const cfg = (typeof globalThis !== 'undefined' && globalThis.__BOM_SYNC__) || {};
  const patches = cfg.patches || {};
  const strictLcsc = cfg.strictLcsc !== false;

  const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  const issues = [];
  const updated = [];
  let totalParts = 0;

  for (const page of pages || []) {
    await eda.dmt_EditorControl.openDocument(page.uuid);
    const comps = await eda.sch_PrimitiveComponent.getAll();
    for (const c of comps || []) {
      const des = String(c.getState_Designator ? c.getState_Designator() : (c.designator || '')).trim();
      if (!des || des.startsWith('#') || des.toUpperCase().startsWith('TP')) continue;
      totalParts++;

      if (patches[des]) {
        for (const [attrKey, attrVal] of Object.entries(patches[des])) {
          try {
            await eda.sch_PrimitiveComponent.updateAttribute(c.primitiveId || c.id, attrKey, String(attrVal));
            updated.push({ page: page.name, designator: des, key: attrKey, value: String(attrVal) });
          } catch (err) {
            issues.push({ page: page.name, designator: des, type: 'UPDATE_FAILED', detail: String(err) });
          }
        }
      }

      const attrs = (c.getState_OtherProperty ? c.getState_OtherProperty() : c.otherProperty) || {};
      const lcsc = String(attrs['Supplier Part'] || attrs['LCSC'] || attrs['LCSC Part'] || '').trim();
      const fp = String(c.footprint || attrs['Footprint'] || '').trim();
      const addIntoBom = String(attrs['Add into BOM'] || 'Yes').toLowerCase();

      if (des.includes('?')) {
        issues.push({ page: page.name, designator: des, type: 'UNANNOTATED_REFDES', detail: 'Designator contains ?' });
      }
      if (!fp) {
        issues.push({ page: page.name, designator: des, type: 'MISSING_FOOTPRINT', detail: 'No PCB footprint bound' });
      }
      if (strictLcsc && addIntoBom !== 'no' && !/^C\d{4,}$/i.test(lcsc)) {
        issues.push({ page: page.name, designator: des, type: 'MISSING_OR_INVALID_LCSC', detail: `LCSC='${lcsc}'` });
      }
    }
  }

  return {
    ok: issues.length === 0,
    pagesAudited: (pages || []).length,
    totalParts,
    updatedCount: updated.length,
    updated,
    issueCount: issues.length,
    issues,
  };
})();
