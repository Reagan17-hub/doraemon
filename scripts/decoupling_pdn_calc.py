#!/usr/bin/env python3
"""
decoupling_pdn_calc.py - PDN Target Impedance (Z_target), MLCC SRF & Anti-Resonance Auditor (`eda_skill.py pdn-cap`).

Evaluates high-speed MCU/FPGA decoupling capacitor networks:
  1. Computes target PDN impedance Z_target = (V_rail * ripple_pct / 100) / dI_step.
  2. Computes MLCC Self-Resonant Frequency SRF = 1 / (2 * pi * sqrt(ESL * C)) by package (`0402`=0.5nH,
     `0603`=0.7nH, `0805`=1.0nH) and parallel bank impedance at `--f-target-mhz`.
  3. Checks value-spacing ratios across `--caps-uf` to warn/fail on wide anti-resonance gaps (> 100x jump).

Usage:
  python scripts/decoupling_pdn_calc.py --vrail 3.3 --ripple-pct 3 --di-a 0.5 --package 0402 --caps-uf 10 1 0.1 --count-per-val 2 --f-target-mhz 20
"""
from __future__ import annotations

import argparse
import json
import math

PKG_ESL_NH = {"0402": 0.5, "0603": 0.7, "0805": 1.0, "1206": 1.3}


def solve_pdn_caps(args: argparse.Namespace) -> dict:
    z_target = (args.vrail * (args.ripple_pct / 100.0)) / max(0.01, args.di_a)
    esl_h = PKG_ESL_NH[args.package] * 1e-9
    esr = args.esr_ohm
    w = 2.0 * math.pi * (args.f_target_mhz * 1e6)

    caps_sorted = sorted([c for c in args.caps_uf if c > 0], reverse=True)
    y_total_re = 0.0
    y_total_im = 0.0
    cap_details = []

    for c_uf in caps_sorted:
        c_f = c_uf * 1e-6
        srf_mhz = (1.0 / (2.0 * math.pi * math.sqrt(max(1e-24, esl_h * c_f)))) / 1e6
        x_net = (w * esl_h) - (1.0 / max(1e-18, w * c_f))
        z_sq = (esr ** 2) + (x_net ** 2)
        # Parallel admittance of count_per_val identical capacitors
        y_total_re += args.count_per_val * (esr / z_sq)
        y_total_im += args.count_per_val * (-x_net / z_sq)
        cap_details.append({"c_uf": c_uf, "qty": args.count_per_val, "srf_mhz": round(srf_mhz, 2)})

    y_mag = math.hypot(y_total_re, y_total_im)
    z_bank = (1.0 / y_mag) if y_mag > 0 else 999.0

    issues: list[str] = []
    warnings: list[str] = []

    if z_bank > z_target:
        issues.append(
            f"PDN bank impedance at {args.f_target_mhz}MHz ({z_bank:.3f} Ohm) exceeds Z_target ({z_target:.3f} Ohm): "
            f"add more parallel {args.package} decoupling caps or lower ESL"
        )

    for i in range(len(caps_sorted) - 1):
        ratio = caps_sorted[i] / max(1e-9, caps_sorted[i + 1])
        if ratio > 100.0:
            issues.append(
                f"Anti-resonance gap > 100x between {caps_sorted[i]} uF and {caps_sorted[i + 1]} uF ({ratio:.0f}x): insert intermediate decade cap (e.g. {round(math.sqrt(caps_sorted[i] * caps_sorted[i + 1]), 2)} uF)"
            )
        elif ratio > 25.0:
            warnings.append(f"Wide cap decade step ({caps_sorted[i]} uF -> {caps_sorted[i + 1]} uF = {ratio:.0f}x): watch anti-resonance peak")

    return {
        "passed": len(issues) == 0,
        "results": {
            "z_target_ohm": round(z_target, 4),
            "z_bank_at_f_ohm": round(z_bank, 4),
            "package_esl_nh": PKG_ESL_NH[args.package],
            "caps": cap_details,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="PDN target impedance, MLCC SRF & anti-resonance auditor")
    ap.add_argument("--vrail", type=float, default=3.3, help="Power rail nominal voltage (V)")
    ap.add_argument("--ripple-pct", type=float, default=3.0, help="Allowed rail ripple %% (default: 3.0)")
    ap.add_argument("--di-a", type=float, required=True, help="Peak transient load step dI (A)")
    ap.add_argument("--package", choices=sorted(PKG_ESL_NH.keys()), default="0402", help="MLCC package size")
    ap.add_argument("--caps-uf", nargs="+", type=float, default=[10.0, 1.0, 0.1], help="Decoupling cap values in uF")
    ap.add_argument("--count-per-val", type=int, default=2, help="Number of parallel caps per value")
    ap.add_argument("--esr-ohm", type=float, default=0.015, help="Typical MLCC ESR in Ohms (default: 0.015)")
    ap.add_argument("--f-target-mhz", type=float, default=20.0, help="Target evaluation frequency in MHz (default: 20)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_pdn_caps(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[pdn-cap] {verdict} | Z_bank@{args.f_target_mhz}MHz={r['z_bank_at_f_ohm']}R vs Z_target={r['z_target_ohm']}R "
            f"({args.package} ESL={r['package_esl_nh']}nH)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
