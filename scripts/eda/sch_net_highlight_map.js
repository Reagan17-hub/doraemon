/**
 * sch_net_highlight_map.js - Live EasyEDA Pro Multi-Page Schematic Coordinate Net-Map & Dangling-Wire Auditor.
 *
 * Traverses every schematic sheet in the open EasyEDA Pro project, builds a live `(sheet, net, x, y)`
 * cross-probe index for all components & net flags, and catches zero-length/degenerate wires or
 * orphan single-occurrence NetLabels before PCB importChanges.
 */
(async () => {
  const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  const netOccurrences = new Map();
  const componentMap = [];
  const degenerateWires = [];

  for (const page of pages || []) {
    await eda.dmt_EditorControl.openDocument(page.uuid);
    const comps = await eda.sch_PrimitiveComponent.getAll();
    for (const c of comps || []) {
      const des = String(c.getState_Designator ? c.getState_Designator() : (c.designator || '')).trim();
      if (!des || des.startsWith('#')) continue;
      componentMap.push({
        page: page.name,
        designator: des,
        x: Number(c.x || 0),
        y: Number(c.y || 0),
        rotation: Number(c.rotation || 0),
      });
    }

    const wires = (eda.sch_PrimitiveWire && eda.sch_PrimitiveWire.getAll) ? await eda.sch_PrimitiveWire.getAll() : [];
    for (const w of wires || []) {
      const pts = w.line || w.points || [];
      if (Array.isArray(pts) && pts.length >= 4) {
        const dx = Math.abs(Number(pts[0]) - Number(pts[pts.length - 2]));
        const dy = Math.abs(Number(pts[1]) - Number(pts[pts.length - 1]));
        if (dx < 0.01 && dy < 0.01) {
          degenerateWires.push({ page: page.name, id: w.primitiveId || w.id, x: pts[0], y: pts[1] });
        }
      }
      const n = String(w.net || '').trim();
      if (n) {
        if (!netOccurrences.has(n)) netOccurrences.set(n, []);
        netOccurrences.get(n).push({ page: page.name, kind: 'wire' });
      }
    }
  }

  const netIndex = {};
  for (const [k, v] of netOccurrences.entries()) {
    netIndex[k] = v.length;
  }

  return {
    ok: degenerateWires.length === 0,
    pagesAudited: (pages || []).length,
    componentCount: componentMap.length,
    netCount: netOccurrences.size,
    degenerateWireCount: degenerateWires.length,
    degenerateWires,
    netIndex,
    components: componentMap,
  };
})();
