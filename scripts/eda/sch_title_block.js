/**
 * sch_title_block.js - Multi-page EasyEDA Pro Schematic Title Block Stamper for `lceda-pro invoke`.
 *
 * Iterates through every schematic page in the active project and stamps uniform engineering
 * title-block metadata (`Title`, `Revision`, `Author`, `Company`, `Date`, `Sheet i / N`)
 * before exporting final peer-review PNGs or PDFs.
 *
 * Usage:
 *   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/sch_title_block.js \
 *     --config-var __TITLE_CFG__ --config-json '{"title":"ESP32-S3 E-Paper","revision":"V1.0","author":"HW Team"}'
 */
const cfg = globalThis.__TITLE_CFG__ || {};
const title = String(cfg.title || 'Hardware Schematic');
const revision = String(cfg.revision || 'V1.0');
const author = String(cfg.author || 'EDA Skill');
const company = String(cfg.company || '');
const dateStr = String(cfg.date || new Date().toISOString().slice(0, 10));

const pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
const stamped = [];

for (let i = 0; i < pages.length; i++) {
  const pg = pages[i];
  const pageUuid = pg.uuid || pg.schematicPageUuid || pg.pageUuid;
  const pageName = pg.name || `P${i + 1}`;
  if (typeof eda.dmt_EditorControl?.openDocument === 'function' && pageUuid) {
    try {
      await eda.dmt_EditorControl.openDocument(pageUuid);
    } catch (_) {}
  }
  const fields = {
    Title: { showTitle: true, showValue: true, value: `${title} — ${pageName}` },
    Revision: { showTitle: true, showValue: true, value: revision },
    Author: { showTitle: true, showValue: true, value: author },
    Date: { showTitle: true, showValue: true, value: dateStr },
    Sheet: { showTitle: true, showValue: true, value: `${i + 1} / ${pages.length}` },
  };
  if (company) {
    fields.Company = { showTitle: true, showValue: true, value: company };
  }
  if (typeof eda.dmt_Schematic?.modifySchematicPageTitleBlock === 'function') {
    await eda.dmt_Schematic.modifySchematicPageTitleBlock(true, fields);
    stamped.push({ pageName, sheet: `${i + 1}/${pages.length}` });
  }
}

if (typeof eda.sch_Document?.save === 'function') {
  await eda.sch_Document.save();
}

return {
  ok: true,
  totalPages: pages.length,
  stampedCount: stamped.length,
  revision,
  date: dateStr,
  stamped,
};
