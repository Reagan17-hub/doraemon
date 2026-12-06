#!/usr/bin/env python3
"""
pcb_return_path_audit.py - High-Speed Signal Return-Path Split-Plane & Stitching-Via EMI Auditor (`eda_skill.py ret-path`).

Catches the #1 EMC/EMI failure on 2L/4L PCBs (signals crossing GND plane splits or missing GND stitching vias):
  1. Computes signal knee frequency f_knee = 500 / t_r_ns (MHz) and FR-4 lambda/20 slot-radiator ceiling.
  2. Estimates return-path detour loop inductance (~0.85 nH/mm) and ground-bounce voltage if dI is provided.
  3. Flags hard FAIL when return detour exceeds lambda/20 (efficient EMI slot radiator) or max loop inductance.

Usage:
  python scripts/pcb_return_path_audit.py --tr-ns 2.0 --detour-mm 3.0 --max-loop-nh 5.0
"""
from __future__ import annotations

import argparse
import json


def audit_return_path(args: argparse.Namespace) -> dict:
    f_knee_mhz = args.freq_mhz if args.freq_mhz > 0 else (500.0 / max(0.05, args.tr_ns))
    # FR-4 propagation velocity ~150 mm/ns = 150,000 mm * MHz
    lambda_mm = 150000.0 / max(1.0, f_knee_mhz)
    lambda_20_mm = lambda_mm / 20.0

    # Uncoupled return-path detour inductance ~0.85 nH/mm
    l_loop_nh = args.detour_mm * 0.85
    v_bounce_mv = (l_loop_nh * args.di_ma) / max(0.05, args.tr_ns) if args.di_ma > 0 else 0.0

    issues: list[str] = []
    warnings: list[str] = []

    if args.detour_mm > lambda_20_mm:
        issues.append(
            f"Return-path detour ({args.detour_mm:.1f}mm) > lambda/20 ({lambda_20_mm:.1f}mm @ {f_knee_mhz:.0f}MHz): "
            f"acts as an EMI slot antenna -- route over solid GND or place GND stitching via <= {min(lambda_20_mm, 3.0):.1f}mm away"
        )
    if l_loop_nh > args.max_loop_nh:
        issues.append(
            f"Return-loop parasitic inductance ({l_loop_nh:.2f} nH > {args.max_loop_nh:.1f} nH ceiling): "
            f"severe SI ringing & ground bounce -- shorten return detour <= {args.max_loop_nh / 0.85:.1f}mm"
        )
    elif l_loop_nh > args.max_loop_nh * 0.75:
        warnings.append(f"Elevated return-loop inductance ({l_loop_nh:.2f} nH): add adjacent GND stitching via at layer transition")

    if v_bounce_mv > 200.0:
        warnings.append(f"Estimated inductive ground bounce ({v_bounce_mv:.0f} mV at dI={args.di_ma}mA): may corrupt logic thresholds")

    return {
        "passed": len(issues) == 0,
        "results": {
            "f_knee_mhz": round(f_knee_mhz, 1),
            "lambda_20_mm": round(lambda_20_mm, 1),
            "detour_mm": args.detour_mm,
            "l_loop_nh": round(l_loop_nh, 2),
            "v_bounce_mv": round(v_bounce_mv, 1),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="High-speed return-path split-plane detour & stitching-via EMI auditor")
    ap.add_argument("--tr-ns", type=float, default=2.0, help="Signal 10-90%% rise time in ns (default: 2.0)")
    ap.add_argument("--freq-mhz", type=float, default=0.0, help="Optional explicit harmonic frequency in MHz (overrides f_knee)")
    ap.add_argument("--detour-mm", type=float, required=True, help="Return-path detour or distance to nearest GND stitching via in mm")
    ap.add_argument("--max-loop-nh", type=float, default=5.0, help="Max allowed return-loop inductance in nH (default: 5.0)")
    ap.add_argument("--di-ma", type=float, default=0.0, help="Optional switched edge current in mA for ground-bounce check")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_return_path(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[ret-path] {verdict} | f_knee={r['f_knee_mhz']}MHz (lambda/20={r['lambda_20_mm']}mm) | "
            f"detour={r['detour_mm']}mm -> L_loop={r['l_loop_nh']}nH"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
