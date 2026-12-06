#!/usr/bin/env python3
"""
heatsink_fan_calc.py - PCB Copper-Pour Thermal Area & Cooling Fan CFM Airflow Solver (`eda_skill.py cool-calc`).

Two deterministic thermal management subcommands:
  1. `copper`: Computes required PCB copper-pour heatsink area (cm^2) for a hot SMD regulator/MOSFET
     on 1oz or 2oz FR-4 to stay below `--tj-max-c`, and audits `--actual-cm2`.
  2. `airflow`: Computes minimum required forced-air cooling fan flow in CFM and m^3/h (`1.3x` chassis
     impedance margin) to remove `--power-w` within `--dt-air-c` temperature rise.

Usage:
  python scripts/heatsink_fan_calc.py copper --power-w 1.5 --tamb-c 40 --tj-max-c 115 --copper-oz 1 --actual-cm2 12
  python scripts/heatsink_fan_calc.py airflow --power-w 45 --dt-air-c 15 --fan-cfm 10
"""
from __future__ import annotations

import argparse
import json
import math


def solve_copper(args: argparse.Namespace) -> dict:
    dt_allow = max(5.0, args.tj_max_c - args.tamb_c)
    rth_req = dt_allow / max(0.05, args.power_w)
    # Empirical SMD PCB copper-pour R_th_JA model (natural convection):
    # R_th(A_cm2) ~= R_asym + K / sqrt(A_cm2), where 1oz: R_asym=28, K=75; 2oz: R_asym=24, K=62
    r_asym, k_val = (24.0, 62.0) if args.copper_oz >= 2.0 else (28.0, 75.0)

    issues: list[str] = []
    warnings: list[str] = []

    if rth_req <= r_asym:
        req_cm2 = 999.0
        issues.append(
            f"Required R_th_JA ({rth_req:.1f} C/W for {args.power_w}W) is below bare PCB natural-convection asymptote ({r_asym} C/W): MUST add aluminum heatsink or forced airflow"
        )
    else:
        req_cm2 = round((k_val / (rth_req - r_asym)) ** 2, 1)

    est_tj = None
    if args.actual_cm2 is not None:
        rth_act = r_asym + k_val / math.sqrt(max(0.25, args.actual_cm2))
        est_tj = round(args.tamb_c + args.power_w * rth_act, 1)
        if est_tj > args.tj_max_c:
            issues.append(
                f"Actual copper pour ({args.actual_cm2:.1f} cm^2 -> Rth~{rth_act:.1f} C/W) yields Tj={est_tj}C > {args.tj_max_c}C (need >= {req_cm2} cm^2 or heatsink)"
            )
    if req_cm2 > 25.0 and not issues:
        warnings.append(f"Large copper area ({req_cm2} cm^2) needed: consider dual-side pour + 4x4 thermal vias or clip-on heatsink")

    return {
        "mode": "copper",
        "passed": len(issues) == 0,
        "results": {
            "required_rth_ja_c_per_w": round(rth_req, 1),
            "required_copper_cm2": req_cm2,
            "estimated_tj_c": est_tj,
        },
        "issues": issues,
        "warnings": warnings,
    }


def solve_airflow(args: argparse.Namespace) -> dict:
    # Sea-level air: CFM = 1.76 * P_W / dT_C; apply 1.3x enclosure back-pressure margin
    cfm_ideal = 1.76 * args.power_w / max(1.0, args.dt_air_c)
    cfm_req = cfm_ideal * 1.30
    m3h_req = cfm_req * 1.699

    issues: list[str] = []
    warnings: list[str] = []

    if args.fan_cfm is not None and args.fan_cfm < cfm_req:
        issues.append(
            f"Selected fan ({args.fan_cfm:.1f} CFM) < required derated airflow ({cfm_req:.1f} CFM for {args.power_w}W @ {args.dt_air_c}C rise)"
        )
    elif args.fan_cfm is not None and args.fan_cfm < cfm_req * 1.15:
        warnings.append("Tight fan airflow margin (< 15% above derated requirement); check dust filter pressure drop")

    return {
        "mode": "airflow",
        "passed": len(issues) == 0,
        "results": {
            "ideal_cfm": round(cfm_ideal, 2),
            "required_cfm": round(cfm_req, 2),
            "required_m3_per_h": round(m3h_req, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="PCB copper-pour thermal area & cooling fan CFM airflow solver")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_cu = sub.add_parser("copper", help="Size minimum PCB copper-pour heatsink area (cm^2)")
    p_cu.add_argument("--power-w", type=float, required=True, help="Component power dissipation (W)")
    p_cu.add_argument("--tamb-c", type=float, default=35.0, help="Ambient temperature (C)")
    p_cu.add_argument("--tj-max-c", type=float, default=115.0, help="Max allowed junction temperature (C)")
    p_cu.add_argument("--copper-oz", type=float, default=1.0, help="PCB copper weight (1.0 or 2.0 oz)")
    p_cu.add_argument("--actual-cm2", type=float, default=None, help="Optional actual PCB copper area to audit (cm^2)")
    p_cu.add_argument("--json", action="store_true")

    p_af = sub.add_parser("airflow", help="Size forced-air cooling fan CFM / m^3/h")
    p_af.add_argument("--power-w", type=float, required=True, help="Total chassis heat load (W)")
    p_af.add_argument("--dt-air-c", type=float, default=15.0, help="Max allowed exhaust air temperature rise (C)")
    p_af.add_argument("--fan-cfm", type=float, default=None, help="Optional candidate fan rated free-air CFM")
    p_af.add_argument("--json", action="store_true")

    args = ap.parse_args()
    res = solve_copper(args) if args.cmd == "copper" else solve_airflow(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        r = res["results"]
        if args.cmd == "copper":
            print(
                f"[cool-calc:copper] {verdict} | {args.power_w}W ({args.copper_oz}oz) -> req_Rth={r['required_rth_ja_c_per_w']}C/W, "
                f"req_area={r['required_copper_cm2']}cm^2 (est_Tj={r['estimated_tj_c']}C)"
            )
        else:
            print(
                f"[cool-calc:airflow] {verdict} | {args.power_w}W @ dT={args.dt_air_c}C -> req={r['required_cfm']} CFM ({r['required_m3_per_h']} m^3/h)"
            )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
