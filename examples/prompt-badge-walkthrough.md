# Worked Walkthrough: Prompt Badge (Mode A Concept-to-Fab & Mode B Incremental ECO)

This concrete end-to-end reference demonstrates every phase and command on a real 4-layer 296-component hardware project (**Prompt Badge**: `CH32V203C8T6` + 2×`HT16K33A` + 32×8 0402 LED matrix + `LSM6DS3TR-C` IMU + USB-C + 3 buttons + SWD, `96.5 × 49.5 mm`, `L1 / In1 GND / In2 5V / L4`).

---

## Part 1 — Mode A: Concept-to-Fab (`Phase 0 → Phase 5`)

### Phase 0: Preflight
```powershell
python "<skill_dir>/scripts/eda_invoke.py" preflight --save-evidence "<outDir>/evidence/preflight.json"
```
Verify `connected: true`, record `mode` (`ONLINE` or `half_offline`), confirm project name & output directory with the user, and never touch any `origin: "user"` session unless authorized.

### Phase 1 & 2: Spec Decomposition, Physics Sizing & Live Sourcing
1. Compute trace width & crystal load caps before selecting parts:
   ```powershell
   python "<skill_dir>/scripts/pcb_calc.py" trace --amps 0.75 --oz 1.0 --rise-c 10 --layer external
   python "<skill_dir>/scripts/pcb_calc.py" crystal --cl-pf 20 --stray-pf 4
   ```
2. Populate `<outDir>/design_spec.json` (from `resources/design_spec.template.json`) and validate physics & budgets:
   ```powershell
   python "<skill_dir>/scripts/spec_budget_audit.py" --spec "<outDir>/design_spec.json"
   ```
3. Verify live JLC SMT stock & BOM cost (and search alternatives if any part has low stock):
   ```powershell
   python "<skill_dir>/scripts/jlc_stock_check.py" --parts C3001172:1 C5444737:2 C264407:256 C82942:1 C967633:1 C165948:1 C883111:1 C9002:1 C307331:11 C96446:4 C1562:2 C25744:5 C25905:2 C25900:4 C692461:3 C2691448:1 --boards 1 --max-cost 15.0
   python "<skill_dir>/scripts/jlc_stock_check.py" --search "HT16K33A" --limit 5
   ```

### Phase 3: Schematic Build, Grid Hygiene & Visual/Netlist/DRC Gate
After generating `P1` (MCU/Power/UI/IMU/SWD), `P2` (Left 16×8 LED Matrix), and `P3` (Right 16×8 LED Matrix) on A3 (`1655×1170`) with 10-grid parity and merged wire groups:
```powershell
# 1. Pre-DRC 10-grid parity & binding hygiene
python "<skill_dir>/scripts/eda_invoke.py" run --session <SID> --script "<skill_dir>/scripts/eda/verify_sch_grid.js" --save-evidence "<outDir>/evidence/sch_grid.json"

# 2. Export rendered PNGs (2400px), Unique ID manifest, SCH DRC, and Protel 2.0 netlist
python "<skill_dir>/scripts/eda_invoke.py" run --session <SID> --script "<skill_dir>/scripts/eda/export_sch_audit.js" --config-var __SCH_CFG__ --config-json '{"prefix":"PromptBadge_V2"}' --unpack-to "<outDir>" --save-evidence "<outDir>/evidence/sch_audit.json"

# 3. Audit netlist (296 components, 74 nets, 0 single-pin nets)
python "<skill_dir>/scripts/netlist_audit.py" --net "<outDir>/PromptBadge_V2_NET.net" --require-net 5V:15 3V3:20 GND:42 I2C1_SCL:3 I2C2_SCL:3 BOOT1:2 IMU_CS:3
```
Visually inspect `PromptBadge_V2_P1.png`, `P2.png`, `P3.png` via `read_file` and confirm `SCH DRC = 0`.

### Phase 4 & 5: 4-Layer PCB, Lock Initialization, Export & Unified Gate
After mechanical placement, matrix pre-routing, and 2-layer `ULTRA_FAST` (`KEEP`) routing:
```powershell
# 1. Restore 4 layers, build In1_GND & In2_5V inset pours, check inner tracks & DRC
python "<skill_dir>/scripts/eda_invoke.py" run --session <SID> --script "<skill_dir>/scripts/eda/pcb_4layer_finalize.js" --config-var __L4_CFG__ --config-json '{"in1Net":"GND","in2Net":"5V","insetMm":0.5}' --save-evidence "<outDir>/evidence/pcb_l4.json"

# 2. Capture PCB snapshot and bootstrap design_lock.json
python "<skill_dir>/scripts/eda_invoke.py" run --session <SID> --script "<skill_dir>/scripts/eda/snapshot_pcb.js" --save-value "<outDir>/pcb_snapshot.json"
python "<skill_dir>/scripts/lock_manager.py" init --snapshot "<outDir>/pcb_snapshot.json" --spec "<outDir>/design_spec.json" --lock-components J1 J2 SW1 SW2 SW3 --lock-prefix D --out "<outDir>/design_lock.json"

# 3. Export Gerber ZIP, BOM, PnP, PCB PNG, DRC, and silent Order URL
python "<skill_dir>/scripts/eda_invoke.py" run --session <SID> --script "<skill_dir>/scripts/eda/export_fab_bundle.js" --config-var __FAB_CFG__ --config-json '{"prefix":"PromptBadge_V2"}' --unpack-to "<outDir>" --save-evidence "<outDir>/evidence/fab_bundle.json"

# 4. Unified Closed-Loop Fab Gate
python "<skill_dir>/scripts/run_gate.py" --mode fab --spec "<outDir>/design_spec.json" --lock "<outDir>/design_lock.json" --snapshot "<outDir>/pcb_snapshot.json" --net "<outDir>/PromptBadge_V2_NET.net" --gerber "<outDir>/PromptBadge_V2_Gerber.zip" --bom "<outDir>/PromptBadge_V2_BOM.csv" --pnp "<outDir>/PromptBadge_V2_PickAndPlace.csv"
```
Close any CLI-created session (`lceda-pro session close --session <SID> --destroy`) and report verified outputs.

---

## Part 2 — Mode B: Incremental ECO (`V2 → V2.1`, Add Passive Buzzer `BZ1` + MOSFET Driver `Q1`)

### Phase E1 & E2: Baseline Snapshot & Blast-Radius Plan
```powershell
python "<skill_dir>/scripts/eco_planner.py" plan --net "<outDir>/PromptBadge_V2_NET.net" --lock "<outDir>/design_lock.json" --add-components BZ1 Q1 R12 D257 --touch-nets 5V GND --add-nets BUZZ_PWM --json > "<outDir>/evidence/eco_plan.json"
```
Confirm `lockConflicts.requiresExplicitOverride === false` (0 locked parts touched; `96.5×49.5 mm`, 4L stackup, `J1`, `D1..D256` remain strictly locked).

### Phase E3: Surgical Schematic Edit & `Unique ID` Guard
Add `BZ1`, `Q1`, `R12` (10k gate pulldown), and `D257` (`1N4148WS` flyback diode per `references/05-circuit-patterns.md`) on spare `P1` space without touching existing components, export `PromptBadge_V21` audit bundle, and verify `0` `Unique ID` churn BEFORE PCB sync:
```powershell
python "<skill_dir>/scripts/eco_planner.py" check-uids --before "<outDir>/PromptBadge_V2_sch_manifest.json" --after "<outDir>/PromptBadge_V21_sch_manifest.json"
```

### Phase E4: Lock Unaffected PCB Copper, Sync & Incremental Route
```powershell
# Lock all existing components, tracks & vias; unlock only BZ1/Q1/R12/D257 & BUZZ_PWM
python "<skill_dir>/scripts/eda_invoke.py" run --session <SID> --script "<skill_dir>/scripts/eda/apply_pcb_locks.js" --config-var __ECO_UNLOCK__ --config-json '{"designators":["BZ1","Q1","R12","D257"],"nets":["BUZZ_PWM"]}' --save-evidence "<outDir>/evidence/eco_locks.json"
```
Run `importChanges`, place `BZ1/Q1/R12/D257` in free Bottom space, run `startAutoRouting` (`KEEP`), then run `pcb_4layer_finalize.js`.

### Phase E5: 6-Gate Closed-Loop ECO Regression & Auto Report
```powershell
python "<skill_dir>/scripts/run_gate.py" --mode eco --title "PromptBadge V2 -> V2.1 (Add Buzzer)" --spec "<outDir>/design_spec_v21.json" --before-spec "<outDir>/design_spec.json" --lock "<outDir>/design_lock.json" --snapshot "<outDir>/pcb_snapshot_v21.json" --net "<outDir>/PromptBadge_V21_NET.net" --before-net "<outDir>/PromptBadge_V2_NET.net" --before-manifest "<outDir>/PromptBadge_V2_sch_manifest.json" --after-manifest "<outDir>/PromptBadge_V21_sch_manifest.json" --gerber "<outDir>/PromptBadge_V21_Gerber.zip" --bom "<outDir>/PromptBadge_V21_BOM.csv" --before-bom "<outDir>/PromptBadge_V2_BOM.csv" --pnp "<outDir>/PromptBadge_V21_PickAndPlace.csv" --write-eco-report "<outDir>/eco_report_v21.md"
```
Confirm `OVERALL RESULT: PASS` across all 6 gates (`jlc_stock_check`, `gerber_dfm_audit`, `netlist_audit`, `lock_diff_guard`, `unique_id_guard`, `spec_budget_audit`) and deliver `eco_report_v21.md`.
