#!/usr/bin/env python3
"""
pcb_testpoint_density_audit.py - ICT / Flying-Probe Test-Point Pad, Pitch, Tall-Part Shadow & Edge Auditor (`eda_skill.py tp-dfm`).

Prevents factory PCBA bed-of-nails & flying-probe test failures:
  1. Checks test-point pad diameter (>= 0.80 mm flying-probe, >= 1.00 mm ICT pogo-pin).
  2. Checks TP-to-TP center pitch (>= 1.27 mm flying-probe, >= 2.54 mm standard 100-mil ICT fixture).
  3. Checks clearance from tall adjacent component (clearance >= max(1.0 mm, 0.35 * comp_height) to avoid probe-barrel collision).
  4. Checks board-edge clamp clearance >= 3.0 mm.

Usage:
  python scripts/pcb_testpoint_density_audit.py --mode ict --pad-mm 1.0 --pitch-mm 2.54 --edge-mm 3.5 --near-comp-h-mm 5.0 --near-comp-clr-mm 2.0
"""
from __future__ import annotations

import argparse
import json


def audit_tp_dfm(args: argparse.Namespace) -> dict:
    min_pad = 1.00 if args.mode == "ict" else 0.80
    min_pitch = 2.54 if args.mode == "ict" else 1.27
    min_comp_clr = max(1.0, 0.35 * args.near_comp_h_mm) if args.near_comp_h_mm > 0 else 0.80

    issues: list[str] = []
    warnings: list[str] = []

    if args.pad_mm < min_pad - 1e-6:
        issues.append(
            f"Test-point pad ({args.pad_mm:.2f}mm) < {args.mode.upper()} minimum ({min_pad:.2f}mm): probe miss / open-contact risk"
        )
    if args.pitch_mm < min_pitch - 1e-6:
        issues.append(
            f"Test-point pitch ({args.pitch_mm:.2f}mm) < {args.mode.upper()} minimum ({min_pitch:.2f}mm): "
            f"probe receptacles collide -- spread TPs or switch to flying-probe"
        )
    if args.edge_mm < 3.0 - 1e-6:
        issues.append(
            f"Test-point edge clearance ({args.edge_mm:.2f}mm) < 3.0mm fixture rail keepout: inaccessible when clamped"
        )
    if args.near_comp_clr_mm < min_comp_clr - 1e-6:
        issues.append(
            f"Clearance to {args.near_comp_h_mm:.1f}mm tall component ({args.near_comp_clr_mm:.2f}mm) < {min_comp_clr:.2f}mm shadow keepout: "
            f"probe barrel collision risk"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "mode": args.mode,
            "pad_mm": args.pad_mm,
            "pitch_mm": args.pitch_mm,
            "edge_mm": args.edge_mm,
            "min_comp_clr_mm": round(min_comp_clr, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="ICT / flying-probe test-point pad, pitch, tall-part shadow & edge DFM auditor")
    ap.add_argument("--mode", choices=("ict", "flying-probe"), default="ict", help="Factory test method (default: ict)")
    ap.add_argument("--pad-mm", type=float, required=True, help="Exposed test-point pad diameter in mm")
    ap.add_argument("--pitch-mm", type=float, required=True, help="Center-to-center pitch between adjacent test points in mm")
    ap.add_argument("--edge-mm", type=float, default=3.5, help="Distance from TP center to board edge in mm (default: 3.5)")
    ap.add_argument("--near-comp-h-mm", type=float, default=2.0, help="Height of nearest adjacent component in mm (default: 2.0)")
    ap.add_argument("--near-comp-clr-mm", type=float, default=1.5, help="Edge clearance from TP pad to nearest component in mm (default: 1.5)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_tp_dfm(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[tp-dfm] {verdict} ({r['mode']}) | pad={r['pad_mm']}mm | pitch={r['pitch_mm']}mm | "
            f"edge={r['edge_mm']}mm | min_comp_clr={r['min_comp_clr_mm']}mm"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
