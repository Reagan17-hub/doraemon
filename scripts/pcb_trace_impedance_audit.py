#!/usr/bin/env python3
"""
pcb_trace_impedance_audit.py - Differential Pair Impedance & Intra-Pair Skew-to-UI Auditor (`eda_skill.py diff-calc`).

Audits edge-coupled differential microstrip geometry & length matching for USB 2.0/3.0, Ethernet,
CAN-FD, RS-485, and LVDS/MIPI buses:
  1. Computes single-ended Z0 and coupled differential impedance Z_diff = 2 * Z0 * (1 - 0.48 * exp(-0.96 * S / H))
     against target impedance (`--target-ohm`, +/-10% window).
  2. Converts intra-pair length skew (`--skew-mm`) to time skew (ps) and Unit-Interval phase error (% UI)
     at `--bitrate-mbps`, flagging skew > 5% UI!

Usage:
  python scripts/pcb_trace_impedance_audit.py --width-mm 0.16 --gap-mm 0.15 --dielectric-mm 0.10 --er 4.05 --target-ohm 90 --bitrate-mbps 480 --skew-mm 1.5
"""
from __future__ import annotations

import argparse
import json
import math


def solve_diff(args: argparse.Namespace) -> dict:
    w, s, h, t = args.width_mm, args.gap_mm, args.dielectric_mm, args.copper_mm
    er = args.er
    # IPC-2141 / Hammerstad-Jensen microstrip Z0
    z0 = (87.0 / math.sqrt(er + 1.41)) * math.log(max(1.05, (5.98 * h) / (0.8 * w + t)))
    # Coupled microstrip differential impedance approximation
    z_diff = 2.0 * z0 * (1.0 - 0.48 * math.exp(-0.96 * (s / max(0.01, h))))
    err_pct = abs(z_diff - args.target_ohm) / args.target_ohm * 100.0

    # Effective Er for microstrip propagation delay (ps/mm)
    er_eff = (er + 1.0) / 2.0 + ((er - 1.0) / 2.0) / math.sqrt(1.0 + 12.0 * h / max(0.01, w))
    tpd_ps_per_mm = 3.3356 * math.sqrt(er_eff)
    skew_ps = args.skew_mm * tpd_ps_per_mm
    ui_ps = 1e6 / max(0.01, args.bitrate_mbps)
    skew_ui_pct = (skew_ps / ui_ps) * 100.0

    issues: list[str] = []
    warnings: list[str] = []

    if err_pct > 10.0:
        issues.append(
            f"Differential impedance Z_diff={z_diff:.1f} Ohm deviates {err_pct:.1f}% from target {args.target_ohm:.0f} Ohm (> +/-10%): adjust trace width W or coupling gap S"
        )
    elif err_pct > 5.0:
        warnings.append(f"Z_diff={z_diff:.1f} Ohm is {err_pct:.1f}% off target {args.target_ohm:.0f} Ohm (within 10% but tight)")

    if skew_ui_pct > 5.0:
        issues.append(
            f"Intra-pair length skew {args.skew_mm:.2f} mm ({skew_ps:.1f} ps = {skew_ui_pct:.2f}% UI @ {args.bitrate_mbps} Mbps) exceeds 5.0% UI ceiling: add trombone length tuning"
        )
    elif skew_ui_pct > 2.5:
        warnings.append(f"Moderate intra-pair skew ({skew_ps:.1f} ps = {skew_ui_pct:.2f}% UI); tighten matching if possible")

    return {
        "passed": len(issues) == 0,
        "results": {
            "z0_single_ohm": round(z0, 1),
            "z_diff_ohm": round(z_diff, 1),
            "impedance_err_pct": round(err_pct, 1),
            "tpd_ps_per_mm": round(tpd_ps_per_mm, 2),
            "skew_ps": round(skew_ps, 1),
            "skew_ui_pct": round(skew_ui_pct, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Differential pair microstrip impedance & skew-to-UI auditor")
    ap.add_argument("--width-mm", type=float, required=True, help="Single trace width W (mm)")
    ap.add_argument("--gap-mm", type=float, required=True, help="Edge-to-edge coupling gap S (mm)")
    ap.add_argument("--dielectric-mm", type=float, default=0.10, help="Prepreg height H to reference plane (mm, JLC3313 ~0.10)")
    ap.add_argument("--copper-mm", type=float, default=0.035, help="Copper thickness (1oz = 0.035mm)")
    ap.add_argument("--er", type=float, default=4.05, help="Dielectric constant Er (JLC3313 = 4.05, FR4 = 4.4)")
    ap.add_argument("--target-ohm", type=float, default=90.0, help="Target differential impedance (90, 100, 120 Ohm)")
    ap.add_argument("--bitrate-mbps", type=float, default=480.0, help="Link bit rate in Mbps (default: 480 for USB 2.0 HS)")
    ap.add_argument("--skew-mm", type=float, default=1.0, help="Intra-pair P/N length mismatch in mm")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_diff(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[diff-calc] {verdict} | Z_diff={r['z_diff_ohm']} Ohm (target {args.target_ohm:.0f}R, err {r['impedance_err_pct']}%) | "
            f"Skew={args.skew_mm}mm ({r['skew_ps']}ps = {r['skew_ui_pct']}% UI @ {args.bitrate_mbps}Mbps)"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
