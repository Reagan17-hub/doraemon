/**
 * apply_pcb_locks.js - ECO pre-sync / pre-route lock protector for `lceda-pro invoke`.
 *
 * Locks (`primitiveLock: true`) every unaffected component, copper track, and via in PCB1
 * BEFORE calling `pcb_Document.importChanges()` and `startAutoRouting({ existingPrimitiveMode: KEEP })`,
 * while leaving only ECO-affected designators and nets unlocked for surgical edits.
 *
 * How to configure before invoking:
 *   Copy to a scratch file and set `UNLOCK_DESIGNATORS` and `UNLOCK_NETS`, OR prepend:
 *     globalThis.__ECO_UNLOCK__ = { designators: ['BZ1', 'R12'], nets: ['BUZZ_PWM', 'GND'] };
 */
const cfg = globalThis.__ECO_UNLOCK__ || {};
const UNLOCK_DESIGNATORS = new Set((cfg.designators || []).map((s) => String(s).toUpperCase()));
const UNLOCK_NETS = new Set((cfg.nets || []).map((s) => String(s)));
const DELETE_UNLOCKED_NET_TRACKS = Boolean(cfg.deleteUnlockedNetTracks || false);

const stats = {
  componentsLocked: 0,
  componentsUnlocked: 0,
  tracksLocked: 0,
  tracksUnlocked: 0,
  tracksDeleted: 0,
  viasLocked: 0,
  viasUnlocked: 0,
};

// 1. Components
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
for (const c of comps) {
  const des = String(typeof c.getState_Designator === 'function' ? c.getState_Designator() : c.designator || '').toUpperCase();
  const pid = typeof c.getState_PrimitiveId === 'function' ? c.getState_PrimitiveId() : c.primitiveId;
  const shouldLock = !UNLOCK_DESIGNATORS.has(des);
  await eda.pcb_PrimitiveComponent.modify(pid, { primitiveLock: shouldLock });
  if (shouldLock) stats.componentsLocked++;
  else stats.componentsUnlocked++;
}

// 2. Copper tracks (lines on copper layers 1, 2, 15..46)
const lines = (await eda.pcb_PrimitiveLine.getAll()) || [];
const toDeleteLineIds = [];
for (const ln of lines) {
  const lid = Number(typeof ln.getState_Layer === 'function' ? ln.getState_Layer() : ln.layer);
  if (!(lid === 1 || lid === 2 || (lid >= 15 && lid <= 46))) continue;
  const net = String(typeof ln.getState_Net === 'function' ? ln.getState_Net() : ln.net || '');
  const pid = typeof ln.getState_PrimitiveId === 'function' ? ln.getState_PrimitiveId() : ln.primitiveId;
  const affected = UNLOCK_NETS.has(net);
  if (affected && DELETE_UNLOCKED_NET_TRACKS) {
    toDeleteLineIds.push(pid);
  } else {
    await eda.pcb_PrimitiveLine.modify(pid, { primitiveLock: !affected });
    if (affected) stats.tracksUnlocked++;
    else stats.tracksLocked++;
  }
}
if (toDeleteLineIds.length > 0) {
  await eda.pcb_PrimitiveLine.delete(toDeleteLineIds);
  stats.tracksDeleted = toDeleteLineIds.length;
}

// 3. Vias
if (eda.pcb_PrimitiveVia && typeof eda.pcb_PrimitiveVia.getAll === 'function') {
  const vias = (await eda.pcb_PrimitiveVia.getAll()) || [];
  for (const v of vias) {
    const net = String(typeof v.getState_Net === 'function' ? v.getState_Net() : v.net || '');
    const pid = typeof v.getState_PrimitiveId === 'function' ? v.getState_PrimitiveId() : v.primitiveId;
    const shouldLock = !UNLOCK_NETS.has(net);
    await eda.pcb_PrimitiveVia.modify(pid, { primitiveLock: shouldLock });
    if (shouldLock) stats.viasLocked++;
    else stats.viasUnlocked++;
  }
}

return { ok: true, unlockDesignators: Array.from(UNLOCK_DESIGNATORS), unlockNets: Array.from(UNLOCK_NETS), stats };
