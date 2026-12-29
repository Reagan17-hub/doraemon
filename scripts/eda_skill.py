#!/usr/bin/env python3
"""
eda_skill.py - Unified single-entrypoint CLI dispatcher for the `eda-concept-to-fab` skill.

Provides short, memorable subcommands forwarding transparently to every specialized script
in `scripts/` without breaking direct invocation of any individual script.

Usage:
  python scripts/eda_skill.py list
  python scripts/eda_skill.py concept --concept "..." --out design_spec.json --markdown
  python scripts/eda_skill.py gate --mode fab ...
  python scripts/eda_skill.py header --spec design_spec.json --out-c board_pins.h
  python scripts/eda_skill.py test [--online]
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent

COMMANDS: dict[str, tuple[str, str]] = {
    "init":        ("init_project.py",        "Scaffold Mode A/B workspace & contract JSONs"),
    "lanqiao":     ("lanqiao.py", "蓝桥杯嵌入式真题、解题技巧与 CT117E · Find Lanqiao papers, learn techniques offline and replay 17P traces"),
    "pipeline":    ("concept_pipeline.py",    "One-shot Concept -> Spec, Sch Plans, Pre-BOM, PCB Plan & FW"),
    "concept":     ("concept_to_spec.py",     "Compile one-sentence CN/EN concept -> design_spec.json"),
    "calc":        ("pcb_calc.py",            "IPC-2221 trace/via, crystal, divider & LED calculator"),
    "batt-calc":   ("battery_power_calc.py",  "LiPo duty-cycle runtime & TP4056 safe R_PROG charger solver"),
    "analog":      ("analog_calc.py",         "RC filter, ADC divider, current shunt & I2C pull-up solver"),
    "opamp":       ("opamp_filter_calc.py",   "Op-Amp E24 gain/GBWP & Zener over-voltage clamp solver"),
    "mosfet":      ("mosfet_calc.py",         "MOSFET conduction/switching thermal loss & MCU gate-drive solver"),
    "imp":         ("impedance_calc.py",      "JLCPCB 2L/4L 50R RF & 90R USB differential impedance calc"),
    "spec":        ("spec_budget_audit.py",   "Power tree, LDO Tj, crystal CL & ECO metric delta"),
    "compare":     ("spec_compare.py",        "Side-by-side hardware architecture & revision trade-off matrix comparator"),
    "pinmux":      ("pinmux_audit.py",        "MCU pin-mux conflict, 5V-tolerance & bus audit"),
    "bus-audit":   ("bus_addr_audit.py",      "I2C 7-bit address-collision, SPI CS allocation & bus-map auditor"),
    "stock":       ("jlc_stock_check.py",     "Concurrent live JLC SMT stock, price & --search"),
    "bom-opt":     ("bom_optimizer.py",       "1-100 pcs cost curve, feeder-fee & substitute advisor"),
    "bom-risk":    ("bom_risk_audit.py",      "Supply-chain concentration, package-DFA & THT-cost auditor"),
    "jlc-prep":    ("jlc_order_prep.py",      "JLCPCB SMT BOM/CPL preflight sanitizer, rotation normalizer & polarity checklist"),
    "sch-plan":    ("sch_layout_planner.py",  "Generate non-overlapping A4/A3 schematic floorplans"),
    "sch-gen":     ("sch_subcircuit_gen.py",  "Auto-compile 30 sub-circuits, LED matrices & spec-to-plan"),
    "sch-lint":    ("sch_plan_lint.py",       "Offline schematic blueprint linter & SVG previewer"),
    "sch-multipg": ("sch_multipg_audit.py",   "Multi-page schematic cross-sheet consistency & typo auditor"),
    "sch-hier":    ("sch_hierarchy_audit.py", "Multi-page schematic hierarchy, sheet-port & cross-sheet bus SVG auditor"),
    "sch-diffpair":("sch_diff_pair_audit.py", "Schematic differential-pair completeness, symmetry & short auditor"),
    "sch-pwr":     ("sch_power_integrity.py", "Pre-EDA schematic IC decoupling, pull-up voltage & shorted-passive auditor"),
    "sch-compat":  ("sch_pin_compat_audit.py","Schematic interface pinout, USB-C dual-CC & I2C pull-up auditor"),
    "sch-fanout":  ("sch_pin_fanout_audit.py","Schematic net fanout, single-pin dangling & floating control-pin auditor"),
    "sch-wire":    ("sch_module_wire_router.py","Intra-module real-wire connectivity auditor & floating-stub-to-wire auto-router"),
    "sch-naming":  ("sch_net_naming_audit.py","Schematic net-naming ASCII, case-collision & power-alias auditor"),
    "sch-viewer":  ("sch_interactive_viewer.py","Zero-CDN interactive multi-page schematic pan/zoom & net cross-prober HTML"),
    "sch-notes":   ("sch_notes_gen.py",       "Automated schematic engineering notes, SI callouts & title-block injector"),
    "sch-erc":     ("sch_erc_matrix.py",      "Pin-direction ERC matrix, voltage-domain crossing & diff-pair symmetry auditor"),
    "sch-netclass":("sch_netclass_gen.py",    "Schematic-to-PCB Net-Class & routing constraint directive generator"),
    "sch-netlist": ("sch_netlist_gen.py",     "Compile declarative schematic plans -> Protel 2.0 (.net) & SPICE (.cir) netlists"),
    "sch-renum":   ("sch_refdes_renumber.py", "Geographical left-to-right/top-to-bottom schematic RefDes annotator + remap"),
    "sch-variant": ("sch_variant_gen.py",     "Schematic assembly variant & DNP (Do Not Populate) BOM / EasyEDA config manager"),
    "sch-parts":   ("sch_part_check.py",      "Golden JLCPCB IC pinout, VIN/GND polarity & pin-range schematic auditor"),
    "sch-signoff": ("sch_signoff_pack.py",    "One-shot 9-stage Schematic Sign-Off auditor & handover packager"),
    "sch-bom":     ("sch_bom_extract.py",     "Pre-EDA schematic BOM extractor & refdes hygiene auditor"),
    "sch-diff":    ("sch_plan_diff.py",       "Declarative schematic blueprint diff -> surgical ECO JSON"),
    "sch-doc":     ("sch_doc_gen.py",         "Schematic Power Tree, Block Mermaid & Peer-Review pack gen"),
    "sch-trace":   ("sch_net_tracer.py",      "Schematic signal tracer, BFS pin-to-pin path finder & interactive net explorer"),
    "invoke":      ("eda_invoke.py",          "Cross-platform lceda-pro CLI runner & unpacker"),
    "netlist":     ("netlist_audit.py",       "Protel 2.0 netlist auditor & ECO diff guard"),
    "erc":         ("erc_topology_audit.py",  "Real netlist circuit-topology ERC auditor"),
    "dft":         ("dft_bringup_audit.py",   "DFT flashability audit & bringup_checklist generator"),
    "visual":      ("visual_png_audit.py",    "Pure-stdlib PNG render integrity & blank detector"),
    "layout":      ("pcb_layout_audit.py",    "Physical decoupling/XTAL proximity & DFA auditor"),
    "pcb-place":   ("pcb_place_planner.py",   "Collision-free PCB placement planner & SVG floorplan preview"),
    "pcb-route":   ("pcb_route_audit.py",     "Routed copper SI/PI auditor (IPC-2221 rails, diff skew, XTAL)"),
    "pcb-pour":    ("pcb_pour_and_conn_audit.py","PCB real copper connectivity, 2L/4L pour completeness & stitching-via auditor"),
    "pcb-pdn":     ("pcb_pdn_thermal.py",     "PDN IR-drop, copper resistance & thermal via-array Tj solver"),
    "pcb-panel":   ("pcb_panel_calc.py",      "JLCPCB V-Cut/Tab-Route panelizer & depaneling edge-risk calc"),
    "pcb-fab":     ("pcb_fab_rules.py",       "IPC-2221B voltage spacing, via AR/aspect & FAB_SPEC_NOTES gen"),
    "pcb-mech":    ("pcb_mech_check.py",      "3D PCB Z-height envelope & enclosure clearance auditor"),
    "pcb-dxf":     ("pcb_dxf_export.py",      "Export CAD-ready AutoCAD R12 DXF board outline & cutouts"),
    "pcb-asm":     ("pcb_assembly_map.py",    "Top & Mirrored-Bottom SMT assembly & Pin-1 polarity map"),
    "pcb-signoff": ("pcb_signoff_pack.py",    "One-shot PCB Sign-Off auditor & factory handover packager"),
    "freezone":    ("pcb_freezone_finder.py", "2D occupancy-grid collision-free ECO slot finder"),
    "gerber":      ("gerber_dfm_audit.py",    "Gerber GKO/DRL, BOM/PnP DFM & JLCPCB SMT emitter"),
    "layers":      ("gerber_layer_audit.py",  "RS-274X copper min-width, inner pours & paste check"),
    "gerber-view": ("gerber_svg_preview.py",  "Zero-CDN offline RS-274X Gerber & Excellon HTML5/SVG viewer"),
    "gerber-diff": ("gerber_diff.py",         "Gerber 出图比较 · Visual diff or compare resolved JLCEDA re-export commands"),
    "lock":        ("lock_manager.py",        "Bootstrap design_lock.json & log audited overrides"),
    "lock-check":  ("lock_diff_guard.py",     "Verify PCB snapshot against design_lock.json"),
    "eco-plan":    ("eco_planner.py",         "ECO blast-radius planner & Unique ID guard"),
    "eco-run":     ("eco_pipeline.py",        "One-shot Mode B ECO plan & closed-loop verify orchestrator"),
    "eco-diff":    ("eco_visual_diff.py",     "Before/after PCB ECO SVG placement overlay comparator"),
    "gate":        ("run_gate.py",            "Run applicable checks, record skipped checks and bind manufacturing file hashes"),
    "cross-check": ("bom_cross_audit.py",     "4-way Schematic <-> BOM <-> PnP <-> Netlist designator & LCSC sync auditor"),
    "fab-audit":   ("fab_package_audit.py",   "Final factory release folder Gerber/BOM/CPL/SHA-256 pre-upload self-check"),
    "score":       ("design_review_score.py", "Compute 0-100 5-pillar Hardware Readiness Score"),
    "trial-netlist": ("netlist_trial.py", "Trial verified endpoint additions in a copy and re-audit"),
    "trial-schematic": ("schematic_trial.py", "Repair editable schematic sheets, recompile and verify endpoints"),
    "coverage":    ("draft_coverage.py", "Recheck functions, pins, netlist, BOM, geometry, wiring and firmware files"),
    "draft-check": ("draft_inventory.py", "Verify draft or trial files. Use --diagnose to locate lost schematic sheets and pins"),
    "fit":         ("board_fit.py", "Check board fit, mounting holes, connector position and DXF. Export a printable mechanical workbench"),
    "handoff":     ("handoff.py", "Prepare or reopen an offline design handoff with review, board roster and retest evidence"),
    "trial-draft": ("draft_trial.py", "Recover verified pages, pins and exports in a copy, replay edits and recheck the full draft"),
    "plane-trial": ("plane_trial.py", "地铜缺口与等长移线 · Check Gerber reference coverage and slide a bend in JLCEDA copies"),
    "pair-trial":  ("pair_trial.py", "差分对间距、沿途线长差与邻线并行长度 · Check pair gap, local skew and adjacent runs, trial on copies"),
    "bypass-trial": ("bypass_trial.py", "去耦电容平移与供电、回流双线复验 · Trial one bypass capacitor and both leads on copies"),
    "return-via": ("return_via.py", "四层板回流过孔、逐换层检查、地铜与试移复验 · Audit four-layer return vias and trial stitching via positions"),
    "series-trial": ("series_trial.py", "同板路径筛选、源端串阻试位、支线和局部线宽 · Screen PCB paths, trial series resistor placement and check stubs and width spans"),
    "trace-trial": ("trace_trial.py", "焊盘对走线测量与副本试修 · Measure paths and trial shorter 45-degree traces in local JLCEDA copies"),
    "layout-compare": ("layout_compare.py", "AI 画板、多版布局布线复验和重开丢线定位 · Compare layouts, critical nets and copper across save and reopen"),
    "trial-placement": ("placement_trial.py", "Repair placement conflicts in a copy and verify geometry and locks"),
    "trial-handoff": ("handoff_trial.py", "Rebuild stale wiring and firmware in a copy, recheck and keep only verified changes"),
    "trial-release": ("release_trial.py", "Rebuild and independently recheck an offline Gerber, BOM and CPL release ZIP"),
    "remediate":   ("remediation_advisor.py", "Deterministic failure/warning-to-action advisor"),
    "dashboard":   ("render_dashboard.py",    "Interactive HTML5 + SVG placement review dashboard"),
    "portal":      ("project_portal.py",      "Single-file zero-CDN Interactive Hardware Engineering Portal"),
    "review-ui":   ("review_checklist_gen.py", "Build an offline hardware review checklist or check a JSON record against the same design revision"),
    "power-tree":  ("power_tree_audit.py",    "Hierarchical power-rail DAG, cascaded current, dropout & thermal SVG auditor"),
    "seq-audit":   ("power_seq_audit.py",     "Multi-rail power sequencing, IO back-powering & NRST timing SVG auditor"),
    "motor-calc":  ("motor_driver_calc.py",   "H-bridge motor/solenoid thermal, flyback diode & shunt current-limit solver"),
    "bus-phy":     ("can_rs485_calc.py",      "CAN-FD & RS-485 termination, stub length, Unit-Load & failsafe bias auditor"),
    "adc-calc":    ("adc_sensor_calc.py",     "SAR ADC S&H <0.5 LSB acquisition settling & NTC thermistor divider solver"),
    "serial-calc": ("uart_spi_timing_calc.py","UART baud-rate error & SPI MISO round-trip setup timing budget auditor"),
    "led-calc":    ("led_driver_calc.py",     "LED string E24 limiter & WS2812B/RGB power + 3.3V->5V DIN threshold solver"),
    "creepage":    ("pcb_creepage_calc.py",   "IPC-2221B clearance & IEC 60664-1 high-voltage creepage/air-slot auditor"),
    "bms-calc":    ("battery_bms_calc.py",    "Multi-cell Li-Ion/LiFePO4 pack, balancing resistor thermal & UN38.3 auditor"),
    "audio-calc":  ("audio_dac_amp_calc.py",  "Class-D/AB audio amp RMS power, speaker headroom & EMI LC filter solver"),
    "stepper-calc":("stepper_driver_calc.py", "Stepper driver (TMC2209/A4988/DRV8825) Vref, step freq & thermal solver"),
    "touch-calc":  ("touch_cap_calc.py",      "Capacitive touch pad overlay dielectric, coupling delta & SNR auditor"),
    "disp-calc":   ("display_if_calc.py",     "Display SPI/QSPI/I2C/RGB bandwidth, max FPS, SRAM & backlight boost solver"),
    "via-calc":    ("pcb_via_current_calc.py","IPC-2152 via ampacity, parallel via count, DC drop & inductance solver"),
    "reg-calc":    ("regulator_eff_calc.py",  "LDO vs Synchronous Buck efficiency, thermal Tj & dropout architecture selector"),
    "diff-calc":   ("pcb_trace_impedance_audit.py", "Differential microstrip impedance (90/100/120R) & skew-to-UI phase auditor"),
    "cool-calc":   ("heatsink_fan_calc.py",   "PCB copper-pour thermal area (cm^2) & forced-air cooling fan CFM solver"),
    "pwr-table":   ("power_budget_table.py",  "Multi-mode power budget matrix, PPTC headroom & battery runtime report"),
    "emi-calc":    ("emi_filter_calc.py",     "Power Pi-filter damping/attenuation & common-mode choke EMI solver"),
    "solar-calc":  ("solar_mppt_calc.py",     "Off-grid IoT solar panel wattage, MPPT V_oc & overcast battery solver"),
    "cu-calc":     ("pcb_copper_weight_calc.py","1oz vs 2oz PCB copper trace IR-drop (%) & ohmic thermal loss comparator"),
    "rf-match":    ("rf_matching_calc.py",    "RF 50-Ohm L-network impedance matching (L/C/Q) & quarter-wave stub solver"),
    "pwm-dac":     ("dac_pwm_filter_calc.py", "MCU PWM-to-Analog DAC 1st/2nd-order RC ripple (<1 LSB) & settling solver"),
    "stackup":     ("pcb_stackup_planner.py", "JLCPCB 2L/4L/6L PCB stackup planner, impedance widths & cross-section SVG"),
    "conn-calc":   ("connector_derating_calc.py","Connector multi-pin thermal derating & wire-gauge AWG harness solver"),
    "mech-flex":   ("pcb_stiffness_calc.py",  "PCB flex deflection, standoff span & MLCC microstrain (<=500uE) auditor"),
    "rtc-drift":   ("crystal_rtc_drift_calc.py","32.768 kHz RTC parabolic temperature drift & sec/month clock-error solver"),
    "snubber-calc":("snubber_rc_calc.py",     "Switching-node & relay RC snubber damping, E24 R/C & wattage solver"),
    "pdn-cap":     ("decoupling_pdn_calc.py", "PDN target impedance (Z_target), MLCC SRF & anti-resonance gap auditor"),
    "opto-calc":   ("opto_isolator_calc.py",  "Optocoupler 50% EOL CTR aging derating & collector saturation overdrive solver"),
    "smt-fid":     ("pcb_fiducial_panel_audit.py","SMT optical fiducial geometry, non-collinear area & conveyor-rail clearance auditor"),
    "ind-sat":     ("buck_inductor_sat_audit.py","Buck/Boost power inductor hot saturation derating, ripple & DCR loss auditor"),
    "lvl-shift":   ("level_shifter_calc.py",  "MOSFET (BSS138) bidirectional & resistor-divider logic level-shifter timing auditor"),
    "csa-calc":    ("current_sense_amp_calc.py","Current-sense amp (INA180/240) shunt wattage, ADC clipping & Vos error auditor"),
    "annular-calc":("pcb_teardrop_annular_audit.py","PCB via/PTH annular ring, plating aspect ratio, antipad & teardrop auditor"),
    "usb-pd":      ("usb_pd_sink_calc.py",    "USB-C PD 3.0 sink PDO, 5A E-Marker guard, VBUS cap derating & TVS auditor"),
    "silk-dfm":    ("pcb_silkscreen_dfm_audit.py","JLCPCB silkscreen stroke width, text height, ratio & pad-clearance DFM auditor"),
    "sm-bridge":   ("pcb_solder_mask_bridge_audit.py","Fine-pitch QFN/LQFP/USB-C soldermask dam (bridge) & copper-gap DFM auditor"),
    "rst-calc":    ("reset_supervisor_calc.py","MCU power-on reset RC delay, rail-ramp margin & supervisor V_th auditor"),
    "stencil-calc":("pcb_stencil_aperture_calc.py","IPC-7525 SMT stencil aperture area ratio (>=0.66), aspect ratio & paste auditor"),
    "relay-calc":  ("relay_coil_driver_calc.py","Relay/solenoid coil driver (BJT beta/MOSFET), flyback diode & contact auditor"),
    "xtalk-calc":  ("pcb_trace_crosstalk_calc.py","Microstrip parallel-trace crosstalk (NEXT %), 3W rule & S/H auditor"),
    "wdt-calc":    ("watchdog_brownout_calc.py","Power-loss holdup capacitor (C_hold) & Flash/SD write-survival auditor"),
    "ret-path":    ("pcb_return_path_audit.py","High-speed signal return-path split-plane detour, loop nH & lambda/20 EMI auditor"),
    "buzz-calc":   ("buzzer_piezo_calc.py",   "Piezo & magnetic buzzer driver, bleed resistor, flyback & SPL distance auditor"),
    "gold-finger": ("pcb_gold_finger_audit.py","Card-edge gold-finger bevel setback, slot thickness & ENIG/Hard-Gold DFM auditor"),
    "scap-calc":   ("supercap_backup_calc.py","RTC/SRAM supercapacitor backup runtime, leakage & charge-limiter auditor"),
    "mux-led":     ("led_matrix_mux_calc.py", "Multiplexed R x C LED matrix peak/avg current, row driver & flicker auditor"),
    "stamp-hole":  ("pcb_castellated_hole_audit.py","Castellated module (stamp-hole) drill, annular ring & pad-gap DFM auditor"),
    "bga-esc":     ("pcb_bga_escape_audit.py","BGA dog-bone escape routing, POFV microvia need & signal-layer estimator"),
    "rtd-calc":    ("thermocouple_rtd_calc.py","PT100/PT1000 RTD self-heating, 2/3/4-wire lead error & R_ref ADC auditor"),
    "xtal-tune":   ("crystal_load_cap_tuning.py","Crystal measured-PPM pullability & C1/C2 E12 trim capacitor solver"),
    "slot-dfm":    ("pcb_slot_milling_audit.py","PCB plated/non-plated milling slot width, corner radius & copper clearance DFM"),
    "mount-hole":  ("pcb_mounting_hole_audit.py","Metric M2/M2.5/M3/M4 mounting-hole drill, screw-head keepout & edge-web auditor"),
    "adc-noise":   ("adc_vref_noise_calc.py", "ADC ENOB, LSB size, VREF ripple noise floor & Nyquist anti-aliasing auditor"),
    "tp-dfm":      ("pcb_testpoint_density_audit.py","ICT/flying-probe test-point pad, pitch, tall-part shadow & edge DFM auditor"),
    "hall-calc":   ("hall_sensor_magnet_calc.py","Hall-effect sensor cylindrical NdFeB axial flux B(z) & trigger margin auditor"),
    "emc-audit":   ("emc_esd_audit.py",       "EMC/ESD/TVS protection & IPC-2221B/IEC-60664 clearance/creepage auditor"),
    "tvs-calc":    ("esd_tvs_selector.py",    "TVS/ESD clamping margin, interface Cj ceiling & Schottky vs P-MOS RPP solver"),
    "xtal-calc":   ("crystal_osc_audit.py",   "Crystal oscillator ST AN2867 startup gain margin, drive level & PPM auditor"),
    "fuse-calc":   ("fuse_inrush_calc.py",    "PPTC polyfuse thermal derating & USB-IF/hot-plug bulk-cap inrush auditor"),
    "testplan":    ("bringup_testplan.py",    "Day-1 lab bench cold-check, power-on & factory QC test plan generator"),
    "bench-check": ("bench_check.py", "Check bench readings, I2C scans, units and board IDs. Create offline worksheets or batch reports"),
    "trial-retest": ("bench_trial.py", "Compare two bench JSON records on a copy and keep only verified improvements on the same board"),
    "dcdc":        ("dcdc_calc.py",           "Switching Buck & Boost DC-DC inductor, Isat & MLCC power-stage solver"),
    "ibom":        ("ibom_gen.py",            "Zero-CDN Interactive BOM & hand-soldering PCB workbench (Pre/Post-EDA)"),
    "pcb-3d":      ("pcb_3d_preview.py",      "Zero-CDN interactive HTML5-Canvas 3D extruded PCB visualizer with orbit & themes"),
    "enclosure":   ("enclosure_scad_gen.py",  "Parametric 3D-printable OpenSCAD (.scad) enclosure & port cutout generator"),
    "jig-plan":    ("test_fixture_gen.py",    "Pogo-pin bed-of-nails production test fixture pitch auditor & OpenSCAD cradle gen"),
    "harness":     ("harness_gen.py",         "External connector pinout, wire-color & polarity-hazard Markdown/SVG spec"),
    "reliability": ("reliability_audit.py",   "Component voltage/thermal derating & Telcordia FIT/MTBF reliability auditor"),
    "quote":       ("pcba_quote_est.py",      "Turnkey PCBA batch cost & unit landed COGS estimator (5-500 pcs + SVG)"),
    "rf-calc":     ("rf_hs_calc.py",          "RF antenna wavelength/keepout, HS timing/termination & Friis link-budget calc"),
    "thermal":     ("thermal_enclosure_calc.py", "Enclosure steady-state thermal rise & heatsink R_th_sa sizing solver"),
    "footprint":   ("footprint_calc.py",      "IPC-7351B SMD land-pattern, courtyard & QFN stencil window-pane + SVG calc"),
    "calc-ui":     ("calc_workbench.py",      "Zero-CDN single-file 8-in-1 Interactive Hardware EE Calculator workbench"),
    "bom-diff":    ("bom_diff.py",            "BOM revision diff (V1->V2 ECO) & multi-board procurement merger with attrition"),
    "release-notes": ("hw_release_notes.py",  "Hardware revision release notes & factory PCBA order cover letter generator"),
    "audit-project": ("project_audit.py",     "Unified pre-fab project completeness & 5-gate 0-100 maturity sign-off auditor"),
    "header":      ("gen_board_header.py",    "Generate firmware board_pins.h / board_pins.py"),
    "fw-smoke":    ("bringup_fw_gen.py",      "Generate MicroPython & Arduino bring-up smoke-test firmware"),
    "fw-scaffold": ("fw_scaffold_gen.py",     "MCU boot-strap/PSRAM pin guard & ready-to-build PlatformIO scaffolder"),
    "compliance":  ("compliance_audit.py",    "RoHS 3, FCC/CE RED modular RF, UN38.3 LiPo & SELV/LVD compliance pre-check"),
    "release":     ("release_pack.py",        "Pack, verify or compare factory ZIPs by part, placement and Gerber digest"),
    "doctor":      ("skill_doctor.py",        "Verify skill AST stdlib-only, CLI/doc sync, links, UTF-8 & privacy"),
    "find":        ("skill_router.py",        "Bilingual Chinese/English smart tool finder & scenario-level audit suite"),
    "suite":       ("skill_router.py",        "Run a power, schematic or board audit suite"),
    "live-run":    ("live_eda_orchestrator.py","Self-healing end-to-end EasyEDA Pro (lceda-pro) live orchestrator & dry-run planner"),
    "auto-swap":   ("bom_auto_swap.py",       "Pin-compatible LCSC part swapper for out-of-stock/obsolete BOM replacements"),
    "spice-sim":   ("spice_sim_runner.py",    "SPICE .cir verifier & ngspice + analytical RC/analog simulation bridge"),
    "eprj3":       ("eprj3_inspector.py",     "JLCEDA Pro .eprj3 index and archive inspector, workspace bootstrapper & revision diff"),
    "jlc-bridge":  ("jlc_workbench_bridge.py","Native JLCEDA Pro .eext embedded workbench packager & real-time suggestion bridge"),
    "test":        ("self_test.py",           "Run skill regression self-test suite"),
    "test-report": ("self_test_report.py",    "Generate CI JUnit XML & categorized Markdown QA report from self_test.py"),
}


def print_help() -> None:
    print("eda-concept-to-fab unified CLI (scripts/eda_skill.py)\n")
    print("Usage: python scripts/eda_skill.py <subcommand> [args...]\n")
    print("Subcommands:")
    print(f"  {'list':<12} Show all subcommands and backing scripts")
    for name, (script, desc) in COMMANDS.items():
        print(f"  {name:<12} {desc} ({script})")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help", "help", "list"):
        print_help()
        return 0

    sub = args[0]
    if sub not in COMMANDS:
        print(f"[FAIL] Unknown subcommand '{sub}'. Run `python scripts/eda_skill.py list` for options.", file=sys.stderr)
        return 2

    script_file = SCRIPTS_DIR / COMMANDS[sub][0]
    forwarded = args[1:]
    if sub == "suite" or (sub == "find" and (not forwarded or forwarded[0] not in ("suite", "find"))):
        forwarded = [sub, *forwarded]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run([sys.executable, str(script_file), *forwarded], env=env)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
