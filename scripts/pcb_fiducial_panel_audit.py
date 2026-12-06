#!/usr/bin/env python3
"""
pcb_fiducial_panel_audit.py - SMT Optical Fiducial Geometry, Non-Collinearity & Conveyor Clearance Auditor (`eda_skill.py smt-fid`).

Audits JLCPCB / pick-and-place optical fiducial placement rules:
  1. Fiducial Count >= 3 and Non-Collinear Triangle Area (prevents 180-deg flipped-board vision errors).
  2. Copper Pad Diameter (`0.9..1.2 mm`, standard `1.0 mm`) & Soldermask Opening (`>= 2.0x` copper dia).
  3. Conveyor Clamp Edge Clearance (`>= 3.8 mm` from board/panel edge).

Usage:
  python scripts/pcb_fiducial_panel_audit.py --board-w 70 --board-h 50 --fids "5,5;65,5;5,45" --pad-mm 1.0 --mask-mm 2.0
"""
from __future__ import annotations

import argparse
import json


def _parse_fids(raw: str) -> list[tuple[float, float]]:
    out = []
    for tok in raw.split(";"):
        tok = tok.strip()
        if not tok:
            continue
        x_s, y_s = tok.split(",", 1)
        out.append((float(x_s.strip()), float(y_s.strip())))
    return out


def audit_fiducials(args: argparse.Namespace) -> dict:
    fids = _parse_fids(args.fids)
    issues: list[str] = []
    warnings: list[str] = []

    if len(fids) < 3:
        issues.append(f"Only {len(fids)} SMT fiducials declared (require >= 3 asymmetric fiducials for rotation & stretch calibration)")

    if not (0.9 <= args.pad_mm <= 1.2):
        issues.append(f"Fiducial copper pad ({args.pad_mm} mm) outside standard JLCPCB optical range (0.9..1.2 mm; use 1.0 mm)")
    if args.mask_mm < args.pad_mm * 2.0 - 1e-6:
        issues.append(f"Fiducial soldermask opening ({args.mask_mm} mm) < 2.0x copper pad ({args.pad_mm * 2.0:.2f} mm): camera contrast failure")

    for idx, (x, y) in enumerate(fids, 1):
        edge_d = min(x, y, args.board_w - x, args.board_h - y)
        if edge_d < args.edge_min_mm - 1e-6:
            issues.append(
                f"Fiducial F{idx} ({x}, {y}) mm is {edge_d:.2f} mm from board edge (< {args.edge_min_mm:.1f} mm SMT conveyor clamp clearance)"
            )

    tri_area = 0.0
    if len(fids) >= 3:
        (x1, y1), (x2, y2), (x3, y3) = fids[0], fids[1], fids[2]
        tri_area = 0.5 * abs(x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
        if tri_area < 25.0:
            issues.append(f"Fiducials are nearly collinear (triangle area={tri_area:.1f} mm^2 < 25 mm^2): place across opposite corners")

    return {
        "passed": len(issues) == 0,
        "results": {
            "fiducial_count": len(fids),
            "triangle_area_mm2": round(tri_area, 1),
            "pad_mm": args.pad_mm,
            "mask_mm": args.mask_mm,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="SMT optical fiducial geometry, non-collinearity & edge clearance auditor")
    ap.add_argument("--board-w", type=float, required=True, help="Board/panel width in mm")
    ap.add_argument("--board-h", type=float, required=True, help="Board/panel height in mm")
    ap.add_argument("--fids", required=True, help="Semicolon-separated x,y coordinates in mm (e.g. '5,5;65,5;5,45')")
    ap.add_argument("--pad-mm", type=float, default=1.0, help="Copper fiducial diameter in mm (default: 1.0)")
    ap.add_argument("--mask-mm", type=float, default=2.0, help="Soldermask clearance opening diameter in mm (default: 2.0)")
    ap.add_argument("--edge-min-mm", type=float, default=3.8, help="Min distance from board/rail edge in mm (default: 3.8)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_fiducials(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[smt-fid] {verdict} | {r['fiducial_count']} fids | area={r['triangle_area_mm2']}mm^2 | "
            f"pad={r['pad_mm']}mm / mask={r['mask_mm']}mm"
        )
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
