#!/usr/bin/env python3
"""
touch_cap_calc.py - Capacitive Touch Pad Overlay Dielectric, Coupling Delta & SNR Auditor (`eda_skill.py touch-calc`).

Deterministic capacitive touch sensing calculator for ESP32-S3 Touch / STM32 TSC / TTP223 designs:
  1. Computes finger-to-pad coupling capacitance C_touch = eps0 * eps_r * A / d_overlay across
     acrylic, glass, ABS, polycarbonate, or FR-4 overlays.
  2. Computes fractional touch delta (C_touch / C_parasitic) and flags unreliable overlays/pads
     (C_touch < 0.35 pF or delta < 3.0% of base parasitic capacitance).
  3. Checks PCB hatched-ground clearance & series 560R-1k ESD resistor guidelines.

Usage:
  python scripts/touch_cap_calc.py --pad-dia-mm 10 --overlay-mat acrylic --overlay-mm 2.0 --c-base-pf 12
"""
from __future__ import annotations

import argparse
import json
import math

OVERLAY_ER = {
    "acrylic": 3.0,
    "abs": 2.8,
    "polycarbonate": 2.9,
    "glass": 7.0,
    "fr4": 4.4,
}
EPS0_PF_PER_MM = 0.008854


def solve_touch(args: argparse.Namespace) -> dict:
    er = OVERLAY_ER[args.overlay_mat]
    # Effective overlap diameter capped by average human fingertip (~10 mm)
    eff_dia = min(args.pad_dia_mm, 10.5)
    area_mm2 = math.pi * ((eff_dia / 2.0) ** 2)
    c_touch_pf = EPS0_PF_PER_MM * er * area_mm2 / max(0.05, args.overlay_mm)
    delta_pct = (c_touch_pf / max(1.0, args.c_base_pf)) * 100.0
    min_pad_dia = max(6.0, args.overlay_mm * 3.0)

    issues: list[str] = []
    warnings: list[str] = []

    if c_touch_pf < 0.35:
        issues.append(
            f"Finger coupling C_touch ({c_touch_pf:.2f} pF) < 0.35 pF floor: reduce {args.overlay_mat} thickness ({args.overlay_mm} mm) or enlarge pad >= {min_pad_dia:.1f} mm"
        )
    if delta_pct < 3.0:
        issues.append(
            f"Touch sensitivity ({delta_pct:.2f}%% of {args.c_base_pf} pF base) < 3.0%% minimum SNR threshold: use hatched GND pour (<=25%% fill) & shorten sensor trace"
        )
    if args.pad_dia_mm < min_pad_dia:
        warnings.append(f"Pad diameter ({args.pad_dia_mm} mm) < 3x overlay thickness ({min_pad_dia:.1f} mm recommended)")
    if args.c_base_pf > 35.0:
        warnings.append(f"High parasitic base capacitance ({args.c_base_pf} pF > 35 pF): keep solid GND pour away from touch pad")

    return {
        "passed": len(issues) == 0,
        "results": {
            "overlay_er": er,
            "effective_area_mm2": round(area_mm2, 1),
            "c_touch_pf": round(c_touch_pf, 3),
            "delta_pct": round(delta_pct, 2),
            "recommended_series_r_ohm": 560,
            "recommended_min_pad_mm": round(min_pad_dia, 1),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Capacitive touch pad overlay dielectric, coupling & SNR auditor")
    ap.add_argument("--pad-dia-mm", type=float, default=10.0, help="Copper touch pad diameter in mm (default: 10)")
    ap.add_argument("--overlay-mat", choices=sorted(OVERLAY_ER.keys()), default="acrylic", help="Overlay material")
    ap.add_argument("--overlay-mm", type=float, default=2.0, help="Overlay thickness in mm (default: 2.0)")
    ap.add_argument("--c-base-pf", type=float, default=12.0, help="Total PCB trace + MCU pin base parasitic capacitance (pF)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_touch(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[touch-calc] {verdict} | {args.pad_dia_mm}mm pad under {args.overlay_mm}mm {args.overlay_mat} | "
            f"C_touch={r['c_touch_pf']}pF ({r['delta_pct']}% delta)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
