"""Try local placement repairs in a copy of a planner JSON and re-audit it."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import re
import tempfile
from copy import deepcopy
from pathlib import Path

from eco_visual_diff import compute_eco_diff, render_diff_html
from draft_support.catalogue import FIELDS, resolve
from draft_support.mechanics import checked_holes, hole_conflict, rotated_size
from lock_diff_guard import check_lock
from netlist_audit import parse_protel2
from pcb_layout_audit import audit_layout
from pcb_place_planner import _rects_overlap, render_pcb_plan_svg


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
    holes = checked_holes(plan.get("mounting_holes", []), width, height)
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
    w, h = rotated_size(part["w_mm"], part["h_mm"], part["rotation"])
    half_w, half_h = w / 2, h / 2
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
        if any(hole_conflict(rect, h, gap) for h in holes):
            issues.append(("mounting-hole", ref))
        same_side = seen[part["layer"]]
        for other, other_rect in same_side.items():
            if _rects_overlap(rect, other_rect, gap):
                issues.append(("clearance", ref, other))
        same_side[ref] = rect
    return issues


def relocate(ref, parts, holes, size, gap, offsets, acceptable):
    part = parts[ref]
    obstacles = [rectangle(p) for key, p in parts.items() if key != ref and p["layer"] == part["layer"]]
    left, bottom, right, top = rectangle(part)
    for dx, dy in offsets:
        rect = (left + dx, bottom + dy, right + dx, top + dy)
        if min(rect[0], rect[1], size[0] - rect[2], size[1] - rect[3]) < -1e-9:
            continue
        if not (any(hole_conflict(rect, h, gap) for h in holes)
                or any(_rects_overlap(rect, obstacle, gap) for obstacle in obstacles)):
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


def mechanical_lock_check(plan, parts, lock):
    # Design locks use absolute coordinates. The planner stores board-relative positions.
    absolute = [dict(p, x_mm=p["x_mm"] + plan.get("origin_x_mm", 0),
                     y_mm=p["y_mm"] + plan.get("origin_y_mm", 0)) for p in parts.values()]
    mechanical = {key: lock[key] for key in ("board_outline", "locked_components") if key in lock}
    return check_lock(mechanical, {"board_outline": plan["board"], "components": absolute})


def audit(plan, lock, nets, gap):
    parts, holes, size = geometry(plan)
    layout = layout_check(parts, nets, size)
    guard = mechanical_lock_check(plan, parts, lock)
    issues = conflicts(parts, holes, size, gap)
    return {"ok": not issues and guard["ok"] and layout["ok"], "conflicts": issues,
            "layout": layout, "mechanicalLocks": guard}


def recover_position(args, plan, allowed, conflicts, history):
    """Treat SVG label positions as hints only. Require the exact original planner bytes."""
    preview = args.plan.parent / "pcb_plan_preview.svg"
    expected = history.get("pcb_placement_plan.json")
    if not expected or not history.get(preview.name) or not preview.is_file():
        return None
    svg = preview.read_bytes()
    if hashlib.sha256(svg).hexdigest() != history[preview.name]:
        return None
    # Only read labels in our own preview format. Never load or execute SVG resources.
    pattern = r'<text x="(-?\d+\.\d)" y="(-?\d+\.\d)" text-anchor="middle" [^>]*>([^<]+)</text>'
    text = svg.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    proposal = deepcopy(plan)
    parts, _, (_, height) = geometry(proposal)
    affected = allowed & {ref for issue in conflicts for ref in issue[1:]}
    restored = set()
    for x, y, label in re.findall(pattern, text):
        ref = html.unescape(label).upper()
        if ref not in affected:
            continue
        # Inverse of the preview scale (12 px/mm), padding (40 px) and label offset (4 px).
        xx = round((float(x) - 40) / 12, 2)
        yy = round(height - (float(y) - 44) / 12, 2)
        part = parts[ref]
        distance = math.hypot(xx - part["x_mm"], yy - part["y_mm"])
        if distance > args.max_move_mm + 1e-9 or ref in restored:
            return None
        if distance:
            part.update(x_mm=xx, y_mm=yy)
            restored.add(ref)
    if not restored or render_pcb_plan_svg(proposal) != text:
        return None
    body = json.dumps(proposal, ensure_ascii=False, indent=2, allow_nan=False)
    for newline in ("\n", "\r\n"):
        for end in ("", "\n"):
            payload = (body + end).replace("\n", newline).encode()
            if hashlib.sha256(payload).hexdigest() == expected:
                return proposal, restored, payload
    return None


def trial(args, report, stage, *, history=None):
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
    for ref, part in parts.items():
        if not part.get("footprintSource"):
            continue  # Legacy coordinate-only plans have no catalogue binding.
        identity = resolve(part)
        if any(identity.get(key) != part.get(key) for key in FIELDS):
            raise ValueError(f"{ref}: incomplete placement identity")
        if nets:
            component = nets["components"].get(ref, {})
            for key in ("lcsc", "footprint"):
                if component.get(key) and component[key] != identity.get(key):
                    raise ValueError(f"{ref}: placement and netlist disagree on {key}")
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

    exact = recover_position(args, plan, allowed, before["conflicts"], history) if history else None
    if exact:
        check = audit(exact[0], lock, nets, gap)
        if not check["ok"] or regressions(before["layout"], check["layout"]):
            exact = None
    candidate = exact[0] if exact else deepcopy(plan)
    revised, _, _ = geometry(candidate)
    # Search a bounded half-millimetre grid, starting at the nearest free location.
    radius = int(args.max_move_mm * 2)
    offsets = [(i / 2, j / 2) for i in range(-radius, radius + 1) for j in range(-radius, radius + 1)
               if 0 < i*i + j*j <= (args.max_move_mm * 2) ** 2]
    offsets.sort(key=lambda pair: math.hypot(*pair))
    moved = exact[1] if exact else set()
    def acceptable():
        return not regressions(before["layout"], layout_check(revised, nets, size))

    for issue in ([] if exact else before["conflicts"]):
        if moved.intersection(issue[1:]):
            continue
        choices = allowed.intersection(issue[1:])
        for ref in sorted(choices, key=lambda r: (parts[r]["w_mm"] * parts[r]["h_mm"], r)):
            if relocate(ref, revised, holes, size, gap, offsets, acceptable):
                moved.add(ref)
                break

    # Reparse the exact serialized artifact that will be published.
    payload = exact[2] if exact else json.dumps(candidate, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    if exact:
        report["restoredFromPreview"] = history["pcb_plan_preview.svg"]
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
