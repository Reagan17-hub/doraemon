#!/usr/bin/env python3
"""
pcb_signoff_pack.py - One-shot PCB Sign-Off Auditor & Manufacturing Handover Packager (`eda_skill.py pcb-signoff`).

Chains all post-layout PCB sign-off checks and factory/bench handover generators in ONE command:
  1. Gerber DFM & RS-274X copper/pour/paste audits (`gerber_dfm_audit.py`, `gerber_layer_audit.py`)
  2. Physical layout proximity & DFA audit (`pcb_layout_audit.py`)
  3. Routed copper SI/PI audit (`pcb_route_audit.py`, when snapshot has `netTrackStats`)
  4. PDN DC IR-drop & thermal-via audit (`pcb_pdn_thermal.py`, when spec + snapshot have `netTrackStats`)
  5. 3D Z-height enclosure envelope check (`pcb_mech_check.py`)
  6. JLCPCB panelization & V-cut edge-hazard preview (`pcb_panel_calc.py` -> `panel_preview.svg`)
  7. Offline interactive Gerber layer viewer (`gerber_svg_preview.py` -> `gerber_viewer.html`)
  8. Top & Mirrored-Bottom SMT Pin-1 polarity assembly sheet (`pcb_assembly_map.py` -> `assembly_map.html`)
  9. AutoCAD R12 mechanical interface `.DXF` (`pcb_dxf_export.py` -> `board_mech.dxf`)
 10. Factory fabrication specification README (`pcb_fab_rules.py fab-notes` -> `FAB_SPEC_NOTES.md`)
 11. Unified `PCB_SIGNOFF_REPORT.md` executive sign-off report

Usage:
  python scripts/pcb_signoff_pack.py --spec design_spec.json --gerber V1_Gerber.zip --bom V1_BOM.csv \
    --pnp V1_PnP.csv [--net V1_NET.net] [--snapshot pcb_snapshot.json] [--placement pcb_placement_plan.json] \
    --out-dir pcb_signoff/ [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent


def _run(script: str, args: list[str]) -> tuple[bool, str]:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode == 0, out


def main() -> int:
    ap = argparse.ArgumentParser(description="One-shot PCB sign-off auditor & manufacturing handover packager")
    ap.add_argument("--spec", type=Path, required=True, help="design_spec.json")
    ap.add_argument("--gerber", type=Path, required=True, help="Exported Gerber ZIP")
    ap.add_argument("--bom", type=Path, required=True, help="Exported BOM CSV")
    ap.add_argument("--pnp", type=Path, required=True, help="Exported Pick-and-Place CSV")
    ap.add_argument("--net", type=Path, help="Optional Protel 2.0 .net netlist")
    ap.add_argument("--snapshot", type=Path, help="Optional pcb_snapshot.json (enables SI/PI & PDN audits)")
    ap.add_argument("--placement", type=Path, help="Optional pcb_placement_plan.json (enables V-cut & courtyard DXF)")
    ap.add_argument("--max-top-z-mm", type=float, help="Optional Top enclosure Z ceiling (mm)")
    ap.add_argument("--max-bot-z-mm", type=float, help="Optional Bottom enclosure Z ceiling (mm)")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output directory for sign-off bundle")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    spec_obj = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    mech = spec_obj.get("mechanical_and_stackup") or {}
    layers = int(mech.get("copper_layers") or 4)
    w_mm = mech.get("width_mm")
    h_mm = mech.get("height_mm")

    checks: list[dict] = []
    artifacts: dict[str, str] = {}
    all_ok = True

    def record(name: str, script: str, sargs: list[str], required: bool = True) -> bool:
        nonlocal all_ok
        ok, out = _run(script, sargs)
        first = next((ln.strip() for ln in out.splitlines() if ln.strip()), "")
        checks.append({"check": name, "ok": ok, "summary": first})
        if required and not ok:
            all_ok = False
        if not args.json:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {first[:105]}")
        return ok

    if not args.json:
        print(f"=== PCB Manufacturing Sign-Off Pack -> {out_dir} ===")

    # 1. Gerber DFM + JLC SMT emitter
    jlc_dir = out_dir / "jlc_smt"
    gdfm_args = [
        "--gerber", str(args.gerber), "--bom", str(args.bom), "--pnp", str(args.pnp),
        "--layers", str(layers), "--emit-jlc-dir", str(jlc_dir),
    ]
    if w_mm and h_mm:
        gdfm_args.extend(["--width-mm", str(w_mm), "--height-mm", str(h_mm)])
    record("1. Gerber/BOM/PnP DFM & JLC SMT Export", "gerber_dfm_audit.py", gdfm_args)
    artifacts["jlcSmtDir"] = str(jlc_dir)

    # 2. RS-274X Copper, Inner Pours & Paste Audit
    record(
        "2. RS-274X Copper/Inner-Pour/Paste Audit",
        "gerber_layer_audit.py",
        ["--gerber", str(args.gerber), "--layers", str(layers), "--pnp", str(args.pnp)],
    )

    # 3. Physical Layout & DFA Proximity Audit
    ly_args = ["--pnp", str(args.pnp), "--gerber", str(args.gerber)]
    if args.net:
        ly_args.extend(["--net", str(args.net)])
    record("3. Physical PCB Layout & DFA Proximity", "pcb_layout_audit.py", ly_args)

    # 4 & 5. Routed Copper SI/PI & PDN IR-Drop (when snapshot contains netTrackStats)
    if args.snapshot and args.snapshot.exists():
        snap_obj = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
        if snap_obj.get("netTrackStats"):
            record("4. Routed Copper SI/PI Audit", "pcb_route_audit.py", ["--snapshot", str(args.snapshot), "--spec", str(args.spec)])
            record("5. PDN IR-Drop & Thermal-Via Audit", "pcb_pdn_thermal.py", ["audit", "--spec", str(args.spec), "--snapshot", str(args.snapshot)])

    # 6. 3D Z-Height Mechanical Envelope Audit
    m_args = ["--pnp", str(args.pnp), "--bom", str(args.bom)]
    if args.max_top_z_mm is not None:
        m_args.extend(["--max-top-z-mm", str(args.max_top_z_mm)])
    if args.max_bot_z_mm is not None:
        m_args.extend(["--max-bot-z-mm", str(args.max_bot_z_mm)])
    record("6. 3D Z-Height Mechanical Envelope", "pcb_mech_check.py", m_args)

    # 7. JLCPCB Panelization & V-Cut Risk Drawing
    panel_svg = out_dir / "panel_preview.svg"
    p_args = ["--spec", str(args.spec), "--preview-svg", str(panel_svg)]
    if args.placement:
        p_args.extend(["--placement", str(args.placement)])
    record("7. JLCPCB Panelization & V-Cut Check", "pcb_panel_calc.py", p_args)
    artifacts["panelSvg"] = str(panel_svg)

    # 8. Offline Interactive Gerber Viewer
    gerb_html = out_dir / "gerber_viewer.html"
    gerb_svg = out_dir / "gerber_preview.svg"
    record("8. Offline RS-274X Gerber Layer Viewer", "gerber_svg_preview.py", ["--gerber", str(args.gerber), "--out-html", str(gerb_html), "--out-svg", str(gerb_svg)])
    artifacts["gerberViewerHtml"] = str(gerb_html)
    artifacts["gerberPreviewSvg"] = str(gerb_svg)

    # 9. Top & Mirrored-Bottom SMT Polarity Assembly Map
    asm_html = out_dir / "assembly_map.html"
    record(
        "9. Top/Mirrored-Bottom SMT Polarity Map",
        "pcb_assembly_map.py",
        ["--pnp", str(args.pnp), "--bom", str(args.bom), "--gerber", str(args.gerber), "--out-html", str(asm_html)],
    )
    artifacts["assemblyMapHtml"] = str(asm_html)

    # 10. AutoCAD R12 Mechanical Interface DXF
    dxf_out = out_dir / "board_mech.dxf"
    dxf_args = ["--spec", str(args.spec), "--out", str(dxf_out)]
    if args.placement:
        dxf_args.extend(["--placement", str(args.placement)])
    record("10. AutoCAD R12 Mechanical DXF Export", "pcb_dxf_export.py", dxf_args)
    artifacts["mechDxf"] = str(dxf_out)

    # 11. Factory Fabrication Notes README
    fab_md = out_dir / "FAB_SPEC_NOTES.md"
    record("11. Factory Fabrication Spec Notes", "pcb_fab_rules.py", ["fab-notes", "--spec", str(args.spec), "--out", str(fab_md)])
    artifacts["fabNotesMd"] = str(fab_md)

    # 12. Write unified PCB_SIGNOFF_REPORT.md
    proj_name = (spec_obj.get("project") or {}).get("friendly_name") or args.gerber.stem
    report_md = out_dir / "PCB_SIGNOFF_REPORT.md"
    lines = [
        f"# PCB Manufacturing Sign-Off Report — {proj_name}",
        "",
        f"- **Overall Sign-Off Result**: **{'PASS (READY FOR FAB)' if all_ok else 'FAIL (FIX BEFORE ORDER)'}**",
        f"- **Board**: `{w_mm} × {h_mm} mm`, `{layers}` layers",
        f"- **Checks Passed**: {sum(1 for c in checks if c['ok'])}/{len(checks)}",
        "",
        "## Sign-Off Matrix",
        "",
        "| Check | Status | Summary |",
        "| --- | --- | --- |",
    ]
    for c in checks:
        lines.append(f"| {c['check']} | **{'PASS' if c['ok'] else 'FAIL'}** | `{c['summary'].replace('|', '/')}` |")
    lines.extend([
        "",
        "## Generated Handover Artifacts",
        "",
        "- `jlc_smt/` — Ready-to-upload `JLC_BOM.csv`, `JLC_CPL.csv` & `SMT_POLARITY_CHECKLIST.md`",
        "- `gerber_viewer.html` & `gerber_preview.svg` — Offline multi-layer RS-274X + Excellon Gerber inspector",
        "- `assembly_map.html` — Searchable Top & Mirrored-Bottom SMT Pin-1 polarity inspection sheet",
        "- `board_mech.dxf` — AutoCAD R12 mechanical outline, mounting holes & edge-connector cutouts",
        "- `FAB_SPEC_NOTES.md` — Factory IPC-A-600 Class 2 fabrication specification notes",
        "- `panel_preview.svg` — JLCPCB V-Cut/Tab-Route panelization diagram",
        "",
    ])
    report_md.write_text("\n".join(lines), encoding="utf-8")
    artifacts["signoffReportMd"] = str(report_md)

    res = {
        "ok": all_ok,
        "project": proj_name,
        "checksPassed": sum(1 for c in checks if c["ok"]),
        "totalChecks": len(checks),
        "checks": checks,
        "artifacts": artifacts,
    }
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"=== PCB SIGN-OFF: {'PASS' if all_ok else 'FAIL'} ({res['checksPassed']}/{res['totalChecks']}) -> {report_md} ===")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
