#!/usr/bin/env python3
"""
thermocouple_rtd_calc.py - PT100 / PT1000 RTD Self-Heating, 2/3/4-Wire Lead Error & Ratiometric ADC Auditor (`eda_skill.py rtd-calc`).

Catches precision industrial temperature-sensing bugs (MAX31865 / ADS124S08):
  1. Computes PT100/PT1000 resistance R(T) via Callendar-Van Dusen equation.
  2. Computes excitation self-heating error dT_self = (I_exc^2 * R(T)) / K_diss (prevents mA-level excitation cooking PT1000!).
  3. Audits 2-wire lead-resistance temperature error (2 * R_lead / alpha*R0) vs 3-wire / 4-wire Kelvin cancellation.
  4. Verifies ratiometric reference resistor R_ref > R(T_max) so ADC does not clip at full-scale temperature.

Usage:
  python scripts/thermocouple_rtd_calc.py --r0-ohm 100 --temp-c 100 --iexc-ma 1.0 --wires 4 --rlead-ohm 0.5 --rref-ohm 430
"""
from __future__ import annotations

import argparse
import json


def _rtd_ohm(r0: float, temp_c: float) -> float:
    a = 3.9083e-3
    b = -5.775e-7
    return r0 * (1.0 + a * temp_c + b * temp_c * temp_c)


def audit_rtd(args: argparse.Namespace) -> dict:
    r_at_t = _rtd_ohm(args.r0_ohm, args.temp_c)
    i_a = args.iexc_ma / 1000.0
    p_mw = (i_a * i_a * r_at_t) * 1000.0
    dt_self_c = p_mw / max(0.1, args.kdiss_mw_c)

    # Sensitivity ~ 0.00385 * R0 Ohm/C
    ohm_per_c = args.r0_ohm * 0.00385
    dt_lead_c = (2.0 * args.rlead_ohm) / ohm_per_c if args.wires == 2 else 0.0
    v_rtd_mv = i_a * r_at_t * 1000.0

    issues: list[str] = []
    warnings: list[str] = []

    if dt_self_c > args.max_self_heat_c:
        issues.append(
            f"RTD self-heating error ({dt_self_c:.2f}C > {args.max_self_heat_c:.2f}C limit, P={p_mw:.2f}mW): "
            f"lower excitation current <= {((args.max_self_heat_c * args.kdiss_mw_c / 1000.0 / r_at_t) ** 0.5) * 1000.0:.2f}mA"
        )
    elif dt_self_c > args.max_self_heat_c * 0.7:
        warnings.append(f"Noticeable RTD self-heating ({dt_self_c:.2f}C in still air)")

    if args.wires == 2 and dt_lead_c > args.max_lead_err_c:
        issues.append(
            f"2-wire lead resistance ({2 * args.rlead_ohm:.2f}Ohm total) causes +{dt_lead_c:.2f}C offset (> {args.max_lead_err_c:.2f}C limit): "
            f"switch to 3-wire/4-wire Kelvin RTD or upgrade PT100 -> PT1000"
        )

    if args.rref_ohm > 0 and r_at_t >= args.rref_ohm * 0.95:
        issues.append(
            f"RTD resistance ({r_at_t:.1f}Ohm at {args.temp_c}C) >= 95% of R_ref ({args.rref_ohm:.1f}Ohm): ratiometric ADC clips -- raise R_ref"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "r0_ohm": args.r0_ohm,
            "r_at_temp_ohm": round(r_at_t, 2),
            "v_rtd_mv": round(v_rtd_mv, 2),
            "p_self_mw": round(p_mw, 3),
            "dt_self_c": round(dt_self_c, 3),
            "dt_lead_c": round(dt_lead_c, 2),
            "wires": args.wires,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="PT100/PT1000 RTD self-heating, 2/3/4-wire lead error & R_ref auditor")
    ap.add_argument("--r0-ohm", type=float, default=100.0, help="RTD 0C nominal resistance (100=PT100, 1000=PT1000)")
    ap.add_argument("--temp-c", type=float, default=100.0, help="Operating / max measurement temperature in C (default: 100)")
    ap.add_argument("--iexc-ma", type=float, default=1.0, help="Excitation current in mA (default: 1.0)")
    ap.add_argument("--kdiss-mw-c", type=float, default=2.0, help="Sensor self-heating dissipation constant in mW/C (default: 2.0 still air)")
    ap.add_argument("--wires", type=int, choices=(2, 3, 4), default=4, help="RTD wiring topology: 2, 3, or 4 wires (default: 4)")
    ap.add_argument("--rlead-ohm", type=float, default=0.5, help="Single-wire cable resistance in Ohm (default: 0.5)")
    ap.add_argument("--rref-ohm", type=float, default=430.0, help="Ratiometric reference resistor R_ref in Ohm (430 for PT100, 4300 for PT1000)")
    ap.add_argument("--max-self-heat-c", type=float, default=0.20, help="Max allowed self-heating error in C (default: 0.20)")
    ap.add_argument("--max-lead-err-c", type=float, default=0.50, help="Max allowed 2-wire lead error in C (default: 0.50)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_rtd(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[rtd-calc] {verdict} (PT{int(r['r0_ohm'])}, {r['wires']}-wire) | R={r['r_at_temp_ohm']}Ohm ({r['v_rtd_mv']}mV) | "
            f"dT_self={r['dt_self_c']}C | dT_lead={r['dt_lead_c']}C"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
