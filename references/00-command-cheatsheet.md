# Quick-Reference CLI Command Cheat Sheet (`eda-concept-to-fab`)

Set `$S = "$HOME/.gemini/config/skills/eda-concept-to-fab/scripts"` (PowerShell) or `S="$HOME/.gemini/config/skills/eda-concept-to-fab/scripts"` (Bash/macOS/Linux).
Or use the unified front-door CLI: `python "$S/eda_skill.py" list` (`concept`, `gate`, `eco-plan`, `freezone`, `header`, `release`, `test`).

| Phase | Goal | Exact Command |
| --- | --- | --- |
| **Phase 0** | Preflight client, mode & sessions | `python "$S/eda_invoke.py" preflight --save-evidence evidence/preflight.json` |
| **Phase 0** | Query authoritative client API doc | `python "$S/eda_invoke.py" doc --class-name SCH_SourcePrimitiveComponent --method-name replace` |
| **Phase 1–4** | **One-Shot Concept → Full Pre-EDA Pack** | `python "$S/eda_skill.py" pipeline --concept "<one-sentence idea>" --out-dir ./my_board [--online-stock]` |
| **Phase 1** | Scaffold project workspace & contracts | `python "$S/init_project.py" --out-dir <dir> --name "<Name>" --width-mm 70 --height-mm 50 --layers 4 --max-bom-usd 15` |
| **Phase 1** | Compile one-sentence idea into `design_spec.json` | `python "$S/concept_to_spec.py" --concept "<one-sentence idea>" --out design_spec.json --markdown` |
| **Phase 1** | Trace/XTAL/LiPo/RC/ADC/Shunt/I2C/DC-DC/OpAmp/FET | `python "$S/eda_skill.py" dcdc buck --vin-max 12 --vout 3.3 --iout-a 1.5`, `opamp non-inv --gain 5`, `mosfet --vbus 12 --iload-a 2.5 --rdson-mohm 30` |
| **Phase 1** | JLCPCB 4L 50Ω RF & 90Ω USB impedance calc | `python "$S/eda_skill.py" imp presets` / `imp diff --zdiff 90 --gap-mm 0.15 --stackup JLC3313` |
| **Phase 1** | RF antenna, HS timing & Friis link-budget calc | `python "$S/eda_skill.py" rf-calc antenna --freq-mhz 2450`, `rf-calc timing --tr-ns 1 --len-mm 65`, `rf-calc link-budget --tx-dbm 20 --rx-sens-dbm -98 --freq-mhz 2450` |
| **Phase 1** | Enclosure thermal rise & heatsink sizing | `python "$S/eda_skill.py" thermal enclosure --power-w 1.5 --w-mm 76 --d-mm 56 --h-mm 18` & `thermal heatsink --power-w 4 --r-jc 3` |
| **Phase 1** | IPC-7351B footprints & 8-in-1 EE Calculator UI | `python "$S/eda_skill.py" footprint qfn --pins 32 --pitch 0.5 --body 5 --ep 3.2 --out-svg qfn32.svg` & `calc-ui --out hw_calculators.html` |
| **Phase 2** | Verify power, thermal, crystal, pin-mux & I2C | `python "$S/spec_budget_audit.py" --spec design_spec.json`, `pinmux_audit.py --spec design_spec.json` & `eda_skill.py bus-audit --spec design_spec.json` |
| **Phase 2** | Side-by-side architecture/revision trade-off | `python "$S/eda_skill.py" compare --dir-a ./revA --dir-b ./revB --out-md SPEC_COMPARE.md` |
| **Phase 2** | Power-rail DAG, thermal cascade & EMC/ESD audit | `python "$S/eda_skill.py" power-tree --spec design_spec.json --out-svg power_tree.svg` & `emc-audit audit --spec design_spec.json` |
| **Phase 2** | Component derating & FIT/MTBF reliability audit | `python "$S/eda_skill.py" reliability --spec design_spec.json --bom pre_eda_bom.csv --out-md RELIABILITY_REPORT.md` & `compliance --spec design_spec.json` |
| **Phase 2** | Live JLC SMT stock, price & search | `python "$S/jlc_stock_check.py" --bom BOM.csv --boards 5 --strict-stock` / `--search "10k 0402" --basic-only` |
| **Phase 2** | Batch cost curve, feeder-fee & supply-risk audit | `python "$S/bom_optimizer.py" --bom BOM.csv --boards 5 --find-alternatives` & `eda_skill.py bom-risk --bom BOM.csv --boards 50` |
| **Phase 2** | Pre-placement symbol pinout & 10-grid parity | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/inspect_parts_geometry.js" --config-var __LCSC_IDS__ --config-json '["C3001172","C165948"]' --save-value parts_geom.json` |
| **Phase 3** | Plan non-overlapping A4/A3 schematic blocks | `python "$S/sch_layout_planner.py" --spec design_spec.json --out sch_floorplan.json` |
| **Phase 3** | Auto-compile MCU + 20 sub-circuits (`spec-to-plan`) | `python "$S/eda_skill.py" sch-gen spec-to-plan --spec design_spec.json --parts-geom parts_geom.json --out-dir sch_plans/` |
| **Phase 3** | Lint blueprint vs real symbols + SVG preview | `python "$S/eda_skill.py" sch-lint --plan sch_plans/P1_plan.json --parts-geom parts_geom.json --preview-svg preview_P1.svg` |
| **Phase 3** | Multi-page cross-sheet consistency & net index | `python "$S/eda_skill.py" sch-multipg --plans sch_plans/*_plan.json --write-index sch_net_index.md` & `sch-erc --plans sch_plans/*_plan.json --spec design_spec.json` |
| **Phase 3** | Emit PCB Net Classes & offline Protel2/SPICE | `python "$S/eda_skill.py" sch-netclass --plans sch_plans/*_plan.json --spec design_spec.json --out-md SCH_NET_CLASSES.md` & `sch-netlist --plans sch_plans/*_plan.json --out-net pre_eda.net` |
| **Phase 3** | Renumber RefDes & build DNP assembly variants | `python "$S/eda_skill.py" sch-renum --plans sch_plans/*_plan.json --out-dir renum/ --lock J1 U1` & `sch-variant --plans sch_plans/*_plan.json --variant LITE --dnp Q1 --out-dir variants/` |
| **Phase 3** | **One-Shot 9-Stage Schematic Sign-Off Pack** | `python "$S/eda_skill.py" sch-signoff --spec design_spec.json --plans sch_plans/*_plan.json --out-dir sch_signoff/` & `sch-parts --plans sch_plans/*_plan.json` |
| **Phase 3** | Pre-EDA BOM CSV extract & refdes hygiene check | `python "$S/eda_skill.py" sch-bom --plans sch_plans/*_plan.json --out-bom pre_bom.csv` |
| **Phase 3** | Generate Power Tree, Block Mermaid & review doc | `python "$S/eda_skill.py" sch-doc --plans sch_plans/*_plan.json --spec design_spec.json --out sch_review_pack.md` |
| **Phase 3** | Trace signals, BFS paths & interactive explorer | `python "$S/eda_skill.py" sch-trace path --plans sch_plans/*_plan.json --from J1 --to U1` & `sch-trace explore --plans sch_plans/*_plan.json --out-html sch_explorer.html` |
| **Phase 3** | Declaratively build schematic page in EDA | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/build_sch_sheet.js" --config-var __SCH_PLAN__ --config-file sch_page_plan.json` |
| **Phase 3** | Pre-DRC 10-grid, NetFlags, declutter & title block | `... --script "$S/eda/verify_sch_grid.js"`, `sch_netlabel_hygiene.js`, `sch_auto_annotate_and_clean.js`, `sch_title_block.js` & `audit_sch_aesthetics.js` |
| **Phase 3** | Export SCH PNGs + UID manifest + `.net` | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/export_sch_audit.js" --config-var __SCH_CFG__ --config-json '{"prefix":"V1"}' --unpack-to outputs/` |
| **Phase 3** | Visual PNG + Netlist + Topology ERC | `python "$S/visual_png_audit.py" --images outputs/V1_P*.png` & `python "$S/erc_topology_audit.py" --net outputs/V1_NET.net` |
| **Phase 4** | Initialize board outline, layers & DRC rules | `... --script "$S/eda/create_pcb_outline.js" --config-var __BOARD_SPEC__ --config-file design_spec.json` & `... --script "$S/eda/pcb_set_rules.js"` |
| **Phase 4** | Plan collision-free PCB placement + SVG preview | `python "$S/eda_skill.py" pcb-place --spec design_spec.json --plans sch_plans/*_plan.json --out pcb_placement_plan.json --preview-svg pcb_plan.svg` |
| **Phase 4** | Apply PCB placement lock-safely in EDA | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/apply_pcb_placement.js" --config-var __PCB_PLACE__ --config-file pcb_placement_plan.json` |
| **Phase 4** | Verify connector orientation & silkscreen DFM | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/pcb_silk_and_orient.js" --config-var __SILK_CFG__ --config-json '{"autoFix":true}'` |
| **Phase 4** | Pre-route LED/key matrix & place 3 fiducials | `... --script "$S/eda/pcb_preroute_matrix.js"` & `... --script "$S/eda/pcb_add_fiducials.js"` |
| **Phase 4** | Thermal vias, RF keepout & DFT test points | `... --script "$S/eda/pcb_thermal_and_keepout.js"` & `... --script "$S/eda/pcb_add_testpoints.js"` |
| **Phase 4** | Clean 4L `ULTRA_FAST` route + inner pours | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/pcb_autoroute_clean.js" --config-var __ROUTE_CFG__ --config-json '{"targetLayers":4,"in1Net":"GND","in2Net":"5V"}'` |
| **Phase 4** | Pre-export PCB rules, SI/PI, PDN IR-drop | `python "$S/eda_skill.py" pcb-route --snapshot pcb_snapshot.json --spec design_spec.json` & `pcb-pdn audit --spec design_spec.json --snapshot pcb_snapshot.json` |
| **Phase 4** | Clean DRC, GND fence & revision silk banner | `... --script "$S/eda/pcb_clean_drc.js"`, `pcb_gnd_via_fence.js` & `pcb_stamp_banner.js` |
| **Phase 5** | **One-Shot PCB Sign-Off & Handover Pack** | `python "$S/eda_skill.py" pcb-signoff --spec design_spec.json --gerber V1_Gerber.zip --bom V1_BOM.csv --pnp V1_PnP.csv --snapshot pcb_snapshot.json --out-dir pcb_signoff/` |
| **Phase 5** | IPC-2221B spacing, via AR, Z-height & fab notes | `python "$S/eda_skill.py" pcb-fab via-check --drill-mm 0.3 --pad-mm 0.55` & `pcb-mech --placement pcb_placement_plan.json --max-top-z-mm 9` |
| **Phase 5** | JLCPCB V-Cut/Tab panelization & edge risk | `python "$S/eda_skill.py" pcb-panel --spec design_spec.json --placement pcb_placement_plan.json --preview-svg panel.svg` |
| **Phase 5** | Export CAD R12 DXF & 3D OpenSCAD enclosure | `python "$S/eda_skill.py" pcb-dxf --spec design_spec.json --placement pcb_placement_plan.json --out board_mech.dxf` & `enclosure --spec design_spec.json --placement pcb_placement_plan.json --out enclosure.scad` |
| **Phase 5** | Interactive iBOM & 3D PCB orbit visualizer | `python "$S/eda_skill.py" ibom --placement pcb_placement_plan.json --bom pre_eda_bom.csv --spec design_spec.json --out ibom.html` & `pcb-3d --placement pcb_placement_plan.json --spec design_spec.json --out pcb_3d_preview.html` |
| **Phase 5** | Pogo-pin production test jig & OpenSCAD cradle | `python "$S/eda_skill.py" jig-plan --spec design_spec.json --placement pcb_placement_plan.json --out-scad pogo_jig.scad --out-md POGO_JIG_SPEC.md` |
| **Phase 1** | TVS/ESD clamp margin & reverse-polarity solver | `python "$S/eda_skill.py" tvs-calc tvs --interface usb2 --vwork 5 --ic-abs-max 6.5 --vrwm 5.25 --vclamp 6.0 --cj-pf 2.5` & `tvs-calc rpp --vin 24 --iload-a 2.5 --with-gate-zener` |
| **Phase 5** | Offline Gerber layer viewer & SMT assembly map | `python "$S/eda_skill.py" gerber-view --gerber V1_Gerber.zip --out-html gerber_viewer.html` & `pcb-asm --pnp V1_PnP.csv --bom V1_BOM.csv --gerber V1_Gerber.zip --out-html assembly_map.html` |
| **Phase 4** | Restore 4L stackup & uncut In1/In2 pours | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/pcb_4layer_finalize.js" --config-var __L4_CFG__ --config-json '{"in1Net":"GND","in2Net":"5V"}'` |
| **Phase 4** | Stitch remaining power/GND islands safely | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/pcb_stitch_islands.js" --config-var __STITCH_CFG__ --config-json '{"nets":["GND","5V"]}'` |
| **Phase 4** | Pre-export PCB rules, SI/PI skew & rail width | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/audit_pcb_rules.js"` & `python "$S/eda_skill.py" pcb-route --snapshot pcb_snapshot.json --spec design_spec.json` |
| **Phase 4** | Capture PCB snapshot & bootstrap lock | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/snapshot_pcb.js" --save-value pcb_snapshot.json` & `python "$S/lock_manager.py" init --snapshot pcb_snapshot.json --spec design_spec.json --lock-components J1 --out design_lock.json` |
| **Phase 5** | Export Gerber/BOM/PnP/PNG/OrderURL | `... --script "$S/eda/pcb_pre_fab_checklist.js"` & `... --script "$S/eda/export_fab_bundle.js" --config-var __FAB_CFG__ --config-json '{"prefix":"V1"}' --unpack-to outputs/` |
| **Phase 5** | **13-Gate Fab Audit + SMT + Dashboard + BringUp** | `python "$S/run_gate.py" --mode fab --spec design_spec.json --lock design_lock.json --snapshot pcb_snapshot.json --net outputs/V1_NET.net --gerber outputs/V1_Gerber.zip --bom outputs/V1_BOM.csv --pnp outputs/V1_PickAndPlace.csv --images outputs/V1_*.png --emit-jlc-dir jlc_smt --write-report outputs/fab_report.md --write-html outputs/dashboard.html --write-bringup outputs/bringup.md` |
| **Phase 5** | Generate bring-up firmware & PlatformIO scaffold | `python "$S/eda_skill.py" fw-smoke --spec design_spec.json --out-py bringup_smoke.py --out-ino bringup_smoke.ino` & `fw-scaffold --spec design_spec.json --out-dir firmware/` |
| **Phase 5** | Generate lab bench bring-up & factory QC plan | `python "$S/eda_skill.py" testplan --spec design_spec.json --out-md BRINGUP_TEST_PLAN.md --out-csv bench_test_log.csv` |
| **Phase 5** | Connector pinout & wire-harness SVG/MD spec | `python "$S/eda_skill.py" harness --spec design_spec.json --plans sch_plans/*.json --out-md HARNESS_SPEC.md --out-svg harness_pinout.svg` |
| **Phase 5** | Build Hardware Portal & Pre-Tapeout Review UI | `python "$S/eda_skill.py" review-ui --spec design_spec.json --out design_review_checklist.html` & `portal --project-dir ./my_board --out ./my_board/hardware_portal.html` |
| **Phase 5** | Turnkey 5–500 pcs PCBA quote & project audit | `python "$S/eda_skill.py" quote --spec design_spec.json --bom pre_eda_bom.csv --out-svg pcba_cost_curve.svg` & `audit-project --project-dir ./my_board` |
| **Phase 5** | Sanitize JLCPCB BOM/CPL before SMT upload | `python "$S/eda_skill.py" jlc-prep --bom V1_BOM.csv --cpl V1_PnP.csv --out-dir jlc_ready/ [--fix-rotations]` |
| **Phase 5** | Pack & verify SHA-256 factory release | `python "$S/eda_skill.py" release-notes --project-dir ./my_board --rev V1.0 --out HW_RELEASE_NOTES.md` & `release_pack.py pack ...` |
| **ECO E2–E5** | **One-Shot Mode B ECO Plan & Verify** | `python "$S/eda_skill.py" eco-run plan --before-plan P1_v1.json --after-plan P1_v2.json --before-net V1.net --lock design_lock.json --out-dir eco_plan/` & `eco-run verify ...` |
| **ECO E2** | Blast-radius plan & lock-conflict check | `python "$S/eco_planner.py" plan --net before.net --lock design_lock.json --touch-components ... --add-nets ...` |
| **ECO E2** | Audited unlock override (if authorized) | `python "$S/lock_manager.py" override --lock design_lock.json --rev 1.1.0 --summary "..." --unlock-component J1 --refresh-from after_snap.json` |
| **ECO E3** | Compile blueprint diff into `sch_eco.json` | `python "$S/eda_skill.py" sch-diff --before P1_v1.json --after P1_v2.json --lock design_lock.json --out-eco sch_eco.json` |
| **ECO E3** | Surgical schematic replace/add/remove | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/apply_sch_eco.js" --config-var __SCH_ECO__ --config-file sch_eco.json` |
| **ECO E3** | Pre-import `Unique ID` guard | `python "$S/eco_planner.py" check-uids --before before_sch_manifest.json --after after_sch_manifest.json` |
| **ECO E4** | Find collision-free ECO placement slots | `python "$S/pcb_freezone_finder.py" --snapshot before_pcb_snapshot.json --layer Bottom --need-w 6 --need-h 6 --count 4 --near U1` |
| **ECO E4** | Lock unaffected PCB copper before sync | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/apply_pcb_locks.js" --config-var __ECO_UNLOCK__ --config-json '{"designators":[...],"nets":[...]}'` |
| **ECO E5** | **13-Gate ECO Regression + Auto Report** | `python "$S/run_gate.py" --mode eco --spec spec_v2.json --before-spec spec_v1.json --lock design_lock.json --snapshot after_snap.json --net after.net --before-net before.net --before-manifest before_m.json --after-manifest after_m.json --gerber V2_Gerber.zip --bom V2_BOM.csv --before-bom V1_BOM.csv --pnp V2_PnP.csv --write-report eco_report.md --write-html eco_dashboard.html` |
| **ECO E5** | Visual before/after PCB & Gerber copper diff | `python "$S/eda_skill.py" eco-diff --before-pnp V1_PnP.csv --after-pnp V2_PnP.csv --out-html eco_diff.html` & `gerber-diff --before V1_Gerber.zip --after V2_Gerber.zip --out-html gerber_diff.html` |
| **ECO E5** | BOM revision diff & multi-board order merge | `python "$S/eda_skill.py" bom-diff diff --before V1_BOM.csv --after V2_BOM.csv --out-md BOM_DIFF.md` & `bom-diff merge --boms A.csv B.csv --boards 10 --out merged.csv` |
| **Health** | Verify entire skill installation & integrity | `python "$S/eda_skill.py" doctor --strict` & `python "$S/self_test.py" [--online]` |
