#!/usr/bin/env python3
"""
crystal_rtc_drift_calc.py - 32.768 kHz RTC Parabolic Temperature Drift & Clock Error Solver (`eda_skill.py rtc-drift`).

Computes real-world calendar drift for 32.768 kHz tuning-fork crystals vs TCXO (`DS3231`):
  - Parabolic temperature coefficient: df/f(T) = -0.035 * (T - 25)^2 ppm
  - Adds initial tolerance (`--initial-ppm`) + load-cap mismatch sensitivity (~20 ppm/pF for 12.5pF XTAL)
  - Converts total ppm into seconds/day, seconds/month (30d), and minutes/year, auditing `--max-sec-per-month`.

Usage:
  python scripts/crystal_rtc_drift_calc.py --temp-c 25 --initial-ppm 20 --cl-err-pf 0.5 --max-sec-per-month 90
  python scripts/crystal_rtc_drift_calc.py --temp-c 0 --initial-ppm 20 --max-sec-per-month 60
"""
from __future__ import annotations

import argparse
import json


def solve_rtc_drift(args: argparse.Namespace) -> dict:
    # Standard 32.768 kHz tuning-fork parabolic coefficient: k = -0.035 ppm / C^2 around 25C
    temp_ppm = 0.035 * ((args.temp_c - 25.0) ** 2)
    cl_ppm = abs(args.cl_err_pf) * 20.0
    total_ppm = abs(args.initial_ppm) + temp_ppm + cl_ppm

    sec_per_day = (total_ppm / 1e6) * 86400.0
    sec_per_month = sec_per_day * 30.0
    min_per_year = (sec_per_day * 365.25) / 60.0

    issues: list[str] = []
    warnings: list[str] = []

    if args.max_sec_per_month is not None and sec_per_month > args.max_sec_per_month:
        issues.append(
            f"RTC drift ({sec_per_month:.1f} sec/month = {total_ppm:.1f} ppm @ {args.temp_c}C) exceeds limit ({args.max_sec_per_month:.1f} sec/month): "
            f"switch to integrated TCXO (DS3231 +/-2 ppm = ~5 sec/month) or NTP sync"
        )
    elif sec_per_month > 120.0:
        warnings.append(f"Large uncompensated drift ({sec_per_month:.1f} sec/month @ {args.temp_c}C); consider DS3231 TCXO")

    return {
        "passed": len(issues) == 0,
        "results": {
            "temp_drift_ppm": round(temp_ppm, 2),
            "cl_mismatch_ppm": round(cl_ppm, 2),
            "total_error_ppm": round(total_ppm, 2),
            "sec_per_day": round(sec_per_day, 2),
            "sec_per_month": round(sec_per_month, 1),
            "min_per_year": round(min_per_year, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="32.768 kHz RTC parabolic temperature drift & clock-error solver")
    ap.add_argument("--temp-c", type=float, default=25.0, help="Operating ambient temperature (C)")
    ap.add_argument("--initial-ppm", type=float, default=20.0, help="Crystal initial 25C tolerance in ppm (default: 20)")
    ap.add_argument("--cl-err-pf", type=float, default=0.0, help="Load capacitance mismatch in pF (default: 0)")
    ap.add_argument("--max-sec-per-month", type=float, default=None, help="Optional max allowed drift in seconds/month")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_rtc_drift(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[rtc-drift] {verdict} | {args.temp_c}C -> {r['total_error_ppm']}ppm | "
            f"{r['sec_per_day']}s/day | {r['sec_per_month']}s/month | {r['min_per_year']}min/year"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
