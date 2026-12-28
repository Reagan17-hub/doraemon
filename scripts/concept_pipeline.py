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
import tempfile
from pathlib import Path

import bench_check
import board_fit
import placement_trial
import draft_coverage
import schematic_trial
from draft_inventory import MANIFEST, draft_assignment, net_rules, policy, recorded, recorded_bytes, regular, seal, snapshot
from draft_inventory import inspect_draft, is_source, manual_notice, manual_state, revision
from draft_support import manual_files
from draft_support.catalogue import FIELDS, catalogue
from pcb_place_planner import mechanical_issues, render_pcb_plan_svg
from project_audit import draft_files, draft_status
from project_portal import build_portal
from sch_netlist_gen import compile_plans_to_netlist, render_protel2
from schematic_trial import digest, inputs, pages, read_json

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


def accepted(directory, kind):
    report = read_json(directory / "trial.json")
    if report.get("ok") is not True or report.get("decision") != "keep" or report.get("kind") != kind:
        raise ValueError(f"Expected an accepted {kind} trial in {directory}")
    return report


def rebuild(args, out_dir):
    """Replay approved trials on the source. Publish only independently reproduced inputs."""
    source = args.from_draft
    original = inputs(source)
    layout = source / "pcb_placement_plan.json"
    original["pcb_placement_plan.json"] = digest(layout.read_bytes())
    lock = args.lock or (source / "design_lock.json" if (source / "design_lock.json").exists() else None)
    geom = args.parts_geom or (source / "parts_geom.json" if (source / "parts_geom.json").exists() else None)
    lock_hash = digest(lock.read_bytes()) if lock else None
    geom_hash = digest(geom.read_bytes()) if geom else None
    _, history = recorded(source)
    for name, fingerprint in (("design_lock.json", lock_hash), ("parts_geom.json", geom_hash)):
        if name in history and history[name] != fingerprint:
            raise ValueError(f"Missing or modified {name}. Restore the previously reviewed constraint before replay.")
    evidence = {"sourceFiles": original, "geometrySha256": geom_hash, "lockSha256": lock_hash,
                "schematicTrial": False, "placementTrial": False}
    inherited = manual_state(source)
    if args.manual_reviewed is not None:
        if not inherited or not inspect_draft(source, args.manual_reviewed)["ok"]:
            raise ValueError("Manual review requires an intact draft with pending files and its exact manifest SHA-256")
        evidence["manualReviewAcknowledged"] = {"manifestSha256": args.manual_reviewed.lower(),
                                                 "count": inherited["pendingManualFiles"]}
    else:
        evidence.update(inherited)
    with tempfile.TemporaryDirectory(dir=out_dir.parent) as tmp:
        work = Path(tmp)
        page_root = source
        if args.schematic_trial:
            previous = accepted(args.schematic_trial, "schematic")
            if not geom or previous["geometrySha256"] != geom_hash or previous["lockSha256"] != lock_hash:
                raise ValueError("Provide the same --parts-geom and lock as the schematic trial")
            proposals = work / "connections.json"
            proposals.write_text(json.dumps(previous["connections"]), encoding="utf-8")
            replay = argparse.Namespace(draft=source, parts_geom=geom, connections=proposals, lock=lock,
                                        restore_net_sha256=previous.get("restoreNetSha256"),
                                        require_net=previous["requireNet"], strict_warnings=previous["strictWarnings"])
            result = {}
            schematic_trial.trial(replay, result, work)
            page_root = work / "candidate"
            published = args.schematic_trial / "candidate"
            if (any(previous[k] != result[k] for k in ("sourceFiles", "candidatePages", "candidateSha256"))
                    or {p.name: digest(p.read_bytes()) for p in pages(published)} != result["candidatePages"]
                    or digest((published / "pre_eda.net").read_bytes()) != result["candidateSha256"]):
                raise ValueError("Source or schematic candidate changed since the trial")
            evidence.update(schematicTrial=True, connections=result["changes"])

        data = compile_plans_to_netlist(pages(page_root))
        net_path = page_root / "pre_eda.net"
        if render_protel2(data) != net_path.read_text(encoding="utf-8-sig"):
            raise ValueError("Source sheets and pre_eda.net disagree")
        plan_path = layout
        if args.placement_trial:
            previous = accepted(args.placement_trial, "placement")
            if previous["sourceSha256"] != original["pcb_placement_plan.json"] or previous["lockSha256"] != lock_hash:
                raise ValueError("Placement trial uses another baseline or design lock")
            if previous["netlistSha256"] and previous["netlistSha256"] != original["pre_eda.net"]:
                raise ValueError("Placement trial uses a different source netlist")
            replay = argparse.Namespace(plan=layout, only=previous["only"], lock=lock,
                                        net=source / "pre_eda.net" if previous["netlistSha256"] else None,
                                        max_move_mm=previous["maxMoveMm"], clearance_mm=previous["clearanceMm"])
            if not (0.5 <= replay.max_move_mm <= 50 and 0 <= replay.clearance_mm < float("inf")):
                raise ValueError("Invalid placement search parameters")
            result = {}
            placement_trial.trial(replay, result, work, history=history if previous.get("restoredFromPreview") else None)
            plan_path = work / "candidate.json"
            if (result.get("decision") != "keep" or previous["candidateSha256"] != result["candidateSha256"]
                    or digest((args.placement_trial / "candidate.json").read_bytes()) != result["candidateSha256"]):
                raise ValueError("Could not reproduce the approved placement")
            evidence.update(placementTrial=True, moves=result["moves"])

        plan = read_json(plan_path)
        parts, _, _ = placement_trial.geometry(plan)
        spec = read_json(source / "design_spec.json")
        mismatches = mechanical_issues(spec, plan)
        if mismatches:
            raise ValueError("Placement disagrees with the spec: " + "; ".join(mismatches))
        if ({p["designator"]: p["lcsc"] for p in parts.values()} !=
                {ref: c["lcsc"] for ref, c in data["components"].items()}):
            raise ValueError("Placement and schematic designators or LCSC codes disagree")
        for ref, part in parts.items():
            if part["lcsc"] in catalogue() and any(
                    part.get(key) != data["components"][ref].get(key) for key in FIELDS):
                raise ValueError(f"{ref}: placement and schematic LCSC product or footprint disagree")
        stats = plan["stats"]
        if any(stats[k] != len(parts) for k in ("placedCount", "totalComponents")):
            raise ValueError("Placement counts disagree with parts")
        # Even if each trial passed separately, new nets may invalidate the combined placement.
        gap = max(0, (previous["clearanceMm"] if args.placement_trial else 0.6) - 1e-9)
        locks = read_json(lock) if lock else {}
        nets = placement_trial.parse_protel2(net_path)
        if locks.get("locked_nets"):
            start = placement_trial.parse_protel2(source / "pre_eda.net")["nets"]
            for net in locks["locked_nets"]:
                if not start.get(net) or set(nets["nets"].get(net, [])) != set(start[net]):
                    raise ValueError(f"Missing or changed locked net: {net}")
        check = placement_trial.audit(plan, locks, nets, gap)
        baseline = placement_trial.audit(read_json(layout), locks, nets, gap)
        if not check["ok"] or placement_trial.regressions(baseline["layout"], check["layout"]):
            raise ValueError(f"Combined layout recheck failed. Check placement and locks: {check['conflicts'][:5]}")
        evidence["layoutWarnings"] = check["layout"]["warnings"]
        for path in pages(page_root):
            (out_dir / "sch_plans" / path.name).write_bytes(path.read_bytes())
        (out_dir / "pcb_placement_plan.json").write_bytes(plan_path.read_bytes())
        (out_dir / "pcb_plan_preview.svg").write_text(render_pcb_plan_svg(plan), encoding="utf-8")
        if lock:
            (out_dir / "design_lock.json").write_bytes(lock.read_bytes())
        if geom:
            (out_dir / "parts_geom.json").write_bytes(geom.read_bytes())
            args.parts_geom = out_dir / "parts_geom.json"
        if any(digest((source / name).read_bytes()) != sha for name, sha in original.items()):
            raise ValueError("Source changed while rebuilding")
        if args.manual_reviewed is not None and not inspect_draft(source, args.manual_reviewed)["ok"]:
            raise ValueError("The reviewed draft changed while rebuilding")
        evidence["canonicalNetlistSha256"] = digest(render_protel2(data).encode("utf-8"))
        evidence["placementSha256"] = digest(plan_path.read_bytes())
    return evidence


def main() -> int:
    ap = argparse.ArgumentParser(description="One-shot end-to-end Pre-EDA hardware compiler")
    src_grp = ap.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--concept", help="One-sentence Chinese or English product concept")
    src_grp.add_argument("--concept-file", type=Path, help="Read multiline Chinese or English requirements from a UTF-8 file")
    src_grp.add_argument("--spec", type=Path, help="Existing design_spec.json to compile")
    src_grp.add_argument("--from-draft", type=Path, help="Rebuild from saved editable pages and placement, with connectivity required")
    ap.add_argument("--schematic-trial", type=Path, help="Replay a kept trial-schematic directory with --from-draft")
    ap.add_argument("--placement-trial", type=Path, help="Replay a kept trial-placement directory with --from-draft")
    ap.add_argument("--lock", type=Path, help="Existing design lock for --from-draft")
    ap.add_argument("--manual-reviewed", metavar="MANIFEST_SHA256",
                    help="With --from-draft only, record an explicit human review of separately preserved files")
    ap.add_argument("--rev", help="Hardware revision on a new concept, e.g. 'Rev B'. Existing specs use project.revision")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output workspace directory")
    ap.add_argument("--parts-geom", type=Path, help="Optional parts_geom.json for geometry-aware MCU fanout & pin linting")
    ap.add_argument("--online-stock", action="store_true", help="Run live JLC SMT stock & cost check on extracted pre_eda_bom.csv")
    ap.add_argument("--boards", type=int, help="Batch size for stock check (default: design quantity or 5)")
    ap.add_argument("--portable", action="store_true", help="Use a relative draft path in the shared PowerShell example")
    ap.add_argument("--json", action="store_true", help="Print structured JSON summary")
    ap.add_argument("--require-connectivity", action="store_true",
                    help="Keep draft and reports, but exit 1 when connectivity checks fail")
    ap.add_argument("--require-coverage", action="store_true",
                    help="Require connectivity, requested functions and consistent draft files")
    ap.add_argument("--require-handoff", action="store_true",
                    help="Also require clean connectivity, bus, EMC and firmware reviews. Does not certify hardware.")
    ap.add_argument("--strict-warnings", action="store_true", help="Require connectivity and block on connectivity warnings")
    ap.add_argument("--require-net", nargs="+", default=[], help="Require NET[:MIN_PINS] in the compiled draft")
    args = ap.parse_args()

    out_dir = args.out_dir.resolve()
    sch_dir = out_dir / "sch_plans"
    fw_dir = out_dir / "firmware"

    spec_path = out_dir / "design_spec.json"
    stages: list[dict] = []

    def failed(stage, message):
        report = {"ok": False, "outDir": str(out_dir), "failedStage": stage,
                  "error": message.strip()[-3000:], "stages": stages}
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(f"[FAIL] {stage}: {report['error']}", file=sys.stderr)
        return 1

    evidence = None
    new_concept = args.concept is not None or args.concept_file is not None
    try:
        if args.concept_file and args.concept_file.resolve().is_relative_to(out_dir):
            return failed("Workspace", "Keep the original requirements outside the new output directory")
        source_inputs = manual_files.inputs(args.from_draft) if args.from_draft else None
        prior = policy(args.from_draft) if args.from_draft else {}
        args.require_net = net_rules(prior.get("requireNet", []), args.require_net)
        args.require_handoff |= prior.get("requireHandoff", False)
        args.require_coverage |= args.require_handoff or prior.get("requireCoverage", False)
        args.strict_warnings |= args.require_handoff or prior.get("strictWarnings", False)
        args.require_connectivity |= args.strict_warnings or args.require_coverage or bool(args.require_net)
        if args.boards is None:
            args.boards = prior.get("boards")
        if (args.schematic_trial or args.placement_trial or args.lock or args.manual_reviewed is not None) and not args.from_draft:
            return failed("Workspace", "Trial and lock options require --from-draft")
        if args.from_draft:
            args.spec = args.from_draft / "design_spec.json"
            args.require_connectivity = True
            if any(out_dir.is_relative_to(p.resolve()) for p in (args.from_draft, args.schematic_trial, args.placement_trial) if p):
                return failed("Workspace", "Rebuild into a fresh directory outside the source and trial directories")
            if out_dir.exists() and any(out_dir.iterdir()):
                return failed("Workspace", "Rebuild requires an empty output directory")
        if args.parts_geom and not args.parts_geom.is_file():
            return failed("Workspace", f"Missing symbol geometry: {args.parts_geom}")
        if regular(args.out_dir, directory=True):
            protected = set(snapshot(out_dir))
            for name, path in (("design_spec.json", args.spec), ("parts_geom.json", args.parts_geom)):
                if path and path.resolve() == out_dir / name:
                    protected.discard(name)
            if protected or any(regular(out_dir / n) for n in (MANIFEST, "bench_test_log.csv", "jlc_stock_report.json")):
                return failed("Workspace", "Existing design found. Use a fresh --out-dir to keep revisions separate.")
        sch_dir.mkdir(parents=True, exist_ok=True)
        fw_dir.mkdir(parents=True, exist_ok=True)
        if args.from_draft:
            evidence = rebuild(args, out_dir)
        elif args.parts_geom:
            geometry = read_json(args.parts_geom)
            if geometry.get("ok") is False or not geometry.get("parts"):
                return failed("Workspace", "No usable parts geometry")
            if args.parts_geom.resolve() != out_dir / "parts_geom.json":
                (out_dir / "parts_geom.json").write_bytes(args.parts_geom.read_bytes())
            args.parts_geom = out_dir / "parts_geom.json"
    except (ValueError, KeyError, AttributeError, TypeError, IndexError, OverflowError) as error:
        return failed("Rebuild" if args.from_draft else "Workspace", str(error))
    except OSError as error:
        return failed("Workspace", str(error))

    def record(name: str, cmd: list[str]) -> bool:
        ok, output = _run_stage(name, cmd, quiet=args.json)
        stages.append({"stage": name, "ok": ok, "summary": next((l.strip() for l in output.splitlines() if l.strip()), "")})
        if not ok and args.json:
            failed(name, output)
        return ok

    if not args.json:
        print(f"=== eda-concept-to-fab One-Shot Pipeline -> {out_dir} ===")

    # Stage 1: Concept -> design_spec.json (or copy existing spec)
    if new_concept:
        source = ["--concept-file", str(args.concept_file)] if args.concept_file else ["--concept", args.concept]
        ok = record(
            "1. Concept -> design_spec.json",
            [sys.executable, str(SCRIPTS_DIR / "concept_to_spec.py"), *source, "--out", str(spec_path), "--markdown"],
        )
        if not ok:
            return 1
    else:
        stages.append({"stage": "1. Load design_spec.json", "ok": True, "summary": str(args.spec)})

    try:
        source_spec = args.spec or spec_path
        raw_spec = source_spec.read_bytes()
        spec_obj = json.loads(raw_spec.decode("utf-8-sig"))
        if not isinstance(spec_obj, dict) or not spec_obj:
            raise ValueError("Expected a nonempty design specification object")
        if args.rev is not None and new_concept:
            spec_obj["project"]["revision"] = revision(spec_obj, args.rev)
            spec_path.write_text(json.dumps(spec_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        board_revision = revision(spec_obj)
        if args.rev is not None and board_revision != args.rev.strip():
            raise ValueError("Use project.revision in the spec. Do not relabel an existing design with --rev")
        quantity = (spec_obj.get("cost_and_sourcing") or {}).get("board_quantity", 5)
        boards = args.boards if args.boards is not None else quantity
        if type(boards) is not int or boards < 1:
            raise ValueError("Board quantity must be a positive integer")
        if source_spec.resolve() != spec_path:
            spec_path.write_bytes(raw_spec)
    except (ValueError, OSError, AttributeError) as error:
        stages[-1]["ok"] = False
        return failed(stages[-1]["stage"], str(error))

    # Stage 2: Budget & Pin-Mux Audits
    if not record("2a. Power/Thermal/Budget Audit", [sys.executable, str(SCRIPTS_DIR / "spec_budget_audit.py"), "--spec", str(spec_path)]):
        return 1
    if not record("2b. MCU Pin-Mux Audit", [sys.executable, str(SCRIPTS_DIR / "pinmux_audit.py"), "--spec", str(spec_path)]):
        return 1

    # Stage 3: Compile Multi-Page Schematic Plans
    s3_cmd = [sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "spec-to-plan", "--spec", str(spec_path), "--out-dir", str(sch_dir)]
    if args.parts_geom:
        s3_cmd.extend(["--parts-geom", str(args.parts_geom)])
    if evidence:
        stages.append({"stage": "3. Replay editable pages", "ok": True, "summary": "Rechecked source & candidate"})
    elif not record("3. Compile Multi-Page Schematic Plans", s3_cmd):
        return 1

    plan_files = sorted(sch_dir.glob("*_plan.json"))
    if not plan_files:
        return failed("3. Compile Multi-Page Schematic Plans", "No schematic plan files generated")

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
        [sys.executable, str(SCRIPTS_DIR / "sch_erc_matrix.py"), "--plans", *[str(p) for p in plan_files], "--spec", str(spec_path), "--out-md", str(erc_matrix_md),
         *(["--parts-geom", str(args.parts_geom)] if args.parts_geom else [])],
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
            [sys.executable, str(SCRIPTS_DIR / "jlc_stock_check.py"), "--bom", str(pre_bom_csv), "--boards", str(boards), "--json"],
            quiet=args.json,
        )
        stages.append({"stage": "5b. Live JLC SMT Stock & Cost Check", "ok": ok_s, "summary": "online stock queried"})
        if not ok_s:
            return failed(stages[-1]["stage"], out_s)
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
    if evidence:
        net_bytes = pre_net_p.read_bytes()
        if digest(net_bytes.replace(b"\r\n", b"\n")) != evidence["canonicalNetlistSha256"]:
            return failed("Rebuild", "Final netlist differs from the verified sheets")
        evidence["netlistSha256"] = digest(net_bytes)
        stages.append({"stage": "7. Recheck retained layout", "ok": True, "summary": "Verified layout & preview"})
    elif not record(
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

    # A completed draft may still have dangling signals or inaccessible test ports.
    review_md = out_dir / "CONNECTIVITY_REVIEW.md"
    review_json = out_dir / "connectivity_review.json"
    if evidence:
        # A review or measurement is bound to the exact bytes. Keep the original
        # LF/CRLF convention only when local generation reproduces its digest.
        prior_files = recorded(args.from_draft)[1]
        for name, actual in draft_files(out_dir).items():
            expected = prior_files.get(name)
            if expected and actual != expected and not is_source(name):
                path = out_dir / name
                matched = recorded_bytes(path.read_bytes(), expected)
                if matched is not None:
                    path.write_bytes(matched)
        evidence["netlistSha256"] = digest(pre_net_p.read_bytes())
    reviewed = draft_files(out_dir)
    review = subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPTS_DIR / "run_gate.py"),
         "--net", str(pre_net_p), "--bom", str(pre_bom_csv), "--skip-online-stock",
         "--plans", *map(str, plan_files),
         "--write-report", str(review_md), "--title", "Pre-EDA connectivity", "--json",
         *(["--require-net", *args.require_net] if args.require_net else []),
         *(["--strict-warnings"] if args.strict_warnings else [])],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    try:
        checks = json.loads(review.stdout)
        blocked = [name for name, gate in checks["gates"].items() if not gate["ok"]]
        if not checks["gates"] or review.returncode != int(bool(blocked)) or not review_md.is_file():
            raise ValueError("Incomplete connectivity review")
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        return failed("Pre-EDA connectivity", review.stderr or str(error))
    if reviewed != draft_files(out_dir):
        return failed("Pre-EDA connectivity", "Draft changed during review. Check the new revision.")
    checks["reviewedFiles"] = reviewed
    checks["draftPolicy"] = {
        "requireHandoff": args.require_handoff, "requireCoverage": args.require_coverage,
        "strictWarnings": args.strict_warnings, "requireNet": args.require_net, "boards": boards,
    }
    try:
        coverage = draft_coverage.audit(out_dir)
        if coverage["reviewedFiles"] != reviewed:
            return failed("Draft coverage", "Files changed between connectivity and coverage checks")
        coverage_md = out_dir / "REQUIREMENTS_REVIEW.md"
        coverage_md.write_text(draft_coverage.markdown(coverage), encoding="utf-8")
        checks["coverage"] = coverage
    except (ValueError, TypeError, OSError, AttributeError, KeyError, IndexError) as error:
        return failed("Draft coverage", str(error))
    coverage_state = "Matched" if coverage["ok"] else "Review required"
    review_json.write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")
    warnings = [w for gate in checks["gates"].values() for w in (gate.get("warnings") or [])]
    pending = list(coverage["reviewItems"])
    local_manual = {}
    if evidence:
        try:
            local_manual = manual_files.pending(args.from_draft, source_inputs, recorded(args.from_draft)[1], out_dir)
            manual_files.include(evidence, local_manual)
        except (ValueError, OSError, TypeError, AttributeError) as exc:
            return failed("Manual review", str(exc))
    pending_count = (evidence or {}).get("pendingManualFiles", 0)
    if pending_count:
        pending.append(manual_notice(pending_count))
    handoff_passed = bool(checks["ok"] and coverage["ok"] and not warnings and not pending)
    connectivity = "Review required: " + ", ".join(blocked) if blocked else "Passed available checks"
    if warnings:
        connectivity += f" ({len(warnings)} warning(s))"
    if evidence:
        evidence["connectivityPassed"] = checks["ok"]
        evidence["coveragePassed"] = coverage["ok"]
        evidence["handoffPassed"] = handoff_passed
        evidence["reviewItems"] = pending
        (out_dir / "rebuild.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")

    if not record(
        "8v. Interactive review of this design revision",
        [sys.executable, str(SCRIPTS_DIR / "review_checklist_gen.py"), "--draft", str(out_dir), "--out", str(review_ui_html)],
    ):
        return 1

    # Stage 9: Executive PIPELINE_SUMMARY.md
    pcb_obj = json.loads(pcb_plan_json.read_text(encoding="utf-8-sig"))
    proj_name = (spec_obj.get("project") or {}).get("friendly_name") or out_dir.name
    layers = (spec_obj.get("mechanical_and_stackup") or {}).get("copper_layers", 4)

    summary_lines = [
        f"# Hardware Pipeline Summary — {proj_name}",
        "",
        f"- **Hardware revision** — {board_revision or 'Unspecified'}",
        f"- **Board**: {pcb_obj['board']['width_mm']} × {pcb_obj['board']['height_mm']} mm, {layers}-layer",
        f"- **Schematic Sheets**: {len(plan_files)} ({', '.join(p.name for p in plan_files)})",
        f"- **Components Planned**: {pcb_obj['stats']['placedCount']}/{pcb_obj['stats']['totalComponents']} (Top={pcb_obj['stats']['topCount']}, Bottom={pcb_obj['stats']['bottomCount']}, Locked={pcb_obj['stats']['lockedCount']})",
        "- **Scope**: Offline design draft. Verify the editable project, DRC, routing and manufacturing exports separately.",
        f"- **Connectivity**: {connectivity}. [Review findings](CONNECTIVITY_REVIEW.md)",
        f"- **Requirements** — {coverage_state}. [See actual pins, missing functions and assumptions](REQUIREMENTS_REVIEW.md)",
        f"- **Handoff** — {len(coverage['matchedDeliverables'])} generated files matched. "
        + ("Review required." if not handoff_passed else "Passed offline checks. Hardware verification still required."),
        *(f"  - {note}" for note in pending),
        *(["  - 手工文件保留在原工程。收到完整试修包时，还请核对试修目录中的 preserved/。"] if local_manual else []),
        "",
        "## Generated Artifacts",
        "",
        "- [Board fit](mechanical_fit.html) — Compare the outline, hole diameters and connector positions. Export a target for trial-draft --fit.",
        "- `draft_manifest.json` — File digests and review settings. Recheck with `draft-check --draft <path> --require-manifest`.",
        "- `hardware_portal.html` — Single-file zero-CDN interactive hardware engineering portal",
        "- `design_spec.json` — Design inputs, calculated estimates and assumptions",
        "- `sch_plans/*_plan.json` & `*_preview.svg` — Linted declarative schematic blueprints + visual previews",
        "- `sch_net_index.md`, `sch_review_pack.md`, `SCH_ERC_MATRIX_REPORT.md`, `SCH_NET_CLASSES.md`, `pre_eda.net` & `sch_explorer.html` — Full schematic review, net classes, Protel2/SPICE netlist & signal explorer",
        "- `pre_eda_bom.csv` — Grouped JLC SMT BOM ready for live stock/cost verification",
        "- `pcb_placement_plan.json`, `pcb_plan_preview.svg`, `board_mech.dxf` & `FAB_SPEC_NOTES.md` — Placement draft, CAD DXF & fab spec",
        "- `POWER_TREE_REPORT.md`, `power_tree.svg`, `POWER_SEQ_AUDIT.md`, `power_seq_timing.svg`, `EMC_ESD_AUDIT.md` — Power cascade, startup sequencing and EMC/ESD audit",
        "- [Bench worksheet](bench_workbench.html) — Review `BRINGUP_TEST_PLAN.md`, record observations or import `bench_test_log.csv`. Export one JSON per physical board and test run.",
        "- `ibom.html`, `pcb_3d_preview.html`, `enclosure.scad`, `pogo_jig.scad` & `POGO_JIG_SPEC.md` — Interactive BOM, 3D PCB viewer, 3D enclosure & pogo-pin test jig",
        "- `HARNESS_SPEC.md`, `harness_pinout.svg` & `RELIABILITY_REPORT.md` — Connector pinout card & FIT/MTBF derating report",
        "- `PCBA_QUOTE_ESTIMATE.md`, `pcba_cost_curve.svg` & `PROJECT_AUDIT_CERTIFICATE.md` — Cost estimates and draft completeness review",
        "- `firmware/board_pins.h`, `board_pins.py`, `bringup_smoke.py` & `bringup_smoke.ino` — Synced pin headers & bring-up self-tests",
        "",
        "## Review before opening the editable project",
        "",
        ("Resolve the connectivity findings first. Check the pin map before using trial-netlist. " if blocked else
         "Review missing or unverified functions in REQUIREMENTS_REVIEW.md first. " if not coverage["ok"] else
         "Review the component pin map and confirm the intended interfaces. ") +
        "Run trial-placement on a copy to check geometry. Use the skill directory for the commands below.",
        "",
        "```powershell",
        draft_assignment(Path(out_dir.name) if args.portable else out_dir, portable=args.portable),
        "# Offline engineering handoff check. Add --out-dir send to prepare a portable handoff.json.",
        'python scripts/eda_skill.py handoff --draft "$draft" --json',
        "# Preview each sheet build without changing the desktop project",
        *[
            f'python scripts/eda_skill.py invoke run --dry-run --script scripts/eda/build_sch_sheet.js --config-var __SCH_PLAN__ --config-file "$draft/sch_plans/{pf.name}"'
            for pf in plan_files
        ],
        'python scripts/eda_skill.py invoke run --dry-run --script scripts/eda/apply_pcb_placement.js --config-var __PCB_PLACE__ --config-file "$draft/pcb_placement_plan.json"',
        "```",
        "",
    ]
    summary_md = out_dir / "PIPELINE_SUMMARY.md"

    # The audit checks that the standalone portal actually exists. Refresh its report index
    # after the last three reports are written and before sealing the draft.
    portal_html = out_dir / "hardware_portal.html"
    bench_html = out_dir / "bench_workbench.html"
    fit_html = out_dir / "mechanical_fit.html"
    portal_stage = "10. Interactive Hardware Engineering Portal"
    try:
        portal_review = draft_status(out_dir)
        if portal_review.get("coverage") != coverage:
            return failed(portal_stage, "Draft evidence changed while generating the portal")
        bench_html.write_text(bench_check.draft_worksheet(out_dir, portal_review), encoding="utf-8", newline="\n")
        lock = read_json(out_dir / "design_lock.json") if "design_lock.json" in reviewed else {}
        gaps = [c["detail"] for c in coverage["checks"] if c["name"] == "安装孔" and c["status"] == "review"]
        nets = placement_trial.parse_protel2(out_dir / "pre_eda.net")["nets"]
        fit_html.write_text(board_fit.render(spec_obj, pcb_obj, reviewed, lock, coverage["mechanicalDxf"], nets, issues=gaps),
                            encoding="utf-8", newline="\n")
        portal_html.write_text(build_portal(out_dir, review=portal_review)[0], encoding="utf-8")
        stages.append({"stage": portal_stage, "ok": True, "summary": portal_html.name})
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
        return failed(portal_stage, str(exc))

    # Stage 11: Final Unified Project Completeness & Maturity Sign-Off Certificate + Release Notes
    audit_cert_md = out_dir / "PROJECT_AUDIT_CERTIFICATE.md"
    if not record(
        "11a. Draft completeness audit",
        [sys.executable, str(SCRIPTS_DIR / "project_audit.py"), "--project-dir", str(out_dir), "--min-score", "90", "--out-md", str(audit_cert_md)],
    ):
        return 1
    rel_notes_md = out_dir / "HW_RELEASE_NOTES.md"
    if not record(
        "11b. Hardware Release Notes & Factory Cover Letter",
        [sys.executable, str(SCRIPTS_DIR / "hw_release_notes.py"), "--project-dir", str(out_dir), "--out", str(rel_notes_md)],
    ):
        return 1

    summary_lines.insert(6, f"- **Completed stages**: {len(stages)}")
    if evidence:
        summary_lines.insert(7, f"- **Rebuilt from editable plans**: {len(evidence.get('connections', []))} added endpoints, "
                                f"{len(evidence.get('moves', []))} moved parts. [Evidence](rebuild.json)")
    try:
        summary_md.write_text("\n".join(summary_lines), encoding="utf-8")
        portal_html.write_text(build_portal(out_dir, review=portal_review)[0], encoding="utf-8")
        if evidence and manual_files.inputs(args.from_draft) != source_inputs:
            return failed("Final handoff", "Source files or operator records changed during the rebuild. Recheck the current revision.")
        if reviewed != draft_files(out_dir):
            return failed("Final handoff", "Design files changed while preparing reports. Review the current revision.")
        manifest_sha = seal(out_dir, reviewed=reviewed, rules=checks["draftPolicy"])
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
        return failed("Draft inventory", str(exc))
    result = {
        "manifestSha256": manifest_sha,
        "manifestFile": str(out_dir / MANIFEST),
        "ok": ((not args.require_connectivity or checks["ok"]) and (not args.require_coverage or coverage["ok"])
               and (not args.require_handoff or handoff_passed)),
        "handoffPassed": handoff_passed,
        "pendingManualFiles": pending_count,
        "localManualFiles": sorted(local_manual),
        "revision": board_revision or None,
        "reviewItems": pending,
        "matchedDeliverables": coverage["matchedDeliverables"],
        "mismatchedDeliverables": coverage["mismatchedDeliverables"],
        "coveragePassed": coverage["ok"],
        "mechanicalDxf": coverage["mechanicalDxf"],
        "missingFunctions": coverage["missingFunctions"],
        "unverifiedFunctions": coverage["unverifiedFunctions"],
        "artifactIssues": coverage["artifactIssues"],
        "assumptions": coverage["assumptions"],
        "draftGenerated": True,
        "rebuilt": bool(evidence),
        "scope": "pre-EDA",
        "connectivityPassed": checks["ok"],
        "blockingChecks": blocked,
        "connectivityWarnings": warnings,
        "boards": boards,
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
            "connectivityReview": str(review_json),
            "requirementsReview": str(coverage_md),
            "connectivityReport": str(review_md),
            "preEdaSpice": str(pre_cir_p),
            "pinoutAuditMd": str(pinout_audit_md),
            "reviewPack": str(rev_pack_md),
            "schExplorerHtml": str(sch_exp_html),
            "preBom": str(pre_bom_csv),
            "pcbPlan": str(pcb_plan_json),
            "pcbSvg": str(pcb_svg),
            "mechDxf": str(board_dxf),
            "mechanicalFit": str(fit_html),
            "fabNotesMd": str(fab_notes_md),
            "powerTreeMd": str(power_tree_md),
            "powerTreeSvg": str(power_tree_svg),
            "emcAuditMd": str(emc_md),
            "testPlanMd": str(testplan_md),
            "testLogCsv": str(testlog_csv),
            "benchHtml": str(bench_html),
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
    if args.require_connectivity and not checks["ok"]:
        result.update(failedStage="Pre-EDA connectivity", error=connectivity)
    elif args.require_coverage and not coverage["ok"]:
        result.update(failedStage="Draft coverage", error="Review missing functions or mismatched files in REQUIREMENTS_REVIEW.md")
    elif not result["ok"]:
        result.update(failedStage="Draft handoff",
                      error=("请从原工程或先前的 preserved/ 核对手工文件和实测记录。此次重建未合并这些内容。" if pending_count
                             else "Resolve outstanding reviews in REQUIREMENTS_REVIEW.md and CONNECTIVITY_REVIEW.md"))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Pre-EDA draft generated in {len(stages)} stages -> {summary_md}")
        print(f"{MANIFEST} SHA-256 · {manifest_sha}")
        print(f"Connectivity: {connectivity} -> {review_md}")
        print(f"Requirements: {coverage_state} -> {coverage_md}")
        print(f"Handoff: {'passed offline checks' if handoff_passed else 'review required'} "
              f"({len(coverage['matchedDeliverables'])} files matched)")
        for note in pending:
            print(f"  [REVIEW] {note}")
        for name in local_manual:
            print(f"  [LOCAL] 原工程 · {name}")
    return int(not result["ok"])


if __name__ == "__main__":
    sys.exit(main())
