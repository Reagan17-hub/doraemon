---
name: eda-concept-to-fab
description: >-
  Create or revise EasyEDA Pro / JLCEDA Pro hardware projects from concept through fabrication.
  Use for schematics, PCB layout, locked-constraint ECOs, manufacturing exports, and focused
  reviews of existing board artifacts such as BOM revisions, placement files, or Gerbers.
---

# EDA Concept-to-Fab & Incremental ECO Skill

Turn a product concept into a verified, manufacturable PCB project in EasyEDA Pro / JLCEDA Pro (`lceda-pro`), and execute surgical incremental revisions (ECO) on existing projects without breaking locked constraints.

## Core Principles & Hard Gates

1. **Authoritative CLI Discovery**: Never guess API signatures. Always verify installed client behavior with `lceda-pro --help` and `lceda-pro doc api --class-name <Class> [--method-name <Method>]`.
2. **PowerShell Output Rule (Windows)**: Direct capture (`$x = & lceda-pro ...` or `> out.txt`) yields empty stdout on Windows GUI binaries. Prefer [scripts/eda_invoke.py](./scripts/eda_invoke.py) (which captures stdout reliably cross-platform, injects JS configs, saves evidence, and unpacks bundles automatically), or pipe direct PowerShell commands through `| Out-String`.
3. **Zero Silent Failures**: Inspect the top-level JSON `ok` field on every command, inspect `value` on every `invoke`, persist step JSON evidence under `<work>/evidence/`, and verify all output files on disk.
4. **Mandatory Visual Self-Audit**: Never declare a schematic or PCB complete on DRC alone. Render every schematic page with `SCH_Document.renderRegion` and the PCB with `DMT_EditorControl.getCurrentRenderedAreaImage`, and inspect every image before proceeding.
5. **Constraint Lock Discipline**: Every project maintains a persistent `design_lock.json` recording locked board outline, stackup, mounting/interface coordinates, power/cost budgets, and locked primitives. Incremental revisions MUST pass `scripts/lock_diff_guard.py`.
6. **Session & Order Safety**: Close every CLI-created session with `session close --session <id> --destroy`. **Never** close or abort a user-opened session (`origin: "user"`). For ordering (`getPcbOrderUrl`), return the URL and wait for explicit user confirmation before opening it.

---

## Trial repairs and verify the result

When a review uncovers a reproducible issue and the user requests repair, capture the failing gate, input revision and applicable design locks. Create a separate editable project copy, apply one evidence-backed correction there, regenerate the affected exports, and rerun the same gate with identical inputs and options apart from the revised files. Also rerun dependent gates and compare connectivity, placement or BOM changes against the intended change. Keep the copy only when the target failure clears and the comparison shows no unintended changes or new failures. Otherwise discard the trial copy and retain the diagnostics. Report the change, before/after findings, and the retained artifact or reason for rejection. Leave the original project available as the baseline.

For a Protel export with known missing endpoints, use `python scripts/eda_skill.py trial-netlist --net board.net --connections additions.json --out-dir trial-01`. Supply a fresh directory and a JSON mapping such as `{"SDA":["J1-3"]}` only when a schematic or verified pin map establishes that connection. Pass the same `--require-net` assertions used for the baseline. The command keeps `candidate.net` only if the baseline fails, the revised netlist passes, and its parsed changes exactly match the proposed additions. Inspect `trial.json` for the decision. An accepted export demonstrates the connectivity edit; apply it in an editable project copy and re-export before claiming the schematic is repaired.

## Mode Selection

Choose the workflow from the requested deliverable. Resolve script paths relative to this skill's directory and user input paths relative to the user's project.

- **Focused artifact review**: When the user supplies exported files for a single check, use the matching helper directly. For two BOM revisions, run `python scripts/eda_skill.py bom-diff diff --before OLD.csv --after NEW.csv --out-md BOM_DIFF.md --json`. If the command reports an input error, identify the affected file and request the missing component column or a corrected export. On success, inspect the SKU, quantity and designator changes. Report the scope as a BOM comparison. An EDA session is only needed for steps that access the live design.

- **Mode A — End-to-End Creation (`Concept → Fab`)**: User describes a new hardware product / board idea from scratch. Follow **Workflow A (Phases 0–5)**.
- **Mode B — Incremental Revision (`ECO on Existing Project`)**: User adds features, changes specs/parts/interfaces, or modifies an existing design. Follow **Workflow B (Phases E1–E5)**.

---

## Workflow A: Concept-to-Fab (End-to-End)

### Phase 0 — Environment & User Confirmation
1. Run `python scripts/eda_invoke.py preflight --save-evidence <work>/evidence/preflight.json` (which executes `doctor`, `mode query`, and `session list` in one call).
   - If `connected: false`, ask the user to launch the desktop client (online browser edition is unsupported).
   - Note client mode (`half_offline` supports local `.eprj3` folders; `ONLINE` saves to cloud and supports `toB64` local file export; do not call `getProjectsPaths()` in `ONLINE` mode).
   - **Cloud single-window lock**: In `ONLINE` mode, do not open the same cloud project in two windows simultaneously; if the target project is already open in the user's window, either operate in that active session (without closing it) or create a clean new project in a CLI session.
2. Confirm any unspecified user decisions before creating/mutating: project friendly name, `projectName`, target mode/output directory, and whether ordering is desired. Do not invent user-facing project names if unspecified.

### Phase 1 — Concept Decomposition & Constraint Modeling
Read [01-spec-and-sourcing.md](./references/01-spec-and-sourcing.md) and [05-circuit-patterns.md](./references/05-circuit-patterns.md), scaffold the project workspace via [scripts/init_project.py](./scripts/init_project.py), and compile the user's one-sentence product idea into an initial budgeted/pin-muxed `design_spec.json` via [scripts/concept_to_spec.py](./scripts/concept_to_spec.py) (or customize [design_spec.template.json](./resources/design_spec.template.json)).
1. Decompose the one-sentence product idea into:
   - **Functional blocks & interfaces** (MCU, power tree, sensors/actuators, IO, debug/boot).
   - **Electrical & power budget** (rails, peak/typical current per rail, fuse/LDO headroom, logic-level compatibility & 5V tolerance).
   - **Mechanical & stackup constraints** (board dimensions, layer stackup e.g. 2-layer vs 4-layer L1/In1/In2/L4, edge connector & button/display faces, mounting holes).
   - **BOM cost & sourcing constraints** (target unit BOM cost, JLC SMT Basic preference, minimum stock threshold).

### Phase 2 — Component Selection & Live JLC SMT Verification
Read [01-spec-and-sourcing.md](./references/01-spec-and-sourcing.md).
1. Use `LIB_Device.batchSearchDevices({ uid: 'lcsc', queries: [...] })` to discover candidate parts with real LCSC C-numbers (reject community pseudo-IDs like `C99xxxxxxx`).
2. Run [jlc_stock_check.py](./scripts/jlc_stock_check.py) on all candidate C-numbers to verify **real-time JLC SMT stock** (concurrent queries), Basic vs Extended class, package, and unit price, and compute single-board BOM cost against budget. If any part is out-of-stock or low-stock, use `jlc_stock_check.py --search "<keyword>" [--basic-only]` or [bom_optimizer.py](./scripts/bom_optimizer.py) (`--find-alternatives`) to optimize extended feeder fees, evaluate 1/5/10/50/100 batch landed cost, and discover in-stock JLC SMT substitutes.
3. Run [spec_budget_audit.py](./scripts/spec_budget_audit.py) and [pinmux_audit.py](./scripts/pinmux_audit.py) on `<outDir>/design_spec.json` to mathematically verify power-rail headroom vs fuse/LDO ratings, LDO junction temperature `T_j`, crystal `C_L` match, zero MCU pin-mux collisions, 5V-tolerant bus compatibility, and BOM budget before drawing schematics. Use [pcb_calc.py](./scripts/pcb_calc.py) for exact IPC-2221 trace/via current widths, crystal `C1/C2` E12 selection, Buck/LDO feedback dividers, and LED resistor wattage sizing.
4. Verify every selected part's exact symbol pinout, footprint, and required 10-grid anchor parity (`odd5` vs `even10`) via [scripts/eda/inspect_parts_geometry.js](./scripts/eda/inspect_parts_geometry.js) before drawing a single wire.
5. Initialize [design_lock.template.json](./resources/design_lock.template.json) as `<outDir>/design_lock.json` capturing the agreed baseline constraints.

### Phase 3 — Editable Schematic Generation & Visual Gate
Read [02-schematic-rules.md](./references/02-schematic-rules.md) before writing schematic scripts.
1. Generate a guaranteed non-overlapping multi-page A4/A3 functional-block floorplan via [scripts/sch_layout_planner.py](./scripts/sch_layout_planner.py), auto-compile the MCU core (geometry-aware `sideStubs`/`staircases`/`noConnects`) + 10 standard hardware sub-circuits (`usbc_power`, `lipo_charger`, `buck_dcdc`, `xtal_hse`, `decoupling_bank`, `swd_reset_boot`, `i2c_pullups`, `mosfet_driver`, `rs485_can`, `led-matrix`, or end-to-end `spec-to-plan`) via [scripts/sch_subcircuit_gen.py](./scripts/sch_subcircuit_gen.py), lint + preview offline with real symbol geometry via [scripts/sch_plan_lint.py](./scripts/sch_plan_lint.py) (`--parts-geom parts_geom.json --preview-svg`), audit multi-page cross-sheet consistency via [scripts/sch_multipg_audit.py](./scripts/sch_multipg_audit.py), and extract/verify a pre-EDA BOM + reference designator hygiene via [scripts/sch_bom_extract.py](./scripts/sch_bom_extract.py) before touching `lceda-pro`.
2. Build clean, framed functional blocks via [scripts/eda/build_sch_sheet.js](./scripts/eda/build_sch_sheet.js) (or custom `SCH_Source*` scripts using [scripts/eda/sch_geometry_lib.js](./scripts/eda/sch_geometry_lib.js)):
   - Batch placement in chunks of 20–25 components; read back exact pin coordinates via `SCH_SourcePin.getGeometry()`.
   - Align component anchor parity so every pin lands on the exact 10-grid (`0 NETOBJECTONGRID`).
   - Connect same-module pins with **real orthogonal wires** and **merged power/GND buses** (one upright flag per bus; never stack flags on adjacent 10-unit pins).
   - Bundle every multi-segment net into **one unified `WIRE` group** (`line: [[...], [...]]`).
   - Use horizontal staircase fanouts for top/bottom IC pins so net labels never overlap or rotate 90° into each other.
   - Hide verbose MPN `Name` attributes on large homogeneous arrays (`updateAttribute(..., key: 'Name', valueVisible: false)`).
   - Explicitly set `SCH_SourcePin.setNoConnect()` on intentional NC pins, and never leave boot/CS/reset pins floating (`BOOT1` pulldown, `SPI CS` pullup, `NRST` RC).
3. Run [scripts/eda/verify_sch_grid.js](./scripts/eda/verify_sch_grid.js) (10-grid parity & binding hygiene), [scripts/eda/audit_sch_aesthetics.js](./scripts/eda/audit_sch_aesthetics.js) (flag/symbol overlap, title-block intrusion & stub-ratio check), and [scripts/eda/export_sch_audit.js](./scripts/eda/export_sch_audit.js) (unpacked via `python scripts/run_gate.py --unpack-bundle <json> --out-dir <outDir>`) to execute the complete schematic audit gate:
   - **Visual Audit**: Run [visual_png_audit.py](./scripts/visual_png_audit.py) on every rendered page PNG (`renderRegion`, width `2400px`) to mathematically reject blank/black/clipped renders, then inspect every PNG visually with `read_file`. Fix any overlap/clipping immediately.
   - **Electrical & Topology Audit**: Run [netlist_audit.py](./scripts/netlist_audit.py) AND [erc_topology_audit.py](./scripts/erc_topology_audit.py) on the exported Protel 2.0 netlist to verify component count, 0 single-pin nets, 0 shorted passives/unbuffered LEDs, IC decoupling, I2C pullups, SPI CS/BOOT/NRST strapping, crystal caps, and independent USB-C CC pulldowns.
   - **DRC Gate**: `SCH_Drc.check(true, false, true)` MUST reach `violationCount === 0` (`drcPassed: true`).

### Phase 4 — PCB Generation, Placement, Routing & DRC Zeroing
Read [03-pcb-dfm-and-fab.md](./references/03-pcb-dfm-and-fab.md) before writing PCB scripts.
1. Open `PCB1`, run [scripts/eda/create_pcb_outline.js](./scripts/eda/create_pcb_outline.js) (`--config-var __BOARD_SPEC__ --config-file design_spec.json`) to configure copper layers (`2`/`4`), draw the exact board outline (`layerId = 11`), and place mounting holes, then run `pcb_Document.importChanges(undefined, true)`.
2. Generate a collision-free placement blueprint (`pcb_placement_plan.json` + SVG preview) via [scripts/pcb_place_planner.py](./scripts/pcb_place_planner.py), apply it lock-safely via [scripts/eda/apply_pcb_placement.js](./scripts/eda/apply_pcb_placement.js) (placing edge connectors flush & locked, MCU at core, crystal/decoupling tight, MLCCs `>= 2mm` from edges), and run [scripts/eda/pcb_silk_and_orient.js](./scripts/eda/pcb_silk_and_orient.js) to mathematically verify every edge connector's SMD pads face INWARD (opening OUTWARD) and silkscreen meets JLCPCB `>= 6/32 mil` DFM limits.
3. Capture `pcb_snapshot.json` via [scripts/eda/snapshot_pcb.js](./scripts/eda/snapshot_pcb.js) and lock baseline mechanical/stackup/budget constraints into `design_lock.json` via [scripts/lock_manager.py](./scripts/lock_manager.py) (`init`).
4. Route cleanly:
   - Pre-route deterministic regular structures (e.g. LED matrices) with locked tracks and DRC-compliant vias (`>= 12mil/24mil` default).
   - **Turnkey 4-Layer `ULTRA_FAST` Workaround**: Run [scripts/eda/pcb_autoroute_clean.js](./scripts/eda/pcb_autoroute_clean.js) (automatically drops to 2L, routes L1/L4 with `ULTRA_FAST` + `KEEP`, restores 4L solid `In1`/`In2` inset pours, and rebuilds copper; or run [scripts/eda/pcb_4layer_finalize.js](./scripts/eda/pcb_4layer_finalize.js) manually).
   - If isolated power/GND islands remain, run [scripts/eda/pcb_stitch_islands.js](./scripts/eda/pcb_stitch_islands.js) to stitch them into `In1`/`In2` using clearance-verified `12/24mil` vias (`>= 23 mil` distance from every other-net L1/L4 track, pad, and via).
   - Check for any track violating connector `Slot Region` clearance.
5. **PCB SI/PI, DRC Gate & Visual Audit**: Run [scripts/eda/audit_pcb_rules.js](./scripts/eda/audit_pcb_rules.js) (0 inner-layer tracks, min via/trace rules, 0 ratlines, categorized `PCB_Drc` `totalCount === 0`), refresh `pcb_snapshot.json` and run [scripts/pcb_route_audit.py](./scripts/pcb_route_audit.py) (IPC-2221 power-rail width/via budget, differential pair length-matching skew, crystal trace length/via cap), and inspect `pcb_final.png` visually.

### Phase 5 — Manufacturing Export, DFM Audit & Handover
1. Save PCB and export using [scripts/eda/export_fab_bundle.js](./scripts/eda/export_fab_bundle.js) (decoded to disk via `python scripts/run_gate.py --unpack-bundle <json> --out-dir <outDir>`) + [scripts/eda/snapshot_pcb.js](./scripts/eda/snapshot_pcb.js):
   - Gerber ZIP (`pcb_ManufactureData.getGerberFile`)
   - BOM XLSX + UTF-8 CSV (`pcb_ManufactureData.getBomFile`)
   - Pick-and-Place XLSX + UTF-8 CSV in `mm` (`pcb_ManufactureData.getPickAndPlaceFile`)
   - Schematic PNGs + PCB PNG + Protel2 Netlist + `pcb_snapshot.json`
   - Optional PCB Order URL (`pcb_ManufactureData.getPcbOrderUrl()` — return URL, do not auto-open)
2. Run the **Unified Closed-Loop Gate** [scripts/run_gate.py](./scripts/run_gate.py) (`--mode fab --images <sch_and_pcb_pngs> --emit-jlc-dir <outDir>/jlc_smt --write-report <outDir>/fab_report.md --write-html <outDir>/review_dashboard.html --write-bringup <outDir>/bringup_checklist.md`) to execute all 13 closed-loop verification gates (`jlc_stock_check`, `gerber_dfm_audit`, `gerber_layer_audit`, `netlist_audit`, `erc_topology_audit`, `dft_bringup_audit`, `pcb_layout_audit`, `visual_png_audit`, `lock_diff_guard`, `spec_budget_audit`, `pinmux_audit`, `cross_artifact_sync`, plus `unique_id_guard` in ECO mode), generate ready-to-upload `JLC_BOM.csv` / `JLC_CPL.csv` / `SMT_POLARITY_CHECKLIST.md`, and emit `fab_report.md`, `review_dashboard.html`, and `bringup_checklist.md` in one shot. Supply the exported netlist via `--net` for the bring-up checklist and all three fabrication inputs (`--gerber`, `--bom`, `--pnp`) for the JLC assembly files. Confirm `OVERALL RESULT: PASS`.
3. Generate synced firmware pin definitions (`board_pins.h` / `board_pins.py`) via [scripts/gen_board_header.py](./scripts/gen_board_header.py) (`--spec design_spec.json --verify-net <NET.net>`) and package all verified manufacturing artifacts (`Gerber`, `JLC_BOM/CPL`, `design_spec/lock`, `board_pins.h`, reports, dashboard, PNGs) into an immutable SHA-256 signed release archive via [scripts/release_pack.py](./scripts/release_pack.py) (`pack` + `verify`).
4. Close any CLI-opened session (`session close --session <id> --destroy`) and report project location, BOM/cost/stock table, DRC/DFM results, exported artifact & release archive paths, order URL, and session status.

---

## Workflow B: Incremental Revision (ECO on Existing Project)

Read [04-incremental-eco.md](./references/04-incremental-eco.md) in full before modifying any existing project.

### Phase E1 — Load Baseline & Lock Snapshot
1. Open or attach to the target project and load `<outDir>/design_lock.json` and `design_spec.json`. If `design_lock.json` is absent, capture `before_pcb_snapshot.json` via [scripts/eda/snapshot_pcb.js](./scripts/eda/snapshot_pcb.js) and bootstrap `design_lock.json` via [scripts/lock_manager.py](./scripts/lock_manager.py) (`init --lock-all` or `--lock-components ...`) before making any edit.
2. Save pre-ECO snapshots: `before_spec.json`, `before_netlist.net` + `Unique ID` manifest (via [scripts/eda/export_sch_audit.js](./scripts/eda/export_sch_audit.js)), `before_pcb_snapshot.json`, and `before_bom.csv`.

### Phase E2 — ECO Impact Analysis
Run [scripts/eco_planner.py](./scripts/eco_planner.py) (`plan --net before_netlist.net --lock design_lock.json ...`) to compute the exact netlist blast radius, detect conflicts with locked components/nets, and generate the `globalThis.__ECO_UNLOCK__` header for `apply_pcb_locks.js`. Classify every requested change before touching the design:
- **Part swap (same footprint/pinout)**: Use `SCH_SourcePrimitiveComponent.replace` to **preserve `Unique ID`** so PCB footprint position and routing remain linked.
- **Parameter / passive value change**: Replace or update value with verified LCSC C-number; re-verify power/thermal/RC timing impact.
- **Circuit addition / interface change**: Consult [05-circuit-patterns.md](./references/05-circuit-patterns.md) and add new primitives on spare sheet space or a dedicated new page without moving or deleting unaffected components.
- **Locked constraint override**: If the user's change conflicts with an entry in `design_lock.json`, explicitly highlight the conflict, confirm unlocking ONLY that specific constraint, and record the override via [scripts/lock_manager.py](./scripts/lock_manager.py) (`override --rev ... --summary ...`).

### Phase E3 — Surgical Schematic Edit & Netlist Regression
1. Apply minimal targeted schematic edits: optionally compile `sch_eco.json` declaratively from `before_plan.json` vs `after_plan.json` via [scripts/sch_plan_diff.py](./scripts/sch_plan_diff.py) (`--lock design_lock.json --out-eco sch_eco.json`), then execute [scripts/eda/apply_sch_eco.js](./scripts/eda/apply_sch_eco.js) (`replace` preserving `Unique ID` + 1.5s async settle, incremental `addComponents`/`addConnections`, targeted `removeDesignators`; never wipe/rebuild unaffected pages or components).
2. Visually inspect rendered PNGs (`renderRegion`) of every modified page.
3. Run `SCH_Drc.check` (`violationCount === 0`), run [eco_planner.py](./scripts/eco_planner.py) (`check-uids --before ... --after ...`) to prove **0 unaffected components mutated their `Unique ID`** before PCB sync, and run [netlist_audit.py](./scripts/netlist_audit.py) with `--before before_netlist.net --after after_netlist.net` to verify **only intended nets/components changed** and 0 unintended regressions occurred.

### Phase E4 — Incremental PCB Sync & Constrained Re-Routing
1. Before `importChanges`, run [scripts/eda/apply_pcb_locks.js](./scripts/eda/apply_pcb_locks.js) (configuring `globalThis.__ECO_UNLOCK__` with ONLY the affected designators/nets) to lock (`primitiveLock: true`) every unaffected component, track, and via.
2. Run `pcb_Document.importChanges(undefined, true)`.
3. Use [scripts/pcb_freezone_finder.py](./scripts/pcb_freezone_finder.py) (`--snapshot before_pcb_snapshot.json --layer Bottom --need-w ... --need-h ... --near <anchor>`) to compute guaranteed collision-free `(x_mm, y_mm)` slots, and place only newly added/changed footprints there without moving locked components.
4. Delete only invalidated tracks on affected nets, run `startAutoRouting` with `existingPrimitiveMode: KEEP` (preserving all locked copper!), rebuild inner/outer pours, and clear `PCB_Drc` to `totalCount === 0`.

### Phase E5 — Closed-Loop ECO Verification & Report
Export updated fab files via [scripts/eda/export_fab_bundle.js](./scripts/eda/export_fab_bundle.js) and capture `after_pcb_snapshot.json` via [scripts/eda/snapshot_pcb.js](./scripts/eda/snapshot_pcb.js), then run the **Unified ECO Gate** [scripts/run_gate.py](./scripts/run_gate.py) (`--mode eco --write-eco-report <outDir>/eco_report.md`) to verify all five pillars in one closed loop:
1. **Electrical**: `SCH DRC = 0`, `PCB DRC = 0`, and `netlist_audit.py --before/--after` diff matches ECO intent with 0 locked-net regressions.
2. **Locked Constraints**: `lock_diff_guard.py` confirms 0 unauthorized drift on board outline, stackup, inner planes, locked component `(x, y, layer, rotation)`, locked nets, and budgets; check the snapshot contains the locked outline dimensions, stackup and component rotations. For ECO connectivity comparisons, supply the pre-ECO netlist containing every locked net. The netlist guard checks that existing endpoints survive and lists added endpoints for review. For locked nets, supply snapshot `nets` as a list of names. For each enabled budget, supply its numeric metric in `metrics` (`bom_cost_usd`, `peak_5v_ma`, or `peak_3v3_ma`). Missing evidence fails the guard; use its diagnostics to complete the snapshot. Optionally render a visual before/after displacement overlay via [scripts/eco_visual_diff.py](./scripts/eco_visual_diff.py) (`--out-html eco_visual_diff.html`).
3. **DFM & Sourcing**: `jlc_stock_check.py --compare-before` + `gerber_dfm_audit.py` (layers, GKO size, DRL min drill, BOM LCSC, PnP overlaps).
4. **Impacted Key Metrics**: `spec_budget_audit.py --before/--spec` recomputes power/fuse headroom, LDO `T_j`, crystal `C_L`, bus tolerance, and BOM delta, writing the verified report into `eco_report.md`.

---

## Bundled Scripts, EDA Bridges & Templates

| Asset | Purpose |
|---|---|
| [scripts/eda_skill.py](./scripts/eda_skill.py) | Unified single-entrypoint CLI dispatcher (`list`, `pipeline`, `concept`, `sch-gen`, `pcb-place`, `gate`, `eco-plan`, `header`, `release`, `test`) |
| [scripts/concept_pipeline.py](./scripts/concept_pipeline.py) | One-shot Pre-EDA hardware compiler chaining Concept → Spec → Audits → Multi-Page Sch → Pre-BOM → Review Pack → PCB Plan → Firmware Headers |
| [scripts/init_project.py](./scripts/init_project.py) | Scaffolds standardized Mode A/B workspace (`evidence/`, `outputs/`, `jlc_smt/`, `eco/`, `design_spec.json`, `design_lock.json`) |
| [scripts/concept_to_spec.py](./scripts/concept_to_spec.py) | Compiles a one-sentence Chinese/English hardware idea into a budgeted, pin-muxed `design_spec.json` |
| [scripts/eda_invoke.py](./scripts/eda_invoke.py) | Cross-platform `lceda-pro` CLI runner (`preflight`, `run`, `doc`), JS config injector, evidence logger & unpacker |
| [scripts/run_gate.py](./scripts/run_gate.py) | Unified 13-gate closed-loop runner (`fab` & `eco`), unpacker, Markdown/HTML/BringUp report, 0–100 score & remediation engine |
| [scripts/design_review_score.py](./scripts/design_review_score.py) | Transparent 0–100 5-pillar Hardware Readiness & Design-Margin Scorecard (`A+`..`F`) |
| [scripts/remediation_advisor.py](./scripts/remediation_advisor.py) | Deterministic failure/warning-to-action advisor mapping all 13 gates to concrete CLI/API fixes |
| [scripts/render_dashboard.py](./scripts/render_dashboard.py) | Renders single-file interactive HTML5 review dashboard with Top/Bottom SVG PCB component placement map |
| [scripts/project_portal.py](./scripts/project_portal.py) | Compiles a single-file zero-CDN Interactive Hardware Engineering Portal (`hardware_portal.html`) uniting specs, SVGs, BOM, firmware & reports |
| [scripts/review_checklist_gen.py](./scripts/review_checklist_gen.py) | Generates a board-tailored zero-CDN Interactive Pre-Tapeout Design Review app (`design_review_checklist.html`) with signed Markdown export |
| [scripts/spec_budget_audit.py](./scripts/spec_budget_audit.py) | Power tree, LDO thermal `T_j`, crystal `C_L`, 5V-tolerance, area/density, and ECO key-metric delta verifier |
| [scripts/spec_compare.py](./scripts/spec_compare.py) | Side-by-side hardware architecture & revision trade-off comparator (`SPEC_COMPARE.md`: area, power, Tj, 5–500pcs COGS, MTBF) |
| [scripts/pinmux_audit.py](./scripts/pinmux_audit.py) | MCU pin-mux duplicate-pin conflict, 5V-tolerance, bus completeness & Markdown pinout generator |
| [scripts/bus_addr_audit.py](./scripts/bus_addr_audit.py) | Audits I2C 7-bit address collisions (32-chip DB with ADDR-strap remedies), SPI CS allocation & firmware `BUS_ADDRESS_MAP.md` |
| [scripts/sch_layout_planner.py](./scripts/sch_layout_planner.py) | Generates non-overlapping A4/A3 multi-page schematic functional-block floorplans from `design_spec.json` |
| [scripts/sch_subcircuit_gen.py](./scripts/sch_subcircuit_gen.py) | Auto-compiles MCU core (`sideStubs`/`staircases`/`noConnects`) + 30 parametric sub-circuits (incl. CH340C, W25Q64, BSS138, OLED, DRV8833, MAX98357A, LMV358, TJA1051T, SD, RTC, SHT40, LAN8720A, EL357N, INA219, LoRa, Relay, EC11, CH224K PD) & `spec-to-plan` |
| [scripts/sch_plan_lint.py](./scripts/sch_plan_lint.py) | Offline schematic blueprint linter (10-grid, overlaps, flags, pin-short/NC/shorted-passive conflicts, readability score, `--parts-geom`) & SVG previewer |
| [scripts/sch_multipg_audit.py](./scripts/sch_multipg_audit.py) | Multi-page schematic cross-sheet auditor (duplicate designators, split power rails, net typos, incomplete buses, Mermaid net index) |
| [scripts/sch_hierarchy_audit.py](./scripts/sch_hierarchy_audit.py) | Multi-page schematic sheet-port, cross-sheet bus completeness & visual `sch_hierarchy.svg` interconnect auditor |
| [scripts/sch_diff_pair_audit.py](./scripts/sch_diff_pair_audit.py) | Schematic differential-pair (`USB`/`CAN`/`RS485`/`LVDS`) completeness, passive-symmetry & accidental-short auditor |
| [scripts/sch_power_integrity.py](./scripts/sch_power_integrity.py) | Pre-EDA schematic active-IC decoupling, over-voltage pull-up trap & same-net passive-short auditor (`SCH_POWER_INTEGRITY.md`) |
| [scripts/sch_pin_compat_audit.py](./scripts/sch_pin_compat_audit.py) | Pre-EDA schematic USB-C dual-CC independence, open-drain I2C pull-up presence & header GND return auditor (`SCH_COMPAT_AUDIT.md`) |
| [scripts/sch_pin_fanout_audit.py](./scripts/sch_pin_fanout_audit.py) | Pre-EDA schematic single-pin dangling signal net, floating `NRST`/`BOOT0`/`SPI_CS` control-pin & high-fanout clock auditor (`SCH_FANOUT_AUDIT.md`) |
| [scripts/sch_module_wire_router.py](./scripts/sch_module_wire_router.py) | Intra-module real-wire connectivity auditor (`audit`, 100% physical wiring gate) & floating-stub-to-orthogonal-wire/bus auto-router (`route`) |
| [scripts/sch_net_naming_audit.py](./scripts/sch_net_naming_audit.py) | Pre-EDA schematic net-name ASCII validity, case-only collision (`I2C1_SDA` vs `i2c1_sda`) & ambiguous power-rail alias auditor (`SCH_NAMING_AUDIT.md`) |
| [scripts/sch_interactive_viewer.py](./scripts/sch_interactive_viewer.py) | Zero-CDN interactive multi-page HTML5 schematic viewer (`sch_viewer.html`) with pan/zoom, live net/LCSC search highlight & pin inspector |
| [scripts/sch_notes_gen.py](./scripts/sch_notes_gen.py) | Automated schematic engineering callout notes (stackup, power rails, SI/impedance, DNP) & `titleBlock`/`notes` JSON injector |
| [scripts/sch_bom_extract.py](./scripts/sch_bom_extract.py) | Pre-EDA schematic BOM CSV extractor (`jlc_stock_check`-ready) & reference-designator hygiene/gap auditor |
| [scripts/sch_plan_diff.py](./scripts/sch_plan_diff.py) | Declarative schematic blueprint diff compiling `before/after` plans + lock check into `apply_sch_eco.js` JSON |
| [scripts/sch_doc_gen.py](./scripts/sch_doc_gen.py) | Generates schematic Power Tree Mermaid, Block Interconnect Mermaid, Signal Matrix & Peer-Review Checklist |
| [scripts/sch_net_tracer.py](./scripts/sch_net_tracer.py) | Multi-page schematic signal tracer (`trace`), BFS component-to-component path finder (`path`) & interactive zero-CDN `sch_explorer.html` (`explore`) |
| [scripts/sch_erc_matrix.py](./scripts/sch_erc_matrix.py) | Pin-direction ERC matrix (`OUTPUT`/`POWER_OUT` contention), mixed-voltage domain crossing & differential-pair symmetry auditor |
| [scripts/sch_netclass_gen.py](./scripts/sch_netclass_gen.py) | Classifies every schematic net into PCB routing Net Classes (`POWER_HIGH`, `DIFF_90R_USB`, `RF_50R`, `CLK_XTAL`, `ANALOG`, `I2C_OD`) with IPC-2221 widths |
| [scripts/sch_netlist_gen.py](./scripts/sch_netlist_gen.py) | Compiles declarative `sch_plans/*.json` offline into standard Protel 2.0 (`.net`) & SPICE (`.cir`) netlists before launching `lceda-pro` |
| [scripts/sch_refdes_renumber.py](./scripts/sch_refdes_renumber.py) | Geographically renumbers multi-page schematic RefDes (Top-to-Bottom, Left-to-Right) preserving `--lock` ECO refs + `refdes_remap.json` |
| [scripts/sch_variant_gen.py](./scripts/sch_variant_gen.py) | Manages schematic DNP & part-swap assembly variants emitting `BOM_<variant>.csv`, `dnp_config_*.json` & `SCH_VARIANTS_MATRIX.md` |
| [scripts/sch_part_check.py](./scripts/sch_part_check.py) | Verifies schematic IC pin ranges & VIN/GND polarity against an 18-part Golden JLCPCB active-IC pinout KB (`SCH_PINOUT_AUDIT.md`) |
| [scripts/sch_signoff_pack.py](./scripts/sch_signoff_pack.py) | One-shot 18-stage Schematic Sign-Off auditor & handover packager (`SCH_SIGNOFF_REPORT.md`, SVGs, interactive viewer, intra-module real-wire gate, hierarchy, naming, diff-pair, power-integrity, compat, fanout, notes, netlists, net classes, BOM, explorer) |
| [scripts/jlc_stock_check.py](./scripts/jlc_stock_check.py) | Concurrent real-time JLC SMT stock, `--search` alternative finder, Basic/Extended cost, and ECO BOM delta |
| [scripts/bom_optimizer.py](./scripts/bom_optimizer.py) | Multi-batch landed cost curve (1–100 pcs), extended feeder-fee savings & supply-chain substitute advisor |
| [scripts/bom_risk_audit.py](./scripts/bom_risk_audit.py) | Supply-chain stock-buffer, single-SKU cost dominance, BGA/LGA/0201 package-DFA & mixed THT surcharge auditor |
| [scripts/bom_diff.py](./scripts/bom_diff.py) | Revision BOM diff (`V1->V2` ECO SKU/substitution report) & multi-board procurement CSV consolidator with SMT attrition |
| [scripts/bom_cross_audit.py](./scripts/bom_cross_audit.py) | 4-way Schematic ↔ BOM ↔ Pick-and-Place ↔ Netlist synchronization self-check gate catching missing designators, qty drift & LCSC conflicts (`CROSS_ARTIFACT_AUDIT.md`) |
| [scripts/fab_package_audit.py](./scripts/fab_package_audit.py) | Final factory release folder pre-upload self-check verifying 2L/4L Gerber ZIP layers, 0-byte files, BOM/CPL headers & SHA-256 manifest (`FAB_PACKAGE_AUDIT.md`) |
| [scripts/jlc_order_prep.py](./scripts/jlc_order_prep.py) | JLCPCB SMT BOM/CPL preflight sanitizer (`Top`/`Bottom`, `[0,360)` rotations, `mm` units, BOM↔CPL cross-check & polarity checklist) |
| [scripts/release_pack.py](./scripts/release_pack.py) | Packs and cryptographically verifies SHA-256 signed factory release ZIPs (`RELEASE_MANIFEST.json`) |
| [scripts/hw_release_notes.py](./scripts/hw_release_notes.py) | Generates executive `HW_RELEASE_NOTES.md` & factory PCBA order cover letter with optional ECO BOM diff |
| [scripts/gen_board_header.py](./scripts/gen_board_header.py) | Generates synced firmware `board_pins.h` / `board_pins.py` and verifies schematic netlist alignment |
| [scripts/bringup_fw_gen.py](./scripts/bringup_fw_gen.py) | Generates ready-to-flash MicroPython (`bringup_smoke.py`) & Arduino C++ (`bringup_smoke.ino`) board bring-up self-tests |
| [scripts/fw_scaffold_gen.py](./scripts/fw_scaffold_gen.py) | Audits MCU boot-strap/flash/PSRAM/input-only pin traps (`ESP32-S3`/`ESP32`/`STM32`) and generates ready-to-build `platformio.ini` |
| [scripts/compliance_audit.py](./scripts/compliance_audit.py) | Pre-checks RoHS 3 lead-free finish, FCC/CE RED modular RF, UN38.3/IEC-62133 LiPo safety & SELV/LVD voltage boundaries (`COMPLIANCE_PRECHECK.md`) |
| [scripts/bringup_testplan.py](./scripts/bringup_testplan.py) | Generates Day-1 lab bench cold-check, PSU current-limited power-on, I2C address & factory QC CSV (`BRINGUP_TEST_PLAN.md`, `bench_test_log.csv`) |
| [scripts/power_tree_audit.py](./scripts/power_tree_audit.py) | Hierarchical power-rail DAG auditor: cascaded current, LDO dropout, `T_j` thermal margin, `POWER_TREE_REPORT.md` & `power_tree.svg` |
| [scripts/power_seq_audit.py](./scripts/power_seq_audit.py) | Multi-rail power-on sequencing, IO-to-core back-powering latch-up & NRST hold-time auditor emitting `POWER_SEQ_AUDIT.md` & `power_seq_timing.svg` |
| [scripts/motor_driver_calc.py](./scripts/motor_driver_calc.py) | H-bridge motor/solenoid hot conduction + PWM thermal `T_j`, inductive flyback diode `V_rrm` & current-sense `R_shunt` SMD package solver |
| [scripts/can_rs485_calc.py](./scripts/can_rs485_calc.py) | ISO 11898-2 CAN-FD cable/stub/split-termination auditor & TIA/EIA-485 Unit-Load (`<= 32 UL`) + failsafe idle bias (`>= 200 mV`) solver |
| [scripts/adc_sensor_calc.py](./scripts/adc_sensor_calc.py) | SAR ADC sample-and-hold `< 0.5 LSB` RC settling solver (`acq`) & NTC thermistor Beta divider sensitivity auditor (`ntc`) |
| [scripts/uart_spi_timing_calc.py](./scripts/uart_spi_timing_calc.py) | UART BRG divider + clock ppm framing-error (`<= 2%`) & SPI MISO round-trip/isolator setup-margin timing auditor |
| [scripts/led_driver_calc.py](./scripts/led_driver_calc.py) | LED series headroom + E24 resistor wattage solver (`string`) & WS2812B/SK6812 array current + 3.3V→5V DIN logic-threshold auditor (`rgb`) |
| [scripts/pcb_creepage_calc.py](./scripts/pcb_creepage_calc.py) | IPC-2221B Table 6-1 clearance & IEC 60664-1 creepage (PD1–PD3, CTI I–IIIb, Basic/Reinforced) + routed PCB air-slot auditor |
| [scripts/battery_bms_calc.py](./scripts/battery_bms_calc.py) | Multi-cell Li-Ion/LiFePO4 pack sizing (1S–6S), C-rate stress, passive balancing bleed resistor thermal & JEITA sub-zero/UN38.3 auditor |
| [scripts/audio_dac_amp_calc.py](./scripts/audio_dac_amp_calc.py) | Class-D/AB BTL/SE audio amplifier clean RMS power, speaker overload, supply brownout & 2nd-order Butterworth EMI LC filter solver |
| [scripts/stepper_driver_calc.py](./scripts/stepper_driver_calc.py) | TMC2209/A4988/DRV8825 stepper driver `V_ref` setpoint, microstep pulse rate, dual-coil thermal `T_j` & VM back-EMF cap solver |
| [scripts/touch_cap_calc.py](./scripts/touch_cap_calc.py) | Capacitive touch pad overlay dielectric (`acrylic`/`glass`/`abs`/`fr4`), finger coupling delta (`pF`) & parasitic SNR auditor |
| [scripts/display_if_calc.py](./scripts/display_if_calc.py) | Display interface (`i2c`/`spi`/`qspi`/`rgb565`) bandwidth, max FPS, framebuffer SRAM & series-LED backlight boost solver |
| [scripts/pcb_via_current_calc.py](./scripts/pcb_via_current_calc.py) | IPC-2152 PTH via ampacity, minimum parallel via count (`1.25x` margin), barrel DC resistance & via inductance (`nH`) solver |
| [scripts/regulator_eff_calc.py](./scripts/regulator_eff_calc.py) | LDO vs Synchronous Buck efficiency, junction temperature `T_j`, dropout headroom & power-saved architecture selector |
| [scripts/pcb_trace_impedance_audit.py](./scripts/pcb_trace_impedance_audit.py) | Edge-coupled differential microstrip impedance (`90Ω`/`100Ω`/`120Ω` ±10%) & intra-pair length skew-to-UI (`% UI`) auditor |
| [scripts/heatsink_fan_calc.py](./scripts/heatsink_fan_calc.py) | PCB 1oz/2oz copper-pour heatsink area (`cm²`) solver (`copper`) & forced-air cooling fan CFM / m³/h airflow solver (`airflow`) |
| [scripts/power_budget_table.py](./scripts/power_budget_table.py) | Compiles `design_spec.json` into an executive `POWER_BUDGET_MATRIX.md` contrasting typical/peak rail mW, PPTC headroom & battery runtime |
| [scripts/emi_filter_calc.py](./scripts/emi_filter_calc.py) | Power-rail C-L-C Pi-filter cutoff, switching attenuation & Q-factor damping (`pi`) + common-mode choke insertion loss solver (`cm`) |
| [scripts/solar_mppt_calc.py](./scripts/solar_mppt_calc.py) | Off-grid IoT solar panel wattage, cold-temp MPPT `V_oc` safety & overcast autonomy battery capacity (`mAh`) solver |
| [scripts/pcb_copper_weight_calc.py](./scripts/pcb_copper_weight_calc.py) | Side-by-side 1oz vs 2oz PCB copper trace resistance (`mOhm`), IR-drop (`%` of rail) & ohmic heat loss comparator |
| [scripts/rf_matching_calc.py](./scripts/rf_matching_calc.py) | RF 50Ω L-network impedance matching (`L_nH`, `C_pF`, `Q`, `-3dB` BW) & air/FR-4 quarter-wave (`λ/4`) stub solver |
| [scripts/dac_pwm_filter_calc.py](./scripts/dac_pwm_filter_calc.py) | MCU PWM-to-Analog DAC 1st/2nd-order RC low-pass ripple (`mVpp` / `LSB`) & 1% step settling-time solver |
| [scripts/pcb_stackup_planner.py](./scripts/pcb_stackup_planner.py) | JLCPCB 2L/4L/6L stackup preset planner (`JLC04161H-7628`/`3313`), 50Ω/90Ω widths, `PCB_STACKUP_SPEC.md` & `pcb_stackup.svg` |
| [scripts/connector_derating_calc.py](./scripts/connector_derating_calc.py) | Connector multi-pin thermal derating (`JST-PH`/`XH`, `USB-C`, `KF301`, `XT30`/`XT60`) & wire-gauge AWG solver |
| [scripts/pcb_stiffness_calc.py](./scripts/pcb_stiffness_calc.py) | FR-4 PCB flex deflection, unsupported standoff span & MLCC ceramic flex-crack microstrain (`<= 500 uE`) auditor |
| [scripts/crystal_rtc_drift_calc.py](./scripts/crystal_rtc_drift_calc.py) | 32.768 kHz tuning-fork crystal parabolic temperature drift (`-0.035 ppm/°C²`), `C_L` mismatch & sec/month RTC clock-error solver |
| [scripts/snubber_rc_calc.py](./scripts/snubber_rc_calc.py) | Buck SW-node & relay contact RC snubber (`f_ring`, `Z_0`, E24 `R_snub`, `C_snub`, resistor wattage & SMD package) solver |
| [scripts/decoupling_pdn_calc.py](./scripts/decoupling_pdn_calc.py) | High-speed PDN `Z_target`, MLCC package ESL/SRF (`0402`–`1206`) parallel impedance & >100x anti-resonance gap auditor |
| [scripts/opto_isolator_calc.py](./scripts/opto_isolator_calc.py) | Industrial optocoupler 50% EOL CTR aging derating, LED current/resistor wattage & collector saturation overdrive solver |
| [scripts/pcb_fiducial_panel_audit.py](./scripts/pcb_fiducial_panel_audit.py) | JLCPCB/SMT optical fiducial count, non-collinear triangle area, pad/mask geometry & `>= 3.8 mm` conveyor-rail clearance auditor |
| [scripts/buck_inductor_sat_audit.py](./scripts/buck_inductor_sat_audit.py) | Buck/Boost power inductor hot-ambient ferrite saturation derating (`I_peak` vs `I_sat_hot`), ripple ratio & hot DCR loss auditor |
| [scripts/level_shifter_calc.py](./scripts/level_shifter_calc.py) | Bidirectional MOSFET (`BSS138`) `V_gs(th)`/rise-time/sink-current & unidirectional divider `V_ih`/ESD-clamp/RC-bandwidth auditor |
| [scripts/current_sense_amp_calc.py](./scripts/current_sense_amp_calc.py) | Current-sense amplifier (`INA180`/`INA240`/`INA219`) common-mode voltage, ADC clipping, shunt derating & low-current `V_os` error auditor |
| [scripts/pcb_teardrop_annular_audit.py](./scripts/pcb_teardrop_annular_audit.py) | PCB via/PTH copper annular ring (`AR`), plating aspect ratio (`<= 10:1`), inner-plane antipad clearance & teardrop auditor |
| [scripts/usb_pd_sink_calc.py](./scripts/usb_pd_sink_calc.py) | USB-C PD 3.0 sink PDO wattage, `> 3A` E-Marker cable guard, VBUS MLCC derating, `<= 10 uF` inrush & TVS standoff auditor |
| [scripts/pcb_silkscreen_dfm_audit.py](./scripts/pcb_silkscreen_dfm_audit.py) | JLCPCB silkscreen stroke width (`>= 0.15 mm`), text height (`>= 1.0 mm`), stroke ratio & pad-clipping clearance DFM auditor |
| [scripts/pcb_solder_mask_bridge_audit.py](./scripts/pcb_solder_mask_bridge_audit.py) | Fine-pitch QFN/LQFP/USB-C soldermask dam (bridge) width by mask color (`green`/`black`/`white`) & copper-gap DFM auditor |
| [scripts/reset_supervisor_calc.py](./scripts/reset_supervisor_calc.py) | MCU power-on reset (POR) RC hold time, rail-ramp margin & external voltage supervisor threshold `V_th` window auditor |
| [scripts/pcb_stencil_aperture_calc.py](./scripts/pcb_stencil_aperture_calc.py) | IPC-7525 SMT solder stencil aperture Area Ratio (`>= 0.66`), Aspect Ratio (`>= 1.5`) & fine-pitch paste-release auditor |
| [scripts/relay_coil_driver_calc.py](./scripts/relay_coil_driver_calc.py) | Relay/solenoid coil driver (`bjt` forced-beta / `mosfet`), flyback diode `V_rrm`/`I_f` & resistive/inductive contact derating auditor |
| [scripts/pcb_trace_crosstalk_calc.py](./scripts/pcb_trace_crosstalk_calc.py) | Microstrip parallel-trace near-end crosstalk (`NEXT %`), `3W/5W` spacing, `S/H` plane height & saturation-length auditor |
| [scripts/watchdog_brownout_calc.py](./scripts/watchdog_brownout_calc.py) | Power-loss holdup capacitor (`C_hold`) derating & emergency Flash/EEPROM/SD write-time survival (`buck`/`ldo`) auditor |
| [scripts/pcb_return_path_audit.py](./scripts/pcb_return_path_audit.py) | High-speed signal return-path split-plane detour, stitching-via loop inductance (`nH`) & `λ/20` EMI slot-antenna auditor |
| [scripts/buzzer_piezo_calc.py](./scripts/buzzer_piezo_calc.py) | Piezo & magnetic buzzer driver (bleed resistor, GPIO current guard, flyback diode) & inverse-square SPL distance auditor |
| [scripts/pcb_gold_finger_audit.py](./scripts/pcb_gold_finger_audit.py) | Card-edge gold-finger bevel setback (`>= 0.40 mm`), slot thickness tolerance & surface finish (`ENIG`/`hard-gold`) DFM auditor |
| [scripts/supercap_backup_calc.py](./scripts/supercap_backup_calc.py) | RTC/SRAM supercapacitor backup runtime (with leakage self-discharge), voltage derating & charge-limiter resistor auditor |
| [scripts/led_matrix_mux_calc.py](./scripts/led_matrix_mux_calc.py) | Time-multiplexed R×C LED matrix / 7-segment peak/average current, all-ON row-driver sink & flicker-free refresh auditor |
| [scripts/pcb_castellated_hole_audit.py](./scripts/pcb_castellated_hole_audit.py) | Castellated module (stamp-hole) half-hole drill (`>= 0.60 mm`), annular ring (`>= 0.25 mm`) & pad-gap DFM auditor |
| [scripts/pcb_bga_escape_audit.py](./scripts/pcb_bga_escape_audit.py) | BGA dog-bone via clearance, Via-in-Pad (POFV) requirement, pad-channel capacity & minimum escape signal-layer auditor |
| [scripts/thermocouple_rtd_calc.py](./scripts/thermocouple_rtd_calc.py) | PT100/PT1000 RTD Callendar-Van Dusen resistance, excitation self-heating (`dT_self`), 2/3/4-wire lead error & `R_ref` ADC auditor |
| [scripts/crystal_load_cap_tuning.py](./scripts/crystal_load_cap_tuning.py) | Crystal measured-PPM frequency-offset pullability (`TS ppm/pF`) & E12 `C1`/`C2` load-capacitor trim solver |
| [scripts/pcb_slot_milling_audit.py](./scripts/pcb_slot_milling_audit.py) | PCB plated/non-plated milling slot width (`>= 0.50`/`0.80 mm`), CNC router internal corner radius & copper clearance DFM auditor |
| [scripts/pcb_mounting_hole_audit.py](./scripts/pcb_mounting_hole_audit.py) | Metric `M2`/`M2.5`/`M3`/`M4` PCB mounting-hole ISO drill fit, screw-head/standoff keepout & FR-4 edge-web strength auditor |
| [scripts/adc_vref_noise_calc.py](./scripts/adc_vref_noise_calc.py) | ADC effective bits (`ENOB`), `LSB` size, `VREF`/front-end RMS noise floor & Nyquist anti-aliasing filter (`f_c < f_s/2`) auditor |
| [scripts/pcb_testpoint_density_audit.py](./scripts/pcb_testpoint_density_audit.py) | ICT / flying-probe test-point pad diameter, center pitch, tall-component shadow keepout & board-edge clamp DFM auditor |
| [scripts/hall_sensor_magnet_calc.py](./scripts/hall_sensor_magnet_calc.py) | Hall-effect switch cylindrical NdFeB (`N35`–`N52`) axial flux `B(z)`, high-temp demagnetization & `>= 1.5x B_op` trigger auditor |
| [scripts/emc_esd_audit.py](./scripts/emc_esd_audit.py) | External-port ESD/TVS, flyback & EMI return-path auditor (`EMC_ESD_AUDIT.md`) + IPC-2221B/IEC-60664 clearance/creepage calculator |
| [scripts/esd_tvs_selector.py](./scripts/esd_tvs_selector.py) | TVS/ESD standoff, clamping-margin & interface capacitance (`C_j`) solver + Schottky vs P-MOSFET reverse-polarity protection (`rpp`) calculator |
| [scripts/crystal_osc_audit.py](./scripts/crystal_osc_audit.py) | Quartz crystal ST AN2867 startup gain margin (`GM >= 5x`), drive level (`DL_max`), E12 `C1/C2` & protocol PPM error budget auditor |
| [scripts/fuse_inrush_calc.py](./scripts/fuse_inrush_calc.py) | PPTC polyfuse elevated-ambient thermal derating (`I_hold(T)`) & USB-IF `<= 10 uF` / hot-plug bulk-cap inrush solver |
| [scripts/harness_gen.py](./scripts/harness_gen.py) | Extracts external connectors (`J*`, headers, LiPo JST-PH), maps standard wire colors & polarity warnings into `HARNESS_SPEC.md` & `harness_pinout.svg` |
| [scripts/reliability_audit.py](./scripts/reliability_audit.py) | Audits capacitor voltage derating (IPC-9592), regulator `T_j` stress & Telcordia SR-332 parts-count FIT/MTBF into `RELIABILITY_REPORT.md` |
| [scripts/pcba_quote_est.py](./scripts/pcba_quote_est.py) | Estimates turnkey JLCPCB-style PCB + SMT + BOM + Courier batch pricing (5–500 pcs) with `PCBA_QUOTE_ESTIMATE.md` & `pcba_cost_curve.svg` |
| [scripts/project_audit.py](./scripts/project_audit.py) | Unified pre-fab completeness & 5-gate live engineering sign-off auditor generating 0–100 Grade (`A+`–`F`) `PROJECT_AUDIT_CERTIFICATE.md` |
| [scripts/netlist_audit.py](./scripts/netlist_audit.py) | Protel 2.0 netlist auditor (0 single-pin nets, bus checks) and before/after ECO netlist diff guard |
| [scripts/netlist_trial.py](./scripts/netlist_trial.py) | Safe copy-based netlist repair trial runner that verifies candidates before keeping changes |
| [scripts/erc_topology_audit.py](./scripts/erc_topology_audit.py) | Real netlist circuit-topology ERC (shorted passives, decoupling, I2C/CS/BOOT pullups, XTAL, USB-C CC, split rails, typos, MOSFET gate, USB ESD) |
| [scripts/pcb_layout_audit.py](./scripts/pcb_layout_audit.py) | Physical PCB layout & DFA audit (decoupling/XTAL proximity, MLCC edge clearance, courtyard, dual-side IC) |
| [scripts/pcb_place_planner.py](./scripts/pcb_place_planner.py) | Collision-free PCB placement solver (edge connectors, mounting keepouts, MCU/XTAL/decoupling clustering) & SVG previewer |
| [scripts/pcb_route_audit.py](./scripts/pcb_route_audit.py) | Routed copper SI/PI auditor (IPC-2221 power-rail width/vias, USB/RS485/CAN diff skew, crystal length/via cap, 4L plane purity) |
| [scripts/pcb_pour_and_conn_audit.py](./scripts/pcb_pour_and_conn_audit.py) | PCB real copper connectivity (`0` ratlines), 2L/4L inset copper pour completeness, GND stitching vias & RF keepout purity auditor |
| [scripts/pcb_pdn_thermal.py](./scripts/pcb_pdn_thermal.py) | PDN DC IR-drop (`<=2%`), copper resistance, and thermal via-array `T_j` reduction calculator & snapshot auditor |
| [scripts/pcb_panel_calc.py](./scripts/pcb_panel_calc.py) | JLCPCB V-Cut / Tab-Route panelization solver, area utilization, depaneling edge-hazard check & 2D SVG panel drawing |
| [scripts/pcb_fab_rules.py](./scripts/pcb_fab_rules.py) | IPC-2221B voltage clearance, via annular-ring/aspect-ratio DFM checker & factory `FAB_SPEC_NOTES.md` generator |
| [scripts/pcb_mech_check.py](./scripts/pcb_mech_check.py) | 3D PCB Z-height envelope & mechanical enclosure clearance auditor flagging tall components per face |
| [scripts/pcb_dxf_export.py](./scripts/pcb_dxf_export.py) | Exports CAD-ready AutoCAD R12 (`.DXF`) board outline, mounting holes & edge-connector cutouts for SolidWorks/Fusion 360 |
| [scripts/enclosure_scad_gen.py](./scripts/enclosure_scad_gen.py) | Generates a 3D-printable two-piece parametric OpenSCAD enclosure (`enclosure.scad`) with standoffs, USB/edge port cutouts & display/buzzer openings |
| [scripts/test_fixture_gen.py](./scripts/test_fixture_gen.py) | Pogo-pin bed-of-nails production test fixture planner auditing `>= 2.54 mm` probe pitch & edge keepout and emitting `pogo_jig.scad` + `POGO_JIG_SPEC.md` |
| [scripts/ibom_gen.py](./scripts/ibom_gen.py) | Zero-CDN Interactive BOM & hand-soldering PCB workbench (`ibom.html`) with click-to-highlight footprints, mirror flip & `localStorage` progress |
| [scripts/pcb_3d_preview.py](./scripts/pcb_3d_preview.py) | Zero-CDN pure-HTML5-Canvas interactive 3D extruded PCB visualizer (`pcb_3d_preview.html`) with orbit, zoom, view presets & JLCPCB soldermask themes |
| [scripts/pcb_assembly_map.py](./scripts/pcb_assembly_map.py) | Interactive Top & Mirrored-Bottom SMT assembly drawing with Pin-1/Cathode polarity arrows & live part search |
| [scripts/pcb_signoff_pack.py](./scripts/pcb_signoff_pack.py) | One-shot PCB Manufacturing Sign-Off runner & handover packager (`jlc_smt/`, Gerber viewer, assembly map, DXF, fab notes, panel SVG) |
| [scripts/gerber_svg_preview.py](./scripts/gerber_svg_preview.py) | Zero-CDN offline RS-274X Gerber & Excellon Drill multi-layer interactive HTML5/SVG viewer |
| [scripts/gerber_diff.py](./scripts/gerber_diff.py) | Before-vs-After Gerber ZIP copper, drill & `.GKO` outline visual diff comparator (gray/green/red HTML5 viewer) |
| [scripts/pcb_freezone_finder.py](./scripts/pcb_freezone_finder.py) | 2D occupancy-grid free-zone placement finder for ECO additions (supports `--near <anchor>` proximity sorting) |
| [scripts/visual_png_audit.py](./scripts/visual_png_audit.py) | Pure-stdlib PNG render integrity checker rejecting all-black, blank, or low-res schematic/PCB PNGs |
| [scripts/gerber_dfm_audit.py](./scripts/gerber_dfm_audit.py) | Gerber layers, GKO dimensions, DRL min-drill, BOM LCSC, PnP overlaps & JLCPCB SMT BOM/CPL/polarity export |
| [scripts/gerber_layer_audit.py](./scripts/gerber_layer_audit.py) | Deep RS-274X copper min-aperture width, 4L inner-plane `G36` solid pour, and `.GTP`/`.GBP` paste flash check |
| [scripts/dft_bringup_audit.py](./scripts/dft_bringup_audit.py) | Design-for-Testability flashability/probeability auditor & tailored lab `bringup_checklist.md` generator |
| [scripts/lock_diff_guard.py](./scripts/lock_diff_guard.py) | Enforces `design_lock.json` invariants (outline, stackup, inner planes, locked coords, nets, budgets) |
| [scripts/lock_manager.py](./scripts/lock_manager.py) | Bootstraps `design_lock.json` from `pcb_snapshot.json` (`init`) and logs audited ECO overrides (`override`) |
| [scripts/eco_planner.py](./scripts/eco_planner.py) | Computes ECO blast radius, flags lock conflicts, emits `__ECO_UNLOCK__`, and guards schematic `Unique ID`s |
| [scripts/eco_pipeline.py](./scripts/eco_pipeline.py) | One-shot Mode B ECO orchestrator (`plan`: `sch_eco.json` + `pcb_unlock.json` + freezones; `verify`: full regression & sign-off report) |
| [scripts/eco_visual_diff.py](./scripts/eco_visual_diff.py) | Compares pre/post ECO PCB placements with displacement vector arrows in an interactive HTML5 SVG overlay |
| [scripts/pcb_calc.py](./scripts/pcb_calc.py) | Engineering calculator for IPC-2221 trace/via width, crystal `C1/C2`, feedback dividers, and LED resistors |
| [scripts/battery_power_calc.py](./scripts/battery_power_calc.py) | Portable IoT 1S LiPo duty-cycle runtime calculator (with LDO `I_q` trap check) & TP4056 `R_PROG`/thermal solver |
| [scripts/analog_calc.py](./scripts/analog_calc.py) | Everyday embedded analog calculator (`rc-filter`, `adc-sense` divider, current `shunt` + INA gain, NXP `i2c-pullup`) |
| [scripts/opamp_filter_calc.py](./scripts/opamp_filter_calc.py) | Op-Amp E24 gain/GBWP (`non-inv`, `inv`) & Zener over-voltage clamp (`zener-clamp`) wattage/package solver |
| [scripts/mosfet_calc.py](./scripts/mosfet_calc.py) | MOSFET hot conduction & PWM switching thermal loss, MCU GPIO peak gate-current & logic-level `V_gs` headroom solver |
| [scripts/dcdc_calc.py](./scripts/dcdc_calc.py) | Switching Buck & Boost DC-DC power-stage solver (E6 inductor `L`, `I_peak`/`I_sat`, MLCC DC-bias derated `C_out`, Schottky sizing) |
| [scripts/rf_hs_calc.py](./scripts/rf_hs_calc.py) | RF antenna wavelength/keepout/EMI via pitch, high-speed trace timing/critical-length & Friis wireless link-budget calculator |
| [scripts/thermal_enclosure_calc.py](./scripts/thermal_enclosure_calc.py) | System-level enclosure steady-state temperature rise (`plastic`/`aluminum`, sealed/vented) & heatsink `R_th_sa` sizing solver |
| [scripts/footprint_calc.py](./scripts/footprint_calc.py) | IPC-7351B SMD land-pattern (`chip`/`soic`/`qfn`), courtyard & 65% QFN stencil window-pane calculator + CAD SVG |
| [scripts/calc_workbench.py](./scripts/calc_workbench.py) | Generates a zero-CDN 8-in-1 offline Interactive Hardware Engineering Calculator HTML workbench (`hw_calculators.html`) |
| [scripts/impedance_calc.py](./scripts/impedance_calc.py) | JLCPCB 2L/4L controlled-impedance single-ended (50Ω RF) & differential (90Ω USB / 100Ω) microstrip calculator |
| [scripts/self_test.py](./scripts/self_test.py) | Zero-dependency skill regression harness (offline by default; `--online` adds live JLC SMT tests) |
| [scripts/self_test_report.py](./scripts/self_test_report.py) | Generates standard CI JUnit XML (`self_test_junit.xml`) & domain-categorized Markdown QA report (`SELF_TEST_REPORT.md`) from `self_test.py` |
| [scripts/skill_doctor.py](./scripts/skill_doctor.py) | Meta-integrity health auditor checking Python stdlib-only AST, CLI/doc sync, relative markdown links, UTF-8 subprocesses & privacy leaks |
| [scripts/skill_router.py](./scripts/skill_router.py) | Bilingual Chinese/English smart subcommand finder (`find`) & scenario-level multi-tool audit suite (`suite --profile power|sch|board`) |
| [scripts/live_eda_orchestrator.py](./scripts/live_eda_orchestrator.py) | Self-healing end-to-end EasyEDA Pro (`lceda-pro`) live orchestrator chaining sch/PCB build, auto-wire, pour, stitch & DRC retry loops (`--dry-run` supported) |
| [scripts/bom_auto_swap.py](./scripts/bom_auto_swap.py) | Pin-compatible LCSC part swapper verifying package & pinout compatibility (KB or `--parts-geom`) before rewriting `sch_page_plan.json` |
| [scripts/spice_sim_runner.py](./scripts/spice_sim_runner.py) | SPICE `.cir` netlist verifier (`check-cir`) & `ngspice` + pure-Python analytical RC/analog step simulation bridge (`rc-sim`) |
| [scripts/eprj3_inspector.py](./scripts/eprj3_inspector.py) | JLCEDA Pro `.eprj3`/`.epro` archive inspector (`inspect`), direct workspace bootstrapper (`bootstrap`) & ECO revision diff (`diff`) |
| [scripts/jlc_workbench_bridge.py](./scripts/jlc_workbench_bridge.py) | Native JLCEDA Pro embedded extension workbench (`.eext`) packager (`pack`) & CORS real-time user modification suggestion bridge (`serve`/`list`/`resolve`) |
| [scripts/eda/inspect_parts_geometry.js](./scripts/eda/inspect_parts_geometry.js) | Phase 2.3 pre-placement symbol pinout, footprint & 10-grid `odd5`/`even10` parity inspector |
| [scripts/eda/sch_geometry_lib.js](./scripts/eda/sch_geometry_lib.js) | Construction-time schematic helpers (`alignAnchor`, `buildSplitBus`, `buildHorizontalStaircase`) |
| [scripts/eda/build_sch_sheet.js](./scripts/eda/build_sch_sheet.js) | Declarative data-driven schematic page builder consuming a linted `sch_page_plan.json` |
| [scripts/eda/apply_sch_eco.js](./scripts/eda/apply_sch_eco.js) | Surgical Mode B schematic ECO patcher (`replace` preserving `Unique ID` + 1.5s settle + incremental add/remove) |
| [scripts/eda/verify_sch_grid.js](./scripts/eda/verify_sch_grid.js) | Pre-DRC schematic 10-grid parity, LCSC C-number, and footprint binding verifier |
| [scripts/eda/audit_sch_aesthetics.js](./scripts/eda/audit_sch_aesthetics.js) | Live schematic readability auditor (stacked flags, symbol overlap, title-block intrusion, stub ratio) |
| [scripts/eda/sch_auto_annotate_and_clean.js](./scripts/eda/sch_auto_annotate_and_clean.js) | Live multi-page schematic hygiene, safe passive MPN-Name declutter, designator audit & instant `SCH_Drc` gate |
| [scripts/eda/sch_title_block.js](./scripts/eda/sch_title_block.js) | Multi-page EasyEDA Pro Title Block stamper (`Title`, `Revision`, `Author`, `Date`, `Sheet i / N`) across every schematic sheet |
| [scripts/eda/sch_netlabel_hygiene.js](./scripts/eda/sch_netlabel_hygiene.js) | Read-only live multi-page NetFlag 10-grid, Power/GND flag orientation & cross-sheet signal port auditor |
| [scripts/eda/sch_dnp_and_bom_attrs.js](./scripts/eda/sch_dnp_and_bom_attrs.js) | Safe EasyEDA Pro schematic DNP (`Add into BOM=No`) & variant `Value` attribute syncer via `updateAttribute` |
| [scripts/eda/sch_wire_audit.js](./scripts/eda/sch_wire_audit.js) | Read-only live multi-page schematic wire orthogonality, 10-grid endpoint & zero-length stub auditor |
| [scripts/eda/sch_intra_module_wire_audit.js](./scripts/eda/sch_intra_module_wire_audit.js) | Read-only live EasyEDA Pro BFS auditor verifying all same-block same-net pins are joined by continuous physical wires (not floating stubs) |
| [scripts/eda/sch_auto_wire_intra_module.js](./scripts/eda/sch_auto_wire_intra_module.js) | Live EasyEDA Pro auto-repairer adding unified T-junction-split orthogonal `WIRE` groups across any disconnected same-block pin islands |
| [scripts/eda/sch_bom_sync.js](./scripts/eda/sch_bom_sync.js) | Live multi-page EasyEDA Pro schematic LCSC/Footprint/RefDes completeness auditor & safe `updateAttribute` BOM syncer |
| [scripts/eda/sch_erc_fix_hints.js](./scripts/eda/sch_erc_fix_hints.js) | Live multi-page EasyEDA Pro schematic DRC/ERC categorizer returning deterministic fix hints for duplicates & off-grid parts |
| [scripts/eda/sch_net_highlight_map.js](./scripts/eda/sch_net_highlight_map.js) | Live multi-page EasyEDA Pro schematic `(sheet, net, x, y)` coordinate index & degenerate zero-length wire auditor |
| [scripts/eda/sch_export_pdf_and_bom.js](./scripts/eda/sch_export_pdf_and_bom.js) | One-shot EasyEDA Pro schematic vector PDF, BOM CSV & Protel 2.0 netlist base64 handover exporter |
| [scripts/eda/sch_mirror_and_orient_audit.js](./scripts/eda/sch_mirror_and_orient_audit.js) | Read-only live EasyEDA Pro schematic stacked-NetFlag & upside-down 180° IC orientation auditor |
| [scripts/eda/sch_erc_auto_fix.js](./scripts/eda/sch_erc_auto_fix.js) | Safe EasyEDA Pro live schematic 10-mil grid snapper, zero-length wire cleaner & before/after DRC verifier |
| [scripts/eda/export_sch_audit.js](./scripts/eda/export_sch_audit.js) | Ready-to-run `lceda-pro invoke` schematic PNG renderer, `Unique ID` manifest, SCH DRC & netlist exporter |
| [scripts/eda/snapshot_pcb.js](./scripts/eda/snapshot_pcb.js) | Ready-to-run `lceda-pro invoke` script capturing `pcb_snapshot.json` directly from PCB1 |
| [scripts/eda/create_pcb_outline.js](./scripts/eda/create_pcb_outline.js) | Declarative PCB board outline (`layerId = 11`), copper layer count & mounting-hole initializer from `design_spec.json` |
| [scripts/eda/pcb_set_rules.js](./scripts/eda/pcb_set_rules.js) | Declarative JLCPCB 2L/4L PCB DRC rule preset injector (`JLC_4L_STD` / `JLC_2L_STD`) before autorouting |
| [scripts/eda/apply_pcb_placement.js](./scripts/eda/apply_pcb_placement.js) | Lock-safe declarative PCB placement executor consuming `pcb_placement_plan.json` (`mm -> mil`, auto-lock mechanical parts) |
| [scripts/eda/pcb_silk_and_orient.js](./scripts/eda/pcb_silk_and_orient.js) | Edge-connector inward-pad orientation verifier (anti-reversed USB-C/JST) & JLCPCB silkscreen DFM checker/auto-fixer |
| [scripts/eda/pcb_autoroute_clean.js](./scripts/eda/pcb_autoroute_clean.js) | Turnkey 2L/4L `ULTRA_FAST` autorouter with automatic 4L layer-swap workaround, polling & inset inner-plane restore |
| [scripts/eda/pcb_preroute_matrix.js](./scripts/eda/pcb_preroute_matrix.js) | Deterministic R×C LED/keypad matrix pre-router (locked L1 rows + 12/24mil vias + locked L4 columns before `KEEP` autoroute) |
| [scripts/eda/pcb_route_critical_nets.js](./scripts/eda/pcb_route_critical_nets.js) | Deterministic pre-router for critical PCB copper traces (45°/orthogonal locked tracks + 12/24mil vias + differential-pair trombone length-tuning) |
| [scripts/eda/pcb_pour_planes.js](./scripts/eda/pcb_pour_planes.js) | Universal 2L/4L real solid copper pour builder (`Top`/`Bottom`/`In1`/`In2`) with RF antenna keepout pullback & `rebuildAllCopperRegions()` |
| [scripts/eda/pcb_add_fiducials.js](./scripts/eda/pcb_add_fiducials.js) | Collision-checked 3-point asymmetric SMT optical fiducial placer (`1.0mm` copper / `2.0mm` mask) per JLCPCB SMT guidelines |
| [scripts/eda/pcb_thermal_and_keepout.js](./scripts/eda/pcb_thermal_and_keepout.js) | Hot power-IC thermal via-array stitcher (`2×2`/`3×3` `GND` vias) & RF antenna keepout zone copper intrusion auditor |
| [scripts/eda/pcb_add_testpoints.js](./scripts/eda/pcb_add_testpoints.js) | Collision-free bottom-side DFT SMD test-point (`TP*`) auto-placer for power, `NRST`, `SWD`, and `I2C` probing |
| [scripts/eda/pcb_clean_drc.js](./scripts/eda/pcb_clean_drc.js) | Safe degenerate-track, duplicate-copper & `Slot Region` redundant-bridge DRC cleaner preserving locked copper |
| [scripts/eda/pcb_gnd_via_fence.js](./scripts/eda/pcb_gnd_via_fence.js) | Clearance-verified EMI perimeter `GND` via-fence stitcher (`pitch = 5mm`, skips obstacles & RF antenna keepouts) |
| [scripts/eda/pcb_stamp_banner.js](./scripts/eda/pcb_stamp_banner.js) | Collision-checked PCB silkscreen title/revision/date banner stamper (`>= 42/7 mil` JLCPCB printable) |
| [scripts/eda/apply_pcb_locks.js](./scripts/eda/apply_pcb_locks.js) | Ready-to-run `lceda-pro invoke` ECO protector locking unaffected PCB components, tracks, and vias |
| [scripts/eda/pcb_4layer_finalize.js](./scripts/eda/pcb_4layer_finalize.js) | Idempotent 4-layer restore, `In1`/`In2` inset copper pours, inner-track hygiene, and ratline/DRC audit |
| [scripts/eda/pcb_stitch_islands.js](./scripts/eda/pcb_stitch_islands.js) | Clearance-verified (`>= 23 mil` L1+L4) inner-plane stitching via placer for remaining power/GND islands |
| [scripts/eda/audit_pcb_rules.js](./scripts/eda/audit_pcb_rules.js) | Read-only pre-export PCB copper layer, min via/trace, ratline & categorized DRC auditor |
| [scripts/eda/pcb_pre_fab_checklist.js](./scripts/eda/pcb_pre_fab_checklist.js) | Read-only final pre-Gerber manufacturing gate (board outline, designator integrity, fiducials, silk DFM, pours, ratlines & DRC) |
| [scripts/eda/pcb_bom_pnp_sync.js](./scripts/eda/pcb_bom_pnp_sync.js) | Read-only live EasyEDA Pro PCB footprint outline-bounds & designator completeness auditor |
| [scripts/eda/pcb_net_length_report.js](./scripts/eda/pcb_net_length_report.js) | Read-only live EasyEDA Pro PCB per-net copper track length (`mm`) & via-count profiler |
| [scripts/eda/pcb_drc_summary.js](./scripts/eda/pcb_drc_summary.js) | Read-only live EasyEDA Pro PCB DRC rule-category aggregator & top-offender summary exporter |
| [scripts/eda/export_fab_bundle.js](./scripts/eda/export_fab_bundle.js) | Ready-to-run `lceda-pro invoke` Gerber/BOM/PnP/PNG/DRC/OrderURL exporter (`ONLINE` & `half_offline`) |
| [scripts/eda/eprj3_project_bootstrap.js](./scripts/eda/eprj3_project_bootstrap.js) | Live `lceda-pro invoke` opened `.eprj3` project metadata, schematic sheet list & PCB track/pour inventory reader |
| [references/00-command-cheatsheet.md](./references/00-command-cheatsheet.md) | One-page phase-indexed CLI cheat sheet for Mode A, Mode B ECO, and skill self-test |
| [references/05-circuit-patterns.md](./references/05-circuit-patterns.md) | Proven sub-circuit checklists (USB-C, LDO/Buck, LiPo, MCU/XTAL, I2C/SPI) & live-verified JLC golden parts |
| [references/06-troubleshooting-and-recovery.md](./references/06-troubleshooting-and-recovery.md) | Symptom → Root Cause → Deterministic Fix runbook for `lceda-pro` v4.1.x & JLCPCB SMT pitfalls |
| [examples/prompt-badge-walkthrough.md](./examples/prompt-badge-walkthrough.md) | End-to-end worked example covering Mode A (4L 296-part Prompt Badge) and Mode B (V2→V2.1 buzzer ECO) |
| [examples/esp32-s3-epaper/design_spec.json](./examples/esp32-s3-epaper/design_spec.json) | End-to-end ESP32-S3 e-paper showcase (`design_spec.json`, `sch_plans/`, `sch_review_pack.md`, `pre_eda_bom.csv`, `pcb_placement_plan.json`, `board_pins.h`/`.py`, `hardware_portal.html`) |
| [examples/stm32-can-motor-ctrl/design_spec.json](./examples/stm32-can-motor-ctrl/design_spec.json) | End-to-end 2-page 46-part industrial STM32 + CAN-FD + DRV8833 motor-controller showcase (33/33 pipeline stages, `100/100 Grade A+`) |
| [resources/design_spec.template.json](./resources/design_spec.template.json) | Structured product spec, power/LDO thermal budget, bus/crystal checks, cost & mechanical template |
| [resources/design_lock.template.json](./resources/design_lock.template.json) | Persistent constraint lock schema for safe incremental ECO |
| [resources/eco_report.template.md](./resources/eco_report.template.md) | Closed-loop ECO verification report template |
| [resources/sch_page_plan.template.json](./resources/sch_page_plan.template.json) | Declarative schematic page blueprint schema consumed by `sch_plan_lint.py` & `build_sch_sheet.js` |
