#!/usr/bin/env python3
"""
project_audit.py - Unified Pre-Fab Hardware Project Completeness & Engineering Sign-Off Auditor (`eda_skill.py audit-project`).

Inspects a hardware project directory (e.g. produced by `concept_pipeline.py` or `examples/esp32-s3-epaper/`):
  1. Verifies deliverable completeness across 13 core engineering artifacts (40 points).
  2. Runs 5 live engineering audits in UTF-8 subprocesses (60 points):
       - spec_budget_audit.py  (power, thermal & crystal budget)
       - pinmux_audit.py       (MCU pin-mux & bus completeness)
       - power_tree_audit.py   (cascaded DAG current, dropout & Tj)
       - emc_esd_audit.py      (ESD/TVS, flyback, stackup & IPC-2221B)
       - reliability_audit.py  (MLCC derating & Telcordia FIT/MTBF)
  3. Computes a 0-100 Pre-Fab Maturity Score (A+/A/B/C/F) and optional `PROJECT_AUDIT_CERTIFICATE.md`.

Usage:
  python scripts/project_audit.py --project-dir examples/esp32-s3-epaper --out-md PROJECT_AUDIT_CERTIFICATE.md
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from draft_inventory import HANDOFF_FILES, completed, inspect_draft, read_record

SCRIPTS_DIR = Path(__file__).resolve().parent


def draft_files(root):
    paths = [root / f for f in ("design_spec.json", "pre_eda.net", "pre_eda_bom.csv", "pcb_placement_plan.json")]
    paths += sorted((root / "sch_plans").glob("*_plan.json"))
    paths += [root / f for f in ("parts_geom.json", "design_lock.json", *HANDOFF_FILES) if (root / f).is_file()]
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def draft_status(root):
    """Ignore stale or incomplete connectivity evidence even when it used to pass."""
    path = root / "connectivity_review.json"
    status = {"state": "unverified", "checks": 0, "blocking": [], "warnings": [], "issues": []}
    if not path.exists():
        return status
    try:
        if completed(root) and not inspect_draft(root)["ok"]:
            return status
        review = read_record(path)
        gates = review["gates"]
        expected = {"netlist_audit", "erc_topology_audit", "dft_bringup_audit", "cross_artifact_sync", "sch_part_check"}
        if not expected.issubset(gates) or review.get("reviewedFiles") != draft_files(root):
            return status
        blocking = [k for k, g in gates.items() if g.get("ok") is not True]
        if not isinstance(review.get("ok"), bool) or review["ok"] == bool(blocking):
            return status
        warnings = [str(w) for g in gates.values() for w in g.get("warnings") or []]
        issues = [str(f) for g in gates.values() for f in g.get("failures") or []]
        status.update(state="blocked" if blocking else "review" if warnings else "passed",
                      checks=len(gates), blocking=blocking, warnings=warnings, issues=issues)
        coverage = review.get("coverage") or {}
        if coverage.get("reviewedFiles") == review.get("reviewedFiles"):
            status["coverage"] = coverage
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        pass
    return status


def _run_py(script: str, args: list[str]) -> tuple[bool, str]:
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
    first = next((ln.strip() for ln in out.splitlines() if ln.strip()), "")
    return proc.returncode == 0, first


def audit_project(project_dir: Path, min_score: int = 80) -> dict:
    root = project_dir.resolve()
    spec_p = root / "design_spec.json"
    bom_p = root / "pre_eda_bom.csv"
    plans = sorted((root / "sch_plans").glob("*_plan.json")) if (root / "sch_plans").exists() else []

    # 1. Artifact Completeness Matrix (13 items -> 40 points)
    artifact_checks = [
        ("design_spec.json", spec_p.exists() and spec_p.stat().st_size > 10),
        ("sch_plans/*_plan.json", len(plans) >= 1),
        ("pre_eda_bom.csv", bom_p.exists() and bom_p.stat().st_size > 10),
        ("pcb_placement_plan.json", (root / "pcb_placement_plan.json").exists()),
        ("board_mech.dxf", (root / "board_mech.dxf").exists()),
        ("enclosure.scad", (root / "enclosure.scad").exists()),
        ("ibom.html", (root / "ibom.html").exists()),
        ("hardware_portal.html", (root / "hardware_portal.html").exists()),
        ("FAB_SPEC_NOTES.md", (root / "FAB_SPEC_NOTES.md").exists()),
        ("BRINGUP_TEST_PLAN.md", (root / "BRINGUP_TEST_PLAN.md").exists()),
        ("HARNESS_SPEC.md", (root / "HARNESS_SPEC.md").exists()),
        ("PCBA_QUOTE_ESTIMATE.md", (root / "PCBA_QUOTE_ESTIMATE.md").exists()),
        ("board_pins.h", (root / "board_pins.h").exists() or (root / "firmware" / "board_pins.h").exists()),
    ]
    present_cnt = sum(1 for _, ok in artifact_checks if ok)
    missing_artifacts = [name for name, ok in artifact_checks if not ok]
    artifact_score = round(40.0 * present_cnt / len(artifact_checks), 1)

    # 2. Live Engineering Gates (5 gates x 12 pts = 60 points)
    gates: list[dict] = []
    if spec_p.exists():
        gate_defs = [
            ("Spec & Power/Thermal Budget", "spec_budget_audit.py", ["--spec", str(spec_p)]),
            ("MCU Pin-Mux & Bus Completeness", "pinmux_audit.py", ["--spec", str(spec_p)]),
            ("Power Distribution Tree DAG", "power_tree_audit.py", ["--spec", str(spec_p)]),
            ("EMC, ESD & Safety Clearance", "emc_esd_audit.py", ["audit", "--spec", str(spec_p), *(["--plans", *[str(p) for p in plans]] if plans else [])]),
            ("Derating & FIT/MTBF Reliability", "reliability_audit.py", ["--spec", str(spec_p), *(["--bom", str(bom_p)] if bom_p.exists() else [])]),
        ]
        for label, sc, argv in gate_defs:
            ok, msg = _run_py(sc, argv)
            gates.append({"gate": label, "script": sc, "ok": ok, "summary": msg})
    else:
        gates.append({"gate": "Spec Presence", "script": "design_spec.json", "ok": False, "summary": "Missing design_spec.json"})

    gates_passed = sum(1 for g in gates if g["ok"])
    gate_score = round(60.0 * gates_passed / max(1, len(gates)), 1)
    total_score = int(round(artifact_score + gate_score))
    grade = "A+" if total_score >= 95 else ("A" if total_score >= 90 else ("B" if total_score >= 80 else ("C" if total_score >= 70 else "F")))

    all_gates_ok = all(g["ok"] for g in gates)
    inventory = None
    try:
        if completed(root):
            inventory = inspect_draft(root)
    except (OSError, ValueError) as exc:
        inventory = {"ok": False, "failures": [str(exc)]}
    passed = all_gates_ok and total_score >= min_score and (not inventory or inventory["ok"])

    proj_name = root.name
    if spec_p.exists():
        try:
            proj_name = (json.loads(spec_p.read_text(encoding="utf-8-sig")).get("project") or {}).get("friendly_name") or root.name
        except Exception:
            pass

    return {
        "ok": passed,
        "connectivity": draft_status(root),
        "inventory": inventory,
        "project": proj_name,
        "projectDir": str(root),
        "score": total_score,
        "grade": grade,
        "minScore": min_score,
        "artifactScore": artifact_score,
        "gateScore": gate_score,
        "artifactsPresent": present_cnt,
        "artifactsTotal": len(artifact_checks),
        "missingArtifacts": missing_artifacts,
        "gatesPassed": gates_passed,
        "gatesTotal": len(gates),
        "gates": gates,
    }


def render_markdown(res: dict) -> str:
    coverage = res["connectivity"].get("coverage")
    lines = [
        f"# Pre-EDA Project Completeness — {res['project']}",
        "",
        "This score covers draft artifacts and the five checks below. Review connectivity, DRC and fabrication exports separately.",
        "",
        f"- **Connectivity** — {res['connectivity']['state'].upper()} · {len(res['connectivity']['warnings'])} warning(s)",
        f"- **Draft completeness** — **{'PASS' if res['ok'] else 'FAIL'}** · **`{res['score']} / 100` (Grade `{res['grade']}`)**",
        f"- **Artifact Completeness**: `{res['artifactsPresent']}/{res['artifactsTotal']}` (`{res['artifactScore']}/40 pts`)",
        f"- **Offline engineering checks** — `{res['gatesPassed']}/{res['gatesTotal']}` (`{res['gateScore']}/60 pts`)",
        "",
        "## Offline engineering checks",
        "",
        "| Gate | Script | Status | Summary |",
        "| --- | --- | --- | --- |",
    ]
    for g in res["gates"]:
        lines.append(f"| {g['gate']} | `{g['script']}` | **{'PASS' if g['ok'] else 'FAIL'}** | {g['summary']} |")

    if res.get("inventory"):
        lines.extend(["", "## Draft file integrity", ""])
        failures = res["inventory"]["failures"]
        lines.extend(f"- {m}" for m in failures or ["All inventoried files match."])
    if coverage:
        lines.extend(["", "## Generated file review", "",
                      f"- {len(coverage.get('matchedDeliverables', []))} files matched the editable design."])
        lines.extend(f"- File or design issue · {item}" for item in coverage.get("artifactIssues", []))
        lines.extend(f"- Review before handoff · {item}" for item in coverage.get("reviewItems", []))
    if res["missingArtifacts"]:
        lines.extend(["", "## Missing Deliverables", ""])
        lines.extend(f"- `{m}`" for m in res["missingArtifacts"])
    else:
        lines.extend(["", "## Missing Deliverables", "", "- None — all 13 pre-fab engineering deliverables are present."])
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit a hardware project directory for completeness & live engineering gates.")
    ap.add_argument("--project-dir", type=Path, required=True, help="Hardware project directory to audit")
    ap.add_argument("--min-score", type=int, default=80, help="Minimum passing score 0-100 (default: 80)")
    ap.add_argument("--out-md", type=Path, help="Optional Markdown certificate output path")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    res = audit_project(args.project_dir, min_score=args.min_score)
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_markdown(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[PROJECT-AUDIT] {'PASS' if res['ok'] else 'FAIL'} | {res['project']} "
            f"| Score={res['score']}/100 ({res['grade']}) "
            f"| Artifacts={res['artifactsPresent']}/{res['artifactsTotal']} "
            f"| Gates={res['gatesPassed']}/{res['gatesTotal']}"
        )
        for g in res["gates"]:
            print(f"  [{'PASS' if g['ok'] else 'FAIL'}] {g['gate']:34s} {g['summary']}")
        for failure in (res.get("inventory") or {}).get("failures", []):
            print(f"  [FAIL] Draft inventory: {failure}")
        if res["missingArtifacts"]:
            print(f"  [MISSING] {', '.join(res['missingArtifacts'])}")

    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
