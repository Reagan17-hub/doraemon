#!/usr/bin/env python3
"""
regulator_eff_calc.py - LDO vs Synchronous Buck Efficiency, Thermal Tj & Architecture Selector (`eda_skill.py reg-calc`).

Answers the #1 power-stage architecture question before schematic capture:
  - Compares LDO (`eta = Vout/Vin`, `P_ldo = (Vin - Vout) * Iout`, `Tj_ldo`, dropout margin)
    against Synchronous Buck DC-DC (`P_buck`, `Tj_buck`, power saved in Watts & battery gain).
  - Emits deterministic recommendation (`LDO_OK` vs `BUCK_REQUIRED`); fails with exit code 1 when
    `--force-ldo` is used on a thermally unsafe (`Tj > 115C`) or insufficient-dropout rail!

Usage:
  python scripts/regulator_eff_calc.py --vin 12.0 --vout 3.3 --iout-a 0.5 --rth-ja-ldo 90 --force-ldo
  python scripts/regulator_eff_calc.py --vin 5.0 --vout 3.3 --iout-a 0.25 --rth-ja-ldo 90 --force-ldo
"""
from __future__ import annotations

import argparse
import json


def solve_regulator(args: argparse.Namespace) -> dict:
    p_load = args.vout * args.iout_a
    headroom = args.vin - args.vout
    eta_ldo = (args.vout / args.vin) * 100.0 if args.vin > 0 else 0.0
    p_ldo = max(0.0, headroom * args.iout_a)
    tj_ldo = args.tamb_c + p_ldo * args.rth_ja_ldo

    eta_buck = args.buck_eff_pct
    p_in_buck = p_load / max(0.1, eta_buck / 100.0)
    p_buck = max(0.0, p_in_buck - p_load)
    tj_buck = args.tamb_c + p_buck * args.rth_ja_buck
    p_saved = max(0.0, p_ldo - p_buck)

    issues: list[str] = []
    warnings: list[str] = []

    ldo_viable = True
    if headroom < args.vdropout:
        ldo_viable = False
        msg = f"LDO dropout violation: Vin-Vout ({headroom:.2f}V) < V_dropout ({args.vdropout:.2f}V)"
        (issues if args.force_ldo else warnings).append(msg)
    if tj_ldo > 115.0:
        ldo_viable = False
        msg = f"LDO thermal overload: P_ldo={p_ldo:.2f}W -> Tj={tj_ldo:.1f}C > 115C (use synchronous Buck DC-DC, saves {p_saved:.2f}W)"
        (issues if args.force_ldo else warnings).append(msg)
    elif eta_ldo < 50.0 and p_ldo > 0.5:
        warnings.append(f"Low LDO efficiency ({eta_ldo:.1f}%): switching Buck saves {p_saved:.2f}W")

    rec = "LDO_OK" if (ldo_viable and p_ldo <= 0.6) else "BUCK_REQUIRED"

    return {
        "passed": len(issues) == 0,
        "recommendation": rec,
        "ldo": {
            "efficiency_pct": round(eta_ldo, 1),
            "p_diss_w": round(p_ldo, 3),
            "tj_c": round(tj_ldo, 1),
            "headroom_v": round(headroom, 2),
        },
        "buck": {
            "efficiency_pct": round(eta_buck, 1),
            "p_diss_w": round(p_buck, 3),
            "tj_c": round(tj_buck, 1),
            "power_saved_w": round(p_saved, 3),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="LDO vs Synchronous Buck efficiency, thermal & architecture selector")
    ap.add_argument("--vin", type=float, required=True, help="Input rail voltage (V)")
    ap.add_argument("--vout", type=float, required=True, help="Target output voltage (V)")
    ap.add_argument("--iout-a", type=float, required=True, help="Continuous output load current (A)")
    ap.add_argument("--vdropout", type=float, default=0.35, help="LDO dropout voltage at I_out (default: 0.35V)")
    ap.add_argument("--rth-ja-ldo", type=float, default=90.0, help="LDO package R_th_JA in C/W (SOT-223 ~90, SOT-23-5 ~200)")
    ap.add_argument("--rth-ja-buck", type=float, default=65.0, help="Buck IC R_th_JA in C/W (default: 65)")
    ap.add_argument("--buck-eff-pct", type=float, default=90.0, help="Expected synchronous Buck efficiency (default: 90)")
    ap.add_argument("--tamb-c", type=float, default=25.0, help="Ambient temperature (C)")
    ap.add_argument("--force-ldo", action="store_true", help="Fail with exit 1 if LDO is thermally/dropout infeasible")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_regulator(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        ldo, bk = res["ldo"], res["buck"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[reg-calc] {verdict} | Rec={res['recommendation']} | "
            f"LDO: {ldo['efficiency_pct']}% ({ldo['p_diss_w']}W, Tj={ldo['tj_c']}C) vs "
            f"Buck: {bk['efficiency_pct']}% ({bk['p_diss_w']}W, Tj={bk['tj_c']}C, saves {bk['power_saved_w']}W)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
