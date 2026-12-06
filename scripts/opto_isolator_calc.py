#!/usr/bin/env python3
"""
opto_isolator_calc.py - Optocoupler CTR Aging Derating & Saturation Margin Solver (`eda_skill.py opto-calc`).

Prevents long-term industrial digital-input failures on PC817 / EL357N / TLP291 optocouplers:
  1. Computes LED forward current I_f = (V_in - V_f) / R_in and checks safe LED current (2..20 mA) & R_in wattage.
  2. Applies 50% End-of-Life (EOL) temperature + LED degradation derating to CTR_min.
  3. Verifies collector saturation overdrive factor (I_c_eol / I_c_sat >= 2.0x) so MCU sees a clean logic LOW!

Usage:
  python scripts/opto_isolator_calc.py --vin 24 --r-in 4700 --ctr-min-pct 50 --vout 3.3 --r-pullup 10000
"""
from __future__ import annotations

import argparse
import json


def solve_opto(args: argparse.Namespace) -> dict:
    i_f_ma = max(0.0, (args.vin - args.vf) / max(1.0, args.r_in)) * 1000.0
    p_rin_w = ((args.vin - args.vf) ** 2) / max(1.0, args.r_in)
    # Conservative 50% EOL CTR derating (LED aging + high/low temp)
    ctr_eol = (args.ctr_min_pct / 100.0) * 0.50
    i_c_eol_ma = i_f_ma * ctr_eol
    i_c_sat_ma = (args.vout / max(10.0, args.r_pullup)) * 1000.0
    overdrive = i_c_eol_ma / max(1e-4, i_c_sat_ma)

    issues: list[str] = []
    warnings: list[str] = []

    if i_f_ma < 1.5:
        issues.append(f"Opto LED current I_f ({i_f_ma:.2f} mA) < 1.5 mA: CTR drops sharply at micro-currents; lower R_in")
    elif i_f_ma > 20.0:
        issues.append(f"Opto LED current I_f ({i_f_ma:.2f} mA) > 20 mA: accelerated LED aging; raise R_in")

    if overdrive < 1.5:
        issues.append(
            f"Insufficient EOL saturation overdrive ({overdrive:.2f}x < 1.5x): I_c_eol={i_c_eol_ma:.2f}mA vs I_sat={i_c_sat_ma:.2f}mA -- increase R_pullup or lower R_in"
        )
    elif overdrive < 2.0:
        warnings.append(f"Moderate EOL saturation margin ({overdrive:.2f}x; >= 2.0x recommended for 10-year industrial life)")

    if p_rin_w > 0.25:
        warnings.append(f"High input resistor dissipation ({p_rin_w:.3f}W): use 1206 (0.5W) or two series resistors")

    return {
        "passed": len(issues) == 0,
        "results": {
            "i_f_ma": round(i_f_ma, 2),
            "p_rin_w": round(p_rin_w, 4),
            "ctr_eol_pct": round(ctr_eol * 100.0, 1),
            "i_c_eol_ma": round(i_c_eol_ma, 2),
            "i_c_sat_ma": round(i_c_sat_ma, 2),
            "saturation_overdrive_x": round(overdrive, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Optocoupler CTR aging derating & saturation overdrive solver")
    ap.add_argument("--vin", type=float, required=True, help="Field input voltage (V, e.g. 24)")
    ap.add_argument("--vf", type=float, default=1.2, help="Opto IR LED forward voltage Vf (default: 1.2V)")
    ap.add_argument("--r-in", type=float, required=True, help="Input current-limiting resistor (Ohm)")
    ap.add_argument("--ctr-min-pct", type=float, default=50.0, help="Datasheet minimum CTR %% (default: 50)")
    ap.add_argument("--vout", type=float, default=3.3, help="MCU logic pull-up rail (V)")
    ap.add_argument("--r-pullup", type=float, default=10000.0, help="Output collector pull-up resistor (Ohm)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_opto(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[opto-calc] {verdict} | I_f={r['i_f_ma']}mA (P_Rin={r['p_rin_w']}W) | "
            f"CTR_EOL={r['ctr_eol_pct']}% -> I_c={r['i_c_eol_ma']}mA vs I_sat={r['i_c_sat_ma']}mA ({r['saturation_overdrive_x']}x overdrive)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
