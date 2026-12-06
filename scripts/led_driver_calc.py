#!/usr/bin/env python3
"""
led_driver_calc.py - LED String Limiter & Addressable RGB (WS2812B/SK6812) Power/Logic Solver (`eda_skill.py led-calc`).

Two subcommands for clean, reliable indicator & RGB lighting design:
  1. `string`: Checks supply headroom (`V_in - N * V_f >= 0.4V`), matches nearest E24 current-limiting
     resistor, computes actual `I_led`, resistor wattage & minimum SMD package (`0402`..`1206`).
  2. `rgb`: Computes worst-case full-white current for addressable LED chains (`WS2812B`/`SK6812`),
     power dissipation, PSU rating, and audits the classic **3.3V MCU -> 5V WS2812B DIN (`0.7 * Vdd = 3.5V`)**
     logic-threshold trap!

Usage:
  python scripts/led_driver_calc.py string --vin 5.0 --vf 2.1 --count 1 --iled-ma 10
  python scripts/led_driver_calc.py rgb --count 24 --ma-per-led 60 --supply-v 5.0 --mcu-logic-v 3.3 --level-shifter
"""
from __future__ import annotations

import argparse
import json

E24_BASE = [
    1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
    3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1,
]


def _nearest_e24(val: float) -> float:
    if val <= 0:
        return 0.0
    exp = 1.0
    while val >= 10.0:
        val /= 10.0
        exp *= 10.0
    while val < 1.0:
        val *= 10.0
        exp /= 10.0
    best = min(E24_BASE, key=lambda x: abs(x - val))
    return round(best * exp, 2)


def _pick_smd_pkg(p_w: float) -> str:
    if p_w <= 0.03:
        return "0402 (0.0625W)"
    if p_w <= 0.05:
        return "0603 (0.1W)"
    if p_w <= 0.125:
        return "0805 (0.25W)"
    if p_w <= 0.25:
        return "1206 (0.5W)"
    return "2512 or Constant-Current Driver IC"


def solve_string(args: argparse.Namespace) -> dict:
    v_led_total = args.vf * args.count
    v_headroom = args.vin - v_led_total
    issues: list[str] = []
    warnings: list[str] = []

    if v_headroom < 0.4:
        issues.append(
            f"Insufficient voltage headroom ({v_headroom:.2f}V < 0.40V) for {args.count}x {args.vf:.2f}V LEDs on {args.vin:.2f}V rail: reduce series count or use boost driver"
        )
        r_exact = 0.0
        r_e24 = 0.0
        i_actual_ma = 0.0
        p_res_w = 0.0
    else:
        r_exact = v_headroom / (args.iled_ma / 1000.0)
        r_e24 = _nearest_e24(r_exact)
        i_actual_ma = (v_headroom / max(0.1, r_e24)) * 1000.0
        p_res_w = v_headroom * (i_actual_ma / 1000.0)
        if p_res_w > 0.25:
            warnings.append(f"High resistor dissipation ({p_res_w:.3f}W): consider switching/constant-current LED driver")

    return {
        "mode": "string",
        "passed": len(issues) == 0,
        "results": {
            "v_headroom_v": round(v_headroom, 3),
            "r_exact_ohm": round(r_exact, 2),
            "r_e24_ohm": r_e24,
            "i_actual_ma": round(i_actual_ma, 2),
            "p_resistor_w": round(p_res_w, 4),
            "recommended_package": _pick_smd_pkg(p_res_w),
        },
        "issues": issues,
        "warnings": warnings,
    }


def solve_rgb(args: argparse.Namespace) -> dict:
    i_peak_a = (args.count * args.ma_per_led) / 1000.0
    p_peak_w = i_peak_a * args.supply_v
    vih_min_v = 0.70 * args.supply_v  # WS2812B datasheet V_IH = 0.7 * VDD (3.5V @ 5.0V!)

    issues: list[str] = []
    warnings: list[str] = []

    if args.mcu_logic_v < vih_min_v and not args.level_shifter:
        issues.append(
            f"WS2812B/SK6812 logic-level violation: {args.mcu_logic_v:.2f}V MCU DIN < 0.7*VDD ({vih_min_v:.2f}V @ {args.supply_v:.1f}V): "
            f"add 74AHCT1G125/SN74LV1T34 level shifter (or pass --level-shifter)"
        )
    if args.psu_max_a is not None and i_peak_a > args.psu_max_a:
        issues.append(
            f"Full-white RGB peak current ({i_peak_a:.2f}A for {args.count} LEDs) exceeds PSU rating ({args.psu_max_a:.2f}A)"
        )
    elif i_peak_a > 2.0:
        warnings.append(f"High RGB bus current ({i_peak_a:.2f}A): use >= 1000uF bulk cap + dual-end power injection")

    return {
        "mode": "rgb",
        "passed": len(issues) == 0,
        "results": {
            "led_count": args.count,
            "peak_current_a": round(i_peak_a, 3),
            "peak_power_w": round(p_peak_w, 2),
            "din_vih_min_v": round(vih_min_v, 2),
            "bulk_cap_uf": 470 if i_peak_a <= 1.5 else 1000,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="LED string resistor & addressable RGB power/logic auditor")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_str = sub.add_parser("string", help="Size E24 current-limiting resistor for LED indicator/string")
    p_str.add_argument("--vin", type=float, required=True, help="Supply voltage (V)")
    p_str.add_argument("--vf", type=float, default=2.1, help="Single LED forward voltage Vf (V)")
    p_str.add_argument("--count", type=int, default=1, help="Number of LEDs in series")
    p_str.add_argument("--iled-ma", type=float, default=10.0, help="Target LED current in mA")
    p_str.add_argument("--json", action="store_true")

    p_rgb = sub.add_parser("rgb", help="Audit WS2812B/SK6812 array current & 3.3V->5V DIN threshold")
    p_rgb.add_argument("--count", type=int, required=True, help="Number of addressable RGB LEDs")
    p_rgb.add_argument("--ma-per-led", type=float, default=60.0, help="Full-white current per LED in mA (default: 60)")
    p_rgb.add_argument("--supply-v", type=float, default=5.0, help="LED strip VDD voltage (V)")
    p_rgb.add_argument("--mcu-logic-v", type=float, default=3.3, help="MCU GPIO high voltage (V)")
    p_rgb.add_argument("--psu-max-a", type=float, default=None, help="Optional power supply current rating (A)")
    p_rgb.add_argument("--level-shifter", action="store_true", help="Confirm 3.3V->5V level shifter is populated")
    p_rgb.add_argument("--json", action="store_true")

    args = ap.parse_args()
    res = solve_string(args) if args.cmd == "string" else solve_rgb(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        r = res["results"]
        if args.cmd == "string":
            print(
                f"[led-calc:string] {verdict} | R_e24={r['r_e24_ohm']} Ohm (I={r['i_actual_ma']}mA, "
                f"P={r['p_resistor_w']}W -> {r['recommended_package']})"
            )
        else:
            print(
                f"[led-calc:rgb] {verdict} | {r['led_count']} LEDs | I_peak={r['peak_current_a']}A ({r['peak_power_w']}W) | "
                f"V_IH_min={r['din_vih_min_v']}V"
            )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
