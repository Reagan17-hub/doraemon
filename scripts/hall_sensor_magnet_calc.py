#!/usr/bin/env python3
"""
hall_sensor_magnet_calc.py - Hall-Effect Sensor Axial Flux B(z), Neodymium Thermal Derating & B_op Margin Auditor (`eda_skill.py hall-calc`).

Prevents missed lid/door/RPM triggers on Hall-effect switches (A3144 / DRV5032 / AH3362):
  1. Computes exact on-axis magnetic flux density B(z) of a cylindrical NdFeB magnet (N35/N42/N52) at air gap z.
  2. Applies NdFeB reversible temperature derating (-0.12%%/C above 25C) & flags >80C irreversible demagnetization.
  3. Verifies hot axial flux B_hot >= 1.5x sensor datasheet B_op_max (ensures reliable trigger across mechanical tolerances).

Usage:
  python scripts/hall_sensor_magnet_calc.py --grade N52 --dia-mm 6.0 --thick-mm 3.0 --gap-mm 5.0 --bop-max-mt 10.0 --tamb-c 55
"""
from __future__ import annotations

import argparse
import json
import math


GRADE_BR_MT = {
    "N35": 1210.0,
    "N42": 1320.0,
    "N48": 1400.0,
    "N52": 1440.0,
}


def audit_hall_magnet(args: argparse.Namespace) -> dict:
    br_25 = GRADE_BR_MT[args.grade]
    dt = max(0.0, args.tamb_c - 25.0)
    br_hot = br_25 * max(0.60, 1.0 - 0.0012 * dt)

    r = args.dia_mm / 2.0
    l = args.thick_mm
    z = max(0.0, args.gap_mm)

    # Exact axial field of a uniformly magnetized cylinder along its symmetry axis
    term1 = (z + l) / math.sqrt((z + l) ** 2 + r * r)
    term2 = z / math.sqrt(z * z + r * r)
    b_hot_mt = 0.5 * br_hot * (term1 - term2)
    margin_x = b_hot_mt / max(0.1, args.bop_max_mt)

    issues: list[str] = []
    warnings: list[str] = []

    if args.tamb_c > 80.0:
        issues.append(
            f"Ambient temperature ({args.tamb_c:.0f}C > 80C) exceeds standard {args.grade} NdFeB max operating temp: "
            f"irreversible demagnetization -- specify N35SH (150C) or SmCo magnet"
        )
    if margin_x < 1.5 - 1e-6:
        issues.append(
            f"Hot axial flux ({b_hot_mt:.2f} mT @ {z:.1f}mm gap) < 1.5x B_op_max ({args.bop_max_mt * 1.5:.2f} mT, ratio={margin_x:.2f}x): "
            f"unreliable trigger -- reduce air gap, use larger magnet, or pick higher-sensitivity Hall IC (e.g. DRV5032 B_op=3mT)"
        )
    elif margin_x < 2.0:
        warnings.append(f"Moderate magnetic trigger margin ({margin_x:.2f}x; >= 2.0x ideal for lateral misalignment)")

    return {
        "passed": len(issues) == 0,
        "results": {
            "grade": args.grade,
            "b_hot_mt": round(b_hot_mt, 2),
            "bop_max_mt": args.bop_max_mt,
            "margin_x": round(margin_x, 2),
            "gap_mm": z,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Hall-effect sensor cylindrical NdFeB axial flux B(z) & trigger margin auditor")
    ap.add_argument("--grade", choices=tuple(GRADE_BR_MT.keys()), default="N52", help="NdFeB magnet grade (default: N52)")
    ap.add_argument("--dia-mm", type=float, required=True, help="Cylindrical magnet diameter in mm")
    ap.add_argument("--thick-mm", type=float, required=True, help="Cylindrical magnet axial thickness in mm")
    ap.add_argument("--gap-mm", type=float, required=True, help="Air gap from magnet face to Hall sensor die in mm")
    ap.add_argument("--bop-max-mt", type=float, default=10.0, help="Hall sensor datasheet worst-case operate point B_op_max in mT (default: 10)")
    ap.add_argument("--tamb-c", type=float, default=55.0, help="Max ambient temperature in C (default: 55)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_hall_magnet(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[hall-calc] {verdict} ({r['grade']}) | B({r['gap_mm']}mm)={r['b_hot_mt']}mT vs B_op_max={r['bop_max_mt']}mT "
            f"({r['margin_x']}x margin)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
