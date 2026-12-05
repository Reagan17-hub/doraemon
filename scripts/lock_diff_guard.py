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


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate PCB snapshot against locked constraints in design_lock.json")
    ap.add_argument("--lock", type=Path, required=True, help="Path to design_lock.json")
    ap.add_argument("--snapshot", type=Path, required=True, help="Path to current PCB snapshot JSON")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    lock = json.loads(args.lock.read_text(encoding="utf-8-sig"))
    snap = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))

    violations = []
    checked = {"boardOutline": False, "stackup": False, "lockedComponents": 0, "lockedNets": 0, "budgets": 0}

    # 1. Board outline check
    l_board = lock.get("board_outline")
    s_board = snap.get("board_outline")
    if l_board and s_board:
        checked["boardOutline"] = True
        tol = float(l_board.get("tolerance_mm", 0.05))
        dw = abs(float(s_board["width_mm"]) - float(l_board["width_mm"]))
        dh = abs(float(s_board["height_mm"]) - float(l_board["height_mm"]))
        if dw > tol or dh > tol:
            violations.append(
                f"Board outline drifted: locked {l_board['width_mm']}x{l_board['height_mm']}mm, "
                f"got {s_board['width_mm']}x{s_board['height_mm']}mm (tol {tol}mm)"
            )

    # 2. Stackup check
    l_stack = lock.get("stackup")
    s_stack = snap.get("stackup")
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
        tol = float(lc.get("tolerance_mm", 0.05))
        if lc.get("layer") is not None and str(sc.get("layer")) != str(lc["layer"]):
            violations.append(f"Locked component '{ref}' moved layer: locked {lc['layer']}, got {sc.get('layer')}")
        dist = math.hypot(float(sc["x_mm"]) - float(lc["x_mm"]), float(sc["y_mm"]) - float(lc["y_mm"]))
        if dist > tol:
            violations.append(
                f"Locked component '{ref}' drifted {dist:.3f}mm: locked ({lc['x_mm']},{lc['y_mm']}), "
                f"got ({sc['x_mm']},{sc['y_mm']}) [tol {tol}mm]"
            )
        if lc.get("rotation") is not None:
            r_diff = abs((float(sc.get("rotation", 0)) - float(lc["rotation"])) % 360)
            r_diff = min(r_diff, 360 - r_diff)
            if r_diff > 0.5:
                violations.append(f"Locked component '{ref}' rotated: locked {lc['rotation']}deg, got {sc.get('rotation')}deg")

    # 4. Locked nets
    has_nets = "nets" in snap and snap.get("nets") is not None
    snap_nets = set(snap.get("nets") or [])
    for ln in (lock.get("locked_nets") or []):
        checked["lockedNets"] += 1
        if has_nets and ln not in snap_nets:
            violations.append(f"Locked net '{ln}' missing from PCB snapshot")

    # 5. Budget checks (if provided in snapshot metrics)
    l_bud = lock.get("budgets") or {}
    s_met = snap.get("metrics") or {}
    for b_key, m_key, label in [
        ("max_bom_cost_usd", "bom_cost_usd", "BOM cost (USD)"),
        ("max_5v_ma", "peak_5v_ma", "5V rail current (mA)"),
        ("max_3v3_ma", "peak_3v3_ma", "3V3 rail current (mA)"),
    ]:
        if b_key in l_bud and m_key in s_met and l_bud[b_key] is not None and s_met[m_key] is not None:
            checked["budgets"] += 1
            if float(s_met[m_key]) > float(l_bud[b_key]):
                violations.append(f"{label} exceeded lock budget: {s_met[m_key]} > max {l_bud[b_key]}")

    report = {
        "ok": len(violations) == 0,
        "lockVersion": lock.get("version"),
        "checked": checked,
        "violationCount": len(violations),
        "violations": violations,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Lock Guard (v{report['lockVersion']}): checked={checked}")
        for v in violations:
            print(f"[VIOLATION] {v}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
