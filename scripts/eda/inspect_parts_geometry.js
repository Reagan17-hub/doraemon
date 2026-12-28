/**
 * inspect_parts_geometry.js - Phase 2.3 pre-placement symbol pinout & 10-grid parity inspector
 * for `lceda-pro invoke`.
 *
 * Queries `LIB_Device.getByLcscIds` + `LIB_Symbol.getGeometry` for every selected LCSC C-number
 * BEFORE drawing any schematic wire, returning exact pin numbers, names, relative (dx, dy),
 * footprint binding, and the required component anchor parity (`odd5` vs `even10`) so every
 * placed pin lands on an exact multiple of 10 (`0 NETOBJECTONGRID`).
 *
 * Configure via `eda_invoke.py`:
 *   python scripts/eda_invoke.py run --session <SID> --script scripts/eda/inspect_parts_geometry.js \
 *     --config-var __LCSC_IDS__ --config-json '["C3001172","C165948","C82942"]' --save-value parts_geom.json
 */
const rawCfg = globalThis.__LCSC_IDS__;
const lcscIds = Array.isArray(rawCfg) ? rawCfg : (rawCfg && Array.isArray(rawCfg.ids) ? rawCfg.ids : []);

if (lcscIds.length === 0) {
  return { ok: false, error: 'Provide globalThis.__LCSC_IDS__ = ["C3001172", ...] before invoking.' };
}

const classifyParity = (vals) => {
  if (!vals.length) return 'even10';
  let odd5 = 0;
  let even10 = 0;
  for (const v of vals) {
    const r = Math.abs(Math.round(v)) % 10;
    if (r === 5) odd5++;
    else if (r === 0) even10++;
  }
  if (odd5 > 0 && even10 === 0) return 'odd5';
  if (even10 > 0 && odd5 === 0) return 'even10';
  return 'mixed';
};

const ids = lcscIds.map(id => String(id).trim().toUpperCase());
if (ids.some(id => !/^C(?!99)[1-9][0-9]*$/.test(id)) || new Set(ids).size !== ids.length)
  return {ok: false, error: 'Expected unique LCSC product numbers'};
const devices = (await eda.lib_Device.getByLcscIds(ids, undefined, true)) || [];
const byLcsc = {};
for (const d of devices) {
  const code = String(d.otherProperty?.['Supplier Part'] || d.attributes?.['Supplier Part'] || d.lcscId || d.supplierPart || d.supplierId || '').trim().toUpperCase();
  if (code && byLcsc[code] && ['uuid', 'footprintUuid', 'symbolUuid'].some(k => byLcsc[code][k] !== d[k]))
    return {ok: false, error: 'Ambiguous part ' + code};
  if (code) byLcsc[code] = d;
}

const parts = [];
const missing = [];
const issues = [];

for (const rawId of lcscIds) {
  const code = String(rawId).toUpperCase().trim();
  const dev = byLcsc[code];
  if (!dev) {
    missing.push(code);
    continue;
  }

  let pins = [];
  let geometryError;
  let bodyBBox = null;
  const symUuid = dev.symbolUuid || (dev.symbol && dev.symbol.uuid) || null;
  const libUuid = dev.libraryUuid || 'lcsc';
  if (symUuid && eda.lib_Symbol && typeof eda.lib_Symbol.getGeometry === 'function') {
    try {
      const geom = await eda.lib_Symbol.getGeometry(symUuid, libUuid);
      bodyBBox = geom?.bodyBBox || geom?.bbox || null;
      const rawPins = geom?.pins || [];
      pins = rawPins.map((p) => ({
        pinNumber: String(p.pinNumber ?? p.number ?? ''),
        pinName: String(p.pinName ?? p.name ?? ''),
        electricalType: String(p.electricalType ?? p.pinType ?? p.direction ?? ''),
        dx: p.x ?? p.endX ?? null,
        dy: p.y ?? p.endY ?? null,
        side: p.side || p.direction || null,
      }));
    } catch (e) {
      geometryError = String(e);
    }
  }

  if (!pins.length || pins.some(p => !p.pinNumber || !Number.isFinite(p.dx) || !Number.isFinite(p.dy))) {
    issues.push({ lcsc: code, reason: geometryError || 'Missing pin numbers or coordinates' });
  }
  const footprintUuid = dev.footprintUuid || dev.footprint?.uuid;
  const footprintName = dev.footprintName || dev.footprint?.name || dev.footprint?.displayTitle;
  const attrs = dev.otherProperty || dev.attributes || {};
  const mpn = attrs['Manufacturer Part'] || dev.mpn;
  if (!dev.uuid || !mpn || !footprintUuid || !footprintName ||
      (dev.footprint?.uuid && dev.footprint.uuid !== footprintUuid))
    issues.push({ lcsc: code, reason: 'Verify device, MPN and footprint binding' });
  const dxs = pins.map((p) => p.dx);
  const dys = pins.map((p) => p.dy);
  parts.push({
    lcsc: code,
    name: dev.name || dev.mpn || '',
    deviceUuid: dev.uuid || '',
    libraryUuid: libUuid,
    symbolUuid: symUuid,
    footprintUuid: footprintUuid || '',
    footprintName: footprintName || '',
    mpn: mpn || '',
    manufacturer: attrs.Manufacturer || '',
    supplierFootprint: attrs['Supplier Footprint'] || '',
    pinCount: pins.length,
    anchorParityX: classifyParity(dxs),
    anchorParityY: classifyParity(dys),
    bodyBBox,
    pins,
  });
}

return {
  ok: missing.length === 0 && issues.length === 0,
  issues,
  requestedCount: lcscIds.length,
  resolvedCount: parts.length,
  missingLcscIds: missing,
  parts,
};
