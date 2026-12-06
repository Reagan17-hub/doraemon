#!/usr/bin/env python3
"""
emi_filter_calc.py - Power Pi-Filter Damping/Attenuation & Common-Mode Choke EMI Solver (`eda_skill.py emi-calc`).

Two deterministic EMC pre-compliance subcommands:
  1. `pi`: Computes DC rail C-L-C Pi-filter cutoff frequency, switching-ripple attenuation (dB @ f_sw),
     and LC damping Q-factor (flagging undamped Q > 3.0 ringing hazard!).
  2. `cm`: Computes common-mode choke insertion loss (dB) at 100 MHz (`20 * log10(1 + Z_cm / 100)`)
     and audits DC current derating (`I_rated >= 1.25 * I_load`).

Usage:
  python scripts/emi_filter_calc.py pi --l-uh 4.7 --c1-uf 10 --c2-uf 10 --esr-ohm 0.3 --fsw-khz 500
  python scripts/emi_filter_calc.py cm --zcm-ohm 1000 --iload-a 0.5 --irated-a 1.0
"""
from __future__ import annotations

import argparse
import json
import math


def solve_pi(args: argparse.Namespace) -> dict:
    l_h = args.l_uh * 1e-6
    c_eq_f = ((args.c1_uf * args.c2_uf) / max(1e-6, args.c1_uf + args.c2_uf)) * 1e-6
    fc_hz = 1.0 / (2.0 * math.pi * math.sqrt(max(1e-18, l_h * c_eq_f)))
    z_char = math.sqrt(l_h / max(1e-12, c_eq_f))
    q_factor = z_char / max(0.01, args.esr_ohm)

    fsw_hz = args.fsw_khz * 1e3
    ratio = fsw_hz / max(1.0, fc_hz)
    atten_db = 40.0 * math.log10(max(1.0, ratio))

    issues: list[str] = []
    warnings: list[str] = []

    if ratio < 3.0:
        issues.append(
            f"Pi-filter cutoff ({fc_hz / 1000.0:.1f} kHz) is too close to f_sw ({args.fsw_khz:.0f} kHz): minimal attenuation ({atten_db:.1f} dB); increase L or C"
        )
    if q_factor > 5.0:
        issues.append(
            f"Undamped LC Pi-filter resonance (Q={q_factor:.1f} > 5.0): hot-plug/load steps will ring > 2x V_in! Add electrolytic bulk cap with ESR >= {z_char / 2.0:.2f} Ohm"
        )
    elif q_factor > 2.5:
        warnings.append(f"Moderate LC Q-factor ({q_factor:.1f} > 2.5): consider adding damping ESR ~ {z_char / 2.0:.2f} Ohm")

    return {
        "mode": "pi",
        "passed": len(issues) == 0,
        "results": {
            "fc_khz": round(fc_hz / 1000.0, 2),
            "z_char_ohm": round(z_char, 2),
            "q_factor": round(q_factor, 2),
            "atten_at_fsw_db": round(atten_db, 1),
        },
        "issues": issues,
        "warnings": warnings,
    }


def solve_cm(args: argparse.Namespace) -> dict:
    # 50-Ohm source / 50-Ohm load CM insertion loss: IL = 20 * log10(1 + Z_cm / 100)
    il_db = 20.0 * math.log10(1.0 + args.zcm_ohm / 100.0)
    margin_x = args.irated_a / max(0.01, args.iload_a)

    issues: list[str] = []
    warnings: list[str] = []

    if args.irated_a < args.iload_a * 1.25:
        issues.append(
            f"Common-mode choke I_rated ({args.irated_a:.2f}A) < 1.25x I_load ({args.iload_a * 1.25:.2f}A): core will saturate or overheat"
        )
    if il_db < 10.0:
        warnings.append(f"Low CM insertion loss ({il_db:.1f} dB < 10 dB): pick choke with Z_cm >= 250 Ohm @ 100MHz")

    return {
        "mode": "cm",
        "passed": len(issues) == 0,
        "results": {
            "insertion_loss_db": round(il_db, 1),
            "current_margin_x": round(margin_x, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Power Pi-filter damping & common-mode choke EMI solver")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_pi = sub.add_parser("pi", help="Audit DC rail C-L-C Pi-filter cutoff, attenuation & Q damping")
    p_pi.add_argument("--l-uh", type=float, required=True, help="Series inductor/ferrite inductance (uH)")
    p_pi.add_argument("--c1-uf", type=float, default=10.0, help="Input capacitor C1 (uF)")
    p_pi.add_argument("--c2-uf", type=float, default=10.0, help="Output capacitor C2 (uF)")
    p_pi.add_argument("--esr-ohm", type=float, default=0.5, help="Total loop damping resistance (ESR + DCR, Ohm)")
    p_pi.add_argument("--fsw-khz", type=float, default=500.0, help="Target switching noise frequency (kHz)")
    p_pi.add_argument("--json", action="store_true")

    p_cm = sub.add_parser("cm", help="Audit common-mode choke insertion loss & DC current derating")
    p_cm.add_argument("--zcm-ohm", type=float, required=True, help="Common-mode impedance Z_cm at 100MHz (Ohm)")
    p_cm.add_argument("--iload-a", type=float, required=True, help="Continuous line current (A)")
    p_cm.add_argument("--irated-a", type=float, required=True, help="Choke rated DC current (A)")
    p_cm.add_argument("--json", action="store_true")

    args = ap.parse_args()
    res = solve_pi(args) if args.cmd == "pi" else solve_cm(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        r = res["results"]
        if args.cmd == "pi":
            print(
                f"[emi-calc:pi] {verdict} | fc={r['fc_khz']}kHz | Q={r['q_factor']} | "
                f"Atten@{args.fsw_khz:.0f}kHz={r['atten_at_fsw_db']}dB"
            )
        else:
            print(f"[emi-calc:cm] {verdict} | IL={r['insertion_loss_db']}dB @ 100MHz | I_margin={r['current_margin_x']}x")
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
