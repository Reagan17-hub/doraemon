#!/usr/bin/env python3
"""
buck_inductor_sat_audit.py - Power Inductor Hot Saturation, Ripple Ratio & DCR Loss Auditor (`eda_skill.py ind-sat`).

Prevents Buck/Boost converter core-saturation blowups:
  1. Computes duty cycle, inductor ripple current dI_L, peak current I_peak, and RMS current I_rms.
  2. Applies elevated-ambient ferrite saturation derating (I_sat drops at high T_amb) and checks >= 15% margin.
  3. Checks RMS thermal rating margin (>= 10%) and hot copper DCR dissipation (P_dcr).

Usage:
  python scripts/buck_inductor_sat_audit.py --vin 12 --vout 3.3 --iout-a 2.0 --fsw-khz 500 --l-uh 4.7 --isat-a 4.5 --irms-a 3.5 --dcr-mohm 35
"""
from __future__ import annotations

import argparse
import json
import math


def audit_inductor(args: argparse.Namespace) -> dict:
    fsw_hz = max(1.0, args.fsw_khz * 1000.0)
    l_h = max(1e-9, args.l_uh * 1e-6)
    issues: list[str] = []
    warnings: list[str] = []

    if args.mode == "buck":
        if args.vin <= args.vout:
            issues.append(f"Buck mode requires Vin ({args.vin}V) > Vout ({args.vout}V)")
            duty = 0.99
        else:
            duty = args.vout / args.vin
        i_avg = args.iout_a
        di_l = (args.vout * (1.0 - duty)) / (fsw_hz * l_h)
    else:
        if args.vout <= args.vin:
            issues.append(f"Boost mode requires Vout ({args.vout}V) > Vin ({args.vin}V)")
            duty = 0.01
        else:
            duty = 1.0 - (args.vin / args.vout)
        i_avg = args.iout_a / max(0.05, (1.0 - duty) * args.eff)
        di_l = (args.vin * duty) / (fsw_hz * l_h)

    i_peak = i_avg + 0.5 * di_l
    i_rms = math.sqrt(i_avg * i_avg + (di_l * di_l) / 12.0)
    ripple_pct = (di_l / max(1e-4, i_avg)) * 100.0

    # Ferrite saturation derating above 25C (~0.25%/C conservative, floor 0.70)
    dt_amb = max(0.0, args.tamb_c - 25.0)
    sat_factor = max(0.70, 1.0 - 0.0025 * dt_amb)
    isat_hot = args.isat_a * sat_factor
    sat_margin_pct = ((isat_hot - i_peak) / max(1e-4, isat_hot)) * 100.0

    # Hot copper DCR (0.393%/C tempco assuming +25C self-heating above T_amb)
    dcr_hot_ohm = (args.dcr_mohm * 1e-3) * (1.0 + 0.00393 * (dt_amb + 25.0))
    p_dcr_w = i_rms * i_rms * dcr_hot_ohm

    if i_peak > isat_hot * 0.85:
        issues.append(
            f"Inductor peak current I_peak ({i_peak:.2f}A) exceeds 85% of hot I_sat ({isat_hot:.2f}A @ {args.tamb_c:.0f}C): "
            f"core saturation risk -- pick I_sat >= {i_peak / (0.85 * sat_factor):.2f}A"
        )
    if i_rms > args.irms_a * 0.90:
        issues.append(
            f"Inductor I_rms ({i_rms:.2f}A) exceeds 90% of rated I_rms ({args.irms_a:.2f}A): excessive winding temperature rise"
        )

    if ripple_pct > 55.0:
        warnings.append(f"High inductor ripple ratio ({ripple_pct:.1f}% > 55%): increases core loss & output MLCC ripple; increase L")
    elif ripple_pct < 15.0:
        warnings.append(f"Low inductor ripple ratio ({ripple_pct:.1f}% < 15%): inductor may be oversized / higher DCR than needed")

    return {
        "passed": len(issues) == 0,
        "results": {
            "mode": args.mode,
            "duty_pct": round(duty * 100.0, 1),
            "i_avg_a": round(i_avg, 3),
            "di_l_a": round(di_l, 3),
            "ripple_pct": round(ripple_pct, 1),
            "i_peak_a": round(i_peak, 3),
            "i_rms_a": round(i_rms, 3),
            "isat_hot_a": round(isat_hot, 3),
            "sat_margin_pct": round(sat_margin_pct, 1),
            "p_dcr_w": round(p_dcr_w, 4),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Buck/Boost power inductor hot saturation, ripple & DCR loss auditor")
    ap.add_argument("--mode", choices=("buck", "boost"), default="buck", help="Converter topology (default: buck)")
    ap.add_argument("--vin", type=float, required=True, help="Input voltage (V)")
    ap.add_argument("--vout", type=float, required=True, help="Output voltage (V)")
    ap.add_argument("--iout-a", type=float, required=True, help="Maximum DC output load current (A)")
    ap.add_argument("--fsw-khz", type=float, default=500.0, help="Switching frequency in kHz (default: 500)")
    ap.add_argument("--l-uh", type=float, required=True, help="Inductance in uH")
    ap.add_argument("--isat-a", type=float, required=True, help="Datasheet 25C saturation current I_sat (A)")
    ap.add_argument("--irms-a", type=float, required=True, help="Datasheet thermal RMS current rating I_rms (A)")
    ap.add_argument("--dcr-mohm", type=float, default=40.0, help="Inductor DC resistance in mOhm (default: 40)")
    ap.add_argument("--tamb-c", type=float, default=55.0, help="Ambient temperature inside enclosure in C (default: 55)")
    ap.add_argument("--eff", type=float, default=0.90, help="Estimated converter efficiency for boost input current (default: 0.90)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_inductor(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[ind-sat] {verdict} ({r['mode']}) | D={r['duty_pct']}% | I_peak={r['i_peak_a']}A vs I_sat_hot={r['isat_hot_a']}A "
            f"(margin {r['sat_margin_pct']}%) | ripple={r['ripple_pct']}% | P_dcr={r['p_dcr_w']}W"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
