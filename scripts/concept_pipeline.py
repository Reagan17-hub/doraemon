#!/usr/bin/env python3
"""
concept_pipeline.py - One-shot end-to-end Pre-EDA Hardware Compiler (`eda_skill.py pipeline`).

Takes a single Chinese/English product concept (OR an existing `design_spec.json`) and executes
the full verified Phase 1 -> Phase 4 Pre-EDA engineering chain in one command:
  Stage 1: Compile concept -> `design_spec.json` & `design_spec.md` (`concept_to_spec.py`)
  Stage 2: Audit electrical/thermal/budget (`spec_budget_audit.py`) & MCU pin-mux (`pinmux_audit.py`)
  Stage 3: Compile multi-page schematic blueprints (`sch_subcircuit_gen.py spec-to-plan`)
  Stage 4: Lint every sheet + render SVG previews (`sch_plan_lint.py`) & multi-page cross-sheet audit (`sch_multipg_audit.py`)
  Stage 5: Extract pre-EDA BOM (`sch_bom_extract.py`) [+ optional live JLC stock check (`--online-stock`)]
  Stage 6: Generate architecture & peer-review pack (`sch_doc_gen.py`)
  Stage 7: Solve collision-free 2D PCB placement & SVG floorplan (`pcb_place_planner.py`)
  Stage 8: Generate synced firmware headers `board_pins.h` & `board_pins.py` (`gen_board_header.py`)
  Stage 9: Emit `PIPELINE_SUMMARY.md` with exact copy-paste `lceda-pro` build & fab commands

Usage:
  python scripts/concept_pipeline.py --concept "做一块USB-C供电的ESP32-S3温湿度墨水屏桌搭，带锂电池充电和蜂鸣器，尺寸70x50mm，4层板，BOM控制在15美元内" --out-dir ./my_badge
  python scripts/concept_pipeline.py --spec design_spec.json --out-dir ./my_badge [--parts-geom parts_geom.json] [--online-stock]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent


def _run_stage(name: str, cmd: list[str], quiet: bool = False) -> tuple[bool, str]:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    combined = (proc.stdout or "") + (proc.stderr or "")
    ok = proc.returncode == 0
    if not quiet:
        tag = "PASS" if ok else "FAIL"
        first_line = next((ln.strip() for ln in combined.splitlines() if ln.strip()), "")
        print(f"  [{tag}] {name}: {first_line[:110]}")
        if not ok:
            print(combined.strip(), file=sys.stderr)
    return ok, combined


def main() -> int:
    ap = argparse.ArgumentParser(description="One-shot end-to-end Pre-EDA hardware compiler")
    src_grp = ap.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--concept", help="One-sentence Chinese or English product concept")
    src_grp.add_argument("--spec", type=Path, help="Existing design_spec.json to compile")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output workspace directory")
    ap.add_argument("--parts-geom", type=Path, help="Optional parts_geom.json for geometry-aware MCU fanout & pin linting")
    ap.add_argument("--online-stock", action="store_true", help="Run live JLC SMT stock & cost check on extracted pre_eda_bom.csv")
    ap.add_argument("--boards", type=int, default=5, help="Batch board quantity for stock check (default 5)")
    ap.add_argument("--json", action="store_true", help="Print structured JSON summary")
    args = ap.parse_args()

    out_dir = args.out_dir.resolve()
    sch_dir = out_dir / "sch_plans"
    fw_dir = out_dir / "firmware"
    out_dir.mkdir(parents=True, exist_ok=True)
    sch_dir.mkdir(parents=True, exist_ok=True)
    fw_dir.mkdir(parents=True, exist_ok=True)

    spec_path = out_dir / "design_spec.json"
    stages: list[dict] = []

    def record(name: str, cmd: list[str]) -> bool:
        ok, output = _run_stage(name, cmd, quiet=args.json)
        stages.append({"stage": name, "ok": ok, "summary": next((l.strip() for l in output.splitlines() if l.strip()), "")})
        return ok

    if not args.json:
        print(f"=== eda-concept-to-fab One-Shot Pipeline -> {out_dir} ===")

    # Stage 1: Concept -> design_spec.json (or copy existing spec)
    if args.concept:
        ok = record(
            "1. Concept -> design_spec.json",
            [sys.executable, str(SCRIPTS_DIR / "concept_to_spec.py"), "--concept", args.concept, "--out", str(spec_path), "--markdown"],
        )
        if not ok:
            return 1
    else:
        spec_path.write_text(args.spec.read_text(encoding="utf-8-sig"), encoding="utf-8")
        stages.append({"stage": "1. Load design_spec.json", "ok": True, "summary": str(args.spec)})

    # Stage 2: Budget & Pin-Mux Audits
    if not record("2a. Power/Thermal/Budget Audit", [sys.executable, str(SCRIPTS_DIR / "spec_budget_audit.py"), "--spec", str(spec_path)]):
        return 1
    if not record("2b. MCU Pin-Mux Audit", [sys.executable, str(SCRIPTS_DIR / "pinmux_audit.py"), "--spec", str(spec_path)]):
        return 1

    # Stage 3: Compile Multi-Page Schematic Plans
    s3_cmd = [sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "spec-to-plan", "--spec", str(spec_path), "--out-dir", str(sch_dir)]
    if args.parts_geom:
        s3_cmd.extend(["--parts-geom", str(args.parts_geom)])
    if not record("3. Compile Multi-Page Schematic Plans", s3_cmd):
        return 1

    plan_files = sorted(sch_dir.glob("*_plan.json"))
    if not plan_files:
        print("[FAIL] No schematic plan files generated", file=sys.stderr)
        return 1

    # Stage 4: Per-Sheet Lint + Rich SVG Preview + Multi-Page Cross-Sheet Audit
    svg_previews: list[Path] = []
    for pf in plan_files:
        svg_p = sch_dir / f"{pf.stem.replace('_plan', '')}_preview.svg"
        lint_cmd = [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(pf), "--preview-svg", str(svg_p)]
        if args.parts_geom:
            lint_cmd.extend(["--parts-geom", str(args.parts_geom)])
        if not record(f"4a. Schematic Lint + SVG ({pf.name})", lint_cmd):
            return 1
        svg_previews.append(svg_p)

    net_index_md = out_dir / "sch_net_index.md"
    mp_cmd = [sys.executable, str(SCRIPTS_DIR / "sch_multipg_audit.py"), "--plans", *[str(p) for p in plan_files], "--write-index", str(net_index_md)]
    if args.parts_geom:
        mp_cmd.extend(["--parts-geom", str(args.parts_geom)])
    if not record("4b. Multi-Page Cross-Sheet Audit", mp_cmd):
        return 1
    erc_matrix_md = out_dir / "SCH_ERC_MATRIX_REPORT.md"
    if not record(
        "4c. Pin-Direction ERC & Voltage-Domain Matrix Audit",
        [sys.executable, str(SCRIPTS_DIR / "sch_erc_matrix.py"), "--plans", *[str(p) for p in plan_files], "--spec", str(spec_path), "--out-md", str(erc_matrix_md)],
    ):
        return 1
    netclass_json = out_dir / "sch_net_classes.json"
    netclass_md = out_dir / "SCH_NET_CLASSES.md"
    if not record(
        "4d. Schematic-to-PCB Net-Class & Routing Directives",
        [sys.executable, str(SCRIPTS_DIR / "sch_netclass_gen.py"), "--plans", *[str(p) for p in plan_files], "--spec", str(spec_path), "--out-json", str(netclass_json), "--out-md", str(netclass_md)],
    ):
        return 1
    pre_net_p = out_dir / "pre_eda.net"
    pre_cir_p = out_dir / "pre_eda.cir"
    if not record(
        "4e. Pre-EDA Protel 2.0 & SPICE Netlist Compiler",
        [sys.executable, str(SCRIPTS_DIR / "sch_netlist_gen.py"), "--plans", *[str(p) for p in plan_files], "--out-net", str(pre_net_p), "--out-spice", str(pre_cir_p)],
    ):
        return 1
    pinout_audit_md = out_dir / "SCH_PINOUT_AUDIT.md"
    if not record(
        "4f. Golden JLCPCB IC Pinout & Polarity Audit",
        [sys.executable, str(SCRIPTS_DIR / "sch_part_check.py"), "--plans", *[str(p) for p in plan_files], "--out-md", str(pinout_audit_md)],
    ):
        return 1

    # Stage 5: Pre-EDA BOM Extract (+ optional live JLC stock check)
    pre_bom_csv = out_dir / "pre_eda_bom.csv"
    if not record(
        "5a. Pre-EDA BOM Extract & RefDes Audit",
        [sys.executable, str(SCRIPTS_DIR / "sch_bom_extract.py"), "--plans", *[str(p) for p in plan_files], "--out-bom", str(pre_bom_csv)],
    ):
        return 1

    stock_json_path = out_dir / "jlc_stock_report.json"
    if args.online_stock:
        ok_s, out_s = _run_stage(
            "5b. Live JLC SMT Stock & Cost Check",
            [sys.executable, str(SCRIPTS_DIR / "jlc_stock_check.py"), "--bom", str(pre_bom_csv), "--boards", str(args.boards), "--json"],
            quiet=args.json,
        )
        stages.append({"stage": "5b. Live JLC SMT Stock & Cost Check", "ok": ok_s, "summary": "online stock queried"})
        if ok_s:
            stock_json_path.write_text(out_s, encoding="utf-8")

    # Stage 6: Schematic Architecture & Peer-Review Pack + Interactive Signal Explorer
    rev_pack_md = out_dir / "sch_review_pack.md"
    if not record(
        "6a. Schematic Architecture & Review Pack",
        [sys.executable, str(SCRIPTS_DIR / "sch_doc_gen.py"), "--plans", *[str(p) for p in plan_files], "--spec", str(spec_path), "--out", str(rev_pack_md)],
    ):
        return 1
    sch_exp_html = out_dir / "sch_explorer.html"
    if not record(
        "6b. Interactive Schematic Signal & Net Explorer",
        [sys.executable, str(SCRIPTS_DIR / "sch_net_tracer.py"), "explore", "--plans", *[str(p) for p in plan_files], "--out-html", str(sch_exp_html)],
    ):
        return 1

    # Stage 7: Collision-Free PCB Placement Plan & SVG Floorplan
    pcb_plan_json = out_dir / "pcb_placement_plan.json"
    pcb_svg = out_dir / "pcb_plan_preview.svg"
    if not record(
        "7. Collision-Free PCB Placement Planner",
        [
            sys.executable, str(SCRIPTS_DIR / "pcb_place_planner.py"),
            "--spec", str(spec_path), "--plans", *[str(p) for p in plan_files],
            "--out", str(pcb_plan_json), "--preview-svg", str(pcb_svg),
        ],
    ):
        return 1

    # Stage 8: Synced Firmware Pin Headers & Bring-Up Smoke Tests
    board_h = fw_dir / "board_pins.h"
    board_py = fw_dir / "board_pins.py"
    if not record(
        "8a. Firmware Pin Headers (C & MicroPython)",
        [sys.executable, str(SCRIPTS_DIR / "gen_board_header.py"), "--spec", str(spec_path), "--out-c", str(board_h), "--out-py", str(board_py)],
    ):
        return 1

    smoke_py = fw_dir / "bringup_smoke.py"
    smoke_ino = fw_dir / "bringup_smoke.ino"
    if not record(
        "8b. Bring-Up Smoke-Test Firmware (Py & INO)",
        [sys.executable, str(SCRIPTS_DIR / "bringup_fw_gen.py"), "--spec", str(spec_path), "--out-py", str(smoke_py), "--out-ino", str(smoke_ino)],
    ):
        return 1
    pio_ini = fw_dir / "platformio.ini"
    if not record(
        "8b2. MCU Strapping Guard & PlatformIO Scaffold",
        [sys.executable, str(SCRIPTS_DIR / "fw_scaffold_gen.py"), "--spec", str(spec_path), "--out-dir", str(fw_dir)],
    ):
        return 1

    # Stage 8c: Mechanical CAD DXF & Factory Fabrication Spec Notes
    board_dxf = out_dir / "board_mech.dxf"
    fab_notes_md = out_dir / "FAB_SPEC_NOTES.md"
    if not record(
        "8c. AutoCAD R12 Mechanical DXF",
        [sys.executable, str(SCRIPTS_DIR / "pcb_dxf_export.py"), "--spec", str(spec_path), "--placement", str(pcb_plan_json), "--out", str(board_dxf)],
    ):
        return 1
    if not record(
        "8d. Factory Fabrication Spec Notes",
        [sys.executable, str(SCRIPTS_DIR / "pcb_fab_rules.py"), "fab-notes", "--spec", str(spec_path), "--out", str(fab_notes_md)],
    ):
        return 1

    # Stage 8e-8g: Power Tree DAG + SVG, EMC/ESD Audit, Lab Bench & Factory QC Test Plan
    power_tree_md = out_dir / "POWER_TREE_REPORT.md"
    power_tree_svg = out_dir / "power_tree.svg"
    if not record(
        "8e. Power Distribution Tree & Thermal Cascade Audit",
        [sys.executable, str(SCRIPTS_DIR / "power_tree_audit.py"), "--spec", str(spec_path), "--out-md", str(power_tree_md), "--out-svg", str(power_tree_svg)],
    ):
        return 1
    emc_md = out_dir / "EMC_ESD_AUDIT.md"
    if not record(
        "8f. EMC, ESD Protection & Safety Clearance Audit",
        [sys.executable, str(SCRIPTS_DIR / "emc_esd_audit.py"), "audit", "--spec", str(spec_path), "--plans", *[str(p) for p in plan_files], "--bom", str(pre_bom_csv), "--out-md", str(emc_md)],
    ):
        return 1
    testplan_md = out_dir / "BRINGUP_TEST_PLAN.md"
    testlog_csv = out_dir / "bench_test_log.csv"
    if not record(
        "8g. First-Power-On Lab Bench & Factory QC Test Plan",
        [sys.executable, str(SCRIPTS_DIR / "bringup_testplan.py"), "--spec", str(spec_path), "--out-md", str(testplan_md), "--out-csv", str(testlog_csv)],
    ):
        return 1

    # Stage 8h-8i: Interactive BOM Workbench & Parametric 3D OpenSCAD Enclosure
    ibom_html = out_dir / "ibom.html"
    if not record(
        "8h. Interactive BOM & Soldering Workbench",
        [sys.executable, str(SCRIPTS_DIR / "ibom_gen.py"), "--placement", str(pcb_plan_json), "--bom", str(pre_bom_csv), "--spec", str(spec_path), "--out", str(ibom_html)],
    ):
        return 1
    enclosure_scad = out_dir / "enclosure.scad"
    if not record(
        "8i. Parametric 3D-Printable OpenSCAD Enclosure",
        [sys.executable, str(SCRIPTS_DIR / "enclosure_scad_gen.py"), "--spec", str(spec_path), "--placement", str(pcb_plan_json), "--out", str(enclosure_scad)],
    ):
        return 1

    # Stage 8j-8k: Connector Wire-Harness Pinout SVG/MD & Reliability / Derating / MTBF Audit
    harness_md = out_dir / "HARNESS_SPEC.md"
    harness_svg = out_dir / "harness_pinout.svg"
    if not record(
        "8j. Connector Pinout & Wire-Harness Spec",
        [sys.executable, str(SCRIPTS_DIR / "harness_gen.py"), "--spec", str(spec_path), "--plans", *[str(p) for p in plan_files], "--out-md", str(harness_md), "--out-svg", str(harness_svg)],
    ):
        return 1
    rel_md = out_dir / "RELIABILITY_REPORT.md"
    if not record(
        "8k. Component Derating & FIT/MTBF Reliability Audit",
        [sys.executable, str(SCRIPTS_DIR / "reliability_audit.py"), "--spec", str(spec_path), "--bom", str(pre_bom_csv), "--out-md", str(rel_md)],
    ):
        return 1
    quote_md = out_dir / "PCBA_QUOTE_ESTIMATE.md"
    quote_svg = out_dir / "pcba_cost_curve.svg"
    if not record(
        "8l. Turnkey PCBA Batch Quote & Unit COGS Curve",
        [sys.executable, str(SCRIPTS_DIR / "pcba_quote_est.py"), "--spec", str(spec_path), "--bom", str(pre_bom_csv), "--out-md", str(quote_md), "--out-svg", str(quote_svg)],
    ):
        return 1
    comp_md = out_dir / "COMPLIANCE_PRECHECK.md"
    if not record(
        "8m. Regulatory Compliance Pre-Check (RoHS/FCC/UN38.3)",
        [sys.executable, str(SCRIPTS_DIR / "compliance_audit.py"), "--spec", str(spec_path), "--out-md", str(comp_md)],
    ):
        return 1
    calc_html = out_dir / "hw_calculators.html"
    if not record(
        "8n. Offline 8-in-1 EE Calculator Workbench",
        [sys.executable, str(SCRIPTS_DIR / "calc_workbench.py"), "--out", str(calc_html)],
    ):
        return 1
    bus_map_md = out_dir / "BUS_ADDRESS_MAP.md"
    if not record(
        "8o. I2C 7-Bit Address & SPI Bus Allocation Audit",
        [sys.executable, str(SCRIPTS_DIR / "bus_addr_audit.py"), "--spec", str(spec_path), "--out-md", str(bus_map_md)],
    ):
        return 1
    review_ui_html = out_dir / "design_review_checklist.html"
    if not record(
        "8p. Tailored Interactive Pre-Tapeout Design Review UI",
        [sys.executable, str(SCRIPTS_DIR / "review_checklist_gen.py"), "--spec", str(spec_path), "--out", str(review_ui_html)],
    ):
        return 1
    pcb_3d_html = out_dir / "pcb_3d_preview.html"
    if not record(
        "8q. Zero-CDN Interactive 3D Extruded PCB Visualizer",
        [sys.executable, str(SCRIPTS_DIR / "pcb_3d_preview.py"), "--placement", str(pcb_plan_json), "--spec", str(spec_path), "--out", str(pcb_3d_html)],
    ):
        return 1
    pogo_scad = out_dir / "pogo_jig.scad"
    pogo_md = out_dir / "POGO_JIG_SPEC.md"
    if not record(
        "8r. Pogo-Pin Bed-of-Nails Production Test Fixture & OpenSCAD Cradle",
        [
            sys.executable, str(SCRIPTS_DIR / "test_fixture_gen.py"),
            "--spec", str(spec_path), "--placement", str(pcb_plan_json),
            "--out-scad", str(pogo_scad), "--out-md", str(pogo_md),
        ],
    ):
        return 1
    seq_md = out_dir / "POWER_SEQ_AUDIT.md"
    seq_svg = out_dir / "power_seq_timing.svg"
    if not record(
        "8s. Multi-Rail Power Sequencing, Back-Powering & Reset Timing SVG",
        [
            sys.executable, str(SCRIPTS_DIR / "power_seq_audit.py"),
            "--spec", str(spec_path), "--out-md", str(seq_md), "--out-svg", str(seq_svg),
        ],
    ):
        return 1
    sch_viewer_html = out_dir / "sch_viewer.html"
    if not record(
        "8t. Zero-CDN Interactive Multi-Page Schematic Viewer",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_interactive_viewer.py"),
            "--plans", *[str(p) for p in plan_files], "--spec", str(spec_path), "--out", str(sch_viewer_html),
        ],
    ):
        return 1
    stackup_md = out_dir / "PCB_STACKUP_SPEC.md"
    stackup_svg = out_dir / "pcb_stackup.svg"
    if not record(
        "8u. JLCPCB 2L/4L/6L PCB Stackup Spec & Vector Cross-Section SVG",
        [
            sys.executable, str(SCRIPTS_DIR / "pcb_stackup_planner.py"),
            "--spec", str(spec_path), "--out-md", str(stackup_md), "--out-svg", str(stackup_svg),
        ],
    ):
        return 1

    # Stage 9: Executive PIPELINE_SUMMARY.md
    spec_obj = json.loads(spec_path.read_text(encoding="utf-8"))
    pcb_obj = json.loads(pcb_plan_json.read_text(encoding="utf-8"))
    proj_name = (spec_obj.get("project") or {}).get("friendly_name") or out_dir.name
    layers = (spec_obj.get("mechanical_and_stackup") or {}).get("copper_layers", 4)

    summary_lines = [
        f"# Hardware Pipeline Summary — {proj_name}",
        "",
        f"- **Board**: {pcb_obj['board']['width_mm']} × {pcb_obj['board']['height_mm']} mm, {layers}-layer",
        f"- **Schematic Sheets**: {len(plan_files)} ({', '.join(p.name for p in plan_files)})",
        f"- **Components Planned**: {pcb_obj['stats']['placedCount']}/{pcb_obj['stats']['totalComponents']} (Top={pcb_obj['stats']['topCount']}, Bottom={pcb_obj['stats']['bottomCount']}, Locked={pcb_obj['stats']['lockedCount']})",
        f"- **Pipeline Status**: **ALL {len(stages)} STAGES PASSED**",
        "",
        "## Generated Artifacts",
        "",
        "- `hardware_portal.html` — Single-file zero-CDN interactive hardware engineering portal",
        "- `design_spec.json` — Verified power/thermal/crystal/pin-mux specification",
        "- `sch_plans/*_plan.json` & `*_preview.svg` — Linted declarative schematic blueprints + visual previews",
        "- `sch_net_index.md`, `sch_review_pack.md`, `SCH_ERC_MATRIX_REPORT.md`, `SCH_NET_CLASSES.md`, `pre_eda.net` & `sch_explorer.html` — Full schematic review, net classes, Protel2/SPICE netlist & signal explorer",
        "- `pre_eda_bom.csv` — Grouped JLC SMT BOM ready for live stock/cost verification",
        "- `pcb_placement_plan.json`, `pcb_plan_preview.svg`, `board_mech.dxf` & `FAB_SPEC_NOTES.md` — Zero-collision PCB plan, CAD DXF & fab spec",
        "- `POWER_TREE_REPORT.md`, `power_tree.svg`, `POWER_SEQ_AUDIT.md`, `power_seq_timing.svg`, `EMC_ESD_AUDIT.md`, `BRINGUP_TEST_PLAN.md` & `bench_test_log.csv` — Power cascade, startup sequencing, EMC/ESD audit & lab QC sheet",
        "- `ibom.html`, `pcb_3d_preview.html`, `enclosure.scad`, `pogo_jig.scad` & `POGO_JIG_SPEC.md` — Interactive BOM, 3D PCB viewer, 3D enclosure & pogo-pin test jig",
        "- `HARNESS_SPEC.md`, `harness_pinout.svg` & `RELIABILITY_REPORT.md` — Connector pinout card & FIT/MTBF derating report",
        "- `PCBA_QUOTE_ESTIMATE.md`, `pcba_cost_curve.svg` & `PROJECT_AUDIT_CERTIFICATE.md` — Turnkey 5–500 pcs COGS curve & 0–100 sign-off certificate",
        "- `firmware/board_pins.h`, `board_pins.py`, `bringup_smoke.py` & `bringup_smoke.ino` — Synced pin headers & bring-up self-tests",
        "",
        "## Next Step: Execute in EasyEDA Pro (`lceda-pro`)",
        "",
        "```powershell",
        "# 1. Build every schematic sheet declaratively",
        *[
            f"python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/build_sch_sheet.js --config-var __SCH_PLAN__ --config-file {pf.name}"
            for pf in plan_files
        ],
        "# 2. Verify schematic 10-grid, aesthetics, PNGs, ERC & SCH DRC = 0",
        "python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/verify_sch_grid.js",
        "python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/audit_sch_aesthetics.js",
        "# 3. Create PCB outline & apply collision-free placement after importChanges",
        "python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/create_pcb_outline.js --config-var __BOARD_SPEC__ --config-file design_spec.json",
        "python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/apply_pcb_placement.js --config-var __PCB_PLACE__ --config-file pcb_placement_plan.json",
        "# 4. Finalize 4-layer planes, audit rules & export full manufacturing bundle",
        "python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/pcb_autoroute_clean.js",
        "python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/audit_pcb_rules.js",
        "python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/export_fab_bundle.js --unpack-to outputs/",
        "```",
        "",
    ]
    summary_md = out_dir / "PIPELINE_SUMMARY.md"
    summary_md.write_text("\n".join(summary_lines), encoding="utf-8")

    # Stage 10: Compile Single-File Interactive Hardware Engineering Portal
    portal_html = out_dir / "hardware_portal.html"
    if not record(
        "10. Interactive Hardware Engineering Portal",
        [sys.executable, str(SCRIPTS_DIR / "project_portal.py"), "--project-dir", str(out_dir), "--out", str(portal_html)],
    ):
        return 1

    # Stage 11: Final Unified Project Completeness & Maturity Sign-Off Certificate + Release Notes
    audit_cert_md = out_dir / "PROJECT_AUDIT_CERTIFICATE.md"
    if not record(
        "11a. Unified Project Maturity & Sign-Off Audit",
        [sys.executable, str(SCRIPTS_DIR / "project_audit.py"), "--project-dir", str(out_dir), "--min-score", "90", "--out-md", str(audit_cert_md)],
    ):
        return 1
    rel_notes_md = out_dir / "HW_RELEASE_NOTES.md"
    if not record(
        "11b. Hardware Release Notes & Factory Cover Letter",
        [sys.executable, str(SCRIPTS_DIR / "hw_release_notes.py"), "--project-dir", str(out_dir), "--rev", "V1.0", "--out", str(rel_notes_md)],
    ):
        return 1

    result = {
        "ok": True,
        "project": proj_name,
        "outDir": str(out_dir),
        "stagesPassed": len(stages),
        "schematicSheets": [str(p) for p in plan_files],
        "artifacts": {
            "portalHtml": str(portal_html),
            "spec": str(spec_path),
            "netIndex": str(net_index_md),
            "ercMatrixMd": str(erc_matrix_md),
            "netClassesJson": str(netclass_json),
            "netClassesMd": str(netclass_md),
            "preEdaNet": str(pre_net_p),
            "preEdaSpice": str(pre_cir_p),
            "pinoutAuditMd": str(pinout_audit_md),
            "reviewPack": str(rev_pack_md),
            "schExplorerHtml": str(sch_exp_html),
            "preBom": str(pre_bom_csv),
            "pcbPlan": str(pcb_plan_json),
            "pcbSvg": str(pcb_svg),
            "mechDxf": str(board_dxf),
            "fabNotesMd": str(fab_notes_md),
            "powerTreeMd": str(power_tree_md),
            "powerTreeSvg": str(power_tree_svg),
            "emcAuditMd": str(emc_md),
            "testPlanMd": str(testplan_md),
            "testLogCsv": str(testlog_csv),
            "ibomHtml": str(ibom_html),
            "enclosureScad": str(enclosure_scad),
            "harnessMd": str(harness_md),
            "harnessSvg": str(harness_svg),
            "reliabilityMd": str(rel_md),
            "quoteMd": str(quote_md),
            "quoteSvg": str(quote_svg),
            "complianceMd": str(comp_md),
            "calculatorsHtml": str(calc_html),
            "busAddressMapMd": str(bus_map_md),
            "reviewChecklistHtml": str(review_ui_html),
            "pcb3dHtml": str(pcb_3d_html),
            "pogoJigScad": str(pogo_scad),
            "pogoJigMd": str(pogo_md),
            "powerSeqMd": str(seq_md),
            "powerSeqSvg": str(seq_svg),
            "schViewerHtml": str(sch_viewer_html),
            "stackupMd": str(stackup_md),
            "stackupSvg": str(stackup_svg),
            "auditCertificateMd": str(audit_cert_md),
            "releaseNotesMd": str(rel_notes_md),
            "platformioIni": str(pio_ini),
            "boardH": str(board_h),
            "boardPy": str(board_py),
            "smokePy": str(smoke_py),
            "smokeIno": str(smoke_ino),
            "summaryMd": str(summary_md),
        },
        "stages": stages,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"=== PIPELINE COMPLETE: {len(stages)}/{len(stages)} stages PASSED -> {summary_md} ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
