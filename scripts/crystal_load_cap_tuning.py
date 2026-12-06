#!/usr/bin/env python3
"""
crystal_load_cap_tuning.py - Crystal Measured-PPM Pullability & C1/C2 E12 Trim Capacitor Solver (`eda_skill.py xtal-tune`).

Answers the classic hardware bring-up question: "My crystal measures +45 ppm fast — what C1/C2 should I solder?"
  1. Computes crystal pullability sensitivity TS = C_m / (2 * (C_0 + C_L)^2) in ppm/pF.
  2. Solves required delta-C_L and symmetric pin-capacitor delta (2 * delta-C_L) to zero the measured frequency error.
  3. Snaps to nearest standard E12 pF value and audits residual PPM error vs protocol limit (e.g. BLE +/-40ppm, USB +/-500ppm).

Usage:
  python scripts/crystal_load_cap_tuning.py --measured-ppm 45 --cl-pf 12 --c-pin-pf 15 --cm-ff 15 --c0-pf 3.0 --max-ppm 20
"""
from __future__ import annotations

import argparse
import json


E12_PF = (
    1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2,
    10.0, 12.0, 15.0, 18.0, 22.0, 27.0, 33.0, 39.0, 47.0, 56.0, 68.0, 82.0, 100.0,
)


def _nearest_e12(val: float) -> float:
    return min(E12_PF, key=lambda c: abs(c - val))


def solve_xtal_tune(args: argparse.Namespace) -> dict:
    # Pullability TS in ppm/pF: (C_m_pF / (2 * (C_0 + C_L)^2)) * 1e6
    cm_pf = args.cm_ff * 1e-3
    denom = max(1.0, (args.c0_pf + args.cl_pf) ** 2)
    ts_ppm_per_pf = (cm_pf / (2.0 * denom)) * 1e6

    # Positive measured_ppm (running fast) requires MORE load capacitance (+dC_L)
    dcl_req_pf = args.measured_ppm / max(0.01, ts_ppm_per_pf)
    dcpin_req_pf = 2.0 * dcl_req_pf
    cpin_ideal_pf = args.c_pin_pf + dcpin_req_pf

    issues: list[str] = []
    warnings: list[str] = []

    if cpin_ideal_pf < 1.0:
        issues.append(
            f"Required pin capacitance ({cpin_ideal_pf:.1f}pF < 1.0pF): PCB stray capacitance is already too high for this crystal's C_L ({args.cl_pf}pF) -- "
            f"shorten crystal traces or pick a higher-C_L crystal"
        )
        cpin_e12 = 1.0
    else:
        cpin_e12 = _nearest_e12(cpin_ideal_pf)

    actual_dcl = (cpin_e12 - args.c_pin_pf) / 2.0
    residual_ppm = args.measured_ppm - (actual_dcl * ts_ppm_per_pf)

    if abs(residual_ppm) > args.max_ppm:
        issues.append(
            f"Residual frequency error after E12 tuning ({residual_ppm:+.1f} ppm) still exceeds +/-{args.max_ppm:.0f} ppm target: "
            f"use asymmetric C1/C2 pair or E24 capacitor values"
        )
    if cpin_e12 > 47.0:
        warnings.append(f"Large load capacitor ({cpin_e12:.0f}pF > 47pF): verify oscillator startup gain margin (eda_skill.py xtal-calc)")

    return {
        "passed": len(issues) == 0,
        "results": {
            "ts_ppm_per_pf": round(ts_ppm_per_pf, 2),
            "cpin_ideal_pf": round(cpin_ideal_pf, 2),
            "cpin_e12_pf": cpin_e12,
            "residual_ppm": round(residual_ppm, 1),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Crystal measured-PPM pullability & C1/C2 E12 trim capacitor solver")
    ap.add_argument("--measured-ppm", type=float, required=True, help="Measured frequency offset in ppm (+ = fast, - = slow)")
    ap.add_argument("--cl-pf", type=float, default=12.0, help="Crystal datasheet nominal load capacitance C_L in pF (default: 12)")
    ap.add_argument("--c-pin-pf", type=float, default=15.0, help="Currently populated symmetric C1=C2 value in pF (default: 15)")
    ap.add_argument("--cm-ff", type=float, default=15.0, help="Crystal motional capacitance C_m in fF (default: 15; ~3 for 32kHz)")
    ap.add_argument("--c0-pf", type=float, default=3.0, help="Crystal shunt capacitance C_0 in pF (default: 3.0)")
    ap.add_argument("--max-ppm", type=float, default=20.0, help="Target residual frequency tolerance +/-ppm (default: 20)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_xtal_tune(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[xtal-tune] {verdict} | TS={r['ts_ppm_per_pf']}ppm/pF | "
            f"Ideal C1/C2={r['cpin_ideal_pf']}pF -> E12 {r['cpin_e12_pf']}pF (residual {r['residual_ppm']:+.1f}ppm)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
