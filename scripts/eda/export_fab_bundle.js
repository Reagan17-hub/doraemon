/**
 * export_fab_bundle.js - Works in BOTH `ONLINE` and `half_offline` JLCEDA Pro modes.
 *
 * Exports from the currently active PCB document:
 *   - Gerber ZIP (base64)
 *   - BOM XLSX (base64) + BOM CSV (UTF-8 text decoded from EasyEDA's UTF-16LE)
 *   - Pick-and-Place XLSX (base64) + PnP CSV in mm (UTF-8 text)
 *   - Rendered PCB PNG (base64)
 *   - Detailed DRC check result
 *   - Optional silent PCB Order URL (never auto-opened)
 *
 * Configure prefix/options by prepending:
 *   globalThis.__FAB_CFG__ = { prefix: 'PromptBadge_V3', includeOrderUrl: true };
 */
const cfg = globalThis.__FAB_CFG__ || {};
const PREFIX = cfg.prefix || 'Board_Fab';
const INCLUDE_ORDER_URL = cfg.includeOrderUrl !== false;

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

const drcOk = await eda.pcb_Drc.check(true, false, false);
const drcDetailed = await eda.pcb_Drc.checkDetailed();
await eda.pcb_Document.save();

const gerberFile = await eda.pcb_ManufactureData.getGerberFile(`${PREFIX}_Gerber`);
const bomXlsx = await eda.pcb_ManufactureData.getBomFile(`${PREFIX}_BOM`, 'xlsx');
const bomCsv = await eda.pcb_ManufactureData.getBomFile(`${PREFIX}_BOM`, 'csv');
const pnpXlsx = await eda.pcb_ManufactureData.getPickAndPlaceFile(`${PREFIX}_PickAndPlace`, 'xlsx', 'mm');
const pnpCsv = await eda.pcb_ManufactureData.getPickAndPlaceFile(`${PREFIX}_PickAndPlace`, 'csv', 'mm');

let pcbPngB64 = null;
try {
  await eda.dmt_EditorControl.zoomToBoardOutline();
  const img = await eda.dmt_EditorControl.getCurrentRenderedAreaImage();
  if (img) pcbPngB64 = await blobToBase64(img);
} catch (_) {
  pcbPngB64 = null;
}

let orderUrl = null;
if (INCLUDE_ORDER_URL) {
  try {
    orderUrl = await eda.pcb_ManufactureData.getPcbOrderUrl();
  } catch (err) {
    orderUrl = { error: String(err) };
  }
}

return {
  ok: true,
  prefix: PREFIX,
  drc: {
    passed: Boolean(drcOk) && (drcDetailed?.totalCount ?? 0) === 0,
    totalCount: drcDetailed?.totalCount ?? null,
    errorCount: drcDetailed?.errorCount ?? null,
    warningCount: drcDetailed?.warningCount ?? null,
  },
  orderUrl,
  files: {
    [`${PREFIX}_Gerber.zip`]: { encoding: 'base64', data: await blobToBase64(gerberFile) },
    [`${PREFIX}_BOM.xlsx`]: { encoding: 'base64', data: await blobToBase64(bomXlsx) },
    [`${PREFIX}_BOM.csv`]: { encoding: 'utf8', data: await bomCsv.text() },
    [`${PREFIX}_PickAndPlace.xlsx`]: { encoding: 'base64', data: await blobToBase64(pnpXlsx) },
    [`${PREFIX}_PickAndPlace.csv`]: { encoding: 'utf8', data: await pnpCsv.text() },
    ...(pcbPngB64 ? { [`${PREFIX}_PCB.png`]: { encoding: 'base64', data: pcbPngB64 } } : {}),
  },
};
