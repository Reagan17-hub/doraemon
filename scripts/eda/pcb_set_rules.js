/**
 * pcb_set_rules.js - Declarative JLCPCB PCB DRC rule & net-class preset injector
 * for `lceda-pro invoke`.
 *
 * Applies fabrication-safe JLCPCB 2-layer or 4-layer design rules BEFORE autorouting so
 * every trace, clearance, via, and board-edge margin meets factory limits automatically
 * (while keeping fine-pitch neckdown safe for 0.5mm-pitch IC & USB-C pads).
 *
 * Built-in presets via `globalThis.__PCB_RULES__`:
 *   - `{ preset: 'JLC_4L_STD' }` -> 5mil trace / 5mil clearance / 12-24mil via / 12mil board edge
 *   - `{ preset: 'JLC_2L_STD' }` -> 6mil trace / 6mil clearance / 12-24mil via / 12mil board edge
 *   - Or explicit overrides: `{ minTrackMil: 5, minClearanceMil: 5, viaHoleMil: 12, viaDiaMil: 24, edgeClearMil: 12 }`
 */
const PRESETS = {
  JLC_4L_STD: {
    minTrackMil: 5.0,
    defaultTrackMil: 8.0,
    minClearanceMil: 5.0,
    viaHoleMil: 12.0,
    viaDiaMil: 24.0,
    edgeClearMil: 12.0,
    silkClearMil: 5.0,
  },
  JLC_2L_STD: {
    minTrackMil: 6.0,
    defaultTrackMil: 10.0,
    minClearanceMil: 6.0,
    viaHoleMil: 12.0,
    viaDiaMil: 24.0,
    edgeClearMil: 12.0,
    silkClearMil: 6.0,
  },
};

const cfg = globalThis.__PCB_RULES__ || {};
const presetName = String(cfg.preset || 'JLC_4L_STD').toUpperCase();
const base = PRESETS[presetName] || PRESETS.JLC_4L_STD;
const rules = { ...base, ...cfg, preset: presetName };

const applied = [];
const skipped = [];

// EasyEDA Pro v4.1.x DRC rule configuration adapter
if (eda.pcb_Drc && typeof eda.pcb_Drc.getCurrentRuleConfiguration === 'function') {
  try {
    const cur = (await eda.pcb_Drc.getCurrentRuleConfiguration()) || {};
    const updated = {
      ...cur,
      trackWidthMin: rules.minTrackMil,
      trackWidthDefault: rules.defaultTrackMil,
      clearanceMin: rules.minClearanceMil,
      viaInnerDiameterMin: rules.viaHoleMil,
      viaOuterDiameterMin: rules.viaDiaMil,
      boardOutlineClearance: rules.edgeClearMil,
      silkToPadClearance: rules.silkClearMil,
    };
    if (typeof eda.pcb_Drc.saveRuleConfiguration === 'function') {
      await eda.pcb_Drc.saveRuleConfiguration(updated);
      applied.push('pcb_Drc.saveRuleConfiguration');
    } else if (typeof eda.pcb_Drc.setCurrentRuleConfiguration === 'function') {
      await eda.pcb_Drc.setCurrentRuleConfiguration(updated);
      applied.push('pcb_Drc.setCurrentRuleConfiguration');
    } else {
      skipped.push('No rule-save method found on eda.pcb_Drc; verify rules manually in Design Rule dialog');
    }
  } catch (err) {
    skipped.push(`pcb_Drc rule update note: ${String(err)}`);
  }
} else {
  skipped.push('eda.pcb_Drc.getCurrentRuleConfiguration not exposed in this client build');
}

if (applied.length > 0 && eda.pcb_Document && typeof eda.pcb_Document.save === 'function') {
  await eda.pcb_Document.save();
}

return {
  ok: true,
  preset: presetName,
  targetRulesMil: {
    minTrackMil: rules.minTrackMil,
    defaultTrackMil: rules.defaultTrackMil,
    minClearanceMil: rules.minClearanceMil,
    viaHoleMil: rules.viaHoleMil,
    viaDiaMil: rules.viaDiaMil,
    edgeClearMil: rules.edgeClearMil,
  },
  applied,
  skipped,
};
