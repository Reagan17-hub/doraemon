#!/usr/bin/env python3
"""
relay_coil_driver_calc.py - Relay / Solenoid Coil Driver, Forced-Beta BJT, Flyback Diode & Contact Derating Auditor (`eda_skill.py relay-calc`).

Catches classic relay-driver hardware bugs:
  1. BJT base resistor too large -> fails forced-beta saturation (I_b >= I_coil / 10) causing BJT overheating & weak pull-in.
  2. Base current exceeding MCU GPIO pin sink/source capability.
  3. Undersized flyback diode (V_rrm < 2 * V_coil or I_f < I_coil) -> inductive kickback destroys driver / resets MCU.
  4. Un-derated relay contacts under inductive/motor loads (requires <= 40% rated current vs <= 75% resistive).

Usage:
  python scripts/relay_coil_driver_calc.py --vcoil 5 --rcoil-ohm 70 --driver bjt --vgpio 3.3 --rbase-ohm 330 --flyback-vrrm 40 --flyback-if-a 1.0 --contact-load-a 5 --contact-rated-a 10 --load-type resistive
"""
from __future__ import annotations

import argparse
import json


def audit_relay(args: argparse.Namespace) -> dict:
    i_coil_ma = (args.vcoil / max(1.0, args.rcoil_ohm)) * 1000.0
    i_coil_a = i_coil_ma / 1000.0
    p_coil_w = (args.vcoil ** 2) / max(1.0, args.rcoil_ohm)

    issues: list[str] = []
    warnings: list[str] = []
    i_base_ma = 0.0
    forced_beta = 0.0

    if args.driver == "bjt":
        i_base_ma = max(0.0, (args.vgpio - 0.7) / max(10.0, args.rbase_ohm)) * 1000.0
        forced_beta = i_coil_ma / max(1e-4, i_base_ma)
        if forced_beta > 15.0:
            issues.append(
                f"BJT forced beta ({forced_beta:.1f} > 15): insufficient saturation base current ({i_base_ma:.2f}mA for {i_coil_ma:.1f}mA coil) -- "
                f"lower R_base <= {((args.vgpio - 0.7) / (i_coil_a / 10.0)):.0f} Ohm or switch to logic-level NMOS"
            )
        elif forced_beta > 10.0:
            warnings.append(f"Marginal BJT saturation forced beta ({forced_beta:.1f}; <= 10 recommended for low V_ce(sat))")
        if i_base_ma > args.gpio_max_ma:
            issues.append(
                f"Base drive current ({i_base_ma:.2f}mA) exceeds MCU GPIO limit ({args.gpio_max_ma:.1f}mA): use NMOS (AO3400A/2N7002) or Darlington"
            )
    else:
        vgs_margin = args.vgpio - args.vth_max
        if vgs_margin < 1.0:
            issues.append(
                f"MOSFET V_gs headroom ({vgs_margin:.2f}V < 1.0V) at V_gpio={args.vgpio}V vs V_th_max={args.vth_max}V: use logic-level FET"
            )

    if args.flyback_vrrm < args.vcoil * 2.0:
        issues.append(
            f"Flyback diode V_rrm ({args.flyback_vrrm}V) < 2x V_coil ({args.vcoil * 2.0:.1f}V): use 1N4148W (>=75V) or SS14/M7"
        )
    if args.flyback_if_a < i_coil_a:
        issues.append(
            f"Flyback diode forward current ({args.flyback_if_a}A) < coil current ({i_coil_a:.3f}A): diode overload on turn-off"
        )

    if args.contact_load_a > 0 and args.contact_rated_a > 0:
        limit_factor = 0.75 if args.load_type == "resistive" else 0.40
        max_allow_a = args.contact_rated_a * limit_factor
        if args.contact_load_a > max_allow_a + 1e-6:
            issues.append(
                f"Relay contact load ({args.contact_load_a:.2f}A {args.load_type}) exceeds derated limit ({max_allow_a:.2f}A = {limit_factor*100:.0f}% of {args.contact_rated_a:.1f}A): "
                f"contact arcing/welding risk -- upgrade relay or add RC snubber/MOV"
            )

    return {
        "passed": len(issues) == 0,
        "results": {
            "driver": args.driver,
            "i_coil_ma": round(i_coil_ma, 1),
            "p_coil_w": round(p_coil_w, 3),
            "i_base_ma": round(i_base_ma, 2) if args.driver == "bjt" else None,
            "forced_beta": round(forced_beta, 1) if args.driver == "bjt" else None,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Relay/solenoid coil driver, flyback diode & contact derating auditor")
    ap.add_argument("--vcoil", type=float, default=5.0, help="Relay coil voltage in V (default: 5.0)")
    ap.add_argument("--rcoil-ohm", type=float, required=True, help="Relay coil DC resistance in Ohm (e.g. 70 for 5V SRD-05VDC)")
    ap.add_argument("--driver", choices=("bjt", "mosfet"), default="bjt", help="Low-side driver type (default: bjt)")
    ap.add_argument("--vgpio", type=float, default=3.3, help="MCU GPIO high voltage in V (default: 3.3)")
    ap.add_argument("--rbase-ohm", type=float, default=330.0, help="BJT base resistor in Ohm (default: 330)")
    ap.add_argument("--gpio-max-ma", type=float, default=12.0, help="MCU GPIO max continuous source current in mA (default: 12)")
    ap.add_argument("--vth-max", type=float, default=1.5, help="MOSFET max V_gs(th) in V when --driver mosfet (default: 1.5)")
    ap.add_argument("--flyback-vrrm", type=float, default=40.0, help="Flyback diode reverse voltage rating V_rrm in V (default: 40)")
    ap.add_argument("--flyback-if-a", type=float, default=1.0, help="Flyback diode forward current rating I_f in A (default: 1.0)")
    ap.add_argument("--contact-load-a", type=float, default=0.0, help="Optional switched contact load current in A")
    ap.add_argument("--contact-rated-a", type=float, default=10.0, help="Relay datasheet resistive contact rating in A (default: 10)")
    ap.add_argument("--load-type", choices=("resistive", "inductive"), default="resistive", help="Switched load type (default: resistive)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_relay(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        extra = f" | I_b={r['i_base_ma']}mA (beta_f={r['forced_beta']})" if r["driver"] == "bjt" else ""
        print(f"[relay-calc] {verdict} ({r['driver']}) | I_coil={r['i_coil_ma']}mA ({r['p_coil_w']}W){extra}")
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
