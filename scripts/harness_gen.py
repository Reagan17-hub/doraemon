#!/usr/bin/env python3
"""
harness_gen.py - External Connector Pinout, Wire-Color & Harness Spec Generator (`eda_skill.py harness`).

Extracts external connectors (`J*`, `CON*`, `CN*`, `H*`) from schematic plan JSONs (`--plans`)
and/or `design_spec.json` (`--spec`), maps every pin to its net and standard harness wire color,
flags critical polarity hazards (e.g. JST-PH 2.0mm LiPo +/- reversal), and emits:
  - `HARNESS_SPEC.md` (connector-by-connector pinout tables, wire gauge/color guide & polarity checks)
  - `harness_pinout.svg` (clean, color-coded connector pinout reference card for lab bench & Portal)

Usage:
  python scripts/harness_gen.py --spec design_spec.json --plans sch_plans/*.json --out-md HARNESS_SPEC.md --out-svg harness_pinout.svg
"""
from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path


def _wire_color(net: str) -> tuple[str, str]:
    """Return (color_name, hex_code) for a given net name."""
    u = (net or "").upper()
    if any(k in u for k in ("GND", "VSS", "PGND", "AGND")):
        return ("Black", "#1e293b")
    if any(k in u for k in ("VBUS", "5V", "VIN", "VBAT", "BAT+", "12V", "24V")):
        return ("Red", "#ef4444")
    if "3V3" in u or "3.3V" in u or "VDD" in u or "VCC" in u:
        return ("Orange", "#f97316")
    if "SDA" in u or "DM" in u or "D-" in u or "MOSI" in u:
        return ("Blue", "#3b82f6")
    if "SCL" in u or "DP" in u or "D+" in u or "SCK" in u or "CLK" in u:
        return ("Yellow", "#eab308")
    if "TX" in u or "MISO" in u or "SWDIO" in u:
        return ("Green", "#10b981")
    if "RX" in u or "CS" in u or "SWCLK" in u:
        return ("Purple", "#a855f7")
    if "RST" in u or "NRST" in u or "EN" in u or "BOOT" in u:
        return ("Brown", "#92400e")
    if "CC1" in u or "CC2" in u:
        return ("Gray", "#64748b")
    return ("White", "#cbd5e1")


def _extract_connectors(spec: dict, plan_paths: list[Path]) -> list[dict]:
    connectors: list[dict] = []
    seen_des: set[str] = set()

    for pp in plan_paths:
        if not pp.exists():
            continue
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        # Build pin->net lookup from wires/labels/bus/parts
        part_pin_nets: dict[str, dict[str, str]] = {}
        for p in plan.get("parts") or []:
            des = str(p.get("designator") or "")
            if not des:
                continue
            pins_map = p.get("pins") or p.get("pinNets") or {}
            if isinstance(pins_map, dict):
                part_pin_nets.setdefault(des, {}).update({str(k): str(v) for k, v in pins_map.items()})
        for st in plan.get("sideStubs") or []:
            des = str(st.get("ref") or st.get("designator") or "")
            for item in st.get("pins") or []:
                pin = str(item.get("pin") or "")
                net = str(item.get("net") or "")
                if des and pin and net:
                    part_pin_nets.setdefault(des, {})[pin] = net
        for net_entry in plan.get("nets") or []:
            nname = str(net_entry.get("name") or "")
            for conn in net_entry.get("connections") or net_entry.get("pins") or []:
                if isinstance(conn, str) and "." in conn:
                    d, pn = conn.split(".", 1)
                    part_pin_nets.setdefault(d.strip(), {})[pn.strip()] = nname
                elif isinstance(conn, dict):
                    d = str(conn.get("ref") or conn.get("designator") or "")
                    pn = str(conn.get("pin") or "")
                    if d and pn and nname:
                        part_pin_nets.setdefault(d, {})[pn] = nname

        for p in plan.get("parts") or []:
            des = str(p.get("designator") or "")
            if not re.match(r"^(J|CON|CN|H)\d+", des.upper()) or des in seen_des:
                continue
            seen_des.add(des)
            name = str(p.get("name") or p.get("value") or p.get("comment") or p.get("lcsc") or "Connector")
            lcsc = str(p.get("lcsc") or "")
            pmap = part_pin_nets.get(des, {})
            pins_list = []
            for pin_k in sorted(pmap.keys(), key=lambda s: (int(re.sub(r"\D+", "", s) or 999), s)):
                net = pmap[pin_k]
                cname, chex = _wire_color(net)
                pins_list.append({"pin": pin_k, "net": net, "color": cname, "hex": chex})

            # Infer sensible default pinout if schematic plan uses implicit symbol pins (e.g. TYPE-C-31-M-12)
            if not pins_list:
                up = (name + " " + lcsc).upper()
                if "C165948" in up or "TYPE-C" in up or "USB" in up:
                    for pk, nt in [("A4/B9", "VBUS"), ("A6/B6", "USB_DP"), ("A7/B7", "USB_DM"), ("A5", "USB_CC1"), ("B5", "USB_CC2"), ("A1/B12", "GND")]:
                        cname, chex = _wire_color(nt)
                        pins_list.append({"pin": pk, "net": nt, "color": cname, "hex": chex})
                elif "BAT" in up or "LIPO" in up or "PH" in up:
                    for pk, nt in [("1", "VBAT"), ("2", "GND")]:
                        cname, chex = _wire_color(nt)
                        pins_list.append({"pin": pk, "net": nt, "color": cname, "hex": chex})
                else:
                    pins_list.append({"pin": "1", "net": "SIGNAL_1", "color": "White", "hex": "#cbd5e1"})

            connectors.append({
                "designator": des,
                "name": name,
                "lcsc": lcsc,
                "source": pp.name,
                "pins": pins_list,
                "hazards": _detect_hazards(des, name, pins_list),
            })

    # Also synthesize virtual interface headers from design_spec.json pin_allocation (DBG/UART/SWD, I2C, FPC) if not already listed
    pin_alloc = (spec.get("pin_allocation") or {}).get("pins") or []
    by_bus: dict[str, list[dict]] = {}
    for p in pin_alloc:
        bus = str(p.get("bus") or "").upper()
        if bus in ("DBG", "UART", "SWD", "I2C", "I2C1", "SPI1"):
            by_bus.setdefault(bus, []).append(p)
    for bus, plist in sorted(by_bus.items()):
        vdes = f"HDR_{bus}"
        if any(bus in c["name"].upper() for c in connectors):
            continue
        pins_list = []
        idx = 1
        cname, chex = _wire_color("3V3")
        pins_list.append({"pin": str(idx), "net": "3V3", "color": cname, "hex": chex}); idx += 1
        for p in plist:
            nt = str(p.get("net") or p.get("role") or "")
            cname, chex = _wire_color(nt)
            pins_list.append({"pin": str(idx), "net": f"{nt} ({p.get('mcu_pin', '')})", "color": cname, "hex": chex}); idx += 1
        cname, chex = _wire_color("GND")
        pins_list.append({"pin": str(idx), "net": "GND", "color": cname, "hex": chex})
        connectors.append({
            "designator": vdes,
            "name": f"{bus} Interface Header (from design_spec)",
            "lcsc": "-",
            "source": "design_spec.json",
            "pins": pins_list,
            "hazards": [],
        })

    # Check if LiPo battery block exists in spec and add JST-PH polarity warning
    corpus = json.dumps(spec.get("functional_blocks") or [], ensure_ascii=False).upper()
    if ("LIPO" in corpus or "TP4056" in corpus or "BATTERY" in corpus) and not any("BAT" in c["name"].upper() for c in connectors):
        connectors.append({
            "designator": "J_BAT",
            "name": "1S LiPo Battery JST-PH 2.0mm (2-Pin)",
            "lcsc": "C131337",
            "source": "design_spec.json",
            "pins": [
                {"pin": "1", "net": "VBAT (+3.0..4.2V)", "color": "Red", "hex": "#ef4444"},
                {"pin": "2", "net": "GND (-)", "color": "Black", "hex": "#1e293b"},
            ],
            "hazards": ["CRITICAL: Verify JST-PH 2.0mm Red(+)/Black(-) polarity with DMM before plugging LiPo! Off-the-shelf battery packs vary by vendor."],
        })

    return connectors


def _detect_hazards(des: str, name: str, pins: list[dict]) -> list[str]:
    hazards: list[str] = []
    up = (des + " " + name + " " + " ".join(p["net"] for p in pins)).upper()
    if "VBAT" in up or "LIPO" in up or "JST-PH" in up:
        hazards.append("CRITICAL: Verify Red(+)/Black(-) LiPo JST-PH polarity before mating — reverse polarity destroys charger IC instantly.")
    if "VBUS" in up and "5V" in up:
        hazards.append("Ensure USB-C receptacle shell is grounded and CC1/CC2 have independent 5.1k pulldowns.")
    return hazards


def render_svg(proj_name: str, connectors: list[dict]) -> str:
    cols = 2
    card_w = 340
    gap = 20
    pad = 24
    rows_h: list[int] = []
    card_heights = [56 + len(c["pins"]) * 24 + (22 if c["hazards"] else 8) for c in connectors] or [120]
    for i in range(0, len(card_heights), cols):
        rows_h.append(max(card_heights[i:i + cols]))

    svg_w = pad * 2 + cols * card_w + (cols - 1) * gap
    svg_h = 68 + sum(rows_h) + max(0, len(rows_h) - 1) * gap + pad

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {svg_w} {svg_h}" width="{svg_w}" height="{svg_h}" style="background:#0f172a;font-family:Segoe UI,Arial,sans-serif;border-radius:10px">',
        f'<text x="{pad}" y="30" fill="#f8fafc" font-size="16" font-weight="700">Connector Pinout &amp; Wire-Harness Reference — {html.escape(proj_name)}</text>',
        f'<text x="{pad}" y="49" fill="#94a3b8" font-size="11">Total Connectors/Headers: {len(connectors)} | Color-coded standard harness convention (Red=PWR, Black=GND, Blue=SDA/DM, Yellow=SCL/DP)</text>',
    ]

    y_cur = 66
    for r_idx, rh in enumerate(rows_h):
        for c_idx in range(cols):
            idx = r_idx * cols + c_idx
            if idx >= len(connectors):
                continue
            conn = connectors[idx]
            x = pad + c_idx * (card_w + gap)
            ch = card_heights[idx]
            parts.append(f'<rect x="{x}" y="{y_cur}" width="{card_w}" height="{ch}" rx="8" fill="#1e293b" stroke="#334155" stroke-width="1.5" />')
            parts.append(f'<text x="{x+14}" y="{y_cur+24}" fill="#38bdf8" font-size="13" font-weight="700">{html.escape(conn["designator"])}</text>')
            parts.append(f'<text x="{x+88}" y="{y_cur+24}" fill="#e2e8f0" font-size="11.5">{html.escape(conn["name"][:34])}</text>')
            parts.append(f'<line x1="{x+10}" y1="{y_cur+34}" x2="{x+card_w-10}" y2="{y_cur+34}" stroke="#334155" stroke-width="1" />')

            py = y_cur + 52
            for pin in conn["pins"]:
                parts.append(f'<rect x="{x+14}" y="{py-11}" width="42" height="16" rx="3" fill="#0f172a" stroke="#475569" stroke-width="1" />')
                parts.append(f'<text x="{x+35}" y="{py+1}" text-anchor="middle" fill="#cbd5e1" font-size="10" font-weight="700">{html.escape(pin["pin"])}</text>')
                parts.append(f'<circle cx="{x+70}" cy="{py-3}" r="5.5" fill="{pin["hex"]}" stroke="#f8fafc" stroke-width="0.9" />')
                parts.append(f'<text x="{x+84}" y="{py+1}" fill="#f1f5f9" font-size="11">{html.escape(pin["net"][:26])}</text>')
                parts.append(f'<text x="{x+card_w-14}" y="{py+1}" text-anchor="end" fill="#94a3b8" font-size="10">{html.escape(pin["color"])}</text>')
                py += 24
            if conn["hazards"]:
                parts.append(f'<text x="{x+14}" y="{py+4}" fill="#fbbf24" font-size="9.5">! {html.escape(conn["hazards"][0][:54])}</text>')
        y_cur += rh + gap

    parts.append("</svg>")
    return "\n".join(parts)


def render_markdown(proj_name: str, connectors: list[dict]) -> str:
    lines = [
        f"# Connector Pinout & Wire-Harness Specification — {proj_name}",
        "",
        f"- **Total Connectors / Headers**: `{len(connectors)}`",
        "- **Wire Gauge Guidance**: `22–24 AWG` for power rails (`VBUS`/`VBAT`/`5V`/`GND`), `26–28 AWG` for signal buses (`I2C`/`SPI`/`UART`).",
        "",
    ]
    for c in connectors:
        lines.extend([
            f"## `{c['designator']}` — {c['name']} (`LCSC: {c['lcsc'] or '-'}`)",
            "",
            "| Pin | Net / Signal | Recommended Wire Color |",
            "| --- | --- | --- |",
        ])
        for p in c["pins"]:
            lines.append(f"| `{p['pin']}` | `{p['net']}` | {p['color']} |")
        for h in c["hazards"]:
            lines.append(f"\n> **WARNING**: {h}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract connector pinouts, wire colors & polarity warnings into Markdown + SVG.")
    ap.add_argument("--spec", required=True, help="Path to design_spec.json")
    ap.add_argument("--plans", nargs="*", default=[], help="Optional schematic plan JSON files")
    ap.add_argument("--out-md", help="Output Markdown path (e.g. HARNESS_SPEC.md)")
    ap.add_argument("--out-svg", help="Output SVG pinout diagram path (e.g. harness_pinout.svg)")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    proj_name = (spec.get("project") or {}).get("friendly_name") or Path(args.spec).parent.name
    connectors = _extract_connectors(spec, [Path(p) for p in args.plans])

    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_markdown(proj_name, connectors), encoding="utf-8")
    if args.out_svg:
        p = Path(args.out_svg)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_svg(proj_name, connectors), encoding="utf-8")

    res = {"ok": True, "project": proj_name, "connectorCount": len(connectors), "connectors": connectors}
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"[HARNESS] Extracted {len(connectors)} connectors/headers for '{proj_name}'")
        for c in connectors:
            print(f"  - {c['designator']:10s} ({len(c['pins'])} pins): {c['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
