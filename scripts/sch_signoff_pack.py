#!/usr/bin/env python3
"""
sch_signoff_pack.py - One-Shot 9-Stage Schematic Sign-Off & Handover Packager (`eda_skill.py sch-signoff`).

Runs the complete Pre-EDA Schematic Verification & Deliverable Pipeline in a single command:
  1. Per-sheet `sch_plan_lint.py` + color-coded `*_preview.svg` blueprint generation
  2. Multi-page cross-sheet consistency & typo audit (`sch_multipg_audit.py` -> `sch_net_index.md`)
  3. Golden JLCPCB IC Pinout & VIN/GND polarity audit (`sch_part_check.py` -> `SCH_PINOUT_AUDIT.md`)
  4. Pin-direction ERC matrix, mixed-voltage & diff-pair audit (`sch_erc_matrix.py` -> `SCH_ERC_MATRIX_REPORT.md`)
  5. Offline Protel 2.0 `.net` & SPICE `.cir` compilation (`sch_netlist_gen.py`)
  6. Circuit-topology ERC on compiled `pre_eda.net` (`erc_topology_audit.py`)
  7. Schematic-to-PCB Net-Class & IPC-2221 directives (`sch_netclass_gen.py` -> `sch_net_classes.json`, `SCH_NET_CLASSES.md`)
  8. Pre-EDA BOM extraction & RefDes hygiene (`sch_bom_extract.py` -> `pre_eda_bom.csv`)
  9. Peer-Review Pack & Interactive Signal Explorer (`sch_doc_gen.py`, `sch_net_tracer.py explore`)
  -> Emits executive `SCH_SIGNOFF_REPORT.md` + JSON summary.

Usage:
  python scripts/sch_signoff_pack.py --spec design_spec.json --plans sch_plans/*_plan.json --out-dir sch_signoff/
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent


def _run_stage(script: str, args: list[str]) -> tuple[bool, str]:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    out = (proc.stdout + "\n" + proc.stderr).strip()
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    summary = lines[-1] if lines else f"exit={proc.returncode}"
    return proc.returncode == 0, summary


def run_sch_signoff(
    plan_paths: list[Path],
    out_dir: Path,
    spec_path: Path | None = None,
    parts_geom: Path | None = None,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    stages: list[dict] = []

    def rec(name: str, script: str, args: list[str]) -> bool:
        ok, msg = _run_stage(script, args)
        stages.append({"stage": name, "script": script, "ok": ok, "summary": msg})
        return ok

    plan_strs = [str(p) for p in plan_paths]
    geom_args = ["--parts-geom", str(parts_geom)] if (parts_geom and parts_geom.exists()) else []
    spec_args = ["--spec", str(spec_path)] if (spec_path and spec_path.exists()) else []

    # 1. Per-sheet lint + color-coded SVG preview
    svg_outs = []
    for p in plan_paths:
        svg_p = out_dir / f"{p.stem}_preview.svg"
        svg_outs.append(str(svg_p))
        rec(f"1. Sheet Lint & Blueprint SVG ({p.name})", "sch_plan_lint.py", ["--plan", str(p), *geom_args, "--preview-svg", str(svg_p)])

    # 2. Multi-page cross-sheet audit & hierarchy map
    net_idx_md = out_dir / "sch_net_index.md"
    rec("2a. Multi-Page Cross-Sheet Audit", "sch_multipg_audit.py", ["--plans", *plan_strs, *geom_args, "--write-index", str(net_idx_md)])
    hier_md = out_dir / "SCH_HIERARCHY_MAP.md"
    hier_svg = out_dir / "sch_hierarchy.svg"
    rec("2b. Multi-Page Hierarchy & Sheet-Port SVG", "sch_hierarchy_audit.py", ["--plans", *plan_strs, "--out-md", str(hier_md), "--out-svg", str(hier_svg)])
    naming_md = out_dir / "SCH_NAMING_AUDIT.md"
    rec("2c. Net-Naming, Case-Collision & Power-Alias Audit", "sch_net_naming_audit.py", ["--plans", *plan_strs, "--out-md", str(naming_md)])

    # 3. Golden IC Pinout & Polarity Check
    pinout_md = out_dir / "SCH_PINOUT_AUDIT.md"
    rec("3. Golden IC Pinout & VIN/GND Polarity Audit", "sch_part_check.py", ["--plans", *plan_strs, "--out-md", str(pinout_md)])

    # 4. Pin-Direction ERC, Differential-Pair & Power-Integrity Audit
    erc_mat_md = out_dir / "SCH_ERC_MATRIX_REPORT.md"
    rec("4a. Pin-Direction ERC & Voltage-Domain Matrix", "sch_erc_matrix.py", ["--plans", *plan_strs, *spec_args, *geom_args, "--out-md", str(erc_mat_md)])
    diff_md = out_dir / "SCH_DIFF_PAIR_AUDIT.md"
    rec("4b. Differential-Pair Symmetry & Short Audit", "sch_diff_pair_audit.py", ["--plans", *plan_strs, "--out-md", str(diff_md)])
    pwr_md = out_dir / "SCH_POWER_INTEGRITY.md"
    rec("4c. Power-Rail Decoupling & Pull-Up Voltage Audit", "sch_power_integrity.py", ["--plans", *plan_strs, *spec_args, "--out-md", str(pwr_md)])
    compat_md = out_dir / "SCH_COMPAT_AUDIT.md"
    rec("4d. Interface Pinout, USB-C Dual-CC & I2C Pull-Up Audit", "sch_pin_compat_audit.py", ["--plans", *plan_strs, "--out-md", str(compat_md)])
    fanout_md = out_dir / "SCH_FANOUT_AUDIT.md"
    rec("4e. Pin-Fanout, Dangling-Net & Control-Pull Audit", "sch_pin_fanout_audit.py", ["--plans", *plan_strs, "--allow-single-pin", "--out-md", str(fanout_md)])
    wire_md = out_dir / "SCH_MODULE_WIRING_AUDIT.md"
    rec("4f. Intra-Module Real-Wire Connectivity Audit (100% Real-Wired)", "sch_module_wire_router.py", ["audit", "--plans", *plan_strs, "--out-md", str(wire_md)])

    # 5. Offline Protel 2.0 + SPICE Netlist Compile
    pre_net = out_dir / "pre_eda.net"
    pre_cir = out_dir / "pre_eda.cir"
    ok_net = rec("5. Pre-EDA Protel 2.0 & SPICE Netlist Compiler", "sch_netlist_gen.py", ["--plans", *plan_strs, "--out-net", str(pre_net), "--out-spice", str(pre_cir)])

    # 6. Circuit-Topology ERC on compiled Protel 2.0 netlist
    if ok_net and pre_net.exists():
        rec("6. Circuit-Topology ERC (Compiled Protel 2.0)", "erc_topology_audit.py", ["--net", str(pre_net)])

    # 7. Schematic-to-PCB Net-Class Directives
    nc_json = out_dir / "sch_net_classes.json"
    nc_md = out_dir / "SCH_NET_CLASSES.md"
    rec("7. Schematic-to-PCB Net-Class Directives", "sch_netclass_gen.py", ["--plans", *plan_strs, *spec_args, "--out-json", str(nc_json), "--out-md", str(nc_md)])

    # 8. Pre-EDA BOM Extraction & RefDes Hygiene
    pre_bom = out_dir / "pre_eda_bom.csv"
    rec("8. Pre-EDA BOM Extraction & RefDes Audit", "sch_bom_extract.py", ["--plans", *plan_strs, "--out-bom", str(pre_bom)])

    # 9. Architecture Review Pack & Interactive Signal Explorer
    rev_md = out_dir / "sch_review_pack.md"
    rec("9a. Schematic Architecture & Peer-Review Pack", "sch_doc_gen.py", ["--plans", *plan_strs, *spec_args, "--out", str(rev_md)])
    exp_html = out_dir / "sch_explorer.html"
    rec("9b. Interactive Schematic Signal Explorer", "sch_net_tracer.py", ["explore", "--plans", *plan_strs, "--out-html", str(exp_html)])
    notes_md = out_dir / "SCH_DESIGN_NOTES.md"
    rec("9c. Schematic Engineering Notes & Title-Block Pack", "sch_notes_gen.py", ["--plans", *plan_strs, *spec_args, "--out-md", str(notes_md)])
    viewer_html = out_dir / "sch_viewer.html"
    rec("9d. Zero-CDN Interactive Multi-Page Schematic Viewer", "sch_interactive_viewer.py", ["--plans", *plan_strs, *spec_args, "--out", str(viewer_html)])

    all_ok = all(s["ok"] for s in stages)
    passed_cnt = sum(1 for s in stages if s["ok"])

    # Executive SCH_SIGNOFF_REPORT.md
    md_lines = [
        "# Schematic Manufacturing & Engineering Sign-Off Report",
        "",
        f"- **Overall Verdict**: **{'PASS — READY FOR EASYEDA PRO BUILD' if all_ok else 'FAIL — RESOLVE BLOCKERS BELOW'}** ({passed_cnt}/{len(stages)} stages passed)",
        f"- **Sheets Audited**: `{len(plan_paths)}` ({', '.join(p.name for p in plan_paths)})",
        "",
        "## Verification Gates",
        "",
        "| Stage | Tool | Status | Summary |",
        "| --- | --- | :---: | --- |",
    ]
    for s in stages:
        md_lines.append(f"| {s['stage']} | `{s['script']}` | **{'PASS' if s['ok'] else 'FAIL'}** | {s['summary']} |")

    md_lines.extend([
        "",
        "## Handover Artifacts",
        "",
        "- `*_preview.svg` — Color-coded schematic blueprint previews",
        "- `sch_explorer.html` — Zero-CDN interactive schematic signal & component cross-prober",
        "- `SCH_PINOUT_AUDIT.md` & `SCH_ERC_MATRIX_REPORT.md` — Golden IC pinout & Pin-Direction ERC sign-off",
        "- `sch_net_classes.json` & `SCH_NET_CLASSES.md` — Schematic-to-PCB Net Classes & IPC-2221 widths",
        "- `pre_eda.net`, `pre_eda.cir` & `pre_eda_bom.csv` — Verified Protel 2.0/SPICE netlists & grouped BOM",
        "- `sch_net_index.md` & `sch_review_pack.md` — Cross-sheet net index & Power Tree / Block Mermaid docs",
        "",
    ])
    report_md = out_dir / "SCH_SIGNOFF_REPORT.md"
    report_md.write_text("\n".join(md_lines), encoding="utf-8")

    return {
        "ok": all_ok,
        "stagesPassed": passed_cnt,
        "stagesTotal": len(stages),
        "reportMd": str(report_md),
        "outDir": str(out_dir),
        "artifacts": {
            "previewSvgs": svg_outs,
            "netIndexMd": str(net_idx_md),
            "hierarchyMd": str(hier_md),
            "hierarchySvg": str(hier_svg),
            "namingAuditMd": str(naming_md),
            "pinoutAuditMd": str(pinout_md),
            "ercMatrixMd": str(erc_mat_md),
            "diffPairMd": str(diff_md),
            "powerIntegrityMd": str(pwr_md),
            "compatAuditMd": str(compat_md),
            "fanoutAuditMd": str(fanout_md),
            "preEdaNet": str(pre_net),
            "preEdaSpice": str(pre_cir),
            "netClassesJson": str(nc_json),
            "netClassesMd": str(nc_md),
            "preBomCsv": str(pre_bom),
            "reviewPackMd": str(rev_md),
            "explorerHtml": str(exp_html),
            "designNotesMd": str(notes_md),
            "viewerHtml": str(viewer_html),
        },
        "stages": stages,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="One-shot 9-stage Schematic Sign-Off auditor & handover packager.")
    ap.add_argument("--plans", type=Path, nargs="+", required=True, help="Schematic plan JSON files")
    ap.add_argument("--spec", type=Path, help="Optional design_spec.json")
    ap.add_argument("--parts-geom", type=Path, help="Optional parts_geom.json")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output sign-off directory")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = run_sch_signoff(args.plans, args.out_dir, spec_path=args.spec, parts_geom=args.parts_geom)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[SCH-SIGNOFF] {'PASS' if res['ok'] else 'FAIL'} | "
            f"{res['stagesPassed']}/{res['stagesTotal']} stages passed -> {res['reportMd']}"
        )
        for s in res["stages"]:
            print(f"  [{'PASS' if s['ok'] else 'FAIL'}] {s['stage']:46s} {s['summary']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
