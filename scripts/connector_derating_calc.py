#!/usr/bin/env python3
"""
connector_derating_calc.py - Connector Multi-Pin Current Derating & Wire-Gauge AWG Solver (`eda_skill.py conn-calc`).

Prevents melted JST/Header/USB-C connectors & undersized wire harnesses:
  1. Applies IEC/UL multi-pin thermal derating (1-2 pins: 1.0x, 3-4: 0.85x, 5-8: 0.75x, 9+: 0.65x).
  2. Verifies continuous current per parallel power pin against connector family rating
     (`jst-ph`, `jst-xh`, `header-254`, `usb-c-3a`, `usb-c-5a`, `kf301`, `xt30`, `xt60`).
  3. Recommends minimum silicone/PVC hookup wire gauge (`28 AWG`..`12 AWG`) for chassis wiring.

Usage:
  python scripts/connector_derating_calc.py --family jst-ph --total-pins 4 --power-pins 1 --current-a 1.5
  python scripts/connector_derating_calc.py --family xt30 --total-pins 2 --power-pins 1 --current-a 12.0
"""
from __future__ import annotations

import argparse
import json

CONNECTOR_DB = {
    "jst-sh":     {"pin_a": 1.0,  "pitch_mm": 1.0,  "note": "JST-SH 1.0mm"},
    "jst-ph":     {"pin_a": 2.0,  "pitch_mm": 2.0,  "note": "JST-PH 2.0mm"},
    "jst-xh":     {"pin_a": 3.0,  "pitch_mm": 2.5,  "note": "JST-XH 2.5mm"},
    "header-254": {"pin_a": 3.0,  "pitch_mm": 2.54, "note": "2.54mm Pin Header"},
    "usb-c-3a":   {"pin_a": 3.0,  "pitch_mm": 0.5,  "note": "USB-C Standard 3A VBUS"},
    "usb-c-5a":   {"pin_a": 5.0,  "pitch_mm": 0.5,  "note": "USB-C EPR/5A VBUS"},
    "kf301":      {"pin_a": 10.0, "pitch_mm": 5.08, "note": "5.08mm Screw Terminal"},
    "xt30":       {"pin_a": 15.0, "pitch_mm": 5.0,  "note": "Amass XT30"},
    "xt60":       {"pin_a": 30.0, "pitch_mm": 7.2,  "note": "Amass XT60"},
}

AWG_TABLE = [
    (0.8, "28 AWG"), (1.4, "26 AWG"), (2.1, "24 AWG"), (3.5, "22 AWG"),
    (6.0, "20 AWG"), (10.0, "18 AWG"), (15.0, "16 AWG"), (24.0, "14 AWG"), (35.0, "12 AWG"),
]


def _pick_awg(amps: float) -> str:
    for limit, awg in AWG_TABLE:
        if amps <= limit:
            return awg
    return "10 AWG or heavier"


def solve_connector(args: argparse.Namespace) -> dict:
    info = CONNECTOR_DB[args.family]
    if args.total_pins <= 2:
        derate = 1.00
    elif args.total_pins <= 4:
        derate = 0.85
    elif args.total_pins <= 8:
        derate = 0.75
    else:
        derate = 0.65

    derated_pin_a = info["pin_a"] * derate
    total_cap_a = derated_pin_a * max(1, args.power_pins)
    # Require 80% continuous derating margin for long-term contact reliability
    safe_cap_a = total_cap_a * 0.80
    i_per_pin = args.current_a / max(1, args.power_pins)
    rec_awg = _pick_awg(args.current_a * 1.25)

    issues: list[str] = []
    warnings: list[str] = []

    if args.current_a > total_cap_a:
        issues.append(
            f"Connector overload: {args.current_a:.2f}A exceeds {info['note']} derated capacity ({total_cap_a:.2f}A for {args.power_pins} power pin(s) @ {derate:.2f}x multi-pin derate)"
        )
    elif args.current_a > safe_cap_a:
        warnings.append(
            f"Tight connector margin: {args.current_a:.2f}A > 80% continuous ceiling ({safe_cap_a:.2f}A); parallel another power+GND pin pair"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "connector": info["note"],
            "multi_pin_derate": derate,
            "derated_per_pin_a": round(derated_pin_a, 2),
            "total_capacity_a": round(total_cap_a, 2),
            "actual_per_pin_a": round(i_per_pin, 2),
            "recommended_wire_awg": rec_awg,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Connector multi-pin thermal derating & wire-gauge AWG solver")
    ap.add_argument("--family", choices=sorted(CONNECTOR_DB.keys()), required=True)
    ap.add_argument("--total-pins", type=int, default=2, help="Total active pins in connector housing")
    ap.add_argument("--power-pins", type=int, default=1, help="Number of parallel pins carrying V+ (matched by equal GND pins)")
    ap.add_argument("--current-a", type=float, required=True, help="Continuous DC load current (A)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_connector(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[conn-calc] {verdict} | {r['connector']} ({args.power_pins}x pwr pins, derate {r['multi_pin_derate']}x) | "
            f"{args.current_a}A / {r['total_capacity_a']}A max | Wire: {r['recommended_wire_awg']}"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
