#!/usr/bin/env python3
"""
level_shifter_calc.py - MOSFET Bidirectional & Resistor-Divider Logic Level-Shifter Auditor (`eda_skill.py lvl-shift`).

Catches two classic mixed-voltage (1.8V / 3.3V <-> 5V) embedded bugs:
  - `mosfet`: BSS138/2N7002 bidirectional shifter V_gs(th) overdrive check, RC rise-time (t_r = 0.8473*R*C)
              vs I2C/bus rise-time ceiling, and combined low-side sink current I_ol.
  - `divider`: Unidirectional R_top/R_bot voltage divider V_out vs V_ih_min & ESD-clamp ceiling (V_low + 0.3V),
               plus RC low-pass -3dB bandwidth vs signal frequency (prevents rounding off SPI/UART clocks).

Usage:
  python scripts/level_shifter_calc.py mosfet --vlow 3.3 --vhigh 5.0 --vth-max 1.5 --r-low 4700 --r-high 4700 --cbus-pf 50 --max-tr-ns 300
  python scripts/level_shifter_calc.py divider --vhigh 5.0 --vlow 3.3 --r-top 1000 --r-bot 2000 --cload-pf 20 --freq-khz 1000
"""
from __future__ import annotations

import argparse
import json
import math


def audit_mosfet(args: argparse.Namespace) -> dict:
    issues: list[str] = []
    warnings: list[str] = []

    if args.vhigh <= args.vlow:
        issues.append(f"High-side rail ({args.vhigh}V) must be > low-side rail ({args.vlow}V)")

    vgs_margin = args.vlow - args.vth_max
    if vgs_margin < 0.5:
        issues.append(
            f"Insufficient MOSFET V_gs overdrive ({args.vlow:.2f}V - {args.vth_max:.2f}V = {vgs_margin:.2f}V < 0.5V): "
            f"use lower-Vth FET (e.g. DMG1012T / 2SK3018) or active IC (TXS0102/PCA9306)"
        )
    elif vgs_margin < 1.0:
        warnings.append(f"Tight MOSFET V_gs margin ({vgs_margin:.2f}V): verify R_ds(on) at V_gs={args.vlow:.2f}V")

    r_max = max(args.r_low, args.r_high)
    tr_ns = 0.8473 * r_max * (args.cbus_pf * 1e-12) * 1e9
    if tr_ns > args.max_tr_ns:
        issues.append(
            f"Pull-up RC rise time ({tr_ns:.1f} ns) exceeds bus limit ({args.max_tr_ns:.0f} ns): "
            f"lower R_pullup <= {args.max_tr_ns / (0.8473 * args.cbus_pf * 1e-3):.0f} Ohm"
        )

    i_ol_ma = (args.vlow / max(10.0, args.r_low) + args.vhigh / max(10.0, args.r_high)) * 1000.0
    if i_ol_ma > args.iol_max_ma:
        issues.append(
            f"Combined sink current I_ol ({i_ol_ma:.2f} mA) exceeds driver limit ({args.iol_max_ma:.1f} mA): raise pull-up resistors"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "mode": "mosfet",
            "vgs_margin_v": round(vgs_margin, 2),
            "tr_ns": round(tr_ns, 1),
            "max_tr_ns": args.max_tr_ns,
            "i_ol_ma": round(i_ol_ma, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def audit_divider(args: argparse.Namespace) -> dict:
    issues: list[str] = []
    warnings: list[str] = []

    vout = args.vhigh * (args.r_bot / max(1.0, args.r_top + args.r_bot))
    vih_min = args.vlow * args.vih_ratio
    v_esd_max = args.vlow + 0.3

    r_th = (args.r_top * args.r_bot) / max(1.0, args.r_top + args.r_bot)
    f3db_khz = (1.0 / (2.0 * math.pi * r_th * max(1e-12, args.cload_pf * 1e-12))) / 1000.0
    i_static_ma = (args.vhigh / max(1.0, args.r_top + args.r_bot)) * 1000.0

    if vout > v_esd_max:
        issues.append(
            f"Divider V_out ({vout:.2f}V) > V_low + 0.3V ({v_esd_max:.2f}V): forward-biases MCU ESD clamp diode"
        )
    if vout < vih_min:
        issues.append(
            f"Divider V_out ({vout:.2f}V) < V_ih_min ({vih_min:.2f}V): logic HIGH not guaranteed"
        )
    if f3db_khz < args.freq_khz * 5.0:
        issues.append(
            f"Divider RC -3dB bandwidth ({f3db_khz:.1f} kHz) < 5x signal frequency ({args.freq_khz * 5.0:.1f} kHz): "
            f"severe edge rounding -- lower R_top/R_bot or use active buffer (74LVC1G125)"
        )
    if i_static_ma > 5.0:
        warnings.append(f"High static divider current ({i_static_ma:.2f} mA) when input is HIGH")

    return {
        "passed": len(issues) == 0,
        "results": {
            "mode": "divider",
            "vout_v": round(vout, 3),
            "vih_min_v": round(vih_min, 3),
            "r_thevenin_ohm": round(r_th, 1),
            "f3db_khz": round(f3db_khz, 1),
            "i_static_ma": round(i_static_ma, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="MOSFET bidirectional & resistor-divider logic level-shifter auditor")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_m = sub.add_parser("mosfet", help="Audit BSS138/2N7002 bidirectional MOSFET level shifter")
    p_m.add_argument("--vlow", type=float, default=3.3, help="Low-voltage rail (V, default: 3.3)")
    p_m.add_argument("--vhigh", type=float, default=5.0, help="High-voltage rail (V, default: 5.0)")
    p_m.add_argument("--vth-max", type=float, default=1.5, help="MOSFET datasheet max V_gs(th) (V, default: 1.5 for BSS138)")
    p_m.add_argument("--r-low", type=float, default=4700.0, help="Low-side pull-up resistor (Ohm, default: 4700)")
    p_m.add_argument("--r-high", type=float, default=4700.0, help="High-side pull-up resistor (Ohm, default: 4700)")
    p_m.add_argument("--cbus-pf", type=float, default=50.0, help="Total bus capacitance per side in pF (default: 50)")
    p_m.add_argument("--max-tr-ns", type=float, default=300.0, help="Max allowed rise time in ns (300=I2C 400kHz, 1000=100kHz)")
    p_m.add_argument("--iol-max-ma", type=float, default=3.0, help="Max driver sink current in mA (default: 3.0 for I2C)")
    p_m.add_argument("--json", action="store_true")

    p_d = sub.add_parser("divider", help="Audit unidirectional resistor-divider level shifter")
    p_d.add_argument("--vhigh", type=float, default=5.0, help="Input high-side voltage (V, default: 5.0)")
    p_d.add_argument("--vlow", type=float, default=3.3, help="Target MCU rail (V, default: 3.3)")
    p_d.add_argument("--r-top", type=float, required=True, help="Upper series resistor (Ohm)")
    p_d.add_argument("--r-bot", type=float, required=True, help="Lower resistor to GND (Ohm)")
    p_d.add_argument("--cload-pf", type=float, default=20.0, help="Receiver pin + trace capacitance in pF (default: 20)")
    p_d.add_argument("--freq-khz", type=float, default=1000.0, help="Signal frequency in kHz (default: 1000)")
    p_d.add_argument("--vih-ratio", type=float, default=0.70, help="Receiver V_ih / V_low ratio (default: 0.70)")
    p_d.add_argument("--json", action="store_true")

    args = ap.parse_args()
    res = audit_mosfet(args) if args.cmd == "mosfet" else audit_divider(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        if r["mode"] == "mosfet":
            print(
                f"[lvl-shift:mosfet] {verdict} | Vgs_margin={r['vgs_margin_v']}V | "
                f"t_r={r['tr_ns']}ns (max {r['max_tr_ns']}ns) | I_ol={r['i_ol_ma']}mA"
            )
        else:
            print(
                f"[lvl-shift:divider] {verdict} | Vout={r['vout_v']}V (Vih_min={r['vih_min_v']}V) | "
                f"R_th={r['r_thevenin_ohm']}Ohm | f_-3dB={r['f3db_khz']}kHz | I_stat={r['i_static_ma']}mA"
            )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
