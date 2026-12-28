// Injected by eda_invoke.py for the schematic bridges. One explicit page per canvas read.
const sch = (() => {
  const check = (value, op) => {
    if (value === false || value == null || value?.ok === false) {
      const problem = value?.error;
      throw new Error(op + ': ' + (problem?.code || '') + ' ' +
        (problem?.message || problem || JSON.stringify(value)));
    }
    return value?.ok === true && 'value' in value ? value.value : value;
  };

  async function project() {
    const current = await eda.dmt_Project.getCurrentProjectInfo();
    if (!current?.uuid) throw new Error('No active project');
    check(await eda.dmt_Project.waitForReady(current.uuid, 30000), 'Project not ready');
    return current;
  }

  async function target(options = {}, create = false) {
    const current = await project();
    if (options.projectId && options.projectId !== current.uuid) throw new Error('Wrong project');
    const all = await eda.dmt_Schematic.getAllSchematicsInfo();
    const parents = all.filter(p => !options.schematicName || p.name === options.schematicName);
    const pages = async () => (await eda.dmt_Schematic.getAllSchematicPagesInfo())
      .filter(pg => parents.some(p => p.uuid === pg.parentSchematicUuid) &&
        (!options.pageName || pg.name === options.pageName));
    let found = await pages();
    let created = false;
    if (!found.length && create && options.pageName && parents.length === 1) {
      const uuid = await eda.dmt_Schematic.createSchematicPage(parents[0].uuid);
      if (!uuid) throw new Error('createSchematicPage failed');
      check(await eda.dmt_Project.waitForReady(current.uuid, 30000), 'New page not ready');
      check(await eda.dmt_Schematic.modifySchematicPageName(uuid, options.pageName), 'Rename page');
      check(await eda.dmt_Project.waitForReady(current.uuid, 30000), 'Page rename not ready');
      found = await pages();
      if (found[0]?.uuid !== uuid) throw new Error('Page identity mismatch after creation');
      created = true;
    }
    if (found.length !== 1) throw new Error('Select one existing schematicName and pageName');
    return { page: found[0], created };
  }

  async function open(pg) {
    const current = await project();
    const parent = (await eda.dmt_Schematic.getAllSchematicsInfo()).find(p => p.uuid === pg.parentSchematicUuid);
    if (!parent?.name || !pg.name || !pg.uuid) throw new Error('Cannot identify parent schematic / page');
    const tab = await eda.dmt_EditorControl.openDocument(pg.uuid);
    if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab, 30000)) throw new Error('Page not ready: ' + pg.name);
    const active = await eda.dmt_SelectControl.getCurrentDocumentInfo();
    if (active?.uuid !== pg.uuid || active.parentProjectUuid !== current.uuid) throw new Error('Active page mismatch');
    return { projectId: current.uuid, schematicName: parent.name, pageName: pg.name };
  }

  async function sync(ctx, save = false) {
    const active = await eda.dmt_SelectControl.getCurrentDocumentInfo();
    if (active?.parentProjectUuid !== ctx.projectId) throw new Error('Project changed');
    if (save) {
      const pg = await eda.dmt_Schematic.getCurrentSchematicPageInfo();
      if (pg?.name !== ctx.pageName || pg.uuid !== active.uuid) throw new Error('Page changed');
    }
    if (eda.sch_SourceDocument?.waitForPersistReady) {
      const state = check(await eda.sch_SourceDocument.waitForPersistReady({
        projectId: ctx.projectId, timeoutMs: 30000
      }), 'Source persistence');
      if (state?.pendingDocs?.length) throw new Error('Documents still pending');
    }
    check(await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 }), 'Canvas consistency');
    if (save) {
      check(await eda.sch_Document.save(), 'Schematic save');
      await sync(ctx);
    }
  }

  async function items() {
    const all = await eda.sch_PrimitiveComponent.getAll();
    if (!Array.isArray(all)) throw new Error('Missing component inventory');
    const parts = [], flags = [];
    for (const c of all) {
      const kind = c.getState_ComponentType?.() ?? c.componentType;
      if (kind === 'sheet') continue;
      const pos = { x: c.getState_X?.() ?? c.x, y: c.getState_Y?.() ?? c.y };
      if (kind === 'netflag' || kind === 'netport') {
        flags.push({ ...pos, net: c.getState_Net?.() ?? c.net });
        continue;
      }
      const designator = c.getState_Designator?.() ?? c.designator;
      if (!designator && kind !== 'part') continue;
      parts.push({
        ...pos, designator, primitiveId: c.getState_PrimitiveId?.() ?? c.primitiveId,
        uniqueId: c.getState_UniqueId?.() ?? c.uniqueId,
        supplierPart: c.getState_SupplierId?.() ?? c.supplierId ?? c.otherProperty?.['Supplier Part'],
        footprint: (c.getState_Footprint?.() ?? c.footprint)?.uuid,
        footprintName: (c.getState_Footprint?.() ?? c.footprint)?.name,
        name: c.getState_ManufacturerId?.() ?? c.manufacturerId ?? c.name,
      });
    }
    return { parts, flags };
  }
  async function devices(rows) {
    const codes = [...new Set(rows.map(r => String(r.lcsc || '').trim().toUpperCase()))];
    if (codes.some(code => !/^C(?!99)[1-9][0-9]*$/.test(code))) throw new Error('Expected LCSC part numbers');
    const byCode = Object.create(null);
    if (codes.length) for (const d of await eda.lib_Device.getByLcscIds(codes, undefined, true)) {
      const code = String(d.otherProperty?.['Supplier Part'] || d.attributes?.['Supplier Part'] ||
        d.lcscId || d.supplierPart || d.supplierId || '').trim().toUpperCase();
      if (code && byCode[code] && ['uuid', 'footprintUuid', 'symbolUuid'].some(k => byCode[code][k] !== d[k]))
        throw new Error('Ambiguous part ' + code);
      if (code) byCode[code] = d;
    }
    for (const row of rows) {
      const code = String(row.lcsc).trim().toUpperCase();
      const part = byCode[code];
      if (!part?.libraryUuid || !part.uuid || !part.name || !part.symbolUuid || !part.footprintUuid)
        throw new Error('Unresolved part, symbol or footprint: ' + code);
      const mpn = part.otherProperty?.['Manufacturer Part'] ?? part.attributes?.['Manufacturer Part'] ?? part.mpn;
      const footprint = part.footprintName ?? part.footprint?.name ?? part.footprint?.displayTitle;
      if ((row.deviceUuid && row.deviceUuid !== part.uuid) ||
          (row.footprintUuid && row.footprintUuid !== part.footprintUuid) ||
          (row.footprint && row.footprint !== footprint) || (row.mpn && row.mpn !== mpn) ||
          (part.footprint?.uuid && part.footprint.uuid !== part.footprintUuid))
        throw new Error('LCSC device, MPN or footprint mismatch: ' + row.designator + ' ' + code);
    }
    return byCode;
  }

  // A v4 document embeds its own local footprint ID. Compare its title and
  // order code here. Native inspection verifies the source UUID and lands.
  function matchesPart(actual, request) {
    return !!actual?.footprint && actual.supplierPart === String(request.lcsc).trim().toUpperCase() &&
      (!request.mpn || request.mpn === actual.name) &&
      (!request.footprint || request.footprint === actual.footprintName);
  }

  // Set the library's value expression at creation. Mixing Source.add and a subsequent
  // canvas modify can drop Device/Footprint bindings on a freshly added part in 4.1.
  async function add(ctx, c, dev, showValues) {
    const show = showValues === true && !c.hideName && dev.otherProperty?.Name === '={Value}' && !!dev.otherProperty.Value;
    const { primitiveId } = check(await eda.sch_SourcePrimitiveComponent.add({
      ...ctx, libraryUuid: dev.libraryUuid, name: dev.name, designator: c.designator,
      x: align(c.x, c.anchorParityX), y: align(c.y, c.anchorParityY), rotation: Number(c.rotation || 0),
      ...(show && { properties: { Name: '={Value}' } }),
    }), 'Place ' + c.designator);
    if (!primitiveId) throw new Error('Missing primitive ID on ' + c.designator);
    if (show || c.hideName) {
      check(await eda.sch_SourcePrimitiveComponent.updateAttribute({
        ...ctx, primitiveId, key: 'Name', valueVisible: show
      }), 'Name visibility on ' + c.designator);
    }
    const item = check(await eda.sch_SourcePrimitiveComponent.get({ ...ctx, primitiveId }), 'Verify ' + c.designator);
    const p = item.properties;
    if (item.designator !== c.designator || !p?.['Unique ID'] || !p.Device || !p.Footprint ||
        p['Supplier Part'] !== String(c.lcsc).trim().toUpperCase() ||
        (c.mpn && p['Manufacturer Part'] !== c.mpn) ||
        (show && (p.Name !== '={Value}' || p.Value !== dev.otherProperty.Value ||
        p['Manufacturer Part'] !== dev.otherProperty['Manufacturer Part']))) {
      throw new Error('Verify source device, footprint and value for ' + c.designator);
    }
    return { primitiveId, show };
  }

  const align = (v, parity) => parity === 'odd5' ? Math.round((v - 5) / 10) * 10 + 5 : Math.round(v / 10) * 10;
  const snap10 = v => align(v);
  // Helper: build HV / VH / HVH / VHV orthogonal segments & split T-junctions on merged same-net wire groups
  const buildOrthoSegs = (p1, p2, route = 'HV', midCoord = null) => {
    const x1 = snap10(p1.x);
    const y1 = snap10(p1.y);
    const x2 = snap10(p2.x);
    const y2 = snap10(p2.y);
    if (x1 === x2 && y1 === y2) return [];
    const mode = String(route || 'HV').toUpperCase();
    if (mode === 'HVH') {
      const mx = midCoord !== null && midCoord !== undefined ? snap10(midCoord) : snap10((x1 + x2) / 2);
      const s = [];
      if (x1 !== mx) s.push([x1, y1, mx, y1]);
      if (y1 !== y2) s.push([mx, y1, mx, y2]);
      if (mx !== x2) s.push([mx, y2, x2, y2]);
      return s;
    }
    if (mode === 'VHV') {
      const my = midCoord !== null && midCoord !== undefined ? snap10(midCoord) : snap10((y1 + y2) / 2);
      const s = [];
      if (y1 !== my) s.push([x1, y1, x1, my]);
      if (x1 !== x2) s.push([x1, my, x2, my]);
      if (my !== y2) s.push([x2, my, x2, y2]);
      return s;
    }
    if (x1 === x2 || y1 === y2) return [[x1, y1, x2, y2]];
    if (mode === 'VH') return [[x1, y1, x1, y2], [x1, y2, x2, y2]];
    return [[x1, y1, x2, y1], [x2, y1, x2, y2]];
  };

  const splitTjunctionSegs = (rawSegs) => {
    const pts = [];
    for (const s of rawSegs) {
      pts.push([snap10(s[0]), snap10(s[1])], [snap10(s[2]), snap10(s[3])]);
    }
    const out = [];
    const seen = new Set();
    for (const s of rawSegs) {
      const x1 = snap10(s[0]);
      const y1 = snap10(s[1]);
      const x2 = snap10(s[2]);
      const y2 = snap10(s[3]);
      if (x1 === x2 && y1 === y2) continue;
      if (y1 === y2) {
        const lo = Math.min(x1, x2);
        const hi = Math.max(x1, x2);
        const sp = Array.from(new Set([lo, hi, ...pts.filter((p) => p[1] === y1 && p[0] > lo && p[0] < hi).map((p) => p[0])])).sort((a, b) => a - b);
        for (let i = 0; i + 1 < sp.length; i++) {
          const k = `H:${sp[i]},${y1},${sp[i + 1]},${y1}`;
          if (!seen.has(k)) { seen.add(k); out.push([sp[i], y1, sp[i + 1], y1]); }
        }
      } else if (x1 === x2) {
        const lo = Math.min(y1, y2);
        const hi = Math.max(y1, y2);
        const sp = Array.from(new Set([lo, hi, ...pts.filter((p) => p[0] === x1 && p[1] > lo && p[1] < hi).map((p) => p[1])])).sort((a, b) => a - b);
        for (let i = 0; i + 1 < sp.length; i++) {
          const k = `V:${x1},${sp[i]},${x1},${sp[i + 1]}`;
          if (!seen.has(k)) { seen.add(k); out.push([x1, sp[i], x1, sp[i + 1]]); }
        }
      } else {
        out.push([x1, y1, x2, y2]);
      }
    }
    return out;
  };

  async function connect(ctx, plan, resolvePin) {
    let wireGroupsCreated = 0;
    const writeWire = async opts => check(await eda.sch_SourcePrimitiveWire.add(opts), 'Add wire');
    // 4. Orthogonal pin-to-pin connections (auto-merged per named net with T-junction splitting -> 0 SHOWFLOATING)
    const groupedNetSegs = Object.create(null);
    const anonConns = [];
    for (const conn of (plan.connections || [])) {
      const p1 = resolvePin(conn.from);
      const p2 = resolvePin(conn.to);
      if (!p1 || !p2) {
        throw new Error(`Unresolved connection endpoint: ${conn.from} -> ${conn.to}`);
      }
      const mid = conn.midX !== undefined ? conn.midX : (conn.midY !== undefined ? conn.midY : null);
      const segs = buildOrthoSegs(p1, p2, conn.route || 'HV', mid);
      if (segs.length === 0) continue;
      if (conn.net) {
        if (!groupedNetSegs[conn.net]) groupedNetSegs[conn.net] = [];
        groupedNetSegs[conn.net].push(...segs);
      } else {
        anonConns.push(segs);
      }
    }
    for (const [netName, rawSegs] of Object.entries(groupedNetSegs)) {
      const merged = splitTjunctionSegs(rawSegs);
      if (merged.length > 0) {
        await writeWire({ ...ctx, line: merged, net: netName });
        wireGroupsCreated++;
      }
    }
    for (const segs of anonConns) {
      await writeWire({ ...ctx, line: segs });
      wireGroupsCreated++;
    }

    // 5. Merged T-junction-split buses + single upright Power/GND flag
    for (const bus of (plan.buses || [])) {
      const axis = String(bus.axis || 'H').toUpperCase();
      const fixed = snap10(bus.fixed);
      const branches = [];
      for (const t of (bus.taps || [])) {
        const pt = resolvePin(t);
        if (!pt) {
          throw new Error(`Unresolved bus '${bus.net}' tap: ${t}`);
        }
        branches.push(axis === 'H' ? { pos: pt.x, tap: pt.y } : { pos: pt.y, tap: pt.x });
      }
      let flagPt = null;
      if (bus.flag) {
        const fpos = snap10(bus.flag.pos);
        const fdir = Number(bus.flag.dir || 1);
        const flen = snap10(bus.flag.stubLen || 30);
        const ftap = snap10(fixed + fdir * flen);
        branches.push({ pos: fpos, tap: ftap });
        flagPt = axis === 'H' ? { x: fpos, y: ftap } : { x: ftap, y: fpos };
      }
      const uniquePos = Array.from(new Set(branches.map((b) => b.pos))).sort((a, b) => a - b);
      const segs = [];
      for (let i = 0; i + 1 < uniquePos.length; i++) {
        if (axis === 'H') segs.push([uniquePos[i], fixed, uniquePos[i + 1], fixed]);
        else segs.push([fixed, uniquePos[i], fixed, uniquePos[i + 1]]);
      }
      for (const b of branches) {
        if (b.tap === fixed) continue;
        if (axis === 'H') segs.push([b.pos, fixed, b.pos, b.tap]);
        else segs.push([fixed, b.pos, b.tap, b.pos]);
      }
      if (segs.length > 0) {
        await writeWire({ ...ctx, line: splitTjunctionSegs(segs), net: bus.net });
        wireGroupsCreated++;
      }
      if (flagPt) {
        check(await eda.sch_SourcePrimitiveComponent.addNetFlag({
          ...ctx,
          type: bus.flag.type || 'Power',
          net: bus.net,
          x: flagPt.x,
          y: flagPt.y,
          rotation: 0,
        }), 'sch_SourcePrimitiveComponent.addNetFlag');
      }
    }

    return wireGroupsCreated;
  }

  return { check, project, target, open, sync, items, devices, matchesPart, align, add, connect, buildOrthoSegs, splitTjunctionSegs };
})();
