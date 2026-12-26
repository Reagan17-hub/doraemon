// @eda-invoke pcb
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
const target = await pinnedPcb(cfg);
const INCLUDE_ORDER_URL = cfg.includeOrderUrl === true;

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

// CSV exports can be UTF-16 or UTF-8. Decode once before JSON serialization.
const csvText = async (blob) => {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  const utf16le = (bytes[0] === 0xff && bytes[1] === 0xfe) || (bytes[1] === 0 && bytes[3] === 0);
  const utf16be = bytes[0] === 0xfe && bytes[1] === 0xff;
  const text = new TextDecoder(utf16le ? 'utf-16le' : utf16be ? 'utf-16be' : 'utf-8', {fatal: true}).decode(bytes);
  if (!text.trim() || text.includes('\0')) throw new Error('Empty or invalid CSV export');
  return text;
};

let drcOk = false, drcDetailed = null, ratlines = null;
const failures = [];
try {
  drcOk = await eda.pcb_Drc.check(true, false, false);
  drcDetailed = await eda.pcb_Drc.checkDetailed();
  const remaining = await readRatlines();
  ratlines = Array.isArray(remaining) ? remaining.length : null;
} catch (err) {
  failures.push(String(err));
}
const drc = {
  state: drcDetailed?.state, failedItems: drcDetailed?.failedItems,
  passed: cleanPcbDrc(drcOk, drcDetailed),
  totalCount: drcDetailed?.totalCount ?? null,
  errorCount: drcDetailed?.errorCount ?? null,
  warningCount: drcDetailed?.warningCount ?? null,
};
if (!drc.passed) failures.push('PCB DRC failed or detailed count is unavailable');
if (ratlines !== 0) failures.push(`Unrouted ratlines: ${ratlines ?? 'unknown'}`);
if (failures.length) return {ok: false, prefix: PREFIX, drc, ratlines, failures, files: {}};
if (await target.call(() => eda.pcb_Document.save()) !== true) {
  return {ok: false, prefix: PREFIX, drc, ratlines, failures: ['PCB save failed'], files: {}};
}

const gerberFile = await target.call(() => eda.pcb_ManufactureData.getGerberFile(`${PREFIX}_Gerber`));
const bomXlsx = await target.call(() => eda.pcb_ManufactureData.getBomFile(`${PREFIX}_BOM`, 'xlsx'));
const bomCsv = await target.call(() => eda.pcb_ManufactureData.getBomFile(`${PREFIX}_BOM`, 'csv'));
const pnpXlsx = await target.call(() => eda.pcb_ManufactureData.getPickAndPlaceFile(`${PREFIX}_PickAndPlace`, 'xlsx', 'mm'));
const pnpCsv = await target.call(() => eda.pcb_ManufactureData.getPickAndPlaceFile(`${PREFIX}_PickAndPlace`, 'csv', 'mm'));

let pcbPngB64 = null;
try {
  await target.verify();
  if (eda.pcb_Document.zoomToBoardOutline) await eda.pcb_Document.zoomToBoardOutline();
  else await eda.dmt_EditorControl.zoomToBoardOutline();
  const img = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(target.tabId);
  if (img) pcbPngB64 = await blobToBase64(img);
} catch (_) {
  pcbPngB64 = null;
}

const files = {
  [`${PREFIX}_Gerber.zip`]: { encoding: 'base64', data: await blobToBase64(gerberFile) },
  [`${PREFIX}_BOM.xlsx`]: { encoding: 'base64', data: await blobToBase64(bomXlsx) },
  [`${PREFIX}_BOM.csv`]: { encoding: 'utf8', data: await csvText(bomCsv) },
  [`${PREFIX}_PickAndPlace.xlsx`]: { encoding: 'base64', data: await blobToBase64(pnpXlsx) },
  [`${PREFIX}_PickAndPlace.csv`]: { encoding: 'utf8', data: await csvText(pnpCsv) },
  ...(pcbPngB64 ? { [`${PREFIX}_PCB.png`]: { encoding: 'base64', data: pcbPngB64 } } : {}),
};
if (cfg.includeConnectivity === true) {
  const net = await target.call(() => eda.pcb_ManufactureData.getNetlistFile(PREFIX, 'Protel2'));
  const ipc = await target.call(() => eda.pcb_ManufactureData.getIpcD356AFile(PREFIX));
  files[PREFIX + '_PCB.net'] = { encoding: 'utf8', data: await net?.text() };
  files[PREFIX + '_IPC.ipc'] = { encoding: 'utf8', data: await ipc?.text() };
}
for (const [name, meta] of Object.entries(files)) {
  if (!meta.data) failures.push(`Empty export: ${name}`);
}
if (failures.length) return {ok: false, prefix: PREFIX, drc, ratlines, failures, files: {}};

let orderUrl = null;
if (INCLUDE_ORDER_URL) {
  try {
    orderUrl = await target.call(() => eda.pcb_ManufactureData.getPcbOrderUrl());
  } catch (err) {
    orderUrl = { error: String(err) };
  }
}

await target.verify();
return {ok: true, ...target.scope, prefix: PREFIX, drc, ratlines, orderUrl, files};
