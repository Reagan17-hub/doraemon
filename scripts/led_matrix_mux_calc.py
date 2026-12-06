#!/usr/bin/env python3
"""
led_matrix_mux_calc.py - Multiplexed R x C LED Matrix / 7-Segment Peak Current, Driver Overload & Flicker Auditor (`eda_skill.py mux-led`).

Prevents dim displays, burned MCU common-pin GPIOs, and visible flicker in multiplexed LED matrices:
  1. Computes scan duty cycle D = 1 / rows, instantaneous peak current I_pk, and average brightness current I_avg.
  2. Checks worst-case all-LEDs-ON common/row driver current (I_pk * cols) against row-driver rating.
  3. Checks LED peak pulse current against datasheet I_peak_max and segment driver limit.
  4. Audits frame refresh rate (>= 60 Hz hard floor, >= 100 Hz camera-friendly flicker-free).

Usage:
  python scripts/led_matrix_mux_calc.py --rows 4 --cols 8 --vdd 3.3 --vf 2.0 --r-seg-ohm 100 --row-drv-max-ma 200 --col-drv-max-ma 20 --refresh-hz 120
"""
from __future__ import annotations

import argparse
import json


def audit_mux_led(args: argparse.Namespace) -> dict:
    duty = 1.0 / max(1, args.rows)
    v_avail = max(0.0, args.vdd - args.vf - args.vdrop_drv)
    i_pk_ma = (v_avail / max(1.0, args.r_seg_ohm)) * 1000.0
    i_avg_ma = i_pk_ma * duty
    i_row_all_ma = i_pk_ma * args.cols

    issues: list[str] = []
    warnings: list[str] = []

    if v_avail <= 0.1:
        issues.append(f"Insufficient LED voltage headroom (V_dd={args.vdd}V - V_f={args.vf}V - V_drv={args.vdrop_drv}V = {v_avail:.2f}V)")

    if i_pk_ma > args.led_imax_ma:
        issues.append(f"Peak LED pulse current ({i_pk_ma:.1f}mA) exceeds LED peak rating ({args.led_imax_ma:.1f}mA): raise R_seg")

    if i_pk_ma > args.col_drv_max_ma:
        issues.append(f"Per-segment current ({i_pk_ma:.1f}mA) exceeds column/segment driver limit ({args.col_drv_max_ma:.1f}mA)")

    if i_row_all_ma > args.row_drv_max_ma:
        issues.append(
            f"All-ON common/row driver current ({i_row_all_ma:.1f}mA = {args.cols}x{i_pk_ma:.1f}mA) exceeds row driver limit ({args.row_drv_max_ma:.1f}mA): "
            f"add external MOSFET / ULN2003 / TPIC6B595 row driver"
        )

    if args.refresh_hz < 60.0:
        issues.append(f"Matrix refresh rate ({args.refresh_hz:.0f}Hz < 60Hz): visible flicker -- increase timer scan ISR frequency")
    elif args.refresh_hz < 100.0:
        warnings.append(f"Refresh rate ({args.refresh_hz:.0f}Hz < 100Hz): may show rolling bands on phone cameras")

    if i_avg_ma < 0.8:
        warnings.append(f"Low average LED current ({i_avg_ma:.2f}mA at 1/{args.rows} duty): display may appear dim indoors")

    return {
        "passed": len(issues) == 0,
        "results": {
            "rows": args.rows,
            "cols": args.cols,
            "duty_pct": round(duty * 100.0, 1),
            "i_pk_ma": round(i_pk_ma, 2),
            "i_avg_ma": round(i_avg_ma, 2),
            "i_row_all_ma": round(i_row_all_ma, 1),
            "refresh_hz": args.refresh_hz,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Multiplexed R x C LED matrix peak current, driver overload & flicker auditor")
    ap.add_argument("--rows", type=int, required=True, help="Number of time-multiplexed scan rows/digits")
    ap.add_argument("--cols", type=int, required=True, help="Number of simultaneously lit columns/segments per row")
    ap.add_argument("--vdd", type=float, default=3.3, help="Matrix supply voltage in V (default: 3.3)")
    ap.add_argument("--vf", type=float, default=2.0, help="LED forward voltage V_f in V (default: 2.0)")
    ap.add_argument("--vdrop-drv", type=float, default=0.2, help="Combined row+col driver voltage drop in V (default: 0.2)")
    ap.add_argument("--r-seg-ohm", type=float, required=True, help="Per-segment current-limiting resistor in Ohm")
    ap.add_argument("--led-imax-ma", type=float, default=40.0, help="LED max pulsed peak current rating in mA (default: 40)")
    ap.add_argument("--col-drv-max-ma", type=float, default=20.0, help="Segment/column driver max current per pin in mA (default: 20)")
    ap.add_argument("--row-drv-max-ma", type=float, default=200.0, help="Common/row driver max total sink/source current in mA (default: 200)")
    ap.add_argument("--refresh-hz", type=float, default=120.0, help="Full-frame refresh rate in Hz (default: 120)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_mux_led(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[mux-led] {verdict} ({r['rows']}x{r['cols']}, {r['duty_pct']}% duty) | "
            f"I_pk={r['i_pk_ma']}mA -> I_avg={r['i_avg_ma']}mA | I_row_all={r['i_row_all_ma']}mA | {r['refresh_hz']}Hz"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
