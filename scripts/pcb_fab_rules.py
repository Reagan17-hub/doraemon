#!/usr/bin/env python3
"""
pcb_fab_rules.py - IPC-2221B voltage clearance, via annular-ring/aspect-ratio & JLCPCB fab spec sheet tool.

Three engineering subcommands (100% Python stdlib):
  1. `clearance`   IPC-2221B Table 6-1 minimum conductor spacing (external uncoated, coated/soldermask,
                   and internal layers) for any peak working voltage (e.g. 5V, 20V USB-PD, 48V PoE, 230V AC).
  2. `via-check`   Audits via annular ring (`(D - d) / 2`) and drill aspect ratio (`thickness / d`)
                   against JLCPCB Standard vs Advanced fabrication limits.
  3. `fab-notes`   Generates a factory-ready `FAB_SPEC_NOTES.md` (stackup, copper weight, min trace/via,
                   surface finish, solder mask, IPC-A-600 Class 2, impedance table) from `design_spec.json`.

Usage:
  python scripts/pcb_fab_rules.py clearance --voltage-v 48 [--coated]
  python scripts/pcb_fab_rules.py via-check --drill-mm 0.30 --pad-mm 0.55 --thickness-mm 1.6
  python scripts/pcb_fab_rules.py fab-notes --spec design_spec.json --out FAB_SPEC_NOTES.md
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# IPC-2221B Table 6-1 (peak V -> internal_mm, ext_uncoated_mm, ext_coated_mm)
IPC2221B_TABLE = [
    (15.0,   0.05, 0.10, 0.05),
    (30.0,   0.05, 0.10, 0.05),
    (50.0,   0.10, 0.60, 0.13),
    (100.0,  0.10, 0.60, 0.13),
    (150.0,  0.20, 0.60, 0.40),
    (170.0,  0.20, 1.25, 0.40),
    (250.0,  0.20, 1.25, 0.40),
    (300.0,  0.20, 1.25, 0.40),
    (500.0,  0.25, 2.50, 0.80),
]


def calc_clearance(voltage_v: float, coated: bool = True) -> dict:
    v = abs(float(voltage_v))
    if v <= 500.0:
        row = next(r for r in IPC2221B_TABLE if v <= r[0])
        internal_mm, ext_uncoated_mm, ext_coated_mm = row[1], row[2], row[3]
    else:
        extra = v - 500.0
        internal_mm = round(0.25 + extra * 0.0025, 3)
        ext_uncoated_mm = round(2.50 + extra * 0.005, 3)
        ext_coated_mm = round(0.80 + extra * 0.00305, 3)

    rec_ext = ext_coated_mm if coated else ext_uncoated_mm
    advisories = []
    if v >= 60.0:
        advisories.append("Voltage >= 60V DC / 30V RMS (SELV limit): add clear HV silkscreen warning and keep away from user-touchable connectors")
    if v >= 150.0:
        advisories.append("High voltage (>= 150V): consider 1.5-2.0mm milled air-gap creepage slots between primary & secondary domains")

    return {
        "ok": True,
        "peakVoltageV": v,
        "coated": coated,
        "internalMinMm": internal_mm,
        "externalUncoatedMinMm": ext_uncoated_mm,
        "externalCoatedMinMm": ext_coated_mm,
        "recommendedExternalMm": rec_ext,
        "recommendedExternalMil": round(rec_ext * 39.37007874, 1),
        "advisories": advisories,
    }


def check_via_dfm(
    drill_mm: float,
    pad_mm: float,
    thickness_mm: float = 1.6,
    layers: int = 4,
) -> dict:
    failures: list[str] = []
    warnings: list[str] = []

    annular_ring_mm = round((pad_mm - drill_mm) / 2.0, 4)
    aspect_ratio = round(thickness_mm / max(drill_mm, 0.01), 2)

    min_drill = 0.20 if layers >= 4 else 0.30
    min_ar = 0.10 if layers >= 4 else 0.125

    tier = "JLCPCB Standard (No Surcharge)"
    if drill_mm < 0.15:
        failures.append(f"Via drill {drill_mm}mm < 0.15mm hard mechanical drill limit")
        tier = "UNMANUFACTURABLE / LASER MICROVIA"
    elif drill_mm < min_drill:
        warnings.append(f"Via drill {drill_mm}mm < {min_drill}mm standard tier for {layers}L (may trigger advanced fee)")
        tier = "JLCPCB Advanced Tier"

    if annular_ring_mm < min_ar:
        failures.append(f"Via annular ring {annular_ring_mm:.3f}mm < {min_ar:.3f}mm minimum (pad={pad_mm}mm, drill={drill_mm}mm)")
    elif annular_ring_mm < 0.125:
        warnings.append(f"Via annular ring {annular_ring_mm:.3f}mm is tight (prefer >= 0.125mm / 12/24mil via)")

    if aspect_ratio > 10.0:
        failures.append(f"Drill aspect ratio {aspect_ratio}:1 exceeds 10:1 standard plating reliability ceiling")
    elif aspect_ratio > 8.0:
        warnings.append(f"Drill aspect ratio {aspect_ratio}:1 > 8:1 (verify plating capability or increase drill >= {round(thickness_mm / 8.0, 2)}mm)")

    return {
        "ok": len(failures) == 0,
        "layers": layers,
        "drillMm": drill_mm,
        "padMm": pad_mm,
        "thicknessMm": thickness_mm,
        "annularRingMm": annular_ring_mm,
        "aspectRatio": aspect_ratio,
        "fabTier": tier,
        "warnings": warnings,
        "failures": failures,
    }


def generate_fab_notes(spec: dict, finish: str = "Lead-Free HASL", mask_color: str = "Green", thickness_mm: float = 1.6) -> str:
    proj = (spec.get("project") or {}).get("friendly_name") or "PCB Assembly"
    mech = spec.get("mechanical_and_stackup") or {}
    w = mech.get("width_mm", 70)
    h = mech.get("height_mm", 50)
    layers = int(mech.get("copper_layers") or 4)
    stack_desc = mech.get("stackup_description") or ("L1 Signal / In1 GND / In2 Power / L4 Signal" if layers == 4 else "L1 Signal / L2 GND+Signal")
    imp_note = "JLC04161H-3313 controlled impedance (50Ω SE / 90Ω USB diff)" if layers >= 4 else "Standard FR-4 1.6mm (no controlled impedance)"

    lines = [
        f"# PCB Fabrication Specification Notes — {proj}",
        "",
        "Include this file inside the final Gerber release archive (`README_FAB.md`) for fabrication clarity.",
        "",
        "| Parameter | Specification |",
        "| --- | --- |",
        f"| **Board Dimensions** | `{w} mm × {h} mm` (±0.2 mm routed outline on `.GKO`) |",
        f"| **Copper Layers** | `{layers}` layers (`{stack_desc}`) |",
        f"| **Base Material** | FR-4 TG155 (RoHS / UL 94V-0) |",
        f"| **Finished Thickness** | `{thickness_mm} mm` (±10%) |",
        "| **Copper Weight** | Outer `1 oz (35 µm)`, Inner `0.5 oz (17.5 µm)` (4L) |",
        f"| **Impedance Stackup** | {imp_note} |",
        f"| **Solder Mask / Silkscreen** | {mask_color} LPI Solder Mask / White Silkscreen (both sides) |",
        f"| **Surface Finish** | {finish} (ENIG recommended for 0.4mm-pitch QFN/BGA) |",
        "| **Min Trace / Space** | `>= 5 mil / 5 mil` (0.127 mm) |",
        "| **Min Mechanical Via** | `0.30 mm` drill / `0.55–0.60 mm` pad (`12/24 mil`, tented) |",
        "| **Workmanship Standard** | IPC-A-600 Class 2, 100% Flying-Probe Electrical Test (E-Test) |",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="IPC-2221B clearance, via annular-ring/aspect-ratio & fab-notes tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_cl = sub.add_parser("clearance", help="Compute IPC-2221B minimum conductor spacing for a working voltage")
    p_cl.add_argument("--voltage-v", type=float, required=True)
    p_cl.add_argument("--uncoated", action="store_true", help="Use uncoated external conductor spacing")
    p_cl.add_argument("--json", action="store_true")

    p_v = sub.add_parser("via-check", help="Check via annular ring & drill aspect ratio against JLCPCB limits")
    p_v.add_argument("--drill-mm", type=float, required=True)
    p_v.add_argument("--pad-mm", type=float, required=True)
    p_v.add_argument("--thickness-mm", type=float, default=1.6)
    p_v.add_argument("--layers", type=int, default=4)
    p_v.add_argument("--json", action="store_true")

    p_fn = sub.add_parser("fab-notes", help="Generate factory-ready FAB_SPEC_NOTES.md from design_spec.json")
    p_fn.add_argument("--spec", type=Path, required=True)
    p_fn.add_argument("--finish", default="Lead-Free HASL")
    p_fn.add_argument("--mask-color", default="Green")
    p_fn.add_argument("--thickness-mm", type=float, default=1.6)
    p_fn.add_argument("--out", type=Path, required=True)

    args = ap.parse_args()
    if args.cmd == "fab-notes":
        spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
        md = generate_fab_notes(spec, finish=args.finish, mask_color=args.mask_color, thickness_mm=args.thickness_mm)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
        print(f"Generated fabrication notes -> {args.out}")
        return 0

    if args.cmd == "clearance":
        res = calc_clearance(args.voltage_v, coated=not args.uncoated)
    else:
        res = check_via_dfm(args.drill_mm, args.pad_mm, args.thickness_mm, args.layers)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if args.cmd == "clearance":
            print(
                f"IPC-2221B Spacing ({res['peakVoltageV']}V): "
                f"Ext={'Coated' if res['coated'] else 'Uncoated'} >= {res['recommendedExternalMm']}mm ({res['recommendedExternalMil']}mil) | "
                f"Internal >= {res['internalMinMm']}mm"
            )
            for a in res["advisories"]:
                print(f"  [ADV]  {a}")
        else:
            print(
                f"Via DFM ({res['layers']}L, {res['drillMm']}/{res['padMm']}mm @ {res['thicknessMm']}mm): "
                f"AR={res['annularRingMm']}mm | Aspect={res['aspectRatio']}:1 | Tier={res['fabTier']}"
            )
            for w in res["warnings"]:
                print(f"  [WARN] {w}")
            for f in res["failures"]:
                print(f"  [FAIL] {f}")
            print(f"RESULT: {'PASS' if res['ok'] else 'FAIL'}")

    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
