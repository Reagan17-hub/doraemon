#!/usr/bin/env python3
"""
fuse_inrush_calc.py - PPTC Polyfuse Thermal Derating & Hot-Plug Inrush Auditor (`eda_skill.py fuse-calc`).

Catches two of the most common field failures on USB-C and DC-powered boards:
  1. PPTC Nuisance Tripping at Elevated Enclosure Temperatures:
     Standard polymer PPTC polyfuses derate ~0.7%/C above 20C (at 60C, I_hold drops to ~72% of 20C rating!).
     Audits derated I_hold(T_amb) >= 1.15 * I_load_max and verifies fault source can exceed I_trip.
  2. USB-IF / Hot-Plug Bulk-Capacitance Inrush Overload:
     Computes peak inrush current (V_in / R_path), stored energy (0.5 * C * V^2), and flags USB VBUS
     bulk capacitance > 10 uF without a soft-start / current-limited load switch (`--soft-start`).

Usage:
  python scripts/fuse_inrush_calc.py --vin 5.0 --iload-max-a 0.55 --ihold-20c-a 1.1 --itrip-20c-a 2.2 --tamb-c 55 --bulk-uf 10 --usb-vbus
  python scripts/fuse_inrush_calc.py --vin 24.0 --iload-max-a 1.5 --ihold-20c-a 2.0 --itrip-20c-a 4.0 --tamb-c 60 --bulk-uf 220 --path-mohm 250
"""
from __future__ import annotations

import argparse
import json


def audit_fuse_inrush(args: argparse.Namespace) -> dict:
    # Conservative PPTC linear thermal derating: ~0.7% per degC above 20C (clamped at 0.35x)
    delta_t = max(0.0, args.tamb_c - 20.0)
    derate_factor = max(0.35, 1.0 - 0.007 * delta_t)
    ihold_derated = args.ihold_20c_a * derate_factor
    itrip_derated = args.itrip_20c_a * derate_factor
    hold_margin = (ihold_derated / args.iload_max_a) if args.iload_max_a > 0 else float("inf")

    r_ohm = max(0.01, args.path_mohm / 1000.0)
    i_inrush_peak = args.vin / r_ohm
    energy_mj = 0.5 * (args.bulk_uf * 1e-6) * (args.vin ** 2) * 1e3
    tau_ms = r_ohm * (args.bulk_uf * 1e-6) * 1e3

    issues: list[str] = []
    warnings: list[str] = []

    if ihold_derated < args.iload_max_a:
        issues.append(
            f"PPTC will nuisance-trip at {args.tamb_c:.0f}C: derated I_hold ({ihold_derated:.2f}A) < I_load_max ({args.iload_max_a:.2f}A); upsize 20C I_hold >= {args.iload_max_a * 1.2 / derate_factor:.2f}A"
        )
    elif hold_margin < 1.15:
        warnings.append(
            f"Tight PPTC thermal margin at {args.tamb_c:.0f}C: derated I_hold ({ihold_derated:.2f}A) is only {hold_margin:.2f}x I_load_max (recommend >= 1.15x)"
        )

    if args.source_max_a is not None and args.source_max_a < itrip_derated:
        warnings.append(
            f"Supply current limit ({args.source_max_a:.2f}A) < PPTC I_trip ({itrip_derated:.2f}A): supply folds back before PPTC trips"
        )

    if args.usb_vbus and args.bulk_uf > 10.0 and not args.soft_start:
        issues.append(
            f"USB-IF violation: bare VBUS bulk capacitance {args.bulk_uf:.1f} uF > 10.0 uF ceiling without soft-start load switch (add SY6280/TPS2553 or pass --soft-start)"
        )

    if i_inrush_peak > args.max_inrush_a and not args.soft_start:
        issues.append(
            f"Hot-plug inrush peak {i_inrush_peak:.1f}A exceeds ceiling ({args.max_inrush_a:.1f}A) across {args.path_mohm:.0f} mOhm path: add NTC/soft-start FET"
        )

    return {
        "passed": len(issues) == 0,
        "inputs": {
            "vin_v": args.vin,
            "iload_max_a": args.iload_max_a,
            "ihold_20c_a": args.ihold_20c_a,
            "itrip_20c_a": args.itrip_20c_a,
            "tamb_c": args.tamb_c,
            "bulk_uf": args.bulk_uf,
            "path_mohm": args.path_mohm,
            "usb_vbus": args.usb_vbus,
            "soft_start": args.soft_start,
        },
        "results": {
            "derate_factor": round(derate_factor, 3),
            "ihold_derated_a": round(ihold_derated, 3),
            "itrip_derated_a": round(itrip_derated, 3),
            "hold_margin_x": round(hold_margin, 2),
            "inrush_peak_a": round(i_inrush_peak, 2),
            "inrush_energy_mj": round(energy_mj, 3),
            "rc_tau_ms": round(tau_ms, 3),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="PPTC polyfuse thermal derating & hot-plug inrush auditor")
    ap.add_argument("--vin", type=float, required=True, help="Nominal input voltage (V)")
    ap.add_argument("--iload-max-a", type=float, required=True, help="Continuous max load current (A)")
    ap.add_argument("--ihold-20c-a", type=float, required=True, help="PPTC 20C rated hold current I_hold (A)")
    ap.add_argument("--itrip-20c-a", type=float, default=None, help="PPTC 20C trip current I_trip (default: 2x I_hold)")
    ap.add_argument("--tamb-c", type=float, default=50.0, help="Worst-case internal enclosure ambient temp (C, default: 50)")
    ap.add_argument("--bulk-uf", type=float, default=10.0, help="Total downstream input bulk capacitance (uF, default: 10)")
    ap.add_argument("--path-mohm", type=float, default=350.0, help="Input cable + connector + PPTC + ESR series resistance (mOhm, default: 350)")
    ap.add_argument("--max-inrush-a", type=float, default=25.0, help="Max allowed hot-plug inrush peak current (A, default: 25)")
    ap.add_argument("--source-max-a", type=float, default=None, help="Optional upstream PSU short-circuit current limit (A)")
    ap.add_argument("--usb-vbus", action="store_true", help="Enforce USB-IF 10 uF max bare VBUS capacitance rule")
    ap.add_argument("--soft-start", action="store_true", help="Confirm soft-start / current-limited load switch is populated")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.itrip_20c_a is None:
        args.itrip_20c_a = args.ihold_20c_a * 2.0

    res = audit_fuse_inrush(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[fuse-calc] {verdict} | Vin={args.vin}V @ {args.tamb_c}C | "
            f"Ihold_derated={r['ihold_derated_a']}A ({r['hold_margin_x']}x load) | "
            f"Inrush={r['inrush_peak_a']}A ({r['inrush_energy_mj']} mJ, C={args.bulk_uf}uF)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
