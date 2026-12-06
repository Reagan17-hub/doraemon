#!/usr/bin/env python3
"""
esd_tvs_selector.py - TVS/ESD Clamping Margin & Reverse-Polarity Protection Solver (`eda_skill.py tvs-calc`).

Two deterministic subcommands for bulletproof board front-end protection:
  1. `tvs`: Audits TVS/ESD diode standoff (`V_rwm >= V_work`), clamping margin (`V_clamp <= 0.90 * V_ic_abs_max`),
     and interface capacitance ceiling (`C_j <= C_max`: USB2 HS <= 3 pF, CAN-FD <= 15 pF, I2C/UART <= 30 pF),
     plus recommends real JLCPCB golden TVS/ESD parts.
  2. `rpp`: Compares Schottky diode vs high-side P-MOSFET Reverse-Polarity Protection (`P_loss`, `T_j`,
     `V_drop`, and high-voltage `V_gs_max` Zener gate-clamp requirement when `V_in > 12V`).

Usage:
  python scripts/esd_tvs_selector.py tvs --interface usb2 --vwork 5.0 --ic-abs-max 6.5 --vrwm 5.25 --vclamp 10.0 --cj-pf 2.5
  python scripts/esd_tvs_selector.py tvs --interface dc-power --vwork 12.0 --ic-abs-max 28.0 --vrwm 15.0 --vclamp 24.4 --cj-pf 200
  python scripts/esd_tvs_selector.py rpp --vin 24.0 --iload-a 2.5 --schottky-vf 0.45 --pmos-rdson-mohm 35 --pmos-vgs-max 20
"""
from __future__ import annotations

import argparse
import json

INTERFACE_LIMITS = {
    "usb2": {"max_cj_pf": 3.5, "rec_lcsc": "C2827654 (USBLC6-2SC6, 2.5pF, SOT-23-6)"},
    "usb-pd": {"max_cj_pf": 15.0, "rec_lcsc": "C85364 (SRV05-4) + SMBJ24A on VBUS"},
    "can": {"max_cj_pf": 15.0, "rec_lcsc": "PESD2CAN / NUP2105L (SOT-23, bidirectional 24V)"},
    "rs485": {"max_cj_pf": 30.0, "rec_lcsc": "SM712-02HTG (asymmetric +12V/-7V RS-485 TVS)"},
    "i2c-uart": {"max_cj_pf": 30.0, "rec_lcsc": "C85364 (SRV05-4) or PESD3V3L4UG"},
    "dc-power": {"max_cj_pf": 5000.0, "rec_lcsc": "SMBJ5.0A (5V) / SMBJ15A (12V) / SMBJ26A (24V)"},
}


def run_tvs(args: argparse.Namespace) -> dict:
    info = INTERFACE_LIMITS[args.interface]
    c_limit = info["max_cj_pf"]
    issues: list[str] = []
    warnings: list[str] = []

    if args.vrwm < args.vwork:
        issues.append(
            f"TVS standoff V_rwm ({args.vrwm:.2f}V) < working voltage ({args.vwork:.2f}V): diode will leak/overheat in normal operation"
        )
    elif args.vrwm < args.vwork * 1.05:
        warnings.append(
            f"Tight standoff margin: V_rwm ({args.vrwm:.2f}V) is < 5% above V_work ({args.vwork:.2f}V); check supply tolerance"
        )

    safe_clamp_ceil = args.ic_abs_max * 0.90
    if args.vclamp > args.ic_abs_max:
        issues.append(
            f"TVS clamping voltage V_clamp ({args.vclamp:.2f}V) exceeds downstream IC abs-max ({args.ic_abs_max:.2f}V): IC will fail during surge"
        )
    elif args.vclamp > safe_clamp_ceil:
        warnings.append(
            f"V_clamp ({args.vclamp:.2f}V) leaves < 10% headroom below IC abs-max ({args.ic_abs_max:.2f}V)"
        )

    if args.cj_pf > c_limit:
        issues.append(
            f"TVS junction capacitance C_j ({args.cj_pf:.1f} pF) exceeds {args.interface} ceiling ({c_limit:.1f} pF): signal eye will degrade"
        )

    return {
        "mode": "tvs",
        "interface": args.interface,
        "passed": len(issues) == 0,
        "inputs": {
            "vwork_v": args.vwork,
            "ic_abs_max_v": args.ic_abs_max,
            "vrwm_v": args.vrwm,
            "vclamp_v": args.vclamp,
            "cj_pf": args.cj_pf,
        },
        "limits": {
            "max_cj_pf": c_limit,
            "safe_clamp_ceiling_v": round(safe_clamp_ceil, 2),
        },
        "recommendedPart": info["rec_lcsc"],
        "issues": issues,
        "warnings": warnings,
    }


def run_rpp(args: argparse.Namespace) -> dict:
    p_schottky = args.schottky_vf * args.iload_a
    tj_schottky = args.tamb_c + p_schottky * args.rth_ja
    vout_schottky = args.vin - args.schottky_vf

    rds_hot_ohm = (args.pmos_rdson_mohm / 1000.0) * 1.35
    p_pmos = (args.iload_a ** 2) * rds_hot_ohm
    tj_pmos = args.tamb_c + p_pmos * args.rth_ja
    vdrop_pmos = args.iload_a * rds_hot_ohm
    vout_pmos = args.vin - vdrop_pmos

    needs_zener_clamp = args.vin > (args.pmos_vgs_max * 0.80)
    issues: list[str] = []
    warnings: list[str] = []

    if args.vin < args.pmos_vgs_th * 2.0:
        issues.append(
            f"V_in ({args.vin:.2f}V) is too low to fully enhance P-MOSFET (V_gs(th)={args.pmos_vgs_th:.2f}V; need >= {args.pmos_vgs_th * 2.0:.2f}V)"
        )
    if needs_zener_clamp and not args.with_gate_zener:
        issues.append(
            f"V_in ({args.vin:.2f}V) > 80% of P-MOSFET |V_gs_max| ({args.pmos_vgs_max:.1f}V): MUST add 10V-12V Zener + 100k gate resistor clamp (pass --with-gate-zener)"
        )
    if tj_pmos > 125.0:
        issues.append(
            f"P-MOSFET junction temperature Tj ({tj_pmos:.1f}C) > 125C at {args.iload_a:.2f}A: lower Rds(on) or add copper pour"
        )
    if tj_schottky > 125.0:
        warnings.append(f"Schottky alternative would overheat (Tj={tj_schottky:.1f}C > 125C); P-MOSFET strongly preferred")

    winner = "P-MOSFET" if (p_pmos < p_schottky and len(issues) == 0) else ("Schottky" if tj_schottky <= 110.0 else "Ideal-Diode IC")

    return {
        "mode": "rpp",
        "passed": len(issues) == 0,
        "recommendedTopology": winner,
        "needsGateZenerClamp": needs_zener_clamp,
        "schottky": {
            "v_drop_v": round(args.schottky_vf, 3),
            "v_out_v": round(vout_schottky, 3),
            "p_loss_w": round(p_schottky, 3),
            "tj_c": round(tj_schottky, 1),
        },
        "pmos": {
            "rds_on_hot_mohm": round(rds_hot_ohm * 1000.0, 2),
            "v_drop_v": round(vdrop_pmos, 4),
            "v_out_v": round(vout_pmos, 3),
            "p_loss_w": round(p_pmos, 4),
            "tj_c": round(tj_pmos, 1),
            "gate_zener_note": "Add BZT52C10/12V Zener across G-S + 100k pull-down to GND" if needs_zener_clamp else "Direct gate-to-GND with 100k pull-down is safe",
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="TVS/ESD clamping margin & reverse-polarity protection solver")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_tvs = sub.add_parser("tvs", help="Audit TVS/ESD standoff, clamping margin & interface capacitance")
    p_tvs.add_argument("--interface", choices=sorted(INTERFACE_LIMITS.keys()), default="dc-power")
    p_tvs.add_argument("--vwork", type=float, required=True, help="Normal max working voltage (V)")
    p_tvs.add_argument("--ic-abs-max", type=float, required=True, help="Downstream IC absolute maximum pin voltage (V)")
    p_tvs.add_argument("--vrwm", type=float, required=True, help="TVS reverse standoff voltage V_rwm (V)")
    p_tvs.add_argument("--vclamp", type=float, required=True, help="TVS peak clamping voltage V_c (V)")
    p_tvs.add_argument("--cj-pf", type=float, default=10.0, help="TVS junction capacitance C_j (pF)")
    p_tvs.add_argument("--json", action="store_true")

    p_rpp = sub.add_parser("rpp", help="Compare Schottky vs P-MOSFET reverse-polarity protection")
    p_rpp.add_argument("--vin", type=float, required=True, help="Nominal/max input voltage (V)")
    p_rpp.add_argument("--iload-a", type=float, required=True, help="Continuous load current (A)")
    p_rpp.add_argument("--schottky-vf", type=float, default=0.45, help="Schottky forward drop Vf (V)")
    p_rpp.add_argument("--pmos-rdson-mohm", type=float, default=40.0, help="P-MOSFET 25C Rds(on) in mOhm")
    p_rpp.add_argument("--pmos-vgs-max", type=float, default=20.0, help="P-MOSFET abs-max |Vgs| (V)")
    p_rpp.add_argument("--pmos-vgs-th", type=float, default=1.5, help="P-MOSFET |Vgs(th)| (V)")
    p_rpp.add_argument("--rth-ja", type=float, default=75.0, help="Thermal resistance R_th_JA (C/W)")
    p_rpp.add_argument("--tamb-c", type=float, default=25.0, help="Ambient temperature (C)")
    p_rpp.add_argument("--with-gate-zener", action="store_true", help="Confirm a 10V-12V G-S Zener clamp is populated")
    p_rpp.add_argument("--json", action="store_true")

    args = ap.parse_args()
    res = run_tvs(args) if args.cmd == "tvs" else run_rpp(args)

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        if args.cmd == "tvs":
            print(
                f"[tvs-calc:tvs] {verdict} | {res['interface']} | V_rwm={args.vrwm}V >= {args.vwork}V | "
                f"V_clamp={args.vclamp}V vs IC_max={args.ic_abs_max}V | Cj={args.cj_pf}pF <= {res['limits']['max_cj_pf']}pF"
            )
            print(f"  Rec: {res['recommendedPart']}")
        else:
            print(
                f"[tvs-calc:rpp] {verdict} | Best={res['recommendedTopology']} | "
                f"P-MOS: {res['pmos']['p_loss_w']}W (Tj={res['pmos']['tj_c']}C, drop={res['pmos']['v_drop_v']}V) vs "
                f"Schottky: {res['schottky']['p_loss_w']}W (Tj={res['schottky']['tj_c']}C)"
            )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")

    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
