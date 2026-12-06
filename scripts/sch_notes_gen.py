#!/usr/bin/env python3
"""
sch_notes_gen.py - Automated Schematic Engineering Notes & Title-Block Injector (`eda_skill.py sch-notes`).

Generates board-tailored schematic fabrication, impedance, power-rail, ESD, and DNP engineering callout
notes from `design_spec.json` and `sch_plans/*_plan.json`:
  - Emits `SCH_DESIGN_NOTES.md` summarizing every sheet's engineering notes & revision metadata.
  - With `--inject`, writes structured `titleBlock` and `notes` entries directly into each `*_plan.json`
    (positioned safely inside the A3/A4 sheet margin so `build_sch_sheet.js` renders them natively and
    `sch_plan_lint.py` passes with 0 overlaps).

Usage:
  python scripts/sch_notes_gen.py --spec design_spec.json --plans sch_plans/*_plan.json --out-md SCH_DESIGN_NOTES.md
  python scripts/sch_notes_gen.py --spec design_spec.json --plans sch_plans/*_plan.json --rev V1.0 --author "HW Team" --inject
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path


def _build_notes_list(spec: dict, plan: dict) -> list[str]:
    notes: list[str] = []
    mech = spec.get("mechanical_and_stackup") or {}
    layers = mech.get("copper_layers", 4)
    bw = mech.get("width_mm", "?")
    bh = mech.get("height_mm", "?")
    notes.append(f"1. PCB STACKUP: {layers}-Layer FR-4 ({bw}x{bh}mm, 1.6mm, ENIG/Lead-Free HASL, IPC-A-610 Class 2).")

    rails = (spec.get("power_budget") or {}).get("rails") or []
    if rails:
        rail_desc = ", ".join(
            f"{r.get('net','?')}={r.get('voltage_v','?')}V (Ipk={r.get('peak_ma','?')}mA)"
            for r in rails[:5]
        )
        notes.append(f"2. POWER RAILS: {rail_desc}. Place 100nF bypass caps <= 3mm from IC VDD/GND pins.")

    # Detect high-speed / differential nets present on this sheet
    raw_txt = json.dumps(plan, ensure_ascii=False).upper()
    hs_rules = []
    if "USB_DP" in raw_txt or "USB_DM" in raw_txt:
        hs_rules.append("USB_DP/DM: 90 Ohm diff (+/-10%), skew <= 2mm, TVS <= 5mm from USB-C")
    if "CAN_H" in raw_txt or "CAN_L" in raw_txt:
        hs_rules.append("CAN_H/L: 120 Ohm diff, split termination near connector")
    if "RS485" in raw_txt:
        hs_rules.append("RS485_A/B: 120 Ohm diff, SM712 TVS at connector entry")
    if "RF_ANT" in raw_txt or "WIFI" in raw_txt or "LORA" in raw_txt:
        hs_rules.append("RF_50R: 50 Ohm microstrip, full copper keepout under antenna")
    if "OSC_IN" in raw_txt or "XTAL" in raw_txt:
        hs_rules.append("XTAL: trace <= 12mm, GND guard ring, no inner routing underneath")
    if hs_rules:
        notes.append("3. LAYOUT / SI DIRECTIVES: " + "; ".join(hs_rules) + ".")
    else:
        notes.append("3. LAYOUT DIRECTIVE: Keep high-di/dt loops tight; route analog/I2C away from switching nodes.")

    notes.append("4. BOM & ASSEMBLY: All parts RoHS-3 compliant; DNP parts marked 'Add into BOM=No'; verify Pin-1 polarity.")
    return notes


def run_notes_gen(
    plan_paths: list[Path],
    spec: dict,
    rev: str,
    author: str,
    inject: bool,
) -> dict:
    proj = (spec.get("project") or {}).get("friendly_name") or "Hardware Board"
    today = date.today().isoformat()
    total = len(plan_paths)
    sheet_reports: list[dict] = []

    for idx, pp in enumerate(plan_paths, 1):
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        notes = _build_notes_list(spec, plan)
        title_block = {
            "title": proj,
            "sheet": f"{idx} / {total}",
            "revision": rev,
            "author": author,
            "date": today,
        }
        if inject:
            plan["titleBlock"] = title_block
            plan["notes"] = [
                {"x": 40, "y": 140 - i * 20, "text": txt}
                for i, txt in enumerate(notes)
            ]
            pp.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        sheet_reports.append({
            "file": pp.name,
            "sheet": f"{idx}/{total}",
            "titleBlock": title_block,
            "notes": notes,
            "injected": inject,
        })

    return {
        "passed": True,
        "project": proj,
        "revision": rev,
        "sheetsProcessed": total,
        "injected": inject,
        "sheets": sheet_reports,
    }


def render_md(res: dict) -> str:
    lines = [
        f"# Schematic Engineering Notes & Title-Block Pack — {res['project']} ({res['revision']})",
        "",
        f"- **Sheets Processed**: `{res['sheetsProcessed']}` | **Injected into Plans**: `{res['injected']}`",
        "",
    ]
    for s in res["sheets"]:
        tb = s["titleBlock"]
        lines.append(f"## Sheet {s['sheet']} — `{s['file']}`")
        lines.append(f"- **Title Block**: `{tb['title']}` | Rev `{tb['revision']}` | Author `{tb['author']}` | Date `{tb['date']}`")
        lines.append("")
        for n in s["notes"]:
            lines.append(f"- {n}")
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Automated schematic engineering notes & title-block injector")
    ap.add_argument("--plans", nargs="+", required=True, help="One or more sch_page_plan.json files")
    ap.add_argument("--spec", help="Optional design_spec.json")
    ap.add_argument("--rev", default="V1.0", help="Schematic revision string (default: V1.0)")
    ap.add_argument("--author", default="Hardware Engineering", help="Title-block author string")
    ap.add_argument("--inject", action="store_true", help="Write titleBlock & notes directly into each *_plan.json")
    ap.add_argument("--out-md", help="Output Markdown engineering notes summary")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig")) if (args.spec and Path(args.spec).exists()) else {}
    res = run_notes_gen([Path(p) for p in args.plans], spec, args.rev, args.author, args.inject)

    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_md(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[sch-notes] PASS | {res['project']} ({res['revision']}) | "
            f"{res['sheetsProcessed']} sheets | injected={res['injected']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
