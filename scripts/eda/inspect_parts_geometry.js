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

const devices = (await eda.lib_Device.getByLcscIds(lcscIds)) || [];
const byLcsc = {};
for (const d of devices) {
  const code = String(d.supplierId || d.lcscId || d.supplierPart || '').toUpperCase();
  if (code) byLcsc[code] = d;
}

const parts = [];
const missing = [];

for (const rawId of lcscIds) {
  const code = String(rawId).toUpperCase().trim();
  const dev = byLcsc[code];
  if (!dev) {
    missing.push(code);
    continue;
  }

  let pins = [];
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
        electricalType: String(p.electricalType ?? p.pinType ?? ''),
        dx: Number(p.x ?? p.endX ?? 0),
        dy: Number(p.y ?? p.endY ?? 0),
        side: p.side || p.direction || null,
      }));
    } catch (_) {
      pins = [];
    }
  }

  const dxs = pins.map((p) => p.dx);
  const dys = pins.map((p) => p.dy);
  parts.push({
    lcsc: code,
    name: dev.name || dev.mpn || '',
    deviceUuid: dev.uuid || '',
    libraryUuid: libUuid,
    symbolUuid: symUuid,
    footprintName: dev.footprintName || (dev.footprint && dev.footprint.name) || '',
    pinCount: pins.length,
    anchorParityX: classifyParity(dxs),
    anchorParityY: classifyParity(dys),
    bodyBBox,
    pins,
  });
}

return {
  ok: missing.length === 0,
  requestedCount: lcscIds.length,
  resolvedCount: parts.length,
  missingLcscIds: missing,
  parts,
};
