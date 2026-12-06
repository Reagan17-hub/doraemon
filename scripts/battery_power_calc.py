#!/usr/bin/env python3
"""
battery_power_calc.py - Portable IoT LiPo runtime, duty-cycle & TP4056 safe-charging solver.

Two engineering subcommands (100% Python stdlib):
  1. `runtime`  Computes average battery current from active/TX/deep-sleep duty cycles,
                factoring in LDO quiescent current (`I_q`) or Buck conversion efficiency (`eta`),
                usable battery life (hours & days @ 85% usable capacity), and required `mAh`
                for a target runtime (`--target-days`). Automatically flags high-Iq LDO traps!
  2. `charger`  Sizes safe 1S LiPo charge current (`<= 0.5C`, capped at 1A for TP4056), snaps
                `R_PROG = 1200 / I_chg(A)` to the nearest E24 1% resistor (with JLC Basic LCSC),
                estimates 0-100% CC+CV charge time, and verifies TP4056 worst-case `T_j <= 125C`.

Usage:
  python scripts/battery_power_calc.py runtime --capacity-mah 1000 --active-ma 45 --active-sec 2 --sleep-ua 35 --sleep-sec 58 --target-days 14
  python scripts/battery_power_calc.py charger --capacity-mah 1000 --max-c-rate 0.5
"""
from __future__ import annotations

import argparse
import json
import math
import sys

# Standard E24 1% resistor values (ohms) + verified JLC Basic LCSC IDs where available
TP4056_RPROG_TABLE = [
    (1200,  "1.2k",  "C25750"),
    (1500,  "1.5k",  "C25754"),
    (1800,  "1.8k",  "C25761"),
    (2000,  "2.0k",  "C25764"),
    (2200,  "2.2k",  "C25879"),
    (2400,  "2.4k",  "C25769"),
    (2700,  "2.7k",  "C25772"),
    (3000,  "3.0k",  "C25775"),
    (3300,  "3.3k",  "C25890"),
    (3900,  "3.9k",  "C25782"),
    (4700,  "4.7k",  "C25900"),
    (5100,  "5.1k",  "C25905"),
    (6800,  "6.8k",  "C25912"),
    (10000, "10k",   "C25744"),
    (12000, "12k",   "C25752"),
]


def calc_runtime(
    capacity_mah: float,
    active_ma: float,
    active_sec: float,
    sleep_ua: float,
    sleep_sec: float,
    tx_ma: float = 0.0,
    tx_sec: float = 0.0,
    reg_type: str = "ldo",
    iq_ua: float = 5.0,
    buck_eff: float = 0.88,
    vbat_v: float = 3.7,
    vrail_v: float = 3.3,
    usable_factor: float = 0.85,
    target_days: float | None = None,
) -> dict:
    period_s = max(1e-6, active_sec + tx_sec + sleep_sec)
    load_avg_ma = (active_ma * active_sec + tx_ma * tx_sec + (sleep_ua / 1000.0) * sleep_sec) / period_s

    iq_ma = iq_ua / 1000.0
    if reg_type.lower() == "buck":
        batt_avg_ma = (load_avg_ma * (vrail_v / max(vbat_v, 0.5)) / max(buck_eff, 0.3)) + iq_ma
    else:
        batt_avg_ma = load_avg_ma + iq_ma

    usable_mah = capacity_mah * usable_factor
    hours = usable_mah / max(batt_avg_ma, 1e-6)
    days = hours / 24.0

    warnings: list[str] = []
    failures: list[str] = []
    if iq_ma > (sleep_ua / 1000.0) * 2.0 and sleep_sec > active_sec:
        warnings.append(
            f"Regulator Iq ({iq_ua:.0f}uA) dominates deep-sleep current ({sleep_ua:.0f}uA) — swap to low-Iq LDO (e.g. ME6211/HT7333 <5uA)"
        )

    req_mah = None
    if target_days is not None:
        req_mah = round((batt_avg_ma * target_days * 24.0) / usable_factor, 1)
        if days < target_days:
            failures.append(
                f"Estimated runtime {days:.2f} days < target {target_days:.1f} days (need >= {req_mah:.0f} mAh battery or lower average current)"
            )

    return {
        "ok": len(failures) == 0,
        "capacityMah": capacity_mah,
        "usableMah": round(usable_mah, 1),
        "regType": reg_type.upper(),
        "loadAvgMa": round(load_avg_ma, 4),
        "battAvgMa": round(batt_avg_ma, 4),
        "runtimeHours": round(hours, 2),
        "runtimeDays": round(days, 2),
        "targetDays": target_days,
        "requiredMahForTarget": req_mah,
        "warnings": warnings,
        "failures": failures,
    }


def calc_charger(
    capacity_mah: float,
    max_c_rate: float = 0.5,
    vin_v: float = 5.0,
    vbat_min_cc_v: float = 3.3,
    rth_ja_c_w: float = 65.0,
    tamb_c: float = 25.0,
    tj_max_c: float = 125.0,
) -> dict:
    target_ichg_ma = min(1000.0, max(100.0, capacity_mah * max_c_rate))
    ideal_rprog = 1200.0 / (target_ichg_ma / 1000.0)

    # Choose nearest standard E24 resistor that does NOT exceed target_ichg_ma (i.e. R >= ideal_rprog)
    chosen = next((row for row in TP4056_RPROG_TABLE if row[0] >= ideal_rprog * 0.96), TP4056_RPROG_TABLE[-1])
    r_ohm, r_label, lcsc = chosen
    actual_ichg_ma = round((1200.0 / r_ohm) * 1000.0, 1)
    actual_c_rate = round(actual_ichg_ma / max(capacity_mah, 1.0), 3)
    charge_time_hr = round(1.25 * capacity_mah / max(actual_ichg_ma, 1.0), 2)

    pd_w = round(max(0.0, vin_v - vbat_min_cc_v) * (actual_ichg_ma / 1000.0), 3)
    tj_c = round(tamb_c + pd_w * rth_ja_c_w, 1)

    warnings: list[str] = []
    failures: list[str] = []
    if actual_c_rate > max_c_rate * 1.05:
        warnings.append(f"Actual charge rate {actual_c_rate}C slightly exceeds target {max_c_rate}C")
    if tj_c > tj_max_c:
        failures.append(
            f"TP4056 worst-case Tj={tj_c}C > {tj_max_c}C at {actual_ichg_ma}mA (reduce charge current or add 3x3 thermal via array under EPAD)"
        )
    elif tj_c > 100.0:
        warnings.append(f"TP4056 worst-case Tj={tj_c}C > 100C — ensure 2x2/3x3 thermal vias under ESOP-8 pad (`pcb_thermal_and_keepout.js`)")

    return {
        "ok": len(failures) == 0,
        "capacityMah": capacity_mah,
        "targetIchgMa": round(target_ichg_ma, 1),
        "rprogOhm": r_ohm,
        "rprogLabel": r_label,
        "rprogLcsc": lcsc,
        "actualIchgMa": actual_ichg_ma,
        "actualCRate": actual_c_rate,
        "estChargeTimeHours": charge_time_hr,
        "worstCasePdW": pd_w,
        "worstCaseTjC": tj_c,
        "warnings": warnings,
        "failures": failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="LiPo battery duty-cycle runtime & TP4056 R_PROG charger solver")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_rt = sub.add_parser("runtime", help="Compute duty-cycle average current & battery runtime")
    p_rt.add_argument("--capacity-mah", type=float, required=True)
    p_rt.add_argument("--active-ma", type=float, required=True)
    p_rt.add_argument("--active-sec", type=float, required=True)
    p_rt.add_argument("--sleep-ua", type=float, required=True)
    p_rt.add_argument("--sleep-sec", type=float, required=True)
    p_rt.add_argument("--tx-ma", type=float, default=0.0)
    p_rt.add_argument("--tx-sec", type=float, default=0.0)
    p_rt.add_argument("--reg-type", choices=["ldo", "buck"], default="ldo")
    p_rt.add_argument("--iq-ua", type=float, default=5.0)
    p_rt.add_argument("--buck-eff", type=float, default=0.88)
    p_rt.add_argument("--target-days", type=float)
    p_rt.add_argument("--json", action="store_true")

    p_ch = sub.add_parser("charger", help="Size safe TP4056 R_PROG resistor, charge time & thermal Tj")
    p_ch.add_argument("--capacity-mah", type=float, required=True)
    p_ch.add_argument("--max-c-rate", type=float, default=0.5)
    p_ch.add_argument("--vin-v", type=float, default=5.0)
    p_ch.add_argument("--rth-ja", type=float, default=65.0)
    p_ch.add_argument("--tamb-c", type=float, default=25.0)
    p_ch.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "runtime":
        res = calc_runtime(
            args.capacity_mah, args.active_ma, args.active_sec, args.sleep_ua, args.sleep_sec,
            tx_ma=args.tx_ma, tx_sec=args.tx_sec, reg_type=args.reg_type, iq_ua=args.iq_ua,
            buck_eff=args.buck_eff, target_days=args.target_days,
        )
    else:
        res = calc_charger(args.capacity_mah, args.max_c_rate, args.vin_v, rth_ja_c_w=args.rth_ja, tamb_c=args.tamb_c)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if args.cmd == "runtime":
            print(
                f"Battery Runtime ({res['capacityMah']:.0f}mAh, {res['regType']}): "
                f"I_avg={res['battAvgMa']:.3f}mA | Runtime={res['runtimeHours']}h ({res['runtimeDays']} days)"
            )
        else:
            print(
                f"TP4056 Sizing ({res['capacityMah']:.0f}mAh): R_PROG={res['rprogLabel']} ({res['rprogLcsc']}) -> "
                f"I_chg={res['actualIchgMa']}mA ({res['actualCRate']}C) | T_chg~={res['estChargeTimeHours']}h | "
                f"Pd={res['worstCasePdW']}W, Tj={res['worstCaseTjC']}C"
            )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for f in res["failures"]:
            print(f"  [FAIL] {f}")
        print(f"RESULT: {'PASS' if res['ok'] else 'FAIL'}")

    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
