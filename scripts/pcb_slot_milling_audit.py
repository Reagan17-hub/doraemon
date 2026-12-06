#!/usr/bin/env python3
"""
pcb_slot_milling_audit.py - PCB Plated / Non-Plated Milling Slot Width, Corner Radius & Copper Clearance DFM Auditor (`eda_skill.py slot-dfm`).

Prevents JLCPCB / PCB-fab holds on USB-C shell slots, DC barrel jacks, AC air-isolation slots & mechanical cutouts:
  1. Plated slot (PTH) width >= 0.50 mm (0.65 mm recommended); Non-plated slot (NPTH) width >= 0.80 mm (1.0 mm recommended).
  2. Internal cutout corner radius >= 0.40 mm (standard 0.80 mm CNC router bit cannot mill sharp 90-deg inside corners).
  3. Copper-to-slot edge clearance >= 0.25 mm (NPTH) to prevent exposed copper burrs on milled edges.

Usage:
  python scripts/pcb_slot_milling_audit.py --kind pth --width-mm 0.65 --length-mm 1.80 --copper-clr-mm 0.30
  python scripts/pcb_slot_milling_audit.py --kind npth --width-mm 1.00 --length-mm 8.00 --corner-r-mm 0.50 --copper-clr-mm 0.35
"""
from __future__ import annotations

import argparse
import json


def audit_slot(args: argparse.Namespace) -> dict:
    min_w = 0.50 if args.kind == "pth" else 0.80
    rec_w = 0.65 if args.kind == "pth" else 1.00

    issues: list[str] = []
    warnings: list[str] = []

    if args.width_mm < min_w - 1e-6:
        issues.append(
            f"{args.kind.upper()} slot width ({args.width_mm:.2f}mm) < JLCPCB minimum ({min_w:.2f}mm): fab will reject or convert to round drill"
        )
    elif args.width_mm < rec_w - 1e-6:
        warnings.append(f"Narrow {args.kind.upper()} slot ({args.width_mm:.2f}mm < {rec_w:.2f}mm recommended): verify fab bit surcharge")

    if args.length_mm <= args.width_mm + 1e-6:
        issues.append(f"Slot length ({args.length_mm:.2f}mm) must exceed slot width ({args.width_mm:.2f}mm); use a circular drill instead")
    elif args.length_mm < args.width_mm * 1.5:
        warnings.append(f"Short slot aspect ratio ({args.length_mm:.2f}x{args.width_mm:.2f}mm): confirm oval/slot export in Excellon G85")

    if args.kind == "npth" and args.corner_r_mm >= 0 and args.corner_r_mm < 0.40 - 1e-6:
        issues.append(
            f"Internal milling corner radius ({args.corner_r_mm:.2f}mm) < 0.40mm (half of standard 0.8mm CNC router bit): "
            f"fab will round off corner -- add >= 0.40mm corner relief or dog-bone fillet"
        )

    if args.kind == "npth" and args.copper_clr_mm < 0.25 - 1e-6:
        issues.append(
            f"Copper-to-NPTH-slot clearance ({args.copper_clr_mm:.2f}mm) < 0.25mm: router bit will expose/tear copper"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "kind": args.kind,
            "width_mm": args.width_mm,
            "length_mm": args.length_mm,
            "corner_r_mm": args.corner_r_mm if args.kind == "npth" else None,
            "copper_clr_mm": args.copper_clr_mm,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="PCB plated/non-plated milling slot width, corner radius & copper clearance DFM auditor")
    ap.add_argument("--kind", choices=("pth", "npth"), default="pth", help="Slot type: pth (plated shell leg) or npth (isolation/cutout)")
    ap.add_argument("--width-mm", type=float, required=True, help="Finished slot width in mm (PTH min 0.50, NPTH min 0.80)")
    ap.add_argument("--length-mm", type=float, required=True, help="Finished slot length in mm")
    ap.add_argument("--corner-r-mm", type=float, default=0.50, help="Internal milling corner radius in mm for NPTH cutouts (default: 0.50)")
    ap.add_argument("--copper-clr-mm", type=float, default=0.30, help="Distance from slot edge to nearest unrelated copper in mm (default: 0.30)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_slot(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        cr_s = f" | corner_r={r['corner_r_mm']}mm" if r["corner_r_mm"] is not None else ""
        print(f"[slot-dfm] {verdict} ({r['kind'].upper()}) | {r['width_mm']}x{r['length_mm']}mm{cr_s} | cu_clr={r['copper_clr_mm']}mm")
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
