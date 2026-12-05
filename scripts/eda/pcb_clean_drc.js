/**
 * pcb_clean_drc.js - Safe degenerate-track, duplicate-copper & Slot-Region bridge cleaner
 * for `lceda-pro invoke`.
 *
 * Cleans common residual autorouter/ECO copper artifacts WITHOUT touching locked primitives:
 *   1. Removes zero-length / degenerate micro-stubs (`length < 1.0 mil`)
 *   2. Deduplicates exact overlapping identical copper segments (same net, layer & endpoints)
 *   3. Removes redundant unlocked outer-layer `GND`/`5V` bridge tracks directly implicated in
 *      `Slot Region` spacing DRC violations when a solid inner plane already carries that net
 *   4. Rebuilds copper pours, re-runs `pcb_Drc.checkDetailed()`, and reports before/after DRC delta
 *
 * Configure via optional `globalThis.__CLEAN_DRC_CFG__`:
 *   { includeLocked: false, minTrackLenMil: 1.0, dryRun: false }
 */
const cfg = globalThis.__CLEAN_DRC_CFG__ || {};
const INCLUDE_LOCKED = Boolean(cfg.includeLocked || false);
const MIN_LEN_MIL = Number(cfg.minTrackLenMil ?? 1.0);
const DRY_RUN = Boolean(cfg.dryRun || false);

const drcBefore = await eda.pcb_Drc.checkDetailed();
const beforeCount = drcBefore?.totalCount ?? null;

// Collect nets carried by solid inner planes (In1=15, In2=16, ...)
const innerPlaneNets = new Set();
const pours = (await eda.pcb_PrimitivePour.getAll()) || [];
for (const p of pours) {
  const lid = Number(typeof p.getState_Layer === 'function' ? p.getState_Layer() : p.layer);
  const net = String(typeof p.getState_Net === 'function' ? p.getState_Net() : (p.net || '')).trim();
  if (lid >= 15 && lid <= 46 && net) innerPlaneNets.add(net);
}

// Collect IDs implicated in Slot Region spacing violations (if provided by checkDetailed)
const slotViolationIds = new Set();
const drcItems = drcBefore?.list || drcBefore?.items || drcBefore?.violations || [];
if (Array.isArray(drcItems)) {
  for (const it of drcItems) {
    const desc = JSON.stringify(it || '');
    if (/slot\s*region/i.test(desc)) {
      for (const key of ['primitiveId', 'primitiveId1', 'primitiveId2', 'obj1Id', 'obj2Id', 'id1', 'id2']) {
        if (it[key]) slotViolationIds.add(String(it[key]));
      }
    }
  }
}

const lines = (await eda.pcb_PrimitiveLine.getAll()) || [];
const seenKeys = new Set();
const degenerateIds = [];
const duplicateIds = [];
const slotBridgeIds = [];

const round1 = (v) => Math.round(Number(v || 0) * 10) / 10;

for (const ln of lines) {
  const lid = Number(typeof ln.getState_Layer === 'function' ? ln.getState_Layer() : ln.layer);
  if (!(lid === 1 || lid === 2 || (lid >= 15 && lid <= 46))) continue;
  const locked = Boolean(typeof ln.getState_PrimitiveLock === 'function' ? ln.getState_PrimitiveLock() : ln.primitiveLock);
  if (locked && !INCLUDE_LOCKED) continue;

  const pid = String(typeof ln.getState_PrimitiveId === 'function' ? ln.getState_PrimitiveId() : (ln.primitiveId || ''));
  if (!pid) continue;
  const net = String(typeof ln.getState_Net === 'function' ? ln.getState_Net() : (ln.net || '')).trim();
  const x1 = Number(typeof ln.getState_StartX === 'function' ? ln.getState_StartX() : (ln.startX || 0));
  const y1 = Number(typeof ln.getState_StartY === 'function' ? ln.getState_StartY() : (ln.startY || 0));
  const x2 = Number(typeof ln.getState_EndX === 'function' ? ln.getState_EndX() : (ln.endX || 0));
  const y2 = Number(typeof ln.getState_EndY === 'function' ? ln.getState_EndY() : (ln.endY || 0));

  const segLen = Math.hypot(x2 - x1, y2 - y1);
  if (segLen < MIN_LEN_MIL) {
    degenerateIds.push(pid);
    continue;
  }

  const pA = `${round1(x1)},${round1(y1)}`;
  const pB = `${round1(x2)},${round1(y2)}`;
  const key = `${lid}|${net}|${pA < pB ? pA + '>' + pB : pB + '>' + pA}`;
  if (seenKeys.has(key)) {
    duplicateIds.push(pid);
    continue;
  }
  seenKeys.add(key);

  if ((lid === 1 || lid === 2) && innerPlaneNets.has(net) && slotViolationIds.has(pid)) {
    slotBridgeIds.push(pid);
  }
}

const toDelete = Array.from(new Set([...degenerateIds, ...duplicateIds, ...slotBridgeIds]));
if (!DRY_RUN && toDelete.length > 0) {
  await eda.pcb_PrimitiveLine.delete(toDelete);
  if (eda.pcb_PrimitivePour && typeof eda.pcb_PrimitivePour.rebuildAllCopperRegions === 'function') {
    await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  }
  if (eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
    await eda.pcb_Document.save();
  }
}

const drcAfter = (!DRY_RUN && toDelete.length > 0) ? await eda.pcb_Drc.checkDetailed() : drcBefore;
const afterCount = drcAfter?.totalCount ?? null;

return {
  ok: afterCount === 0 || (beforeCount !== null && afterCount !== null && afterCount <= beforeCount),
  dryRun: DRY_RUN,
  drcBefore: beforeCount,
  drcAfter: afterCount,
  removedTotal: toDelete.length,
  removedDegenerate: degenerateIds.length,
  removedDuplicates: duplicateIds.length,
  removedSlotBridges: slotBridgeIds.length,
};
