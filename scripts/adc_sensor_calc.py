#!/usr/bin/env python3
"""
adc_sensor_calc.py - ADC S&H Acquisition Settling (< 0.5 LSB) & NTC Thermistor Divider Solver (`eda_skill.py adc-calc`).

Two subcommands preventing the most common embedded analog measurement bugs:
  1. `acq`: Audits SAR ADC sample-and-hold RC settling (`t_req = (N + 1) * ln(2) * (R_src + R_adc) * C_adc`)
     against configured sampling time (`--tsamp-ns`), catching high-Z battery divider droop!
  2. `ntc`: Computes NTC thermistor Beta-equation resistance, divider voltage, ADC counts & resolution
     (`counts/C`) across `[tmin_c, tmax_c]`, flagging saturated/low-sensitivity endpoints.

Usage:
  python scripts/adc_sensor_calc.py acq --bits 12 --vref 3.3 --rsource-ohm 10000 --cadc-pf 5 --tsamp-ns 800
  python scripts/adc_sensor_calc.py ntc --r25-ohm 10000 --beta 3950 --rpull-ohm 10000 --bits 12 --tmin-c 0 --tmax-c 85
"""
from __future__ import annotations

import argparse
import json
import math


def solve_acq(args: argparse.Namespace) -> dict:
    lsb_mv = (args.vref / (2 ** args.bits)) * 1000.0
    r_total = args.rsource_ohm + args.radc_ohm
    tau_ns = r_total * (args.cadc_pf * 1e-12) * 1e9
    # Number of time constants needed to settle within 0.5 LSB: (N + 1) * ln(2)
    t_req_ns = (args.bits + 1) * math.log(2.0) * tau_ns
    settling_err_lsb = (2 ** args.bits) * math.exp(-args.tsamp_ns / max(1e-6, tau_ns))
    rec_cext_nf = round((args.cadc_pf * (2 ** (args.bits + 1))) / 1000.0, 1)

    issues: list[str] = []
    warnings: list[str] = []

    if args.tsamp_ns < t_req_ns:
        issues.append(
            f"ADC sampling time ({args.tsamp_ns:.1f} ns) < 0.5-LSB settling requirement ({t_req_ns:.1f} ns; err={settling_err_lsb:.2f} LSB): "
            f"increase t_samp, lower R_source, or add charge-bucket C_ext >= {rec_cext_nf} nF"
        )
    elif args.tsamp_ns < t_req_ns * 1.25:
        warnings.append(f"Tight ADC settling margin ({args.tsamp_ns:.1f} ns vs {t_req_ns:.1f} ns req); consider 1.5x safety factor")

    return {
        "mode": "acq",
        "passed": len(issues) == 0,
        "results": {
            "lsb_mv": round(lsb_mv, 4),
            "tau_ns": round(tau_ns, 2),
            "t_req_05lsb_ns": round(t_req_ns, 1),
            "settling_err_lsb": round(settling_err_lsb, 3),
            "charge_bucket_cext_nf": rec_cext_nf,
        },
        "issues": issues,
        "warnings": warnings,
    }


def _ntc_r(r25: float, beta: float, t_c: float) -> float:
    return r25 * math.exp(beta * ((1.0 / (t_c + 273.15)) - (1.0 / 298.15)))


def solve_ntc(args: argparse.Namespace) -> dict:
    full_scale = (2 ** args.bits) - 1
    temps = [args.tmin_c, 25.0, args.tmax_c]
    points = []
    min_sens = float("inf")

    for t in temps:
        r_ntc = _ntc_r(args.r25_ohm, args.beta, t)
        r_plus = _ntc_r(args.r25_ohm, args.beta, t + 1.0)
        frac = r_ntc / (args.rpull_ohm + r_ntc)
        frac_p = r_plus / (args.rpull_ohm + r_plus)
        cnt = frac * full_scale
        sens = abs((frac - frac_p) * full_scale)
        min_sens = min(min_sens, sens)
        points.append({
            "temp_c": t,
            "r_ntc_ohm": round(r_ntc, 1),
            "v_adc_v": round(frac * args.vref, 3),
            "adc_counts": round(cnt, 1),
            "counts_per_c": round(sens, 2),
        })

    issues: list[str] = []
    warnings: list[str] = []
    if min_sens < 2.0:
        issues.append(
            f"NTC divider sensitivity drops to {min_sens:.2f} counts/C (< 2.0 counts/C): adjust R_pull closer to mid-range NTC resistance"
        )
    elif min_sens < 5.0:
        warnings.append(f"Low NTC sensitivity at extreme temp ({min_sens:.2f} counts/C); consider oversampling")

    return {
        "mode": "ntc",
        "passed": len(issues) == 0,
        "points": points,
        "min_counts_per_c": round(min_sens, 2),
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="ADC S&H acquisition settling & NTC thermistor divider solver")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_acq = sub.add_parser("acq", help="Audit SAR ADC sample-and-hold RC settling (< 0.5 LSB)")
    p_acq.add_argument("--bits", type=int, default=12, help="ADC resolution in bits (default: 12)")
    p_acq.add_argument("--vref", type=float, default=3.3, help="ADC reference voltage (V)")
    p_acq.add_argument("--rsource-ohm", type=float, required=True, help="Thevenin source resistance in Ohms (e.g. R1||R2)")
    p_acq.add_argument("--radc-ohm", type=float, default=1500.0, help="Internal ADC mux switch resistance (default: 1500 Ohm)")
    p_acq.add_argument("--cadc-pf", type=float, default=5.0, help="Internal ADC sample-and-hold capacitance (default: 5 pF)")
    p_acq.add_argument("--tsamp-ns", type=float, required=True, help="Configured ADC sampling window in ns")
    p_acq.add_argument("--json", action="store_true")

    p_ntc = sub.add_parser("ntc", help="Evaluate NTC thermistor divider voltage & counts/C sensitivity")
    p_ntc.add_argument("--r25-ohm", type=float, default=10000.0, help="NTC resistance at 25C (default: 10k)")
    p_ntc.add_argument("--beta", type=float, default=3950.0, help="NTC Beta value in Kelvin (default: 3950)")
    p_ntc.add_argument("--rpull-ohm", type=float, default=10000.0, help="Series pull-up resistor to Vref (default: 10k)")
    p_ntc.add_argument("--vref", type=float, default=3.3, help="ADC reference voltage (V)")
    p_ntc.add_argument("--bits", type=int, default=12, help="ADC resolution in bits (default: 12)")
    p_ntc.add_argument("--tmin-c", type=float, default=0.0, help="Min operating temperature (C)")
    p_ntc.add_argument("--tmax-c", type=float, default=85.0, help="Max operating temperature (C)")
    p_ntc.add_argument("--json", action="store_true")

    args = ap.parse_args()
    res = solve_acq(args) if args.cmd == "acq" else solve_ntc(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        if args.cmd == "acq":
            r = res["results"]
            print(
                f"[adc-calc:acq] {verdict} | {args.bits}-bit LSB={r['lsb_mv']}mV | "
                f"t_samp={args.tsamp_ns:.0f}ns vs t_req(0.5LSB)={r['t_req_05lsb_ns']}ns (err={r['settling_err_lsb']} LSB)"
            )
        else:
            p_str = ", ".join(f"{p['temp_c']:.0f}C:{p['v_adc_v']}V({p['counts_per_c']}cnt/C)" for p in res["points"])
            print(f"[adc-calc:ntc] {verdict} | min_sens={res['min_counts_per_c']} cnt/C | {p_str}")
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
