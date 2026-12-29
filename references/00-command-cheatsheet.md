# Quick-Reference CLI Command Cheat Sheet (`eda-concept-to-fab`)

Set `$S = "$HOME/.gemini/config/skills/eda-concept-to-fab/scripts"` (PowerShell) or `S="$HOME/.gemini/config/skills/eda-concept-to-fab/scripts"` (Bash/macOS/Linux).
Or use the unified front-door CLI: `python "$S/eda_skill.py" list` (`concept`, `gate`, `eco-plan`, `freezone`, `header`, `release`, `test`).

Replace placeholders with verified session and document IDs. For a file project keep the entire directory together, including the `.eprj3` index, `sch/`, `pcb/`, `panel/` and configuration. Follow [copy and preview checks](./23-jlceda-layout.md) before live edits. Script `dryRun: true` reads the active board. Wrapper `--dry-run` only previews the invocation.

| Phase | Goal | Exact Command |
| --- | --- | --- |
| **ViaLab** | Replay five saved four-layer cases and inspect both reference planes offline | `python "$S/eda_skill.py" return-via lab --html vias.html` |
| **Return vias** | Audit a saved [evidence directory](./30-return-vias.md) from the skill root | `python "$S/eda_skill.py" return-via audit examples/vialab/paired --json` |
| **Return vias** | Draw, save, reopen and check a new local teaching copy in Pro | `python "$S/eda_skill.py" return-via demo --case paired --out drawn --html drawn.html` |
| **Lanqiao** | Compare embedded exam variants and practice offline | `python "$S/eda_skill.py" lanqiao --paper 11P2 --detail` |
| **Lanqiao** | Find a [technique](./21-lanqiao-techniques.md) by number, concept or symptom | `python "$S/eda_skill.py" lanqiao --tips "按键消抖"` |
| **Lanqiao** | Compare scoped examples across two sessions | `python "$S/eda_skill.py" lanqiao --paper 15P --tips --out-html sessions.html` |
| **Lanqiao** | Build a [study page](./18-lanqiao.md) for all included sessions | `python "$S/eda_skill.py" lanqiao --out-html study.html` |
| **Lanqiao** | Replay 17P samples and compare supplied observations | `python "$S/eda_skill.py" lanqiao --replay examples/lanqiao/17P.json --json` |
| **Phase 0** | Preflight client, mode & sessions | `python "$S/eda_invoke.py" preflight --save-evidence evidence/preflight.json` |
| **Phase 0** | Query authoritative client API doc | `python "$S/eda_invoke.py" doc --class-name SCH_SourcePrimitiveComponent --method-name replace` |
| **Phase 1–4** | **One-Shot Concept → Full Pre-EDA Pack** | `python "$S/eda_skill.py" pipeline --concept "<one-sentence idea>" --out-dir ./my_board [--online-stock]` |
| **Review** | Verify the draft inventory | `python "$S/eda_skill.py" draft-check --draft ./my_board --require-manifest --json` |
| **Board fit** | Inspect dimensions, DXF and connector locations | `python "$S/eda_skill.py" fit --draft ./my_board --out-html fit.html --export original-fit.json --json` |
| **Board fit** | Compare a [mechanical target](./17-board-fit.md) | `python "$S/eda_skill.py" fit --draft ./my_board --target fit.json --json` |
| **Board fit** | Try an authorized J1 change on a copy and freeze other parts | `python "$S/eda_skill.py" trial-draft --draft ./my_board --fit fit.json --move-port J1 --out-dir trial-fit --json` |
| **Review** | Locate lost pins and sheets | `python "$S/eda_skill.py" draft-check --draft ./my_board --diagnose --json` |
| **Review** | Validate exported decisions against this draft and list open items | `python "$S/eda_skill.py" review-ui --draft ./my_board --record review.json --json` |
| **Review** | Build a fresh offline checklist for a verified draft | `python "$S/eda_skill.py" review-ui --draft ./my_board --out review.html` |
| **Review** | Require a named checklist and supporting notes | `python "$S/eda_skill.py" review-ui --draft ./my_board --record review.json --require-evidence --json` |
| **Handoff** | Check a design, review, latest records and initial readings on a copy | `python "$S/eda_skill.py" handoff --draft ./my_board --review review.json --records selected --baseline initial.json --expected-serials B01 B02 --out-dir send --json` |
| **Handoff** | [Independently rebuild a received engineering handoff](./16-handoff.md) | `python "$S/eda_skill.py" handoff --verify send/handoff.json --expected-sha256 DIGEST --out-dir received --json` |
| **Repair** | Restore the identified contacts from recorded evidence | `python "$S/eda_skill.py" trial-draft --draft ./my_board --restore-pins U3-1 --out-dir ./repair-pins --json` |
| **Review** | Replay a received repair on the original | `python "$S/eda_skill.py" draft-check --trial ./repair-pins --original ./my_board --json` |
| **Repair** | [Recover a draft in a new directory](13-draft-repair.md) | `python "$S/eda_skill.py" trial-draft --draft ./my_board --out-dir ./repair --no-move --json` |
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
| **Phase 3** | Auto-compile MCU + 30 sub-circuits (`spec-to-plan`) | `python "$S/eda_skill.py" sch-gen spec-to-plan --spec design_spec.json --parts-geom parts_geom.json --out-dir sch_plans/` |
| **Phase 3** | Lint blueprint vs real symbols + SVG preview | `python "$S/eda_skill.py" sch-lint --plan sch_plans/P1_plan.json --parts-geom parts_geom.json --preview-svg preview_P1.svg` |
| **Phase 3** | Multi-page cross-sheet consistency & net index | `python "$S/eda_skill.py" sch-multipg --plans sch_plans/*_plan.json --write-index sch_net_index.md` & `sch-erc --plans sch_plans/*_plan.json --spec design_spec.json` |
| **Phase 3** | Emit PCB Net Classes & offline Protel2/SPICE | `python "$S/eda_skill.py" sch-netclass --plans sch_plans/*_plan.json --spec design_spec.json --out-md SCH_NET_CLASSES.md` & `sch-netlist --plans sch_plans/*_plan.json --out-net pre_eda.net` |
| **Phase 3** | Renumber RefDes & build DNP assembly variants | `python "$S/eda_skill.py" sch-renum --plans sch_plans/*_plan.json --out-dir renum/ --lock J1 U1` & `sch-variant --plans sch_plans/*_plan.json --variant LITE --dnp Q1 --out-dir variants/` |
| **Phase 3** | **One-Shot 17-Stage Schematic Sign-Off Pack** | `python "$S/eda_skill.py" sch-signoff --spec design_spec.json --plans sch_plans/*_plan.json --out-dir sch_signoff/` & `sch-viewer --plans sch_plans/*_plan.json --out sch_viewer.html` |
| **Phase 3** | Schematic hierarchy SVG & diff-pair symmetry | `python "$S/eda_skill.py" sch-hier --plans sch_plans/*_plan.json --out-svg sch_hierarchy.svg` & `sch-diffpair --plans sch_plans/*_plan.json` |
| **Phase 3** | Pre-EDA BOM CSV extract & refdes hygiene check | `python "$S/eda_skill.py" sch-bom --plans sch_plans/*_plan.json --out-bom pre_bom.csv` |
| **Phase 3** | Generate Power Tree, Block Mermaid & review doc | `python "$S/eda_skill.py" sch-doc --plans sch_plans/*_plan.json --spec design_spec.json --out sch_review_pack.md` |
| **Phase 3** | Trace signals, BFS paths & interactive explorer | `python "$S/eda_skill.py" sch-trace path --plans sch_plans/*_plan.json --from J1 --to U1` & `sch-trace explore --plans sch_plans/*_plan.json --out-html sch_explorer.html` |
| **Phase 3** | Declaratively build schematic page in EDA | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/build_sch_sheet.js" --config-var __SCH_PLAN__ --config-file sch_page_plan.json` |
| **Phase 3** | Pre-DRC 10-grid, NetFlags, BOM sync & auto-fix | `... --script "$S/eda/verify_sch_grid.js"`, `sch_bom_sync.js`, `sch_erc_fix_hints.js`, `sch_erc_auto_fix.js`, `sch_mirror_and_orient_audit.js` & `audit_sch_aesthetics.js` |
| **Phase 3** | Export SCH PNGs / PDF / BOM / UID + `.net` | `... --script "$S/eda/export_sch_audit.js" --unpack-to outputs/` & `... --script "$S/eda/sch_export_pdf_and_bom.js" --unpack-to outputs/` |
| **Phase 3** | Visual PNG + Netlist + Topology ERC | `python "$S/visual_png_audit.py" --images outputs/V1_P*.png` & `python "$S/erc_topology_audit.py" --net outputs/V1_NET.net` |
| **Phase 4** | [Create and save a new outline only](./03-pcb-dfm-and-fab.md) with explicit `copper_layers` | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/create_pcb_outline.js" --config-var __BOARD_SPEC__ --config-file outline.json` |
| **Phase 4** | Plan collision-free PCB placement + SVG preview | `python "$S/eda_skill.py" pcb-place --spec design_spec.json --plans sch_plans/*_plan.json --out pcb_placement_plan.json --preview-svg pcb_plan.svg` |
| **Phase 4** | Preview placement with `dryRun: true` in the plan before applying | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/apply_pcb_placement.js" --config-var __PCB_PLACE__ --config-file pcb_placement_plan.json` |
| **Phase 4** | Verify connector orientation & silkscreen DFM | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/pcb_silk_and_orient.js"` |
| **Phase 4** | Pre-route LED/key matrix & place 3 fiducials | `... --script "$S/eda/pcb_preroute_matrix.js"` & `... --script "$S/eda/pcb_add_fiducials.js"` |
| **Phase 4** | Thermal vias, RF keepout & DFT test points | `... --script "$S/eda/pcb_thermal_and_keepout.js"` & `... --script "$S/eda/pcb_add_testpoints.js"` |
| **Phase 4** | Preview outer-layer routing on an existing 4L board | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/pcb_autoroute_clean.js" --config-var __ROUTE_CFG__ --config-json '{"mode":"native","targetLayers":4,"routeLayers":[1,2],"dryRun":true}'` |
| **Phase 4** | Pre-export PCB rules, SI/PI, PDN IR-drop | `python "$S/eda_skill.py" pcb-route --snapshot pcb_snapshot.json --spec design_spec.json` & `pcb-pdn audit --spec design_spec.json --snapshot pcb_snapshot.json` |
| **Phase 4** | Clean DRC, GND fence & revision silk banner | `... --script "$S/eda/pcb_clean_drc.js"`, `pcb_gnd_via_fence.js` & `pcb_stamp_banner.js` |
| **Phase 5** | **One-Shot PCB Sign-Off & Handover Pack** | `python "$S/eda_skill.py" pcb-signoff --spec design_spec.json --gerber V1_Gerber.zip --bom V1_BOM.csv --pnp V1_PnP.csv --snapshot pcb_snapshot.json --out-dir pcb_signoff/` |
| **Phase 5** | IPC-2221B spacing, via AR, Z-height & fab notes | `python "$S/eda_skill.py" pcb-fab via-check --drill-mm 0.3 --pad-mm 0.55` & `pcb-mech --placement pcb_placement_plan.json --max-top-z-mm 9` |
| **Phase 5** | JLCPCB V-Cut/Tab panelization & edge risk | `python "$S/eda_skill.py" pcb-panel --spec design_spec.json --placement pcb_placement_plan.json --preview-svg panel.svg` |
| **Phase 5** | Export CAD R12 DXF & 3D OpenSCAD enclosure | `python "$S/eda_skill.py" pcb-dxf --spec design_spec.json --placement pcb_placement_plan.json --out board_mech.dxf` & `enclosure --spec design_spec.json --placement pcb_placement_plan.json --out enclosure.scad` |
| **Phase 5** | Interactive iBOM & 3D PCB orbit visualizer | `python "$S/eda_skill.py" ibom --placement pcb_placement_plan.json --bom pre_eda_bom.csv --spec design_spec.json --out ibom.html` & `pcb-3d --placement pcb_placement_plan.json --spec design_spec.json --out pcb_3d_preview.html` |
| **Phase 5** | Pogo-pin production test jig & OpenSCAD cradle | `python "$S/eda_skill.py" jig-plan --spec design_spec.json --placement pcb_placement_plan.json --out-scad pogo_jig.scad --out-md POGO_JIG_SPEC.md` |
| **Phase 1** | TVS/ESD clamp margin & reverse-polarity solver | `python "$S/eda_skill.py" tvs-calc tvs --interface usb2 --vwork 5 --ic-abs-max 6.5 --vrwm 5.25 --vclamp 6.0 --cj-pf 2.5` & `tvs-calc rpp --vin 24 --iload-a 2.5 --with-gate-zener` |
| **Phase 1** | Crystal gain margin & PPTC/inrush audit | `python "$S/eda_skill.py" xtal-calc --freq-mhz 8 --esr-ohm 60 --cl-pf 12 --gm-ma-v 10 --protocol usb-fs` & `fuse-calc --vin 5 --iload-max-a 0.55 --ihold-20c-a 1.1 --tamb-c 55 --bulk-uf 10 --usb-vbus` |
| **Phase 1** | Power sequencing SVG & motor driver solver | `python "$S/eda_skill.py" seq-audit --spec design_spec.json --out-md POWER_SEQ_AUDIT.md --out-svg power_seq_timing.svg` & `motor-calc --vbus 12 --irms-a 1.2 --istall-a 2.0` |
| **Phase 1** | CAN-FD/RS-485 PHY & ADC/NTC settling calc | `python "$S/eda_skill.py" bus-phy rs485 --nodes 16 --vcc 5 --r-bias-ohm 560` & `adc-calc acq --bits 12 --rsource-ohm 10000 --tsamp-ns 800` |
| **Phase 1** | UART/SPI timing & LED/WS2812B power calc | `python "$S/eda_skill.py" serial-calc spi --sclk-mhz 20 --trace-mm 60 --tco-ns 12` & `led-calc rgb --count 24 --level-shifter` |
| **Phase 1** | HV creepage/clearance & multi-cell BMS calc | `python "$S/eda_skill.py" creepage --vrms 230 --insulation reinforced` & `bms-calc --chem li-ion --series 3 --parallel 2 --iload-peak-a 8` |
| **Phase 1** | Audio Class-D amp & stepper driver solver | `python "$S/eda_skill.py" audio-calc --vdd 5 --r-spk 4 --spk-max-w 3.5` & `stepper-calc --driver tmc2209 --vm 24 --irms-a 1.2` |
| **Phase 1** | Capacitive touch & display interface calc | `python "$S/eda_skill.py" touch-calc --pad-dia-mm 10 --overlay-mm 2` & `disp-calc --width 320 --height 240 --fps 20 --interface spi --bus-mhz 40` |
| **Phase 1** | Via ampacity & LDO vs Buck architecture calc | `python "$S/eda_skill.py" via-calc --drill-mm 0.3 --current-a 3.0` & `reg-calc --vin 12 --vout 3.3 --iout-a 0.5 --force-ldo` |
| **Phase 1** | Diff-pair impedance/skew & copper/fan cooling | `python "$S/eda_skill.py" diff-calc --width-mm 0.16 --gap-mm 0.15 --target-ohm 90` & `cool-calc airflow --power-w 45 --dt-air-c 15` |
| **Phase 1** | Power budget matrix & EMI Pi/CM filter calc | `python "$S/eda_skill.py" pwr-table --spec design_spec.json --out-md POWER_BUDGET_MATRIX.md` & `emi-calc pi --l-uh 4.7 --fsw-khz 500` |
| **Phase 1** | Off-grid solar MPPT & 1oz/2oz copper IR-drop | `python "$S/eda_skill.py" solar-calc --load-mw 120 --autonomy-days 5` & `cu-calc --vrail 5 --current-a 4 --length-mm 80 --width-mm 1.5` |
| **Phase 1** | RF 50Ω L-match & PWM-to-DAC RC filter calc | `python "$S/eda_skill.py" rf-match --freq-mhz 915 --r-load 25` & `pwm-dac --fpwm-khz 50 --bits 10 --r-ohm 10000 --c-uf 0.47 --order 2` |
| **Phase 1** | PCB stackup SVG & connector AWG derating | `python "$S/eda_skill.py" stackup --spec design_spec.json --out-svg pcb_stackup.svg` & `conn-calc --family jst-ph --total-pins 4 --current-a 1.5` |
| **Phase 1** | PCB MLCC flex strain & 32.768kHz RTC drift | `python "$S/eda_skill.py" mech-flex --span-mm 60 --thick-mm 1.6 --force-n 15` & `rtc-drift --temp-c 0 --max-sec-per-month 60` |
| **Phase 1** | SW-node RC snubber & PDN decoupling Z_target | `python "$S/eda_skill.py" snubber-calc --vbus 24 --fsw-khz 500` & `pdn-cap --vrail 3.3 --di-a 0.5 --caps-uf 10 1 0.1` |
| **Phase 1** | Optocoupler EOL CTR & SMT fiducial audit | `python "$S/eda_skill.py" opto-calc --vin 24 --r-in 4700 --ctr-min-pct 50` & `smt-fid --board-w 70 --board-h 50 --fids "5,5;65,5;5,45"` |
| **Phase 1** | Buck inductor hot I_sat & logic level-shifter | `python "$S/eda_skill.py" ind-sat --vin 12 --vout 3.3 --iout-a 2 --l-uh 4.7 --isat-a 4.5 --irms-a 3.5` & `lvl-shift mosfet --vlow 3.3 --vhigh 5` |
| **Phase 1** | Current-sense amp & via/PTH annular-ring audit | `python "$S/eda_skill.py" csa-calc --imax-a 5 --r-shunt-mohm 10 --gain 50` & `annular-calc --kind via --fhs-mm 0.30 --pad-mm 0.60` |
| **Phase 1** | USB-C PD 3.0 sink & JLCPCB silkscreen DFM | `python "$S/eda_skill.py" usb-pd --vpd 20 --ipd-a 3 --vcap-v 35 --tvs-vrwm 22` & `silk-dfm --line-mm 0.15 --height-mm 1.05` |
| **Phase 1** | Fine-pitch soldermask dam & MCU POR reset | `python "$S/eda_skill.py" sm-bridge --pitch-mm 0.50 --pad-w-mm 0.28 --mask-color green` & `rst-calc --r-kohm 10 --c-uf 1.0 --vth 2.93` |
| **Phase 1** | SMT stencil area ratio & relay coil driver | `python "$S/eda_skill.py" stencil-calc --pad-w-mm 0.28 --pad-l-mm 0.80 --stencil-mm 0.12` & `relay-calc --vcoil 5 --rcoil-ohm 70 --rbase-ohm 330` |
| **Phase 1** | Microstrip crosstalk & brown-out holdup cap | `python "$S/eda_skill.py" xtalk-calc --gap-mm 0.45 --height-mm 0.20 --parallel-mm 30` & `wdt-calc --vstart 12 --vmin 4.5 --c-uf 470 --t-save-ms 25` |
| **Phase 1** | Return-path EMI detour & buzzer driver audit | `python "$S/eda_skill.py" ret-path --tr-ns 2.0 --detour-mm 3.0` & `buzz-calc --kind magnetic --vdd 3.3 --rcoil-ohm 16 --driver transistor --flyback-diode` |
| **Phase 1** | Gold-finger edge DFM & supercap RTC backup | `python "$S/eda_skill.py" gold-finger --finish enig --thick-mm 1.6 --edge-setback-mm 0.50` & `scap-calc --cap-f 0.47 --target-hours 24` |
| **Phase 1** | Multiplexed LED matrix & castellated module | `python "$S/eda_skill.py" mux-led --rows 4 --cols 8 --r-seg-ohm 100` & `stamp-hole --pitch-mm 2.0 --hole-mm 0.80 --pad-w-mm 1.40` |
| **Phase 1** | BGA dog-bone fanout & PT100/PT1000 RTD calc | `python "$S/eda_skill.py" bga-esc --pitch-mm 0.80 --ball-pad-mm 0.40 --rows 12` & `rtd-calc --r0-ohm 100 --iexc-ma 1.0 --wires 4` |
| **Phase 1** | Crystal PPM trim & PCB milling slot DFM | `python "$S/eda_skill.py" xtal-tune --measured-ppm 45 --cl-pf 12 --c-pin-pf 15` & `slot-dfm --kind pth --width-mm 0.65 --length-mm 1.80` |
| **Phase 1** | Metric mounting-hole & ADC ENOB noise audit | `python "$S/eda_skill.py" mount-hole --screw M3 --drill-mm 3.2 --keepout-dia-mm 7.0 --edge-center-mm 4.0` & `adc-noise --bits 12 --vref-noise-uv 150` |
| **Phase 1** | ICT test-point DFM & Hall magnet flux calc | `python "$S/eda_skill.py" tp-dfm --mode ict --pad-mm 1.0 --pitch-mm 2.54` & `hall-calc --grade N52 --dia-mm 6 --thick-mm 3 --gap-mm 5` |
| **Phase 3** | Intra-module real-wire audit & auto-router | `python "$S/eda_skill.py" sch-wire audit --plans sch_plans/*_plan.json` & `sch-wire route --plan P1_raw.json --out P1_plan.json` |
| **Phase 5** | Offline Gerber layer viewer & SMT assembly map | `python "$S/eda_skill.py" gerber-view --gerber V1_Gerber.zip --out-html gerber_viewer.html` & `pcb-asm --pnp V1_PnP.csv --bom V1_BOM.csv --gerber V1_Gerber.zip --out-html assembly_map.html` |
| **Phase 4** | [Verify native routing](./23-jlceda-layout.md) | Confirm `projectId`, `pcbUuid`, `stack` and network scope before setting `dryRun` to `false`. Check `complete`, `ratlinesRemaining`, DRC and existing pours after routing. |
| **Phase 4** | Preview power/GND island stitching | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/pcb_stitch_islands.js" --config-var __STITCH_CFG__ --config-json '{"nets":["GND","5V"],"dryRun":true}'` |
| **Phase 4** | Pre-export PCB rules, SI/PI skew & rail width | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/audit_pcb_rules.js"` & `python "$S/eda_skill.py" pcb-route --snapshot pcb_snapshot.json --spec design_spec.json` |
| **Phase 4** | Audit copper pours and connectivity from a fresh snapshot | `python "$S/eda_skill.py" pcb-pour --snapshot pcb_snapshot.json --spec design_spec.json` |
| **Phase 4** | Capture PCB snapshot & bootstrap lock | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/snapshot_pcb.js" --save-value pcb_snapshot.json` & `python "$S/lock_manager.py" init --snapshot pcb_snapshot.json --spec design_spec.json --lock-components J1 --out design_lock.json` |
| **Phase 5** | Export Gerber, BOM, PnP and connectivity | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/export_fab_bundle.js" --config-var __FAB_CFG__ --config-json '{"prefix":"V1","includeOrderUrl":false,"includeConnectivity":true}' --save-value fab_bundle.json --unpack-to outputs/` |
| **Phase 5** | **13-Gate Fab Audit + SMT + Dashboard + BringUp** | `python "$S/run_gate.py" --mode fab --spec design_spec.json --lock design_lock.json --snapshot pcb_snapshot.json --net outputs/V1_NET.net --gerber outputs/V1_Gerber.zip --bom outputs/V1_BOM.csv --pnp outputs/V1_PickAndPlace.csv --images outputs/V1_*.png --emit-jlc-dir jlc_smt --write-report outputs/fab_report.md --write-html outputs/dashboard.html --write-bringup outputs/bringup.md` |
| **Phase 5** | Generate bring-up firmware & PlatformIO scaffold | `python "$S/eda_skill.py" fw-smoke --spec design_spec.json --out-py bringup_smoke.py --out-ino bringup_smoke.ino` & `fw-scaffold --spec design_spec.json --out-dir firmware/` |
| **Phase 5** | Generate lab bench bring-up & factory QC plan | `python "$S/eda_skill.py" testplan --spec design_spec.json --out-md BRINGUP_TEST_PLAN.md --out-csv bench_test_log.csv` |
| **Phase 5** | Check readings and open a new [offline worksheet](./15-bench.md) | `python "$S/eda_skill.py" bench-check --draft draft --record initial.json --out-html review.html` |
| **Phase 5** | Repeat only the agreed tests and compare the new readings | `python "$S/eda_skill.py" trial-retest --draft draft --baseline initial.json --record retest.json --only T06 T09 --out-dir comparison --json` |
| **Phase 5** | Check a batch of final records against a board roster | `python "$S/eda_skill.py" bench-check --draft draft --records selected --expected-serials B01 B02 --require-complete --out-html batch.html` |
| **Phase 5** | Connector pinout & wire-harness SVG/MD spec | `python "$S/eda_skill.py" harness --spec design_spec.json --plans sch_plans/*.json --out-md HARNESS_SPEC.md --out-svg harness_pinout.svg` |
| **Phase 5** | Build Hardware Portal & Pre-Tapeout Review UI | `python "$S/eda_skill.py" review-ui --spec design_spec.json --out design_review_checklist.html` & `portal --project-dir ./my_board --out ./my_board/hardware_portal.html` |
| **Phase 5** | Turnkey 5–500 pcs PCBA quote & project audit | `python "$S/eda_skill.py" quote --spec design_spec.json --bom pre_eda_bom.csv --out-svg pcba_cost_curve.svg` & `audit-project --project-dir ./my_board` |
| **Phase 5** | Sanitize JLCPCB BOM/CPL before SMT upload | `python "$S/eda_skill.py" jlc-prep --bom V1_BOM.csv --cpl V1_PnP.csv --out-dir jlc_ready/ [--fix-rotations]` |
| **Phase 5** | 4-Way Sch↔BOM↔PnP↔Netlist & Fab-Pack audit | `python "$S/eda_skill.py" cross-check --plans sch_plans/*_plan.json --bom pre_eda_bom.csv` & `fab-audit --dir outputs/ --layers 4` |
| **Phase 5** | [Rebuild and verify an assembly release](./12-release.md) | `python "$S/eda_skill.py" trial-release --name board --rev V1 --layers 4 --fab-bundle fab_bundle.json --out-dir trial-fab` |
| **Phase 5** | Recheck a received assembly ZIP offline | `python "$S/eda_skill.py" release verify --archive release.zip --recheck --json` |
| **ECO E2–E5** | **One-Shot Mode B ECO Plan & Verify** | `python "$S/eda_skill.py" eco-run plan --before-plan P1_v1.json --after-plan P1_v2.json --before-net V1.net --lock design_lock.json --out-dir eco_plan/` & `eco-run verify ...` |
| **ECO E2** | Blast-radius plan & lock-conflict check | `python "$S/eco_planner.py" plan --net before.net --lock design_lock.json --touch-components ... --add-nets ...` |
| **ECO E2** | Audited unlock override (if authorized) | `python "$S/lock_manager.py" override --lock design_lock.json --rev 1.1.0 --summary "..." --unlock-component J1 --refresh-from after_snap.json` |
| **ECO E3** | Compile blueprint diff into `sch_eco.json` | `python "$S/eda_skill.py" sch-diff --before P1_v1.json --after P1_v2.json --lock design_lock.json --out-eco sch_eco.json` |
| **ECO E3** | Surgical schematic replace/add/remove | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/apply_sch_eco.js" --config-var __SCH_ECO__ --config-file sch_eco.json` |
| **ECO E3** | Pre-import `Unique ID` guard | `python "$S/eco_planner.py" check-uids --before before_sch_manifest.json --after after_sch_manifest.json` |
| **ECO E4** | Find collision-free ECO placement slots | `python "$S/pcb_freezone_finder.py" --snapshot before_pcb_snapshot.json --layer Bottom --need-w 6 --need-h 6 --count 4 --near U1` |
| **ECO E4** | Lock unaffected PCB copper before sync | `python "$S/eda_invoke.py" run --session <SID> --script "$S/eda/apply_pcb_locks.js" --config-var __ECO_UNLOCK__ --config-file pcb_unlock.json` |
| **ECO E5** | **13-Gate ECO Regression + Auto Report** | `python "$S/run_gate.py" --mode eco --spec spec_v2.json --before-spec spec_v1.json --lock design_lock.json --snapshot after_snap.json --net after.net --before-net before.net --before-manifest before_m.json --after-manifest after_m.json --gerber V2_Gerber.zip --bom V2_BOM.csv --before-bom V1_BOM.csv --pnp V2_PnP.csv --write-report eco_report.md --write-html eco_dashboard.html` |
| **ECO E5** | Visual before/after PCB & Gerber copper diff | `python "$S/eda_skill.py" eco-diff --before-pnp V1_PnP.csv --after-pnp V2_PnP.csv --out-html eco_diff.html` & `gerber-diff --before V1_Gerber.zip --after V2_Gerber.zip --out-html gerber_diff.html` |
| **ECO E5** | BOM revision diff & multi-board order merge | `python "$S/eda_skill.py" bom-diff diff --before V1_BOM.csv --after V2_BOM.csv --out-md BOM_DIFF.md` & `bom-diff merge --boms A.csv B.csv --boards 10 --out merged.csv` |
| **Health** | Verify skill integrity & emit CI JUnit report | `python "$S/eda_skill.py" doctor --strict` & `python "$S/eda_skill.py" test-report --out-junit self_test_junit.xml --out-md SELF_TEST_REPORT.md` |
| **Smart Ops** | Bilingual tool finder, self-heal live run, swap & SPICE | `python "$S/eda_skill.py" find "LDO发烫"` & `live-run --stage all --spec design_spec.json --dry-run` & `auto-swap` & `spice-sim rc-sim` |
| **PCB candidates** | [Read active PCB in a copy](./23-jlceda-layout.md) | `python "$S/eda_skill.py" layout-compare capture --session <SID> --project-id <PROJECT_ID> --pcb-uuid <PCB_UUID> --out baseline.json` |
| **PCB candidates** | [Rank with a verified pin map](./22-ai-pcb.md) | `python "$S/eda_skill.py" layout-compare compare --baseline baseline.json --candidate B.json C.json --net source.net --policy policy.json --out-html compare.html --out-json compare.json` |
| **Reference planes** | [Capture paired evidence on a copy](./25-reference-planes.md) | `python "$S/eda_skill.py" plane-trial capture --project board/board.eprj3 --net approved.net --reference GND --out-dir paired` |
| **Reference planes** | Locate shared warnings and unresolved pairs | `python "$S/eda_skill.py" plane-trial scan --snapshot paired/baseline.json --gerber paired/baseline.zip --net approved.net --reference GND --out-html coverage.html` |
| **Reference planes** | Inspect one path with `check` or preview equal-length bends | `python "$S/eda_skill.py" plane-trial plan --snapshot paired/baseline.json --gerber paired/baseline.zip --net approved.net --policy plane.json --out-html bends.html` |
| **Reference planes** | Try the two best eligible bends on independent copies | `python "$S/eda_skill.py" plane-trial run --project board/board.eprj3 --net approved.net --policy plane.json --out-dir trial` |
| **Reference planes** | Replay against external inputs | `python "$S/eda_skill.py" plane-trial verify --dir trial --project board/board.eprj3 --net approved.net --policy plane.json` |
| **Series** | [Build a SeriesLab control](./28-series-trials.md) | `python "$S/eda_skill.py" series-trial demo --project blank/SeriesLab/SeriesLab.eprj3 --variant neck120 --out-dir built` |
| **Series** | Measure a path and cross-check an IPC export | `python "$S/eda_skill.py" series-trial path --pair U1.4/R2.1/R2.2/U2.2 --snapshot "$S/../examples/serieslab/near.json" --net "$S/../examples/serieslab/SeriesLab.net" --ipc "$S/../examples/serieslab/near.ipc" --out-html path.html` |
| **Series** | Locate stubs from an explicit main path | `python "$S/eda_skill.py" series-trial path --snapshot board.json --net approved.net --pair J1.2/U1.2 --max-stub-mm 2 --out-html branches.html` |
| **Series** | Require all paths on the same board | `python "$S/eda_skill.py" series-trial screen --snapshot a.json b.json --gerber a.zip b.zip --reference GND --net approved.net --requirements paths.json --out-html both.html` |
| **Series** | Screen authorised positions or a width-only edit | `python "$S/eda_skill.py" series-trial plan --snapshot before.json --gerber before.zip --net approved.net --policy limits.json --out-html screen.html` |
| **Series** | Trial copies and verify the chosen one | `python "$S/eda_skill.py" series-trial run --project board/board.eprj3 --net approved.net --policy limits.json --out-dir tested` then `python "$S/eda_skill.py" series-trial verify --dir tested --project board/board.eprj3 --net approved.net --policy limits.json` |
| **Bypass** | [Rebuild LoopLab from a closed, empty linked copy](./27-bypass-trials.md) | `python "$S/eda_skill.py" bypass-trial demo --project blank/LoopLab/LoopLab.eprj3 --out-dir built` |
| **Bypass** | Rebuild the larger lettering and verify the export | `python "$S/eda_skill.py" bypass-trial demo --project blank/LoopLab/LoopLab.eprj3 --out-dir printed --large-type` |
| **Bypass** | Inspect horizontal ink height, stroke, count and spacing | `python "$S/eda_skill.py" bypass-trial legend --gerber "$S/../examples/looplab/large-left.layers.zip" --min-text-gap-mm 0.2 --print-profile "$S/../examples/looplab/print-large.json" --out-html print.html` |
| **Gerber** | Compare two complete command streams from the same saved Pro 4.1.126 board | `python "$S/eda_skill.py" gerber-diff --jlceda-reexport --before first.zip --after second.zip --out-html repeat.html` |
| **Bypass** | List IC and capacitor pins on verified nets | `python "$S/eda_skill.py" bypass-trial list --snapshot before.json --net approved.net --rail V3V3 --reference GND` |
| **Bypass** | Check leads and preview translations | `python "$S/eda_skill.py" bypass-trial plan --snapshot before.json --gerber before.zip --net approved.net --policy limits.json --out-html plan.html` |
| **Bypass** | Try up to two sites in isolated copies | `python "$S/eda_skill.py" bypass-trial run --project board/board.eprj3 --net approved.net --policy limits.json --out-dir trial` |
| **Bypass** | Independently replay what survived | `python "$S/eda_skill.py" bypass-trial verify --dir trial --project board/board.eprj3 --net approved.net --policy limits.json` |
| **Save check** | Locate lost, added or resegmented traces by coordinate | `python "$S/eda_skill.py" layout-compare reopen --before before.json --after reopened.json --net approved.net` |
| **Legend** | Screen printed text against top mask and artwork | `python "$S/eda_skill.py" bypass-trial legend --gerber board.zip --min-text-gap-mm 0.2` |
| **Differential pairs** | [Capture and list declared P/N pins](./26-pair-trials.md) | `python "$S/eda_skill.py" pair-trial capture --project board/board.eprj3 --net approved.net --reference GND --out-dir captured` |
| **Differential pairs** | Check local mismatch, pair gap, neighbours and GND | `python "$S/eda_skill.py" pair-trial check --snapshot captured/baseline.json --gerber captured/baseline.zip --net approved.net --policy pair.json --out-html before.html` |
| **Differential pairs** | Compare one or more exports without editing | `python "$S/eda_skill.py" pair-trial compare --snapshot first.json --gerber first.zip --candidate second.json second.zip --net approved.net --policy pair.json --out-html compare.html` |
| **Differential pairs** | Preview both traces on the same board | `python "$S/eda_skill.py" pair-trial plan --snapshot captured/baseline.json --gerber captured/baseline.zip --net approved.net --policy pair.json --out-html preview.html` |
| **Differential pairs** | Try two aligned fan-ins on independent copies | `python "$S/eda_skill.py" pair-trial run --project board/board.eprj3 --net approved.net --policy pair.json --out-dir trial` |
| **Differential pairs** | Replay and check all external inputs | `python "$S/eda_skill.py" pair-trial verify --dir trial --project board/board.eprj3 --net approved.net --policy pair.json` |
| **Trace trials** | [Screen detours and predict crossings](./24-trace-trials.md) | `python "$S/eda_skill.py" trace-trial scan --snapshot baseline.json --net source.net` |
| **Trace trials** | Measure a series chain, or use `plan` on a single pair | `python "$S/eda_skill.py" trace-trial measure --snapshot baseline.json --net source.net --pair U1.3/R3.1/R3.2/J1.3` |
| **Trace trials** | Try both bends in isolated copies | `python "$S/eda_skill.py" trace-trial run --project board/board.eprj3 --net source.net --pair U1.8/C3.1 --out-dir trial` |
| **Trace trials** | Replay the decision offline | `python "$S/eda_skill.py" trace-trial verify --dir trial --project board/board.eprj3 --net source.net` |
| **Trace trials** | Review one or more trials with DRC markers | `python "$S/eda_skill.py" trace-trial report --dir trial other-trial --out-html review.html` |
| **`.eprj3` Entry** | Inspect a file project or archive before workspace setup | `python "$S/eda_skill.py" eprj3 inspect --file board.eprj3 --json` & `python "$S/eda_skill.py" eprj3 bootstrap --file board.eprj3 --out-dir ./workdir` |
| **JLC Extension** | Pack native JLCEDA `.eext` workbench & suggestion bridge | `python "$S/eda_skill.py" jlc-bridge pack --out jlc_agent_workbench.eext` & `jlc-bridge serve --port 8766` & `jlc-bridge list --pending` |
