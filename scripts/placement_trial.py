"""Try local placement repairs in a copy of a planner JSON and re-audit it."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import tempfile
from copy import deepcopy
from pathlib import Path

from eco_visual_diff import compute_eco_diff, render_diff_html
from lock_diff_guard import check_lock
from netlist_audit import parse_protel2
from pcb_layout_audit import audit_layout
from pcb_place_planner import _rects_overlap


def number(obj, key, *, positive=False):
    value = obj.get(key)
    if type(value) not in (float, int) or not math.isfinite(value) or (positive and value <= 0):
        raise ValueError(f"Invalid {key} for {obj.get('designator', 'board or mounting hole')}")
    return value


def geometry(plan):
    if not isinstance(plan, dict) or not isinstance(plan.get("board"), dict):
        raise ValueError("Expected a placement plan with a board object")
    if plan.get("forceUnlock") or plan.get("unplaced"):
        raise ValueError("Provide a complete placement plan with forceUnlock disabled")
    width = number(plan["board"], "width_mm", positive=True)
    height = number(plan["board"], "height_mm", positive=True)
    holes = []
    for hole in plan.get("mounting_holes", []):
        x, y = number(hole, "x_mm"), number(hole, "y_mm")
        r = number(hole, "keepout_mm", positive=True) if "keepout_mm" in hole else 3.0
        holes.append((x - r, y - r, x + r, y + r))
    parts = {}
    for item in plan["placements"]:
        ref = item.get("designator")
        if not isinstance(ref, str) or not ref.strip() or ref.strip() != ref or ref.upper() in parts:
            raise ValueError(f"Missing, ambiguous or duplicate designator: {ref}")
        if item.get("layer") not in ("Top", "Bottom"):
            raise ValueError(f"Invalid layer for {ref}")
        for key in ("x_mm", "y_mm", "rotation", "w_mm", "h_mm"):
            number(item, key, positive=key in ("w_mm", "h_mm"))
        parts[ref.upper()] = item
    if not parts:
        raise ValueError("No placements found")
    return parts, holes, (width, height)


def rectangle(part):
    angle = math.radians(part["rotation"] % 180)
    c, s = abs(math.cos(angle)), abs(math.sin(angle))
    half_w = (part["w_mm"] * c + part["h_mm"] * s) / 2
    half_h = (part["w_mm"] * s + part["h_mm"] * c) / 2
    x, y = part["x_mm"], part["y_mm"]
    return (x - half_w, y - half_h, x + half_w, y + half_h)


def conflicts(parts, holes, size, gap):
    rects = {ref: rectangle(p) for ref, p in parts.items()}
    issues = []
    seen = {"Top": {}, "Bottom": {}}
    for ref, part in parts.items():
        rect = rects[ref]
        if min(rect[0], rect[1], size[0] - rect[2], size[1] - rect[3]) < -1e-9:
            issues.append(("outside", ref))
        if any(_rects_overlap(rect, h, gap) for h in holes):
            issues.append(("mounting-hole", ref))
        same_side = seen[part["layer"]]
        for other, other_rect in same_side.items():
            if _rects_overlap(rect, other_rect, gap):
                issues.append(("clearance", ref, other))
        same_side[ref] = rect
    return issues


def relocate(ref, parts, holes, size, gap, offsets, acceptable):
    part = parts[ref]
    obstacles = holes + [rectangle(p) for key, p in parts.items()
                         if key != ref and p["layer"] == part["layer"]]
    left, bottom, right, top = rectangle(part)
    for dx, dy in offsets:
        rect = (left + dx, bottom + dy, right + dx, top + dy)
        if min(rect[0], rect[1], size[0] - rect[2], size[1] - rect[3]) < -1e-9:
            continue
        if not any(_rects_overlap(rect, obstacle, gap) for obstacle in obstacles):
            x, y = part["x_mm"], part["y_mm"]
            part["x_mm"], part["y_mm"] = x + dx, y + dy
            if acceptable():
                return True
            part["x_mm"], part["y_mm"] = x, y
    return False


def points(parts):
    return {p["designator"]: {"des": p["designator"], "x": p["x_mm"], "y": p["y_mm"],
                               "layer": p["layer"], "rot": p["rotation"]} for p in parts.values()}


def layout_check(parts, nets, size):
    bbox = {"minX_mm": 0, "minY_mm": 0, "maxX_mm": size[0], "maxY_mm": size[1]}
    return audit_layout(list(points(parts).values()), nets, bbox, max_decoupling_mm=22,
                          max_xtal_mcu_mm=18, max_xtal_cap_mm=12, min_edge_mm=0.5, min_courtyard_mm=0.55)


def regressions(before, after):
    prior = before["warningExcessMm"]
    return sorted(key for key, value in after["warningExcessMm"].items() if value > prior.get(key, 0) + 1e-9)


def audit(plan, lock, nets, gap):
    parts, holes, size = geometry(plan)
    layout = layout_check(parts, nets, size)
    # Design locks use absolute coordinates. The planner stores board-relative positions.
    absolute = [dict(p, x_mm=p["x_mm"] + plan.get("origin_x_mm", 0),
                     y_mm=p["y_mm"] + plan.get("origin_y_mm", 0)) for p in parts.values()]
    mechanical = {key: lock[key] for key in ("board_outline", "locked_components") if key in lock}
    guard = check_lock(mechanical, {"board_outline": plan["board"], "components": absolute})
    issues = conflicts(parts, holes, size, gap)
    return {"ok": not issues and guard["ok"] and layout["ok"], "conflicts": issues,
            "layout": layout, "mechanicalLocks": guard}


def trial(args, report, stage):
    original = args.plan.read_bytes()
    report["sourceSha256"] = hashlib.sha256(original).hexdigest()
    report["kind"] = "placement"
    report["only"] = args.only
    report["lockSha256"] = hashlib.sha256(args.lock.read_bytes()).hexdigest() if args.lock else None
    report["netlistSha256"] = hashlib.sha256(args.net.read_bytes()).hexdigest() if args.net else None
    plan = json.loads(original.decode("utf-8-sig"))
    parts, holes, size = geometry(plan)
    lock = json.loads(args.lock.read_text(encoding="utf-8-sig")) if args.lock else {}
    if not isinstance(lock, dict):
        raise ValueError("Expected a design_lock object")
    nets = parse_protel2(args.net) if args.net else None
    if nets and (not nets["nets"] or not set(nets["components"]).intersection(points(parts))):
        raise ValueError("No usable netlist for this placement plan")
    locked = {ref for ref, p in parts.items() if p.get("lock") or p.get("primitiveLock")}
    locked.update(c["designator"].upper() for c in lock.get("locked_components", []))
    allowed = {ref.upper() for ref in args.only} if args.only else set(parts)
    if allowed - parts.keys():
        raise ValueError(f"Unknown designators: {sorted(allowed - parts.keys())}")
    allowed -= locked
    report.update(locked=sorted(locked), clearanceMm=args.clearance_mm, netlistChecked=bool(nets))
    gap = max(0, args.clearance_mm - 1e-9)
    before = report["before"] = audit(plan, lock, nets, gap)
    if not before["mechanicalLocks"]["ok"]:
        raise ValueError("Baseline violates mechanical locks. Check the revision and coordinate origin.")
    if before["ok"]:
        report.update(ok=True, decision="unchanged", reason="No placement conflicts detected")
        return

    candidate = deepcopy(plan)
    revised, _, _ = geometry(candidate)
    # Search a bounded half-millimetre grid, starting at the nearest free location.
    radius = int(args.max_move_mm * 2)
    offsets = [(i / 2, j / 2) for i in range(-radius, radius + 1) for j in range(-radius, radius + 1)
               if 0 < i*i + j*j <= (args.max_move_mm * 2) ** 2]
    offsets.sort(key=lambda pair: math.hypot(*pair))
    moved = set()
    def acceptable():
        return not regressions(before["layout"], layout_check(revised, nets, size))

    for issue in before["conflicts"]:
        if moved.intersection(issue[1:]):
            continue
        choices = allowed.intersection(issue[1:])
        for ref in sorted(choices, key=lambda r: (parts[r]["w_mm"] * parts[r]["h_mm"], r)):
            if relocate(ref, revised, holes, size, gap, offsets, acceptable):
                moved.add(ref)
                break

    # Reparse the exact serialized artifact that will be published.
    payload = json.dumps(candidate, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    candidate = json.loads(payload)
    after = report["after"] = audit(candidate, lock, nets, gap)
    diff = compute_eco_diff(points(parts), points(geometry(candidate)[0]), locked, tol_mm=0)
    report["moves"] = diff["moved"]
    new_warnings = regressions(before["layout"], after["layout"])
    report["newWarnings"] = new_warnings
    if not after["ok"] or not diff["ok"] or not moved or new_warnings:
        report["reason"] = "Unresolved conflicts, lock drift or new layout warnings"
        return
    for path, key in ((args.plan, "sourceSha256"), (args.lock, "lockSha256"), (args.net, "netlistSha256")):
        if path and hashlib.sha256(path.read_bytes()).hexdigest() != report[key]:
            raise ValueError(f"Input changed during trial: {path}")
    bbox = {"minX_mm": 0, "minY_mm": 0, "maxX_mm": size[0], "maxY_mm": size[1]}
    preview = render_diff_html(diff, bbox, "Placement trial")
    (stage / "changes.html").write_text(preview, encoding="utf-8")
    (stage / "candidate.json").write_bytes(payload)
    report.update(ok=True, decision="keep", reason="Geometry and placement rechecks passed",
                  candidateSha256=hashlib.sha256(payload).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path, help="New trial directory")
    parser.add_argument("--only", nargs="+", help="Restrict moves to these designators")
    parser.add_argument("--lock", type=Path, help="Check board outline and locked placements")
    parser.add_argument("--net", type=Path, help="Protel netlist for proximity checks")
    parser.add_argument("--max-move-mm", type=float, default=10, help="Search radius, 0.5 to 50 mm")
    parser.add_argument("--clearance-mm", type=float, default=0.6)
    args = parser.parse_args()
    if not 0.5 <= args.max_move_mm <= 50 or not math.isfinite(args.clearance_mm) or args.clearance_mm < 0:
        parser.error("Invalid search radius or clearance")
    report = {"ok": False, "decision": "discard", "maxMoveMm": args.max_move_mm}
    try:
        if args.out_dir.exists() or args.out_dir.is_symlink():
            raise FileExistsError(f"Choose a fresh trial directory: {args.out_dir}")
        args.out_dir.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.out_dir.parent) as temp:
            stage = Path(temp) / "result"
            stage.mkdir()
            try:
                trial(args, report, stage)
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError) as error:
                report.update(reason=str(error), error=str(error))
            if not report["ok"]:
                for name in ("candidate.json", "changes.html"):
                    (stage / name).unlink(missing_ok=True)
            (stage / "trial.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
            stage.rename(args.out_dir)
    except OSError as error:
        print(json.dumps({"ok": False, "decision": "discard", "error": str(error)}))
        return 2
    print(json.dumps(report, indent=2))
    return int(not report["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
