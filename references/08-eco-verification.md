# Mode B · Incremental revisions and verification

Use [ECO rules](./04-incremental-eco.md) for change classification, ID handling and regression checks. For a two-file review, use the focused comparison commands in [SKILL.md](../SKILL.md).

## 1. Preserve a real baseline

Identify the project, board, revision, working copy and the requested change. Keep pre-edit evidence together, separate from regenerated outputs.

| Evidence | Why it matters |
| --- | --- |
| `design_spec.json`, `design_lock.json` | Mechanical, stackup, power, cost and interface constraints |
| Page plans, Protel netlist and component manifest | Refdes, connected pins and unaffected component Unique IDs |
| PCB snapshot, PnP, BOM, Gerber and renders | Placement, routing, actual parts, board outline and visual comparison |

Capture missing evidence via [schematic export](../scripts/eda/export_sch_audit.js) and [PCB snapshot](../scripts/eda/snapshot_pcb.js) on the appropriate active document. Schematic export saves the open document. For an existing lock, preserve its revision. For a new one, inspect the actual snapshot and use `lock init --snapshot before.json --spec design_spec.json --lock-components J1 SW1 --lock-nets GND SWDIO SWCLK --out design_lock.json` with the agreed constraints. Use `--lock-all` only when every component should stay fixed. Verify the resulting references and nets against the baseline.

## 2. Bound the change

With two page plans, use the following command. For multiple pages, keep per-page output directories and review the combined effects on shared nets.

```text
python scripts/eda_skill.py eco-run plan --before-plan V1.json --after-plan V2.json --before-net before.net --before-snapshot before.json --lock design_lock.json --out-dir eco_plan --json
```

Review `sch_eco.json`, `pcb_unlock.json`, the execution plan and any free-zone suggestions. Without page plans, use `eco-plan plan --net before.net --lock design_lock.json` with explicit affected designators or networks. Confirm that the proposed unlock list matches the change and leaves unrelated components and tracks protected.

- For a compatible part swap, verify pin mapping and footprint and use `SCH_SourcePrimitiveComponent.replace` to preserve Unique ID. Recalculate relevant power, thermal and timing budgets for value changes.
- For a pinout or package change, review each affected pin and footprint. Place additions in spare space or a dedicated page. Use [circuit patterns](./05-circuit-patterns.md) as applicable.
- On a lock conflict, identify the exact field, old and proposed values. Apply only authorized exceptions to a separate lock file using `lock override --lock design_lock.json --out trial_lock.json --rev 1.1 --summary "…"` with the specific unlock option. Check the override history. After verification, `--refresh-from` can restore updated component or outline locks. Review net locks separately.

## 3. Edit the copy and check each boundary

1. Apply the reviewed patch via [apply_sch_eco.js](../scripts/eda/apply_sch_eco.js) using `__SCH_ECO__`. Preserve unaffected pages. After asynchronous replacement, wait for synchronization and read back the actual result before retrying. Export fresh netlist, manifest and renders. Verify schematic DRC and inspect every changed page.
2. Before PCB import, compare Unique IDs using `eco-plan check-uids --before before_manifest.json --after after_manifest.json`. Validate both manifests are populated and cover the relevant components. For `netlist --before before.net --after after.net --locked-net GND SWDIO`, replace example names with the actual locked nets. The check requires each baseline net and its original pins. Review added pins explicitly, including additions to locked networks.
3. On the PCB copy, run [apply_pcb_locks.js](../scripts/eda/apply_pcb_locks.js) with `__ECO_UNLOCK__` and the reviewed unlock file. Inspect counts before `pcb_Document.importChanges(undefined, true)`. Place additions using `freezone --snapshot before.json --layer Bottom --need-w 6 --need-h 6 --near U1` with the actual envelope and anchor. Verify clearances using the real footprint. Remove only invalidated copper on affected nets, route with `existingPrimitiveMode: KEEP`, rebuild pours and recheck DRC, ratlines and rendered PCB.

## 4. Decide using repeatable evidence

Re-export all affected artifacts. Use the same rules and units for both revisions. The base comparison needs netlists, snapshots and the lock. Supply matched before/after pairs for manifest, Gerber and spec checks when available.

```text
python scripts/eda_skill.py eco-run verify --before-net before.net --after-net after.net --lock design_lock.json --before-snapshot before.json --after-snapshot after.json --before-manifest before_manifest.json --after-manifest after_manifest.json --before-gerber V1.zip --after-gerber V2.zip --before-spec V1_spec.json --after-spec V2_spec.json --out-dir eco_verify --json
```

- Check `lock-check --lock design_lock.json --snapshot after.json --json`. Confirm board dimensions, layer count, inner-plane assignment and signal-track count, locked positions, board sides and rotations. Supply snapshot `nets` as a list of names.
- For enabled limits use `metrics.bom_cost_usd`, `metrics.peak_5v_ma` or `metrics.peak_3v3_ma` in an evidence-enriched snapshot. The standard PCB export may lack these. Preserve the raw export and record the source and revision of each actual measurement or calculation. A missing measurement leaves the corresponding check unresolved. Never copy an upper limit into a measurement field to make it pass.
- Inspect `eco-diff`, `gerber-diff` and `bom-diff diff` for unplanned movement, copper changes, substitutions or costs. Confirm side and rotation, variant population and coordinate origin before interpreting differences.
- For a manufacturing handoff use the [fabrication gate](./07-creation-and-fab.md) with `--mode eco`, new-revision inputs, and `--before-spec`, `--before-net`, `--before-bom`, `--before-manifest` and `--after-manifest`. Request `--write-eco-report eco_report.md`. Check actual coverage, fresh DRC evidence and the before/after budgets. Use the [report template](../resources/eco_report.template.md) for additional observations.

Keep a trial only when it resolves the requested issue and its verified differences stay within scope. Preserve the original inputs and the test results for rejected candidates. If a new revision invalidates a baseline, refresh the comparison before applying any result.
