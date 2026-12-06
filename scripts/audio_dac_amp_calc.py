#!/usr/bin/env python3
"""
audio_dac_amp_calc.py - Class-D/AB Audio Amplifier Power, Headroom & EMI LC Filter Solver (`eda_skill.py audio-calc`).

Deterministic audio stage sizing for MAX98357A / PAM8403 / TPA3116D2 / LM4871 boards:
  1. Computes clean unclipped RMS output power (BTL: Vdd^2 / (2 * R_spk), SE: Vdd^2 / (8 * R_spk)),
     peak speaker current, supply peak current draw & amplifier thermal dissipation.
  2. Flags speaker thermal overload (`P_rms > P_spk_max`), supply rail brownout (`I_sup_peak > I_rail_max`),
     and excessive amplifier Tj.
  3. Sizes 2nd-order Butterworth Class-D output EMI LC filter (`L`, `C`) at target cutoff (`--fc-khz`).

Usage:
  python scripts/audio_dac_amp_calc.py --vdd 5.0 --r-spk 4.0 --topology btl --amp-class D --spk-max-w 3.5 --rail-max-a 1.5
"""
from __future__ import annotations

import argparse
import json
import math


def solve_audio(args: argparse.Namespace) -> dict:
    # Unclipped sine wave RMS power (allowing ~0.2V output stage headroom)
    v_eff = max(0.2, args.vdd - 0.2)
    if args.topology == "btl":
        p_rms = (v_eff ** 2) / (2.0 * args.r_spk)
        i_spk_pk = v_eff / args.r_spk
    else:
        p_rms = (v_eff ** 2) / (8.0 * args.r_spk)
        i_spk_pk = (v_eff / 2.0) / args.r_spk

    eff = 0.88 if args.amp_class == "D" else 0.55
    p_in = p_rms / eff
    p_diss = p_in - p_rms
    i_sup_avg = p_in / max(0.1, args.vdd)
    i_sup_pk = i_spk_pk * (1.05 if args.topology == "btl" else 0.6)
    tj_c = args.tamb_c + p_diss * args.rth_ja

    # 2nd-order Butterworth LC filter for Class-D EMI suppression (per leg for BTL -> R_load = R_spk / 2)
    fc_hz = args.fc_khz * 1e3
    r_filt = args.r_spk / (2.0 if args.topology == "btl" else 1.0)
    l_uh = (r_filt * math.sqrt(2.0) / (2.0 * math.pi * fc_hz)) * 1e6
    c_uf = (1.0 / (math.sqrt(2.0) * 2.0 * math.pi * fc_hz * r_filt)) * 1e6

    issues: list[str] = []
    warnings: list[str] = []

    if args.spk_max_w is not None and p_rms > args.spk_max_w * 1.10:
        issues.append(
            f"Amplifier clean output ({p_rms:.2f}W into {args.r_spk} Ohm) exceeds speaker rating ({args.spk_max_w:.2f}W): limit gain or choose higher-wattage speaker"
        )
    if args.rail_max_a is not None and i_sup_pk > args.rail_max_a:
        issues.append(
            f"Peak audio rail current ({i_sup_pk:.2f}A) exceeds supply limit ({args.rail_max_a:.2f}A): will cause brownout/reset on bass transients; add >= 470uF bulk cap or stronger PSU"
        )
    if tj_c > 125.0:
        issues.append(f"Amplifier junction temperature Tj={tj_c:.1f}C > 125C (P_diss={p_diss:.2f}W): switch to Class-D or improve thermal pad")
    elif tj_c > 105.0:
        warnings.append(f"Elevated amplifier Tj={tj_c:.1f}C; add 3x3 thermal via array under exposed pad")

    return {
        "passed": len(issues) == 0,
        "results": {
            "p_rms_w": round(p_rms, 2),
            "i_spk_peak_a": round(i_spk_pk, 2),
            "i_supply_avg_a": round(i_sup_avg, 2),
            "i_supply_peak_a": round(i_sup_pk, 2),
            "p_diss_w": round(p_diss, 2),
            "tj_c": round(tj_c, 1),
            "emi_filter_l_uh": round(l_uh, 1),
            "emi_filter_c_uf": round(c_uf, 3),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Class-D/AB audio amplifier power, headroom & EMI LC filter solver")
    ap.add_argument("--vdd", type=float, required=True, help="Amplifier supply voltage (V)")
    ap.add_argument("--r-spk", type=float, default=4.0, help="Speaker nominal impedance (4 or 8 Ohm)")
    ap.add_argument("--topology", choices=("btl", "se"), default="btl", help="Bridge-Tied Load (btl) or Single-Ended (se)")
    ap.add_argument("--amp-class", choices=("D", "AB"), default="D", help="Amplifier class (D ~88%% eff, AB ~55%% eff)")
    ap.add_argument("--spk-max-w", type=float, default=None, help="Optional speaker continuous rated power (W)")
    ap.add_argument("--rail-max-a", type=float, default=None, help="Optional supply rail peak current limit (A)")
    ap.add_argument("--rth-ja", type=float, default=55.0, help="Amplifier R_th_JA (C/W, default: 55)")
    ap.add_argument("--tamb-c", type=float, default=25.0, help="Ambient temperature (C)")
    ap.add_argument("--fc-khz", type=float, default=40.0, help="Class-D output LC filter cutoff frequency (kHz, default: 40)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_audio(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[audio-calc] {verdict} | Class-{args.amp_class} {args.topology.upper()} {args.vdd}V/{args.r_spk}R | "
            f"P_rms={r['p_rms_w']}W | I_pk={r['i_supply_peak_a']}A | Tj={r['tj_c']}C | LC={r['emi_filter_l_uh']}uH/{r['emi_filter_c_uf']}uF"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
