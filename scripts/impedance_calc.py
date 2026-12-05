#!/usr/bin/env python3
"""
impedance_calc.py - Controlled-impedance single-ended & edge-coupled differential
microstrip calculator preloaded with official JLCPCB 2L/4L standard stackups.

Uses Hammerstad-Jensen microstrip equations + IPC-2141 / edge-coupled differential
approximation to compute exact trace widths (mm & mil), effective Er, and propagation
delay (ps/mm) for 50-ohm RF, 90-ohm USB 2.0, 100-ohm Ethernet, and 120-ohm CAN/RS485.

Subcommands:
  single   Solve single-ended microstrip width W for target Z0 (e.g. 50 ohm)
  diff     Solve edge-coupled differential pair width W given gap S & target Zdiff (e.g. 90 ohm USB)
  presets  Print ready-to-use JLCPCB 4-layer 50-ohm & 90-ohm USB quick-reference table

Usage:
  python scripts/impedance_calc.py single --z0 50 --stackup JLC3313
  python scripts/impedance_calc.py diff --zdiff 90 --gap-mm 0.15 --stackup JLC3313
  python scripts/impedance_calc.py presets
"""
from __future__ import annotations

import argparse
import json
import math
import sys

# Standard JLCPCB 1.6mm stackups (L1 outer copper = 1oz = 0.035mm, dielectric H = L1<->In1 prepreg)
STACKUPS = {
    "JLC3313": {"name": "JLCPCB 4L JLC04161H-3313 (1.6mm)", "h_mm": 0.0994, "er": 4.05, "t_mm": 0.035},
    "JLC2116": {"name": "JLCPCB 4L JLC04161H-2116 (1.6mm)", "h_mm": 0.1165, "er": 4.16, "t_mm": 0.035},
    "JLC7628": {"name": "JLCPCB 4L JLC04161H-7628 (1.6mm)", "h_mm": 0.2104, "er": 4.60, "t_mm": 0.035},
    "JLC2L":   {"name": "JLCPCB 2L Standard FR4 (1.6mm)",    "h_mm": 1.5200, "er": 4.50, "t_mm": 0.035},
}
MM_TO_MIL = 39.37007874
C0_MM_PER_PS = 0.299792458  # speed of light in mm/ps


def microstrip_z0(w_mm: float, h_mm: float, er: float, t_mm: float = 0.035) -> tuple[float, float]:
    """Hammerstad-Jensen single-ended microstrip Z0 (ohms) and effective permittivity er_eff."""
    # Effective width accounting for copper thickness t
    if t_mm > 0 and w_mm > 0:
        dw = (t_mm / math.pi) * math.log(1.0 + (4.0 * math.e) / ((t_mm / h_mm) * ((1.0 / math.tanh(math.sqrt(6.517 * w_mm / h_mm))) ** 2)))
        w_eff = w_mm + dw * (1.0 + 1.0 / math.cosh(math.sqrt(er - 1.0))) / 2.0
    else:
        w_eff = w_mm
    u = max(w_eff / h_mm, 1e-5)

    # Hammerstad-Jensen effective permittivity
    a = 1.0 + (1.0 / 49.0) * math.log((u**4 + (u / 52.0) ** 2) / (u**4 + 0.432)) + (1.0 / 18.7) * math.log(1.0 + (u / 18.1) ** 3)
    b = 0.564 * ((er - 0.9) / (er + 3.0)) ** 0.053
    er_eff = (er + 1.0) / 2.0 + ((er - 1.0) / 2.0) * ((1.0 + 10.0 / u) ** (-a * b))

    # Characteristic impedance
    f_u = 6.0 + (2.0 * math.pi - 6.0) * math.exp(-((30.666 / u) ** 0.7528))
    z0 = (60.0 / math.sqrt(er_eff)) * math.log(f_u / u + math.sqrt(1.0 + (2.0 / u) ** 2))
    return z0, er_eff


def diff_microstrip_z(w_mm: float, s_mm: float, h_mm: float, er: float, t_mm: float = 0.035) -> tuple[float, float, float]:
    """Edge-coupled differential microstrip impedance Zdiff (ohms), Z0, and er_eff."""
    z0, er_eff = microstrip_z0(w_mm, h_mm, er, t_mm)
    # Standard coupled-microstrip coupling factor (accurate for 0.1 <= S/H <= 3.0)
    k_couple = 0.48 * math.exp(-0.96 * (s_mm / h_mm))
    z_diff = 2.0 * z0 * (1.0 - k_couple)
    return z_diff, z0, er_eff


def solve_single(target_z0: float, h_mm: float, er: float, t_mm: float) -> dict:
    lo, hi = 0.05, max(12.0, h_mm * 10.0)
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        z_mid, _ = microstrip_z0(mid, h_mm, er, t_mm)
        if z_mid > target_z0:
            lo = mid
        else:
            hi = mid
    w = 0.5 * (lo + hi)
    z_act, er_eff = microstrip_z0(w, h_mm, er, t_mm)
    delay_ps_mm = math.sqrt(er_eff) / C0_MM_PER_PS
    return {
        "ok": abs(z_act - target_z0) <= 1.0,
        "mode": "single-ended",
        "targetZ0_ohm": target_z0,
        "actualZ0_ohm": round(z_act, 2),
        "width_mm": round(w, 4),
        "width_mil": round(w * MM_TO_MIL, 2),
        "erEff": round(er_eff, 3),
        "delay_ps_per_mm": round(delay_ps_mm, 3),
        "stackup": {"h_mm": h_mm, "er": er, "t_mm": t_mm},
    }


def solve_diff(target_zdiff: float, gap_mm: float, h_mm: float, er: float, t_mm: float) -> dict:
    lo, hi = 0.05, max(12.0, h_mm * 10.0)
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        zd_mid, _, _ = diff_microstrip_z(mid, gap_mm, h_mm, er, t_mm)
        if zd_mid > target_zdiff:
            lo = mid
        else:
            hi = mid
    w = 0.5 * (lo + hi)
    zd_act, z0, er_eff = diff_microstrip_z(w, gap_mm, h_mm, er, t_mm)
    delay_ps_mm = math.sqrt(er_eff) / C0_MM_PER_PS
    return {
        "ok": abs(zd_act - target_zdiff) <= 1.5,
        "mode": "differential",
        "targetZdiff_ohm": target_zdiff,
        "actualZdiff_ohm": round(zd_act, 2),
        "singleEndedZ0_ohm": round(z0, 2),
        "width_mm": round(w, 4),
        "width_mil": round(w * MM_TO_MIL, 2),
        "gap_mm": round(gap_mm, 4),
        "gap_mil": round(gap_mm * MM_TO_MIL, 2),
        "erEff": round(er_eff, 3),
        "delay_ps_per_mm": round(delay_ps_mm, 3),
        "stackup": {"h_mm": h_mm, "er": er, "t_mm": t_mm},
    }


def _resolve_stackup(args: argparse.Namespace) -> tuple[float, float, float, str]:
    base = STACKUPS[args.stackup]
    h = args.h_mm if args.h_mm is not None else base["h_mm"]
    er = args.er if args.er is not None else base["er"]
    t = args.t_mm if args.t_mm is not None else base["t_mm"]
    return h, er, t, base["name"]


def main() -> int:
    ap = argparse.ArgumentParser(description="JLCPCB 2L/4L controlled-impedance & differential-pair calculator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name, hlp in [("single", "Solve single-ended Z0 trace width"), ("diff", "Solve differential Zdiff width/gap")]:
        p = sub.add_parser(name, help=hlp)
        p.add_argument("--stackup", choices=list(STACKUPS.keys()), default="JLC3313")
        p.add_argument("--h-mm", type=float, default=None, help="Override dielectric height H (mm)")
        p.add_argument("--er", type=float, default=None, help="Override dielectric constant Er")
        p.add_argument("--t-mm", type=float, default=None, help="Override copper thickness t (mm, 1oz=0.035)")
        if name == "single":
            p.add_argument("--z0", type=float, default=50.0)
        else:
            p.add_argument("--zdiff", type=float, default=90.0)
            p.add_argument("--gap-mm", type=float, default=0.15)
        p.add_argument("--json", action="store_true")

    p_pre = sub.add_parser("presets", help="Show JLCPCB 4L quick-reference table (50 ohm RF & 90 ohm USB)")
    p_pre.add_argument("--json", action="store_true")

    args = ap.parse_args()

    if args.cmd == "presets":
        rows = []
        for key in ("JLC3313", "JLC2116", "JLC7628"):
            st = STACKUPS[key]
            s50 = solve_single(50.0, st["h_mm"], st["er"], st["t_mm"])
            d90 = solve_diff(90.0, 0.15, st["h_mm"], st["er"], st["t_mm"])
            d100 = solve_diff(100.0, 0.15, st["h_mm"], st["er"], st["t_mm"])
            rows.append({
                "stackup": key,
                "desc": st["name"],
                "rf50_w_mm": s50["width_mm"],
                "rf50_w_mil": s50["width_mil"],
                "usb90_w_mm": d90["width_mm"],
                "usb90_gap_mm": 0.15,
                "eth100_w_mm": d100["width_mm"],
            })
        if args.json:
            print(json.dumps({"ok": True, "presets": rows}, indent=2))
        else:
            print("JLCPCB 4-Layer Controlled-Impedance Quick Reference (1oz outer, 0.15mm diff gap):")
            print(f"  {'Stackup':<10} {'50R RF W':>16}   {'90R USB W/S':>18}   {'100R Diff W/S':>18}")
            for r in rows:
                print(
                    f"  {r['stackup']:<10} {r['rf50_w_mm']:.3f}mm ({r['rf50_w_mil']:>4.1f}mil)   "
                    f"{r['usb90_w_mm']:.3f}/{r['usb90_gap_mm']:.2f}mm          "
                    f"{r['eth100_w_mm']:.3f}/{r['usb90_gap_mm']:.2f}mm"
                )
        return 0

    h, er, t, label = _resolve_stackup(args)
    res = solve_single(args.z0, h, er, t) if args.cmd == "single" else solve_diff(args.zdiff, args.gap_mm, h, er, t)
    res["stackupLabel"] = label

    if args.json:
        print(json.dumps(res, indent=2))
    elif args.cmd == "single":
        print(
            f"Single-Ended {res['targetZ0_ohm']}R ({label}): "
            f"W = {res['width_mm']:.4f}mm ({res['width_mil']:.2f}mil) | Z0={res['actualZ0_ohm']}R | "
            f"Er_eff={res['erEff']} | delay={res['delay_ps_per_mm']}ps/mm"
        )
    else:
        print(
            f"Differential {res['targetZdiff_ohm']}R ({label}): "
            f"W = {res['width_mm']:.4f}mm ({res['width_mil']:.2f}mil), Gap = {res['gap_mm']:.3f}mm ({res['gap_mil']:.2f}mil) | "
            f"Zdiff={res['actualZdiff_ohm']}R (Z0={res['singleEndedZ0_ohm']}R) | delay={res['delay_ps_per_mm']}ps/mm"
        )
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
