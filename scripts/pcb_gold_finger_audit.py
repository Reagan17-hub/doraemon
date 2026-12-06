#!/usr/bin/env python3
"""
pcb_gold_finger_audit.py - Card-Edge Gold-Finger Bevel Setback, Slot Thickness & Finish DFM Auditor (`eda_skill.py gold-finger`).

Prevents JLCPCB edge-connector manufacturing rejections and contact wear:
  1. Rejects HASL surface finish on gold-finger connectors (uneven solder bumps ruin mating contacts -> requires ENIG or Hard-Gold).
  2. Checks pad-to-board-edge setback >= 0.40 mm (prevents 30/45-deg chamfer bevel blade from peeling copper pads).
  3. Checks PCB thickness vs mating card-edge slot specification (within +/-0.15 mm).
  4. Checks finger-to-finger gap >= 0.15 mm and recommends no soldermask / silkscreen over fingers.

Usage:
  python scripts/pcb_gold_finger_audit.py --finish enig --thick-mm 1.6 --slot-mm 1.6 --edge-setback-mm 0.50 --pitch-mm 1.0 --pad-w-mm 0.70
"""
from __future__ import annotations

import argparse
import json


def audit_gold_finger(args: argparse.Namespace) -> dict:
    gap_mm = args.pitch_mm - args.pad_w_mm
    thick_err = abs(args.thick_mm - args.slot_mm)

    issues: list[str] = []
    warnings: list[str] = []

    if args.finish in ("hasl", "leadfree-hasl"):
        issues.append(
            f"Surface finish '{args.finish}' is unsuitable for gold-finger edge connectors: uneven tin bumps cause insertion failure -- select 'enig' or 'hard-gold'"
        )
    elif args.finish == "enig" and args.cycles > 50:
        warnings.append(
            f"ENIG soft gold wears out above ~50 mating cycles (requested {args.cycles}): specify Hard Gold (30u'' Au) for frequent insertion"
        )

    if args.edge_setback_mm < 0.40 - 1e-6:
        issues.append(
            f"Pad-to-edge setback ({args.edge_setback_mm:.2f}mm) < 0.40mm bevel clearance: chamfering blade will peel copper -- pull pads back >= 0.50mm"
        )
    if thick_err > 0.15 + 1e-6:
        issues.append(
            f"PCB thickness ({args.thick_mm:.2f}mm) mismatches edge-connector slot ({args.slot_mm:.2f}mm, delta={thick_err:.2f}mm > 0.15mm)"
        )
    if gap_mm < 0.15 - 1e-6:
        issues.append(
            f"Gold-finger pad-to-pad gap ({gap_mm:.3f}mm) < 0.15mm minimum: shorting risk during insertion"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "finish": args.finish,
            "thick_mm": args.thick_mm,
            "slot_mm": args.slot_mm,
            "edge_setback_mm": args.edge_setback_mm,
            "pad_gap_mm": round(gap_mm, 3),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Card-edge gold-finger bevel setback, slot thickness & finish DFM auditor")
    ap.add_argument("--finish", choices=("hasl", "leadfree-hasl", "enig", "hard-gold"), default="enig", help="PCB surface finish (default: enig)")
    ap.add_argument("--thick-mm", type=float, default=1.6, help="PCB thickness in mm (default: 1.6)")
    ap.add_argument("--slot-mm", type=float, default=1.6, help="Connector nominal card-slot thickness in mm (default: 1.6)")
    ap.add_argument("--edge-setback-mm", type=float, default=0.50, help="Distance from board edge to gold-finger copper tip in mm (default: 0.50)")
    ap.add_argument("--pitch-mm", type=float, default=1.0, help="Gold-finger center-to-center pitch in mm (default: 1.0)")
    ap.add_argument("--pad-w-mm", type=float, default=0.70, help="Gold-finger copper pad width in mm (default: 0.70)")
    ap.add_argument("--cycles", type=int, default=20, help="Expected mating insertion cycles (default: 20)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_gold_finger(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[gold-finger] {verdict} ({r['finish']}) | thick={r['thick_mm']}mm (slot {r['slot_mm']}mm) | "
            f"setback={r['edge_setback_mm']}mm | gap={r['pad_gap_mm']}mm"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
