#!/usr/bin/env python3
"""
crystal_osc_audit.py - Crystal Oscillator Startup Gain Margin, Drive Level & PPM Auditor (`eda_skill.py xtal-calc`).

Implements ST AN2867 / IEEE quartz crystal oscillator design checks:
  1. Critical transconductance: g_m_crit = 4 * ESR * (2 * pi * f)^2 * (C0 + CL)^2
  2. Gain Margin: GM = g_m / g_m_crit (FAIL if GM < 5.0; WARN if GM < 10.0)
  3. Crystal Drive Level: DL = 2 * ESR * (pi * f * CL * V_pp)^2 (FAIL if DL > dl_max_uw; suggests R_ext)
  4. External E12 load capacitors: C1 = C2 = 2 * (CL - C_stray)
  5. Protocol total frequency tolerance (initial + temp + aging ppm) vs USB / BLE / WiFi / CAN / UART / RTC.

Usage:
  python scripts/crystal_osc_audit.py --freq-mhz 8.0 --esr-ohm 60 --c0-pf 5 --cl-pf 12 --gm-ma-v 10 --protocol usb-fs
  python scripts/crystal_osc_audit.py --freq-mhz 40.0 --esr-ohm 40 --c0-pf 3 --cl-pf 10 --gm-ma-v 25 --protocol wifi-ble --initial-ppm 10 --temp-ppm 15 --aging-ppm 5
"""
from __future__ import annotations

import argparse
import json
import math

E12_CAPS_PF = [
    4.7, 5.6, 6.8, 8.2, 10.0, 12.0, 15.0, 18.0, 22.0, 27.0, 33.0, 39.0, 47.0,
]

PROTOCOL_PPM_LIMITS = {
    "wifi-ble": 40.0,
    "rtc": 50.0,
    "ethernet": 50.0,
    "usb-hs": 500.0,
    "usb-fs": 2500.0,
    "can-fd": 5000.0,
    "uart": 20000.0,
    "generic": 100.0,
}


def _nearest_e12(val_pf: float) -> float:
    return min(E12_CAPS_PF, key=lambda c: abs(c - val_pf))


def audit_crystal(args: argparse.Namespace) -> dict:
    f_hz = args.freq_mhz * 1e6
    c0_f = args.c0_pf * 1e-12
    cl_f = args.cl_pf * 1e-12
    gm_s = args.gm_ma_v * 1e-3

    # ST AN2867 equations
    gm_crit_s = 4.0 * args.esr_ohm * ((2.0 * math.pi * f_hz) ** 2) * ((c0_f + cl_f) ** 2)
    gain_margin = (gm_s / gm_crit_s) if gm_crit_s > 0 else float("inf")

    # Drive level estimate (worst-case sine V_pp across crystal)
    dl_w = 2.0 * args.esr_ohm * ((math.pi * f_hz * cl_f * args.vpp_v) ** 2)
    dl_uw = dl_w * 1e6

    c_ext_exact_pf = max(0.0, 2.0 * (args.cl_pf - args.cstray_pf))
    c_ext_e12_pf = _nearest_e12(c_ext_exact_pf) if c_ext_exact_pf > 0 else 0.0
    r_ext_ohm = (1.0 / (2.0 * math.pi * f_hz * (c_ext_e12_pf * 1e-12))) if c_ext_e12_pf > 0 else 0.0

    total_ppm = args.initial_ppm + args.temp_ppm + args.aging_ppm
    ppm_limit = PROTOCOL_PPM_LIMITS[args.protocol]

    issues: list[str] = []
    warnings: list[str] = []

    if gain_margin < 5.0:
        issues.append(
            f"Startup gain margin GM={gain_margin:.2f}x < 5.0x (ST AN2867 minimum): oscillator may fail to start at cold temp; pick lower CL or lower ESR crystal"
        )
    elif gain_margin < 10.0:
        warnings.append(
            f"Moderate startup gain margin GM={gain_margin:.2f}x (5x..10x): verify cold-start (-20C) on prototypes"
        )

    if dl_uw > args.dl_max_uw:
        issues.append(
            f"Crystal drive level {dl_uw:.1f} uW exceeds rated DL_max ({args.dl_max_uw:.1f} uW): add series damping resistor R_ext ~ {r_ext_ohm:.0f} Ohm"
        )
    elif dl_uw > args.dl_max_uw * 0.75:
        warnings.append(
            f"Drive level {dl_uw:.1f} uW is > 75% of DL_max ({args.dl_max_uw:.1f} uW); consider small series R_ext"
        )

    if total_ppm > ppm_limit:
        issues.append(
            f"Total frequency error {total_ppm:.1f} ppm exceeds {args.protocol} ceiling ({ppm_limit:.1f} ppm)"
        )

    return {
        "passed": len(issues) == 0,
        "protocol": args.protocol,
        "inputs": {
            "freq_mhz": args.freq_mhz,
            "esr_ohm": args.esr_ohm,
            "c0_pf": args.c0_pf,
            "cl_pf": args.cl_pf,
            "cstray_pf": args.cstray_pf,
            "gm_ma_v": args.gm_ma_v,
            "vpp_v": args.vpp_v,
            "dl_max_uw": args.dl_max_uw,
        },
        "results": {
            "gm_crit_ma_v": round(gm_crit_s * 1e3, 4),
            "gain_margin_x": round(gain_margin, 2),
            "drive_level_uw": round(dl_uw, 2),
            "c1_c2_exact_pf": round(c_ext_exact_pf, 2),
            "c1_c2_e12_pf": c_ext_e12_pf,
            "suggested_rext_ohm": round(r_ext_ohm, 1),
            "total_ppm": round(total_ppm, 1),
            "protocol_ppm_limit": ppm_limit,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Crystal oscillator ST AN2867 gain margin, drive level & ppm auditor")
    ap.add_argument("--freq-mhz", type=float, required=True, help="Crystal frequency in MHz (e.g. 8, 16, 25, 40)")
    ap.add_argument("--esr-ohm", type=float, default=60.0, help="Crystal max ESR in Ohms (default: 60)")
    ap.add_argument("--c0-pf", type=float, default=5.0, help="Crystal shunt capacitance C0 in pF (default: 5)")
    ap.add_argument("--cl-pf", type=float, default=12.0, help="Crystal rated load capacitance CL in pF (default: 12)")
    ap.add_argument("--cstray-pf", type=float, default=4.0, help="PCB + MCU pin stray capacitance in pF (default: 4)")
    ap.add_argument("--gm-ma-v", type=float, default=10.0, help="MCU oscillator transconductance gm in mA/V (default: 10)")
    ap.add_argument("--vpp-v", type=float, default=1.0, help="Peak-to-peak oscillation swing Vpp in V (default: 1.0)")
    ap.add_argument("--dl-max-uw", type=float, default=100.0, help="Crystal rated max drive level in uW (default: 100)")
    ap.add_argument("--protocol", choices=sorted(PROTOCOL_PPM_LIMITS.keys()), default="generic", help="Clock accuracy target")
    ap.add_argument("--initial-ppm", type=float, default=10.0, help="Initial room-temp tolerance in ppm")
    ap.add_argument("--temp-ppm", type=float, default=20.0, help="Temperature stability tolerance in ppm")
    ap.add_argument("--aging-ppm", type=float, default=5.0, help="5-year aging tolerance in ppm")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_crystal(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[xtal-calc] {verdict} | {args.freq_mhz} MHz ({args.protocol}) | "
            f"GM={r['gain_margin_x']}x (req >= 5x) | DL={r['drive_level_uw']} uW (max {args.dl_max_uw} uW) | "
            f"C1=C2={r['c1_c2_e12_pf']} pF (exact {r['c1_c2_exact_pf']} pF) | PPM={r['total_ppm']}/{r['protocol_ppm_limit']}"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
