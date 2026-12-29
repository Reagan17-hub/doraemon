# Tool index · 脚本与模板索引

Search by command, filename, or subject. Use `python scripts/eda_skill.py list` for the installed registry and `python scripts/eda_skill.py COMMAND --help` for supported flags. Run JS bridges through `invoke run` with a verified desktop session. Check each bridge’s inputs and write effects before use.

## Project setup, reports and verification

| Command or asset | Purpose |
| --- | --- |
| [scripts/eda_skill.py](../scripts/eda_skill.py) | Unified single-entrypoint CLI dispatcher (`list`, `pipeline`, `concept`, `sch-gen`, `pcb-place`, `gate`, `eco-plan`, `header`, `release`, `test`) |
| [`pipeline` · concept_pipeline.py](../scripts/concept_pipeline.py) | One-shot Pre-EDA hardware compiler chaining Concept → Spec → Audits → Multi-Page Sch → Pre-BOM → Review Pack → PCB Plan → Firmware Headers |
| [`init` · init_project.py](../scripts/init_project.py) | Scaffolds standardized Mode A/B workspace (`evidence/`, `outputs/`, `jlc_smt/`, `eco/`, `design_spec.json`, `design_lock.json`) |
| [`trace-trial` · trace_trial.py](../scripts/trace_trial.py) | [Scan, measure, plan, try in local copies and replay](./24-trace-trials.md). Includes [screening](../scripts/layout_support/scan.py), [paths](../scripts/layout_support/paths.py), [shortcuts](../scripts/layout_support/shorten.py), [session checks](../scripts/layout_support/editor.py) and [native readback](../scripts/layout_support/native.py). Generate [checked case views](../scripts/layout_support/review.py) with the [trial report template](../resources/trace-trial.template.html). |
| [`return-via` · return_via.py](../scripts/return_via.py) | [ViaLab](./30-return-vias.md) checks [saved evidence](../scripts/layout_support/return_bundle.py), [two reference planes](../scripts/layout_support/return_artwork.py) and [signal transitions](../scripts/layout_support/return_paths.py). [Plan](../scripts/layout_support/return_plan.py) a GND via move, [draw or trial on a fresh copy](../scripts/layout_support/return_editor.py) and [render](../scripts/layout_support/return_review.py) an [offline view](../scripts/layout_support/return_review.html). |
| [`series-trial` · series_trial.py](../scripts/series_trial.py) | [SeriesLab](./28-series-trials.md) measures [ordered pad paths and stubs](../scripts/layout_support/series_topology.py), [width excursions](../scripts/layout_support/width_spans.py) and [IPC evidence](../scripts/layout_support/ipc_witness.py). [Screen simultaneous requirements](../scripts/layout_support/series_screen.py) on the same readback and [inspect each row](../resources/series-screen.template.html). Trial [series resistor positions](../scripts/layout_support/series_plan.py) or [one width edit](../scripts/layout_support/width_trial.py) and [review the result](../resources/series-trial.template.html). |
| [`bypass-trial` · bypass_trial.py](../scripts/bypass_trial.py) | [LoopLab](./27-bypass-trials.md) compares [two explicit leads](../scripts/layout_support/bypass_geometry.py), [approved offsets](../scripts/layout_support/bypass_plan.py) and [top text clearance](../scripts/layout_support/bypass_legend.py). [Build a control](../scripts/layout_support/looplab.py), [inspect missing copper](../scripts/layout_support/reopen.py) and [review a copy](../resources/bypass-trial.template.html). |
| [`pair-trial` · pair_trial.py](../scripts/pair_trial.py) | [Differential pair trials](./26-pair-trials.md). Measure [local mismatch and parallel coverage](../scripts/layout_support/pair_geometry.py), [screen both traces together](../scripts/layout_support/pair_plan.py) and [review the result](../resources/pair-trial.template.html). |
| [`plane-trial` · plane_trial.py](../scripts/plane_trial.py) | [Reference coverage and bend trials](./25-reference-planes.md). Read [Gerber](../scripts/layout_support/plane_gerber.py), [register evidence](../scripts/layout_support/plane_binding.py), [project paths](../scripts/layout_support/plane_geometry.py), [screen positions](../scripts/layout_support/plane_plan.py) and [render](../scripts/layout_support/plane_review.py) a [board overview](../resources/plane-scan.template.html) or [side-by-side case](../resources/plane-reference.template.html). |
| [`layout-compare` · layout_compare.py](../scripts/layout_compare.py) | [Compare real PCB proposals](./23-jlceda-layout.md) from the same board. Capture, filter, prioritize and inspect the [offline report](../resources/layout-comparison.template.html). |
| [`fit` · board_fit.py](../scripts/board_fit.py) | Compare board, hole and edge-port geometry, inspect DXF layers and export a printable offline workbench. Apply approved targets with `trial-draft --fit`. |
| [`lanqiao` · lanqiao.py](../scripts/lanqiao.py) | [Study embedded exam variants](./18-lanqiao.md), compare [techniques and examples](./21-lanqiao-techniques.md), check [CT117E wiring](./19-ct117e.md) and [STM32 behavior](./20-stm32-lab.md), verify local source files and replay a 17P sample trace. |
| [`concept` · concept_to_spec.py](../scripts/concept_to_spec.py) | Compiles a Chinese/English hardware concept or UTF-8 brief into a budgeted, pin-muxed `design_spec.json` |
| [`invoke` · eda_invoke.py](../scripts/eda_invoke.py) | Cross-platform `lceda-pro` CLI runner (`preflight`, `run`, `doc`), JS config injector, evidence logger & unpacker |
| [`gate` · run_gate.py](../scripts/run_gate.py) | Input-dependent verification runner (`fab` & `eco`), unpacker, Markdown/HTML/BringUp report, 0–100 score & remediation engine |
| [`score` · design_review_score.py](../scripts/design_review_score.py) | Transparent 0–100 5-pillar Hardware Readiness & Design-Margin Scorecard (`A+`..`F`) |
| [`remediate` · remediation_advisor.py](../scripts/remediation_advisor.py) | Deterministic failure/warning-to-action advisor mapping audit findings to concrete CLI/API fixes |
| [`dashboard` · render_dashboard.py](../scripts/render_dashboard.py) | Renders single-file interactive HTML5 review dashboard with Top/Bottom SVG PCB component placement map |
| [`portal` · project_portal.py](../scripts/project_portal.py) | Compiles a single-file zero-CDN Interactive Hardware Engineering Portal (`hardware_portal.html`) uniting specs, SVGs, BOM, firmware & reports |
| [`review-ui` · review_checklist_gen.py](../scripts/review_checklist_gen.py) | Offline design review with local progress, JSON and Markdown exports, and [record verification for a specific revision](./14-design-review.md) |

## Specifications and pin assignment

| Command or asset | Purpose |
| --- | --- |
| [`spec` · spec_budget_audit.py](../scripts/spec_budget_audit.py) | Power tree, LDO thermal `T_j`, crystal `C_L`, 5V-tolerance, area/density, and ECO key-metric delta verifier |
| [`compare` · spec_compare.py](../scripts/spec_compare.py) | Side-by-side hardware architecture & revision trade-off comparator (`SPEC_COMPARE.md`: area, power, Tj, 5–500pcs COGS, MTBF) |
| [`pinmux` · pinmux_audit.py](../scripts/pinmux_audit.py) | MCU pin-mux duplicate-pin conflict, 5V-tolerance, bus completeness & Markdown pinout generator |
| [`bus-audit` · bus_addr_audit.py](../scripts/bus_addr_audit.py) | Audits I2C 7-bit address collisions (32-chip DB with ADDR-strap remedies), SPI CS allocation & firmware `BUS_ADDRESS_MAP.md` |

## Schematic planning and review

| Command or asset | Purpose |
| --- | --- |
| [`sch-plan` · sch_layout_planner.py](../scripts/sch_layout_planner.py) | Generates non-overlapping A4/A3 multi-page schematic functional-block floorplans from `design_spec.json` |
| [`sch-gen` · sch_subcircuit_gen.py](../scripts/sch_subcircuit_gen.py) | Auto-compiles MCU core (`sideStubs`/`staircases`/`noConnects`) + 30 parametric sub-circuits (incl. CH340C, W25Q64, BSS138, OLED, DRV8833, MAX98357A, LMV358, TJA1051T, SD, RTC, SHT40, LAN8720A, EL357N, INA219, LoRa, Relay, EC11, CH224K PD) & `spec-to-plan` |
| [`sch-lint` · sch_plan_lint.py](../scripts/sch_plan_lint.py) | Offline schematic blueprint linter (10-grid, overlaps, flags, pin-short/NC/shorted-passive conflicts, readability score, `--parts-geom`) & SVG previewer |
| [`sch-multipg` · sch_multipg_audit.py](../scripts/sch_multipg_audit.py) | Multi-page schematic cross-sheet auditor (duplicate designators, split power rails, net typos, incomplete buses, Mermaid net index) |
| [`sch-hier` · sch_hierarchy_audit.py](../scripts/sch_hierarchy_audit.py) | Multi-page schematic sheet-port, cross-sheet bus completeness & visual `sch_hierarchy.svg` interconnect auditor |
| [scripts/sch_diff_pair_audit.py](../scripts/sch_diff_pair_audit.py) | Schematic differential-pair (`USB`/`CAN`/`RS485`/`LVDS`) completeness, passive-symmetry & accidental-short auditor |
| [`sch-pwr` · sch_power_integrity.py](../scripts/sch_power_integrity.py) | Pre-EDA schematic active-IC decoupling, over-voltage pull-up trap & same-net passive-short auditor (`SCH_POWER_INTEGRITY.md`) |
| [`sch-compat` · sch_pin_compat_audit.py](../scripts/sch_pin_compat_audit.py) | Pre-EDA schematic USB-C dual-CC independence, open-drain I2C pull-up presence & header GND return auditor (`SCH_COMPAT_AUDIT.md`) |
| [`sch-fanout` · sch_pin_fanout_audit.py](../scripts/sch_pin_fanout_audit.py) | Pre-EDA schematic single-pin dangling signal net, floating `NRST`/`BOOT0`/`SPI_CS` control-pin & high-fanout clock auditor (`SCH_FANOUT_AUDIT.md`) |
| [`sch-wire` · sch_module_wire_router.py](../scripts/sch_module_wire_router.py) | Intra-module real-wire connectivity auditor (`audit`, 100% physical wiring gate) & floating-stub-to-orthogonal-wire/bus auto-router (`route`) |
| [`sch-naming` · sch_net_naming_audit.py](../scripts/sch_net_naming_audit.py) | Pre-EDA schematic net-name ASCII validity, case-only collision (`I2C1_SDA` vs `i2c1_sda`) & ambiguous power-rail alias auditor (`SCH_NAMING_AUDIT.md`) |
| [`sch-viewer` · sch_interactive_viewer.py](../scripts/sch_interactive_viewer.py) | Zero-CDN interactive multi-page HTML5 schematic viewer (`sch_viewer.html`) with pan/zoom, live net/LCSC search highlight & pin inspector |
| [`sch-notes` · sch_notes_gen.py](../scripts/sch_notes_gen.py) | Automated schematic engineering callout notes (stackup, power rails, SI/impedance, DNP) & `titleBlock`/`notes` JSON injector |
| [`sch-bom` · sch_bom_extract.py](../scripts/sch_bom_extract.py) | Pre-EDA schematic BOM CSV extractor (`jlc_stock_check`-ready) & reference-designator hygiene/gap auditor |
| [`sch-diff` · sch_plan_diff.py](../scripts/sch_plan_diff.py) | Declarative schematic blueprint diff compiling `before/after` plans + lock check into `apply_sch_eco.js` JSON |
| [`sch-doc` · sch_doc_gen.py](../scripts/sch_doc_gen.py) | Generates schematic Power Tree Mermaid, Block Interconnect Mermaid, Signal Matrix & Peer-Review Checklist |
| [`sch-trace` · sch_net_tracer.py](../scripts/sch_net_tracer.py) | Multi-page schematic signal tracer (`trace`), BFS component-to-component path finder (`path`) & interactive zero-CDN `sch_explorer.html` (`explore`) |
| [`sch-erc` · sch_erc_matrix.py](../scripts/sch_erc_matrix.py) | Pin-direction ERC matrix (`OUTPUT`/`POWER_OUT` contention), mixed-voltage domain crossing & differential-pair symmetry auditor |
| [scripts/sch_netclass_gen.py](../scripts/sch_netclass_gen.py) | Classifies every schematic net into PCB routing Net Classes (`POWER_HIGH`, `DIFF_90R_USB`, `RF_50R`, `CLK_XTAL`, `ANALOG`, `I2C_OD`) with IPC-2221 widths |
| [`sch-netlist` · sch_netlist_gen.py](../scripts/sch_netlist_gen.py) | Compiles declarative `sch_plans/*.json` offline into standard Protel 2.0 (`.net`) & SPICE (`.cir`) netlists before launching `lceda-pro` |
| [`sch-renum` · sch_refdes_renumber.py](../scripts/sch_refdes_renumber.py) | Geographically renumbers multi-page schematic RefDes (Top-to-Bottom, Left-to-Right) preserving `--lock` ECO refs + `refdes_remap.json` |
| [`sch-variant` · sch_variant_gen.py](../scripts/sch_variant_gen.py) | Manages schematic DNP & part-swap assembly variants emitting `BOM_<variant>.csv`, `dnp_config_*.json` & `SCH_VARIANTS_MATRIX.md` |
| [`sch-parts` · sch_part_check.py](../scripts/sch_part_check.py) | Verifies schematic IC pin ranges & VIN/GND polarity against an 18-part Golden JLCPCB active-IC pinout KB (`SCH_PINOUT_AUDIT.md`) |
| [`sch-signoff` · sch_signoff_pack.py](../scripts/sch_signoff_pack.py) | One-shot 18-stage Schematic Sign-Off auditor & handover packager (`SCH_SIGNOFF_REPORT.md`, SVGs, interactive viewer, intra-module real-wire gate, hierarchy, naming, diff-pair, power-integrity, compat, fanout, notes, netlists, net classes, BOM, explorer) |

## Supply, fabrication packages and firmware

| Command or asset | Purpose |
| --- | --- |
| [`stock` · jlc_stock_check.py](../scripts/jlc_stock_check.py) | Concurrent real-time JLC SMT stock, `--search` alternative finder, Basic/Extended cost, and ECO BOM delta |
| [`bom-opt` · bom_optimizer.py](../scripts/bom_optimizer.py) | Multi-batch landed cost curve (1–100 pcs), extended feeder-fee savings & supply-chain substitute advisor |
| [`bom-risk` · bom_risk_audit.py](../scripts/bom_risk_audit.py) | Supply-chain stock-buffer, single-SKU cost dominance, BGA/LGA/0201 package-DFA & mixed THT surcharge auditor |
| [`bom-diff` · bom_diff.py](../scripts/bom_diff.py) | Revision BOM diff (`V1->V2` ECO SKU/substitution report) & multi-board procurement CSV consolidator with SMT attrition |
| [`cross-check` · bom_cross_audit.py](../scripts/bom_cross_audit.py) | 4-way Schematic ↔ BOM ↔ Pick-and-Place ↔ Netlist synchronization self-check gate catching missing designators, qty drift & LCSC conflicts (`CROSS_ARTIFACT_AUDIT.md`) |
| [`fab-audit` · fab_package_audit.py](../scripts/fab_package_audit.py) | Verify one 2L/4L/6L export, individual BOM/CPL records and any SHA-256 inventory in a delivery folder |
| [`jlc-prep` · jlc_order_prep.py](../scripts/jlc_order_prep.py) | JLCPCB SMT BOM/CPL preflight sanitizer (`Top`/`Bottom`, `[0,360)` rotations, `mm` units, BOM↔CPL cross-check & polarity checklist) |
| [`release` · release_pack.py](../scripts/release_pack.py) | Stage and verify a ZIP, rerun offline checks and compare actual parts and placements between releases |
| [`trial-release` · release_trial.py](../scripts/release_trial.py) | Rebuild one Gerber, BOM and placement set from copies and keep it only after recipient verification |
| [`release-notes` · hw_release_notes.py](../scripts/hw_release_notes.py) | Generates executive `HW_RELEASE_NOTES.md` & factory PCBA order cover letter with optional ECO BOM diff |
| [`header` · gen_board_header.py](../scripts/gen_board_header.py) | Generates synced firmware `board_pins.h` / `board_pins.py` and verifies schematic netlist alignment |
| [`fw-smoke` · bringup_fw_gen.py](../scripts/bringup_fw_gen.py) | Generates ready-to-flash MicroPython (`bringup_smoke.py`) & Arduino C++ (`bringup_smoke.ino`) board bring-up self-tests |
| [`fw-scaffold` · fw_scaffold_gen.py](../scripts/fw_scaffold_gen.py) | Audits MCU boot-strap/flash/PSRAM/input-only pin traps (`ESP32-S3`/`ESP32`/`STM32`) and generates ready-to-build `platformio.ini` |
| [`compliance` · compliance_audit.py](../scripts/compliance_audit.py) | Pre-checks RoHS 3 lead-free finish, FCC/CE RED modular RF, UN38.3/IEC-62133 LiPo safety & SELV/LVD voltage boundaries (`COMPLIANCE_PRECHECK.md`) |
| [`testplan` · bringup_testplan.py](../scripts/bringup_testplan.py) | Generates Day-1 lab bench cold-check, PSU current-limited power-on, I2C address & factory QC CSV (`BRINGUP_TEST_PLAN.md`, `bench_test_log.csv`) |
| [`bench-check` · bench_check.py](../scripts/bench_check.py) | Verify [measurements](../scripts/draft_support/bench_records.py) and [batch rosters](../scripts/draft_support/bench_batch.py) or open an [offline worksheet](../resources/bench_workbench.template.html). See [bench records](./15-bench.md) |
| [`trial-retest` · bench_trial.py](../scripts/bench_trial.py) | Compare initial readings and a retest on the same board, check the allowed scope and reopen the copy before keeping it |

## Power, interfaces, thermal and mechanical calculations

| Command or asset | Purpose |
| --- | --- |
| [`power-tree` · power_tree_audit.py](../scripts/power_tree_audit.py) | Hierarchical power-rail DAG auditor: cascaded current, LDO dropout, `T_j` thermal margin, `POWER_TREE_REPORT.md` & `power_tree.svg` |
| [`seq-audit` · power_seq_audit.py](../scripts/power_seq_audit.py) | Multi-rail power-on sequencing, IO-to-core back-powering latch-up & NRST hold-time auditor emitting `POWER_SEQ_AUDIT.md` & `power_seq_timing.svg` |
| [`motor-calc` · motor_driver_calc.py](../scripts/motor_driver_calc.py) | H-bridge motor/solenoid hot conduction + PWM thermal `T_j`, inductive flyback diode `V_rrm` & current-sense `R_shunt` SMD package solver |
| [`bus-phy` · can_rs485_calc.py](../scripts/can_rs485_calc.py) | ISO 11898-2 CAN-FD cable/stub/split-termination auditor & TIA/EIA-485 Unit-Load (`<= 32 UL`) + failsafe idle bias (`>= 200 mV`) solver |
| [`adc-calc` · adc_sensor_calc.py](../scripts/adc_sensor_calc.py) | SAR ADC sample-and-hold `< 0.5 LSB` RC settling solver (`acq`) & NTC thermistor Beta divider sensitivity auditor (`ntc`) |
| [`serial-calc` · uart_spi_timing_calc.py](../scripts/uart_spi_timing_calc.py) | UART BRG divider + clock ppm framing-error (`<= 2%`) & SPI MISO round-trip/isolator setup-margin timing auditor |
| [`led-calc` · led_driver_calc.py](../scripts/led_driver_calc.py) | LED series headroom + E24 resistor wattage solver (`string`) & WS2812B/SK6812 array current + 3.3V→5V DIN logic-threshold auditor (`rgb`) |
| [`creepage` · pcb_creepage_calc.py](../scripts/pcb_creepage_calc.py) | IPC-2221B Table 6-1 clearance & IEC 60664-1 creepage (PD1–PD3, CTI I–IIIb, Basic/Reinforced) + routed PCB air-slot auditor |
| [`bms-calc` · battery_bms_calc.py](../scripts/battery_bms_calc.py) | Multi-cell Li-Ion/LiFePO4 pack sizing (1S–6S), C-rate stress, passive balancing bleed resistor thermal & JEITA sub-zero/UN38.3 auditor |
| [`audio-calc` · audio_dac_amp_calc.py](../scripts/audio_dac_amp_calc.py) | Class-D/AB BTL/SE audio amplifier clean RMS power, speaker overload, supply brownout & 2nd-order Butterworth EMI LC filter solver |
| [scripts/stepper_driver_calc.py](../scripts/stepper_driver_calc.py) | TMC2209/A4988/DRV8825 stepper driver `V_ref` setpoint, microstep pulse rate, dual-coil thermal `T_j` & VM back-EMF cap solver |
| [`touch-calc` · touch_cap_calc.py](../scripts/touch_cap_calc.py) | Capacitive touch pad overlay dielectric (`acrylic`/`glass`/`abs`/`fr4`), finger coupling delta (`pF`) & parasitic SNR auditor |
| [`disp-calc` · display_if_calc.py](../scripts/display_if_calc.py) | Display interface (`i2c`/`spi`/`qspi`/`rgb565`) bandwidth, max FPS, framebuffer SRAM & series-LED backlight boost solver |
| [`via-calc` · pcb_via_current_calc.py](../scripts/pcb_via_current_calc.py) | IPC-2152 PTH via ampacity, minimum parallel via count (`1.25x` margin), barrel DC resistance & via inductance (`nH`) solver |
| [`reg-calc` · regulator_eff_calc.py](../scripts/regulator_eff_calc.py) | LDO vs Synchronous Buck efficiency, junction temperature `T_j`, dropout headroom & power-saved architecture selector |
| [`diff-calc` · pcb_trace_impedance_audit.py](../scripts/pcb_trace_impedance_audit.py) | Edge-coupled differential microstrip impedance (`90Ω`/`100Ω`/`120Ω` ±10%) & intra-pair length skew-to-UI (`% UI`) auditor |
| [`cool-calc` · heatsink_fan_calc.py](../scripts/heatsink_fan_calc.py) | PCB 1oz/2oz copper-pour heatsink area (`cm²`) solver (`copper`) & forced-air cooling fan CFM / m³/h airflow solver (`airflow`) |
| [`pwr-table` · power_budget_table.py](../scripts/power_budget_table.py) | Compiles `design_spec.json` into an executive `POWER_BUDGET_MATRIX.md` contrasting typical/peak rail mW, PPTC headroom & battery runtime |
| [`emi-calc` · emi_filter_calc.py](../scripts/emi_filter_calc.py) | Power-rail C-L-C Pi-filter cutoff, switching attenuation & Q-factor damping (`pi`) + common-mode choke insertion loss solver (`cm`) |
| [`solar-calc` · solar_mppt_calc.py](../scripts/solar_mppt_calc.py) | Off-grid IoT solar panel wattage, cold-temp MPPT `V_oc` safety & overcast autonomy battery capacity (`mAh`) solver |
| [`cu-calc` · pcb_copper_weight_calc.py](../scripts/pcb_copper_weight_calc.py) | Side-by-side 1oz vs 2oz PCB copper trace resistance (`mOhm`), IR-drop (`%` of rail) & ohmic heat loss comparator |
| [`rf-match` · rf_matching_calc.py](../scripts/rf_matching_calc.py) | RF 50Ω L-network impedance matching (`L_nH`, `C_pF`, `Q`, `-3dB` BW) & air/FR-4 quarter-wave (`λ/4`) stub solver |
| [`pwm-dac` · dac_pwm_filter_calc.py](../scripts/dac_pwm_filter_calc.py) | MCU PWM-to-Analog DAC 1st/2nd-order RC low-pass ripple (`mVpp` / `LSB`) & 1% step settling-time solver |
| [`stackup` · pcb_stackup_planner.py](../scripts/pcb_stackup_planner.py) | JLCPCB 2L/4L/6L stackup preset planner (`JLC04161H-7628`/`3313`), 50Ω/90Ω widths, `PCB_STACKUP_SPEC.md` & `pcb_stackup.svg` |
| [`conn-calc` · connector_derating_calc.py](../scripts/connector_derating_calc.py) | Connector multi-pin thermal derating (`JST-PH`/`XH`, `USB-C`, `KF301`, `XT30`/`XT60`) & wire-gauge AWG solver |
| [`mech-flex` · pcb_stiffness_calc.py](../scripts/pcb_stiffness_calc.py) | FR-4 PCB flex deflection, unsupported standoff span & MLCC ceramic flex-crack microstrain (`<= 500 uE`) auditor |
| [`rtc-drift` · crystal_rtc_drift_calc.py](../scripts/crystal_rtc_drift_calc.py) | 32.768 kHz tuning-fork crystal parabolic temperature drift (`-0.035 ppm/°C²`), `C_L` mismatch & sec/month RTC clock-error solver |
| [scripts/snubber_rc_calc.py](../scripts/snubber_rc_calc.py) | Buck SW-node & relay contact RC snubber (`f_ring`, `Z_0`, E24 `R_snub`, `C_snub`, resistor wattage & SMD package) solver |
| [`pdn-cap` · decoupling_pdn_calc.py](../scripts/decoupling_pdn_calc.py) | High-speed PDN `Z_target`, MLCC package ESL/SRF (`0402`–`1206`) parallel impedance & >100x anti-resonance gap auditor |
| [`opto-calc` · opto_isolator_calc.py](../scripts/opto_isolator_calc.py) | Industrial optocoupler 50% EOL CTR aging derating, LED current/resistor wattage & collector saturation overdrive solver |
| [`smt-fid` · pcb_fiducial_panel_audit.py](../scripts/pcb_fiducial_panel_audit.py) | JLCPCB/SMT optical fiducial count, non-collinear triangle area, pad/mask geometry & `>= 3.8 mm` conveyor-rail clearance auditor |
| [`ind-sat` · buck_inductor_sat_audit.py](../scripts/buck_inductor_sat_audit.py) | Buck/Boost power inductor hot-ambient ferrite saturation derating (`I_peak` vs `I_sat_hot`), ripple ratio & hot DCR loss auditor |
| [`lvl-shift` · level_shifter_calc.py](../scripts/level_shifter_calc.py) | Bidirectional MOSFET (`BSS138`) `V_gs(th)`/rise-time/sink-current & unidirectional divider `V_ih`/ESD-clamp/RC-bandwidth auditor |
| [`csa-calc` · current_sense_amp_calc.py](../scripts/current_sense_amp_calc.py) | Current-sense amplifier (`INA180`/`INA240`/`INA219`) common-mode voltage, ADC clipping, shunt derating & low-current `V_os` error auditor |
| [scripts/pcb_teardrop_annular_audit.py](../scripts/pcb_teardrop_annular_audit.py) | PCB via/PTH copper annular ring (`AR`), plating aspect ratio (`<= 10:1`), inner-plane antipad clearance & teardrop auditor |
| [`usb-pd` · usb_pd_sink_calc.py](../scripts/usb_pd_sink_calc.py) | USB-C PD 3.0 sink PDO wattage, `> 3A` E-Marker cable guard, VBUS MLCC derating, `<= 10 uF` inrush & TVS standoff auditor |
| [`silk-dfm` · pcb_silkscreen_dfm_audit.py](../scripts/pcb_silkscreen_dfm_audit.py) | JLCPCB silkscreen stroke width (`>= 0.15 mm`), text height (`>= 1.0 mm`), stroke ratio & pad-clipping clearance DFM auditor |
| [`sm-bridge` · pcb_solder_mask_bridge_audit.py](../scripts/pcb_solder_mask_bridge_audit.py) | Fine-pitch QFN/LQFP/USB-C soldermask dam (bridge) width by mask color (`green`/`black`/`white`) & copper-gap DFM auditor |
| [`rst-calc` · reset_supervisor_calc.py](../scripts/reset_supervisor_calc.py) | MCU power-on reset (POR) RC hold time, rail-ramp margin & external voltage supervisor threshold `V_th` window auditor |
| [scripts/pcb_stencil_aperture_calc.py](../scripts/pcb_stencil_aperture_calc.py) | IPC-7525 SMT solder stencil aperture Area Ratio (`>= 0.66`), Aspect Ratio (`>= 1.5`) & fine-pitch paste-release auditor |
| [`relay-calc` · relay_coil_driver_calc.py](../scripts/relay_coil_driver_calc.py) | Relay/solenoid coil driver (`bjt` forced-beta / `mosfet`), flyback diode `V_rrm`/`I_f` & resistive/inductive contact derating auditor |
| [`xtalk-calc` · pcb_trace_crosstalk_calc.py](../scripts/pcb_trace_crosstalk_calc.py) | Microstrip parallel-trace near-end crosstalk (`NEXT %`), `3W/5W` spacing, `S/H` plane height & saturation-length auditor |
| [`wdt-calc` · watchdog_brownout_calc.py](../scripts/watchdog_brownout_calc.py) | Power-loss holdup capacitor (`C_hold`) derating & emergency Flash/EEPROM/SD write-time survival (`buck`/`ldo`) auditor |
| [`ret-path` · pcb_return_path_audit.py](../scripts/pcb_return_path_audit.py) | High-speed signal return-path split-plane detour, stitching-via loop inductance (`nH`) & `λ/20` EMI slot-antenna auditor |
| [`buzz-calc` · buzzer_piezo_calc.py](../scripts/buzzer_piezo_calc.py) | Piezo & magnetic buzzer driver (bleed resistor, GPIO current guard, flyback diode) & inverse-square SPL distance auditor |
| [`gold-finger` · pcb_gold_finger_audit.py](../scripts/pcb_gold_finger_audit.py) | Card-edge gold-finger bevel setback (`>= 0.40 mm`), slot thickness tolerance & surface finish (`ENIG`/`hard-gold`) DFM auditor |
| [`scap-calc` · supercap_backup_calc.py](../scripts/supercap_backup_calc.py) | RTC/SRAM supercapacitor backup runtime (with leakage self-discharge), voltage derating & charge-limiter resistor auditor |
| [`mux-led` · led_matrix_mux_calc.py](../scripts/led_matrix_mux_calc.py) | Time-multiplexed R×C LED matrix / 7-segment peak/average current, all-ON row-driver sink & flicker-free refresh auditor |
| [`stamp-hole` · pcb_castellated_hole_audit.py](../scripts/pcb_castellated_hole_audit.py) | Castellated module (stamp-hole) half-hole drill (`>= 0.60 mm`), annular ring (`>= 0.25 mm`) & pad-gap DFM auditor |
| [`bga-esc` · pcb_bga_escape_audit.py](../scripts/pcb_bga_escape_audit.py) | BGA dog-bone via clearance, Via-in-Pad (POFV) requirement, pad-channel capacity & minimum escape signal-layer auditor |
| [`rtd-calc` · thermocouple_rtd_calc.py](../scripts/thermocouple_rtd_calc.py) | PT100/PT1000 RTD Callendar-Van Dusen resistance, excitation self-heating (`dT_self`), 2/3/4-wire lead error & `R_ref` ADC auditor |
| [`xtal-tune` · crystal_load_cap_tuning.py](../scripts/crystal_load_cap_tuning.py) | Crystal measured-PPM frequency-offset pullability (`TS ppm/pF`) & E12 `C1`/`C2` load-capacitor trim solver |
| [`slot-dfm` · pcb_slot_milling_audit.py](../scripts/pcb_slot_milling_audit.py) | PCB plated/non-plated milling slot width (`>= 0.50`/`0.80 mm`), CNC router internal corner radius & copper clearance DFM auditor |
| [`mount-hole` · pcb_mounting_hole_audit.py](../scripts/pcb_mounting_hole_audit.py) | Metric `M2`/`M2.5`/`M3`/`M4` PCB mounting-hole ISO drill fit, screw-head/standoff keepout & FR-4 edge-web strength auditor |
| [`adc-noise` · adc_vref_noise_calc.py](../scripts/adc_vref_noise_calc.py) | ADC effective bits (`ENOB`), `LSB` size, `VREF`/front-end RMS noise floor & Nyquist anti-aliasing filter (`f_c < f_s/2`) auditor |
| [`tp-dfm` · pcb_testpoint_density_audit.py](../scripts/pcb_testpoint_density_audit.py) | ICT / flying-probe test-point pad diameter, center pitch, tall-component shadow keepout & board-edge clamp DFM auditor |
| [`hall-calc` · hall_sensor_magnet_calc.py](../scripts/hall_sensor_magnet_calc.py) | Hall-effect switch cylindrical NdFeB (`N35`–`N52`) axial flux `B(z)`, high-temp demagnetization & `>= 1.5x B_op` trigger auditor |
| [`emc-audit` · emc_esd_audit.py](../scripts/emc_esd_audit.py) | External-port ESD/TVS, flyback & EMI return-path auditor (`EMC_ESD_AUDIT.md`) + IPC-2221B/IEC-60664 clearance/creepage calculator |
| [`tvs-calc` · esd_tvs_selector.py](../scripts/esd_tvs_selector.py) | TVS/ESD standoff, clamping-margin & interface capacitance (`C_j`) solver + Schottky vs P-MOSFET reverse-polarity protection (`rpp`) calculator |
| [`xtal-calc` · crystal_osc_audit.py](../scripts/crystal_osc_audit.py) | Quartz crystal ST AN2867 startup gain margin (`GM >= 5x`), drive level (`DL_max`), E12 `C1/C2` & protocol PPM error budget auditor |
| [`fuse-calc` · fuse_inrush_calc.py](../scripts/fuse_inrush_calc.py) | PPTC polyfuse elevated-ambient thermal derating (`I_hold(T)`) & USB-IF `<= 10 uF` / hot-plug bulk-cap inrush solver |
| [`harness` · harness_gen.py](../scripts/harness_gen.py) | Extracts external connectors (`J*`, headers, LiPo JST-PH), maps standard wire colors & polarity warnings into `HARNESS_SPEC.md` & `harness_pinout.svg` |
| [`reliability` · reliability_audit.py](../scripts/reliability_audit.py) | Audits capacitor voltage derating (IPC-9592), regulator `T_j` stress & Telcordia SR-332 parts-count FIT/MTBF into `RELIABILITY_REPORT.md` |
| [`quote` · pcba_quote_est.py](../scripts/pcba_quote_est.py) | Estimates turnkey JLCPCB-style PCB + SMT + BOM + Courier batch pricing (5–500 pcs) with `PCBA_QUOTE_ESTIMATE.md` & `pcba_cost_curve.svg` |
| [`audit-project` · project_audit.py](../scripts/project_audit.py) | Unified pre-fab completeness & 5-gate live engineering sign-off auditor generating 0–100 Grade (`A+`–`F`) `PROJECT_AUDIT_CERTIFICATE.md` |

## Netlists, layout and Gerbers

| Command or asset | Purpose |
| --- | --- |
| [`netlist` · netlist_audit.py](../scripts/netlist_audit.py) | Protel 2.0 netlist auditor (0 single-pin nets, bus checks) and before/after ECO netlist diff guard |
| [`erc` · erc_topology_audit.py](../scripts/erc_topology_audit.py) | Real netlist circuit-topology ERC (shorted passives, decoupling, I2C/CS/BOOT pullups, XTAL, USB-C CC, split rails, typos, MOSFET gate, USB ESD) |
| [`layout` · pcb_layout_audit.py](../scripts/pcb_layout_audit.py) | Physical PCB layout & DFA audit (decoupling/XTAL proximity, MLCC edge clearance, courtyard, dual-side IC) |
| [`pcb-place` · pcb_place_planner.py](../scripts/pcb_place_planner.py) | Collision-free PCB placement solver (edge connectors, mounting keepouts, MCU/XTAL/decoupling clustering) & SVG previewer |
| [`pcb-route` · pcb_route_audit.py](../scripts/pcb_route_audit.py) | Routed copper SI/PI auditor (IPC-2221 power-rail width/vias, USB/RS485/CAN diff skew, crystal length/via cap, 4L plane purity) |
| [`pcb-pour` · pcb_pour_and_conn_audit.py](../scripts/pcb_pour_and_conn_audit.py) | PCB real copper connectivity (`0` ratlines), 2L/4L inset copper pour completeness, GND stitching vias & RF keepout purity auditor |
| [`pcb-pdn` · pcb_pdn_thermal.py](../scripts/pcb_pdn_thermal.py) | PDN DC IR-drop (`<=2%`), copper resistance, and thermal via-array `T_j` reduction calculator & snapshot auditor |
| [`pcb-panel` · pcb_panel_calc.py](../scripts/pcb_panel_calc.py) | JLCPCB V-Cut / Tab-Route panelization solver, area utilization, depaneling edge-hazard check & 2D SVG panel drawing |
| [`pcb-fab` · pcb_fab_rules.py](../scripts/pcb_fab_rules.py) | IPC-2221B voltage clearance, via annular-ring/aspect-ratio DFM checker & factory `FAB_SPEC_NOTES.md` generator |
| [`pcb-mech` · pcb_mech_check.py](../scripts/pcb_mech_check.py) | 3D PCB Z-height envelope & mechanical enclosure clearance auditor flagging tall components per face |
| [`pcb-dxf` · pcb_dxf_export.py](../scripts/pcb_dxf_export.py) | Exports CAD-ready AutoCAD R12 (`.DXF`) board outline, mounting holes & edge-connector cutouts for SolidWorks/Fusion 360 |
| [`enclosure` · enclosure_scad_gen.py](../scripts/enclosure_scad_gen.py) | Generates a 3D-printable two-piece parametric OpenSCAD enclosure (`enclosure.scad`) with standoffs, USB/edge port cutouts & display/buzzer openings |
| [`jig-plan` · test_fixture_gen.py](../scripts/test_fixture_gen.py) | Pogo-pin bed-of-nails production test fixture planner auditing `>= 2.54 mm` probe pitch & edge keepout and emitting `pogo_jig.scad` + `POGO_JIG_SPEC.md` |
| [`ibom` · ibom_gen.py](../scripts/ibom_gen.py) | Zero-CDN Interactive BOM & hand-soldering PCB workbench (`ibom.html`) with click-to-highlight footprints, mirror flip & `localStorage` progress |
| [`pcb-3d` · pcb_3d_preview.py](../scripts/pcb_3d_preview.py) | Zero-CDN pure-HTML5-Canvas interactive 3D extruded PCB visualizer (`pcb_3d_preview.html`) with orbit, zoom, view presets & JLCPCB soldermask themes |
| [`pcb-asm` · pcb_assembly_map.py](../scripts/pcb_assembly_map.py) | Interactive Top & Mirrored-Bottom SMT assembly drawing with Pin-1/Cathode polarity arrows & live part search |
| [`pcb-signoff` · pcb_signoff_pack.py](../scripts/pcb_signoff_pack.py) | One-shot PCB Manufacturing Sign-Off runner & handover packager (`jlc_smt/`, Gerber viewer, assembly map, DXF, fab notes, panel SVG) |
| [`gerber-view` · gerber_svg_preview.py](../scripts/gerber_svg_preview.py) | Zero-CDN offline RS-274X Gerber & Excellon Drill multi-layer interactive HTML5/SVG viewer |
| [`gerber-diff` · gerber_diff.py](../scripts/gerber_diff.py) | Before-vs-After Gerber ZIP copper, drill & `.GKO` outline visual diff comparator (gray/green/red HTML5 viewer) |
| [`freezone` · pcb_freezone_finder.py](../scripts/pcb_freezone_finder.py) | 2D occupancy-grid free-zone placement finder for ECO additions (supports `--near <anchor>` proximity sorting) |
| [`visual` · visual_png_audit.py](../scripts/visual_png_audit.py) | Pure-stdlib PNG render integrity checker rejecting all-black, blank, or low-res schematic/PCB PNGs |
| [`gerber` · gerber_dfm_audit.py](../scripts/gerber_dfm_audit.py) | Gerber layers, GKO dimensions, DRL min-drill, BOM LCSC, PnP overlaps & JLCPCB SMT BOM/CPL/polarity export |
| [`layers` · gerber_layer_audit.py](../scripts/gerber_layer_audit.py) | Deep RS-274X copper min-aperture width, 4L inner-plane `G36` solid pour, and `.GTP`/`.GBP` paste flash check |
| [`dft` · dft_bringup_audit.py](../scripts/dft_bringup_audit.py) | Design-for-Testability flashability/probeability auditor & tailored lab `bringup_checklist.md` generator |

## Constraints and ECO

| Command or asset | Purpose |
| --- | --- |
| [`lock-check` · lock_diff_guard.py](../scripts/lock_diff_guard.py) | Enforces `design_lock.json` invariants (outline, stackup, inner planes, locked coords, nets, budgets) |
| [`trial-netlist` · netlist_trial.py](../scripts/netlist_trial.py) | Try known missing Protel endpoints on a copy and inspect the before/after audits |
| [`trial-schematic` · schematic_trial.py](../scripts/schematic_trial.py) | Patch editable draft sheets using verified pin numbers and compare the regenerated netlist with the expected change |
| [`coverage` · draft_coverage.py](../scripts/draft_coverage.py) | Trace requirements to wired pins and check the draft files for mix-ups |
| [`trial-placement` · placement_trial.py](../scripts/placement_trial.py) | Trial same-side moves in a layout plan, check locks and inspect the before/after map |
| [`draft-check` · draft_inventory.py](../scripts/draft_inventory.py) | Verify the inventory, [diagnose lost pages and pins](../scripts/draft_support/schematic_recovery.py), or [rebuild and replay](../scripts/draft_support/draft_recheck.py) a received repair |
| [`handoff` · handoff.py](../scripts/handoff.py) | [Send or reopen a design handoff](./16-handoff.md). Rebuild [selected inputs](../scripts/draft_support/handoff_data.py), apply [review and bench checks](../scripts/draft_support/handoff_checks.py) and render an [offline report](../scripts/draft_support/handoff_report.py) from the [template](../resources/handoff.template.html) |
| [`trial-draft` · draft_trial.py](../scripts/draft_trial.py) | Restore recorded pins, pages and exports in a copy, replay permitted edits and verify the rebuilt draft. See [recovery and receipt checks](13-draft-repair.md) |
| [`trial-handoff` · handoff_trial.py](../scripts/handoff_trial.py) | Regenerate stale wiring, mechanical and firmware files in a copy, then reopen and verify them before keeping the copy |
| [`lock` · lock_manager.py](../scripts/lock_manager.py) | Bootstraps `design_lock.json` from `pcb_snapshot.json` (`init`) and logs audited ECO overrides (`override`) |
| [`eco-plan` · eco_planner.py](../scripts/eco_planner.py) | Computes ECO blast radius, flags lock conflicts, emits `__ECO_UNLOCK__`, and guards schematic `Unique ID`s |
| [`eco-run` · eco_pipeline.py](../scripts/eco_pipeline.py) | One-shot Mode B ECO orchestrator (`plan`: `sch_eco.json` + `pcb_unlock.json` + freezones; `verify`: full regression & sign-off report) |
| [`eco-diff` · eco_visual_diff.py](../scripts/eco_visual_diff.py) | Compares pre/post ECO PCB placements with displacement vector arrows in an interactive HTML5 SVG overlay |

## Core electronics calculators

| Command or asset | Purpose |
| --- | --- |
| [`calc` · pcb_calc.py](../scripts/pcb_calc.py) | Engineering calculator for IPC-2221 trace/via width, crystal `C1/C2`, feedback dividers, and LED resistors |
| [`batt-calc` · battery_power_calc.py](../scripts/battery_power_calc.py) | Portable IoT 1S LiPo duty-cycle runtime calculator (with LDO `I_q` trap check) & TP4056 `R_PROG`/thermal solver |
| [`analog` · analog_calc.py](../scripts/analog_calc.py) | Everyday embedded analog calculator (`rc-filter`, `adc-sense` divider, current `shunt` + INA gain, NXP `i2c-pullup`) |
| [`opamp` · opamp_filter_calc.py](../scripts/opamp_filter_calc.py) | Op-Amp E24 gain/GBWP (`non-inv`, `inv`) & Zener over-voltage clamp (`zener-clamp`) wattage/package solver |
| [`mosfet` · mosfet_calc.py](../scripts/mosfet_calc.py) | MOSFET hot conduction & PWM switching thermal loss, MCU GPIO peak gate-current & logic-level `V_gs` headroom solver |
| [`dcdc` · dcdc_calc.py](../scripts/dcdc_calc.py) | Switching Buck & Boost DC-DC power-stage solver (E6 inductor `L`, `I_peak`/`I_sat`, MLCC DC-bias derated `C_out`, Schottky sizing) |
| [`rf-calc` · rf_hs_calc.py](../scripts/rf_hs_calc.py) | RF antenna wavelength/keepout/EMI via pitch, high-speed trace timing/critical-length & Friis wireless link-budget calculator |
| [`thermal` · thermal_enclosure_calc.py](../scripts/thermal_enclosure_calc.py) | System-level enclosure steady-state temperature rise (`plastic`/`aluminum`, sealed/vented) & heatsink `R_th_sa` sizing solver |
| [`footprint` · footprint_calc.py](../scripts/footprint_calc.py) | IPC-7351B SMD land-pattern (`chip`/`soic`/`qfn`), courtyard & 65% QFN stencil window-pane calculator + CAD SVG |
| [`calc-ui` · calc_workbench.py](../scripts/calc_workbench.py) | Generates a zero-CDN 8-in-1 offline Interactive Hardware Engineering Calculator HTML workbench (`hw_calculators.html`) |
| [`imp` · impedance_calc.py](../scripts/impedance_calc.py) | JLCPCB 2L/4L controlled-impedance single-ended (50Ω RF) & differential (90Ω USB / 100Ω) microstrip calculator |

## Skill maintenance and desktop integration

| Command or asset | Purpose |
| --- | --- |
| [`test` · self_test.py](../scripts/self_test.py) | Zero-dependency skill regression harness (offline by default; `--online` adds live JLC SMT tests) |
| [`test-report` · self_test_report.py](../scripts/self_test_report.py) | Generates standard CI JUnit XML (`self_test_junit.xml`) & domain-categorized Markdown QA report (`SELF_TEST_REPORT.md`) from `self_test.py` |
| [`doctor` · skill_doctor.py](../scripts/skill_doctor.py) | Meta-integrity health auditor checking Python stdlib-only AST, CLI/doc sync, relative markdown links, UTF-8 subprocesses & privacy leaks |
| [`find` / `suite` · skill_router.py](../scripts/skill_router.py) | Find tools by Chinese or English symptoms, or run `suite` using the `power`, `sch` or `board` profile |
| [`live-run` · live_eda_orchestrator.py](../scripts/live_eda_orchestrator.py) | Self-healing end-to-end EasyEDA Pro (`lceda-pro`) live orchestrator chaining sch/PCB build, auto-wire, pour, stitch & DRC retry loops (`--dry-run` supported) |
| [`auto-swap` · bom_auto_swap.py](../scripts/bom_auto_swap.py) | Pin-compatible LCSC part swapper verifying package & pinout compatibility (KB or `--parts-geom`) before rewriting `sch_page_plan.json` |
| [`spice-sim` · spice_sim_runner.py](../scripts/spice_sim_runner.py) | SPICE `.cir` netlist verifier (`check-cir`) & `ngspice` + pure-Python analytical RC/analog step simulation bridge (`rc-sim`) |
| [`eprj3` · eprj3_inspector.py](../scripts/eprj3_inspector.py) | JLCEDA Pro file-project and ZIP archive inspector (`inspect`), direct workspace bootstrapper (`bootstrap`) & ECO revision diff (`diff`) |
| [`jlc-bridge` · jlc_workbench_bridge.py](../scripts/jlc_workbench_bridge.py) | Native JLCEDA Pro embedded extension workbench (`.eext`) packager (`pack`) & CORS real-time user modification suggestion bridge (`serve`/`list`/`resolve`) |

## Desktop bridge scripts for schematics

| Command or asset | Purpose |
| --- | --- |
| [scripts/eda/inspect_parts_geometry.js](../scripts/eda/inspect_parts_geometry.js) | Phase 2.3 pre-placement symbol pinout, footprint & 10-grid `odd5`/`even10` parity inspector |
| [scripts/eda/sch_geometry_lib.js](../scripts/eda/sch_geometry_lib.js) | Construction-time schematic helpers (`alignAnchor`, `buildSplitBus`, `buildHorizontalStaircase`) |
| [scripts/eda/build_sch_sheet.js](../scripts/eda/build_sch_sheet.js) | Declarative data-driven schematic page builder consuming a linted `sch_page_plan.json` |
| [scripts/eda/apply_sch_eco.js](../scripts/eda/apply_sch_eco.js) | Preview a specific page, check the prior LCSC ID, apply targeted changes and check saved identities |
| [scripts/eda/verify_sch_grid.js](../scripts/eda/verify_sch_grid.js) | Pre-DRC schematic 10-grid parity, LCSC C-number, and footprint binding verifier |
| [scripts/eda/audit_sch_aesthetics.js](../scripts/eda/audit_sch_aesthetics.js) | Live schematic readability auditor (stacked flags, symbol overlap, title-block intrusion, stub ratio) |
| [scripts/eda/sch_auto_annotate_and_clean.js](../scripts/eda/sch_auto_annotate_and_clean.js) | Live multi-page schematic hygiene, safe passive MPN-Name declutter, designator audit & instant `SCH_Drc` gate |
| [scripts/eda/sch_title_block.js](../scripts/eda/sch_title_block.js) | Multi-page EasyEDA Pro Title Block stamper (`Title`, `Revision`, `Author`, `Date`, `Sheet i / N`) across every schematic sheet |
| [scripts/eda/sch_netlabel_hygiene.js](../scripts/eda/sch_netlabel_hygiene.js) | Read-only live multi-page NetFlag 10-grid, Power/GND flag orientation & cross-sheet signal port auditor |
| [scripts/eda/sch_dnp_and_bom_attrs.js](../scripts/eda/sch_dnp_and_bom_attrs.js) | Safe EasyEDA Pro schematic DNP (`Add into BOM=No`) & variant `Value` attribute syncer via `updateAttribute` |
| [scripts/eda/sch_wire_audit.js](../scripts/eda/sch_wire_audit.js) | Read-only live multi-page schematic wire orthogonality, 10-grid endpoint & zero-length stub auditor |
| [scripts/eda/sch_intra_module_wire_audit.js](../scripts/eda/sch_intra_module_wire_audit.js) | Read-only live EasyEDA Pro BFS auditor verifying all same-block same-net pins are joined by continuous physical wires (not floating stubs) |
| [scripts/eda/sch_auto_wire_intra_module.js](../scripts/eda/sch_auto_wire_intra_module.js) | Live EasyEDA Pro auto-repairer adding unified T-junction-split orthogonal `WIRE` groups across any disconnected same-block pin islands |
| [scripts/eda/sch_bom_sync.js](../scripts/eda/sch_bom_sync.js) | Live multi-page EasyEDA Pro schematic LCSC/Footprint/RefDes completeness auditor & safe `updateAttribute` BOM syncer |
| [scripts/eda/sch_erc_fix_hints.js](../scripts/eda/sch_erc_fix_hints.js) | Live multi-page EasyEDA Pro schematic DRC/ERC categorizer returning deterministic fix hints for duplicates & off-grid parts |
| [scripts/eda/sch_net_highlight_map.js](../scripts/eda/sch_net_highlight_map.js) | Live multi-page EasyEDA Pro schematic `(sheet, net, x, y)` coordinate index & degenerate zero-length wire auditor |
| [scripts/eda/sch_export_pdf_and_bom.js](../scripts/eda/sch_export_pdf_and_bom.js) | One-shot EasyEDA Pro schematic vector PDF, BOM CSV & Protel 2.0 netlist base64 handover exporter |
| [scripts/eda/sch_mirror_and_orient_audit.js](../scripts/eda/sch_mirror_and_orient_audit.js) | Read-only live EasyEDA Pro schematic stacked-NetFlag & upside-down 180° IC orientation auditor |
| [scripts/eda/sch_erc_auto_fix.js](../scripts/eda/sch_erc_auto_fix.js) | Safe EasyEDA Pro live schematic 10-mil grid snapper, zero-length wire cleaner & before/after DRC verifier |
| [scripts/eda/export_sch_audit.js](../scripts/eda/export_sch_audit.js) | Use `eda_skill.py invoke run` for the schematic PNG renderer, `Unique ID` manifest, SCH DRC & netlist exporter |

## Desktop bridge scripts for PCB and projects

| Command or asset | Purpose |
| --- | --- |
| [scripts/eda/open_trial_pcb.js](../scripts/eda/open_trial_pcb.js) | Internal activation of the only linked board in an isolated trial copy |
| [scripts/layout_support/bypass_print.py](../scripts/layout_support/bypass_print.py) | On explicit request, measure connected horizontal text marks and stroke widths from Gerber and [inspect individual marks](../resources/bypass-print.template.html). |
| [scripts/layout_support/reexport.py](../scripts/layout_support/reexport.py) | `gerber-diff --jlceda-reexport` checks resolved commands from a saved two-layer Pro 4.1.126 board and retains both original ZIP digests. |
| [scripts/eda/route_bypass_trial.js](../scripts/eda/route_bypass_trial.js) | Internal to `bypass-trial run` and `series-trial run`. Verify both pin pairs, move the approved capacitor or resistor and reconnect only its two leads in a temporary copy. |
| [scripts/eda/retune_trace.js](../scripts/eda/retune_trace.js) | Internal to `series-trial run` in width-only mode. Check endpoints and line inventory before and after one bounded width change. |
| [scripts/eda/route_pair_trial.js](../scripts/eda/route_pair_trial.js) | Internal to `pair-trial run`. Check native pair polarity, preserve both endpoints and recheck after rebuilding copper. Use through the copy and reopen workflow. |
| [scripts/eda/shorten_trace.js](../scripts/eda/shorten_trace.js) | Internal scoped trace edit for `trace-trial run` and `plane-trial run`. Use the host command to enforce session ownership, readback and rejection |
| [scripts/eda/export_return_vias.js](../scripts/eda/export_return_vias.js) | Capture two saved GND fills, the manufacturing archive, IPC-D-356A, DRC groups and remaining ratlines from one PCB in a scoped session. |
| [scripts/eda/move_return_vias.js](../scripts/eda/move_return_vias.js) | Internal preview and controlled edit for [`return-via trial`](./30-return-vias.md). Use the host to enforce copy ownership, exact via IDs and reopen checks. |
| [scripts/eda/export_plane.js](../scripts/eda/export_plane.js) | Collect native copper fills and a scoped Gerber archive for `plane-trial capture` and `run`. Check the active PCB again after export |
| [scripts/eda/snapshot_pcb.js](../scripts/eda/snapshot_pcb.js) | Capture the active PCB via `invoke run` or use `layout-compare capture` for pad and rule evidence |
| [scripts/eda/create_pcb_outline.js](../scripts/eda/create_pcb_outline.js) | Declarative PCB board outline (`layerId = 11`), copper layer count & mounting-hole initializer from `design_spec.json` |
| [scripts/eda/pcb_set_rules.js](../scripts/eda/pcb_set_rules.js) | Declarative JLCPCB 2L/4L PCB DRC rule preset injector (`JLC_4L_STD` / `JLC_2L_STD`) before autorouting |
| [scripts/eda/apply_pcb_placement.js](../scripts/eda/apply_pcb_placement.js) | Lock-safe declarative PCB placement executor consuming `pcb_placement_plan.json` (`mm -> mil`, auto-lock mechanical parts) |
| [scripts/eda/pcb_silk_and_orient.js](../scripts/eda/pcb_silk_and_orient.js) | Edge-connector inward-pad orientation verifier (anti-reversed USB-C/JST) & JLCPCB silkscreen DFM checker/auto-fixer |
| [scripts/eda/pcb_autoroute_clean.js](../scripts/eda/pcb_autoroute_clean.js) | Native scoped routing with existing stack and copper preserved. The opt-in legacy rebuild can remove inner copper |
| [scripts/eda/pcb_preroute_matrix.js](../scripts/eda/pcb_preroute_matrix.js) | Deterministic R×C LED/keypad matrix pre-router (locked L1 rows + 12/24mil vias + locked L4 columns before `KEEP` autoroute) |
| [scripts/eda/pcb_route_critical_nets.js](../scripts/eda/pcb_route_critical_nets.js) | Deterministic pre-router for critical PCB copper traces (45°/orthogonal locked tracks + 12/24mil vias + differential-pair trombone length-tuning) |
| [scripts/eda/pcb_pour_planes.js](../scripts/eda/pcb_pour_planes.js) | Universal 2L/4L real solid copper pour builder (`Top`/`Bottom`/`In1`/`In2`) with RF antenna keepout pullback & `rebuildAllCopperRegions()` |
| [scripts/eda/pcb_add_fiducials.js](../scripts/eda/pcb_add_fiducials.js) | Collision-checked 3-point asymmetric SMT optical fiducial placer (`1.0mm` copper / `2.0mm` mask) per JLCPCB SMT guidelines |
| [scripts/eda/pcb_thermal_and_keepout.js](../scripts/eda/pcb_thermal_and_keepout.js) | Hot power-IC thermal via-array stitcher (`2×2`/`3×3` `GND` vias) & RF antenna keepout zone copper intrusion auditor |
| [scripts/eda/pcb_add_testpoints.js](../scripts/eda/pcb_add_testpoints.js) | Collision-free bottom-side DFT SMD test-point (`TP*`) auto-placer for power, `NRST`, `SWD`, and `I2C` probing |
| [scripts/eda/pcb_clean_drc.js](../scripts/eda/pcb_clean_drc.js) | Safe degenerate-track, duplicate-copper & `Slot Region` redundant-bridge DRC cleaner preserving locked copper |
| [scripts/eda/pcb_gnd_via_fence.js](../scripts/eda/pcb_gnd_via_fence.js) | Clearance-verified EMI perimeter `GND` via-fence stitcher (`pitch = 5mm`, skips obstacles & RF antenna keepouts) |
| [scripts/eda/pcb_stamp_banner.js](../scripts/eda/pcb_stamp_banner.js) | Collision-checked PCB silkscreen title/revision/date banner stamper (`>= 42/7 mil` JLCPCB printable) |
| [scripts/eda/apply_pcb_locks.js](../scripts/eda/apply_pcb_locks.js) | Ready-to-run `lceda-pro invoke` ECO protector locking unaffected PCB components, tracks, and vias |
| [scripts/eda/pcb_4layer_finalize.js](../scripts/eda/pcb_4layer_finalize.js) | Idempotent 4-layer restore, `In1`/`In2` inset copper pours, inner-track hygiene, and ratline/DRC audit |
| [scripts/eda/pcb_stitch_islands.js](../scripts/eda/pcb_stitch_islands.js) | Clearance-verified (`>= 23 mil` L1+L4) inner-plane stitching via placer for remaining power/GND islands |
| [scripts/eda/audit_pcb_rules.js](../scripts/eda/audit_pcb_rules.js) | Read-only pre-export PCB copper layer, min via/trace, ratline & categorized DRC auditor |
| [scripts/eda/pcb_pre_fab_checklist.js](../scripts/eda/pcb_pre_fab_checklist.js) | Read-only final pre-Gerber manufacturing gate (board outline, designator integrity, fiducials, silk DFM, pours, ratlines & DRC) |
| [scripts/eda/pcb_bom_pnp_sync.js](../scripts/eda/pcb_bom_pnp_sync.js) | Read-only live EasyEDA Pro PCB footprint outline-bounds & designator completeness auditor |
| [scripts/eda/pcb_net_length_report.js](../scripts/eda/pcb_net_length_report.js) | Read-only live EasyEDA Pro PCB per-net copper track length (`mm`) & via-count profiler |
| [scripts/eda/pcb_drc_summary.js](../scripts/eda/pcb_drc_summary.js) | Read-only live EasyEDA Pro PCB DRC rule-category aggregator & top-offender summary exporter |
| [scripts/eda/export_fab_bundle.js](../scripts/eda/export_fab_bundle.js) | Use `eda_skill.py invoke run` for Gerber/BOM/PnP, optional IPC and Protel 2.0 output, PCB render and DRC. Keep the order URL disabled unless requested. |
| [scripts/eda/eprj3_project_bootstrap.js](../scripts/eda/eprj3_project_bootstrap.js) | Live `lceda-pro invoke` opened `.eprj3` project metadata, schematic sheet list & PCB track/pour inventory reader |

## Additional references, examples and templates

| Command or asset | Purpose |
| --- | --- |
| [references/00-command-cheatsheet.md](./00-command-cheatsheet.md) | One-page phase-indexed CLI cheat sheet for Mode A, Mode B ECO, and skill self-test |
| [references/05-circuit-patterns.md](./05-circuit-patterns.md) | Proven sub-circuit checklists (USB-C, LDO/Buck, LiPo, MCU/XTAL, I2C/SPI) & historical JLC part candidates |
| [references/06-troubleshooting-and-recovery.md](./06-troubleshooting-and-recovery.md) | Symptom → Root Cause → Deterministic Fix runbook for `lceda-pro` v4.1.x & JLCPCB SMT pitfalls |
| [examples/prompt-badge-walkthrough.md](../examples/prompt-badge-walkthrough.md) | End-to-end worked example covering Mode A (4L 296-part Prompt Badge) and Mode B (V2→V2.1 buzzer ECO) |
| [examples/esp32-s3-epaper/design_spec.json](../examples/esp32-s3-epaper/design_spec.json) | End-to-end ESP32-S3 e-paper showcase (`design_spec.json`, `sch_plans/`, `sch_review_pack.md`, `pre_eda_bom.csv`, `pcb_placement_plan.json`, `board_pins.h`/`.py`, `hardware_portal.html`) |
| [examples/stm32-can-motor-ctrl/design_spec.json](../examples/stm32-can-motor-ctrl/design_spec.json) | End-to-end 2-page 46-part industrial STM32 + CAN-FD + DRV8833 motor-controller showcase (pre-EDA example, validate its exports independently) |
| [resources/design_spec.template.json](../resources/design_spec.template.json) | Structured product spec, power/LDO thermal budget, bus/crystal checks, cost & mechanical template |
| [resources/design_lock.template.json](../resources/design_lock.template.json) | Persistent constraint lock schema for safe incremental ECO |
| [resources/eco_report.template.md](../resources/eco_report.template.md) | Closed-loop ECO verification report template |
| [resources/sch_page_plan.template.json](../resources/sch_page_plan.template.json) | Declarative schematic page blueprint schema consumed by `sch_plan_lint.py` & `build_sch_sheet.js` |
