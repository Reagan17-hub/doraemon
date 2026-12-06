/**
 * sch_dnp_and_bom_attrs.js - Safe EasyEDA Pro Schematic DNP (Do Not Populate) & BOM Attribute Syncer (`lceda-pro invoke`).
 *
 * Consumes `globalThis.__SCH_VARIANT_CFG__` (emitted by `scripts/sch_variant_gen.py`) and safely
 * updates `Add into BOM` / `Convert to PCB` / `Value` attributes across all schematic pages using
 * `updateAttribute()` ONLY (never raw `update()`, avoiding v4.1.x footprint stripping).
 *
 * Usage:
 *   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/sch_dnp_and_bom_attrs.js \
 *     --config-var __SCH_VARIANT_CFG__ --config-file variants/dnp_config_PROD_LITE.json
 */
const cfg = globalThis.__SCH_VARIANT_CFG__ || {};
const variant = String(cfg.variant || 'CUSTOM');
const dnpSet = new Set((cfg.dnpDesignators || []).map((x) => String(x).trim()));
const valueOverrides = cfg.valueOverrides || {};
const resetNonDnpToBom = cfg.resetNonDnpToBom === true;

const pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
const appliedDnp = [];
const appliedValues = [];
const errors = [];

for (let i = 0; i < pages.length; i++) {
  const pg = pages[i];
  const pageUuid = pg.uuid || pg.schematicPageUuid || pg.pageUuid;
  const pageName = pg.name || `P${i + 1}`;
  const ctx = { schematicPageUuid: pageUuid };

  const comps = (eda.sch_SourcePrimitiveComponent && typeof eda.sch_SourcePrimitiveComponent.getAll === 'function')
    ? ((await eda.sch_SourcePrimitiveComponent.getAll(ctx)) || [])
    : [];

  for (const c of comps) {
    const pid = c.primitiveId || c.id || '';
    const des = String(c.designator || c.Designator || '').trim();
    if (!des || !pid) continue;

    if (dnpSet.has(des)) {
      try {
        await eda.sch_SourcePrimitiveComponent.updateAttribute({ ...ctx, primitiveId: pid, key: 'Add into BOM', value: 'No' });
        await eda.sch_SourcePrimitiveComponent.updateAttribute({ ...ctx, primitiveId: pid, key: 'Convert to PCB', value: 'Yes' });
        appliedDnp.push({ pageName, designator: des });
      } catch (err) {
        errors.push(`Failed to mark ${des} as DNP on ${pageName}: ${String(err)}`);
      }
    } else if (resetNonDnpToBom) {
      try {
        await eda.sch_SourcePrimitiveComponent.updateAttribute({ ...ctx, primitiveId: pid, key: 'Add into BOM', value: 'Yes' });
      } catch (_) {}
    }

    if (Object.prototype.hasOwnProperty.call(valueOverrides, des)) {
      const newVal = String(valueOverrides[des]);
      try {
        await eda.sch_SourcePrimitiveComponent.updateAttribute({ ...ctx, primitiveId: pid, key: 'Value', value: newVal });
        appliedValues.push({ pageName, designator: des, value: newVal });
      } catch (err) {
        errors.push(`Failed to set Value='${newVal}' on ${des}: ${String(err)}`);
      }
    }
  }
}

if (typeof eda.sch_Document?.save === 'function') {
  await eda.sch_Document.save();
}

return {
  ok: errors.length === 0,
  variant,
  dnpRequested: dnpSet.size,
  dnpAppliedCount: appliedDnp.length,
  valueOverridesAppliedCount: appliedValues.length,
  appliedDnp,
  appliedValues,
  errors,
};
