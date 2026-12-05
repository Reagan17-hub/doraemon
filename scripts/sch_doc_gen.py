#!/usr/bin/env python3
"""
sch_doc_gen.py - Automated schematic architecture diagram & peer-review pack generator.

Compiles one or more `sch_page_plan.json` blueprints (plus optional `design_spec.json`)
into a publication-ready Markdown review package (`sch_review_pack.md`):
  1. Sheet & component inventory summary
  2. Auto-derived Power Tree Mermaid diagram (`flowchart LR`)
  3. Functional Block Signal-Interconnect Mermaid diagram (`flowchart LR`)
  4. Complete signal/power net connectivity matrix
  5. Block-tailored Schematic Peer-Review Sign-Off Checklist (USB-C, LiPo, Buck, XTAL,
     I2C, MOSFET driver, RS-485/CAN, MCU strapping, LED matrix)

Usage:
  python scripts/sch_doc_gen.py --plans sch_plans/*_plan.json [--spec design_spec.json] --out sch_review_pack.md
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

POWER_RAILS = {"VBUS", "5V", "+5V", "VSYS", "VBAT", "3V3", "+3V3", "3.3V", "1V8", "12V", "GND", "VSS", "AGND", "DGND"}


def _in_block(x: float, y: float, b: dict) -> bool:
    return b["x"] <= x <= b["x"] + b["width"] and b["y"] <= y <= b["y"] + b["height"]


def _collect_plan_graph(plans: list[tuple[str, dict]]) -> dict:
    blocks_by_id: dict[str, dict] = {}
    comp_to_block: dict[str, str] = {}
    nets: dict[str, dict] = {}  # net -> {pins: set, pages: set, blocks: set}
    unique_lcsc: set[str] = set()
    total_comps = 0
    page_rows: list[dict] = []

    for src, plan in plans:
        pname = str(plan.get("pageName") or Path(src).stem)
        p_blocks = plan.get("blocks") or []
        p_comps = plan.get("components") or []
        total_comps += len(p_comps)
        page_rows.append({
            "pageName": pname,
            "sheetSize": plan.get("sheetSize", "A3"),
            "blocks": len(p_blocks),
            "components": len(p_comps),
            "noConnects": len(plan.get("noConnects") or []),
        })

        for b in p_blocks:
            bid = str(b.get("id") or f"{pname}_BLK")
            blocks_by_id[bid] = {"id": bid, "title": str(b.get("title") or bid), "page": pname}

        for c in p_comps:
            des = str(c.get("designator") or "").strip()
            lcsc = str(c.get("lcsc") or "").strip().upper()
            if lcsc:
                unique_lcsc.add(lcsc)
            assigned_blk = str(c.get("block") or "").strip()
            if not assigned_blk:
                cx, cy = float(c.get("x", 0)), float(c.get("y", 0))
                for b in p_blocks:
                    if _in_block(cx, cy, b):
                        assigned_blk = str(b.get("id") or "")
                        break
            if des:
                comp_to_block[des] = assigned_blk or pname

        def _reg(net_name: str, pin_ref: str) -> None:
            n = net_name.strip()
            if not n:
                return
            entry = nets.setdefault(n, {"pins": set(), "pages": set(), "blocks": set()})
            entry["pins"].add(pin_ref)
            entry["pages"].add(pname)
            des = pin_ref.split(".", 1)[0].strip()
            if des in comp_to_block:
                entry["blocks"].add(comp_to_block[des])

        for conn in (plan.get("connections") or []):
            n = str(conn.get("net") or "")
            _reg(n, str(conn.get("from") or ""))
            _reg(n, str(conn.get("to") or ""))
        for bus in (plan.get("buses") or []):
            n = str(bus.get("net") or "")
            for t in (bus.get("taps") or []):
                _reg(n, str(t))
        for ss in (plan.get("sideStubs") or []):
            des = str(ss.get("comp") or "")
            for p in (ss.get("pins") or []):
                _reg(str(p.get("net") or ""), f"{des}.{p.get('pin', '')}")
        for sc in (plan.get("staircases") or []):
            des = str(sc.get("comp") or "")
            for p in (sc.get("pins") or []):
                _reg(str(p.get("net") or ""), f"{des}.{p.get('pin', '')}")

    return {
        "pages": page_rows,
        "blocks": blocks_by_id,
        "nets": nets,
        "totalComponents": total_comps,
        "uniqueLcsc": len(unique_lcsc),
    }


def generate_review_markdown(plans: list[tuple[str, dict]], spec: dict | None = None) -> str:
    g = _collect_plan_graph(plans)
    proj_name = (spec or {}).get("project", {}).get("friendly_name") or "Hardware Schematic"
    nets = g["nets"]
    blocks = g["blocks"]

    power_present = sorted(n for n in nets if n.upper() in POWER_RAILS)
    signal_nets = sorted(n for n in nets if n.upper() not in POWER_RAILS)

    lines = [
        f"# Schematic Architecture & Peer-Review Pack — {proj_name}",
        "",
        "## 1. Schematic Overview",
        "",
        f"- **Sheets**: {len(g['pages'])}",
        f"- **Total Components**: {g['totalComponents']} ({g['uniqueLcsc']} unique LCSC SKUs)",
        f"- **Power/Ground Rails**: {', '.join(f'`{r}`' for r in power_present) or 'None'}",
        f"- **Named Signal Nets**: {len(signal_nets)}",
        "",
        "| Page | Size | Blocks | Components | Explicit NoConnects |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    for pr in g["pages"]:
        lines.append(f"| `{pr['pageName']}` | {pr['sheetSize']} | {pr['blocks']} | {pr['components']} | {pr['noConnects']} |")

    # 2. Power Tree Mermaid
    lines.extend(["", "## 2. Power Distribution Tree", "", "```mermaid", "flowchart LR"])
    upper_rails = {r.upper() for r in power_present}
    edges_added = 0
    if "VBUS" in upper_rails and "5V" in upper_rails:
        lines.append('  VBUS["USB-C VBUS"] -->|"PPTC Fuse"| R5V["5V Rail"]')
        edges_added += 1
    if "VBUS" in upper_rails and "VBAT" in upper_rails:
        lines.append('  VBUS["USB-C VBUS"] -->|"TP4056 Charger"| VBAT["VBAT (1S LiPo)"]')
        edges_added += 1
    if "VSYS" in upper_rails:
        if "VBUS" in upper_rails:
            lines.append('  VBUS["USB-C VBUS"] -->|"SS34 Power-Path"| VSYS["VSYS Rail"]')
            edges_added += 1
        if "VBAT" in upper_rails:
            lines.append('  VBAT["VBAT (1S LiPo)"] -->|"AO3401A P-MOS"| VSYS["VSYS Rail"]')
            edges_added += 1
    if "3V3" in upper_rails:
        src_rail = "R5V" if "5V" in upper_rails else ("VSYS" if "VSYS" in upper_rails else "VBUS")
        src_lbl = "5V Rail" if src_rail == "R5V" else ("VSYS Rail" if src_rail == "VSYS" else "VBUS")
        reg_lbl = "Buck / LDO Regulator" if any("BUCK" in bid for bid in blocks) else "3V3 LDO Regulator"
        lines.append(f'  {src_rail}["{src_lbl}"] -->|"{reg_lbl}"| R3V3["3V3 Core Rail"]')
        edges_added += 1
    if edges_added == 0:
        for r in power_present:
            if r.upper() != "GND":
                lines.append(f'  RAIL_{r.replace("+", "P")}["{r}"]')
    lines.append("```")

    # 3. Block Interconnect Mermaid
    blk_edges: dict[tuple[str, str], list[str]] = {}
    for snet in signal_nets:
        blks = sorted(b for b in nets[snet]["blocks"] if b in blocks)
        for i in range(len(blks)):
            for j in range(i + 1, len(blks)):
                blk_edges.setdefault((blks[i], blks[j]), []).append(snet)

    lines.extend(["", "## 3. Functional Block Signal Interconnect", "", "```mermaid", "flowchart LR"])
    for bid, binfo in sorted(blocks.items()):
        safe_title = binfo["title"].replace('"', "'")
        lines.append(f'  {bid}["{safe_title} ({binfo["page"]})"]')
    for (b1, b2), snets in sorted(blk_edges.items()):
        lbl = ", ".join(snets[:4]) + (f" +{len(snets) - 4}" if len(snets) > 4 else "")
        lines.append(f'  {b1} <-->|"{lbl}"| {b2}')
    lines.append("```")

    # 4. Signal Net Connectivity Table
    lines.extend([
        "",
        "## 4. Named Signal & Bus Matrix",
        "",
        "| Signal Net | Sheets | Pin Count | Connected Pins (sample) |",
        "| --- | --- | ---: | --- |",
    ])
    for snet in signal_nets:
        info = nets[snet]
        pins_sorted = sorted(info["pins"])
        sample = ", ".join(f"`{p}`" for p in pins_sorted[:6])
        if len(pins_sorted) > 6:
            sample += f" *(+{len(pins_sorted) - 6} more)*"
        pgs = ", ".join(f"`{p}`" for p in sorted(info["pages"]))
        lines.append(f"| `{snet}` | {pgs} | {len(pins_sorted)} | {sample} |")

    # 5. Tailored Peer-Review Sign-Off Checklist
    all_blk_text = " ".join(f"{k} {v['title']}" for k, v in blocks.items()).upper()
    checklist = [
        "- [ ] **10-Grid & Visual Readability**: All symbols align to exact 10-grid (`0 NETOBJECTONGRID`), upright Power/GND flags separated `>= 40` units, zero title-block intrusions.",
        "- [ ] **ERC & Netlist Integrity**: `SCH_Drc.check()` = 0 violations, `0` single-pin nets, `0` split power-rail aliases (`3V3` vs `3.3V`).",
    ]
    if "USB" in all_blk_text or "VBUS" in upper_rails:
        checklist.append("- [ ] **USB-C Input Hygiene**: Verify `CC1` & `CC2` each have an independent `5.1kΩ 1%` pulldown to `GND`, PPTC hold current `>= 1.25 × I_peak`, and `USBLC6` ESD placed at connector.")
    if "LIPO" in all_blk_text or "TP4056" in all_blk_text or "VBAT" in upper_rails:
        checklist.append("- [ ] **LiPo Charger & Power-Path**: Verify `R_prog` matches battery `<= 0.5C` charge rate and P-MOSFET (`AO3401A`) body diode blocks USB back-feed into `VBAT`.")
    if "BUCK" in all_blk_text:
        checklist.append("- [ ] **Buck DC-DC Regulation**: Verify `V_out = V_ref × (1 + R_top / R_bot)` with 1% resistors, inductor saturation current `>= 1.5 × I_peak`, and tight SW/GND loop.")
    if "XTAL" in all_blk_text or "OSC_IN" in nets:
        checklist.append("- [ ] **Crystal Oscillator**: Verify `C1 = C2 ≈ 2 × (C_L - C_stray)` C0G/NP0 load capacitors and crystal metal lid pins grounded.")
    if "I2C" in all_blk_text or any("I2C" in n.upper() for n in signal_nets):
        checklist.append("- [ ] **I2C Bus Pull-Ups**: Verify pull-up value (`4.7kΩ` @ 100kHz / `2.2kΩ` @ 400kHz) and MCU 5V-tolerance if pulled up above `VDD`.")
    if "MOSFET" in all_blk_text or "BUZZ" in all_blk_text:
        checklist.append("- [ ] **Inductive / MOSFET Stage**: Verify antiparallel flyback diode cathode tied to positive load rail and `10kΩ` gate pulldown on MCU side of gate resistor.")
    if "RS485" in all_blk_text or "CAN" in all_blk_text:
        checklist.append("- [ ] **RS-485 / CAN Interface**: Verify `120Ω` bus termination placement, TVS ESD clamp (`SM712`), and transceiver `DE/RE` default pull state.")
    if "MAT_" in all_blk_text or "MATRIX" in all_blk_text:
        checklist.append("- [ ] **LED Matrix Page**: Verify LED polarity consistency across rows/columns, `hideName: true` readability, and driver current-limiting resistor sizing.")
    if "MCU" in all_blk_text or "DBG" in all_blk_text:
        checklist.append("- [ ] **MCU Strapping & Debug**: Verify `NRST` pull-up + `100nF` RC, deterministic `BOOT0`/`BOOT1` pulldowns, accessible SWD header, and explicit `NoConnect` markers on unused pins.")

    lines.extend(["", "## 5. Tailored Schematic Peer-Review Checklist", "", *checklist, ""])
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate schematic architecture diagrams & peer-review pack")
    ap.add_argument("--plans", nargs="+", type=Path, required=True, help="One or more sch_page_plan.json files")
    ap.add_argument("--spec", type=Path, help="Optional design_spec.json for project metadata")
    ap.add_argument("--out", type=Path, required=True, help="Output Markdown review pack path")
    args = ap.parse_args()

    loaded = [(p.name, json.loads(p.read_text(encoding="utf-8-sig"))) for p in args.plans]
    spec = json.loads(args.spec.read_text(encoding="utf-8-sig")) if args.spec else None
    md = generate_review_markdown(loaded, spec=spec)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(md, encoding="utf-8")
    print(f"Generated schematic review pack -> {args.out} ({len(loaded)} sheets)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
