#!/usr/bin/env python3
"""
rf_matching_calc.py - RF 50-Ohm L-Network Impedance Matching & Quarter-Wave Stub Solver (`eda_skill.py rf-match`).

Deterministic RF front-end calculator for 433/868/915 MHz LoRa and 2.4 GHz WiFi/BLE boards:
  1. Computes exact low-pass L-network matching elements (series inductor L_nH + shunt capacitor C_pF),
     loaded Q-factor, and -3dB matching bandwidth from source `Z_src` (default 50 Ohm) to load `R_load`.
  2. Computes free-space quarter-wave monopole length and FR-4 microstrip electrical quarter-wave length.
  3. Flags impractically small SMD component values (L < 0.8 nH or C < 0.3 pF) or ultra-narrow Q > 10.

Usage:
  python scripts/rf_matching_calc.py --freq-mhz 915 --z-src 50 --r-load 25
  python scripts/rf_matching_calc.py --freq-mhz 2450 --z-src 50 --r-load 100
"""
from __future__ import annotations

import argparse
import json
import math


def solve_rf_match(args: argparse.Namespace) -> dict:
    f_hz = args.freq_mhz * 1e6
    omega = 2.0 * math.pi * f_hz
    r_hi = max(args.z_src, args.r_load)
    r_lo = min(args.z_src, args.r_load)
    issues: list[str] = []
    warnings: list[str] = []

    if abs(r_hi - r_lo) < 0.5:
        q = 0.0
        l_nh = 0.0
        c_pf = 0.0
        topo = "Direct 50-Ohm (already matched)"
    else:
        q = math.sqrt((r_hi / r_lo) - 1.0)
        x_series = q * r_lo
        x_shunt = r_hi / q
        l_nh = (x_series / omega) * 1e9
        c_pf = (1.0 / (omega * x_shunt)) * 1e12
        topo = "Shunt-C at source, Series-L to load" if args.z_src > args.r_load else "Series-L at source, Shunt-C to load"

    # Free-space & FR-4 microstrip quarter wavelength
    c0_mm_s = 299792458000.0
    qwave_air_mm = (c0_mm_s / f_hz) / 4.0
    er_eff = (args.er + 1.0) / 2.0 + 0.5
    qwave_pcb_mm = qwave_air_mm / math.sqrt(er_eff)
    bw_mhz = (args.freq_mhz / max(0.5, q)) if q > 0 else args.freq_mhz

    if q > 10.0:
        issues.append(f"Narrowband L-match Q={q:.1f} > 10.0 (BW~{bw_mhz:.1f}MHz): use 2-stage L-network or Pi-network")
    if l_nh > 0 and l_nh < 0.8:
        warnings.append(f"Very small series inductor ({l_nh:.2f} nH < 0.8 nH): PCB pad parasitics will dominate; tune on VNA")
    if c_pf > 0 and c_pf < 0.3:
        warnings.append(f"Very small shunt capacitor ({c_pf:.2f} pF < 0.3 pF): pad capacitance (~0.2 pF) will dominate")

    return {
        "passed": len(issues) == 0,
        "results": {
            "topology": topo,
            "q_factor": round(q, 2),
            "series_l_nh": round(l_nh, 2),
            "shunt_c_pf": round(c_pf, 2),
            "est_bw_mhz": round(bw_mhz, 1),
            "quarter_wave_air_mm": round(qwave_air_mm, 1),
            "quarter_wave_pcb_mm": round(qwave_pcb_mm, 1),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="RF 50-Ohm L-network impedance matching & quarter-wave solver")
    ap.add_argument("--freq-mhz", type=float, required=True, help="Operating RF frequency in MHz (e.g. 433, 915, 2450)")
    ap.add_argument("--z-src", type=float, default=50.0, help="Source impedance in Ohms (default: 50)")
    ap.add_argument("--r-load", type=float, required=True, help="Load / antenna feedpoint real resistance in Ohms")
    ap.add_argument("--er", type=float, default=4.4, help="PCB dielectric constant Er (default: 4.4)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_rf_match(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[rf-match] {verdict} | {args.freq_mhz}MHz ({args.z_src}R->{args.r_load}R) | "
            f"L={r['series_l_nh']}nH, C={r['shunt_c_pf']}pF (Q={r['q_factor']}) | "
            f"lambda/4: air={r['quarter_wave_air_mm']}mm, PCB={r['quarter_wave_pcb_mm']}mm"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
