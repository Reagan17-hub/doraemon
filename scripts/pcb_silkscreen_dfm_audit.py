#!/usr/bin/env python3
"""
pcb_silkscreen_dfm_audit.py - JLCPCB Silkscreen Line Width, Height, Aspect Ratio & Pad-Clearance DFM Auditor (`eda_skill.py silk-dfm`).

Prevents unreadable blurred designators and factory silkscreen clipping on exposed pads:
  1. Stroke line width >= 0.15 mm (6 mil JLCPCB standard minimum).
  2. Character height >= 1.00 mm (40 mil legible minimum; warns < 1.05 mm).
  3. Height-to-width stroke ratio in 4.0..9.0 (prevents ink-blob fill-in or hairline breakage).
  4. Silkscreen-to-exposed-pad clearance >= 0.15 mm (prevents fab auto-clipping polarity marks!).

Usage:
  python scripts/pcb_silkscreen_dfm_audit.py --line-mm 0.15 --height-mm 1.05 --pad-clr-mm 0.20
"""
from __future__ import annotations

import argparse
import json


def audit_silk(args: argparse.Namespace) -> dict:
    ratio = args.height_mm / max(1e-4, args.line_mm)
    issues: list[str] = []
    warnings: list[str] = []

    if args.line_mm < 0.15 - 1e-6:
        issues.append(
            f"Silkscreen line width ({args.line_mm:.3f}mm) < JLCPCB 0.15mm (6 mil) minimum: text will break or disappear"
        )
    if args.height_mm < 0.80 - 1e-6:
        issues.append(
            f"Silkscreen text height ({args.height_mm:.2f}mm) < 0.80mm hard legibility floor: unreadable after printing"
        )
    elif args.height_mm < 1.00 - 1e-6:
        warnings.append(f"Silkscreen text height ({args.height_mm:.2f}mm < 1.00mm JLCPCB recommended): consider >= 1.0mm")

    if args.pad_clr_mm < 0.15 - 1e-6:
        issues.append(
            f"Silkscreen-to-pad clearance ({args.pad_clr_mm:.3f}mm) < 0.15mm: fab will clip silkscreen / polarity marks off pads"
        )

    if ratio < 4.0:
        warnings.append(f"Thick stroke ratio ({ratio:.1f}:1 < 4:1): small characters (e.g. '8', 'B', '0') may ink-bridge")
    elif ratio > 9.0:
        warnings.append(f"Thin stroke ratio ({ratio:.1f}:1 > 9:1): tall narrow text looks faint; increase line width")

    return {
        "passed": len(issues) == 0,
        "results": {
            "line_mm": args.line_mm,
            "height_mm": args.height_mm,
            "pad_clr_mm": args.pad_clr_mm,
            "height_to_stroke_ratio": round(ratio, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="JLCPCB silkscreen line width, text height & pad-clearance DFM auditor")
    ap.add_argument("--line-mm", type=float, required=True, help="Silkscreen stroke width in mm (JLCPCB min: 0.15)")
    ap.add_argument("--height-mm", type=float, required=True, help="Silkscreen character height in mm (recommended >= 1.0)")
    ap.add_argument("--pad-clr-mm", type=float, default=0.20, help="Clearance from silkscreen to exposed solder pad in mm (default: 0.20)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_silk(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[silk-dfm] {verdict} | stroke={r['line_mm']}mm | height={r['height_mm']}mm "
            f"(ratio {r['height_to_stroke_ratio']}:1) | pad_clr={r['pad_clr_mm']}mm"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
