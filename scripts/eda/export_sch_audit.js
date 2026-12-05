/**
 * export_sch_audit.js - Ready-to-run `lceda-pro invoke` schematic verification & audit bundle exporter.
 *
 * Performs the mandatory Phase 3 / Phase E3 schematic audit in one deterministic call:
 *   1. Saves & syncs all schematic documents (`waitForAllDocsConsistent`).
 *   2. Iterates every schematic page and renders high-res PNGs via `SCH_Document.renderRegion`
 *      for mandatory visual self-audit (fast, never black in ONLINE or half_offline modes).
 *   3. Collects a `Unique ID` component manifest per page (enables ECO `replace` verification).
 *   4. Runs `SCH_Drc.check(true, false, true)`.
 *   5. Exports Protel 2.0 `.net` netlist.
 *
 * Output uses the exact `files: { ... }` structure decoded by:
 *   python "<skill_dir>/scripts/run_gate.py" --unpack-bundle sch_bundle.json --out-dir "<outDir>"
 *
 * Optional configuration (prepend before running):
 *   globalThis.__SCH_CFG__ = { prefix: 'PromptBadge_V3', widthPx: 2400, defaultRegion: { minX: 0, minY: 0, maxX: 1655, maxY: 1170 } };
 */
const cfg = globalThis.__SCH_CFG__ || {};
const PREFIX = cfg.prefix || 'Board_SCH';
const WIDTH_PX = Number(cfg.widthPx || 2400);
const DEFAULT_REGION = cfg.defaultRegion || { minX: 0, minY: 0, maxX: 1655, maxY: 1170 };

const blobToBase64 = (blob) =>
  new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const s = String(reader.result || '');
      const idx = s.indexOf(',');
      resolve(idx >= 0 ? s.slice(idx + 1) : s);
    };
    reader.onerror = () => reject(reader.error || new Error('FileReader error'));
    reader.readAsDataURL(blob);
  });

const normalizePngB64 = async (res) => {
  if (!res) return null;
  if (typeof res === 'string') {
    const idx = res.indexOf(',');
    return idx >= 0 ? res.slice(idx + 1) : res;
  }
  if (res.dataUrl && typeof res.dataUrl === 'string') {
    const idx = res.dataUrl.indexOf(',');
    return idx >= 0 ? res.dataUrl.slice(idx + 1) : res.dataUrl;
  }
  if (res.base64 && typeof res.base64 === 'string') return res.base64;
  if (typeof Blob !== 'undefined' && res instanceof Blob) return await blobToBase64(res);
  return null;
};

await eda.sch_Document.save();
if (typeof eda.sch_Document.waitForAllDocsConsistent === 'function') {
  await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
}

const pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
const files = {};
const componentManifest = [];
const pageSummaries = [];

for (let i = 0; i < pages.length; i++) {
  const pg = pages[i];
  const pageUuid = pg.uuid || pg.schematicPageUuid || pg.pageUuid;
  const pageName = (pg.name || `P${i + 1}`).replace(/[^A-Za-z0-9_-]/g, '_');
  const ctx = { schematicPageUuid: pageUuid };

  // Render page region to PNG for visual self-audit
  let rendered = false;
  try {
    const imgRes = await eda.sch_Document.renderRegion({
      ...ctx,
      region: DEFAULT_REGION,
      width: WIDTH_PX,
      format: 'png',
    });
    const b64 = await normalizePngB64(imgRes);
    if (b64) {
      files[`${PREFIX}_${pageName}.png`] = { encoding: 'base64', data: b64 };
      rendered = true;
    }
  } catch (err) {
    pageSummaries.push({ pageName, pageUuid, rendered: false, renderError: String(err) });
  }

  // Collect component Unique ID manifest on this page
  let pageCompCount = 0;
  try {
    if (eda.sch_SourcePrimitiveComponent && typeof eda.sch_SourcePrimitiveComponent.getAll === 'function') {
      const comps = (await eda.sch_SourcePrimitiveComponent.getAll(ctx)) || [];
      for (const c of comps) {
        pageCompCount++;
        componentManifest.push({
          pageName,
          pageUuid,
          primitiveId: c.primitiveId || c.id || '',
          designator: c.designator || c.Designator || '',
          uniqueId: c.uniqueId || c['Unique ID'] || '',
          name: c.name || c.Name || '',
          lcsc: c.supplierPart || c['Supplier Part'] || '',
          x: c.x ?? null,
          y: c.y ?? null,
        });
      }
    }
  } catch (_) {
    // Non-fatal if source API differs across client builds
  }

  if (rendered) {
    pageSummaries.push({ pageName, pageUuid, rendered: true, componentCount: pageCompCount });
  }
}

// Run Schematic DRC
const drcResult = await eda.sch_Drc.check(true, false, true);
const drcPassed = typeof drcResult === 'boolean'
  ? drcResult
  : Boolean(drcResult?.drcPassed ?? (drcResult?.violationCount === 0));

// Export Protel 2.0 netlist
let netlistExported = false;
try {
  const netFile = await eda.sch_ManufactureData.getNetlistFile(`${PREFIX}_NET`, 'Protel2');
  if (netFile) {
    const netText = typeof netFile === 'string' ? netFile : await netFile.text();
    files[`${PREFIX}_NET.net`] = { encoding: 'utf8', data: netText };
    netlistExported = true;
  }
} catch (err) {
  files[`${PREFIX}_NET_error.txt`] = { encoding: 'utf8', data: String(err) };
}

files[`${PREFIX}_sch_manifest.json`] = {
  encoding: 'utf8',
  data: JSON.stringify(
    {
      prefix: PREFIX,
      captured_at: new Date().toISOString(),
      pages: pageSummaries,
      componentCount: componentManifest.length,
      components: componentManifest,
    },
    null,
    2
  ),
};

return {
  ok: true,
  prefix: PREFIX,
  pageCount: pages.length,
  pages: pageSummaries,
  drc: { passed: drcPassed, raw: drcResult },
  netlistExported,
  componentManifestCount: componentManifest.length,
  files,
};
