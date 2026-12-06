#!/usr/bin/env python3
"""
dcdc_calc.py - Switching Buck & Boost DC-DC Power-Stage Magnetics & Capacitor Solver (`eda_skill.py dcdc`).

Computes practical, factory-ready power stage components for non-isolated DC-DC converters:
  1. `buck` : Duty cycle D, L_min -> standard power inductor (E6 series), delta I_L, I_peak,
              I_sat (>= 1.3x I_peak), I_rms, input capacitor I_cin_rms, output C_out_min with
              MLCC DC-bias derating guidance, and Schottky/MOSFET ratings.
  2. `boost`: Duty cycle D = 1 - (V_in_min * eff)/V_out, high-duty instability guard (D > 0.85),
              I_in_avg, L_min -> standard inductor, I_peak, I_sat, output ripple cap C_out_min,
              and Schottky reverse-voltage/current sizing.

Usage:
  python scripts/dcdc_calc.py buck --vin-max 12 --vout 3.3 --iout-a 1.5 --fsw-khz 500
  python scripts/dcdc_calc.py boost --vin-min 3.3 --vout 12.0 --iout-a 0.5 --fsw-khz 500
"""
from __future__ import annotations

import argparse
import json
import math
import sys

STD_INDUCTORS_UH = [
    1.0, 1.5, 2.2, 3.3, 4.7, 6.8, 10.0, 15.0, 22.0, 33.0, 47.0, 68.0, 100.0, 150.0, 220.0
]


def _pick_std_inductor_uh(l_min_uh: float) -> float:
    for val in STD_INDUCTORS_UH:
        if val >= l_min_uh:
            return val
    return STD_INDUCTORS_UH[-1]


def _suggest_mlcc_uf(c_min_uf: float, vout: float) -> str:
    # Account for ~45% MLCC DC bias capacitance loss on 0805/0603 X5R ceramics
    eff_req = c_min_uf / 0.55
    vrate = "10V" if vout <= 4.0 else ("16V" if vout <= 7.0 else ("25V" if vout <= 14.0 else "50V"))
    if eff_req <= 10.0:
        return f"1x 10uF {vrate} X5R 0603/0805 + 100nF HF bypass"
    if eff_req <= 22.0:
        return f"1x 22uF {vrate} X5R 0805 + 100nF HF bypass"
    if eff_req <= 44.0:
        return f"2x 22uF {vrate} X5R 0805 in parallel + 100nF HF bypass"
    n_caps = max(2, int(math.ceil(eff_req / 22.0)))
    if n_caps <= 4:
        return f"{n_caps}x 22uF {vrate} X5R 0805 in parallel + 100nF HF bypass"
    return f"1x {int(math.ceil(eff_req / 10.0) * 10)}uF Low-ESR Polymer/Electrolytic ({vrate}) + 22uF MLCC + 100nF"


def calc_buck(
    vin_max: float,
    vout: float,
    iout_a: float,
    fsw_khz: float = 500.0,
    ripple_ratio: float = 0.30,
    vripple_mv: float = 30.0,
    eff: float = 0.90,
) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if vin_max <= vout:
        errors.append(f"Buck converter requires Vin_max ({vin_max}V) > Vout ({vout}V).")
    if iout_a <= 0 or fsw_khz <= 0:
        errors.append("Output current and switching frequency must be > 0.")
    if errors:
        return {"ok": False, "topology": "buck", "errors": errors, "warnings": warnings}

    fsw_hz = fsw_khz * 1000.0
    duty = vout / (vin_max * eff)
    duty_ideal = vout / vin_max
    if duty_ideal < 0.05:
        warnings.append(f"Very low duty cycle ({duty_ideal*100:.1f}%) — verify IC minimum on-time (t_on_min) to avoid pulse-skipping.")

    di_target = iout_a * ripple_ratio
    l_min_h = (vout * (1.0 - duty_ideal)) / (fsw_hz * di_target)
    l_min_uh = l_min_h * 1e6
    l_std_uh = _pick_std_inductor_uh(l_min_uh)
    l_std_h = l_std_uh * 1e-6

    di_actual = (vout * (1.0 - duty_ideal)) / (fsw_hz * l_std_h)
    i_peak = iout_a + di_actual / 2.0
    i_sat_min = i_peak * 1.30
    i_rms = math.sqrt(iout_a ** 2 + (di_actual ** 2) / 12.0)

    # Input cap RMS current: I_cin_rms = I_out * sqrt(D * (1 - D))
    i_cin_rms = iout_a * math.sqrt(max(0.0, duty_ideal * (1.0 - duty_ideal)))

    # Output capacitance for target voltage ripple (neglecting ESR, conservative ceramic assumption)
    vrip_v = vripple_mv / 1000.0
    c_out_min_f = di_actual / (8.0 * fsw_hz * vrip_v)
    c_out_min_uf = c_out_min_f * 1e6

    # Catch diode / SW node rating
    v_switch_min = vin_max * 1.35
    p_loss_w = (vout * iout_a) * (1.0 / eff - 1.0)

    if i_sat_min > 5.0:
        warnings.append(f"High inductor saturation current ({i_sat_min:.2f}A) — use shielded power inductor (e.g. SWPA6045S / IHLP).")

    return {
        "ok": True,
        "topology": "buck",
        "inputs": {"vinMaxV": vin_max, "voutV": vout, "ioutA": iout_a, "fswKhz": fsw_khz, "rippleRatio": ripple_ratio, "vrippleMv": vripple_mv, "efficiency": eff},
        "dutyCycle": round(duty_ideal, 3),
        "inductor": {
            "lMinUh": round(l_min_uh, 2),
            "stdValueUh": l_std_uh,
            "deltaIL_A": round(di_actual, 3),
            "iPeakA": round(i_peak, 3),
            "iSatMinA": round(i_sat_min, 2),
            "iRmsA": round(i_rms, 3),
            "recommendedSeries": f"Shielded SMD {l_std_uh:g}uH, Isat >= {i_sat_min:.1f}A, Irms >= {i_rms*1.2:.1f}A (e.g. Sunlord SWPA4020S/6045S)",
        },
        "capacitors": {
            "cInRmsA": round(i_cin_rms, 3),
            "cInRecommended": _suggest_mlcc_uf(max(10.0, i_cin_rms * 10.0), vin_max),
            "cOutMinUf": round(c_out_min_uf, 2),
            "cOutRecommended": _suggest_mlcc_uf(c_out_min_uf, vout),
        },
        "powerSwitch": {
            "minVoltageRatingV": round(v_switch_min, 1),
            "estimatedLossW": round(p_loss_w, 3),
            "schottkyHint": f"If asynchronous: Schottky Vr >= {math.ceil(v_switch_min/10)*10}V, If >= {iout_a*1.3:.1f}A (e.g. SS34/SS54)",
        },
        "errors": errors,
        "warnings": warnings,
    }


def calc_boost(
    vin_min: float,
    vout: float,
    iout_a: float,
    fsw_khz: float = 500.0,
    ripple_ratio: float = 0.35,
    vripple_mv: float = 50.0,
    eff: float = 0.86,
) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if vout <= vin_min:
        errors.append(f"Boost converter requires Vout ({vout}V) > Vin_min ({vin_min}V).")
    if iout_a <= 0 or fsw_khz <= 0:
        errors.append("Output current and switching frequency must be > 0.")
    if errors:
        return {"ok": False, "topology": "boost", "errors": errors, "warnings": warnings}

    fsw_hz = fsw_khz * 1000.0
    duty = 1.0 - (vin_min * eff) / vout
    if duty > 0.85:
        errors.append(
            f"Boost duty cycle D = {duty*100:.1f}% exceeds 85% practical limit (Vin={vin_min}V -> Vout={vout}V). "
            "Use a flyback/SEPIC topology or higher input voltage."
        )
    elif duty > 0.75:
        warnings.append(f"High boost duty cycle D = {duty*100:.1f}% — check right-half-plane zero (RHPZ) stability & slope compensation.")

    i_in_avg = (vout * iout_a) / (vin_min * eff)
    di_target = i_in_avg * ripple_ratio
    l_min_h = (vin_min * duty) / (fsw_hz * di_target)
    l_min_uh = l_min_h * 1e6
    l_std_uh = _pick_std_inductor_uh(l_min_uh)
    l_std_h = l_std_uh * 1e-6

    di_actual = (vin_min * duty) / (fsw_hz * l_std_h)
    i_peak = i_in_avg + di_actual / 2.0
    i_sat_min = i_peak * 1.30
    i_rms = math.sqrt(i_in_avg ** 2 + (di_actual ** 2) / 12.0)

    # Output cap carries full discontinuous load current during MOSFET on-time
    vrip_v = vripple_mv / 1000.0
    c_out_min_f = (iout_a * duty) / (fsw_hz * vrip_v)
    c_out_min_uf = c_out_min_f * 1e6

    v_diode_min = vout * 1.35
    p_loss_w = (vout * iout_a) * (1.0 / eff - 1.0)

    return {
        "ok": len(errors) == 0,
        "topology": "boost",
        "inputs": {"vinMinV": vin_min, "voutV": vout, "ioutA": iout_a, "fswKhz": fsw_khz, "rippleRatio": ripple_ratio, "vrippleMv": vripple_mv, "efficiency": eff},
        "dutyCycle": round(duty, 3),
        "iInAvgA": round(i_in_avg, 3),
        "inductor": {
            "lMinUh": round(l_min_uh, 2),
            "stdValueUh": l_std_uh,
            "deltaIL_A": round(di_actual, 3),
            "iPeakA": round(i_peak, 3),
            "iSatMinA": round(i_sat_min, 2),
            "iRmsA": round(i_rms, 3),
            "recommendedSeries": f"Shielded SMD {l_std_uh:g}uH, Isat >= {i_sat_min:.1f}A, Irms >= {i_rms*1.2:.1f}A",
        },
        "capacitors": {
            "cInRecommended": _suggest_mlcc_uf(max(10.0, i_in_avg * 6.0), vin_min * 1.4),
            "cOutMinUf": round(c_out_min_uf, 2),
            "cOutRecommended": _suggest_mlcc_uf(c_out_min_uf, vout),
        },
        "diode": {
            "minReverseVoltageV": round(v_diode_min, 1),
            "minAvgCurrentA": round(iout_a * 1.5, 2),
            "minPeakCurrentA": round(i_peak * 1.2, 2),
            "estimatedLossW": round(p_loss_w, 3),
            "schottkyHint": f"Schottky Vr >= {math.ceil(v_diode_min/10)*10}V, If >= {max(1.0, iout_a*1.5):.1f}A (e.g. SS34/SS56/B5819W)",
        },
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Buck & Boost DC-DC switching power-stage inductor & capacitor solver.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pb = sub.add_parser("buck", help="Size a step-down (Buck) converter power stage.")
    pb.add_argument("--vin-max", type=float, required=True, help="Maximum input voltage (V)")
    pb.add_argument("--vout", type=float, required=True, help="Output voltage (V)")
    pb.add_argument("--iout-a", type=float, required=True, help="Maximum output load current (A)")
    pb.add_argument("--fsw-khz", type=float, default=500.0, help="Switching frequency in kHz (default: 500)")
    pb.add_argument("--ripple-ratio", type=float, default=0.30, help="Target inductor ripple ratio dI/Iout (default: 0.30)")
    pb.add_argument("--vripple-mv", type=float, default=30.0, help="Target output voltage ripple in mV (default: 30)")
    pb.add_argument("--eff", type=float, default=0.90, help="Estimated converter efficiency (default: 0.90)")
    pb.add_argument("--json", action="store_true", help="Emit JSON output")

    ps = sub.add_parser("boost", help="Size a step-up (Boost) converter power stage.")
    ps.add_argument("--vin-min", type=float, required=True, help="Minimum input voltage (V)")
    ps.add_argument("--vout", type=float, required=True, help="Output voltage (V)")
    ps.add_argument("--iout-a", type=float, required=True, help="Maximum output load current (A)")
    ps.add_argument("--fsw-khz", type=float, default=500.0, help="Switching frequency in kHz (default: 500)")
    ps.add_argument("--ripple-ratio", type=float, default=0.35, help="Target inductor ripple ratio dI/Iin (default: 0.35)")
    ps.add_argument("--vripple-mv", type=float, default=50.0, help="Target output voltage ripple in mV (default: 50)")
    ps.add_argument("--eff", type=float, default=0.86, help="Estimated converter efficiency (default: 0.86)")
    ps.add_argument("--json", action="store_true", help="Emit JSON output")

    args = ap.parse_args()
    if args.cmd == "buck":
        res = calc_buck(args.vin_max, args.vout, args.iout_a, args.fsw_khz, args.ripple_ratio, args.vripple_mv, args.eff)
    else:
        res = calc_boost(args.vin_min, args.vout, args.iout_a, args.fsw_khz, args.ripple_ratio, args.vripple_mv, args.eff)

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        tag = args.cmd.upper()
        if not res["ok"]:
            print(f"[DCDC-{tag}] FAIL")
            for e in res["errors"]:
                print(f"  [ERROR] {e}")
            return 1
        ind = res["inductor"]
        cap = res["capacitors"]
        print(
            f"[DCDC-{tag}] PASS | D={res['dutyCycle']*100:.1f}% | "
            f"L={ind['stdValueUh']:g}uH (min {ind['lMinUh']}uH, Ipk={ind['iPeakA']}A, Isat>={ind['iSatMinA']}A) | "
            f"Cout_min={cap['cOutMinUf']}uF"
        )
        print(f"  Inductor : {ind['recommendedSeries']}")
        print(f"  C_out    : {cap['cOutRecommended']}")
        print(f"  C_in     : {cap['cInRecommended']}")
        for w in res["warnings"]:
            print(f"  [WARN]   {w}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
