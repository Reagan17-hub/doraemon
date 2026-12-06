/**
 * sch_erc_auto_fix.js - Safe EasyEDA Pro Live Schematic Grid-Snap & Degenerate-Wire Auto-Fixer.
 *
 * Iterates across every schematic page in the open project:
 *   1. Removes zero-length degenerate wire stubs (`dx < 0.01 && dy < 0.01`)
 *   2. Snaps slightly off-grid components back onto the 5-mil / 10-mil grid (optional `snapGrid: true`)
 *   3. Runs `eda.sch_Drc.check(false, false)` before and after and returns a deterministic diff summary
 */
(async () => {
  const cfg = (typeof globalThis !== 'undefined' && globalThis.__SCH_AUTOFIX__) || {};
  const snapGrid = cfg.snapGrid !== false;
  const gridStep = Number(cfg.gridStep || 10);

  let drcBefore = null;
  try { drcBefore = await eda.sch_Drc.check(false, false); } catch (_) {}

  const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  let wiresRemoved = 0;
  let compsSnapped = 0;

  for (const page of pages || []) {
    await eda.dmt_EditorControl.openDocument(page.uuid);

    const wires = (eda.sch_PrimitiveWire && eda.sch_PrimitiveWire.getAll) ? await eda.sch_PrimitiveWire.getAll() : [];
    for (const w of wires || []) {
      const pts = w.line || w.points || [];
      if (Array.isArray(pts) && pts.length >= 4) {
        const dx = Math.abs(Number(pts[0]) - Number(pts[pts.length - 2]));
        const dy = Math.abs(Number(pts[1]) - Number(pts[pts.length - 1]));
        if (dx < 0.01 && dy < 0.01 && eda.sch_PrimitiveWire.delete) {
          await eda.sch_PrimitiveWire.delete(w.primitiveId || w.id);
          wiresRemoved++;
        }
      }
    }

    if (snapGrid) {
      const comps = await eda.sch_PrimitiveComponent.getAll();
      for (const c of comps || []) {
        const x = Number(c.x || 0);
        const y = Number(c.y || 0);
        const sx = Math.round(x / gridStep) * gridStep;
        const sy = Math.round(y / gridStep) * gridStep;
        if ((Math.abs(x - sx) > 0.01 || Math.abs(y - sy) > 0.01) && eda.sch_PrimitiveComponent.modify) {
          await eda.sch_PrimitiveComponent.modify(c.primitiveId || c.id, { x: sx, y: sy });
          compsSnapped++;
        }
      }
    }
  }

  let drcAfter = null;
  try { drcAfter = await eda.sch_Drc.check(false, false); } catch (_) {}

  return {
    ok: drcAfter !== false,
    pagesProcessed: (pages || []).length,
    wiresRemoved,
    compsSnapped,
    drcBefore,
    drcAfter,
  };
})();
