#!/usr/bin/env python3
"""
supercap_backup_calc.py - RTC / SRAM Supercapacitor Backup Runtime, Leakage & Charge-Limiter Auditor (`eda_skill.py scap-calc`).

Prevents dead RTC clocks and LDO brown-outs during initial supercapacitor charging:
  1. Enforces supercap voltage rating (V_chg <= V_cap_max; warns > 90% rated voltage for lifespan).
  2. Combines RTC/SRAM load current with supercap self-discharge leakage to compute realistic backup runtime (hours/days).
  3. Checks series charge-limiting resistor peak current against supply rail budget & 5*R*C full-charge time.

Usage:
  python scripts/supercap_backup_calc.py --cap-f 0.47 --vcap-max 5.5 --vsrc 3.3 --vdiode 0.3 --vmin 1.8 --iload-ua 2.0 --ileak-ua 2.0 --rchg-ohm 100 --target-hours 48
"""
from __future__ import annotations

import argparse
import json


def audit_supercap(args: argparse.Namespace) -> dict:
    v_chg = max(0.0, args.vsrc - args.vdiode)
    issues: list[str] = []
    warnings: list[str] = []

    if v_chg > args.vcap_max + 1e-6:
        issues.append(
            f"Charge voltage ({v_chg:.2f}V) exceeds supercap rated maximum ({args.vcap_max:.2f}V): electrolyte breakdown risk"
        )
    elif v_chg > args.vcap_max * 0.90:
        warnings.append(f"Supercap charged > 90% of rated voltage ({v_chg:.2f}V / {args.vcap_max:.2f}V): derate to <= 85% for long life")

    if v_chg <= args.vmin:
        issues.append(f"Charge voltage ({v_chg:.2f}V) <= RTC minimum backup voltage ({args.vmin:.2f}V): zero backup time")
        return {"passed": False, "results": {}, "issues": issues, "warnings": warnings}

    i_tot_ua = max(0.1, args.iload_ua + args.ileak_ua)
    c_eff = args.cap_f * args.derate
    t_sec = c_eff * (v_chg - args.vmin) / (i_tot_ua * 1e-6)
    t_hours = t_sec / 3600.0

    i_chg_peak_ma = (v_chg / max(1.0, args.rchg_ohm)) * 1000.0
    p_rchg_w = (v_chg ** 2) / max(1.0, args.rchg_ohm)
    t_chg_min = (5.0 * args.rchg_ohm * args.cap_f) / 60.0

    if t_hours < args.target_hours:
        issues.append(
            f"Backup runtime ({t_hours:.1f} h) < target ({args.target_hours:.1f} h) at I_total={i_tot_ua:.1f}uA (load+leak): "
            f"increase supercap >= {args.cap_f * (args.target_hours / max(0.01, t_hours)):.2f} F"
        )
    if i_chg_peak_ma > args.isrc_max_ma:
        issues.append(
            f"Initial supercap charge current ({i_chg_peak_ma:.1f} mA) > supply budget ({args.isrc_max_ma:.1f} mA): "
            f"raise R_chg >= {(v_chg / (args.isrc_max_ma / 1000.0)):.0f} Ohm to prevent rail brown-out"
        )
    if p_rchg_w > 0.25:
        warnings.append(f"High initial R_chg surge power ({p_rchg_w:.2f}W): use 0805/1206 resistor")

    return {
        "passed": len(issues) == 0,
        "results": {
            "v_chg_v": round(v_chg, 2),
            "i_total_ua": round(i_tot_ua, 2),
            "runtime_hours": round(t_hours, 1),
            "runtime_days": round(t_hours / 24.0, 2),
            "i_chg_peak_ma": round(i_chg_peak_ma, 1),
            "t_full_charge_min": round(t_chg_min, 1),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="RTC/SRAM supercapacitor backup runtime, leakage & charge-limiter auditor")
    ap.add_argument("--cap-f", type=float, required=True, help="Nominal supercapacitor value in Farads (e.g. 0.47)")
    ap.add_argument("--vcap-max", type=float, default=5.5, help="Supercapacitor max voltage rating in V (default: 5.5)")
    ap.add_argument("--vsrc", type=float, default=3.3, help="Charging rail voltage in V (default: 3.3)")
    ap.add_argument("--vdiode", type=float, default=0.3, help="Series Schottky diode forward drop in V (default: 0.3)")
    ap.add_argument("--vmin", type=float, default=1.8, help="Minimum RTC/SRAM backup voltage in V (default: 1.8)")
    ap.add_argument("--iload-ua", type=float, default=2.0, help="RTC/SRAM backup load current in uA (default: 2.0)")
    ap.add_argument("--ileak-ua", type=float, default=2.0, help="Supercap steady-state leakage current in uA (default: 2.0)")
    ap.add_argument("--rchg-ohm", type=float, default=100.0, help="Series charge-limiting resistor in Ohm (default: 100)")
    ap.add_argument("--isrc-max-ma", type=float, default=50.0, help="Max allowed initial charge current from rail in mA (default: 50)")
    ap.add_argument("--target-hours", type=float, default=48.0, help="Target backup retention time in hours (default: 48)")
    ap.add_argument("--derate", type=float, default=0.80, help="End-of-life capacitance derating factor (default: 0.80)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_supercap(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        if r:
            print(
                f"[scap-calc] {verdict} | V_chg={r['v_chg_v']}V | Runtime={r['runtime_hours']}h ({r['runtime_days']}d) "
                f"@ {r['i_total_ua']}uA | I_chg_pk={r['i_chg_peak_ma']}mA (5RC={r['t_full_charge_min']}min)"
            )
        else:
            print(f"[scap-calc] {verdict}")
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
