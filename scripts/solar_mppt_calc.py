#!/usr/bin/env python3
"""
solar_mppt_calc.py - Off-Grid IoT Solar Panel, MPPT Charger & Autonomy Battery Sizing Solver (`eda_skill.py solar-calc`).

Deterministic energy-harvesting sizing for remote LoRa/LTE weather stations & outdoor sensors:
  1. Computes daily energy demand (Wh/day) from average continuous load (`--load-mw`).
  2. Sizes minimum solar panel rating (W) for worst-case winter Peak Sun Hours (`--sun-hours`,
     with 1.45x MPPT + dust + charging efficiency derating) and audits optional `--panel-w`.
  3. Sizes minimum battery capacity (mAh) to survive `--autonomy-days` of zero-sun overcast weather
     within 80% usable DoD, and audits optional `--battery-mah`.

Usage:
  python scripts/solar_mppt_calc.py --load-mw 120 --sun-hours 3.0 --autonomy-days 5 --vbat 3.7 --panel-w 2.5 --battery-mah 5000
"""
from __future__ import annotations

import argparse
import json
import math


def solve_solar(args: argparse.Namespace) -> dict:
    daily_wh = (args.load_mw / 1000.0) * 24.0
    # 1.45x margin covers MPPT ~85%, Li-Ion charge ~90%, panel dust/angle ~90%
    req_panel_w = (daily_wh * 1.45) / max(0.5, args.sun_hours)
    # Battery autonomy at 80% usable depth-of-discharge
    req_batt_wh = (daily_wh * args.autonomy_days) / 0.80
    req_batt_mah = (req_batt_wh / max(1.0, args.vbat)) * 1000.0

    issues: list[str] = []
    warnings: list[str] = []

    if args.panel_w is not None and args.panel_w < req_panel_w:
        issues.append(
            f"Solar panel ({args.panel_w:.2f}W) undersized for {args.load_mw:.0f}mW load @ {args.sun_hours}h sun (need >= {req_panel_w:.2f}W)"
        )
    if args.battery_mah is not None and args.battery_mah < req_batt_mah:
        issues.append(
            f"Battery ({args.battery_mah:.0f}mAh @ {args.vbat}V) cannot sustain {args.autonomy_days} overcast days (need >= {math.ceil(req_batt_mah)}mAh)"
        )
    if args.panel_voc is not None and args.charger_vmax is not None and args.panel_voc * 1.15 > args.charger_vmax:
        issues.append(
            f"Cold-weather solar V_oc ({args.panel_voc * 1.15:.1f}V @ -10C) exceeds charger V_max ({args.charger_vmax:.1f}V): will blow MPPT IC!"
        )
    if args.sun_hours < 2.0:
        warnings.append("Very low winter sun hours (< 2.0h/day): consider vertical snow-shedding panel mount")

    return {
        "passed": len(issues) == 0,
        "results": {
            "daily_energy_wh": round(daily_wh, 3),
            "required_panel_w": round(req_panel_w, 2),
            "required_battery_wh": round(req_batt_wh, 2),
            "required_battery_mah": math.ceil(req_batt_mah),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Off-grid IoT solar panel, MPPT & overcast autonomy battery solver")
    ap.add_argument("--load-mw", type=float, required=True, help="Average continuous system load in mW")
    ap.add_argument("--sun-hours", type=float, default=3.0, help="Worst-case winter Peak Sun Hours per day (default: 3.0)")
    ap.add_argument("--autonomy-days", type=float, default=5.0, help="Required zero-sun overcast autonomy days (default: 5)")
    ap.add_argument("--vbat", type=float, default=3.7, help="Nominal battery voltage (3.7V Li-Ion, 3.2V LiFePO4)")
    ap.add_argument("--panel-w", type=float, default=None, help="Optional candidate solar panel wattage (W)")
    ap.add_argument("--battery-mah", type=float, default=None, help="Optional candidate battery capacity (mAh)")
    ap.add_argument("--panel-voc", type=float, default=None, help="Optional panel room-temp open-circuit voltage V_oc (V)")
    ap.add_argument("--charger-vmax", type=float, default=None, help="Optional MPPT charger input abs-max voltage (V)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_solar(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[solar-calc] {verdict} | {r['daily_energy_wh']} Wh/day | "
            f"Panel >= {r['required_panel_w']}W | Battery >= {r['required_battery_mah']}mAh ({r['required_battery_wh']}Wh)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
