#!/usr/bin/env python3
"""
lock_diff_guard.py - Enforces design_lock.json invariants across initial builds and incremental ECO revisions.

Checks:
  - Board outline dimensions (width_mm, height_mm) within tolerance
  - Copper stackup layer count & inner layer names/nets
  - Locked component positions (x_mm, y_mm), layer, and rotation within tolerance
  - Locked nets still present in snapshot
  - Optional BOM cost / power budget limits

Usage:
  python lock_diff_guard.py --lock design_lock.json --snapshot pcb_snapshot.json [--json]
"""
import argparse
import json
import math
import sys
from pathlib import Path


def measurement(fields, key, context, violations):
    try:
        raw = fields[key]
        if isinstance(raw, bool):
            raise ValueError
        value = float(raw)
        if math.isfinite(value):
            return value
    except (KeyError, ValueError, TypeError, OverflowError):
        pass
    violations.append(f"{context}: missing or invalid {key}")
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate PCB snapshot against locked constraints in design_lock.json")
    ap.add_argument("--lock", type=Path, required=True, help="Path to design_lock.json")
    ap.add_argument("--snapshot", type=Path, required=True, help="Path to current PCB snapshot JSON")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    lock = json.loads(args.lock.read_text(encoding="utf-8-sig"))
    snap = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))

    report = check_lock(lock, snap)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Lock Guard (v{report['lockVersion']}): checked={report['checked']}")
        for violation in report["violations"]:
            print(f"[VIOLATION] {violation}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")
    return 0 if report["ok"] else 1


def check_lock(lock, snap):
    violations = []
    checked = {"boardOutline": False, "stackup": False, "lockedComponents": 0, "lockedNets": 0, "budgets": 0}

    # 1. Board outline check
    l_board = lock.get("board_outline")
    s_board = snap.get("board_outline")
    if l_board:
        measured = s_board if isinstance(s_board, dict) else {}
        tol = measurement({"tolerance_mm": l_board.get("tolerance_mm", 0.05)}, "tolerance_mm", "Outline lock", violations)
        for key in ("width_mm", "height_mm"):
            expected = measurement(l_board, key, "Outline lock", violations)
            actual = measurement(measured, key, "PCB outline", violations)
            if None not in (expected, actual, tol) and abs(actual - expected) > tol + 1e-12:
                violations.append(f"Board outline {key} drifted: locked {expected}, got {actual} (tol {tol}mm)")
        checked["boardOutline"] = all(key in measured for key in ("width_mm", "height_mm"))

    # 2. Stackup check
    l_stack = lock.get("stackup")
    s_stack = snap.get("stackup")
    if l_stack and not s_stack:
        violations.append("PCB snapshot missing locked stackup")
    if l_stack and s_stack:
        checked["stackup"] = True
        if int(s_stack.get("copper_layers", 0)) != int(l_stack.get("copper_layers", 0)):
            violations.append(
                f"Stackup copper layers changed: locked {l_stack['copper_layers']}L, got {s_stack.get('copper_layers')}L"
            )
        for inner_key, expected_net in (l_stack.get("inner_planes") or {}).items():
            actual = (s_stack.get("inner_planes") or {}).get(inner_key)
            if actual != expected_net:
                violations.append(f"Inner plane {inner_key} changed: locked '{expected_net}', got '{actual}'")
        if l_stack.get("forbid_inner_signal_tracks", True):
            inner_tracks = int(s_stack.get("inner_signal_track_count", 0))
            if inner_tracks > 0:
                violations.append(f"Inner plane layers contain {inner_tracks} signal tracks (forbidden by stackup lock)")

    # 3. Locked components (exact mechanical position, layer, rotation)
    snap_comps = {c["designator"]: c for c in (snap.get("components") or [])}
    for lc in (lock.get("locked_components") or []):
        checked["lockedComponents"] += 1
        ref = lc["designator"]
        sc = snap_comps.get(ref)
        if not sc:
            violations.append(f"Locked component '{ref}' is MISSING from PCB snapshot!")
            continue
        tol = measurement(lc, "tolerance_mm", ref, violations) if "tolerance_mm" in lc else 0.05
        sides = {"top": "1", "toplayer": "1", "bottom": "2", "bottomlayer": "2"}
        actual_side = str(sc.get("layer")).lower()
        locked_side = str(lc.get("layer")).lower()
        if lc.get("layer") is not None and sides.get(actual_side, actual_side) != sides.get(locked_side, locked_side):
            violations.append(f"Locked component '{ref}' moved layer: locked {lc['layer']}, got {sc.get('layer')}")
        position = [measurement(sc, key, ref, violations) for key in ("x_mm", "y_mm")]
        target = [measurement(lc, key, f"Lock {ref}", violations) for key in ("x_mm", "y_mm")]
        if None in position or None in target or tol is None:
            continue
        dist = math.dist(position, target)
        if dist > tol + 1e-12:
            violations.append(
                f"Locked component '{ref}' drifted {dist:.3f}mm: locked ({lc['x_mm']},{lc['y_mm']}), "
                f"got ({sc['x_mm']},{sc['y_mm']}) [tol {tol}mm]"
            )
        if lc.get("rotation") is not None:
            actual = measurement(sc, "rotation", f"Locked component {ref}", violations)
            expected = measurement(lc, "rotation", f"Component lock {ref}", violations)
            if actual is None or expected is None:
                continue
            r_diff = abs((actual - expected) % 360)
            r_diff = min(r_diff, 360 - r_diff)
            if r_diff > 0.5:
                violations.append(f"Locked component '{ref}' rotated: locked {lc['rotation']}deg, got {sc.get('rotation')}deg")

    # 4. Locked nets
    locked_nets = lock.get("locked_nets") or []
    if locked_nets:
        nets = snap.get("nets")
        if not isinstance(nets, list) or not all(isinstance(net, str) for net in nets):
            violations.append("PCB snapshot must supply nets as a list of net names to verify locked nets")
        else:
            snap_nets = set(nets)
            for net in locked_nets:
                checked["lockedNets"] += 1
                if net not in snap_nets:
                    violations.append(f"Locked net '{net}' missing from PCB snapshot")

    # 5. Verify each configured budget against its snapshot metric.
    l_bud = lock.get("budgets") or {}
    s_met = snap.get("metrics") or {}
    for b_key, m_key, label in [
        ("max_bom_cost_usd", "bom_cost_usd", "BOM cost (USD)"),
        ("max_5v_ma", "peak_5v_ma", "5V rail current (mA)"),
        ("max_3v3_ma", "peak_3v3_ma", "3V3 rail current (mA)"),
    ]:
        if l_bud.get(b_key) is None:
            continue
        limit = measurement(l_bud, b_key, "Design budget", violations)
        actual = measurement(s_met if isinstance(s_met, dict) else {}, m_key, "PCB metrics", violations)
        if actual is None or limit is None:
            continue
        checked["budgets"] += 1
        if actual > limit:
            violations.append(f"{label} exceeded lock budget: {actual} > max {limit}")

    return {
        "ok": len(violations) == 0,
        "lockVersion": lock.get("version"),
        "checked": checked,
        "violationCount": len(violations),
        "violations": violations,
    }

if __name__ == "__main__":
    sys.exit(main())
