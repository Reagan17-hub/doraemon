#!/usr/bin/env python3
"""
harness_gen.py - External Connector Pinout, Wire-Color & Harness Spec Generator (`eda_skill.py harness`).

Extracts external connectors (`J*`, `CON*`, `CN*`, `H*`) from schematic plan JSONs (`--plans`)
and/or `design_spec.json` (`--spec`), maps documented pins to nets and illustrative wire colors,
flags critical polarity hazards (e.g. JST-PH 2.0mm LiPo +/- reversal), and emits:
  - `HARNESS_SPEC.md` (connector pinout tables, color suggestions & polarity checks)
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

from sch_netlist_gen import compile_plans_to_netlist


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


def project_title(spec: dict) -> str:
    project = spec.get("project") or {}
    return project.get("friendly_name") or project.get("project_name") or "Hardware Board"


def _extract_connectors(spec: dict, plan_paths: list[Path], model: dict | None = None) -> list[dict]:
    """Read wired pins, never infer a physical pin order from MCU bus roles."""
    declared = {c["designator"]: c for c in (spec.get("mechanical_and_stackup") or {}).get("edge_connectors", [])}
    parts = {}
    nets: dict[str, dict[str, str]] = {}
    sources = {}
    block_names = {}

    def connect(ref, number, name):
        ref, number, name = (str(x).strip() if x is not None else "" for x in (ref, number, name))
        if not ref or not number or not name:
            return
        pins = nets.setdefault(ref, {})
        if number in pins and pins[number] != name:
            raise ValueError(f"{ref}.{number} assigned to both {pins[number]} and {name}")
        pins[number] = name

    for path in plan_paths:
        plan = json.loads(path.read_text(encoding="utf-8-sig"))
        for block in plan.get("blocks") or []:
            label = {"swd_reset_boot": "SWD Debug", "oled_i2c_fpc": "I2C OLED Display Header"}.get(block.get("template"))
            if label:
                for ref in block.get("designators") or []:
                    block_names[ref] = label
        for part in [*(plan.get("components") or []), *(plan.get("parts") or [])]:
            ref = str(part.get("designator") or "").strip()
            if not ref or not (ref in declared or re.match(r"^(?:J|CON|CN|HDR|H)(?:\d|_)", ref, re.I)):
                continue
            if ref in parts and sources[ref] != path.name:
                raise ValueError(f"Duplicate connector {ref} in {sources[ref]} and {path.name}")
            parts[ref] = part
            sources[ref] = path.name
            pinmap = part.get("pinNets") or part.get("pins")
            if isinstance(pinmap, dict):
                for number, name in pinmap.items():
                    if isinstance(name, str):
                        connect(ref, number, name)

        # Older plan files used designator in stubs and a separate list of named nets.
        for stub in plan.get("sideStubs") or []:
            if not stub.get("comp") and not stub.get("ref"):
                for pin in stub.get("pins") or []:
                    connect(stub.get("designator"), pin.get("pin"), pin.get("net"))
        for net in plan.get("nets") or []:
            for endpoint in net.get("connections") or net.get("pins") or []:
                if isinstance(endpoint, str) and "." in endpoint:
                    connect(*endpoint.split(".", 1), net.get("name"))
                elif isinstance(endpoint, dict):
                    connect(endpoint.get("ref") or endpoint.get("designator"), endpoint.get("pin"), net.get("name"))

    if plan_paths:
        # Reuse the compiler that produced pre_eda.net, including buses, stubs and staircases.
        if model is None:
            model = compile_plans_to_netlist(plan_paths)
        for net, tokens in model["nets"].items():
            for token in tokens:
                ref, number = token.split("-", 1)
                if ref in parts:
                    connect(ref, number, net)
    else:
        for ref, part in declared.items():
            parts[ref] = part
            sources[ref] = "design_spec.json"
            if isinstance(part.get("pins"), dict):
                for number, name in part["pins"].items():
                    connect(ref, number, name)

    def natural(value):
        return [int(chunk) if chunk.isdigit() else chunk for chunk in re.split(r"(\d+)", value)]

    connectors = []
    for ref in sorted(parts, key=natural):
        part = parts[ref]
        lcsc = str(part.get("lcsc") or "")
        name = str(part.get("name") or part.get("value") or part.get("comment")
                   or declared.get(ref, {}).get("type") or block_names.get(ref) or "Connector")
        pins = []
        for number in sorted(nets.get(ref, {}), key=natural):
            net = nets[ref][number]
            color, code = _wire_color(net)
            pins.append({"pin": number, "net": net, "color": color, "hex": code})
        hazards = _detect_hazards(ref, name, pins)
        if not pins:
            hazards.insert(0, "No wired pins documented. Confirm the pinout before use.")
        if not plan_paths:
            hazards.append("Spec only. Check the schematic before connecting.")
        connectors.append({"designator": ref, "name": name, "lcsc": lcsc, "source": sources[ref],
                           "pins": pins, "hazards": hazards})
    return connectors


def _detect_hazards(des: str, name: str, pins: list[dict]) -> list[str]:
    hazards: list[str] = []
    up = (des + " " + name + " " + " ".join(p["net"] for p in pins)).upper()
    if "VBAT" in up or "LIPO" in up or "JST-PH" in up:
        hazards.append("Confirm battery polarity and mating orientation.")
    if "VBUS" in up:
        hazards.append("Check USB symbol contacts and pad mapping.")
    return hazards


def render_svg(proj_name: str, connectors: list[dict]) -> str:
    cols = 2
    max_name = max((len(p["net"]) for c in connectors for p in c["pins"]), default=0)
    card_w = max(360, 175 + 8 * max_name)
    gap = 20
    pad = 24
    rows_h: list[int] = []
    card_heights = [64 + len(c["pins"]) * 24 + 16 * len(c["hazards"]) for c in connectors] or [120]
    for i in range(0, len(card_heights), cols):
        rows_h.append(max(card_heights[i:i + cols]))

    svg_w = pad * 2 + cols * card_w + (cols - 1) * gap
    svg_h = 68 + sum(rows_h) + max(0, len(rows_h) - 1) * gap + pad

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {svg_w} {svg_h}" width="{svg_w}" height="{svg_h}" style="background:#0f172a;font-family:Segoe UI,Arial,sans-serif;border-radius:10px">',
        f'<text x="{pad}" y="30" fill="#f8fafc" font-size="16" font-weight="700">Connector Pinout &amp; Wire-Harness Reference — {html.escape(proj_name)}</text>',
        f'<text x="{pad}" y="49" fill="#94a3b8" font-size="11">Connectors: {len(connectors)} | Documented pins only. Verify symbol, pad numbers and mating orientation. Colors are illustrative.</text>',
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
                parts.append(f'<text x="{x+84}" y="{py+1}" fill="#f1f5f9" font-size="11">{html.escape(pin["net"])}</text>')
                parts.append(f'<text x="{x+card_w-14}" y="{py+1}" text-anchor="end" fill="#94a3b8" font-size="10">{html.escape(pin["color"])}</text>')
                py += 24
            for hazard in conn["hazards"]:
                parts.append(f'<text x="{x+14}" y="{py+4}" fill="#fbbf24" font-size="9.5">! {html.escape(hazard)}</text>')
                py += 16
        y_cur += rh + gap

    parts.append("</svg>")
    return "\n".join(parts)


def render_markdown(proj_name: str, connectors: list[dict]) -> str:
    lines = [
        f"# Connector Pinout & Wire-Harness Specification — {proj_name}",
        "",
        f"- **Total Connectors / Headers**: `{len(connectors)}`",
        "Only documented connections are listed. Verify physical pad numbers and mating orientation. Wire colors are illustrative.",
        "",
    ]
    for c in connectors:
        lines.extend([
            f"## `{c['designator']}` — {c['name']} (`LCSC: {c['lcsc'] or '-'}`)",
            "",
            f"Source · `{c['source']}`",
            "",
            "| Pin | Net / Signal | Illustrative Wire Color |",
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
    proj_name = project_title(spec)
    try:
        connectors = _extract_connectors(spec, [Path(p) for p in args.plans])
    except (ValueError, OSError, TypeError, AttributeError, KeyError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        ap.error(str(exc))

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
