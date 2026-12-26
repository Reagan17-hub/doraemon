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

For file projects, save and close the source or use Save As. Preserve the full directory including the `.eprj3` index, `sch/`, `pcb/`, `panel/` and configuration. Follow the [working copy and session checks](./23-jlceda-layout.md). For `ONLINE` projects avoid `getProjectsPaths()` and opening duplicate windows. Verify the loaded project ID, page, PCB UUID and active tab before writing.

Use this offline plan to review the proposed stages. `--dry-run` previews the invocation only. Use the individual steps below to check actual geometry and routing scope in the editor.

```text
python scripts/eda_skill.py live-run --stage all --spec design_spec.json --sch-plan sch_plans/P1_plan.json --pcb-place pcb_placement_plan.json --dry-run --out-report LIVE_RUN_PLAN.md
```

For incremental changes use the [ECO workflow](./08-eco-verification.md) to preserve unrelated work. Review the final exports and DRC independently of each attempted correction.

Read [schematic geometry and electrical rules](./02-schematic-rules.md) before drawing.

1. Capture library geometry with [inspect_parts_geometry.js](../scripts/eda/inspect_parts_geometry.js) and `__LCSC_IDS__`. Verify pin numbers, anchor parity (`odd5` or `even10`) and footprint. Use `sch-plan` for sheets and `sch-gen spec-to-plan` for supported subcircuits. Compare generated `sideStubs`, `staircases` and `noConnects` with the pin map.
2. Lint each [page plan](../resources/sch_page_plan.template.json) using `sch-lint --plan P1.json --parts-geom parts_geom.json --preview-svg P1.svg`. Check intersheet connections with `sch-multipg` and `sch-erc`, each accepting `--plans P1.json P2.json`. Verify refdes and counts with `sch-bom`. Expand file lists explicitly on shells that pass wildcards literally.
3. Build new pages with [build_sch_sheet.js](../scripts/eda/build_sch_sheet.js), `__SCH_PLAN__` and the page JSON. For custom scripts use [sch_geometry_lib.js](../scripts/eda/sch_geometry_lib.js). Place components in manageable batches (20–25 as a starting point) and read back `SCH_SourcePin.getGeometry()`. Keep pins on the 10-grid. Group multi-segment orthogonal wires into one `WIRE`, split T junctions, merge local supply buses with one upright flag each and use horizontal staircase labels. Hide repetitive MPN labels where needed. Mark deliberate NC pins and check reset, boot and chip-select bias against the part requirements.
4. Check [grid and binding](../scripts/eda/verify_sch_grid.js) and [visual geometry](../scripts/eda/audit_sch_aesthetics.js). Run [export_sch_audit.js](../scripts/eda/export_sch_audit.js) with `--unpack-to` for each revision. This saves and synchronizes the schematic. Confirm `drc.passed`, zero reported violations, `netlistExported`, all pages rendered and a populated UID manifest. Check that the rendered area contains the full sheet. Inspect each PNG at label resolution after `visual`.
5. Run `gate --net board.net --json` on the fresh Protel export. Inspect single-pin nets, topology and test access, including shorted passives, supply decoupling, pull-ups, crystal and USB-C networks as applicable. Resolve failures and re-export before PCB sync.

## 3. Placement and copper

Read [PCB rules and fabrication](./03-pcb-dfm-and-fab.md). Confirm the target board editor and the conversion between millimetres and internal units.

1. Check the linked schematic and review the import preview before updating the target PCB. On a new board with an empty outline, [create_pcb_outline.js](../scripts/eda/create_pcb_outline.js) writes and saves a closed layer-11 path. Supply dimensions, origin, `copper_layers` and any mounting holes in `__BOARD_SPEC__`. The script refuses existing outlines by default. Skip initialization on existing boards. See [outline handling](./03-pcb-dfm-and-fab.md) for replacement limits.
2. Generate `pcb_placement_plan.json` via `pcb-place`. Inspect the SVG, edge openings, antenna and enclosure clearances, crystal paths, decoupling and MLCC edge margin. Check the [placement trial](../SKILL.md) on failed geometry. Use [apply_pcb_placement.js](../scripts/eda/apply_pcb_placement.js) with `dryRun: true` in `__PCB_PLACE__` on the working copy. Check proposed moves, missing parts and lock conflicts before setting `dryRun` to `false` to apply. Check pad direction and silkscreen via [pcb_silk_and_orient.js](../scripts/eda/pcb_silk_and_orient.js).
3. Capture [snapshot_pcb.js](../scripts/eda/snapshot_pcb.js) with `--save-value pcb_snapshot.json`. Use `lock init` for a new baseline and reconcile with the existing agreed lock. Keep approved geometry distinct from measurements of a trial.
4. Route and lock critical paths first. [Preview native routing](./23-jlceda-layout.md) with `pcb_autoroute_clean.js` and `__ROUTE_CFG__`. Supply `mode: "native"`, `dryRun: true`, the existing copper count in `targetLayers` and allowed layer IDs in `routeLayers`. Check the project, PCB, nets and initial ratlines before setting `dryRun` to `false`. Native routing keeps existing copper. Plan new pours separately. Verify `complete`, remaining ratlines, detailed DRC, plane continuity, vias and slot clearances after saving and reopening.
5. Run [audit_pcb_rules.js](../scripts/eda/audit_pcb_rules.js). Check live PCB DRC, zero ratlines, inner-plane rules, trace widths and vias. Refresh the snapshot and run `pcb-route` and `pcb-pour` for routed-net and copper checks. Inspect the rendered PCB and compare it with the expected board.

## 4. Manufacturing and handover

Save the working board and export [export_fab_bundle.js](../scripts/eda/export_fab_bundle.js) with `__FAB_CFG__`. Use `{"prefix":"V1","includeOrderUrl":false,"includeConnectivity":true}` when no order URL was requested. Verify `drc.passed`, zero `drc.totalCount` and zero `ratlines` independently from the invocation status. Check that the Gerber ZIP, BOM and millimetre Pick-and-Place exports, schematic and PCB images, Protel netlist and fresh snapshot belong to the same revision. Compare the PCB netlist and IPC-D-356A against the schematic and fabrication layers. Use all rendered pages in place of the one-page example.

```text
python scripts/eda_skill.py gate --mode fab --spec design_spec.json --lock design_lock.json --snapshot pcb_snapshot.json --net board.net --fab-bundle fab_bundle.json --images P1.png V1_PCB.png --skip-online-stock --emit-jlc-dir jlc_smt --write-report fab_report.md --write-html dashboard.html --write-bringup bringup.md --write-json gate.json --json
```

- Capture successful JSON as UTF-8 for downstream checks. Review `gatesExecuted`, `gatesSkipped` and the underlying checks. `--skip-online-stock` skips the stock query. Report that coverage gap when working offline. With an active budget, supply traceable measurements as described in [ECO verification](./08-eco-verification.md).
- Verify `JLC_BOM.csv`, `JLC_CPL.csv` and the polarity checklist against the assembled variant. Use `cross-check` to compare refdes sets. Compare DNP, mounting, fiducial and through-hole exceptions individually. Review the actual Gerber layers and drills.
- If firmware bindings are requested, run `header --spec design_spec.json --verify-net board.net --out-c board_pins.h --out-py board_pins.py`.
- Save the return value with `--save-value fab_bundle.json`. For separately exported files, replace `--fab-bundle fab_bundle.json` with `--gerber V1_Gerber.zip --bom V1_BOM.csv --pnp V1_PickAndPlace.csv`. Record any unavailable DRC or ratline checks.
- For an offline assembly release, follow [the release workflow](./12-release.md). Use `trial-release` to stage the files and rerun checks, or select the reviewed Gerber and one BOM/CPL pair for `release pack --gate-json gate.json --require-gate-pass`. The recipient can use `release verify --archive board.zip --recheck` and an independently received `--expected-sha256`. Report the actual checks, outstanding warnings and any assumptions about stock or cost.
