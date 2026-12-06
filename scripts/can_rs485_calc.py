#!/usr/bin/env python3
"""
can_rs485_calc.py - CAN-FD & RS-485 Physical-Layer Termination, Biasing & Stub Auditor (`eda_skill.py bus-phy`).

Two subcommands for rock-solid industrial differential buses:
  1. `can`: Audits ISO 11898-2 CAN / CAN-FD bus length vs bitrate, unterminated stub length limit,
     split-termination (`60R + 60R + 4.7nF`) corner frequency, and termination resistor fault wattage.
  2. `rs485`: Audits TIA/EIA-485 Unit-Load fanout (`<= 32 UL`), failsafe pull-up/pull-down idle
     differential bias (`V_id_idle >= 200 mV` to prevent idle UART noise), and bus cable length.

Usage:
  python scripts/can_rs485_calc.py can --bitrate-kbps 1000 --cable-m 25 --stub-m 0.2 --term-ohm 120 --term-watt 0.25
  python scripts/can_rs485_calc.py rs485 --nodes 16 --ul-per-node 0.25 --vcc 5.0 --r-bias-ohm 560 --r-term-ohm 120
"""
from __future__ import annotations

import argparse
import json
import math


def solve_can(args: argparse.Namespace) -> dict:
    # Conservative ISO 11898-2 cable length & stub guidelines
    br = args.bitrate_kbps
    if br <= 125:
        max_cable_m, max_stub_m = 500.0, 1.0
    elif br <= 250:
        max_cable_m, max_stub_m = 250.0, 0.5
    elif br <= 500:
        max_cable_m, max_stub_m = 100.0, 0.3
    elif br <= 1000:
        max_cable_m, max_stub_m = 40.0, 0.3
    elif br <= 2000:
        max_cable_m, max_stub_m = 25.0, 0.15
    else:
        max_cable_m, max_stub_m = 10.0, 0.08

    # Differential drive power across termination (worst-case continuous dominant ~2.5V across 60 Ohm eq)
    p_nom_w = (2.5 ** 2) / max(1.0, args.term_ohm)
    # Split-termination CM filter corner (60R || 60R = 30R with C_split)
    fc_split_mhz = 1.0 / (2.0 * math.pi * (args.term_ohm / 4.0) * (args.split_cap_nf * 1e-9)) / 1e6

    issues: list[str] = []
    warnings: list[str] = []

    if args.cable_m > max_cable_m:
        issues.append(f"CAN cable length ({args.cable_m:.1f}m) exceeds {br:.0f} kbps propagation limit ({max_cable_m:.1f}m)")
    if args.stub_m > max_stub_m:
        issues.append(f"Unterminated CAN stub ({args.stub_m:.2f}m) exceeds {br:.0f} kbps reflection ceiling ({max_stub_m:.2f}m)")
    if not (108.0 <= args.term_ohm <= 132.0):
        issues.append(f"Termination resistance ({args.term_ohm:.1f} Ohm) outside ISO 11898-2 120 Ohm +/-10% window")
    if p_nom_w > args.term_watt * 0.75:
        issues.append(f"Termination resistor power ({p_nom_w:.3f}W) exceeds 75% derated rating ({args.term_watt * 0.75:.3f}W); use >= 0.25W (0805/1206)")

    return {
        "mode": "can",
        "passed": len(issues) == 0,
        "results": {
            "max_cable_m": max_cable_m,
            "max_stub_m": max_stub_m,
            "term_power_w": round(p_nom_w, 3),
            "split_term_fc_mhz": round(fc_split_mhz, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def solve_rs485(args: argparse.Namespace) -> dict:
    total_ul = args.nodes * args.ul_per_node
    # Equivalent bus termination (both ends terminated: R_term || R_term = R_term / 2)
    r_eq_term = args.r_term_ohm / 2.0
    # Idle differential voltage from failsafe divider: Vcc * R_eq_term / (2 * R_bias + R_eq_term)
    v_id_idle_mv = (args.vcc * r_eq_term / (2.0 * args.r_bias_ohm + r_eq_term)) * 1000.0
    i_bias_ma = (args.vcc / (2.0 * args.r_bias_ohm + r_eq_term)) * 1000.0

    issues: list[str] = []
    warnings: list[str] = []

    if total_ul > 32.0:
        issues.append(f"RS-485 bus load {total_ul:.1f} UL exceeds TIA/EIA-485 32.0 UL max ({args.nodes} nodes x {args.ul_per_node} UL); use 1/8-UL transceivers or repeater")
    if v_id_idle_mv < 200.0:
        issues.append(
            f"RS-485 failsafe idle differential voltage ({v_id_idle_mv:.1f} mV) < 200 mV TIA-485 threshold: lower R_bias (e.g. 560 Ohm @ 5V or 390 Ohm @ 3.3V)"
        )
    elif v_id_idle_mv > 650.0:
        warnings.append(f"Strong failsafe bias ({v_id_idle_mv:.1f} mV) draws {i_bias_ma:.1f} mA idle and slightly reduces driver symmetry")

    return {
        "mode": "rs485",
        "passed": len(issues) == 0,
        "results": {
            "total_unit_loads": round(total_ul, 2),
            "max_unit_loads": 32.0,
            "r_eq_term_ohm": round(r_eq_term, 1),
            "v_id_idle_mv": round(v_id_idle_mv, 1),
            "idle_bias_ma": round(i_bias_ma, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="CAN-FD & RS-485 physical-layer termination, stub & biasing auditor")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_can = sub.add_parser("can", help="Audit CAN / CAN-FD cable length, stub & termination")
    p_can.add_argument("--bitrate-kbps", type=float, default=1000.0, help="Data/arbitration bitrate in kbps (default: 1000)")
    p_can.add_argument("--cable-m", type=float, default=10.0, help="Total main trunk cable length in meters")
    p_can.add_argument("--stub-m", type=float, default=0.1, help="Longest unterminated drop stub length in meters")
    p_can.add_argument("--term-ohm", type=float, default=120.0, help="End-of-line termination resistance (default: 120)")
    p_can.add_argument("--term-watt", type=float, default=0.25, help="Termination resistor power rating in Watts (default: 0.25)")
    p_can.add_argument("--split-cap-nf", type=float, default=4.7, help="Split-termination CM cap in nF (default: 4.7)")
    p_can.add_argument("--json", action="store_true")

    p_485 = sub.add_parser("rs485", help="Audit RS-485 Unit-Load fanout & failsafe biasing")
    p_485.add_argument("--nodes", type=int, default=16, help="Number of transceivers on the bus")
    p_485.add_argument("--ul-per-node", type=float, default=0.25, help="Unit Load per transceiver (1.0, 0.25, 0.125)")
    p_485.add_argument("--vcc", type=float, default=5.0, help="Failsafe bias supply voltage (V)")
    p_485.add_argument("--r-bias-ohm", type=float, default=560.0, help="Pull-up (A) & Pull-down (B) failsafe bias resistor (Ohm)")
    p_485.add_argument("--r-term-ohm", type=float, default=120.0, help="End-of-line termination resistor at each end (Ohm)")
    p_485.add_argument("--json", action="store_true")

    args = ap.parse_args()
    res = solve_can(args) if args.cmd == "can" else solve_rs485(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        r = res["results"]
        if args.cmd == "can":
            print(
                f"[bus-phy:can] {verdict} | {args.bitrate_kbps:.0f}kbps | cable={args.cable_m}m/{r['max_cable_m']}m | "
                f"stub={args.stub_m}m/{r['max_stub_m']}m | P_term={r['term_power_w']}W | split_fc={r['split_term_fc_mhz']}MHz"
            )
        else:
            print(
                f"[bus-phy:rs485] {verdict} | {r['total_unit_loads']}/32.0 UL | "
                f"V_id_idle={r['v_id_idle_mv']}mV (req >= 200mV) | I_bias={r['idle_bias_ma']}mA"
            )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
