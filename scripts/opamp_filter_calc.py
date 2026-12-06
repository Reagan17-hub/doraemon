#!/usr/bin/env python3
"""
opamp_filter_calc.py - Op-Amp Gain/GBWP & Zener Over-Voltage Clamp Calculator (`eda_skill.py opamp`).

Everyday analog conditioning & input-protection calculator snapping directly to E24 resistors:
  1. `non-inv`    : Non-inverting op-amp (`Av = 1 + Rf/Rg`), exact E24 pair, gain error %, and
                    minimum required Op-Amp Gain-Bandwidth Product (`GBWP >= 10 * Av * f_bw`).
  2. `inv`        : Inverting op-amp (`Av = -Rf/Rin`), E24 pair, input impedance & required GBWP.
  3. `zener-clamp`: Series resistor + Zener diode input clamp (`--vin-max 24 --vclamp 5.1 --iload-ma 10`)
                    sizing E24 `R_s`, resistor power & package (`0603`/`0805`/`1206`), and worst-case
                    no-load Zener dissipation `P_z` (SOD-123 0.5W vs SMA 1W).

Usage:
  python scripts/opamp_filter_calc.py non-inv --gain 5.0 --rg-k 10 --bw-khz 20
  python scripts/opamp_filter_calc.py inv --gain 4.7 --rin-k 10 --bw-khz 10
  python scripts/opamp_filter_calc.py zener-clamp --vin-max 24 --vclamp 5.1 --iload-ma 10
"""
from __future__ import annotations

import argparse
import json
import math
import sys

E24_BASE = [
    1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
    3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1,
]


def _nearest_e24(val: float) -> float:
    if val <= 0:
        return 0.0
    exp = math.floor(math.log10(val))
    cands = []
    for e in (exp - 1, exp, exp + 1):
        for b in E24_BASE:
            cands.append(b * (10.0 ** e))
    return min(cands, key=lambda c: abs(c - val))


def _res_pkg(watts: float) -> str:
    # 50% derating rule
    req = watts * 2.0
    if req <= 0.0625:
        return "0402 (1/16W)"
    if req <= 0.10:
        return "0603 (1/10W)"
    if req <= 0.125:
        return "0805 (1/8W)"
    if req <= 0.25:
        return "1206 (1/4W)"
    if req <= 0.50:
        return "2010 (1/2W)"
    return "2512 (1W) or THT Power Resistor"


def calc_non_inv(gain: float, rg_k: float = 10.0, bw_khz: float = 20.0) -> dict:
    if gain < 1.0 or rg_k <= 0 or bw_khz <= 0:
        return {"ok": False, "error": "Non-inverting gain must be >= 1.0, Rg > 0, and bandwidth > 0."}
    rf_ideal_k = rg_k * (gain - 1.0)
    rf_e24_k = _nearest_e24(rf_ideal_k) if rf_ideal_k > 0 else 0.0
    actual_gain = 1.0 + (rf_e24_k / rg_k)
    err_pct = (actual_gain - gain) / gain * 100.0
    min_gbwp_mhz = (actual_gain * bw_khz * 10.0) / 1000.0
    return {
        "ok": True,
        "mode": "non-inv",
        "targetGain": gain,
        "rgKOhm": rg_k,
        "rfIdealKOhm": round(rf_ideal_k, 3),
        "rfE24KOhm": round(rf_e24_k, 3),
        "actualGain": round(actual_gain, 4),
        "gainErrorPct": round(err_pct, 2),
        "bandwidthKhz": bw_khz,
        "minGbwpMhz": round(min_gbwp_mhz, 3),
        "opampHint": "LMV358 (1MHz) sufficient" if min_gbwp_mhz <= 1.0 else ("TLV9062 (10MHz) recommended" if min_gbwp_mhz <= 10.0 else "Use high-speed op-amp (>= 20MHz GBWP)"),
    }


def calc_inv(gain: float, rin_k: float = 10.0, bw_khz: float = 10.0) -> dict:
    g = abs(gain)
    if g <= 0 or rin_k <= 0 or bw_khz <= 0:
        return {"ok": False, "error": "Inverting |gain|, Rin, and bandwidth must be > 0."}
    rf_ideal_k = rin_k * g
    rf_e24_k = _nearest_e24(rf_ideal_k)
    actual_gain = rf_e24_k / rin_k
    err_pct = (actual_gain - g) / g * 100.0
    noise_gain = 1.0 + actual_gain
    min_gbwp_mhz = (noise_gain * bw_khz * 10.0) / 1000.0
    return {
        "ok": True,
        "mode": "inv",
        "targetGain": -g,
        "rinKOhm": rin_k,
        "rfIdealKOhm": round(rf_ideal_k, 3),
        "rfE24KOhm": round(rf_e24_k, 3),
        "actualGain": round(-actual_gain, 4),
        "gainErrorPct": round(err_pct, 2),
        "inputImpedanceKOhm": rin_k,
        "minGbwpMhz": round(min_gbwp_mhz, 3),
    }


def calc_zener_clamp(vin_max: float, vclamp: float, iload_ma: float = 10.0, iz_min_ma: float = 5.0) -> dict:
    if vin_max <= vclamp or vclamp <= 0 or iload_ma < 0:
        return {"ok": False, "error": f"Requires Vin_max ({vin_max}V) > Vclamp ({vclamp}V) > 0."}
    i_tot_a = (iload_ma + iz_min_ma) / 1000.0
    rs_max = (vin_max - vclamp) / i_tot_a
    # Pick E24 <= rs_max to guarantee minimum Zener bias current
    rs_e24 = _nearest_e24(rs_max * 0.90)
    i_rs_a = (vin_max - vclamp) / rs_e24
    p_rs_w = (vin_max - vclamp) * i_rs_a
    p_zener_max_w = vclamp * i_rs_a  # worst case: load disconnected!
    z_pkg = "SOD-323 (0.3W)" if p_zener_max_w <= 0.15 else ("SOD-123 (0.5W)" if p_zener_max_w <= 0.28 else ("SMA/DO-214AC (1W)" if p_zener_max_w <= 0.55 else "SMB (2-3W) or TVS/Buck"))
    warnings = []
    if p_rs_w > 0.5 or p_zener_max_w > 0.5:
        warnings.append("High shunt dissipation (>0.5W) — consider an LDO/Buck or TVS + series current-limit instead of a continuous Zener clamp.")
    return {
        "ok": True,
        "mode": "zener-clamp",
        "vinMaxV": vin_max,
        "vclampV": vclamp,
        "rsMaxOhm": round(rs_max, 1),
        "rsE24Ohm": round(rs_e24, 1),
        "seriesCurrentMa": round(i_rs_a * 1000.0, 2),
        "resistorPowerW": round(p_rs_w, 3),
        "resistorPackage": _res_pkg(p_rs_w),
        "zenerWorstCasePowerW": round(p_zener_max_w, 3),
        "zenerPackage": z_pkg,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Op-Amp E24 gain/GBWP & Zener over-voltage clamp solver.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pn = sub.add_parser("non-inv", help="Non-inverting op-amp gain & GBWP")
    pn.add_argument("--gain", type=float, required=True)
    pn.add_argument("--rg-k", type=float, default=10.0)
    pn.add_argument("--bw-khz", type=float, default=20.0)
    pn.add_argument("--json", action="store_true")

    pi = sub.add_parser("inv", help="Inverting op-amp gain & GBWP")
    pi.add_argument("--gain", type=float, required=True)
    pi.add_argument("--rin-k", type=float, default=10.0)
    pi.add_argument("--bw-khz", type=float, default=10.0)
    pi.add_argument("--json", action="store_true")

    pz = sub.add_parser("zener-clamp", help="Series resistor + Zener clamp sizing")
    pz.add_argument("--vin-max", type=float, required=True)
    pz.add_argument("--vclamp", type=float, required=True)
    pz.add_argument("--iload-ma", type=float, default=10.0)
    pz.add_argument("--iz-min-ma", type=float, default=5.0)
    pz.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "non-inv":
        res = calc_non_inv(args.gain, args.rg_k, args.bw_khz)
    elif args.cmd == "inv":
        res = calc_inv(args.gain, args.rin_k, args.bw_khz)
    else:
        res = calc_zener_clamp(args.vin_max, args.vclamp, args.iload_ma, args.iz_min_ma)

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        if not res.get("ok"):
            print(f"[OPAMP] FAIL: {res.get('error')}", file=sys.stderr)
            return 1
        if args.cmd == "non-inv":
            print(f"[OPAMP-NONINV] Av={res['actualGain']} (err {res['gainErrorPct']:+.2f}%) | Rg={res['rgKOhm']}k, Rf={res['rfE24KOhm']}k (E24) | Min GBWP>={res['minGbwpMhz']}MHz ({res['opampHint']})")
        elif args.cmd == "inv":
            print(f"[OPAMP-INV] Av={res['actualGain']} (err {res['gainErrorPct']:+.2f}%) | Rin={res['rinKOhm']}k, Rf={res['rfE24KOhm']}k (E24) | Min GBWP>={res['minGbwpMhz']}MHz")
        else:
            print(f"[ZENER-CLAMP] {res['vinMaxV']}V->{res['vclampV']}V | Rs={res['rsE24Ohm']} Ohm ({res['resistorPowerW']}W, {res['resistorPackage']}) | Zener Pmax={res['zenerWorstCasePowerW']}W ({res['zenerPackage']})")
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
