#!/usr/bin/env python3
"""
snubber_rc_calc.py - Switching-Node & Relay RC Snubber Damping & Wattage Solver (`eda_skill.py snubber-calc`).

Sizes RC snubbers to suppress Buck SW-node EMI ringing or inductive relay contact arcing:
  1. Computes parasitic ringing frequency f_ring = 1 / (2 * pi * sqrt(L_par * C_par)) & Z_0 = sqrt(L_par / C_par).
  2. Sizes optimal critical-damping R_snub ~= Z_0 (nearest E24) and C_snub = 3 * C_par.
  3. Computes snubber resistor power dissipation P_snub = C_snub * V_bus^2 * f_sw (2 transitions/cycle -> 1x C*V^2*f_sw),
     recommends minimum SMD wattage package, and audits optional `--r-watt`.

Usage:
  python scripts/snubber_rc_calc.py --vbus 24 --fsw-khz 500 --lpar-nh 15 --cpar-pf 220 --r-watt 0.5
"""
from __future__ import annotations

import argparse
import json
import math

E24_BASE = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]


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
    return round(min(E24_BASE, key=lambda x: abs(x - val)) * exp, 2)


def _pick_pkg(p_w: float) -> str:
    if p_w <= 0.05:
        return "0603 (0.1W)"
    if p_w <= 0.15:
        return "0805 (0.25W)"
    if p_w <= 0.30:
        return "1206 (0.5W)"
    if p_w <= 0.65:
        return "2010 (1.0W)"
    if p_w <= 1.30:
        return "2512 (2.0W)"
    return "2512 x2 parallel (>2W)"


def solve_snubber(args: argparse.Namespace) -> dict:
    l_h = args.lpar_nh * 1e-9
    c_f = args.cpar_pf * 1e-12
    f_ring_mhz = (1.0 / (2.0 * math.pi * math.sqrt(max(1e-24, l_h * c_f)))) / 1e6
    z0 = math.sqrt(l_h / max(1e-18, c_f))
    r_e24 = _nearest_e24(z0)
    c_snub_pf = round(args.cpar_pf * 3.0, 1)
    p_snub_w = (c_snub_pf * 1e-12) * (args.vbus ** 2) * (args.fsw_khz * 1e3)
    pkg = _pick_pkg(p_snub_w)

    issues: list[str] = []
    warnings: list[str] = []

    if args.r_watt is not None and p_snub_w > args.r_watt * 0.70:
        issues.append(
            f"Snubber resistor dissipation ({p_snub_w:.3f}W) exceeds 70% derated rating ({args.r_watt * 0.70:.3f}W): use {pkg}"
        )
    if p_snub_w > 1.0:
        warnings.append(f"High snubber loss ({p_snub_w:.2f}W): minimize PCB SW-node loop inductance L_par first")

    return {
        "passed": len(issues) == 0,
        "results": {
            "f_ring_mhz": round(f_ring_mhz, 2),
            "z0_ohm": round(z0, 2),
            "r_snub_e24_ohm": r_e24,
            "c_snub_pf": c_snub_pf,
            "c_min_voltage_v": round(args.vbus * 2.0, 1),
            "p_snub_w": round(p_snub_w, 4),
            "recommended_package": pkg,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Switching-node & relay RC snubber damping & wattage solver")
    ap.add_argument("--vbus", type=float, required=True, help="Switching bus voltage V_bus (V)")
    ap.add_argument("--fsw-khz", type=float, default=500.0, help="Switching frequency in kHz (default: 500)")
    ap.add_argument("--lpar-nh", type=float, default=15.0, help="Parasitic loop inductance L_par in nH (default: 15)")
    ap.add_argument("--cpar-pf", type=float, default=220.0, help="Parasitic switch node capacitance C_par in pF (default: 220)")
    ap.add_argument("--r-watt", type=float, default=None, help="Optional candidate snubber resistor power rating (W)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_snubber(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[snubber-calc] {verdict} | f_ring={r['f_ring_mhz']}MHz (Z0={r['z0_ohm']}R) | "
            f"R={r['r_snub_e24_ohm']}R, C={r['c_snub_pf']}pF (>={r['c_min_voltage_v']}V C0G) | "
            f"P={r['p_snub_w']}W -> {r['recommended_package']}"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
