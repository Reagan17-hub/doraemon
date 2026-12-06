/**
 * sch_export_pdf_and_bom.js - One-Shot EasyEDA Pro Schematic PDF, BOM CSV & Netlist Handover Exporter.
 *
 * Exports publication-ready schematic review deliverables directly from the open EasyEDA Pro project
 * and returns a base64 `files` bundle compatible with `eda_invoke.py --unpack-to <dir>`:
 *   - `<prefix>_SCH.pdf`     (Multi-page vector schematic PDF)
 *   - `<prefix>_SCH_BOM.csv` (Schematic BOM CSV)
 *   - `<prefix>_SCH.net`     (Protel 2.0 Netlist)
 */
(async () => {
  const cfg = (typeof globalThis !== 'undefined' && globalThis.__SCH_EXPORT__) || {};
  const prefix = String(cfg.prefix || 'V1');
  const files = {};
  const notes = [];

  const toB64 = async (blobOrStr) => {
    if (!blobOrStr) return null;
    if (typeof blobOrStr === 'string') return { encoding: 'utf8', data: blobOrStr };
    const buf = await blobOrStr.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let bin = '';
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return { encoding: 'base64', data: btoa(bin) };
  };

  try {
    if (eda.sch_ManufactureData && eda.sch_ManufactureData.getPdfFile) {
      const pdf = await eda.sch_ManufactureData.getPdfFile(`${prefix}_SCH.pdf`);
      const enc = await toB64(pdf);
      if (enc) files[`${prefix}_SCH.pdf`] = enc;
    }
  } catch (e) {
    notes.push(`PDF export skipped: ${String(e)}`);
  }

  try {
    if (eda.sch_ManufactureData && eda.sch_ManufactureData.getBomFile) {
      const bom = await eda.sch_ManufactureData.getBomFile(`${prefix}_SCH_BOM.csv`);
      const enc = await toB64(bom);
      if (enc) files[`${prefix}_SCH_BOM.csv`] = enc;
    }
  } catch (e) {
    notes.push(`BOM export skipped: ${String(e)}`);
  }

  try {
    if (eda.sch_ManufactureData && eda.sch_ManufactureData.getNetlistFile) {
      const net = await eda.sch_ManufactureData.getNetlistFile(`${prefix}_SCH.net`, 'Protel2');
      const enc = await toB64(net);
      if (enc) files[`${prefix}_SCH.net`] = enc;
    }
  } catch (e) {
    notes.push(`Netlist export skipped: ${String(e)}`);
  }

  return {
    ok: Object.keys(files).length > 0,
    exportedFiles: Object.keys(files),
    notes,
    files,
  };
})();
