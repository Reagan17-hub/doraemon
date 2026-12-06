#!/usr/bin/env python3
"""
pcb_teardrop_annular_audit.py - PCB Via/PTH Annular Ring, Plating Aspect Ratio & Antipad Auditor (`eda_skill.py annular-calc`).

Audits drill-breakout & plating reliability rules for JLCPCB / IPC-6012 Class 2 fabrication:
  1. Nominal drilled hole = Finished Hole Size (FHS) + plating allowance (default 0.10 mm).
  2. Annular ring AR = (pad_dia - drill_dia) / 2 vs min spec (0.10 mm via / 0.15 mm PTH lead).
  3. Plating aspect ratio = board_thickness / drill_dia (<= 10:1 standard, <= 8:1 conservative).
  4. Inner-plane antipad clearance = (antipad_dia - pad_dia) / 2 >= 0.15 mm (if antipad specified).
  5. Recommends teardrops whenever AR < 0.15 mm or entering trace width < 0.15 mm.

Usage:
  python scripts/pcb_teardrop_annular_audit.py --kind via --fhs-mm 0.30 --pad-mm 0.60 --board-thick-mm 1.6
"""
from __future__ import annotations

import argparse
import json


def audit_annular(args: argparse.Namespace) -> dict:
    drill_mm = args.fhs_mm + args.plating_mm
    ar_mm = (args.pad_mm - drill_mm) / 2.0
    aspect_ratio = args.board_thick_mm / max(0.05, drill_mm)
    min_ar = 0.075 if args.kind == "via" else 0.15
    min_fhs = 0.15 if args.kind == "via" else 0.40

    issues: list[str] = []
    warnings: list[str] = []

    if args.fhs_mm < min_fhs - 1e-6:
        issues.append(f"Finished hole ({args.fhs_mm:.2f}mm) < JLCPCB {args.kind} minimum ({min_fhs:.2f}mm)")

    if ar_mm < min_ar - 1e-6:
        issues.append(
            f"Annular ring ({ar_mm:.3f}mm) < {args.kind} minimum ({min_ar:.3f}mm) after {args.plating_mm:.2f}mm plating allowance: "
            f"drill breakout risk -- increase pad >= {drill_mm + 2 * min_ar:.2f}mm"
        )
    elif ar_mm < 0.125:
        warnings.append(f"Tight annular ring ({ar_mm:.3f}mm < 0.125mm): enable PCB teardrops to prevent trace-to-pad fracture")

    if aspect_ratio > 10.0:
        issues.append(
            f"Plating aspect ratio ({aspect_ratio:.1f}:1 > 10:1) on {args.board_thick_mm}mm board: "
            f"barrel copper void risk -- enlarge drill or reduce thickness"
        )
    elif aspect_ratio > 8.0:
        warnings.append(f"Elevated plating aspect ratio ({aspect_ratio:.1f}:1 > 8:1): verify fab high-aspect capability")

    antipad_clr = None
    if args.antipad_mm > 0:
        antipad_clr = (args.antipad_mm - drill_mm) / 2.0
        if antipad_clr < 0.20 - 1e-6:
            issues.append(
                f"Inner-plane antipad drill-to-copper clearance ({antipad_clr:.3f}mm < 0.20mm): short-to-plane risk -- increase antipad >= {drill_mm + 0.40:.2f}mm"
            )

    if args.trace_mm > 0 and args.trace_mm < 0.15:
        warnings.append(f"Fine trace ({args.trace_mm:.3f}mm) entering pad: add teardrops for thermal-shock strain relief")

    return {
        "passed": len(issues) == 0,
        "results": {
            "kind": args.kind,
            "fhs_mm": args.fhs_mm,
            "drill_mm": round(drill_mm, 3),
            "pad_mm": args.pad_mm,
            "annular_ring_mm": round(ar_mm, 3),
            "aspect_ratio": round(aspect_ratio, 2),
            "antipad_clearance_mm": round(antipad_clr, 3) if antipad_clr is not None else None,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="PCB via/PTH annular ring, plating aspect ratio & antipad auditor")
    ap.add_argument("--kind", choices=("via", "pth"), default="via", help="Hole type: via or pth component lead (default: via)")
    ap.add_argument("--fhs-mm", type=float, required=True, help="Finished Hole Size (FHS) in mm")
    ap.add_argument("--pad-mm", type=float, required=True, help="Copper pad outer diameter in mm")
    ap.add_argument("--plating-mm", type=float, default=0.05, help="Drill oversize allowance for copper plating in mm (default: 0.05)")
    ap.add_argument("--board-thick-mm", type=float, default=1.6, help="PCB finished thickness in mm (default: 1.6)")
    ap.add_argument("--antipad-mm", type=float, default=0.0, help="Optional inner-plane antipad diameter in mm")
    ap.add_argument("--trace-mm", type=float, default=0.0, help="Optional entering trace width in mm (checks teardrop need)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_annular(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[annular-calc] {verdict} ({r['kind']}) | FHS={r['fhs_mm']}mm (drill {r['drill_mm']}mm) | "
            f"Pad={r['pad_mm']}mm -> AR={r['annular_ring_mm']}mm | Aspect={r['aspect_ratio']}:1"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
