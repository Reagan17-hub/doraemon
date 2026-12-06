// Read-only live EasyEDA Pro PCB DRC rule categorizer & top-offender summary.
// Invoked via: python scripts/eda_invoke.py run --session <SID> --script scripts/eda/pcb_drc_summary.js
const cfg = typeof __DRC_SUM_CFG__ !== 'undefined' ? __DRC_SUM_CFG__ : {};
const maxSamples = Number(cfg.maxSamples || 20);

const raw = await eda.pcb_Drc.check(false, false);
const items = Array.isArray(raw) ? raw : (raw && Array.isArray(raw.errors) ? raw.errors : []);
const byCategory = {};
const samples = [];

for (const item of items) {
  const cat = String(item.type || item.ruleName || item.category || item.errorType || 'UNKNOWN');
  byCategory[cat] = (byCategory[cat] || 0) + 1;
  if (samples.length < maxSamples) {
    samples.push({
      category: cat,
      message: String(item.message || item.description || item.name || '').slice(0, 140),
      layer: item.layer || item.layerId || null,
    });
  }
}

return {
  ok: items.length === 0,
  totalViolations: items.length,
  byCategory,
  samples,
};
