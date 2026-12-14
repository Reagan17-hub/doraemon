# Mode A · From a concept to verified design files

Start at the requested stage. The examples use `python scripts/eda_skill.py` from the skill root. In a project directory, use the absolute path to that dispatcher and to any JS bridge. Replace filenames, session IDs and component lists with the actual project values.

## 1. Requirements and an offline first pass

Use [specification and sourcing](./01-spec-and-sourcing.md) for electrical, mechanical and cost budgets. Use [circuit patterns](./05-circuit-patterns.md) for the relevant interfaces. Check candidate parts against the actual datasheet and current library. Treat prices and stock in examples as historical.

- Record functional blocks, MCU pins, attached devices, debug access, peak and typical current per rail, voltage tolerances and thermal assumptions. Capture board dimensions, layers, mounting holes, connector openings, display/button faces, quantity and cost target. Identify which entries came from the user, a calculation, or a template.
- Use `init` for a workspace or `concept --concept "…" --out design_spec.json --markdown` for a draft. For a full offline pack, run `pipeline --concept "…" --out-dir draft` or `pipeline --spec design_spec.json --out-dir draft` in a fresh directory. Add `--parts-geom parts_geom.json` when available. Compare the resulting [specification](../resources/design_spec.template.json) and pin assignments to the actual request. Resolve omitted features and conflicting defaults before applying plans.
- Review `spec`, `pinmux` and `bus-audit` results. Check fuse/LDO headroom, estimated junction temperature, crystal load, bus addressing and timing assumptions. Use `calc` or the [calculator index](./09-tool-index.md) where the model applies.
- For sourcing, check supplier device identity, package and pinout through `LIB_Device.batchSearchDevices` with the LCSC library where supported. Use `stock --bom BOM.csv --boards 5 --strict-stock` with the requested quantity. Record query date, package, usable stock and Basic/Extended class. Use `stock --search` or `bom-opt --find-alternatives` for candidates, then recheck footprint, function and cost before a swap.
- Start a [design lock](../resources/design_lock.template.json) with actual agreed constraints. Preserve it through layout. Template dimensions and rail limits belong to the example.

## 2. Live desktop and editable schematic

Before project access, use the desktop preflight in [SKILL.md](../SKILL.md). Check installed APIs using `invoke doc --class-name SCH_SourcePrimitiveComponent --method-name replace` or the relevant class. On Windows, the wrapper captures GUI client output. For direct PowerShell calls, pipe to `Out-String` if standard output is empty.

In `half_offline` mode check the local project path. In `ONLINE` mode use the active project identity and supported export methods such as `toB64`. Avoid `getProjectsPaths()` in that mode and opening a duplicate window onto the same cloud project. Confirm the working copy has a separate identity before writing. `--dry-run` inspects the proposed invocation only.

For a scripted run, preview the steps before making changes. Adapt the stage, sheet and project paths to the request.

```text
python scripts/eda_skill.py live-run --stage all --spec design_spec.json --sch-plan sch_plans/P1_plan.json --pcb-place pcb_placement_plan.json --dry-run --out-report LIVE_RUN_PLAN.md
```

A live run writes to the supplied `--session`. Use a verified working copy and confirm that the planned steps match the actual sheet and board. For incremental changes use the [ECO workflow](./08-eco-verification.md) to preserve unrelated work. Review the final exports and DRC independently of each attempted correction.

Read [schematic geometry and electrical rules](./02-schematic-rules.md) before drawing.

1. Capture library geometry with [inspect_parts_geometry.js](../scripts/eda/inspect_parts_geometry.js) and `__LCSC_IDS__`. Verify pin numbers, anchor parity (`odd5` or `even10`) and footprint. Use `sch-plan` for sheets and `sch-gen spec-to-plan` for supported subcircuits. Compare generated `sideStubs`, `staircases` and `noConnects` with the pin map.
2. Lint each [page plan](../resources/sch_page_plan.template.json) using `sch-lint --plan P1.json --parts-geom parts_geom.json --preview-svg P1.svg`. Check intersheet connections with `sch-multipg` and `sch-erc`, each accepting `--plans P1.json P2.json`. Verify refdes and counts with `sch-bom`. Expand file lists explicitly on shells that pass wildcards literally.
3. Build new pages with [build_sch_sheet.js](../scripts/eda/build_sch_sheet.js), `__SCH_PLAN__` and the page JSON. For custom scripts use [sch_geometry_lib.js](../scripts/eda/sch_geometry_lib.js). Place components in manageable batches (20–25 as a starting point) and read back `SCH_SourcePin.getGeometry()`. Keep pins on the 10-grid. Group multi-segment orthogonal wires into one `WIRE`, split T junctions, merge local supply buses with one upright flag each and use horizontal staircase labels. Hide repetitive MPN labels where needed. Mark deliberate NC pins and check reset, boot and chip-select bias against the part requirements.
4. Check [grid and binding](../scripts/eda/verify_sch_grid.js) and [visual geometry](../scripts/eda/audit_sch_aesthetics.js). Run [export_sch_audit.js](../scripts/eda/export_sch_audit.js) with `--unpack-to` for each revision. This saves and synchronizes the schematic. Confirm `drc.passed`, zero reported violations, `netlistExported`, all pages rendered and a populated UID manifest. Check that the rendered area contains the full sheet. Inspect each PNG at label resolution after `visual`.
5. Run `gate --net board.net --json` on the fresh Protel export. Inspect single-pin nets, topology and test access, including shorted passives, supply decoupling, pull-ups, crystal and USB-C networks as applicable. Resolve failures and re-export before PCB sync.

## 3. Placement and copper

Read [PCB rules and fabrication](./03-pcb-dfm-and-fab.md). Confirm the target board editor and the conversion between millimetres and internal units.

1. For a new outline use [create_pcb_outline.js](../scripts/eda/create_pcb_outline.js) with `__BOARD_SPEC__`. Its default replaces existing layer-11 outline polylines. Check stackup, origin and mounting holes before `pcb_Document.importChanges(undefined, true)`.
2. Generate `pcb_placement_plan.json` via `pcb-place`. Inspect the SVG, edge openings, antenna and enclosure clearances, crystal paths, decoupling and MLCC edge margin. Check the [placement trial](../SKILL.md) on failed geometry. Use [apply_pcb_placement.js](../scripts/eda/apply_pcb_placement.js) with `__PCB_PLACE__` on the working copy, then reconcile missing and skipped locked parts. Check pad direction and silkscreen via [pcb_silk_and_orient.js](../scripts/eda/pcb_silk_and_orient.js).
3. Capture [snapshot_pcb.js](../scripts/eda/snapshot_pcb.js) with `--save-value pcb_snapshot.json`. Use `lock init` for a new baseline and reconcile with the existing agreed lock. Keep approved geometry distinct from measurements of a trial.
4. Route critical nets and repeated structures first. Preserve valid existing copper with `KEEP` and actual design rules. For affected versions, [pcb_autoroute_clean.js](../scripts/eda/pcb_autoroute_clean.js) clears inner pours and tracks during a temporary 4L to 2L layer swap. Limit this workaround to a disposable copy where those inner layers may be rebuilt. Set actual plane nets and layer count. Verify the restored stackup, pours, via clearances and connector slot regions. If needed use [pcb_4layer_finalize.js](../scripts/eda/pcb_4layer_finalize.js) and [pcb_stitch_islands.js](../scripts/eda/pcb_stitch_islands.js) on that copy.
5. Run [audit_pcb_rules.js](../scripts/eda/audit_pcb_rules.js). Check live PCB DRC, zero ratlines, inner-plane rules, trace widths and vias. Refresh the snapshot and run `pcb-route` and `pcb-pour` for routed-net and copper checks. Inspect the rendered PCB and compare it with the expected board.

## 4. Manufacturing and handover

Save the working board and export [export_fab_bundle.js](../scripts/eda/export_fab_bundle.js) with `__FAB_CFG__`. Use `{"prefix":"V1","includeOrderUrl":false}` when no order URL was requested. Verify `drc.passed` and `drc.totalCount` independently from the invocation status. Check that the Gerber ZIP, BOM and millimetre Pick-and-Place exports, schematic and PCB images, Protel netlist and fresh snapshot belong to the same revision. Use all rendered pages in place of the one-page example.

```text
python scripts/eda_skill.py gate --mode fab --spec design_spec.json --lock design_lock.json --snapshot pcb_snapshot.json --net board.net --fab-bundle fab_bundle.json --images P1.png V1_PCB.png --skip-online-stock --emit-jlc-dir jlc_smt --write-report fab_report.md --write-html dashboard.html --write-bringup bringup.md --write-json gate.json --json
```

- Capture successful JSON as UTF-8 for downstream checks. Review `gatesExecuted`, `gatesSkipped` and the underlying checks. `--skip-online-stock` skips the stock query. Report that coverage gap when working offline. With an active budget, supply traceable measurements as described in [ECO verification](./08-eco-verification.md).
- Verify `JLC_BOM.csv`, `JLC_CPL.csv` and the polarity checklist against the assembled variant. Use `cross-check` to compare refdes sets. Compare DNP, mounting, fiducial and through-hole exceptions individually. Review the actual Gerber layers and drills.
- If firmware bindings are requested, run `header --spec design_spec.json --verify-net board.net --out-c board_pins.h --out-py board_pins.py`.
- Save the return value with `--save-value fab_bundle.json`. For separately exported files, replace `--fab-bundle fab_bundle.json` with `--gerber V1_Gerber.zip --bom V1_BOM.csv --pnp V1_PickAndPlace.csv`. Record any unavailable DRC or ratline checks.
- For an offline assembly release, follow [the release workflow](./12-release.md). Use `trial-release` to stage the files and rerun checks, or select the reviewed Gerber and one BOM/CPL pair for `release pack --gate-json gate.json --require-gate-pass`. The recipient can use `release verify --archive board.zip --recheck` and an independently received `--expected-sha256`. Report the actual checks, outstanding warnings and any assumptions about stock or cost.
