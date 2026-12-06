#!/usr/bin/env python3
"""
motor_driver_calc.py - H-Bridge Motor/Solenoid Thermal, Flyback Diode & Shunt Current-Limit Solver (`eda_skill.py motor-calc`).

Deterministic electromechanical driver sizing for DRV8833 / TB6612FNG / TMC2209 / MOSFET H-bridges:
  1. H-Bridge Thermal Audit: computes hot conduction loss (I_rms^2 * R_ds_on_hs_ls * 1.35) + PWM
     switching loss, junction temperature Tj, and stall-current peak headroom.
  2. Current-Sense Shunt (`R_shunt`) Sizing: calculates exact & standard shunt resistance from
     `V_ref / I_trip`, continuous power `I_rms^2 * R_shunt`, and minimum SMD resistor package (`0603`..`2512`).
  3. Inductive Flyback Energy & Diode Check: verifies `V_rrm >= 1.5 * V_bus` and computes turn-off
     inductive energy `0.5 * L * I_stall^2` (mJ).

Usage:
  python scripts/motor_driver_calc.py --vbus 12 --irms-a 1.2 --istall-a 2.0 --rdson-total-mohm 360 --ic-imax-a 2.5 --rth-ja 45 --vref-v 0.2 --itrip-a 2.0
"""
from __future__ import annotations

import argparse
import json

SHUNT_PACKAGES = [
    (0.06, "0603 (0.1W)"),
    (0.15, "0805 (0.25W)"),
    (0.30, "1206 (0.5W)"),
    (0.60, "2010 (1.0W)"),
    (1.20, "2512 (2.0W)"),
]


def _pick_shunt_pkg(p_w: float) -> str:
    for limit, pkg in SHUNT_PACKAGES:
        if p_w <= limit:
            return pkg
    return "2512 x2 parallel or Power Shunt (>2W)"


def solve_motor(args: argparse.Namespace) -> dict:
    rds_hot_ohm = (args.rdson_total_mohm / 1000.0) * 1.35
    p_cond = (args.irms_a ** 2) * rds_hot_ohm
    p_sw = 0.5 * args.vbus * args.irms_a * (args.tsw_ns * 1e-9) * (args.fpwm_khz * 1e3)
    p_total = p_cond + p_sw
    tj_c = args.tamb_c + p_total * args.rth_ja

    r_shunt = args.vref_v / max(0.05, args.itrip_a)
    p_shunt = (args.irms_a ** 2) * r_shunt
    p_shunt_stall = (args.istall_a ** 2) * r_shunt
    shunt_pkg = _pick_shunt_pkg(max(p_shunt, p_shunt_stall * 0.5))

    flyback_v_req = args.vbus * 1.5
    energy_mj = 0.5 * (args.inductance_mh * 1e-3) * (args.istall_a ** 2) * 1e3

    issues: list[str] = []
    warnings: list[str] = []

    if args.istall_a > args.ic_imax_a:
        issues.append(
            f"Motor stall current ({args.istall_a:.2f}A) exceeds driver peak current rating ({args.ic_imax_a:.2f}A): driver will hit OCP or burn"
        )
    if tj_c > 125.0:
        issues.append(
            f"Driver junction temperature Tj={tj_c:.1f}C > 125C (P_total={p_total:.2f}W @ RthJA={args.rth_ja}C/W): add thermal vias, copper pour, or lower Rds(on) driver"
        )
    elif tj_c > 105.0:
        warnings.append(f"Elevated driver Tj={tj_c:.1f}C (>105C); ensure generous GND thermal pad + 3x3 thermal via array")

    if args.diode_vrrm_v is not None and args.diode_vrrm_v < flyback_v_req:
        issues.append(
            f"Flyback diode V_rrm ({args.diode_vrrm_v:.1f}V) < 1.5x V_bus ({flyback_v_req:.1f}V): pick >= {flyback_v_req:.0f}V Schottky"
        )

    return {
        "passed": len(issues) == 0,
        "driver": {
            "p_cond_w": round(p_cond, 3),
            "p_sw_w": round(p_sw, 3),
            "p_total_w": round(p_total, 3),
            "tj_c": round(tj_c, 1),
            "stall_margin_x": round(args.ic_imax_a / max(0.01, args.istall_a), 2),
        },
        "shunt": {
            "r_shunt_ohm": round(r_shunt, 4),
            "p_rms_w": round(p_shunt, 3),
            "p_stall_w": round(p_shunt_stall, 3),
            "recommended_package": shunt_pkg,
        },
        "flyback": {
            "min_diode_vrrm_v": round(flyback_v_req, 1),
            "inductive_energy_mj": round(energy_mj, 3),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="H-Bridge motor/solenoid thermal, flyback & current-sense shunt solver")
    ap.add_argument("--vbus", type=float, required=True, help="Motor supply voltage V_bus (V)")
    ap.add_argument("--irms-a", type=float, required=True, help="Continuous RMS motor current (A)")
    ap.add_argument("--istall-a", type=float, required=True, help="Peak / locked-rotor stall current (A)")
    ap.add_argument("--rdson-total-mohm", type=float, default=360.0, help="High-side + Low-side Rds(on) sum at 25C in mOhm (default: 360 for DRV8833)")
    ap.add_argument("--ic-imax-a", type=float, default=2.0, help="Driver IC peak current rating (A)")
    ap.add_argument("--rth-ja", type=float, default=45.0, help="Driver thermal resistance R_th_JA (C/W, default: 45)")
    ap.add_argument("--tamb-c", type=float, default=25.0, help="Ambient temperature (C)")
    ap.add_argument("--fpwm-khz", type=float, default=20.0, help="PWM frequency (kHz, default: 20)")
    ap.add_argument("--tsw-ns", type=float, default=120.0, help="Switching rise+fall overlap time (ns, default: 120)")
    ap.add_argument("--vref-v", type=float, default=0.20, help="Current-limit comparator reference V_ref (V, default: 0.20)")
    ap.add_argument("--itrip-a", type=float, default=2.0, help="Target current-limit trip threshold I_trip (A)")
    ap.add_argument("--inductance-mh", type=float, default=2.5, help="Winding inductance (mH, default: 2.5)")
    ap.add_argument("--diode-vrrm-v", type=float, default=None, help="Optional external flyback diode V_rrm rating (V)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_motor(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        d, s, f = res["driver"], res["shunt"], res["flyback"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[motor-calc] {verdict} | P_tot={d['p_total_w']}W, Tj={d['tj_c']}C | "
            f"R_shunt={s['r_shunt_ohm']} Ohm ({s['p_rms_w']}W -> {s['recommended_package']}) | "
            f"Flyback >= {f['min_diode_vrrm_v']}V ({f['inductive_energy_mj']} mJ)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
