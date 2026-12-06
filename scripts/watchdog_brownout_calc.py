#!/usr/bin/env python3
"""
watchdog_brownout_calc.py - Power-Loss Holdup Capacitor (C_hold) & Flash/SD Write-Survival Auditor (`eda_skill.py wdt-calc`).

Prevents corrupted Flash/EEPROM/SD-card filesystems on sudden power removal:
  1. Applies capacitor tolerance / aging / DC-bias derating to nominal C_hold.
  2. Computes actual holdup survival time t_actual_ms for either:
       - `buck` (constant-power load): E_avail = 0.5 * C_eff * (V_start^2 - V_min^2) * eta
       - `ldo`  (constant-current load): t = C_eff * (V_start - V_min) / I_load
  3. Verifies t_actual_ms >= t_save_ms (required emergency flush time) and recommends minimum C_nom.

Usage:
  python scripts/watchdog_brownout_calc.py --mode buck --vstart 12 --vmin 4.5 --pload-w 0.5 --c-uf 470 --t-save-ms 25
  python scripts/watchdog_brownout_calc.py --mode ldo --vstart 5.0 --vmin 3.6 --iload-ma 50 --c-uf 1000 --t-save-ms 20
"""
from __future__ import annotations

import argparse
import json


def audit_holdup(args: argparse.Namespace) -> dict:
    issues: list[str] = []
    warnings: list[str] = []

    if args.vstart <= args.vmin:
        issues.append(f"Start voltage ({args.vstart}V) must be > dropout floor V_min ({args.vmin}V)")
        return {"passed": False, "results": {}, "issues": issues, "warnings": warnings}

    c_eff_f = (args.c_uf * 1e-6) * args.derate
    t_save_s = args.t_save_ms / 1000.0

    if args.mode == "buck":
        p_w = max(1e-4, args.pload_w)
        e_avail_j = 0.5 * c_eff_f * (args.vstart ** 2 - args.vmin ** 2) * args.eff
        t_actual_ms = (e_avail_j / p_w) * 1000.0
        c_req_eff_f = (2.0 * p_w * t_save_s) / (args.eff * (args.vstart ** 2 - args.vmin ** 2))
    else:
        i_a = max(1e-4, args.iload_ma / 1000.0)
        t_actual_ms = (c_eff_f * (args.vstart - args.vmin) / i_a) * 1000.0
        c_req_eff_f = (i_a * t_save_s) / (args.vstart - args.vmin)

    c_req_nom_uf = (c_req_eff_f / max(0.1, args.derate)) * 1e6

    if t_actual_ms < args.t_save_ms:
        issues.append(
            f"Holdup survival time ({t_actual_ms:.1f} ms) < required save time ({args.t_save_ms:.1f} ms): "
            f"Flash/SD corruption risk on unplug -- increase C_hold >= {c_req_nom_uf:.0f} uF (with {args.derate:.2f} derating)"
        )
    elif t_actual_ms < args.t_save_ms * 1.25:
        warnings.append(f"Tight power-loss holdup margin ({t_actual_ms:.1f} ms vs {args.t_save_ms:.1f} ms; >= 1.25x recommended)")

    if args.c_uf > 470.0:
        warnings.append(f"Large holdup cap ({args.c_uf:.0f} uF): add NTC or soft-start inrush limiter to protect upstream switch/USB port")

    return {
        "passed": len(issues) == 0,
        "results": {
            "mode": args.mode,
            "c_nom_uf": args.c_uf,
            "c_eff_uf": round(args.c_uf * args.derate, 1),
            "t_actual_ms": round(t_actual_ms, 1),
            "t_save_ms": args.t_save_ms,
            "c_req_nom_uf": round(c_req_nom_uf, 1),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Power-loss holdup capacitor & emergency flash/SD write-survival auditor")
    ap.add_argument("--mode", choices=("buck", "ldo"), default="buck", help="Regulator load model (default: buck)")
    ap.add_argument("--vstart", type=float, required=True, help="Rail voltage when power-loss interrupt triggers (V)")
    ap.add_argument("--vmin", type=float, required=True, help="Minimum regulator input voltage before brown-out (V)")
    ap.add_argument("--pload-w", type=float, default=0.5, help="Emergency save-mode load power in W for --mode buck (default: 0.5)")
    ap.add_argument("--iload-ma", type=float, default=50.0, help="Emergency save-mode load current in mA for --mode ldo (default: 50)")
    ap.add_argument("--c-uf", type=float, required=True, help="Nominal holdup capacitance in uF")
    ap.add_argument("--t-save-ms", type=float, default=25.0, help="Required emergency Flash/SD write time in ms (default: 25)")
    ap.add_argument("--derate", type=float, default=0.75, help="Effective capacitance derating factor (0.75=elec, 0.50=MLCC)")
    ap.add_argument("--eff", type=float, default=0.85, help="Buck converter efficiency during brown-out (default: 0.85)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_holdup(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        if r:
            print(
                f"[wdt-calc] {verdict} ({r['mode']}) | C_eff={r['c_eff_uf']}uF -> "
                f"t_hold={r['t_actual_ms']}ms (need {r['t_save_ms']}ms | min C_nom={r['c_req_nom_uf']}uF)"
            )
        else:
            print(f"[wdt-calc] {verdict}")
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
