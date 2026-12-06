#!/usr/bin/env python3
"""
pcb_copper_weight_calc.py - 1oz vs 2oz PCB Copper Trace IR-Drop & Thermal Loss Comparator (`eda_skill.py cu-calc`).

Compares 1oz (35 um) vs 2oz (70 um) copper weight for high-current power traces on FR-4:
  - Computes hot copper resistance (rho @ 60C = 1.99e-5 Ohm*mm), DC voltage drop (mV & % of rail),
    and trace ohmic power dissipation (W).
  - Audits the selected `--copper-oz` against `--max-drop-pct` (default 2.0%), recommending when
    upgrading to 2oz copper or widening the trace is required.

Usage:
  python scripts/pcb_copper_weight_calc.py --vrail 5.0 --current-a 4.0 --length-mm 80 --width-mm 1.5 --copper-oz 1
"""
from __future__ import annotations

import argparse
import json


def _eval_cu(oz: float, length_mm: float, width_mm: float, current_a: float, vrail: float) -> dict:
    thick_mm = oz * 0.0348
    area_mm2 = max(1e-6, width_mm * thick_mm)
    # Copper resistivity at ~60C operating temp: 1.99e-5 Ohm*mm
    r_ohm = 1.99e-5 * length_mm / area_mm2
    v_drop = current_a * r_ohm
    drop_pct = (v_drop / max(0.1, vrail)) * 100.0
    p_loss = (current_a ** 2) * r_ohm
    return {
        "copper_oz": oz,
        "r_mohm": round(r_ohm * 1000.0, 2),
        "v_drop_mv": round(v_drop * 1000.0, 1),
        "drop_pct": round(drop_pct, 2),
        "p_loss_w": round(p_loss, 3),
    }


def solve_cu(args: argparse.Namespace) -> dict:
    c1 = _eval_cu(1.0, args.length_mm, args.width_mm, args.current_a, args.vrail)
    c2 = _eval_cu(2.0, args.length_mm, args.width_mm, args.current_a, args.vrail)
    sel = c2 if args.copper_oz >= 2.0 else c1

    issues: list[str] = []
    warnings: list[str] = []

    if sel["drop_pct"] > args.max_drop_pct:
        issues.append(
            f"{args.copper_oz:.0f}oz trace ({args.width_mm}mm x {args.length_mm}mm @ {args.current_a}A) drops {sel['v_drop_mv']}mV "
            f"({sel['drop_pct']}% > {args.max_drop_pct}% limit): widen trace or upgrade to 2oz ({c2['drop_pct']}%)"
        )
    elif sel["drop_pct"] > args.max_drop_pct * 0.75:
        warnings.append(f"Trace IR-drop ({sel['drop_pct']}%) is close to {args.max_drop_pct}% ceiling")

    return {
        "passed": len(issues) == 0,
        "selected": sel,
        "compare_1oz": c1,
        "compare_2oz": c2,
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="1oz vs 2oz PCB copper trace IR-drop & ohmic loss comparator")
    ap.add_argument("--vrail", type=float, required=True, help="Nominal rail voltage (V)")
    ap.add_argument("--current-a", type=float, required=True, help="Continuous trace current (A)")
    ap.add_argument("--length-mm", type=float, required=True, help="One-way trace length (mm)")
    ap.add_argument("--width-mm", type=float, required=True, help="Trace width (mm)")
    ap.add_argument("--copper-oz", type=float, default=1.0, choices=(1.0, 2.0), help="Selected PCB copper weight (1 or 2 oz)")
    ap.add_argument("--max-drop-pct", type=float, default=2.0, help="Max allowed voltage drop %% of rail (default: 2.0)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_cu(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        c1, c2 = res["compare_1oz"], res["compare_2oz"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[cu-calc] {verdict} | {args.width_mm}mm x {args.length_mm}mm @ {args.current_a}A/{args.vrail}V | "
            f"1oz: {c1['v_drop_mv']}mV ({c1['drop_pct']}%, {c1['p_loss_w']}W) vs "
            f"2oz: {c2['v_drop_mv']}mV ({c2['drop_pct']}%, {c2['p_loss_w']}W)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
