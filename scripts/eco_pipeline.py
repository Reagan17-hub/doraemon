#!/usr/bin/env python3
"""
eco_pipeline.py - One-shot Mode B Incremental ECO Plan & Closed-Loop Verify Orchestrator (`eda_skill.py eco-run`).

Two turnkey subcommands for surgical, zero-regression hardware ECOs:
  1. `plan`   Compares `before_plan.json` vs `after_plan.json` against `design_lock.json`,
              `before.net`, and `before_pcb_snapshot.json` in one shot:
                - Compiles `sch_eco.json` (`sch_plan_diff.py`, fails fast with exit 2 on lock conflict)
                - Computes netlist blast radius & `pcb_unlock.json` (`eco_planner.py plan`)
                - Finds collision-free PCB slots for every newly added component (`pcb_freezone_finder.py`)
                - Emits `ECO_EXECUTION_PLAN.md` with pre-filled `lceda-pro invoke` commands
  2. `verify` Executes closed-loop Mode B ECO sign-off on exported post-ECO artifacts:
                - Unique ID preservation (`eco_planner.py check-uids`)
                - Netlist ECO diff & locked-net protection (`netlist_audit.py`)
                - Locked PCB constraint guard (`lock_diff_guard.py`)
                - Visual before/after PCB placement overlay (`eco_visual_diff.py` -> `eco_visual_diff.html`)
                - Optional Gerber copper/outline visual diff (`gerber_diff.py` -> `gerber_diff.html`)
                - Optional power/thermal/BOM metric delta (`spec_budget_audit.py --before/--spec`)
                - Emits unified `ECO_SIGNOFF_REPORT.md`

Usage:
  python scripts/eco_pipeline.py plan --before-plan P1_v1.json --after-plan P1_v2.json \
    --before-net V1.net --lock design_lock.json --before-snapshot snap_v1.json --out-dir eco_plan/
  python scripts/eco_pipeline.py verify --before-net V1.net --after-net V2.net --lock design_lock.json \
    --before-snapshot snap_v1.json --after-snapshot snap_v2.json --out-dir eco_verify/
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent


def _run(script: str, args: list[str]) -> tuple[int, str]:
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
    return proc.returncode, out


def run_plan(args: argparse.Namespace) -> int:
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    sch_eco_path = out_dir / "sch_eco.json"
    rc_diff, out_diff = _run("sch_plan_diff.py", [
        "--before", str(args.before_plan),
        "--after", str(args.after_plan),
        "--lock", str(args.lock),
        "--out-eco", str(sch_eco_path),
        "--json",
    ])
    if rc_diff != 0:
        if not args.json:
            print(f"[LOCK CONFLICT] sch_plan_diff.py exited {rc_diff}:\n{out_diff}", file=sys.stderr)
        else:
            print(json.dumps({"ok": False, "stage": "sch_plan_diff", "exitCode": rc_diff, "detail": out_diff}, indent=2))
        return rc_diff

    diff_data = json.loads(out_diff)
    eco_patch = diff_data["ecoPatch"]
    summary = diff_data["summary"]

    touched = [r["designator"] for r in eco_patch.get("replace") or []] + list(eco_patch.get("removeDesignators") or [])
    added = [c["designator"] for c in eco_patch.get("addComponents") or []]
    added_nets = sorted({c.get("net") for c in (eco_patch.get("addConnections") or []) if c.get("net")})

    # 2. Blast-radius & __ECO_UNLOCK__ via eco_planner.py
    ep_args = ["plan", "--net", str(args.before_net), "--lock", str(args.lock), "--json"]
    if touched:
        ep_args.extend(["--touch-components", *touched])
    if added:
        ep_args.extend(["--add-components", *added])
    if added_nets:
        ep_args.extend(["--add-nets", *added_nets])
    rc_ep, out_ep = _run("eco_planner.py", ep_args)
    if rc_ep != 0:
        if not args.json:
            print(f"[LOCK CONFLICT] eco_planner.py exited {rc_ep}:\n{out_ep}", file=sys.stderr)
        else:
            print(json.dumps({"ok": False, "stage": "eco_planner", "exitCode": rc_ep, "detail": out_ep}, indent=2))
        return rc_ep

    ep_data = json.loads(out_ep)
    pcb_unlock_path = out_dir / "pcb_unlock.json"
    unlock_cfg = ep_data.get("pcbUnlockConfig") or {
        "designators": sorted(set(touched + added)),
        "nets": added_nets,
    }
    pcb_unlock_path.write_text(json.dumps(unlock_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 3. Free-zone PCB placement slots for newly added components
    freezones: dict = {}
    if added and args.before_snapshot and args.before_snapshot.exists():
        fz_args = [
            "--snapshot", str(args.before_snapshot),
            "--layer", args.layer,
            "--need-w", str(args.need_w_mm),
            "--need-h", str(args.need_h_mm),
            "--count", str(max(len(added), 3)),
            "--json",
        ]
        if args.near:
            fz_args.extend(["--near", args.near])
        rc_fz, out_fz = _run("pcb_freezone_finder.py", fz_args)
        if rc_fz == 0 and out_fz.strip():
            freezones = json.loads(out_fz)
            (out_dir / "eco_freezones.json").write_text(json.dumps(freezones, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 4. Write ECO_EXECUTION_PLAN.md
    plan_md = out_dir / "ECO_EXECUTION_PLAN.md"
    md_lines = [
        f"# Mode B ECO Execution Plan — {summary['pageName']}",
        "",
        f"- **Lock Conflict Check**: **CLEAN (0 locked constraints violated)**",
        f"- **Replace (UID-preserving)**: {summary['replaceCount']} (`{', '.join(r['designator'] for r in eco_patch['replace']) or 'None'}`)",
        f"- **Add Components**: {summary['addComponentCount']} (`{', '.join(added) or 'None'}`)",
        f"- **Remove Components**: {summary['removeComponentCount']} (`{', '.join(eco_patch['removeDesignators']) or 'None'}`)",
        f"- **Added Connections / Buses**: +{summary['addConnectionCount']} wires, +{summary['addBusCount']} buses",
        f"- **PCB Unlock Scope**: `{pcb_unlock_path.name}` ({len(unlock_cfg.get('designators', []))} parts, {len(unlock_cfg.get('nets', []))} nets)",
        "",
        "## Exact Surgical Execution Sequence (`lceda-pro`)",
        "",
        "```powershell",
        f"# 1. Surgical schematic ECO (preserves Unique IDs + 1.5s settle)",
        f"python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/apply_sch_eco.js --config-var __SCH_ECO__ --config-file {sch_eco_path.name}",
        "# 2. Lock all unaffected PCB components, tracks & vias before importChanges",
        f"python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/apply_pcb_locks.js --config-var __ECO_UNLOCK__ --config-file {pcb_unlock_path.name}",
        "# 3. Sync changes, place added footprints in eco_freezones.json slots, re-route KEEP & export",
        "```",
        "",
    ]
    plan_md.write_text("\n".join(md_lines), encoding="utf-8")

    res = {
        "ok": True,
        "mode": "plan",
        "summary": summary,
        "artifacts": {
            "schEcoJson": str(sch_eco_path),
            "pcbUnlockJson": str(pcb_unlock_path),
            "executionPlanMd": str(plan_md),
            **({"freezonesJson": str(out_dir / "eco_freezones.json")} if freezones else {}),
        },
    }
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"=== ECO PLAN CLEAN -> {plan_md} (replace={summary['replaceCount']}, add={summary['addComponentCount']}, remove={summary['removeComponentCount']}) ===")
    return 0


def run_verify(args: argparse.Namespace) -> int:
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    lock_data = json.loads(args.lock.read_text(encoding="utf-8-sig"))
    locked_nets = lock_data.get("locked_nets") or []

    checks: list[dict] = []
    artifacts: dict[str, str] = {}
    all_ok = True

    def record(name: str, script: str, sargs: list[str]) -> bool:
        nonlocal all_ok
        rc, out = _run(script, sargs)
        ok = rc == 0
        if not ok:
            all_ok = False
        first = next((ln.strip() for ln in out.splitlines() if ln.strip()), "")
        checks.append({"check": name, "ok": ok, "summary": first})
        if not args.json:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {first[:105]}")
        return ok

    if not args.json:
        print(f"=== Mode B ECO Closed-Loop Verification -> {out_dir} ===")

    if args.before_manifest and args.after_manifest:
        record("1. Unique ID Preservation Guard", "eco_planner.py", [
            "check-uids", "--before", str(args.before_manifest), "--after", str(args.after_manifest),
        ])

    n_args = ["--before", str(args.before_net), "--after", str(args.after_net)]
    if locked_nets:
        n_args.extend(["--locked-net", *locked_nets])
    record("2. Netlist ECO Diff & Locked Nets", "netlist_audit.py", n_args)

    record("3. Locked PCB Constraint Guard", "lock_diff_guard.py", [
        "--lock", str(args.lock), "--snapshot", str(args.after_snapshot),
    ])

    eco_html = out_dir / "eco_visual_diff.html"
    record("4. Visual PCB Placement Displacement Diff", "eco_visual_diff.py", [
        "--before-snapshot", str(args.before_snapshot),
        "--after-snapshot", str(args.after_snapshot),
        "--lock", str(args.lock),
        "--out-html", str(eco_html),
    ])
    artifacts["ecoVisualDiffHtml"] = str(eco_html)

    if args.before_gerber and args.after_gerber:
        gdiff_html = out_dir / "gerber_diff.html"
        record("5. Gerber Copper & Outline Visual Diff", "gerber_diff.py", [
            "--before", str(args.before_gerber),
            "--after", str(args.after_gerber),
            "--out-html", str(gdiff_html),
        ])
        artifacts["gerberDiffHtml"] = str(gdiff_html)

    if args.before_spec and args.after_spec:
        record("6. Key Metric & Budget Regression", "spec_budget_audit.py", [
            "--before", str(args.before_spec), "--spec", str(args.after_spec),
        ])

    report_md = out_dir / "ECO_SIGNOFF_REPORT.md"
    lines = [
        "# Mode B ECO Closed-Loop Sign-Off Report",
        "",
        f"- **Overall ECO Status**: **{'PASS (0 REGRESSIONS)' if all_ok else 'FAIL (REGRESSION DETECTED)'}**",
        f"- **Gates Passed**: {sum(1 for c in checks if c['ok'])}/{len(checks)}",
        "",
        "| Gate | Status | Summary |",
        "| --- | --- | --- |",
    ]
    for c in checks:
        lines.append(f"| {c['check']} | **{'PASS' if c['ok'] else 'FAIL'}** | `{c['summary'].replace('|', '/')}` |")
    lines.append("")
    report_md.write_text("\n".join(lines), encoding="utf-8")
    artifacts["signoffReportMd"] = str(report_md)

    res = {
        "ok": all_ok,
        "mode": "verify",
        "checksPassed": sum(1 for c in checks if c["ok"]),
        "totalChecks": len(checks),
        "checks": checks,
        "artifacts": artifacts,
    }
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"=== ECO VERIFY: {'PASS' if all_ok else 'FAIL'} ({res['checksPassed']}/{res['totalChecks']}) -> {report_md} ===")
    return 0 if all_ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="One-shot Mode B ECO Plan & Closed-Loop Verify Orchestrator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_pl = sub.add_parser("plan", help="Compile sch_eco.json, pcb_unlock.json, freezones & execution plan")
    p_pl.add_argument("--before-plan", type=Path, required=True)
    p_pl.add_argument("--after-plan", type=Path, required=True)
    p_pl.add_argument("--before-net", type=Path, required=True)
    p_pl.add_argument("--lock", type=Path, required=True)
    p_pl.add_argument("--before-snapshot", type=Path)
    p_pl.add_argument("--layer", choices=["Top", "Bottom"], default="Bottom")
    p_pl.add_argument("--need-w-mm", type=float, default=6.0)
    p_pl.add_argument("--need-h-mm", type=float, default=6.0)
    p_pl.add_argument("--near", help="Optional anchor component designator for freezone proximity")
    p_pl.add_argument("--out-dir", type=Path, required=True)
    p_pl.add_argument("--json", action="store_true")

    p_vf = sub.add_parser("verify", help="Run closed-loop ECO regression verification & emit sign-off report")
    p_vf.add_argument("--before-net", type=Path, required=True)
    p_vf.add_argument("--after-net", type=Path, required=True)
    p_vf.add_argument("--lock", type=Path, required=True)
    p_vf.add_argument("--before-snapshot", type=Path, required=True)
    p_vf.add_argument("--after-snapshot", type=Path, required=True)
    p_vf.add_argument("--before-manifest", type=Path)
    p_vf.add_argument("--after-manifest", type=Path)
    p_vf.add_argument("--before-gerber", type=Path)
    p_vf.add_argument("--after-gerber", type=Path)
    p_vf.add_argument("--before-spec", type=Path)
    p_vf.add_argument("--after-spec", type=Path)
    p_vf.add_argument("--out-dir", type=Path, required=True)
    p_vf.add_argument("--json", action="store_true")

    args = ap.parse_args()
    return run_plan(args) if args.cmd == "plan" else run_verify(args)


if __name__ == "__main__":
    sys.exit(main())
