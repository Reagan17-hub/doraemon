#!/usr/bin/env python3
"""
pcb_bga_escape_audit.py - BGA Dog-Bone Fanout Geometry, Channel Capacity & Layer-Count Auditor (`eda_skill.py bga-esc`).

Prevents unroutable fine-pitch BGA packages on low-layer-count mechanical-via PCBs:
  1. Checks diagonal dog-bone via-to-ball copper clearance = (pitch*sqrt(2) - ball_pad - via_pad) / 2.
  2. Flags when Via-in-Pad (POFV / HDI microvia) is mandatory (e.g. <= 0.5mm pitch with 0.40mm mechanical via).
  3. Computes traces fitting between adjacent BGA pads & estimates minimum signal layers to escape all rings.

Usage:
  python scripts/pcb_bga_escape_audit.py --pitch-mm 0.80 --ball-pad-mm 0.40 --via-pad-mm 0.45 --trace-mm 0.10 --space-mm 0.10 --rows 12 --avail-sig-layers 4
"""
from __future__ import annotations

import argparse
import json
import math


def audit_bga_escape(args: argparse.Namespace) -> dict:
    d_diag = args.pitch_mm * math.sqrt(2.0)
    dogbone_clr = (d_diag - args.ball_pad_mm - args.via_pad_mm) / 2.0
    pad_gap = args.pitch_mm - args.ball_pad_mm
    traces_per_channel = max(0, int(math.floor((pad_gap - args.space_mm + 1e-9) / max(0.02, args.trace_mm + args.space_mm))))

    rings = max(1, (args.rows + 1) // 2)
    # Outer ring escapes on L1; each additional inner ring consumes channel capacity
    inner_rings = max(0, rings - 2)
    if traces_per_channel >= 1:
        est_sig_layers = 2 + math.ceil(inner_rings / max(1, traces_per_channel))
    else:
        est_sig_layers = 2 + inner_rings

    issues: list[str] = []
    warnings: list[str] = []

    if dogbone_clr < args.space_mm - 1e-6:
        if not args.via_in_pad:
            issues.append(
                f"Dog-bone via clearance ({dogbone_clr:.3f}mm) < min spacing ({args.space_mm:.3f}mm) at {args.pitch_mm}mm pitch: "
                f"mechanical dog-bone does NOT fit -- enable Via-in-Pad POFV (--via-in-pad) or shrink via pad"
            )
        else:
            warnings.append(f"Via-in-Pad (POFV) required at {args.pitch_mm}mm pitch (JLCPCB 6L+ free POFV or paid on 4L)")

    if traces_per_channel == 0 and rings > 2:
        issues.append(
            f"Zero traces fit between adjacent pads (gap={pad_gap:.3f}mm < trace+2*space={args.trace_mm + 2 * args.space_mm:.3f}mm): "
            f"inner BGA rings cannot escape on L1 -- tighten trace/space to 3.5mil (0.09mm) or use HDI"
        )

    if args.avail_sig_layers > 0 and args.avail_sig_layers < est_sig_layers:
        issues.append(
            f"Available signal layers ({args.avail_sig_layers}) < estimated minimum ({est_sig_layers}) for {args.rows}x{args.rows} BGA "
            f"({traces_per_channel} trace/ch): upgrade PCB layer count"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "pitch_mm": args.pitch_mm,
            "dogbone_clr_mm": round(dogbone_clr, 3),
            "pad_gap_mm": round(pad_gap, 3),
            "traces_per_channel": traces_per_channel,
            "est_min_sig_layers": est_sig_layers,
            "via_in_pad": args.via_in_pad,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="BGA dog-bone escape routing, channel capacity & layer-count auditor")
    ap.add_argument("--pitch-mm", type=float, required=True, help="BGA ball pitch in mm (e.g. 0.80, 0.65, 0.50, 0.40)")
    ap.add_argument("--ball-pad-mm", type=float, required=True, help="BGA copper ball pad diameter in mm")
    ap.add_argument("--via-pad-mm", type=float, default=0.45, help="Dog-bone via copper pad diameter in mm (default: 0.45)")
    ap.add_argument("--trace-mm", type=float, default=0.10, help="Escape trace width in mm (default: 0.10 = 4 mil)")
    ap.add_argument("--space-mm", type=float, default=0.10, help="Min trace/pad copper spacing in mm (default: 0.10 = 4 mil)")
    ap.add_argument("--rows", type=int, default=8, help="Total BGA matrix rows/columns (default: 8 for 8x8)")
    ap.add_argument("--avail-sig-layers", type=int, default=0, help="Optional available signal layers on PCB to check against")
    ap.add_argument("--via-in-pad", action="store_true", help="Board uses resin-filled Via-in-Pad (POFV)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_bga_escape(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[bga-esc] {verdict} | pitch={r['pitch_mm']}mm | dogbone_clr={r['dogbone_clr_mm']}mm | "
            f"traces/ch={r['traces_per_channel']} | est_sig_layers>={r['est_min_sig_layers']}"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
