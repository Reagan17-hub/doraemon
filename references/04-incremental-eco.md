# Mode B: Surgical Incremental Revision (ECO) & Closed-Loop Regression

When a user adds features, swaps components, or changes requirements on an existing EDA project, **never rebuild the project from scratch** unless the user explicitly asks for a full redesign. Execute a disciplined Engineering Change Order (ECO) that preserves every locked constraint and verifies every affected metric.

## 1. Persistent Constraint Lock (`design_lock.json`)

Every managed project maintains `<outDir>/design_lock.json` (schema in `../resources/design_lock.template.json`), recording:
- `board_outline`: exact `width_mm`, `height_mm`, origin, and outline vertices.
- `stackup`: `copper_layers` (`2` or `4`) and inner layer net assignments (`In1: GND`, `In2: 5V`).
- `locked_components`: array of `{ designator, layer, x_mm, y_mm, rotation, tolerance_mm, reason }` for mechanically fixed parts (connectors, displays, LED matrices, switches, mounting holes, headers).
- `locked_nets`: critical nets that must not be dropped or altered without explicit unlock (e.g., `I2C1_SCL/SDA`, `USB_DP/DM`, `SWDIO/SWCLK`).
- `budgets`: `{ max_bom_cost_usd, max_5v_ma, max_3v3_ma, fuse_hold_ma, ldo_max_ma }`.
- `eco_history`: chronological list of revision IDs, deltas, and unlocked overrides.

If an existing project lacks `design_lock.json`, run a read-only capture script on the current PCB and schematic to build the initial baseline `design_lock.json` and save `before_netlist.net`, `before_bom.csv`, and `before_pcb_snapshot.json` **before making any edit**.

## 2. ECO Impact Analysis (Before Editing)

Before running any write command, classify every requested change and inspect its blast radius:

| Change Type | Schematic Strategy | PCB Strategy | Must Re-Verify |
|---|---|---|---|
| **Pin-compatible part swap** (e.g., different 0402 resistor value, LDO/LED alternate) | Use `SCH_SourcePrimitiveComponent.replace` (**preserves `Unique ID`**!) | `importChanges` updates metadata/value in-place; **0 footprint movement, 0 re-routing** | JLC SMT stock & cost, power/RC/current rating, BOM/PnP export |
| **Non-pin-compatible IC / package swap** | `remove` old + `add` new + rewire local pins only | Lock all other parts/tracks; move/place new footprint in local clearance; re-route affected nets (`KEEP`) | Netlist diff, SCH+PCB DRC=0, `lock_diff_guard`, thermal/power budget |
| **Feature / module addition** (e.g., add buzzer, EEPROM, status LED, battery charger) | Add on spare A3 area or append new schematic page; wire to existing nets via clean labels | Lock all existing parts/tracks (`primitiveLock: true`); place new parts in free zones; incremental `KEEP` route | Netlist diff (existing nets intact), power/fuse/LDO headroom, BOM cost, DRC=0 |
| **Mechanical / stackup / interface change** | Update affected schematic interface | Explicitly confirm unlocking ONLY the affected entry in `design_lock.json`; update lock version | Full `lock_diff_guard` on all remaining locked items, Gerber DFM, DRC=0 |

## 3. Preserving `Unique ID` & Locked PCB Geometry

- **Why `Unique ID` Matters**: EasyEDA Pro links schematic components to PCB footprints via `Unique ID` (`gge<N>`). Deleting and re-adding an unchanged schematic component assigns a new `Unique ID`, causing `importChanges` to delete the placed/routed PCB footprint and drop a fresh unplaced footprint!
- **Golden Rules**:
  1. Never touch, delete, or bulk-recreate unaffected schematic pages or components.
  2. For part swaps, always use `SCH_SourcePrimitiveComponent.replace`.
  3. Before running `pcb_Document.importChanges(undefined, true)`, iterate all existing PCB components, tracks, and vias NOT in the ECO affected set and set `primitiveLock: true`.
  4. Delete only invalidated tracks on explicitly modified nets; run `startAutoRouting` with `existingPrimitiveMode: EPCB_AutoRoutingExistingPrimitiveMode.KEEP`.
  5. Rebuild all copper pours (`rebuildAllCopperRegions()`).

## 4. Five-Point Closed-Loop Verification Gate

An ECO revision is **NOT** complete until ALL FIVE gates pass:

1. **Netlist Diff Regression (`scripts/netlist_audit.py --before ... --after ...`)**:
   - Confirm added/removed components and nets match the ECO plan **1-to-1**.
   - Confirm `0` unintended changes on unaffected nets and `0` single-pin nets.
2. **Visual Audit (`SCH_Document.renderRegion` + PCB screenshot)**:
   - Visually inspect every modified schematic page and the updated PCB PNG via `read_file`.
3. **Zero-DRC Gate**:
   - `SCH_Drc.check(true, false, true)` -> `0` violations (`drcPassed: true`).
   - `PCB_Drc.check(true, false, false)` -> `true` AND `checkDetailed().totalCount === 0`.
4. **Locked Constraint Guard (`scripts/lock_diff_guard.py`)**:
   - Capture `after_pcb_snapshot.json` via `scripts/eda/snapshot_pcb.js` and run:
     ```powershell
     python "<skill_dir>/scripts/lock_diff_guard.py" --lock "<outDir>/design_lock.json" --snapshot "<outDir>/after_pcb_snapshot.json"
     ```
   - Must return `PASS` with `0` unauthorized constraint violations.
5. **DFM, Sourcing & Impacted Key Metrics Re-Verification (One-Command Unified Gate)**:
   - Re-export Gerber/BOM/PnP via `scripts/eda/export_fab_bundle.js` (unpack via `run_gate.py --unpack-bundle`), then run:
     ```powershell
     python "<skill_dir>/scripts/run_gate.py" --mode eco --spec "<outDir>/design_spec.json" --before-spec "<outDir>/before_spec.json" --lock "<outDir>/design_lock.json" --snapshot "<outDir>/after_pcb_snapshot.json" --net "<outDir>/after.net" --before-net "<outDir>/before.net" --gerber "<outDir>/Board_Gerber.zip" --bom "<outDir>/Board_BOM.csv" --before-bom "<outDir>/before_bom.csv" --pnp "<outDir>/Board_PnP.csv" --write-eco-report "<outDir>/eco_report.md"
     ```

## 5. Turnkey Two-Command Mode B Orchestrator (`eda_skill.py eco-run`)

Instead of wiring individual ECO scripts manually, run the two-phase orchestrator:
```powershell
# Phase E2-E3: Diff plans, check locks (exit 2 on conflict), emit sch_eco.json, pcb_unlock.json & freezones
python "<skill_dir>/scripts/eda_skill.py" eco-run plan --before-plan P1_v1.json --after-plan P1_v2.json --before-net before.net --lock design_lock.json --before-snapshot before_snap.json --out-dir eco_plan/

# Phase E5: Verify UIDs, netlist diff, lock guard, PCB visual diff, Gerber diff & budget delta in one shot
python "<skill_dir>/scripts/eda_skill.py" eco-run verify --before-net before.net --after-net after.net --lock design_lock.json --before-snapshot before_snap.json --after-snapshot after_snap.json --before-gerber V1_Gerber.zip --after-gerber V2_Gerber.zip --out-dir eco_verify/
```
   - Confirm `OVERALL RESULT: PASS` and review the generated `eco_report.md`.
