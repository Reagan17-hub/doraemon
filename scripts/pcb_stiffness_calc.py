#!/usr/bin/env python3
"""
pcb_stiffness_calc.py - PCB Flex Deflection, Mounting Span & MLCC Microstrain Auditor (`eda_skill.py mech-flex`).

Prevents field MLCC flex-cracking under USB-C plug-in, tactile button press, or pogo-pin clamping:
  1. Models simply-supported FR-4 plate strip (E = 18,000 MPa) across unsupported span `L` (`--span-mm`),
     effective width `b` (`--width-mm`), thickness `t` (`--thick-mm`), and center force `F` (`--force-n`).
  2. Computes peak deflection `delta = F * L^3 / (48 * E * I)` (mm) and peak outer-fiber microstrain
     `eps_ue = (3 * F * L) / (2 * E * b * t^2) * 1e6`.
  3. Flags MLCC flex-crack hazard when `eps_ue > 500 uE` (standard Murata/IPC limit for 0805/1206 MLCCs).

Usage:
  python scripts/pcb_stiffness_calc.py --span-mm 60 --width-mm 40 --thick-mm 1.6 --force-n 15
"""
from __future__ import annotations

import argparse
import json

FR4_E_MPA = 18000.0  # N/mm^2


def solve_flex(args: argparse.Namespace) -> dict:
    l_mm, b_mm, t_mm, f_n = args.span_mm, args.width_mm, args.thick_mm, args.force_n
    inertia_mm4 = (b_mm * (t_mm ** 3)) / 12.0
    deflect_mm = (f_n * (l_mm ** 3)) / (48.0 * FR4_E_MPA * max(1e-6, inertia_mm4))
    # Max bending stress sigma = M*c/I = (3*F*L)/(2*b*t^2); strain = sigma / E
    strain_ue = ((3.0 * f_n * l_mm) / (2.0 * FR4_E_MPA * b_mm * (t_mm ** 2))) * 1e6

    issues: list[str] = []
    warnings: list[str] = []

    if strain_ue > args.max_strain_ue:
        issues.append(
            f"PCB surface strain ({strain_ue:.0f} uE) exceeds MLCC flex-crack limit ({args.max_strain_ue:.0f} uE): "
            f"add center standoff to shorten span ({l_mm}mm), upgrade to 1.6mm/2.0mm PCB, or use soft-termination MLCCs"
        )
    elif strain_ue > args.max_strain_ue * 0.70:
        warnings.append(f"Moderate PCB flex strain ({strain_ue:.0f} uE): keep 0805/1206 MLCCs >= 5mm from mounting holes & buttons")

    if l_mm > 80.0 and t_mm <= 1.0:
        warnings.append(f"Long thin board ({l_mm}mm span @ {t_mm}mm thick): high risk of reflow bow/twist")

    return {
        "passed": len(issues) == 0,
        "results": {
            "deflection_mm": round(deflect_mm, 3),
            "surface_strain_ue": round(strain_ue, 1),
            "mlcc_limit_ue": args.max_strain_ue,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="PCB flex deflection, mounting span & MLCC microstrain auditor")
    ap.add_argument("--span-mm", type=float, required=True, help="Longest unsupported distance between standoffs (mm)")
    ap.add_argument("--width-mm", type=float, default=40.0, help="Effective board width carrying load (mm)")
    ap.add_argument("--thick-mm", type=float, default=1.6, help="PCB thickness (0.8, 1.0, 1.2, 1.6, 2.0 mm)")
    ap.add_argument("--force-n", type=float, default=15.0, help="Applied button/connector/jig force in Newtons (default: 15N)")
    ap.add_argument("--max-strain-ue", type=float, default=500.0, help="Max allowed MLCC microstrain limit (default: 500 uE)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_flex(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[mech-flex] {verdict} | span={args.span_mm}mm t={args.thick_mm}mm F={args.force_n}N | "
            f"deflect={r['deflection_mm']}mm | strain={r['surface_strain_ue']} uE (limit {r['mlcc_limit_ue']} uE)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
