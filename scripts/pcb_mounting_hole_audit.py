#!/usr/bin/env python3
"""
pcb_mounting_hole_audit.py - Metric M2/M2.5/M3/M4 Mounting-Hole Drill, Head Keepout & Edge-Strength Auditor (`eda_skill.py mount-hole`).

Prevents screw-head shorting, crushed SMD passives, and cracked FR-4 PCB corners:
  1. Checks drill clearance fit against ISO metric screw sizes (M2, M2.5, M3, M4).
  2. Checks component & copper keepout diameter >= screw/standoff head OD + 0.8 mm margin.
  3. Checks FR-4 edge web = (center_to_edge - drill / 2) >= max(1.5 mm, board_thick) to prevent cracking when torqued.

Usage:
  python scripts/pcb_mounting_hole_audit.py --screw M3 --drill-mm 3.2 --keepout-dia-mm 7.0 --edge-center-mm 4.0 --board-thick-mm 1.6
"""
from __future__ import annotations

import argparse
import json


SCREW_SPECS = {
    "M2":   {"nom": 2.0, "min_drill": 2.15, "rec_drill": 2.2, "head_od": 4.2},
    "M2.5": {"nom": 2.5, "min_drill": 2.65, "rec_drill": 2.7, "head_od": 5.2},
    "M3":   {"nom": 3.0, "min_drill": 3.15, "rec_drill": 3.2, "head_od": 6.0},
    "M4":   {"nom": 4.0, "min_drill": 4.20, "rec_drill": 4.3, "head_od": 7.8},
}


def audit_mounting_hole(args: argparse.Namespace) -> dict:
    spec = SCREW_SPECS[args.screw]
    min_keepout = spec["head_od"] + 0.8
    edge_web_mm = args.edge_center_mm - (args.drill_mm / 2.0)
    min_web_mm = max(1.5, args.board_thick_mm)

    issues: list[str] = []
    warnings: list[str] = []

    if args.drill_mm < spec["min_drill"] - 1e-6:
        issues.append(
            f"{args.screw} mounting drill ({args.drill_mm:.2f}mm) < ISO clearance minimum ({spec['min_drill']:.2f}mm): "
            f"screw will bind/crack PCB -- use {spec['rec_drill']:.1f}mm"
        )
    elif args.drill_mm > spec["nom"] + 0.8:
        warnings.append(f"Oversized {args.screw} drill ({args.drill_mm:.2f}mm): verify screw head still seats cleanly")

    if args.keepout_dia_mm < min_keepout - 1e-6:
        issues.append(
            f"Component/copper keepout diameter ({args.keepout_dia_mm:.2f}mm) < {args.screw} head/standoff clearance ({min_keepout:.2f}mm): "
            f"screw head or washer will crush/short adjacent parts!"
        )

    if edge_web_mm < min_web_mm - 1e-6:
        issues.append(
            f"FR-4 edge web ({edge_web_mm:.2f}mm) < minimum ({min_web_mm:.2f}mm): "
            f"corner fracture risk when tightening -- move hole center >= {min_web_mm + args.drill_mm / 2.0:.2f}mm from edge"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "screw": args.screw,
            "drill_mm": args.drill_mm,
            "keepout_dia_mm": args.keepout_dia_mm,
            "min_keepout_mm": round(min_keepout, 2),
            "edge_web_mm": round(edge_web_mm, 2),
            "min_web_mm": round(min_web_mm, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Metric M2/M2.5/M3/M4 mounting-hole drill, keepout & edge-strength auditor")
    ap.add_argument("--screw", choices=tuple(SCREW_SPECS.keys()), default="M3", help="Metric screw size (default: M3)")
    ap.add_argument("--drill-mm", type=float, required=True, help="Mounting hole drill diameter in mm (e.g. 3.2 for M3)")
    ap.add_argument("--keepout-dia-mm", type=float, required=True, help="Component/copper keepout circle diameter around hole in mm")
    ap.add_argument("--edge-center-mm", type=float, required=True, help="Distance from hole center to nearest board edge in mm")
    ap.add_argument("--board-thick-mm", type=float, default=1.6, help="PCB thickness in mm (default: 1.6)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_mounting_hole(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[mount-hole] {verdict} ({r['screw']}) | drill={r['drill_mm']}mm | "
            f"keepout={r['keepout_dia_mm']}mm (min {r['min_keepout_mm']}mm) | edge_web={r['edge_web_mm']}mm (min {r['min_web_mm']}mm)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
