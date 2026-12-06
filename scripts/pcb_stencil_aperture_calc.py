#!/usr/bin/env python3
"""
pcb_stencil_aperture_calc.py - IPC-7525 SMT Stencil Aperture Area Ratio, Aspect Ratio & Paste Release Auditor (`eda_skill.py stencil-calc`).

Prevents insufficient solder / open joints on fine-pitch 0201, 0402, QFN & BGA pads:
  1. Computes effective aperture dimensions after optional paste reduction percentage.
  2. Computes IPC-7525 Area Ratio = Area / Wall_Area (requires >= 0.66 for clean >80% transfer efficiency).
  3. Computes Aspect Ratio = W / T for rectangular apertures (requires >= 1.5).
  4. Recommends thinner 0.10mm (4 mil) laser-cut / electroformed stencil when 0.12mm fails.

Usage:
  python scripts/pcb_stencil_aperture_calc.py --shape rect --pad-w-mm 0.28 --pad-l-mm 0.80 --stencil-mm 0.12
  python scripts/pcb_stencil_aperture_calc.py --shape circle --pad-w-mm 0.35 --stencil-mm 0.10
"""
from __future__ import annotations

import argparse
import json
import math


def audit_stencil(args: argparse.Namespace) -> dict:
    scale = math.sqrt(max(0.10, 1.0 - args.reduction_pct / 100.0))
    w = args.pad_w_mm * scale
    t = max(0.03, args.stencil_mm)

    if args.shape == "circle":
        area = math.pi * (w * 0.5) ** 2
        wall = math.pi * w * t
        aspect_ratio = w / t
        l_eff = w
    else:
        l_eff = args.pad_l_mm * scale
        area = w * l_eff
        wall = 2.0 * (w + l_eff) * t
        aspect_ratio = min(w, l_eff) / t

    area_ratio = area / max(1e-6, wall)
    paste_vol_nl = area * t * 1000.0

    issues: list[str] = []
    warnings: list[str] = []

    if area_ratio < 0.60 - 1e-6:
        issues.append(
            f"IPC-7525 Area Ratio ({area_ratio:.3f} < 0.60): severe paste clogging / insufficient solder risk -- "
            f"reduce stencil thickness to <= {t * (area_ratio / 0.66):.3f}mm (e.g. 0.10mm / 4 mil) or enlarge aperture"
        )
    elif area_ratio < 0.66 - 1e-6:
        warnings.append(
            f"Borderline IPC-7525 Area Ratio ({area_ratio:.3f} < 0.66): use nano-coated or 0.10mm stencil for high yield"
        )

    if args.shape == "rect" and aspect_ratio < 1.50 - 1e-6:
        issues.append(
            f"IPC-7525 Aspect Ratio ({aspect_ratio:.2f} < 1.50): narrow aperture traps solder paste -- reduce stencil thickness"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "shape": args.shape,
            "aperture_w_mm": round(w, 3),
            "aperture_l_mm": round(l_eff, 3),
            "stencil_mm": t,
            "area_ratio": round(area_ratio, 3),
            "aspect_ratio": round(aspect_ratio, 2),
            "paste_volume_nl": round(paste_vol_nl, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="IPC-7525 SMT stencil aperture area ratio & paste release auditor")
    ap.add_argument("--shape", choices=("rect", "circle"), default="rect", help="Aperture shape: rect or circle (default: rect)")
    ap.add_argument("--pad-w-mm", type=float, required=True, help="Pad width (or BGA circle diameter) in mm")
    ap.add_argument("--pad-l-mm", type=float, default=0.80, help="Pad length in mm for rectangular apertures (default: 0.80)")
    ap.add_argument("--stencil-mm", type=float, default=0.12, help="Stencil foil thickness in mm (JLCPCB std: 0.12)")
    ap.add_argument("--reduction-pct", type=float, default=0.0, help="Area reduction percentage (default: 0%%)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_stencil(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[stencil-calc] {verdict} ({r['shape']}) | {r['aperture_w_mm']}x{r['aperture_l_mm']}mm @ T={r['stencil_mm']}mm -> "
            f"AreaRatio={r['area_ratio']} (>=0.66) | Aspect={r['aspect_ratio']} | Vol={r['paste_volume_nl']}nL"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
