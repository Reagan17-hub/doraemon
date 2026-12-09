/**
 * verify_sch_grid.js - Pre-DRC schematic hygiene & 10-grid parity checker for `lceda-pro invoke`.
 *
 * Scans every schematic page to catch the top 3 EasyEDA Pro CLI schematic pitfalls early:
 *   1. Off-10-grid pins (`x % 10 !== 0 || y % 10 !== 0`, cause of `NETOBJECTONGRID`).
 *   2. Missing or pseudo (`C99*`) LCSC `Supplier Part` C-numbers.
 *   3. Stripped Device/Footprint bindings (v4.1.126 `update()` pitfall).
 */
const pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
const offGridPins = [];
const uncheckedComponents = [];
const missingLcsc = [];
const missingFootprint = [];
let totalComponents = 0;
let totalPinsChecked = 0;

const isMultipleOf10 = (v) => typeof v === 'number' && Math.abs(v - Math.round(v / 10) * 10) < 1e-3;

for (let i = 0; i < pages.length; i++) {
  const pg = pages[i];
  const pageUuid = pg.uuid || pg.schematicPageUuid || pg.pageUuid;
  const pageName = pg.name || `P${i + 1}`;
  const ctx = { schematicPageUuid: pageUuid };

  const comps = (await eda.sch_SourcePrimitiveComponent.getAll(ctx)) || [];
  for (const c of comps) {
    totalComponents++;
    const pid = c.primitiveId || c.id || '';
    const des = c.designator || c.Designator || pid;
    const lcsc = String(c.supplierPart || c['Supplier Part'] || '').trim();
    const fp = String(c.footprint || c.Footprint || c.footprintName || '').trim();

    if (!lcsc || !lcsc.toUpperCase().startsWith('C') || lcsc.toUpperCase().startsWith('C99')) {
      missingLcsc.push({ pageName, designator: des, lcsc });
    }
    if (!fp) {
      missingFootprint.push({ pageName, designator: des });
    }

    if (eda.sch_SourcePin && typeof eda.sch_SourcePin.getGeometry === 'function') {
      try {
        const geom = await eda.sch_SourcePin.getGeometry({ ...ctx, primitiveId: pid });
        const pins = Array.isArray(geom) ? geom : (geom?.pins || []);
        if (!Array.isArray(pins) || pins.length === 0) {
          uncheckedComponents.push({ pageName, designator: des, reason: 'No pin geometry returned' });
          continue;
        }
        for (const pin of pins) {
          totalPinsChecked++;
          const px = pin.x ?? pin.endX;
          const py = pin.y ?? pin.endY;
          if (!isMultipleOf10(px) || !isMultipleOf10(py)) {
            offGridPins.push({
              pageName,
              designator: des,
              pin: pin.pinNumber || pin.number || pin.name || '',
              x: px,
              y: py,
            });
          }
        }
      } catch (error) {
        uncheckedComponents.push({ pageName, designator: des, reason: String(error) });
      }
    } else {
      uncheckedComponents.push({ pageName, designator: des, reason: 'Pin geometry API unavailable' });
    }
  }
}

const gridCheckComplete = totalPinsChecked > 0 && uncheckedComponents.length === 0;
const ok = gridCheckComplete && offGridPins.length === 0 && missingLcsc.length === 0 && missingFootprint.length === 0;
return {
  ok,
  gridCheckComplete,
  uncheckedComponentCount: uncheckedComponents.length,
  uncheckedComponents: uncheckedComponents.slice(0, 30),
  pageCount: pages.length,
  totalComponents,
  totalPinsChecked,
  offGridPinCount: offGridPins.length,
  offGridPins: offGridPins.slice(0, 30),
  missingLcscCount: missingLcsc.length,
  missingLcsc: missingLcsc.slice(0, 30),
  missingFootprintCount: missingFootprint.length,
  missingFootprint: missingFootprint.slice(0, 30),
};
