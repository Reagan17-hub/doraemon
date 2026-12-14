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
import csv
import shutil
import tempfile
import json
import os
import subprocess
import sys
from pathlib import Path

from fab_package_audit import audit_fab_package
from release_pack import fingerprint
from run_gate import read_config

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
    ap.add_argument("--strict-warnings", action="store_true", help="Block warnings from the source gate")
    args = ap.parse_args()
    try:
        out = args.out_dir.resolve()
        if out.exists() or args.out_dir.is_symlink():
            raise ValueError(f"Choose a new --out-dir to preserve previous results: {out}")
        provided = {}
        for role in ("spec", "gerber", "bom", "pnp", "net", "snapshot", "placement"):
            path = getattr(args, role)
            if path is None:
                continue
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f"Missing or empty --{role} input: {path}")
            provided[path] = fingerprint(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            stage = Path(tmp) / "review"
            stage.mkdir()
            result = run_checks(args, stage, provided)
            if result["ok"]:
                stage.rename(out)
            else:
                # Review failures should never leave a set of apparently ready manufacturing files.
                failed = Path(tmp) / "failed"
                failed.mkdir()
                for name in ("PCB_SIGNOFF_REPORT.md", "gate.json"):
                    if (stage / name).exists():
                        (stage / name).rename(failed / name)
                failed.rename(out)
            result["artifacts"] = {k: str(out / Path(v).name) for k, v in result["artifacts"].items()
                                   if (out / Path(v).name).exists()}
    except (OSError, ValueError, csv.Error) as exc:
        result = {"ok": False, "failures": [str(exc)], "artifacts": {}}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for msg in result.get("failures", []):
            print(f"[FAIL] {msg}")
        for key, reason in result.get("gatesSkipped", {}).items():
            print(f"[SKIPPED] {key}: {reason}")
        print(f"Executed checks: {'PASS' if result['ok'] else 'FAIL'}")
    return int(not result["ok"])


def run_checks(args, out_dir: Path, provided: dict) -> dict:
    spec_obj = read_config(args.spec, ("mechanical_and_stackup", "project"))
    mech = spec_obj.get("mechanical_and_stackup") or {}
    layers = int(mech.get("copper_layers") or 4)
    w_mm = mech.get("width_mm")
    h_mm = mech.get("height_mm")
    snapshot = read_config(args.snapshot, ()) if args.snapshot else {}
    if args.placement:
        read_config(args.placement, ())

    # Use the same detailed checks and bound report as a manual offline review.
    cmd = [sys.executable, str(SCRIPTS_DIR / "run_gate.py"), "--skip-online-stock", "--layers", str(layers),
           "--emit-jlc-dir", "jlc_smt", "--write-json", "gate.json", "--json"]
    for role in ("spec", "gerber", "bom", "pnp", "net", "snapshot"):
        if getattr(args, role):
            cmd.extend(["--" + role, str(getattr(args, role).resolve())])
    if args.strict_warnings:
        cmd.append("--strict-warnings")
    proc = subprocess.run(cmd, cwd=out_dir, capture_output=True,
                          env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    if not proc.stdout:
        raise ValueError(proc.stderr.decode("utf-8", "replace").strip() or "No gate report")
    gate = json.loads(proc.stdout)
    if not gate.get("gates"):
        raise ValueError(" | ".join(gate.get("failures", [])) or "No checks executed")
    all_ok = proc.returncode == 0 and gate["ok"]
    skipped = gate["gatesSkipped"].copy()
    if not args.placement:
        skipped["placement"] = "No placement plan for edge and courtyard checks"
    if not snapshot.get("netTrackStats"):
        skipped["pdn_thermal"] = "Requires --snapshot with netTrackStats"
    checks: list[dict] = []
    artifacts = {"gateJson": str(out_dir / "gate.json"), "jlcSmtDir": str(out_dir / "jlc_smt")}
    for name, data in gate["gates"].items():
        notes = data.get("failures") or data.get("violations") or data.get("warnings") or []
        checks.append({"check": name, "ok": data["ok"], "summary": " / ".join(map(str, notes)) or "Checked"})

    def record(name: str, script: str, sargs: list[str]) -> None:
        nonlocal all_ok
        ok, log = _run(script, sargs)
        lines = [line.strip() for line in log.splitlines() if line.strip()]
        summary = next((line for line in lines if "[FAIL]" in line), lines[0] if lines else "")
        checks.append({"check": name, "ok": ok, "summary": summary.replace(str(out_dir), ".")})
        all_ok = all_ok and ok

    if snapshot.get("netTrackStats"):
        record("5. PDN IR-Drop & Thermal-Via Audit", "pcb_pdn_thermal.py",
               ["audit", "--spec", str(args.spec), "--snapshot", str(args.snapshot)])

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

    if all_ok:
        gerber = out_dir / "Gerber.zip"
        shutil.copyfile(args.gerber, gerber)
        artifacts["gerberZip"] = str(gerber)
        folder = audit_fab_package(out_dir, layers=layers)
        issues = list(folder["issues"])
        if any(fingerprint(path) != digest for path, digest in provided.items()):
            issues.append("An input changed during sign-off")
        if fingerprint(gerber) != provided[args.gerber]:
            issues.append("Gerber copy differs from the reviewed export")
        for name, path in artifacts.items():
            if not Path(path).exists():
                issues.append(f"No output for {name}")
        all_ok = not issues
        checks.append({"check": "Handover folder", "ok": all_ok, "summary": " / ".join(issues) or "Checked"})

    # 12. Write unified PCB_SIGNOFF_REPORT.md
    proj_name = (spec_obj.get("project") or {}).get("friendly_name") or args.gerber.stem
    report_md = out_dir / "PCB_SIGNOFF_REPORT.md"
    lines = [
        f"# PCB Manufacturing Sign-Off Report — {proj_name}",
        "",
        f"- **Overall Sign-Off Result**: **{'PASS (EXECUTED CHECKS ONLY)' if all_ok else 'FAIL (FIX BEFORE ORDER)'}**",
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
    lines.extend(["", "## Skipped checks", ""])
    lines.extend(f"- {name} — {reason}" for name, reason in skipped.items())
    lines.extend(["", "## Retained files", ""])
    retained = artifacts if all_ok else {"gateJson": artifacts["gateJson"]}
    lines.extend(f"- {Path(path).name}" for path in retained.values() if Path(path).exists())
    lines.extend(["", "Review live DRC, unconnected nets, assembly polarity and stock before ordering.", ""])
    report_md.write_text("\n".join(lines), encoding="utf-8")
    artifacts["signoffReportMd"] = str(report_md)

    res = {
        "ok": all_ok,
        "project": proj_name,
        "checksPassed": sum(1 for c in checks if c["ok"]),
        "totalChecks": len(checks),
        "checks": checks,
        "gatesSkipped": skipped,
        "failures": [c["summary"] for c in checks if not c["ok"]],
        "artifacts": artifacts,
    }
    return res


if __name__ == "__main__":
    sys.exit(main())
