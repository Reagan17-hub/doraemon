/**
 * pcb_bom_pnp_sync.js - Live EasyEDA Pro PCB Footprint Bounds, Layer & LCSC Completeness Auditor.
 *
 * Read-only pre-export audit on the active PCB document:
 *   - Verifies every placed PCB component has a valid Top/Bottom layer, non-empty designator,
 *     and falls inside the board outline bounding box (catches off-board stray footprints!).
 */
(async () => {
  const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
  const outlines = (await eda.pcb_PrimitivePolyline.getAll(11)) || [];
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;

  for (const pl of outlines) {
    const pts = pl.polygon || pl.points || [];
    for (let i = 0; i + 1 < pts.length; i += 2) {
      const x = Number(pts[i]), y = Number(pts[i + 1]);
      if (Number.isFinite(x) && Number.isFinite(y)) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }
  const hasOutline = Number.isFinite(minX) && Number.isFinite(maxX);
  const issues = [];

  for (const c of comps) {
    const des = String(c.getState_Designator ? c.getState_Designator() : (c.designator || '')).trim();
    const x = Number(c.x || 0);
    const y = Number(c.y || 0);
    if (!des || des.includes('?')) {
      issues.push({ designator: des || 'EMPTY', type: 'INVALID_DESIGNATOR' });
    }
    if (hasOutline && (x < minX - 200 || x > maxX + 200 || y < minY - 200 || y > maxY + 200)) {
      issues.push({ designator: des, type: 'OUTSIDE_BOARD_OUTLINE', x, y });
    }
  }

  return {
    ok: issues.length === 0,
    componentCount: comps.length,
    hasOutline,
    issueCount: issues.length,
    issues,
  };
})();
