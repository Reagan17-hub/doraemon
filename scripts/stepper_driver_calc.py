#!/usr/bin/env python3
"""
stepper_driver_calc.py - Stepper Driver (TMC2209/A4988/DRV8825) Vref, Microstep & Thermal Solver (`eda_skill.py stepper-calc`).

Deterministic stepper motor driver sizing for 3D printers, CNC, and robotics boards:
  1. Computes exact current-limit `V_ref` potentiometer setpoint for `tmc2209`, `a4988`, and `drv8825`.
  2. Computes step-pulse frequency `f_step = (rpm / 60) * full_steps * microsteps`, flagging MCU timer
     overhead (> 100 kHz).
  3. Computes dual-coil driver conduction power (`2 * I_rms^2 * R_ds_on_hot`) & junction temperature `T_j`.
  4. Audits motor supply (`V_vm`) bulk electrolytic capacitor voltage rating (`>= 1.5x V_vm`) to survive
     regenerative back-EMF spikes during sudden deceleration.

Usage:
  python scripts/stepper_driver_calc.py --driver tmc2209 --vm 24 --irms-a 1.2 --rpm 300 --microsteps 16 --bulk-cap-v 35
"""
from __future__ import annotations

import argparse
import json
import math

DRIVER_DB = {
    "tmc2209": {"rdson_mohm": 340.0, "max_irms_a": 2.0, "max_vm_v": 29.0, "rth_ja": 38.0},
    "a4988":   {"rdson_mohm": 640.0, "max_irms_a": 1.4, "max_vm_v": 35.0, "rth_ja": 42.0},
    "drv8825": {"rdson_mohm": 400.0, "max_irms_a": 1.75,"max_vm_v": 45.0, "rth_ja": 36.0},
}


def solve_stepper(args: argparse.Namespace) -> dict:
    db = DRIVER_DB[args.driver]
    i_peak = args.irms_a * math.sqrt(2.0)

    if args.driver == "tmc2209":
        # Standard TMC2209 0.11 Ohm sense: Vref = I_rms * 2.5 / 1.77
        vref = args.irms_a * 2.5 / 1.77
    elif args.driver == "a4988":
        vref = i_peak * 8.0 * args.rsense_ohm
    else:  # drv8825: Vref = I_peak * 5 * R_sense (default 0.1 Ohm -> Vref = I_peak / 2)
        vref = i_peak * 5.0 * args.rsense_ohm

    f_step_hz = (args.rpm / 60.0) * args.full_steps * args.microsteps
    # Both H-bridges active simultaneously in sine-wave microstepping (sum of I_a^2 + I_b^2 = I_peak^2 = 2 * I_rms^2)
    rds_hot_ohm = (db["rdson_mohm"] / 1000.0) * 1.35
    p_diss = (i_peak ** 2) * rds_hot_ohm
    tj_c = args.tamb_c + p_diss * db["rth_ja"]
    min_cap_v = round(args.vm * 1.5, 1)

    issues: list[str] = []
    warnings: list[str] = []

    if args.vm > db["max_vm_v"]:
        issues.append(f"Motor bus V_M ({args.vm:.1f}V) exceeds {args.driver.upper()} abs-max ({db['max_vm_v']:.1f}V)")
    if args.irms_a > db["max_irms_a"]:
        issues.append(f"Coil current ({args.irms_a:.2f}A RMS) exceeds {args.driver.upper()} rating ({db['max_irms_a']:.2f}A RMS)")
    if tj_c > 125.0:
        issues.append(f"Driver Tj={tj_c:.1f}C > 125C (P={p_diss:.2f}W): add heatsink + airflow or reduce I_rms")
    elif tj_c > 100.0:
        warnings.append(f"Elevated driver Tj={tj_c:.1f}C: populate aluminum heatsink + 4x4 thermal vias")
    if args.bulk_cap_v is not None and args.bulk_cap_v < min_cap_v:
        issues.append(f"VM bulk capacitor rating ({args.bulk_cap_v:.0f}V) < 1.5x V_M ({min_cap_v:.0f}V): back-EMF spikes will blow cap")
    if f_step_hz > 100000.0:
        warnings.append(f"High step pulse rate ({f_step_hz / 1000.0:.1f} kHz > 100 kHz): use hardware timer/DMA or lower microstepping")

    return {
        "passed": len(issues) == 0,
        "results": {
            "driver": args.driver.upper(),
            "vref_v": round(vref, 3),
            "i_peak_a": round(i_peak, 2),
            "step_freq_khz": round(f_step_hz / 1000.0, 2),
            "p_diss_w": round(p_diss, 2),
            "tj_c": round(tj_c, 1),
            "min_bulk_cap_v": min_cap_v,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Stepper driver Vref, microstep frequency & thermal solver")
    ap.add_argument("--driver", choices=sorted(DRIVER_DB.keys()), default="tmc2209")
    ap.add_argument("--vm", type=float, required=True, help="Motor supply voltage V_M (V)")
    ap.add_argument("--irms-a", type=float, required=True, help="Target coil RMS current (A)")
    ap.add_argument("--rpm", type=float, default=180.0, help="Target motor RPM")
    ap.add_argument("--full-steps", type=int, default=200, help="Full steps per revolution (default: 200 = 1.8 deg)")
    ap.add_argument("--microsteps", type=int, default=16, help="Microstepping divisor (default: 16)")
    ap.add_argument("--rsense-ohm", type=float, default=0.1, help="Sense resistor for A4988/DRV8825 (Ohm)")
    ap.add_argument("--bulk-cap-v", type=float, default=None, help="Optional VM electrolytic bulk cap voltage rating (V)")
    ap.add_argument("--tamb-c", type=float, default=25.0, help="Ambient temperature (C)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_stepper(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[stepper-calc] {verdict} | {r['driver']} {args.vm}V {args.irms_a}A_rms | "
            f"Vref={r['vref_v']}V | f_step={r['step_freq_khz']}kHz | P={r['p_diss_w']}W (Tj={r['tj_c']}C) | Cap>={r['min_bulk_cap_v']}V"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
