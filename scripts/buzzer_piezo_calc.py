#!/usr/bin/env python3
"""
buzzer_piezo_calc.py - Piezo & Magnetic Buzzer Driver, Bleed Resistor, Flyback & SPL Distance Auditor (`eda_skill.py buzz-calc`).

Prevents silent piezo buzzers, fried MCU GPIOs, and missing flyback kickback protection:
  - `piezo` (capacitive): checks parallel bleed resistor for single-ended open-drain/BJT drivers & computes H-bridge +6dB boost.
  - `magnetic` (inductive): checks coil current V_dd / R_coil vs driver/GPIO rating and enforces flyback diode protection.
  - Computes acoustic SPL attenuation at target listening distance (inverse-square -6 dB per doubling of distance).

Usage:
  python scripts/buzzer_piezo_calc.py --kind magnetic --vdd 3.3 --rcoil-ohm 16 --driver transistor --flyback-diode --spl-10cm-db 85 --dist-cm 100
  python scripts/buzzer_piezo_calc.py --kind piezo --vdd 3.3 --driver single-ended --rbleed-ohm 1000 --spl-10cm-db 80 --dist-cm 50
"""
from __future__ import annotations

import argparse
import json
import math


def audit_buzzer(args: argparse.Namespace) -> dict:
    issues: list[str] = []
    warnings: list[str] = []

    dist_cm = max(10.0, args.dist_cm)
    bridge_bonus_db = 6.0 if (args.kind == "piezo" and args.driver == "h-bridge") else 0.0
    spl_at_dist = args.spl_10cm_db + bridge_bonus_db - 20.0 * math.log10(dist_cm / 10.0)
    i_peak_ma = 0.0

    if args.kind == "magnetic":
        i_peak_ma = (args.vdd / max(1.0, args.rcoil_ohm)) * 1000.0
        if args.driver == "gpio" and i_peak_ma > args.gpio_max_ma:
            issues.append(
                f"Direct GPIO drive of {args.rcoil_ohm:.0f}Ohm magnetic buzzer draws {i_peak_ma:.1f}mA > GPIO limit ({args.gpio_max_ma:.0f}mA): "
                f"use low-side NMOS/BJT (--driver transistor)"
            )
        if not args.flyback_diode:
            issues.append(
                "Magnetic buzzer is an inductive coil without --flyback-diode: turn-off kickback spike will damage driver / reset MCU (add 1N4148W / SS14)"
            )
    else:
        if args.driver == "single-ended" and args.rbleed_ohm <= 0:
            issues.append(
                "Single-ended piezo buzzer driver missing parallel bleed resistor (--rbleed-ohm 1000): "
                "piezo capacitance stays charged and produces almost no sound!"
            )
        elif args.driver == "single-ended" and args.rbleed_ohm > 10000:
            warnings.append(f"High piezo bleed resistor ({args.rbleed_ohm:.0f} Ohm > 10k): reduces acoustic volume; 1k-4.7k typical")

    if spl_at_dist < args.min_spl_db:
        issues.append(
            f"Acoustic SPL at {dist_cm:.0f}cm ({spl_at_dist:.1f} dB) < target ({args.min_spl_db:.1f} dB): "
            f"use H-bridge differential drive (+6 dB), higher V_dd, or louder transducer"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "kind": args.kind,
            "driver": args.driver,
            "i_peak_ma": round(i_peak_ma, 1) if args.kind == "magnetic" else None,
            "spl_at_dist_db": round(spl_at_dist, 1),
            "dist_cm": dist_cm,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Piezo & magnetic buzzer driver, flyback diode & SPL distance auditor")
    ap.add_argument("--kind", choices=("magnetic", "piezo"), default="magnetic", help="Transducer type (default: magnetic)")
    ap.add_argument("--vdd", type=float, default=3.3, help="Buzzer supply voltage in V (default: 3.3)")
    ap.add_argument("--rcoil-ohm", type=float, default=16.0, help="Magnetic buzzer DC coil resistance in Ohm (default: 16)")
    ap.add_argument("--driver", choices=("gpio", "transistor", "single-ended", "h-bridge"), default="transistor", help="Driver topology")
    ap.add_argument("--gpio-max-ma", type=float, default=12.0, help="MCU GPIO max continuous current in mA (default: 12)")
    ap.add_argument("--flyback-diode", action="store_true", help="Indicates anti-parallel flyback diode is populated")
    ap.add_argument("--rbleed-ohm", type=float, default=0.0, help="Parallel bleed resistor across piezo disc in Ohm (e.g. 1000)")
    ap.add_argument("--spl-10cm-db", type=float, default=85.0, help="Datasheet SPL rating at 10 cm in dB (default: 85)")
    ap.add_argument("--dist-cm", type=float, default=100.0, help="Target listener distance in cm (default: 100)")
    ap.add_argument("--min-spl-db", type=float, default=60.0, help="Minimum required SPL at target distance in dB (default: 60)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_buzzer(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        cur_s = f" | I_coil={r['i_peak_ma']}mA" if r["i_peak_ma"] is not None else ""
        print(f"[buzz-calc] {verdict} ({r['kind']}/{r['driver']}){cur_s} | SPL@{r['dist_cm']:.0f}cm={r['spl_at_dist_db']}dB")
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
