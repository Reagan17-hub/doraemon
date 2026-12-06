#!/usr/bin/env python3
"""
pcb_via_current_calc.py - IPC-2152 Via Current Capacity, Parallel Via Count & Inductance Solver (`eda_skill.py via-calc`).

Computes plated-through-hole (PTH) via ampacity, DC resistance, voltage drop, and parasitic inductance
for JLCPCB/standard FR-4 boards (default 20 um / 0.8 mil copper barrel plating):
  1. Single-via barrel cross-section & IPC-2221/2152 ampacity at target temperature rise (`--dt-c`).
  2. Minimum parallel vias needed (`1.25x` safety margin) for `--current-a`; audits `--actual-vias`.
  3. Parasitic via inductance L_via = 0.2 * h * (ln(4*h/d) + 1) nH (critical for decoupling/RF vias).

Usage:
  python scripts/pcb_via_current_calc.py --drill-mm 0.3 --current-a 3.0 --board-thick-mm 1.6 --dt-c 20 --actual-vias 4
"""
from __future__ import annotations

import argparse
import json
import math


def solve_via(args: argparse.Namespace) -> dict:
    # Plated copper barrel cross-section (mm^2) & mil^2
    t_mm = args.plating_um / 1000.0
    d_in = max(0.05, args.drill_mm - 2.0 * t_mm)
    area_mm2 = math.pi * ((args.drill_mm / 2.0) ** 2 - (d_in / 2.0) ** 2)
    area_mil2 = area_mm2 * 1550.003

    # IPC-2221 external-equivalent conservative barrel current capacity: I = 0.048 * dT^0.44 * A_mil2^0.725
    i_single_a = 0.048 * (args.dt_c ** 0.44) * (area_mil2 ** 0.725)
    # DC resistance of copper barrel (rho = 1.72e-5 Ohm*mm @ 20C, ~2.0e-5 @ 60C)
    r_single_mohm = (2.0e-5 * args.board_thick_mm / max(1e-6, area_mm2)) * 1000.0

    # Goldfarb/Bogatin via inductance approximation (nH): L = 0.2 * h_mm * (ln(4*h/d) + 1)
    l_single_nh = 0.2 * args.board_thick_mm * (math.log(max(1.1, 4.0 * args.board_thick_mm / args.drill_mm)) + 1.0)

    req_vias = max(1, math.ceil((args.current_a * 1.25) / max(0.05, i_single_a)))
    n_used = args.actual_vias if args.actual_vias is not None else req_vias
    v_drop_mv = (args.current_a * (r_single_mohm / max(1, n_used)))

    issues: list[str] = []
    warnings: list[str] = []

    if args.drill_mm < 0.15:
        issues.append(f"Via drill ({args.drill_mm} mm) < 0.15 mm JLCPCB mechanical micro-drill minimum")
    if args.actual_vias is not None and args.actual_vias < req_vias:
        issues.append(
            f"Insufficient parallel vias: {args.actual_vias}x {args.drill_mm}mm vias carry {args.actual_vias * i_single_a:.2f}A "
            f"(need >= {req_vias} vias for {args.current_a:.2f}A with 1.25x safety margin)"
        )
    if args.board_thick_mm / max(0.05, args.drill_mm) > 10.0:
        warnings.append(f"High via aspect ratio ({args.board_thick_mm / args.drill_mm:.1f}:1 > 10:1): verify fab plating reliability")

    return {
        "passed": len(issues) == 0,
        "results": {
            "single_via_ampacity_a": round(i_single_a, 2),
            "single_via_r_mohm": round(r_single_mohm, 3),
            "single_via_l_nh": round(l_single_nh, 2),
            "required_vias": req_vias,
            "v_drop_mv": round(v_drop_mv, 3),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="IPC-2152 via current capacity, parallel via count & inductance solver")
    ap.add_argument("--drill-mm", type=float, default=0.3, help="Finished via drill diameter in mm (default: 0.3)")
    ap.add_argument("--plating-um", type=float, default=20.0, help="Copper barrel plating thickness in um (default: 20)")
    ap.add_argument("--board-thick-mm", type=float, default=1.6, help="PCB thickness in mm (default: 1.6)")
    ap.add_argument("--current-a", type=float, required=True, help="Continuous DC current transitioning layers (A)")
    ap.add_argument("--dt-c", type=float, default=20.0, help="Allowed via temperature rise in C (default: 20)")
    ap.add_argument("--actual-vias", type=int, default=None, help="Optional actual parallel via count to audit")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_via(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[via-calc] {verdict} | {args.drill_mm}mm via: {r['single_via_ampacity_a']}A/via, {r['single_via_r_mohm']}mOhm, "
            f"{r['single_via_l_nh']}nH | need >= {r['required_vias']} vias for {args.current_a}A (drop={r['v_drop_mv']}mV)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
