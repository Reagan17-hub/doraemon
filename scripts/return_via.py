#!/usr/bin/env python3
"""Audit or trial return vias on a four-layer JLCEDA Pro file project. See reference 30."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import zipfile
import zlib

from layout_compare import decode, require, write
from layout_support import return_bundle as bundle, return_editor as live
from layout_support.return_plan import proposal


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare", help="Rebuild P1, netlist, outline and placement with the Pro library")
    demo = sub.add_parser("demo", help="Draw a fresh ViaLab copy, save, reopen and export")
    demo.add_argument("--case", choices=live.CASES, default="paired")
    demo.add_argument("--seed", type=Path, default=live.LAB.root / "placed" / "ViaLab" / "ViaLab.eprj3")
    capture = sub.add_parser("capture", help="Read a closed project in two private sessions")
    capture.add_argument("project", type=Path)
    capture.add_argument("--netlist", type=Path, required=True, help="Independent Protel 2.0 schematic netlist")
    capture.add_argument("--policy", type=Path, required=True, help="Required endpoints and review distances")
    audit = sub.add_parser("audit", help="Recompute from saved files offline")
    compare = sub.add_parser("compare", help="Compare cases with identical routing and plane boundaries offline")
    compare.add_argument("cases", type=Path, nargs="+")
    lab = sub.add_parser("lab", help="Replay both ViaLab experiments offline, keeping their controls separate")
    plan = sub.add_parser("plan", help="Propose locations offline for explicitly listed free vias")
    trial = sub.add_parser("trial", help="Move those vias on a new local copy and verify in the editor")
    for command in (audit, plan, trial):
        command.add_argument("case", type=Path)
    for command in (plan, trial):
        command.add_argument("--allow", type=Path, required=True, help="Allowed via centres, clearance and offset")
    for command in (prepare, demo, capture, trial):
        command.add_argument("--out", type=Path, required=True, help="New directory outside the source")
    for command in (demo, capture, audit, compare, trial, lab):
        command.add_argument("--html", type=Path, help="Write a new local interactive report")
    for command in sub.choices.values():
        command.add_argument("--json", action="store_true")
    return cli


def execute(args):
    cmd = args.command
    if cmd == "lab":
        items = [bundle.audit(live.LAB.root / k) for k in live.CASES]
        groups = [bundle.compare(items[:3]), bundle.compare(items[3:])]
        require([r.report["covered"] for r in items] == [0, 1, 2, 1, 2]
                and all(r.report["transitions"] == 2 for r in items)
                and [g["accepted"] for g in groups] == [["paired"], ["rescue"]]
                and items[3].report["switches"][0]["nearest"].get("missing") == ["L3"],
                "ViaLab regressions differ. Check both controls before trusting the examples.")
        return items, dict(passed=True, solid=groups[0], notch=groups[1])
    if cmd == "prepare":
        return [], dict(passed=True, **live.prepare(args.out.absolute()))
    if cmd == "demo":
        root = live.LAB.root
        net = (root / "ViaLab.net").read_bytes()
        case = live.capture(args.seed, args.out, net, decode((root/"policy.json").read_bytes()), variant=args.case)
    elif cmd == "capture":
        case = live.capture(args.project, args.out, args.netlist.read_bytes(), decode(args.policy.read_bytes()))
    elif cmd == "compare":
        items = [bundle.audit(p) for p in args.cases]
        return items, bundle.compare(items)
    else:
        case = bundle.audit(args.case)
        if cmd in ("plan", "trial"):
            config = decode(args.allow.read_bytes())
            plan = proposal(case, config)
            if cmd == "plan":
                return [], plan
            require(args.out.absolute().name != case.report["case"], "Choose a distinct trial directory name")
            net = (args.case / "schematic.net").read_bytes()
            moved = live.capture(case.index, args.out, net, case.policy, trial=(case, config))
            return [case, moved], {**bundle.compare([case, moved]), "plan": plan}
    return [case], case.report


def summary(item):
    r = item.report
    print(f"{r['case']}  {r['policy']['signal']}  DRC {r['drc']['totalCount']}  飞线 {r['ratlines']}  "
          f"回流 {r['covered']}/{r['transitions']}  "
          + ("通过" if r["passed"] else "复核"))
    for v in r["switches"]:
        p = v["return"] or v["nearest"]
        print(f"  V{v['index']}  {v['source']} → {v['destination']}  {p['distanceMm']:g} mm  "
              f"{'+'.join(p['contacts']) or '—'}  {v['status']}")
    for leg in r["runs"]:
        if not leg["clear"]:
            print(f"  检查 {leg['layer']} 走线下的 {leg['reference']} 参考铜")
    if not r["checks"]["legend"]["clear"]:
        print("  检查顶层文字与阻焊、图形或板边的距离")


def report_path(args):
    report = getattr(args, "html", None)
    if report is None:
        return None
    require(report.suffix.lower() == ".html" and not report.exists() and not report.is_symlink(),
            "Choose a new .html report")
    inputs = list(getattr(args, "cases", []))
    if hasattr(args, "case") and isinstance(args.case, Path):
        inputs.append(args.case)
    if args.command == "lab":
        inputs.extend(live.LAB.root / k for k in live.CASES)
    if hasattr(args, "out"):
        inputs.append(args.out)
    projects = [d / "project" for d in inputs]
    if args.command == "demo":
        projects.append(args.seed.parent)
    if args.command == "capture":
        projects.append(args.project.parent)
    require(not any(report.resolve().is_relative_to(p.resolve()) for p in projects),
            "Keep reports outside native project folders")
    return report


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        report = report_path(args)
        items, result = execute(args)
        if report:
            from layout_support.return_review import render
            write(report, render(items, lab=args.command == "lab"))
        if args.json or not items:
            print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        else:
            for item in items:
                summary(item)
            if report:
                print(report)
        return 0 if result.get("passed", True) else 1
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError,
            RuntimeError, zipfile.BadZipFile, zlib.error) as exc:
        print(json.dumps(dict(error=str(exc), decision="unknown"), ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
