// Injected by eda_invoke.py. Current clients paginate on PCB_Document. A missing
// result or a paused calculator must never count as zero, even on an empty last page.
async function readRatlines() {
  const doc = eda.pcb_Document;
  const available = async () => {
    if (doc?.getCalculatingRatlineStatus && await doc.getCalculatingRatlineStatus() !== 'active')
      throw new Error('Ratline calculation is not active');
  };
  await available();
  if (typeof doc?.getRatlines !== 'function') {
    const legacy = await eda.pcb_Drc?.getRatlines?.();
    if (!Array.isArray(legacy)) throw new Error('Ratline result unavailable');
    await available();
    return legacy;
  }
  let cursor, expected;
  const result = [], cursors = new Set(), seen = new Set();
  do {
    const page = await doc.getRatlines(cursor ? { cursor } : {});
    if (!Array.isArray(page?.items) || typeof page.hasMore !== 'boolean')
      throw new Error('Invalid ratline page');
    if (page.total !== undefined) {
      if (!Number.isSafeInteger(page.total) || page.total < 0 ||
          (expected !== undefined && expected !== page.total)) throw new Error('Ratline total changed');
      expected = page.total;
    }
    for (const item of page.items) {
      if (!item || typeof item !== 'object' || (item.primitiveId && seen.has(item.primitiveId)))
        throw new Error('Invalid or duplicate ratline');
      if (item.primitiveId) seen.add(item.primitiveId);
      result.push(item);
    }
    cursor = page.hasMore ? page.nextCursor : undefined;
    if (page.hasMore && (!page.items.length || typeof cursor !== 'string' || !cursor || cursors.has(cursor)))
      throw new Error('Incomplete ratline pages');
    cursors.add(cursor);
  } while (cursor);
  if (expected !== undefined && expected !== result.length) throw new Error('Ratline count mismatch');
  await available();
  return result;
}

// Rectangle paths encode the top-left corner followed by width and height.
function visitPcbPolygon(arr, absorb) {
  if (!Array.isArray(arr)) return;
  if (arr[0] === 'R') {
    const [, x, y, w, h, rot = 0] = arr;
    const a = rot * Math.PI / 180;
    for (const dx of [0, w]) for (const dy of [0, -h]) {
      absorb(x + dx * Math.cos(a) - dy * Math.sin(a), y + dx * Math.sin(a) + dy * Math.cos(a));
    }
  } else if (arr[0] === 'CIRCLE') {
    const [, x, y, r] = arr;
    absorb(x - r, y - r); absorb(x + r, y + r);
  } else {
    for (let i = 0; i < arr.length; i++) {
      if (Array.isArray(arr[i])) visitPcbPolygon(arr[i], absorb);
      else if (typeof arr[i] === 'number' && typeof arr[i + 1] === 'number') absorb(arr[i], arr[++i]);
    }
  }
}

// Layer-filtered results can pair a valid outline ID with a silk polygon.
// Only use the filtered list as an index. Older APIs need one unfiltered scan.
async function readPcbOutline(call = op => op()) {
  const api = eda.pcb_PrimitivePolyline;
  const byId = typeof api?.get === 'function';
  const rows = await call(() => byId ? api.getAll(undefined, 11) : api?.getAll?.());
  if (!Array.isArray(rows)) throw new Error('Cannot enumerate PCB outline polylines');
  const layer = p => Number(p?.getState_Layer ? p.getState_Layer() : p?.layer);
  const idOf = p => p?.getState_PrimitiveId ? p.getState_PrimitiveId() : p?.primitiveId;
  const paths = [], points = [], seen = new Set();
  for (const row of rows) {
    const lid = layer(row);
    if (!Number.isInteger(lid) || (byId && lid !== 11)) throw new Error('Invalid PCB outline layer');
    if (lid !== 11) continue;
    const id = idOf(row);
    if (byId || id != null) {
      if (typeof id !== 'string' || !id.trim() || seen.has(id)) throw new Error('Invalid or duplicate PCB outline ID');
      seen.add(id);
    }
    let obj = row;
    if (byId) {
      const found = await call(() => api.get(id));
      obj = Array.isArray(found) && found.length === 1 ? found[0] : found;
      if (idOf(obj) !== id || layer(obj) !== 11) throw new Error('PCB outline ID or layer mismatch: ' + id);
    }
    const poly = obj.getState_Polygon ? obj.getState_Polygon() : obj.polygon;
    const path = Array.isArray(poly) ? poly : poly?.getSource ? poly.getSource() : poly?.source;
    if ((path?.[0] === 'R' && !(path[3] > 0 && path[4] > 0)) ||
        (path?.[0] === 'CIRCLE' && !(path[3] > 0)))
      throw new Error('Invalid PCB outline dimensions');
    const start = points.length;
    visitPcbPolygon(path, (x, y) => {
      if (!Number.isFinite(x) || !Number.isFinite(y)) throw new Error('Invalid PCB outline coordinate');
      points.push([x, y]);
    });
    if (points.length - start < 2) throw new Error('Missing PCB outline geometry');
    paths.push(path);
  }
  return { paths, points, all: byId ? undefined : rows };
}

// Scope a write to the selected tab. A command group only covers edits up to commit.
async function requirePcb(config = {}) {
  const active = await eda.dmt_SelectControl.getCurrentDocumentInfo();
  if (active?.documentType !== 3 || !active.uuid || !active.parentProjectUuid ||
      (config.pcbUuid && config.pcbUuid !== active.uuid) ||
      (config.projectId && config.projectId !== active.parentProjectUuid))
    throw new Error('Activate the expected PCB in the working copy');
  return active;
}

async function pcbGroup(title, edit) {
  const doc = eda.pcb_Document;
  const group = await doc.beginCommandGroup(title);
  if (!group?.groupId) throw new Error('Could not open command group');
  try {
    await edit();
    if (!await doc.commitCommandGroup(group.groupId)) throw new Error('Could not commit command group');
  } catch (error) {
    if (!await doc.rollbackCommandGroup(group.groupId)) throw new Error('Check rollback on the copy. ' + error);
    throw error;
  }
}

// Bind a sequence of EDA calls to its original PCB, project and tab. A failed
// check stops further calls and prevents returning a mixed bundle.
async function pinnedPcb(config = {}) {
  const first = await requirePcb(config);
  const scope = { pcbUuid: first.uuid, projectId: first.parentProjectUuid };
  const verify = async () => {
    const active = await requirePcb(scope);
    if (active.tabId !== first.tabId) throw new Error('The active PCB tab changed');
    return active;
  };
  const call = async op => {
    await verify();
    const result = await op();
    await verify();
    return result;
  };
  return { scope, verify, call, tabId: first.tabId };
}

function cleanPcbDrc(check, detail) {
  return check === true && detail?.totalCount === 0 && !detail.error &&
    (detail.passed === undefined || detail.passed === true) &&
    (detail.state === undefined || detail.state === 'passed') &&
    (detail.failedItems === undefined || detail.failedItems === 0) &&
    [detail.errorCount, detail.warningCount].every(n => n == null || n === 0) &&
    [detail.violations, detail.list, detail.items].every(rows => rows == null || (Array.isArray(rows) && !rows.length));
}
