#!/usr/bin/env python3
"""
mosfet_calc.py - MOSFET Conduction/Switching Thermal Loss & MCU Gate-Drive Solver (`eda_skill.py mosfet`).

Prevents classic embedded MOSFET burn-out & GPIO damage bugs on motor, buzzer, heater, relay & load-switch stages:
  1. Checks logic-level gate headroom (`V_drv` vs `V_gs_th`) — catches standard 10V FETs driven by 3.3V GPIOs!
  2. Computes hot-derated conduction loss (`P_cond = I^2 * R_ds_on * 1.4 * D`) and PWM switching loss
     (`P_sw = 0.5 * V_bus * I * (t_r + t_f) * f_pwm`, deriving `t_r/t_f` from `Q_g` & gate drive current).
  3. Checks peak MCU GPIO gate surge current (`I_g_peak = V_drv / R_g` vs `max_gpio_ma`) and recommends safe `R_g`.
  4. Computes steady-state junction temperature `T_j` against `T_j_max` (default 150 C).

Usage:
  python scripts/mosfet_calc.py --vbus 12 --iload-a 2.5 --rdson-mohm 30 --vdrv 3.3 --vth 1.0 --qg-nc 8 --rg-ohm 100 --fpwm-khz 20
"""
from __future__ import annotations

import argparse
import json
import math
import sys


def calc_mosfet(
    vbus: float,
    iload_a: float,
    rdson_mohm: float,
    vdrv: float = 3.3,
    vth: float = 1.0,
    qg_nc: float = 8.0,
    rg_ohm: float = 100.0,
    fpwm_khz: float = 0.0,
    duty: float = 1.0,
    rth_ja: float = 120.0,
    t_amb_c: float = 25.0,
    tj_max_c: float = 150.0,
    max_gpio_ma: float = 40.0,
) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    if iload_a <= 0 or rdson_mohm <= 0 or vdrv <= 0 or rg_ohm <= 0:
        return {"ok": False, "errors": ["Load current, Rds(on), Vdrv, and Rgate must be > 0."], "warnings": []}

    # 1. Logic-level gate-drive headroom
    if vdrv < vth * 1.5:
        errors.append(
            f"Insufficient gate drive: V_drv ({vdrv}V) < 1.5x V_gs(th) ({vth}V) — MOSFET will operate in linear region and overheat! "
            "Use a logic-level FET (e.g. AO3400A Vth~0.9V) or add a gate driver."
        )
    elif vdrv < vth * 2.0:
        warnings.append(f"Tight gate overdrive (V_drv={vdrv}V vs Vth={vth}V) — verify Rds(on) datasheet curve at {vdrv}V.")

    # 2. Peak MCU GPIO gate charge current
    ig_peak_ma = (vdrv / rg_ohm) * 1000.0
    rg_min_ohm = math.ceil((vdrv / (max_gpio_ma / 1000.0)) / 10.0) * 10
    if ig_peak_ma > max_gpio_ma * 1.5:
        warnings.append(
            f"Peak GPIO gate current {ig_peak_ma:.1f} mA exceeds MCU limit ({max_gpio_ma:.0f} mA) — increase R_gate to >= {rg_min_ohm} Ohm."
        )

    # 3. Conduction loss (with 1.4x hot Rds(on) factor)
    rdson_hot_ohm = (rdson_mohm / 1000.0) * 1.40
    p_cond_w = (iload_a ** 2) * rdson_hot_ohm * max(0.0, min(1.0, duty))

    # 4. Switching loss (if PWM > 0)
    v_plateau = min(vdrv * 0.65, max(vth + 0.5, vdrv * 0.5))
    ig_avg_a = max(0.001, (vdrv - v_plateau) / rg_ohm)
    t_sw_s = (qg_nc * 1e-9) / ig_avg_a  # approx rise+fall combined per edge
    p_sw_w = 0.5 * vbus * iload_a * (2.0 * t_sw_s) * (fpwm_khz * 1000.0) if fpwm_khz > 0 else 0.0

    p_tot_w = p_cond_w + p_sw_w
    tj_c = t_amb_c + p_tot_w * rth_ja

    if tj_c > tj_max_c:
        errors.append(
            f"MOSFET thermal runaway: T_j = {tj_c:.1f} C exceeds T_j_max ({tj_max_c:.0f} C) "
            f"(P_cond={p_cond_w:.3f}W, P_sw={p_sw_w:.3f}W, R_ja={rth_ja} C/W). "
            "Use lower Rds(on) MOSFET, stronger gate driver, lower PWM freq, or larger copper/heatsink."
        )
    elif tj_c > tj_max_c - 25.0:
        warnings.append(f"High MOSFET junction temperature T_j = {tj_c:.1f} C — expand drain copper pour + thermal vias.")

    return {
        "ok": len(errors) == 0,
        "inputs": {"vbusV": vbus, "iloadA": iload_a, "rdsonMohm": rdson_mohm, "vdrvV": vdrv, "vthV": vth, "qgNc": qg_nc, "rgOhm": rg_ohm, "fpwmKhz": fpwm_khz, "duty": duty},
        "rdsonHotMohm": round(rdson_hot_ohm * 1000.0, 1),
        "igPeakMa": round(ig_peak_ma, 1),
        "recommendedMinRgOhm": rg_min_ohm,
        "switchTimeNs": round(t_sw_s * 1e9, 1),
        "pCondW": round(p_cond_w, 3),
        "pSwW": round(p_sw_w, 3),
        "pTotalW": round(p_tot_w, 3),
        "tjC": round(tj_c, 1),
        "tjMaxC": tj_max_c,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="MOSFET conduction/switching thermal loss & MCU gate-drive calculator.")
    ap.add_argument("--vbus", type=float, required=True, help="Switched load supply voltage (V)")
    ap.add_argument("--iload-a", type=float, required=True, help="Load current (A)")
    ap.add_argument("--rdson-mohm", type=float, required=True, help="Datasheet Rds(on) at Vdrv in mOhm (e.g. 30 for AO3400A)")
    ap.add_argument("--vdrv", type=float, default=3.3, help="Gate drive voltage (V, default: 3.3)")
    ap.add_argument("--vth", type=float, default=1.0, help="MOSFET Vgs(th) max (V, default: 1.0)")
    ap.add_argument("--qg-nc", type=float, default=8.0, help="Total gate charge Qg in nC (default: 8.0)")
    ap.add_argument("--rg-ohm", type=float, default=100.0, help="Series gate resistor in Ohm (default: 100)")
    ap.add_argument("--fpwm-khz", type=float, default=0.0, help="PWM switching frequency in kHz (0 = static switch)")
    ap.add_argument("--duty", type=float, default=1.0, help="Conduction duty cycle 0..1 (default: 1.0)")
    ap.add_argument("--rth-ja", type=float, default=120.0, help="Package thermal resistance R_th_ja C/W (default: 120 for SOT-23)")
    ap.add_argument("--t-amb", type=float, default=25.0)
    ap.add_argument("--tj-max", type=float, default=150.0)
    ap.add_argument("--max-gpio-ma", type=float, default=40.0)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = calc_mosfet(
        args.vbus, args.iload_a, args.rdson_mohm, args.vdrv, args.vth, args.qg_nc,
        args.rg_ohm, args.fpwm_khz, args.duty, args.rth_ja, args.t_amb, args.tj_max, args.max_gpio_ma,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        st = "PASS" if res["ok"] else "FAIL"
        print(
            f"[MOSFET] {st} | P_cond={res['pCondW']}W + P_sw={res['pSwW']}W = {res['pTotalW']}W "
            f"| Tj={res['tjC']}C (max {res['tjMaxC']}C) | Ig_pk={res['igPeakMa']}mA | t_sw={res['switchTimeNs']}ns"
        )
        for w in res["warnings"]:
            print(f"  [WARN]  {w}")
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
