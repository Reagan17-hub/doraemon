#!/usr/bin/env python3
"""
current_sense_amp_calc.py - Current-Sense Amplifier (INA180/INA240/INA219) Shunt, Headroom & Error Auditor (`eda_skill.py csa-calc`).

Catches common current-sensing design bugs:
  1. Common-mode bus voltage V_bus exceeding CSA V_cm_max rating.
  2. Shunt full-scale output V_ref + I_max * R_shunt * Gain clipping ADC rail V_adc.
  3. Shunt resistor power dissipation exceeding 50% derated package rating (prevents TCR drift).
  4. Input offset voltage V_os dominating low-current measurement accuracy at I_min.

Usage:
  python scripts/current_sense_amp_calc.py --vbus 24 --vcm-max 26 --imax-a 5 --imin-a 0.2 --r-shunt-mohm 10 --gain 50 --vadc 3.3 --r-watt 1.0
"""
from __future__ import annotations

import argparse
import json


def audit_csa(args: argparse.Namespace) -> dict:
    r_ohm = max(1e-5, args.r_shunt_mohm * 1e-3)
    v_shunt_max_mv = args.imax_a * r_ohm * 1000.0
    v_out_max = args.vref + (args.imax_a * r_ohm * args.gain)
    p_shunt_w = (args.imax_a ** 2) * r_ohm
    p_allow_w = args.r_watt * 0.50

    v_shunt_min_uv = max(1.0, args.imin_a * r_ohm * 1e6)
    vos_err_pct = (args.vos_uv / v_shunt_min_uv) * 100.0

    issues: list[str] = []
    warnings: list[str] = []

    if args.vbus > args.vcm_max:
        issues.append(
            f"Bus voltage ({args.vbus:.1f}V) exceeds CSA common-mode limit V_cm_max ({args.vcm_max:.1f}V): IC breakdown risk"
        )
    if v_out_max > args.vadc - 0.05:
        issues.append(
            f"CSA full-scale output ({v_out_max:.3f}V) clips ADC reference ({args.vadc:.2f}V): lower R_shunt or Gain"
        )
    if p_shunt_w > args.r_watt * 0.80:
        issues.append(
            f"Shunt dissipation ({p_shunt_w:.3f}W) exceeds 80% of package rating ({args.r_watt:.2f}W): thermal/TCR failure"
        )
    elif p_shunt_w > p_allow_w:
        warnings.append(
            f"Shunt dissipation ({p_shunt_w:.3f}W) > 50% precision derating ({p_allow_w:.2f}W): consider larger 2512 shunt"
        )

    if vos_err_pct > args.max_err_pct:
        issues.append(
            f"Low-current V_os error at I_min={args.imin_a}A is {vos_err_pct:.2f}% (> {args.max_err_pct:.1f}% limit): "
            f"use lower-Vos CSA (e.g. INA240/INA181) or larger R_shunt"
        )
    elif vos_err_pct > args.max_err_pct * 0.6:
        warnings.append(f"Moderate low-current offset error ({vos_err_pct:.2f}% at {args.imin_a}A)")

    return {
        "passed": len(issues) == 0,
        "results": {
            "v_shunt_max_mv": round(v_shunt_max_mv, 2),
            "v_out_max_v": round(v_out_max, 3),
            "p_shunt_w": round(p_shunt_w, 4),
            "vos_err_at_imin_pct": round(vos_err_pct, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Current-sense amplifier shunt, ADC headroom & offset-error auditor")
    ap.add_argument("--vbus", type=float, default=12.0, help="Monitored rail common-mode voltage (V, default: 12)")
    ap.add_argument("--vcm-max", type=float, default=26.0, help="CSA max common-mode voltage (V, default: 26 for INA180)")
    ap.add_argument("--imax-a", type=float, required=True, help="Maximum full-scale load current (A)")
    ap.add_argument("--imin-a", type=float, default=0.1, help="Minimum current requiring accuracy (A, default: 0.1)")
    ap.add_argument("--r-shunt-mohm", type=float, required=True, help="Shunt resistance in mOhm")
    ap.add_argument("--gain", type=float, default=50.0, help="CSA voltage gain V/V (default: 50)")
    ap.add_argument("--vref", type=float, default=0.0, help="Output reference offset voltage for bidirectional sensing (V, default: 0)")
    ap.add_argument("--vadc", type=float, default=3.3, help="ADC full-scale reference voltage (V, default: 3.3)")
    ap.add_argument("--vos-uv", type=float, default=150.0, help="CSA max input offset voltage in uV (default: 150)")
    ap.add_argument("--r-watt", type=float, default=1.0, help="Shunt resistor rated power in W (default: 1.0)")
    ap.add_argument("--max-err-pct", type=float, default=10.0, help="Max allowed offset error %% at I_min (default: 10)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_csa(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[csa-calc] {verdict} | V_shunt={r['v_shunt_max_mv']}mV -> V_out={r['v_out_max_v']}V | "
            f"P_shunt={r['p_shunt_w']}W | Vos_err@Imin={r['vos_err_at_imin_pct']}%"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
