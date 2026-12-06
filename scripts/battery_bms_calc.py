#!/usr/bin/env python3
"""
battery_bms_calc.py - Multi-Cell Li-Ion/LiFePO4 Pack, Balancing Bleed & UN38.3 Auditor (`eda_skill.py bms-calc`).

Deterministic battery-pack & BMS front-end sizing for 1S..6S portable/robotics systems:
  1. Pack Voltage Envelope & Energy (Wh): computes min/nominal/max voltage and flags UN38.3 / IATA
     > 100 Wh passenger air-cargo limit.
  2. Discharge C-Rate Audit: verifies peak load current <= `max_c_rate * pack_ah`.
  3. Passive Cell-Balancing Bleed Resistor Audit: computes `P_bal = V_cell_max^2 / R_bal` and flags
     undersized bleed resistor power ratings (e.g. burning a 0603 resistor during 100mA balancing!).
  4. Charge Temperature Window (JEITA): flags unsafe sub-zero charging (`< 0C` lithium plating risk!).

Usage:
  python scripts/battery_bms_calc.py --chem li-ion --series 3 --parallel 2 --cell-mah 2500 --iload-peak-a 8 --r-bal-ohm 47 --r-bal-watt 0.5
"""
from __future__ import annotations

import argparse
import json

CHEM_SPECS = {
    "li-ion": {"v_min": 3.0, "v_nom": 3.7, "v_max": 4.2, "max_chg_c": 1.0, "min_chg_temp_c": 0.0},
    "lifepo4": {"v_min": 2.5, "v_nom": 3.2, "v_max": 3.65, "max_chg_c": 1.0, "min_chg_temp_c": 0.0},
}


def solve_bms(args: argparse.Namespace) -> dict:
    ch = CHEM_SPECS[args.chem]
    v_min = round(ch["v_min"] * args.series, 2)
    v_nom = round(ch["v_nom"] * args.series, 2)
    v_max = round(ch["v_max"] * args.series, 2)
    pack_ah = (args.cell_mah * args.parallel) / 1000.0
    pack_wh = round(v_nom * pack_ah, 2)
    peak_c = args.iload_peak_a / max(0.01, pack_ah)

    i_bal_ma = (ch["v_max"] / max(1.0, args.r_bal_ohm)) * 1000.0
    p_bal_w = (ch["v_max"] ** 2) / max(1.0, args.r_bal_ohm)

    issues: list[str] = []
    warnings: list[str] = []

    if peak_c > args.max_c_rate:
        issues.append(
            f"Peak discharge rate ({peak_c:.2f}C @ {args.iload_peak_a:.1f}A) exceeds cell limit ({args.max_c_rate:.1f}C for {pack_ah:.2f}Ah pack)"
        )
    if p_bal_w > args.r_bal_watt * 0.70:
        issues.append(
            f"Balancing bleed resistor dissipation ({p_bal_w:.3f}W across {args.r_bal_ohm:.1f} Ohm) exceeds 70% derated limit ({args.r_bal_watt * 0.70:.3f}W): upsize package (1206/2512) or raise R_bal"
        )
    if args.charge_temp_min_c < ch["min_chg_temp_c"]:
        issues.append(
            f"Unsafe sub-zero charging ({args.charge_temp_min_c:.1f}C < {ch['min_chg_temp_c']:.1f}C): lithium plating / fire hazard — enforce JEITA NTC charge cutoff >= 0C"
        )
    if pack_wh > 100.0:
        warnings.append(
            f"Pack energy ({pack_wh:.1f} Wh) exceeds 100 Wh IATA/UN38.3 air-transport threshold (requires Class 9 Hazmat declaration)"
        )

    return {
        "passed": len(issues) == 0,
        "pack": {
            "config": f"{args.series}S{args.parallel}P {args.chem.upper()}",
            "v_min_v": v_min,
            "v_nom_v": v_nom,
            "v_max_v": v_max,
            "capacity_ah": round(pack_ah, 3),
            "energy_wh": pack_wh,
            "peak_c_rate": round(peak_c, 2),
        },
        "balancing": {
            "r_bal_ohm": args.r_bal_ohm,
            "i_bal_ma": round(i_bal_ma, 1),
            "p_bal_w": round(p_bal_w, 3),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-cell Li-Ion/LiFePO4 pack, balancing resistor & UN38.3 auditor")
    ap.add_argument("--chem", choices=sorted(CHEM_SPECS.keys()), default="li-ion")
    ap.add_argument("--series", type=int, default=3, help="Number of cells in series (1S..6S)")
    ap.add_argument("--parallel", type=int, default=1, help="Number of cells in parallel")
    ap.add_argument("--cell-mah", type=float, default=2500.0, help="Single cell capacity in mAh")
    ap.add_argument("--iload-peak-a", type=float, required=True, help="Peak system discharge current (A)")
    ap.add_argument("--max-c-rate", type=float, default=2.0, help="Cell continuous/peak C-rate limit (default: 2.0C)")
    ap.add_argument("--r-bal-ohm", type=float, default=47.0, help="Passive balancing bleed resistor (Ohm)")
    ap.add_argument("--r-bal-watt", type=float, default=0.5, help="Bleed resistor rated wattage (W, default: 0.5W / 1206)")
    ap.add_argument("--charge-temp-min-c", type=float, default=5.0, help="Minimum allowed charging temperature (C)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_bms(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        p, b = res["pack"], res["balancing"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[bms-calc] {verdict} | {p['config']} ({p['v_min_v']}..{p['v_max_v']}V, {p['energy_wh']}Wh) | "
            f"Peak={p['peak_c_rate']}C | Bal={b['i_bal_ma']}mA ({b['p_bal_w']}W)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
