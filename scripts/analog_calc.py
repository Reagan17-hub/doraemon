#!/usr/bin/env python3
"""
analog_calc.py - Everyday embedded analog & signal-conditioning circuit calculator (`eda_skill.py analog`).

Four practical Phase 1-3 hardware subcommands (100% Python stdlib):
  1. `rc-filter`   Computes RC cutoff frequency `fc = 1/(2*pi*R*C)`, 10-90% rise time (`2.2*R*C`),
                   and solves nearest E24 resistor for a target cutoff frequency & capacitor.
  2. `adc-sense`   Designs a battery/rail ADC voltage divider (E24 1% R_top/R_bot) verifying
                   max ADC input voltage, Thevenin source impedance `<= 10 kOhm`, quiescent drain
                   (uA), and 12-bit/10-bit ADC resolution (mV/LSB).
  3. `shunt`       Sizes a current-sense shunt resistor (mOhm), worst-case `I^2*R` power & SMD
                   package wattage (0603/0805/1206/2512), and ideal amplifier gain for ADC full scale.
  4. `i2c-pullup`  Computes NXP UM10204 valid I2C pull-up bounds `[Rp_min, Rp_max]` for 100k/400k/1MHz
                   and recommends the nearest JLC Basic resistor.

Usage:
  python scripts/analog_calc.py rc-filter --fc-hz 1000 --cap-nf 100
  python scripts/analog_calc.py adc-sense --vin-max 4.2 --vadc-max 3.0 --bits 12
  python scripts/analog_calc.py shunt --imax-a 2.0 --vdrop-mv 100 --vadc-v 3.3
  python scripts/analog_calc.py i2c-pullup --vdd 3.3 --speed-khz 400 --cb-pf 80
"""
from __future__ import annotations

import argparse
import json
import math
import sys

E24_BASE = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
            3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]

STD_SHUNT_MOHM = [5, 10, 15, 20, 25, 33, 50, 75, 100, 150, 200, 250, 500]


def _nearest_e24(val: float) -> float:
    if val <= 0:
        return 1000.0
    exp = math.floor(math.log10(val))
    best = val
    best_err = float("inf")
    for e in (exp - 1, exp, exp + 1):
        scale = 10.0 ** e
        for b in E24_BASE:
            cand = b * scale
            err = abs(cand - val) / val
            if err < best_err:
                best_err = err
                best = cand
    return round(best, 2)


def _fmt_ohm(ohms: float) -> str:
    if ohms >= 1e6:
        return f"{ohms/1e6:.2f}M"
    if ohms >= 1e3:
        return f"{ohms/1e3:.2f}k"
    return f"{ohms:.1f}R"


def calc_rc_filter(fc_hz: float, cap_nf: float) -> dict:
    c_f = cap_nf * 1e-9
    r_ideal = 1.0 / (2.0 * math.pi * fc_hz * c_f)
    r_e24 = _nearest_e24(r_ideal)
    fc_actual = 1.0 / (2.0 * math.pi * r_e24 * c_f)
    tau_ms = r_e24 * c_f * 1000.0
    rise_ms = 2.2 * tau_ms
    return {
        "ok": True,
        "targetFcHz": fc_hz,
        "capNf": cap_nf,
        "idealROhm": round(r_ideal, 1),
        "e24ROhm": r_e24,
        "e24RLabel": _fmt_ohm(r_e24),
        "actualFcHz": round(fc_actual, 2),
        "tauMs": round(tau_ms, 4),
        "riseTime10to90Ms": round(rise_ms, 4),
    }


def calc_adc_sense(
    vin_max_v: float,
    vadc_max_v: float = 3.0,
    vref_v: float = 3.3,
    bits: int = 12,
    r_bot_kohm: float = 10.0,
) -> dict:
    r_bot = _nearest_e24(r_bot_kohm * 1000.0)
    ratio = vin_max_v / max(vadc_max_v, 0.1)
    r_top_ideal = r_bot * max(0.0, ratio - 1.0)
    r_top = _nearest_e24(max(r_top_ideal, 100.0))

    v_out_max = vin_max_v * (r_bot / (r_top + r_bot))
    r_thev = (r_top * r_bot) / (r_top + r_bot)
    quiescent_ua = (vin_max_v / (r_top + r_bot)) * 1e6
    lsb_mv = (vref_v / (2 ** bits)) * ((r_top + r_bot) / r_bot) * 1000.0

    warnings = []
    failures = []
    if v_out_max > vref_v:
        failures.append(f"Divider max output {v_out_max:.3f}V exceeds ADC Vref {vref_v:.2f}V (clipping/damage risk)")
    if r_thev > 10000.0:
        warnings.append(f"Thevenin source impedance {r_thev/1000:.1f}kOhm > 10kOhm — add 10nF-100nF sampling cap at ADC pin")

    return {
        "ok": len(failures) == 0,
        "vinMaxV": vin_max_v,
        "vrefV": vref_v,
        "adcBits": bits,
        "rTopOhm": r_top,
        "rTopLabel": _fmt_ohm(r_top),
        "rBotOhm": r_bot,
        "rBotLabel": _fmt_ohm(r_bot),
        "vOutAtVinMaxV": round(v_out_max, 3),
        "theveninKohm": round(r_thev / 1000.0, 2),
        "quiescentDrainUa": round(quiescent_ua, 1),
        "inputResolutionMvPerLsb": round(lsb_mv, 3),
        "warnings": warnings,
        "failures": failures,
    }


def calc_shunt(imax_a: float, vdrop_mv: float = 100.0, vadc_v: float = 3.3) -> dict:
    r_ideal_mohm = vdrop_mv / max(imax_a, 0.01)
    # Pick largest standard shunt <= ideal (or closest) so voltage drop stays <= budget
    chosen_mohm = min(STD_SHUNT_MOHM, key=lambda s: abs(s - r_ideal_mohm))
    r_ohm = chosen_mohm / 1000.0
    actual_vdrop_mv = imax_a * r_ohm * 1000.0
    power_w = (imax_a ** 2) * r_ohm
    req_rating_w = power_w * 2.0  # 2x derating for thermal stability

    if req_rating_w <= 0.1:
        pkg = "0603 (0.1W)"
    elif req_rating_w <= 0.125:
        pkg = "0805 (0.125W)"
    elif req_rating_w <= 0.25:
        pkg = "1206 (0.25W)"
    elif req_rating_w <= 0.5:
        pkg = "1206/2010 (0.5W)"
    else:
        pkg = "2512 (1W-2W)"

    ideal_gain = (vadc_v * 0.9) / max(actual_vdrop_mv / 1000.0, 1e-4)
    std_ina_gains = [20, 50, 100, 200]
    rec_gain = min(std_ina_gains, key=lambda g: abs(g - ideal_gain))

    return {
        "ok": True,
        "imaxA": imax_a,
        "shuntMohm": chosen_mohm,
        "actualVdropMv": round(actual_vdrop_mv, 2),
        "powerLossW": round(power_w, 4),
        "deratedMinRatingW": round(req_rating_w, 3),
        "recommendedPackage": pkg,
        "idealAmpGain": round(ideal_gain, 1),
        "recommendedInaGain": rec_gain,
    }


def calc_i2c_pullup(vdd_v: float = 3.3, speed_khz: float = 400.0, cb_pf: float = 80.0, iol_ma: float = 3.0) -> dict:
    # NXP UM10204: Rp_min = (Vdd - Vol_max) / Iol; Rp_max = t_r / (0.8473 * Cb)
    vol_max = 0.4
    rp_min = (vdd_v - vol_max) / (iol_ma / 1000.0)
    tr_ns = 1000.0 if speed_khz <= 100.0 else (300.0 if speed_khz <= 400.0 else 120.0)
    rp_max = (tr_ns * 1e-9) / (0.8473 * max(cb_pf, 5.0) * 1e-12)

    failures = []
    if rp_min >= rp_max:
        failures.append(f"Impossible I2C pull-up window: Rp_min ({rp_min:.0f}R) >= Rp_max ({rp_max:.0f}R) — reduce bus capacitance {cb_pf}pF or speed {speed_khz}kHz")

    # Prefer geometric mean snapped to E24
    target = math.sqrt(max(rp_min, 100.0) * max(rp_max, rp_min))
    rec_r = _nearest_e24(target)
    lcsc_hint = "C25900 (4.7k Basic)" if 3900 <= rec_r <= 5600 else ("C25879 (2.2k Basic)" if 1800 <= rec_r <= 3000 else "C25744 (10k Basic)" if rec_r >= 8200 else "E24 0402 Basic")

    return {
        "ok": len(failures) == 0,
        "vddV": vdd_v,
        "speedKhz": speed_khz,
        "busCapPf": cb_pf,
        "rpMinOhm": round(rp_min, 1),
        "rpMaxOhm": round(rp_max, 1),
        "recommendedROhm": rec_r,
        "recommendedRLabel": _fmt_ohm(rec_r),
        "jlcBasicHint": lcsc_hint,
        "failures": failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Embedded analog & signal-conditioning circuit calculator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_rc = sub.add_parser("rc-filter", help="RC low-pass/debounce filter resistor & rise-time calculator")
    p_rc.add_argument("--fc-hz", type=float, required=True)
    p_rc.add_argument("--cap-nf", type=float, default=100.0)
    p_rc.add_argument("--json", action="store_true")

    p_adc = sub.add_parser("adc-sense", help="Battery/rail ADC voltage-divider & resolution designer")
    p_adc.add_argument("--vin-max", type=float, required=True)
    p_adc.add_argument("--vadc-max", type=float, default=3.0)
    p_adc.add_argument("--vref", type=float, default=3.3)
    p_adc.add_argument("--bits", type=int, default=12)
    p_adc.add_argument("--rbot-kohm", type=float, default=10.0)
    p_adc.add_argument("--json", action="store_true")

    p_sh = sub.add_parser("shunt", help="Current-sense shunt resistor, wattage & INA gain sizer")
    p_sh.add_argument("--imax-a", type=float, required=True)
    p_sh.add_argument("--vdrop-mv", type=float, default=100.0)
    p_sh.add_argument("--vadc-v", type=float, default=3.3)
    p_sh.add_argument("--json", action="store_true")

    p_i2c = sub.add_parser("i2c-pullup", help="NXP UM10204 I2C pull-up valid range & E24 resistor selector")
    p_i2c.add_argument("--vdd", type=float, default=3.3)
    p_i2c.add_argument("--speed-khz", type=float, default=400.0)
    p_i2c.add_argument("--cb-pf", type=float, default=80.0)
    p_i2c.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "rc-filter":
        res = calc_rc_filter(args.fc_hz, args.cap_nf)
    elif args.cmd == "adc-sense":
        res = calc_adc_sense(args.vin_max, args.vadc_max, args.vref, args.bits, args.rbot_kohm)
    elif args.cmd == "shunt":
        res = calc_shunt(args.imax_a, args.vdrop_mv, args.vadc_v)
    else:
        res = calc_i2c_pullup(args.vdd, args.speed_khz, args.cb_pf)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if args.cmd == "rc-filter":
            print(f"RC Filter: R={res['e24RLabel']} + C={res['capNf']}nF -> fc={res['actualFcHz']}Hz | tau={res['tauMs']}ms | t_rise={res['riseTime10to90Ms']}ms")
        elif args.cmd == "adc-sense":
            print(f"ADC Divider: R_top={res['rTopLabel']}, R_bot={res['rBotLabel']} -> Vout_max={res['vOutAtVinMaxV']}V | Rth={res['theveninKohm']}k | Iq={res['quiescentDrainUa']}uA | {res['inputResolutionMvPerLsb']}mV/LSB")
        elif args.cmd == "shunt":
            print(f"Shunt Sense: R={res['shuntMohm']}mOhm ({res['recommendedPackage']}) -> dV={res['actualVdropMv']}mV | P={res['powerLossW']}W | Rec INA Gain={res['recommendedInaGain']}x")
        else:
            print(f"I2C Pull-Up ({res['vddV']}V, {res['speedKhz']}kHz, {res['busCapPf']}pF): [{res['rpMinOhm']}R .. {res['rpMaxOhm']}R] -> Rec {res['recommendedRLabel']} ({res['jlcBasicHint']})")
        for w in res.get("warnings") or []:
            print(f"  [WARN] {w}")
        for f in res.get("failures") or []:
            print(f"  [FAIL] {f}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
