#!/usr/bin/env python3
"""
pcb_creepage_calc.py - IPC-2221B Clearance & IEC 60664-1 Creepage Distance Auditor (`eda_skill.py creepage`).

Computes mandatory high-voltage PCB spacing rules for 48V PoE/e-bike, industrial 24V/48V isolated,
relay, and 110V/230V AC mains designs:
  1. IPC-2221B Table 6-1 Minimum Clearance (Internal, External Uncoated, External Soldermask-Coated)
  2. IEC 60664-1 Creepage Distance across Pollution Degree (`PD1`/`PD2`/`PD3`), Material Group
     (`I` CTI>=600, `II` 400-599, `IIIa/b` standard FR-4 CTI 175-399), and Basic vs Reinforced (2x) insulation
  3. Audits optional `--actual-clear-mm` / `--actual-creep-mm` and recommends JLCPCB routed air-slot width (`>= 1.5mm`).

Usage:
  python scripts/pcb_creepage_calc.py --vrms 230 --vpeak 325 --pollution 2 --cti-group IIIa --insulation reinforced --actual-clear-mm 5.0 --actual-creep-mm 6.5
"""
from __future__ import annotations

import argparse
import json

# Conservative IEC 60664-1 Table F.4 creepage interpolation points (Vrms -> mm) for PD2, Material Group IIIa/b (standard FR-4)
CREEP_PD2_IIIA = [
    (10.0, 0.04),
    (25.0, 0.5),
    (50.0, 1.2),
    (100.0, 1.4),
    (125.0, 1.5),
    (160.0, 1.6),
    (200.0, 2.0),
    (250.0, 2.5),
    (320.0, 3.2),
    (400.0, 4.0),
    (500.0, 5.0),
    (630.0, 6.3),
    (1000.0, 10.0),
]


def _interp(table: list[tuple[float, float]], v: float) -> float:
    if v <= table[0][0]:
        return table[0][1]
    for i in range(len(table) - 1):
        v0, d0 = table[i]
        v1, d1 = table[i + 1]
        if v0 <= v <= v1:
            return d0 + (d1 - d0) * ((v - v0) / (v1 - v0))
    return table[-1][1] * (v / table[-1][0])


def _ipc2221_clearance(vpeak: float, layer_type: str) -> float:
    # IPC-2221B Table 6-1 conservative piecewise values (mm)
    if layer_type == "internal":
        pts = [(15, 0.05), (30, 0.05), (50, 0.1), (100, 0.1), (150, 0.2), (170, 0.2), (250, 0.2), (300, 0.2), (500, 0.25)]
        extra_per_v = 0.0025
    elif layer_type == "coated":
        pts = [(15, 0.05), (30, 0.05), (50, 0.13), (100, 0.13), (150, 0.4), (170, 0.4), (250, 0.4), (300, 0.4), (500, 0.8)]
        extra_per_v = 0.00305
    else:  # external uncoated (pads/pins)
        pts = [(15, 0.1), (30, 0.1), (50, 0.6), (100, 0.6), (150, 0.6), (170, 1.25), (250, 1.25), (300, 1.25), (500, 2.5)]
        extra_per_v = 0.005
    if vpeak <= 500:
        for vmax, mm in pts:
            if vpeak <= vmax:
                return mm
    return round(pts[-1][1] + (vpeak - 500.0) * extra_per_v, 3)


def solve_creepage(args: argparse.Namespace) -> dict:
    vpeak = args.vpeak if args.vpeak is not None else round(args.vrms * 1.414, 1)
    c_int = _ipc2221_clearance(vpeak, "internal")
    c_coat = _ipc2221_clearance(vpeak, "coated")
    c_uncoat = _ipc2221_clearance(vpeak, "uncoated")

    base_creep = _interp(CREEP_PD2_IIIA, args.vrms)
    pd_mult = {1: 0.5, 2: 1.0, 3: 1.6}[args.pollution]
    cti_mult = {"I": 0.55, "II": 0.75, "IIIa": 1.0, "IIIb": 1.0}[args.cti_group]
    ins_mult = 2.0 if args.insulation == "reinforced" else 1.0

    req_creep_mm = round(max(c_uncoat, base_creep * pd_mult * cti_mult * ins_mult), 2)
    req_clear_mm = round(c_uncoat * ins_mult, 2)

    issues: list[str] = []
    warnings: list[str] = []

    if args.actual_clear_mm is not None and args.actual_clear_mm < req_clear_mm:
        issues.append(
            f"Actual clearance ({args.actual_clear_mm:.2f} mm) < required {args.insulation} clearance ({req_clear_mm:.2f} mm @ {vpeak:.0f} Vpk)"
        )
    if args.actual_creep_mm is not None and args.actual_creep_mm < req_creep_mm:
        issues.append(
            f"Actual creepage ({args.actual_creep_mm:.2f} mm) < required IEC 60664-1 creepage ({req_creep_mm:.2f} mm for {args.vrms:.0f} Vrms PD{args.pollution} {args.cti_group} {args.insulation}); add >= 1.5mm routed PCB air-slot"
        )
    if args.vrms >= 60.0 and args.insulation != "reinforced":
        warnings.append(f"Hazardous voltage ({args.vrms:.0f} Vrms >= 60V SELV): user-accessible circuits require reinforced insulation")

    return {
        "passed": len(issues) == 0,
        "inputs": {
            "vrms_v": args.vrms,
            "vpeak_v": vpeak,
            "pollution_degree": args.pollution,
            "cti_group": args.cti_group,
            "insulation": args.insulation,
        },
        "results": {
            "ipc_internal_clear_mm": c_int,
            "ipc_coated_clear_mm": c_coat,
            "ipc_uncoated_clear_mm": c_uncoat,
            "required_clearance_mm": req_clear_mm,
            "required_creepage_mm": req_creep_mm,
            "recommended_air_slot_mm": 1.5 if req_creep_mm > 2.5 else 0.0,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="IPC-2221B clearance & IEC 60664-1 creepage distance auditor")
    ap.add_argument("--vrms", type=float, required=True, help="Working RMS voltage (V)")
    ap.add_argument("--vpeak", type=float, default=None, help="Peak working voltage (default: 1.414 * Vrms)")
    ap.add_argument("--pollution", type=int, choices=(1, 2, 3), default=2, help="IEC 60664-1 Pollution Degree (default: 2)")
    ap.add_argument("--cti-group", choices=("I", "II", "IIIa", "IIIb"), default="IIIa", help="PCB Material CTI group (FR-4 = IIIa)")
    ap.add_argument("--insulation", choices=("functional", "basic", "reinforced"), default="basic", help="Insulation class")
    ap.add_argument("--actual-clear-mm", type=float, default=None, help="Optional actual PCB clearance to audit (mm)")
    ap.add_argument("--actual-creep-mm", type=float, default=None, help="Optional actual PCB creepage to audit (mm)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_creepage(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[creepage] {verdict} | {args.vrms}Vrms ({res['inputs']['vpeak_v']}Vpk) PD{args.pollution} {args.cti_group} {args.insulation} | "
            f"req_clear={r['required_clearance_mm']}mm | req_creep={r['required_creepage_mm']}mm"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
