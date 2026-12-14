#!/usr/bin/env python3
"""
pcb_mech_check.py - 3D PCB Z-height envelope & mechanical enclosure clearance auditor.

Maps placed components (from `pcb_placement_plan.json` or exported `PnP.csv` + `BOM.csv`)
to realistic component Z-heights (mm) and checks:
  1. Maximum Top-side and Bottom-side component height envelopes
  2. Total PCBA stack height (`max_top_z + pcb_thickness_mm + max_bot_z`) vs `--max-total-z-mm`
  3. Per-side enclosure ceiling violations (`--max-top-z-mm`, `--max-bot-z-mm`)
  4. Tallest governing components per face (Top-5 drivers of enclosure thickness)

Usage:
  python scripts/pcb_mech_check.py --placement pcb_placement_plan.json --max-top-z-mm 9.0 --max-bot-z-mm 2.5 [--json]
  python scripts/pcb_mech_check.py --pnp Board_PnP.csv --bom Board_BOM.csv --max-total-z-mm 12.0
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jlc_stock_check import parse_bom_csv  # noqa: E402
from render_dashboard import load_pnp_points  # noqa: E402

LCSC_HEIGHT_MM = {
    "C2913202": 3.20,  # ESP32-S3-WROOM-1
    "C3001172": 1.60,  # CH32V203C8T6 LQFP-48
    "C165948":  3.26,  # USB-C 16P
    "C2691448": 8.50,  # 2.54mm 1x4 Header
    "C131337":  6.00,  # JST-PH 2P
    "C131338":  6.00,  # JST-PH 3P
    "C692461":  2.50,  # Tactile switch
    "C167220":  2.00,  # 2.2uH shielded inductor
    "C8678":    2.30,  # SS34 SMA
    "C6186":    1.80,  # AMS1117 SOT-223
    "C16581":   1.75,  # TP4056 ESOP-8
    "C8963":    1.75,  # SP3485 SOP-8
    "C82942":   1.25,  # ME6211 SOT-23-5
    "C78989":   1.25,  # SY8089 SOT-23-5
    "C2827654": 1.25,  # USBLC6 SOT-23-6
    "C20917":   1.15,  # AO3400A SOT-23
    "C15127":   1.15,  # AO3401A SOT-23
    "C2128":    1.10,  # 1N4148WS SOD-323
    "C9002":    0.80,  # SMD3225 XTAL
    "C883111":  0.85,  # 0805 PPTC
    "C159801":  1.35,  # 0805 22uF
    "C96446":   0.90,  # 0603 10uF
    "C307331":  0.45,  # 0402 100nF
    "C264407":  0.55,  # 0402 LED
    "C95299":   3.20,  # SMD Buzzer
}

PREFIX_HEIGHT_MM = {
    "J": 6.0,
    "SW": 2.5,
    "BZ": 4.0,
    "L": 2.2,
    "U": 1.75,
    "Q": 1.15,
    "D": 1.1,
    "Y": 0.9,
    "F": 0.9,
    "C": 0.7,
    "R": 0.5,
    "LED": 0.6,
}


def _prefix(des: str) -> str:
    m = re.match(r"^[A-Za-z]+", des)
    return m.group(0).upper() if m else ""


def _estimate_z_mm(des: str, lcsc: str) -> float:
    if lcsc and lcsc.upper() in LCSC_HEIGHT_MM:
        return LCSC_HEIGHT_MM[lcsc.upper()]
    return PREFIX_HEIGHT_MM.get(_prefix(des), 1.5)


def audit_mech_z(
    parts: list[dict],
    pcb_thickness_mm: float = 1.6,
    max_top_z_mm: float | None = None,
    max_bot_z_mm: float | None = None,
    max_total_z_mm: float | None = None,
) -> dict:
    failures: list[str] = []
    warnings: list[str] = []

    top_parts: list[dict] = []
    bot_parts: list[dict] = []

    for p in parts:
        des = p["des"]
        lcsc = p.get("lcsc", "")
        layer = "Bottom" if str(p.get("layer", "")).lower().startswith("b") else "Top"
        z_mm = float(p.get("z_mm") or _estimate_z_mm(des, lcsc))
        rec = {"designator": des, "lcsc": lcsc, "layer": layer, "z_mm": round(z_mm, 2)}
        if layer == "Bottom":
            bot_parts.append(rec)
            if max_bot_z_mm is not None and z_mm > max_bot_z_mm:
                failures.append(f"Bottom component {des} ({lcsc or 'est'}) height {z_mm:.2f}mm > max Bottom Z {max_bot_z_mm:.2f}mm")
        else:
            top_parts.append(rec)
            if max_top_z_mm is not None and z_mm > max_top_z_mm:
                failures.append(f"Top component {des} ({lcsc or 'est'}) height {z_mm:.2f}mm > max Top Z {max_top_z_mm:.2f}mm")

    top_parts.sort(key=lambda r: (-r["z_mm"], r["designator"]))
    bot_parts.sort(key=lambda r: (-r["z_mm"], r["designator"]))

    max_top = top_parts[0]["z_mm"] if top_parts else 0.0
    max_bot = bot_parts[0]["z_mm"] if bot_parts else 0.0
    total_z = round(max_top + pcb_thickness_mm + max_bot, 2)

    if max_total_z_mm is not None and total_z > max_total_z_mm:
        failures.append(
            f"Total PCBA stack height {total_z:.2f}mm (Top {max_top:.2f} + PCB {pcb_thickness_mm:.2f} + Bot {max_bot:.2f}) > max {max_total_z_mm:.2f}mm"
        )
    if max_top > 5.0 and max_bot > 3.0:
        warnings.append(f"Tall components on BOTH sides (Top {max_top:.1f}mm & Bottom {max_bot:.1f}mm) complicate SMT reflow & wave/fixture support")

    return {
        "ok": len(failures) == 0,
        "pcbThicknessMm": pcb_thickness_mm,
        "maxTopZMm": max_top,
        "maxBottomZMm": max_bot,
        "totalStackZMm": total_z,
        "tallestTop": top_parts[:5],
        "tallestBottom": bot_parts[:5],
        "warnings": warnings,
        "failures": failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="3D PCB Z-height envelope & enclosure clearance auditor")
    ap.add_argument("--placement", type=Path, help="pcb_placement_plan.json")
    ap.add_argument("--pnp", type=Path, help="Exported Pick-and-Place CSV")
    ap.add_argument("--bom", type=Path, help="Optional BOM CSV to enrich LCSC part IDs")
    ap.add_argument("--pcb-thickness-mm", type=float, default=1.6)
    ap.add_argument("--max-top-z-mm", type=float)
    ap.add_argument("--max-bot-z-mm", type=float)
    ap.add_argument("--max-total-z-mm", type=float)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not args.placement and not args.pnp:
        print("Error: provide --placement or --pnp", file=sys.stderr)
        return 2

    bom_map: dict[str, str] = {}
    try:
        bom_rows = parse_bom_csv(args.bom) if args.bom else []
    except (OSError, ValueError, csv.Error) as exc:
        print(json.dumps({"ok": False, "failures": [str(exc)]}) if args.json else f"[FAIL] {exc}")
        return 1
    for code, _qty, dstr in bom_rows:
        for d in re.split(r"[,;\s]+", dstr):
            if d.strip():
                bom_map[d.strip().upper()] = code

    parts: list[dict] = []
    if args.placement and args.placement.exists():
        data = json.loads(args.placement.read_text(encoding="utf-8-sig"))
        for p in (data.get("placements") or []):
            des = str(p.get("designator") or "").strip()
            if des:
                parts.append({
                    "des": des,
                    "lcsc": str(p.get("lcsc") or bom_map.get(des.upper(), "")),
                    "layer": p.get("layer", "Top"),
                })
    elif args.pnp and args.pnp.exists():
        for p in load_pnp_points(args.pnp):
            des = str(p["des"]).strip()
            parts.append({"des": des, "lcsc": bom_map.get(des.upper(), ""), "layer": p.get("layer", "Top")})

    rep = audit_mech_z(
        parts,
        pcb_thickness_mm=args.pcb_thickness_mm,
        max_top_z_mm=args.max_top_z_mm,
        max_bot_z_mm=args.max_bot_z_mm,
        max_total_z_mm=args.max_total_z_mm,
    )

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(
            f"3D PCB Z-Height Audit: Top={rep['maxTopZMm']}mm | PCB={rep['pcbThicknessMm']}mm | "
            f"Bottom={rep['maxBottomZMm']}mm | Total={rep['totalStackZMm']}mm"
        )
        if rep["tallestTop"]:
            t_str = ", ".join(f"{r['designator']}({r['z_mm']}mm)" for r in rep["tallestTop"][:5])
            print(f"  [TOP]  Tallest: {t_str}")
        if rep["tallestBottom"]:
            b_str = ", ".join(f"{r['designator']}({r['z_mm']}mm)" for r in rep["tallestBottom"][:5])
            print(f"  [BOT]  Tallest: {b_str}")
        for w in rep["warnings"]:
            print(f"  [WARN] {w}")
        for f in rep["failures"]:
            print(f"  [FAIL] {f}")
        print(f"RESULT: {'PASS' if rep['ok'] else 'FAIL'}")

    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
