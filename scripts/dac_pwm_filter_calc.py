#!/usr/bin/env python3
"""
dac_pwm_filter_calc.py - MCU PWM-to-Analog DAC RC Low-Pass Ripple & Settling Solver (`eda_skill.py pwm-dac`).

Sizes 1st-order or 2nd-order RC low-pass filters converting an MCU PWM output into a clean analog voltage:
  1. Computes filter cutoff f_c = 1 / (2 * pi * R * C) and worst-case 50%-duty peak-to-peak ripple
     in mV and in LSBs of target `--bits` resolution.
  2. Computes 1% step-response settling time (ms) and flags designs where ripple > 1.0 LSB!

Usage:
  python scripts/dac_pwm_filter_calc.py --fpwm-khz 50 --vdd 3.3 --bits 10 --r-ohm 10000 --c-uf 0.47 --order 2
"""
from __future__ import annotations

import argparse
import json
import math


def solve_pwm_dac(args: argparse.Namespace) -> dict:
    r = args.r_ohm
    c = args.c_uf * 1e-6
    fc_hz = 1.0 / (2.0 * math.pi * r * c)
    fpwm_hz = args.fpwm_khz * 1e3
    lsb_mv = (args.vdd / (2 ** args.bits)) * 1000.0

    # Fundamental amplitude of 50% duty square wave is (2/pi)*Vdd -> pk-pk = (4/pi)*Vdd;
    # attenuated by 1 / sqrt(1 + (fpwm/fc)^2)^order
    atten = (1.0 / math.sqrt(1.0 + (fpwm_hz / max(0.1, fc_hz)) ** 2)) ** args.order
    ripple_vpp = (4.0 / math.pi) * args.vdd * atten
    ripple_mv = ripple_vpp * 1000.0
    ripple_lsb = ripple_mv / max(1e-6, lsb_mv)

    # 1% step settling time: ~4.6*RC (1st order), ~7.5*RC (cascaded 2nd order)
    tau_ms = r * c * 1000.0
    settle_1pct_ms = tau_ms * (4.6 if args.order == 1 else 7.5)

    issues: list[str] = []
    warnings: list[str] = []

    if ripple_lsb > 1.0:
        issues.append(
            f"PWM DAC ripple ({ripple_mv:.2f} mV = {ripple_lsb:.2f} LSB @ {args.bits}-bit) exceeds 1.0 LSB: "
            f"increase f_pwm, lower f_c (larger R/C), or use 2nd-order RC filter"
        )
    elif ripple_lsb > 0.5:
        warnings.append(f"Ripple ({ripple_lsb:.2f} LSB) is between 0.5 and 1.0 LSB; tighten f_c for <0.5 LSB precision")

    if args.max_settle_ms is not None and settle_1pct_ms > args.max_settle_ms:
        issues.append(
            f"1%% settling time ({settle_1pct_ms:.1f} ms) exceeds budget ({args.max_settle_ms:.1f} ms): raise f_pwm and f_c"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "fc_hz": round(fc_hz, 2),
            "lsb_mv": round(lsb_mv, 3),
            "ripple_mv_pp": round(ripple_mv, 3),
            "ripple_lsb": round(ripple_lsb, 3),
            "settle_1pct_ms": round(settle_1pct_ms, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="MCU PWM-to-Analog DAC RC low-pass ripple & settling solver")
    ap.add_argument("--fpwm-khz", type=float, required=True, help="PWM carrier frequency in kHz")
    ap.add_argument("--vdd", type=float, default=3.3, help="MCU logic high voltage (V)")
    ap.add_argument("--bits", type=int, default=10, help="Target effective DAC resolution in bits (default: 10)")
    ap.add_argument("--r-ohm", type=float, required=True, help="RC filter resistor value (Ohm)")
    ap.add_argument("--c-uf", type=float, required=True, help="RC filter capacitor value (uF)")
    ap.add_argument("--order", type=int, choices=(1, 2), default=1, help="Filter order (1 or 2 cascaded RC stages)")
    ap.add_argument("--max-settle-ms", type=float, default=None, help="Optional max 1%% settling time budget (ms)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_pwm_dac(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[pwm-dac] {verdict} | {args.order}-order fc={r['fc_hz']}Hz | "
            f"Ripple={r['ripple_mv_pp']}mVpp ({r['ripple_lsb']} LSB @ {args.bits}-bit) | Settle(1%)={r['settle_1pct_ms']}ms"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
