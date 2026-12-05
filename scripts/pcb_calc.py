#!/usr/bin/env python3
"""
pcb_calc.py - Engineering calculator for IPC-2221 trace/via current sizing,
crystal load capacitance, Buck/LDO feedback dividers, and LED current-limit resistors.

Subcommands:
  trace     IPC-2221 trace width (mil/mm) and recommended stitching via count
  crystal   Ideal & nearest E12 C1/C2 load capacitors for a crystal
  divider   Best E24 1% (R_top, R_bot) pair for V_out = V_ref * (1 + R_top / R_bot)
  led       Standard E24 LED resistor, actual current, power dissipation & SMD package

Usage:
  python pcb_calc.py trace --amps 1.5 --oz 1.0 --rise-c 10 --layer external
  python pcb_calc.py crystal --cl-pf 20 --stray-pf 4
  python pcb_calc.py divider --vref 0.6 --vout 3.3
  python pcb_calc.py led --vsup 5.0 --vf 2.0 --ma 10
"""
from __future__ import annotations

import argparse
import json
import math
import sys

E12 = [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2]
E24 = [
    1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
    3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1,
]


def _e_series(base: list[float], min_exp: int, max_exp: int) -> list[float]:
    vals = []
    for exp in range(min_exp, max_exp + 1):
        scale = 10.0 ** exp
        for b in base:
            vals.append(round(b * scale, 6))
    return vals


def _nearest(vals: list[float], target: float) -> float:
    return min(vals, key=lambda v: abs(v - target))


def cmd_trace(args: argparse.Namespace) -> int:
    k = 0.048 if args.layer == "external" else 0.024
    area_mil2 = (args.amps / (k * (args.rise_c ** 0.44))) ** (1.0 / 0.725)
    thickness_mil = 1.378 * args.oz
    width_mil = area_mil2 / thickness_mil
    width_mm = width_mil * 0.0254
    # Conservative 0.8A per standard 0.3mm (12mil) via with 1oz barrel plating
    rec_vias = max(1, math.ceil(args.amps / 0.8))
    rec_width_mil = max(6.0, math.ceil(width_mil * 2.0) / 2.0)
    res = {
        "ok": True,
        "amps": args.amps,
        "copperOz": args.oz,
        "tempRiseC": args.rise_c,
        "layer": args.layer,
        "minWidth_mil": round(width_mil, 2),
        "minWidth_mm": round(width_mm, 3),
        "recommendedWidth_mil": rec_width_mil,
        "recommendedWidth_mm": round(rec_width_mil * 0.0254, 3),
        "recommended12milVias": rec_vias,
    }
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"IPC-2221 ({args.layer}, {args.oz}oz, dT={args.rise_c}C, I={args.amps}A): "
            f"min={res['minWidth_mil']}mil ({res['minWidth_mm']}mm) -> recommend {res['recommendedWidth_mil']}mil "
            f"({res['recommendedWidth_mm']}mm), >= {rec_vias} x 12/24mil via(s)"
        )
    return 0


def cmd_crystal(args: argparse.Namespace) -> int:
    ideal = max(0.0, 2.0 * (args.cl_pf - args.stray_pf))
    std_caps = _e_series(E12, 0, 2)  # 1pF .. 820pF
    chosen = _nearest(std_caps, ideal)
    cl_eff = (chosen * chosen) / (chosen + chosen) + args.stray_pf if chosen > 0 else args.stray_pf
    res = {
        "ok": True,
        "ratedCl_pf": args.cl_pf,
        "stray_pf": args.stray_pf,
        "idealC1C2_pf": round(ideal, 2),
        "recommendedE12_pf": chosen,
        "effectiveCl_pf": round(cl_eff, 2),
        "error_pf": round(cl_eff - args.cl_pf, 2),
    }
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"Crystal CL={args.cl_pf}pF (Cstray={args.stray_pf}pF): ideal C1=C2={res['idealC1C2_pf']}pF -> "
            f"use E12 {chosen:g}pF (CL_eff={res['effectiveCl_pf']}pF, err={res['error_pf']:+.2f}pF)"
        )
    return 0


def cmd_divider(args: argparse.Namespace) -> int:
    if args.vout <= args.vref:
        print("[FAIL] --vout must be > --vref")
        return 1
    r_pool = _e_series(E24, 3, 5)  # 1k .. 910k
    best = None
    for r_bot in r_pool:
        if not (args.min_rbot <= r_bot <= args.max_rbot):
            continue
        target_rtop = r_bot * (args.vout / args.vref - 1.0)
        r_top = _nearest(r_pool, target_rtop)
        v_act = args.vref * (1.0 + r_top / r_bot)
        err_pct = abs(v_act - args.vout) / args.vout * 100.0
        iq_ua = (args.vout / (r_top + r_bot)) * 1e6
        cand = (err_pct, abs(iq_ua - 100.0), r_top, r_bot, v_act, iq_ua)
        if best is None or cand < best:
            best = cand
    assert best is not None
    err_pct, _, r_top, r_bot, v_act, iq_ua = best
    res = {
        "ok": err_pct <= 2.0,
        "vref_v": args.vref,
        "targetVout_v": args.vout,
        "rTop_ohm": r_top,
        "rBot_ohm": r_bot,
        "actualVout_v": round(v_act, 4),
        "errorPct": round(err_pct, 3),
        "quiescent_uA": round(iq_ua, 1),
    }
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"Feedback Divider (Vref={args.vref}V -> target {args.vout}V): "
            f"Rtop={r_top/1000:g}k, Rbot={r_bot/1000:g}k -> Vout={res['actualVout_v']}V "
            f"(err={res['errorPct']}%, Iq={res['quiescent_uA']}uA)"
        )
    return 0 if res["ok"] else 1


def cmd_led(args: argparse.Namespace) -> int:
    if args.vsup <= args.vf:
        print("[FAIL] --vsup must be > --vf")
        return 1
    r_ideal = (args.vsup - args.vf) / (args.ma / 1000.0)
    r_pool = _e_series(E24, 1, 5)  # 10 ohm .. 910k
    r_std = _nearest(r_pool, r_ideal)
    i_act_ma = ((args.vsup - args.vf) / r_std) * 1000.0
    p_mw = ((args.vsup - args.vf) ** 2 / r_std) * 1000.0
    if p_mw <= 45.0:
        pkg = "0402"
    elif p_mw <= 75.0:
        pkg = "0603"
    elif p_mw <= 100.0:
        pkg = "0805"
    else:
        pkg = "1206"
    res = {
        "ok": True,
        "vsup_v": args.vsup,
        "vf_v": args.vf,
        "target_mA": args.ma,
        "ideal_ohm": round(r_ideal, 1),
        "recommendedE24_ohm": r_std,
        "actual_mA": round(i_act_ma, 2),
        "power_mW": round(p_mw, 2),
        "minSafePackage": pkg,
    }
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"LED Resistor ({args.vsup}V, Vf={args.vf}V, {args.ma}mA): ideal={res['ideal_ohm']}R -> "
            f"use E24 {r_std:g}R (I={res['actual_mA']}mA, P={res['power_mW']}mW, min pkg {pkg})"
        )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="IPC-2221 and passive component sizing calculator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_tr = sub.add_parser("trace", help="IPC-2221 trace width and via count")
    p_tr.add_argument("--amps", type=float, required=True)
    p_tr.add_argument("--oz", type=float, default=1.0)
    p_tr.add_argument("--rise-c", type=float, default=10.0)
    p_tr.add_argument("--layer", choices=["external", "internal"], default="external")
    p_tr.add_argument("--json", action="store_true")
    p_tr.set_defaults(func=cmd_trace)

    p_cr = sub.add_parser("crystal", help="Crystal load capacitor sizing")
    p_cr.add_argument("--cl-pf", type=float, required=True)
    p_cr.add_argument("--stray-pf", type=float, default=4.0)
    p_cr.add_argument("--json", action="store_true")
    p_cr.set_defaults(func=cmd_crystal)

    p_dv = sub.add_parser("divider", help="Buck/LDO feedback resistor divider")
    p_dv.add_argument("--vref", type=float, required=True)
    p_dv.add_argument("--vout", type=float, required=True)
    p_dv.add_argument("--min-rbot", type=float, default=4700.0)
    p_dv.add_argument("--max-rbot", type=float, default=100000.0)
    p_dv.add_argument("--json", action="store_true")
    p_dv.set_defaults(func=cmd_divider)

    p_ld = sub.add_parser("led", help="LED current-limiting resistor & package wattage")
    p_ld.add_argument("--vsup", type=float, required=True)
    p_ld.add_argument("--vf", type=float, required=True)
    p_ld.add_argument("--ma", type=float, required=True)
    p_ld.add_argument("--json", action="store_true")
    p_ld.set_defaults(func=cmd_led)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
