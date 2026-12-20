#!/usr/bin/env python3
"""Inspect the saved board and a proposed fit. Write an offline workbench or starter target on request."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import draft_inventory as inventory
from draft_support import dxf_check, fit
from draft_support.mechanics import port_spans
from netlist_audit import parse_protel2
from pcb_place_planner import mechanical_issues
import placement_trial


def render(spec, plan, files, lock, dxf, nets, *, selected=None, issues=None):
    base = fit.target(spec, plan, files)
    frozen = {p["designator"].upper() for p in lock.get("locked_components", [])}
    parts = [{k: p[k] for k in ("designator", "x_mm", "y_mm", "w_mm", "h_mm", "layer", "rotation", "lcsc")}
             | {"locked": bool(p.get("lock") or p.get("primitiveLock") or p["designator"].upper() in frozen),
                "fixed": bool(p.get("primitiveLock") or p["designator"].upper() in frozen)}
             for p in plan["placements"]]
    ports = {p["designator"] for p in base["ports"]}
    anchors = {p["designator"]: p for p in spec["mechanical_and_stackup"].get("edge_connectors") or []}
    for row, part in zip(parts, plan["placements"]):
        if part["designator"] in ports:
            conn = anchors[part["designator"]]
            row["fixed"] |= conn.get("lock") is False or part.get("zone") != "EDGE_CONNECTOR"
            row["mayChangeEdge"] = fit.may_change_edge(conn, part, base["board"])
    project = spec.get("project") or {}
    data = {"base": base, "selected": selected, "parts": parts, "dxf": dxf, "issues": issues or [],
            "spans": port_spans(plan, nets, ports),
            "pending": project.get("pending_mounting"),
            "outlineLocked": bool(lock.get("board_outline")), "holesLocked": "mounting_holes" in lock,
            "project": project.get("friendly_name", ""),
            "layers": plan["board"].get("copper_layers"), "unplaced": plan.get("unplaced", [])}
    text = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", r"\u003c")
    template = Path(__file__).resolve().parents[1] / "resources" / "mechanical_fit.template.html"
    return template.read_text(encoding="utf-8").replace("__BOARD_FIT__", text)


def inspect(root, target_path=None):
    files = inventory.snapshot(root)
    spec, plan = (inventory.read_record(root / key) for key in (fit.SPEC, fit.PLAN))
    lock = inventory.read_record(root / "design_lock.json") if "design_lock.json" in files else {}
    current = fit.target(spec, plan, files)
    issues = mechanical_issues(spec, plan)
    layout = placement_trial.audit(plan, lock, None, 0.6 - 1e-9)
    if not layout["ok"]:
        issues.extend(" · ".join(row) for row in layout["conflicts"])
        issues.extend(layout["mechanicalLocks"].get("violations", []))
        if not issues:
            issues.append("布局检查未通过，请核对布局与设计锁")
    report = {"current": current, "issues": issues, "dxf": None, "targetMatches": None,
              "scope": "Board-relative dimensions, mounting holes, placement envelopes and mechanical DXF only"}
    if "board_mech.dxf" not in files:
        issues.append("缺少 board_mech.dxf，请从工程副本重建")
    else:
        try:
            report["dxf"] = dxf_check.inspect((root / "board_mech.dxf").read_text(encoding="utf-8-sig"), spec, plan)
        except (KeyError, ValueError, TypeError) as error:
            issues.append(f"board_mech.dxf · {error}")
    if inventory.regular(root / inventory.MANIFEST):
        state = inventory.inspect_draft(root, current=files)
        report["manifestSha256"] = state["manifestSha256"]
        issues.extend(state["failures"])
    for gap in (spec.get("project") or {}).get("unresolved_requirements", []):
        if gap.startswith("安装孔 · "):
            issues.append(gap)
    selected = None
    if target_path:
        expected = fit.read_target(target_path)
        if expected["source"] == current["source"]:
            changes = report["proposal"] = {}
            _, proposal = fit.project(spec, plan, files, expected, lock, changes)
            changes["portSpans"] = fit.spans(root, proposal, changes)
            selected = expected
            report["targetMatches"] = not changes["changes"]
        else:
            origin = spec["project"].get("mechanical_revision") or {}
            if origin.get("source") != expected["source"] or current["source"]["revision"] != expected["newRevision"]:
                raise ValueError("目标与当前原稿或候选版的来源不符")
            report["targetMatches"] = fit.shape(current) == fit.shape(expected)
    nets = parse_protel2(root / "pre_eda.net")["nets"] if "pre_eda.net" in files else {}
    if inventory.snapshot(root) != files:
        raise ValueError("核对过程中工程有改动，请用同一版文件重试")
    report["ok"] = not issues and report["targetMatches"] is not False
    return report, (spec, plan, files, lock, report["dxf"], nets), selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", type=Path, required=True, help="Pipeline draft or kept candidate directory")
    parser.add_argument("--target", type=Path, help="Compare with exported fit.json without editing the original")
    parser.add_argument("--export", type=Path, help="New JSON file with this revision's mechanical inputs")
    parser.add_argument("--out-html", type=Path, help="New standalone HTML workbench outside the source")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        outputs = [p.resolve() for p in (args.export, args.out_html) if p]
        if len(set(outputs)) != len(outputs) or any(p.exists() or p.is_relative_to(args.draft.resolve()) for p in outputs):
            raise ValueError("请将各项输出写入原草案外不同的新文件")
        report, context, selected = inspect(args.draft, args.target)
        items = []
        if args.export:
            items.append((args.export, json.dumps(report["current"], ensure_ascii=False, allow_nan=False, indent=2) + "\n"))
        if args.out_html:
            items.append((args.out_html, render(*context, selected=selected, issues=report["issues"])))
        for path, text in items:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8", newline="\n") as f:
                f.write(text)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        else:
            base = report["current"]
            board = base["board"]
            print(f"[{'PASS' if report['ok'] else 'REVIEW'}] {base['source']['revision']} · "
                  f"{board['width_mm']:g} × {board['height_mm']:g} mm · {len(base['mounting_holes'])} 孔")
            for port in base["ports"]:
                print(f"{port['designator']} · {port['edge']} · 沿边中心坐标 {port['offset_mm']:g} mm")
            for message in report["issues"]:
                print(f"[REVIEW] {message}")
            if report.get("proposal"):
                print("\n".join(fit.describe(report["proposal"])))
            if args.target:
                print("机械目标已匹配" if report["targetMatches"] else "与目标不符，原件未改动")
            for path, _ in items:
                print(path)
        return int(not report["ok"])
    except (ValueError, TypeError, KeyError, OSError, IndexError, AttributeError, OverflowError, RecursionError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False) if args.json else f"[FAIL] {error}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
