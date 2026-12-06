#!/usr/bin/env python3
"""
pcb_solder_mask_bridge_audit.py - Fine-Pitch QFN/LQFP/USB-C Soldermask Dam (Bridge) DFM Auditor (`eda_skill.py sm-bridge`).

Prevents SMT solder-bridging on 0.4mm / 0.5mm fine-pitch IC & USB-C footprints:
  1. Checks copper pad-to-pad gap >= 0.127 mm (5 mil JLCPCB standard clearance).
  2. Computes remaining soldermask dam = (pitch - pad_width) - 2 * sm_expansion.
  3. Compares dam width against JLCPCB color-specific soldermask bridge capability:
       green=0.10mm, red/blue/yellow/purple=0.125mm, black/white=0.15mm.

Usage:
  python scripts/pcb_solder_mask_bridge_audit.py --pitch-mm 0.50 --pad-w-mm 0.28 --sm-expansion-mm 0.05 --mask-color green
"""
from __future__ import annotations

import argparse
import json


MIN_DAM_BY_COLOR = {
    "green": 0.10,
    "red": 0.125,
    "blue": 0.125,
    "yellow": 0.125,
    "purple": 0.125,
    "black": 0.15,
    "white": 0.15,
}


def audit_sm_bridge(args: argparse.Namespace) -> dict:
    gap_mm = args.pitch_mm - args.pad_w_mm
    dam_mm = gap_mm - 2.0 * args.sm_expansion_mm
    min_dam = MIN_DAM_BY_COLOR[args.mask_color]

    issues: list[str] = []
    warnings: list[str] = []

    if gap_mm < 0.127 - 1e-6:
        issues.append(
            f"Copper pad-to-pad gap ({gap_mm:.3f}mm) < 0.127mm (5 mil) standard PCB clearance: narrow pad width <= {args.pitch_mm - 0.127:.3f}mm"
        )

    if dam_mm < min_dam - 1e-6:
        msg = (
            f"Soldermask dam ({dam_mm:.3f}mm) < {args.mask_color} mask minimum ({min_dam:.3f}mm): "
            f"fab will strip bridge (gang-mask -> high SMT solder-bridge risk); reduce pad_w, set sm_expansion=0.04mm, or use green mask"
        )
        if args.allow_gang_relief:
            warnings.append(msg)
        else:
            issues.append(msg)
    elif dam_mm < min_dam + 0.02:
        warnings.append(f"Tight soldermask dam margin ({dam_mm:.3f}mm vs {min_dam:.3f}mm {args.mask_color} min)")

    return {
        "passed": len(issues) == 0,
        "results": {
            "pitch_mm": args.pitch_mm,
            "pad_w_mm": args.pad_w_mm,
            "copper_gap_mm": round(gap_mm, 3),
            "sm_dam_mm": round(dam_mm, 3),
            "min_dam_mm": min_dam,
            "mask_color": args.mask_color,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Fine-pitch IC soldermask dam (bridge) & copper-gap DFM auditor")
    ap.add_argument("--pitch-mm", type=float, required=True, help="Component pin pitch in mm (e.g. 0.50 or 0.40)")
    ap.add_argument("--pad-w-mm", type=float, required=True, help="PCB copper pad width in mm (e.g. 0.28)")
    ap.add_argument("--sm-expansion-mm", type=float, default=0.05, help="Soldermask expansion per side in mm (default: 0.05)")
    ap.add_argument("--mask-color", choices=tuple(MIN_DAM_BY_COLOR.keys()), default="green", help="PCB soldermask color (default: green)")
    ap.add_argument("--allow-gang-relief", action="store_true", help="Downgrade missing soldermask dam to WARN instead of FAIL")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_sm_bridge(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[sm-bridge] {verdict} ({r['mask_color']}) | pitch={r['pitch_mm']}mm, pad={r['pad_w_mm']}mm -> "
            f"gap={r['copper_gap_mm']}mm, dam={r['sm_dam_mm']}mm (min {r['min_dam_mm']}mm)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
