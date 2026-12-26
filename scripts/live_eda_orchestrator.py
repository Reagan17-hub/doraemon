#!/usr/bin/env python3
"""Run EasyEDA Pro stages and recheck bounded repairs in the selected session.

Use an editable project copy for live commands. --dry-run plans the normal path
and its conditional retries without invoking the EDA client.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from eda_invoke import drc_check, ratline_check

SCRIPTS_DIR = Path(__file__).resolve().parent
EDA_DIR = SCRIPTS_DIR / "eda"


def _invoke_js(session, script_name, value_path, cfg_var=None, cfg_file=None, cfg_json=None):
    cmd = [sys.executable, "-X", "utf8", str(SCRIPTS_DIR / "eda_invoke.py"), "run", "--session", session,
           "--script", str(EDA_DIR / script_name), "--json"]
    if cfg_file:
        cmd.extend(["--config-var", cfg_var, "--config-file", str(cfg_file)])
    elif cfg_json is not None:
        cmd.extend(["--config-var", cfg_var, "--config-json", json.dumps(cfg_json)])
    if script_name == "pcb_autoroute_clean.js":
        cmd.extend(["--timeout", "300"])
    if value_path is None:
        cmd.append("--dry-run")
        return {"ok": True, "dryRun": True, "script": script_name, "cmd": subprocess.list2cmdline(cmd)}

    cmd.extend(["--save-value", str(value_path)])
    step = {"ok": False, "script": script_name, "result": {}}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        step["returncode"] = proc.returncode
        step["stderr"] = proc.stderr.strip()[:500]
        summary = json.loads(proc.stdout)
        if not isinstance(summary, dict) or summary.get("transportOk") is not True:
            error = summary.get("error") if isinstance(summary, dict) else None
            raise ValueError(error or "EDA invocation failed or returned no transport status")
        value = json.loads(value_path.read_text(encoding="utf-8-sig"))
        if not isinstance(value, dict) or not value:
            raise ValueError("Expected a nonempty JS result object")
        step["valuePath"] = str(value_path)
        # Keep large files and copper geometry in the evidence, not in the event log.
        step["result"] = {k: v for k, v in value.items() if k not in ("files", "tracks", "vias", "pours")}
        if "files" in value:
            if not isinstance(value["files"], dict):
                raise ValueError("Malformed export file map")
            step["files"] = sorted(value["files"])
        if script_name == "export_fab_bundle.js":
            if step["result"].get("ok") is False:
                raise ValueError(value.get("failures") or value.get("error") or "Fabrication export failed")
            files = value.get("files") or {}
            for suffix in ("_Gerber.zip", "_BOM.csv", "_PickAndPlace.csv"):
                if not any(name.endswith(suffix) and isinstance(meta, dict) and meta.get("data")
                           for name, meta in files.items()):
                    raise ValueError(f"Missing or empty fabrication export: {suffix}")
        if script_name != "snapshot_pcb.js" and not isinstance(value.get("ok"), bool):
            raise ValueError("Missing JS success status")
        if value.get("error") or value.get("errors"):
            raise ValueError(value.get("error") or value["errors"])
        if value.get("ok") is False:
            if proc.returncode != 1 or summary.get("ok") is not False:
                raise ValueError("Inconsistent EDA failure status")
            step["auditFailure"] = script_name in ("audit_pcb_rules.js", "sch_intra_module_wire_audit.js")
            step["error"] = str(value.get("failures") or "JS check failed")
        elif proc.returncode != 0 or summary.get("ok") is not True:
            raise ValueError(summary.get("error") or "EDA command failed")
        else:
            step["ok"] = True
    except (OSError, ValueError) as exc:
        step["error"] = str(exc)
    return step


def _count(value):
    return type(value) is int and value >= 0


def _native_scope(route, layers):
    """Validate the unfiltered routing request echoed by the native script."""
    stack = route.get("stack")
    return (all(isinstance(route.get(k), str) and route[k].strip() for k in ("projectId", "pcbUuid"))
            and _count(route.get("before"))
            and isinstance(stack, list) and len(stack) == layers
            and all(type(n) is int and n > 0 for n in stack)
            and len(set(stack)) == layers and {1, 2}.issubset(stack)
            and route.get("props") == {"cornerStyle": 0, "existingPrimitiveMode": "keep",
                                       "optimization": 1, "layers": [1, 2]})


def _native_complete(route, preview):
    result = route.get("result")
    drc = route.get("drc")
    return (route.get("dryRun", False) is False and route.get("complete") is True
            and all(route.get(k) == preview[k] for k in ("projectId", "pcbUuid", "stack", "props", "before"))
            and isinstance(result, dict) and result.get("success") is True
            and _count(result.get("totalNetsCount")) and result["totalNetsCount"] > 0
            and _count(result.get("successNetsCount")) and result["successNetsCount"] == result["totalNetsCount"]
            and result.get("failedNets") == []
            and ratline_check(route.get("ratlinesRemaining"))["ok"]
            and isinstance(drc, dict) and drc.get("state") == "passed" and "failedItems" in drc
            and drc_check(route, snapshot=True)["ok"])


def _read_config(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data


class StepFailed(Exception):
    """The current EDA step failed. Preserve the trace and stop the stage."""


def run_orchestration(args: argparse.Namespace) -> dict:
    spec = _read_config(args.spec) if args.spec else {}
    mech = spec.get("mechanical_and_stackup", spec)
    if not isinstance(mech, dict):
        raise ValueError("Invalid mechanical_and_stackup")
    if ("copper_layers" in mech and "layers" in mech
            and str(mech["copper_layers"]) != str(mech["layers"])):
        raise ValueError("Conflicting copper_layers and layers in the board specification")
    declared_layers = mech.get("copper_layers", mech.get("layers"))
    if args.create_outline or args.replace_outline:
        if not args.spec or (declared_layers is None and not args.layers):
            raise ValueError("Creating an outline requires --spec and an explicit layer count")
        if args.layers and declared_layers is not None and str(args.layers) != str(declared_layers):
            raise ValueError("--layers conflicts with the outline specification")
    layers = args.layers or (4 if declared_layers is None else declared_layers)
    if str(layers) not in ("2", "4"):
        raise ValueError("The live autorouter supports 2 or 4 copper layers")
    layers = int(layers)
    sch = args.stage in ("sch", "all")
    pcb = args.stage in ("pcb", "all")
    if sch and args.sch_plan:
        _read_config(args.sch_plan)
    if pcb:
        for path in (args.pcb_place, args.crit_routes):
            if path:
                _read_config(path)
    rails = (spec.get("power_budget") or {}).get("rails") or []
    has_5v = any(str(r.get("net", "")).upper().lstrip("+") == "5V" for r in rails)
    in1_net = args.in1_net or "GND"
    in2_net = args.in2_net or ("5V" if has_5v else "3V3")
    session = args.session or "DRY_RUN_SESSION"
    steps = []
    heals = []
    evidence = None
    if not args.dry_run:
        root = args.evidence_dir or (args.out_report.parent if args.out_report else Path.cwd()) / "evidence"
        root.mkdir(parents=True, exist_ok=True)
        evidence = Path(tempfile.mkdtemp(prefix="live-run-", dir=root)).resolve()

    def stop(message):
        steps[-1].update(ok=False, error=message)
        raise StepFailed(f"{steps[-1]['phase']}: {message}")

    def step(phase, script, cfg_var=None, cfg_file=None, cfg_json=None):
        value_path = evidence / f"{len(steps) + 1:03}-{Path(script).stem}.json" if evidence else None
        res = _invoke_js(session, script, value_path, cfg_var, cfg_file, cfg_json)
        steps.append({"phase": phase, **res})
        if not res["ok"] and not res.get("auditFailure"):
            stop(res["error"])
        if phase != "pcb:route_preflight" and res.get("result", {}).get("dryRun"):
            stop("Received a dry-run response instead of a live result")
        return res.get("result", {})

    def schematic():
        if args.sch_plan:
            step("sch:build", "build_sch_sheet.js", "__SCH_PLAN__", args.sch_plan)
        for attempt in range(1, args.max_retries + 2):
            audit = step(f"sch:wire_audit#{attempt}", "sch_intra_module_wire_audit.js")
            if args.dry_run:
                break
            islands = audit.get("disconnectedIslands")
            if not isinstance(islands, list) or audit["ok"] != (not islands):
                stop("Missing or inconsistent disconnected-island findings")
            if not islands:
                break
            if attempt > args.max_retries:
                stop(f"{len(islands)} disconnected islands remain after {args.max_retries} retries")
            heals.append(f"sch:auto_wire_intra_module(attempt={attempt})")
            step(f"sch:heal_wire#{attempt}", "sch_auto_wire_intra_module.js")
        export = step("sch:export_audit", "export_sch_audit.js")
        if args.dry_run:
            return
        if (export.get("drc") or {}).get("passed") is not True or export.get("netlistExported") is not True:
            stop("Schematic DRC or netlist export failed")
        pages = export.get("pages")
        if not pages or len(pages) != export.get("pageCount") or not all(p.get("rendered") is True for p in pages):
            stop("Missing schematic page renders")

    def board():
        scope = {}
        if args.create_outline or args.replace_outline:
            outline = {**mech, "copper_layers": layers, "layers": layers, "replaceExisting": args.replace_outline}
            created = step("pcb:outline", "create_pcb_outline.js", "__BOARD_SPEC__", cfg_json=outline)
            if not args.dry_run and (created.get("outlineCreated") is not True or created.get("copperLayers") != layers):
                stop("Outline creation did not confirm the requested stackup")
        if args.pcb_place:
            step("pcb:place", "apply_pcb_placement.js", "__PCB_PLACE__", args.pcb_place)
        if args.crit_routes:
            step("pcb:crit_route", "pcb_route_critical_nets.js", "__CRIT_ROUTES__", args.crit_routes)
        planes = {"in1Net": in1_net, "in2Net": in2_net}
        if args.legacy_rebuild:
            route = step("pcb:legacy_rebuild", "pcb_autoroute_clean.js", "__ROUTE_CFG__",
                         cfg_json={"mode": "legacy-rebuild", "targetLayers": layers, **planes})
            if not args.dry_run and (route.get("finalState") not in ("done", "completed")
                                    or route.get("targetLayers") != layers):
                stop("Legacy routing did not finish on the requested stackup")
        else:
            plan = {"mode": "native", "targetLayers": layers, "routeLayers": [1, 2],
                    "keepExisting": True, "optimization": 1}
            preview = step("pcb:route_preflight", "pcb_autoroute_clean.js", "__ROUTE_CFG__",
                           cfg_json={**plan, "dryRun": True})
            if not args.dry_run:
                if preview.get("dryRun") is not True or not _native_scope(preview, layers):
                    stop("Invalid native routing preflight or partial routing scope")
                scope = {"projectId": preview["projectId"], "pcbUuid": preview["pcbUuid"]}
                plan.update(scope)
            if args.dry_run or preview["before"]:
                route = step("pcb:autoroute", "pcb_autoroute_clean.js", "__ROUTE_CFG__",
                             cfg_json={**plan, "dryRun": False})
                if args.dry_run:
                    steps[-1]["condition"] = "Only if preflight finds ratlines, on the same project and PCB"
                elif not _native_scope(route, layers) or not _native_complete(route, preview):
                    stop("Native routing did not confirm complete, clean routing on the same PCB")
            else:
                steps[-1]["routingSkipped"] = "No remaining ratlines"
        pour = {"layers": layers, "outerGndPour": True, **planes}
        if args.pour_planes:
            step("pcb:pour", "pcb_pour_planes.js", "__POUR_CFG__", cfg_json=pour)

        for attempt in range(1, args.max_retries + 2):
            audit = step(f"pcb:rule_audit#{attempt}", "audit_pcb_rules.js", "__PCB_AUDIT_CFG__", cfg_json=scope)
            if args.dry_run:
                break
            ratlines = audit.get("ratlinesCount")
            drc = audit.get("drc") or {}
            count = drc.get("totalCount")
            if not _count(ratlines) or not _count(count):
                stop("Missing or invalid PCB ratline or DRC count")
            if audit["ok"]:
                if ratlines or not drc_check(audit)["ok"] or audit.get("failures"):
                    stop("Inconsistent PCB audit result")
                break
            if not args.repair_pcb:
                stop("PCB audit failed. Automatic PCB repairs are disabled")
            if attempt > args.max_retries:
                stop(f"PCB verification failed after {args.max_retries} retries")
            stitch = layers == 4 and ratlines > 0
            if not stitch and not count:
                stop("No applicable automatic repair for this PCB finding")
            if stitch:
                heals.append(f"pcb:stitch_islands(attempt={attempt})")
                step(f"pcb:heal_stitch#{attempt}", "pcb_stitch_islands.js", "__STITCH_CFG__",
                     cfg_json={"nets": [in1_net, in2_net]})
            if count:
                heals.append(f"pcb:clean_drc(attempt={attempt})")
                step(f"pcb:heal_drc#{attempt}", "pcb_clean_drc.js")
            if args.pour_planes:
                step(f"pcb:repour#{attempt}", "pcb_pour_planes.js", "__POUR_CFG__", cfg_json=pour)

        snap = step("pcb:snapshot", "snapshot_pcb.js", "__PCB_TARGET__", cfg_json=scope)
        if not args.dry_run:
            if not ratline_check(snap.get("ratlines"))["ok"] or not drc_check(snap, snapshot=True)["ok"]:
                stop("PCB snapshot does not confirm zero ratlines and DRC findings")
            if (snap.get("stackup") or {}).get("copper_layers") != layers:
                stop("PCB snapshot does not confirm the requested stackup")
        export = step("pcb:export_fab", "export_fab_bundle.js", "__FAB_CFG__",
                      cfg_json={**scope, "prefix": args.prefix, "includeOrderUrl": False})
        if not args.dry_run:
            if not drc_check(export)["ok"]:
                stop("Fabrication export did not confirm a clean DRC")
            if not ratline_check(export.get("ratlines"))["ok"]:
                stop("Fabrication export did not confirm zero ratlines")

    failure = None
    try:
        if sch:
            schematic()
        if pcb:
            board()
    except StepFailed as exc:
        failure = str(exc)
    except (TypeError, AttributeError, KeyError) as exc:
        steps[-1].update(ok=False, error=f"Malformed EDA result: {exc}")
        failure = f"{steps[-1]['phase']}: {steps[-1]['error']}"

    result = {
        "passed": None if args.dry_run else failure is None,
        "dryRun": args.dry_run,
        "stage": args.stage,
        "layers": layers,
        "maxRetries": args.max_retries,
        "totalSteps": len(steps),
        "healsTriggered": heals,
        "steps": steps,
        "error": failure,
    }
    if evidence:
        result["evidenceDir"] = str(evidence)
        (evidence / "run.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result



def main() -> int:
    ap = argparse.ArgumentParser(description="Self-healing end-to-end EasyEDA Pro live orchestrator")
    ap.add_argument("--stage", choices=("sch", "pcb", "all"), default="all", help="Execution stage (default: all)")
    ap.add_argument("--session", default="", help="Active lceda-pro session ID (optional in --dry-run)")
    ap.add_argument("--spec", default="", help="Path to design_spec.json")
    outline = ap.add_mutually_exclusive_group()
    outline.add_argument("--create-outline", action="store_true", help="Initialize a new outline and stack from --spec")
    outline.add_argument("--replace-outline", action="store_true", help="Allow replacing the outline from --spec on a copy")
    ap.add_argument("--legacy-rebuild", action="store_true",
                    help="Use destructive legacy layer and copper reconstruction on a disposable copy")
    ap.add_argument("--pour-planes", action="store_true", help="Replace target-layer pours after routing and repairs")
    ap.add_argument("--repair-pcb", action="store_true", help="Allow stitching and DRC cleanup after failed PCB audits")
    ap.add_argument("--sch-plan", default="", help="Path to sch_page_plan.json")
    ap.add_argument("--pcb-place", default="", help="Path to pcb_placement_plan.json")
    ap.add_argument("--crit-routes", default="", help="Optional critical routes JSON for pcb_route_critical_nets.js")
    ap.add_argument("--layers", type=int, choices=(2, 4), default=0, help="Override copper layers (2 or 4)")
    ap.add_argument("--in1-net", default="GND", help="4L In1 plane net (default: GND)")
    ap.add_argument("--in2-net", default="", help="4L In2 plane net (auto-inferred if omitted)")
    ap.add_argument("--prefix", default="V1", help="Export file prefix (default: V1)")
    ap.add_argument("--max-retries", type=int, default=3, help="Max self-healing retry iterations (default: 3)")
    ap.add_argument("--dry-run", action="store_true", help="Emit deterministic self-healing execution plan without invoking live EDA")
    ap.add_argument("--evidence-dir", type=Path, help="Parent directory for a fresh live run and its raw JS results")
    ap.add_argument("--out-report", type=Path, default=None, help="Optional Markdown execution report path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not args.dry_run and not args.session:
        print("[FAIL] --session <SID> is required unless --dry-run is set.", file=sys.stderr)
        return 2

    if args.max_retries < 0:
        ap.error("--max-retries must be zero or greater")
    try:
        res = run_orchestration(args)
    except (OSError, ValueError, TypeError, AttributeError) as error:
        ap.error(str(error))
    verdict = "PLAN" if args.dry_run else ("PASS" if res["passed"] else "FAIL")
    if args.out_report:
        lines = [
            "# Live EasyEDA Pro Self-Healing Orchestration Report",
            "",
            f"- **Mode**: `{'DRY-RUN PLAN' if res['dryRun'] else 'LIVE EXECUTION'}` | **Stage**: `{res['stage']}` | **Stackup**: `{res['layers']}L` | **Verdict**: **{verdict}**",
            f"- **Self-Heals Triggered**: `{len(res['healsTriggered'])}` ({', '.join(res['healsTriggered']) or 'none'})",
            "",
            "| # | Phase | Script | Status |",
            "| ---: | --- | --- | :---: |",
        ]
        for idx, s in enumerate(res["steps"], 1):
            status = "PLANNED" if args.dry_run else ("PASS" if s["ok"] else "FAIL")
            lines.append(f"| {idx} | `{s['phase']}` | `{s['script']}` | **{status}** |")
        if args.dry_run:
            lines.append("")
            if args.stage in ("sch", "all") or args.repair_pcb:
                lines.append(f"Allow up to {args.max_retries} repair rounds per enabled stage. Re-audit after every repair.")
            if args.stage in ("sch", "all"):
                lines.append("- Disconnected islands trigger sch_auto_wire_intra_module.js.")
            if args.stage in ("pcb", "all"):
                if args.legacy_rebuild:
                    lines.append("- Legacy routing may remove inner copper and change the stackup. Use a disposable copy.")
                else:
                    lines.append("- Only route if preflight finds ratlines. Keep existing copper on the same project and PCB.")
                if args.repair_pcb:
                    lines.append("- DRC findings trigger pcb_clean_drc.js.")
                if args.repair_pcb and res["layers"] == 4:
                    lines.append("- Remaining ratlines trigger pcb_stitch_islands.js on configured plane nets.")
        else:
            lines.extend(["", f"Raw step results and run.json are in `{res['evidenceDir']}`."])
            if res["error"]:
                lines.append(f"Stopped at {res['error']}")
        args.out_report.parent.mkdir(parents=True, exist_ok=True)
        args.out_report.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[live-run] {verdict} ({'DRY-RUN' if res['dryRun'] else 'LIVE'}, {res['layers']}L) | "
            f"Steps={res['totalSteps']} | Heals={len(res['healsTriggered'])}"
        )
        if res.get("evidenceDir"):
            print(f"Evidence: {res['evidenceDir']}")
        if res["error"]:
            print(res["error"], file=sys.stderr)
    return 0 if args.dry_run or res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
