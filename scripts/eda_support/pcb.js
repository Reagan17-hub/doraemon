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
