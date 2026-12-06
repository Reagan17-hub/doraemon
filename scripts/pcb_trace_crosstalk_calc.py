#!/usr/bin/env python3
"""
pcb_trace_crosstalk_calc.py - Microstrip Parallel-Trace Crosstalk (NEXT %), 3W/5W & S/H Auditor (`eda_skill.py xtalk-calc`).

Prevents high-speed clock/PWM traces from corrupting adjacent ADC, I2C, or reset lines:
  1. Computes saturated microstrip near-end crosstalk NEXT_sat = 1 / (1 + (S / H)^2).
  2. Scales by coupled parallel length vs rise-time saturation length L_sat = (t_r * v_prop) / 2.
  3. Checks 3W (edge gap >= 2W) / 5W spacing and S/H reference-plane ratio against max allowed crosstalk %.

Usage:
  python scripts/pcb_trace_crosstalk_calc.py --width-mm 0.15 --gap-mm 0.45 --height-mm 0.20 --parallel-mm 30 --tr-ns 2.0 --max-xtalk-pct 5.0
"""
from __future__ import annotations

import argparse
import json


def audit_crosstalk(args: argparse.Namespace) -> dict:
    s_over_h = args.gap_mm / max(0.02, args.height_mm)
    c2c_over_w = (args.gap_mm + args.width_mm) / max(0.05, args.width_mm)

    # FR-4 microstrip propagation velocity ~150 mm/ns
    l_sat_mm = max(1.0, 0.5 * args.tr_ns * 150.0)
    sat_factor = min(1.0, args.parallel_mm / l_sat_mm)
    next_sat_pct = 100.0 / (1.0 + s_over_h * s_over_h)
    next_est_pct = next_sat_pct * sat_factor

    issues: list[str] = []
    warnings: list[str] = []

    if next_est_pct > args.max_xtalk_pct:
        req_sh = ((100.0 * sat_factor / max(0.1, args.max_xtalk_pct)) - 1.0) ** 0.5 if (100.0 * sat_factor > args.max_xtalk_pct) else 1.0
        issues.append(
            f"Estimated NEXT crosstalk ({next_est_pct:.2f}% > {args.max_xtalk_pct:.1f}% limit): "
            f"S/H={s_over_h:.2f} over {args.parallel_mm:.0f}mm -- increase gap >= {req_sh * args.height_mm:.2f}mm or switch to 4L (smaller H)"
        )
    elif next_est_pct > args.max_xtalk_pct * 0.75:
        warnings.append(f"Crosstalk approaching ceiling ({next_est_pct:.2f}% vs {args.max_xtalk_pct:.1f}%): consider GND guard trace or wider gap")

    if c2c_over_w < 3.0 - 1e-6:
        warnings.append(f"Violates 3W rule (center-to-center = {c2c_over_w:.2f}W < 3.0W; edge gap < 2W)")

    return {
        "passed": len(issues) == 0,
        "results": {
            "s_over_h": round(s_over_h, 2),
            "c2c_over_w": round(c2c_over_w, 2),
            "l_sat_mm": round(l_sat_mm, 1),
            "sat_factor": round(sat_factor, 2),
            "next_est_pct": round(next_est_pct, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Microstrip parallel-trace crosstalk (NEXT %), 3W rule & S/H auditor")
    ap.add_argument("--width-mm", type=float, default=0.15, help="Trace width W in mm (default: 0.15)")
    ap.add_argument("--gap-mm", type=float, required=True, help="Edge-to-edge spacing S between traces in mm")
    ap.add_argument("--height-mm", type=float, default=0.20, help="Dielectric height H to nearest GND plane in mm (0.20=4L, 1.5=2L)")
    ap.add_argument("--parallel-mm", type=float, default=30.0, help="Parallel coupled run length in mm (default: 30)")
    ap.add_argument("--tr-ns", type=float, default=2.0, help="Aggressor signal 10-90%% rise time in ns (default: 2.0)")
    ap.add_argument("--max-xtalk-pct", type=float, default=5.0, help="Max allowed NEXT coupling %% (default: 5.0; use 1.0 for analog)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_crosstalk(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[xtalk-calc] {verdict} | S/H={r['s_over_h']} | C2C={r['c2c_over_w']}W | "
            f"NEXT={r['next_est_pct']}% (sat_factor={r['sat_factor']}, L_sat={r['l_sat_mm']}mm)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
