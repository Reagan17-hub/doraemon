#!/usr/bin/env python3
"""
pcb_castellated_hole_audit.py - Castellated Module (Stamp-Hole) Half-Hole Drill, Annular Ring & Pitch DFM Auditor (`eda_skill.py stamp-hole`).

Audits JLCPCB / PCB-fab castellated half-hole rules for RF / MCU / sensor sub-modules:
  1. Finished half-hole diameter >= 0.60 mm (0.80 mm recommended so routing bit doesn't tear plating).
  2. Copper annular ring around half-hole = (pad_width - hole_dia) / 2 >= 0.25 mm (prevents barrel delamination).
  3. Pad-to-pad copper gap = pitch - pad_width >= 0.30 mm (prevents routing-burr shorting between castellations).
  4. Recommends ENIG surface finish over HASL to avoid solder-bump bridging across half-holes.

Usage:
  python scripts/pcb_castellated_hole_audit.py --pitch-mm 2.0 --hole-mm 0.80 --pad-w-mm 1.40 --finish enig
"""
from __future__ import annotations

import argparse
import json


def audit_castellated(args: argparse.Namespace) -> dict:
    ar_mm = (args.pad_w_mm - args.hole_mm) / 2.0
    gap_mm = args.pitch_mm - args.pad_w_mm

    issues: list[str] = []
    warnings: list[str] = []

    if args.hole_mm < 0.60 - 1e-6:
        issues.append(
            f"Castellated half-hole diameter ({args.hole_mm:.2f}mm) < JLCPCB 0.60mm minimum: plating tear-out risk -- use >= 0.60mm (0.80mm ideal)"
        )
    elif args.hole_mm < 0.75 - 1e-6:
        warnings.append(f"Small castellated hole ({args.hole_mm:.2f}mm < 0.80mm): verify fab castellated-hole surcharge & yield")

    if ar_mm < 0.25 - 1e-6:
        issues.append(
            f"Castellated copper annular ring ({ar_mm:.3f}mm) < 0.25mm minimum: routing bit will peel pad -- increase pad_w >= {args.hole_mm + 0.50:.2f}mm"
        )

    if gap_mm < 0.30 - 1e-6:
        issues.append(
            f"Copper gap between adjacent castellated pads ({gap_mm:.3f}mm) < 0.30mm minimum: copper-burr short risk -- widen pitch or narrow pad"
        )

    if args.finish in ("hasl", "leadfree-hasl"):
        warnings.append("HASL on castellated holes can leave uneven solder lumps; ENIG is strongly recommended for flush module mounting")

    return {
        "passed": len(issues) == 0,
        "results": {
            "pitch_mm": args.pitch_mm,
            "hole_mm": args.hole_mm,
            "pad_w_mm": args.pad_w_mm,
            "annular_ring_mm": round(ar_mm, 3),
            "pad_gap_mm": round(gap_mm, 3),
            "finish": args.finish,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Castellated module (stamp-hole) half-hole drill, annular ring & pitch DFM auditor")
    ap.add_argument("--pitch-mm", type=float, required=True, help="Castellated pad center-to-center pitch in mm (e.g. 1.27, 2.0, 2.54)")
    ap.add_argument("--hole-mm", type=float, required=True, help="Half-hole finished drill diameter in mm (JLCPCB min: 0.60)")
    ap.add_argument("--pad-w-mm", type=float, required=True, help="Castellated copper pad width in mm")
    ap.add_argument("--finish", choices=("enig", "hasl", "leadfree-hasl", "osp"), default="enig", help="PCB surface finish (default: enig)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_castellated(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[stamp-hole] {verdict} ({r['finish']}) | pitch={r['pitch_mm']}mm, hole={r['hole_mm']}mm, pad={r['pad_w_mm']}mm -> "
            f"AR={r['annular_ring_mm']}mm, gap={r['pad_gap_mm']}mm"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
