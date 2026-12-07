#!/usr/bin/env python3
"""
live_eda_orchestrator.py - Self-Healing End-to-End EasyEDA Pro (`lceda-pro`) Orchestrator (`eda_skill.py live-run`).

Chains schematic build, intra-module real-wire verification/repair, PCB placement, critical-net pre-routing,
2L/4L autorouting, real copper pouring, and fab export with automatic bounded self-healing retries:
  - Schematic loop: `build_sch_sheet.js` -> `sch_intra_module_wire_audit.js`
      (if disconnected islands -> auto-runs `sch_auto_wire_intra_module.js` + `sch_erc_auto_fix.js` & retries)
  - PCB loop: `create_pcb_outline.js` -> `apply_pcb_placement.js` -> [`pcb_route_critical_nets.js`] ->
      `pcb_autoroute_clean.js` -> `pcb_pour_planes.js` -> `audit_pcb_rules.js`
      (if ratlines > 0 -> `pcb_stitch_islands.js`; if DRC > 0 -> `pcb_clean_drc.js` & retries up to --max-retries)
  - Supports `--dry-run` to emit the full deterministic execution & self-healing DAG plan without a live session.

Usage:
  python scripts/live_eda_orchestrator.py --stage all --spec design_spec.json --sch-plan sch_plans/P1_plan.json --pcb-place pcb_placement_plan.json --dry-run --out-report LIVE_RUN_PLAN.md
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
EDA_DIR = SCRIPTS_DIR / "eda"


def _invoke_js(session: str, script_name: str, cfg_var: str | None = None, cfg_file: str | None = None, cfg_json: str | None = None, dry_run: bool = False) -> dict:
    cmd = [sys.executable, str(SCRIPTS_DIR / "eda_invoke.py"), "run", "--session", session, "--script", str(EDA_DIR / script_name)]
    if cfg_var and cfg_file:
        cmd.extend(["--config-var", cfg_var, "--config-file", cfg_file])
    elif cfg_var and cfg_json:
        cmd.extend(["--config-var", cfg_var, "--config-json", cfg_json])
    if dry_run:
        return {"ok": True, "dryRun": True, "script": script_name, "cmd": " ".join(cmd)}
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    parsed = {}
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                parsed = json.loads(line)
                break
            except Exception:
                pass
    return {
        "ok": proc.returncode == 0 and parsed.get("ok", True) is not False,
        "returncode": proc.returncode,
        "script": script_name,
        "result": parsed,
        "stderr": proc.stderr.strip()[:300],
    }


def run_orchestration(args: argparse.Namespace) -> dict:
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig")) if args.spec and Path(args.spec).exists() else {}
    mech = spec.get("mechanical_and_stackup") or {}
    layers = int(args.layers or mech.get("layers") or 4)
    in1_net = args.in1_net or "GND"
    in2_net = args.in2_net or ("5V" if any("5V" in str(r.get("net", "")).upper() for r in ((spec.get("power_budget") or {}).get("rails") or [])) else "3V3")
    session = args.session or "DRY_RUN_SESSION"

    steps: list[dict] = []
    heals_triggered: list[str] = []

    def rec(phase: str, res: dict) -> dict:
        steps.append({"phase": phase, **res})
        return res

    # 1. Schematic Build + Intra-Module Real-Wire Self-Heal Loop
    if args.stage in ("sch", "all"):
        if args.sch_plan:
            rec("sch:build", _invoke_js(session, "build_sch_sheet.js", "__SCH_PLAN__", cfg_file=args.sch_plan, dry_run=args.dry_run))
        for attempt in range(1, args.max_retries + 1):
            aud = rec(f"sch:wire_audit#{attempt}", _invoke_js(session, "sch_intra_module_wire_audit.js", dry_run=args.dry_run))
            if aud["ok"]:
                break
            heals_triggered.append(f"sch:auto_wire_intra_module(attempt={attempt})")
            rec(f"sch:heal_wire#{attempt}", _invoke_js(session, "sch_auto_wire_intra_module.js", dry_run=args.dry_run))
            rec(f"sch:heal_erc#{attempt}", _invoke_js(session, "sch_erc_auto_fix.js", dry_run=args.dry_run))
        rec("sch:export_audit", _invoke_js(session, "export_sch_audit.js", dry_run=args.dry_run))

    # 2. PCB Layout, Real Routing, Real Pour + DRC/Ratline Self-Heal Loop
    if args.stage in ("pcb", "all"):
        if args.spec:
            rec("pcb:outline", _invoke_js(session, "create_pcb_outline.js", "__BOARD_SPEC__", cfg_file=args.spec, dry_run=args.dry_run))
        if args.pcb_place:
            rec("pcb:place", _invoke_js(session, "apply_pcb_placement.js", "__PCB_PLACE__", cfg_file=args.pcb_place, dry_run=args.dry_run))
        if args.crit_routes:
            rec("pcb:crit_route", _invoke_js(session, "pcb_route_critical_nets.js", "__CRIT_ROUTES__", cfg_file=args.crit_routes, dry_run=args.dry_run))

        route_cfg = json.dumps({"targetLayers": layers, "in1Net": in1_net, "in2Net": in2_net})
        rec("pcb:autoroute", _invoke_js(session, "pcb_autoroute_clean.js", "__ROUTE_CFG__", cfg_json=route_cfg, dry_run=args.dry_run))
        pour_cfg = json.dumps({"layers": layers, "in1Net": in1_net, "in2Net": in2_net, "outerGndPour": True})
        rec("pcb:pour", _invoke_js(session, "pcb_pour_planes.js", "__POUR_CFG__", cfg_json=pour_cfg, dry_run=args.dry_run))

        for attempt in range(1, args.max_retries + 1):
            aud = rec(f"pcb:rule_audit#{attempt}", _invoke_js(session, "audit_pcb_rules.js", dry_run=args.dry_run))
            if aud["ok"]:
                break
            res_body = aud.get("result") or {}
            if (res_body.get("ratlinesCount") or 0) > 0:
                heals_triggered.append(f"pcb:stitch_islands(attempt={attempt})")
                rec(f"pcb:heal_stitch#{attempt}", _invoke_js(session, "pcb_stitch_islands.js", "__STITCH_CFG__", cfg_json=json.dumps({"nets": [in1_net, in2_net]}), dry_run=args.dry_run))
            if (res_body.get("drc", {}).get("totalCount") or 0) > 0:
                heals_triggered.append(f"pcb:clean_drc(attempt={attempt})")
                rec(f"pcb:heal_drc#{attempt}", _invoke_js(session, "pcb_clean_drc.js", dry_run=args.dry_run))
            rec(f"pcb:repour#{attempt}", _invoke_js(session, "pcb_pour_planes.js", "__POUR_CFG__", cfg_json=pour_cfg, dry_run=args.dry_run))

        rec("pcb:snapshot", _invoke_js(session, "snapshot_pcb.js", dry_run=args.dry_run))
        rec("pcb:export_fab", _invoke_js(session, "export_fab_bundle.js", "__FAB_CFG__", cfg_json=json.dumps({"prefix": args.prefix}), dry_run=args.dry_run))

    all_ok = all(s["ok"] for s in steps) if steps else False
    return {
        "passed": all_ok,
        "dryRun": args.dry_run,
        "stage": args.stage,
        "layers": layers,
        "totalSteps": len(steps),
        "healsTriggered": heals_triggered,
        "steps": steps,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Self-healing end-to-end EasyEDA Pro live orchestrator")
    ap.add_argument("--stage", choices=("sch", "pcb", "all"), default="all", help="Execution stage (default: all)")
    ap.add_argument("--session", default="", help="Active lceda-pro session ID (optional in --dry-run)")
    ap.add_argument("--spec", default="", help="Path to design_spec.json")
    ap.add_argument("--sch-plan", default="", help="Path to sch_page_plan.json")
    ap.add_argument("--pcb-place", default="", help="Path to pcb_placement_plan.json")
    ap.add_argument("--crit-routes", default="", help="Optional critical routes JSON for pcb_route_critical_nets.js")
    ap.add_argument("--layers", type=int, default=0, help="Override copper layers (2 or 4)")
    ap.add_argument("--in1-net", default="GND", help="4L In1 plane net (default: GND)")
    ap.add_argument("--in2-net", default="", help="4L In2 plane net (auto-inferred if omitted)")
    ap.add_argument("--prefix", default="V1", help="Export file prefix (default: V1)")
    ap.add_argument("--max-retries", type=int, default=3, help="Max self-healing retry iterations (default: 3)")
    ap.add_argument("--dry-run", action="store_true", help="Emit deterministic self-healing execution plan without invoking live EDA")
    ap.add_argument("--out-report", type=Path, default=None, help="Optional Markdown execution report path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not args.dry_run and not args.session:
        print("[FAIL] --session <SID> is required unless --dry-run is set.", file=sys.stderr)
        return 2

    res = run_orchestration(args)
    if args.out_report:
        lines = [
            "# Live EasyEDA Pro Self-Healing Orchestration Report",
            "",
            f"- **Mode**: `{'DRY-RUN PLAN' if res['dryRun'] else 'LIVE EXECUTION'}` | **Stage**: `{res['stage']}` | **Stackup**: `{res['layers']}L` | **Verdict**: **{'PASS' if res['passed'] else 'FAIL'}**",
            f"- **Self-Heals Triggered**: `{len(res['healsTriggered'])}` ({', '.join(res['healsTriggered']) or 'none'})",
            "",
            "| # | Phase | Script | Status |",
            "| ---: | --- | --- | :---: |",
        ]
        for idx, s in enumerate(res["steps"], 1):
            lines.append(f"| {idx} | `{s['phase']}` | `{s['script']}` | **{'PASS' if s['ok'] else 'FAIL'}** |")
        args.out_report.parent.mkdir(parents=True, exist_ok=True)
        args.out_report.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[live-run] {'PASS' if res['passed'] else 'FAIL'} ({'DRY-RUN' if res['dryRun'] else 'LIVE'}, {res['layers']}L) | "
            f"Steps={res['totalSteps']} | Heals={len(res['healsTriggered'])}"
        )
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
