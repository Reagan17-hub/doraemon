#!/usr/bin/env python3
"""
sch_plan_lint.py - Offline declarative schematic page-plan linter & SVG blueprint previewer.

Validates a `sch_page_plan.json` (feeding `scripts/eda/build_sch_sheet.js`) BEFORE
invoking `lceda-pro` to prevent layout/DRC defects upfront:
  1. Sheet bounds & bottom-right title-block keepout verification (A4 1170x825 / A3 1655x1170)
  2. Functional block rectangle non-overlap & 10-grid alignment
  3. Duplicate designators, missing/pseudo (`C99*`) LCSC IDs, and anchor parity sanity
  4. Component-to-component minimum spacing check (flags colliding symbol anchors)
  5. Wiring reference integrity: every `connections`, `buses`, `staircases`, and `noConnects`
     endpoint must reference an existing declared component designator
  6. Power/GND NetFlag spacing check (flags colliding flags < 40 units apart)
  7. Optional `--preview-svg <out.svg>`: emits an instant visual schematic blueprint SVG

Usage:
  python scripts/sch_plan_lint.py --plan sch_page_plan.json [--preview-svg preview_P1.svg] [--json]
"""
from __future__ import annotations

import argparse
import html
import json
import math
import sys
from pathlib import Path

from draft_support.catalogue import catalogue, resolve, valid_code

SHEETS = {
    "A4": {"width": 1170, "height": 825, "margin": 30, "tbW": 360, "tbH": 120},
    "A3": {"width": 1655, "height": 1170, "margin": 30, "tbW": 380, "tbH": 130},
}


def _overlap(a: dict, b: dict) -> bool:
    return not (
        a["x"] + a["width"] <= b["x"]
        or b["x"] + b["width"] <= a["x"]
        or a["y"] + a["height"] <= b["y"]
        or b["y"] + b["height"] <= a["y"]
    )


def _in_rect(x: float, y: float, r: dict) -> bool:
    return r["x"] <= x <= r["x"] + r["width"] and r["y"] <= y <= r["y"] + r["height"]


def lint_plan(
    plan: dict,
    min_comp_spacing: float = 50.0,
    min_flag_spacing: float = 40.0,
    parts_geom: dict | None = None,
) -> dict:
    failures: list[str] = []
    warnings: list[str] = []

    # Optional real symbol geometry lookup by LCSC ID (from inspect_parts_geometry.js)
    geom_by_lcsc: dict[str, dict] = {}
    if parts_geom:
        for p in (parts_geom.get("parts") or []):
            code = str(p.get("lcsc") or "").upper().strip()
            if code:
                if code in geom_by_lcsc:
                    failures.append(f"Duplicate inspected LCSC device {code}")
                pin_keys: set[str] = set()
                numbers: set[str] = set()
                aliases: dict[str, set[str]] = {}
                for pin in (p.get("pins") or []):
                    if pin.get("pinNumber"):
                        number = str(pin["pinNumber"]).upper()
                        pin_keys.add(number)
                        numbers.add(number)
                        if pin.get("pinName"):
                            aliases.setdefault(str(pin["pinName"]).upper(), set()).add(number)
                    if pin.get("pinName"):
                        pin_keys.add(str(pin["pinName"]).upper())
                geom_by_lcsc[code] = {
                    "device": p,
                    "pinKeys": pin_keys,
                    "numbers": numbers,
                    "aliases": aliases,
                    "anchorParityX": p.get("anchorParityX", "even10"),
                    "anchorParityY": p.get("anchorParityY", "even10"),
                    "name": p.get("name", ""),
                }

    sheet_size = str(plan.get("sheetSize") or "A3").upper()
    if sheet_size not in SHEETS:
        failures.append(f"Unsupported sheetSize '{sheet_size}' (use A4 or A3)")
        sheet_size = "A3"
    sh = SHEETS[sheet_size]
    w, h, m = sh["width"], sh["height"], sh["margin"]
    tb = {"x": w - m - sh["tbW"], "y": m, "width": sh["tbW"], "height": sh["tbH"]}

    # 1. Blocks validation
    blocks = plan.get("blocks") or []
    for b in blocks:
        bid = b.get("id") or b.get("title") or "block"
        for k in ("x", "y", "width", "height"):
            if int(b.get(k, 0)) % 10 != 0:
                failures.append(f"Block '{bid}' {k}={b.get(k)} is not on 10-grid")
        if b["x"] < m or b["y"] < m or b["x"] + b["width"] > w - m or b["y"] + b["height"] > h - m:
            failures.append(f"Block '{bid}' exceeds {sheet_size} safe margins ({m}..{w-m}, {m}..{h-m})")
        if _overlap(b, tb):
            failures.append(f"Block '{bid}' overlaps bottom-right title block keepout")
    for i in range(len(blocks)):
        for j in range(i + 1, len(blocks)):
            if _overlap(blocks[i], blocks[j]):
                failures.append(f"Blocks '{blocks[i].get('id')}' and '{blocks[j].get('id')}' overlap")

    # 2. Components validation
    comps = plan.get("components") or []
    comp_map: dict[str, dict] = {}
    for c in comps:
        des = str(c.get("designator") or "").strip()
        lcsc = str(c.get("lcsc") or "").strip().upper()
        x = float(c.get("x", 0))
        y = float(c.get("y", 0))
        if not des:
            failures.append(f"Component missing designator: {c}")
            continue
        if des in comp_map:
            failures.append(f"Duplicate component designator '{des}' on page")
        comp_map[des] = c

        if not valid_code(lcsc):
            failures.append(f"Component '{des}' has invalid/pseudo LCSC ID '{lcsc}'")
        try:
            resolve(c, geom_by_lcsc.get(lcsc, {}).get("device"))
        except ValueError as error:
            failures.append(str(error))
        if not (m <= x <= w - m and m <= y <= h - m):
            failures.append(f"Component '{des}' anchor ({x},{y}) outside {sheet_size} safe area")
        if _in_rect(x, y, tb):
            failures.append(f"Component '{des}' anchor ({x},{y}) lands inside title block keepout")

        px = str(c.get("anchorParityX") or "even10")
        py = str(c.get("anchorParityY") or "even10")
        if px == "even10" and abs(x % 10) > 1e-6:
            warnings.append(f"Component '{des}' x={x} does not match declared anchorParityX='even10'")
        elif px == "odd5" and abs((x % 10) - 5) > 1e-6:
            warnings.append(f"Component '{des}' x={x} does not match declared anchorParityX='odd5'")
        if py == "even10" and abs(y % 10) > 1e-6:
            warnings.append(f"Component '{des}' y={y} does not match declared anchorParityY='even10'")
        elif py == "odd5" and abs((y % 10) - 5) > 1e-6:
            warnings.append(f"Component '{des}' y={y} does not match declared anchorParityY='odd5'")

        # Cross-check against real EasyEDA symbol parity if --parts-geom provided
        if lcsc in geom_by_lcsc:
            g = geom_by_lcsc[lcsc]
            if g["anchorParityX"] in ("odd5", "even10") and px != g["anchorParityX"]:
                failures.append(
                    f"Component '{des}' ({lcsc}) anchorParityX='{px}' mismatches real symbol parity '{g['anchorParityX']}'"
                )
            if g["anchorParityY"] in ("odd5", "even10") and py != g["anchorParityY"]:
                failures.append(
                    f"Component '{des}' ({lcsc}) anchorParityY='{py}' mismatches real symbol parity '{g['anchorParityY']}'"
                )

    # Component anchor proximity check
    comp_list = list(comp_map.values())
    for i in range(len(comp_list)):
        a = comp_list[i]
        for j in range(i + 1, len(comp_list)):
            b = comp_list[j]
            d = math.hypot(float(a["x"]) - float(b["x"]), float(a["y"]) - float(b["y"]))
            if d < min_comp_spacing:
                warnings.append(
                    f"Components '{a['designator']}' and '{b['designator']}' anchors are only {d:.1f} units apart (< {min_comp_spacing})"
                )

    # 3. Connections, buses, sideStubs, staircases, noConnects reference integrity & pin-short check
    pin_nets: dict[str, set[str]] = {}

    def _check_ref(ref: str, ctx: str, net_name: str = "") -> str | None:
        if "." not in ref:
            failures.append(f"{ctx}: pin reference '{ref}' must use 'DESIGNATOR.PIN' format")
            return None
        des, pin_key = ref.split(".", 1)
        des = des.strip()
        pin_key = pin_key.strip().upper()
        if des not in comp_map:
            failures.append(f"{ctx}: references unknown component '{des}' (ref='{ref}')")
            return None
        lcsc = str(comp_map[des].get("lcsc") or "").upper()
        if lcsc in geom_by_lcsc and geom_by_lcsc[lcsc]["pinKeys"] and pin_key not in geom_by_lcsc[lcsc]["pinKeys"]:
            failures.append(
                f"{ctx}: pin '{pin_key}' does not exist on real symbol {des} ({lcsc}); "
                f"valid pins include {sorted(geom_by_lcsc[lcsc]['pinKeys'])[:10]}"
            )
        # A name and a number can refer to the same physical pad. Use the same
        # number-first lookup as the EDA bridge for short and NC checks.
        symbol = geom_by_lcsc.get(lcsc, {})
        if pin_key not in symbol.get("numbers", set()):
            choices = symbol.get("aliases", {}).get(pin_key, set())
            if len(choices) > 1:
                failures.append(f"{ctx}: ambiguous pin name '{ref}', use a physical pin number")
            elif choices:
                pin_key = next(iter(choices))
        if (not symbol and comp_map[des].get("footprintSource") and lcsc in catalogue()
                and pin_key.isdecimal() and pin_key not in catalogue()[lcsc]["padNumbers"]):
            failures.append(f"{ctx}: {des}.{pin_key} is absent from the {lcsc} footprint")
        norm_ref = f"{des}.{pin_key}"
        if net_name:
            pin_nets.setdefault(norm_ref, set()).add(net_name)
        return norm_ref

    for idx, conn in enumerate(plan.get("connections") or []):
        cnet = str(conn.get("net") or "").strip()
        _check_ref(str(conn.get("from", "")), f"connection[{idx}].from", cnet)
        _check_ref(str(conn.get("to", "")), f"connection[{idx}].to", cnet)

    flag_positions: list[tuple[str, float, float]] = []
    for idx, bus in enumerate(plan.get("buses") or []):
        bnet = str(bus.get("net") or f"bus[{idx}]").strip()
        axis = str(bus.get("axis") or "H").upper()
        fixed = float(bus.get("fixed", 0))
        if int(fixed) % 10 != 0:
            failures.append(f"Bus '{bnet}' fixed={fixed} is not on 10-grid")
        taps = bus.get("taps") or []
        if len(taps) < 2 and not bus.get("flag"):
            warnings.append(f"Bus '{bnet}' has < 2 taps and no flag (potential dangling net)")
        for t in taps:
            _check_ref(str(t), f"bus '{bnet}'", bnet)
        fl = bus.get("flag")
        if fl:
            fpos = float(fl.get("pos", 0))
            fdir = float(fl.get("dir", 1))
            flen = float(fl.get("stubLen", 30))
            if int(fpos) % 10 != 0:
                failures.append(f"Bus '{bnet}' flag pos={fpos} is not on 10-grid")
            fx, fy = (fpos, fixed + fdir * flen) if axis == "H" else (fixed + fdir * flen, fpos)
            flag_positions.append((bnet, fx, fy))
            if _in_rect(fx, fy, tb):
                failures.append(f"Bus '{bnet}' flag ({fx},{fy}) collides with title block")

    for i in range(len(flag_positions)):
        n1, x1, y1 = flag_positions[i]
        for j in range(i + 1, len(flag_positions)):
            n2, x2, y2 = flag_positions[j]
            d = math.hypot(x1 - x2, y1 - y2)
            if d < min_flag_spacing:
                failures.append(f"NetFlags for '{n1}' and '{n2}' collide ({d:.1f} < {min_flag_spacing} units)")

    for idx, ss in enumerate(plan.get("sideStubs") or []):
        c_des = str(ss.get("comp") or "")
        if c_des not in comp_map:
            failures.append(f"sideStubs[{idx}] references unknown component '{c_des}'")
            continue
        for p in (ss.get("pins") or []):
            _check_ref(f"{c_des}.{p.get('pin', '')}", f"sideStubs[{idx}]", str(p.get("net") or "").strip())

    for idx, sc in enumerate(plan.get("staircases") or []):
        c_des = str(sc.get("comp") or "")
        if c_des not in comp_map:
            failures.append(f"staircase[{idx}] references unknown component '{c_des}'")
            continue
        if int(sc.get("pitchY", 20)) < 20:
            warnings.append(f"staircase[{idx}] ({c_des}) pitchY={sc.get('pitchY')} < 20 risks horizontal label overlap")
        for p in (sc.get("pins") or []):
            _check_ref(f"{c_des}.{p.get('pin', '')}", f"staircase[{idx}]", str(p.get("net") or "").strip())

    nc_refs: set[str] = set()
    for nc in (plan.get("noConnects") or []):
        norm = _check_ref(str(nc), "noConnects")
        if norm:
            nc_refs.add(norm)

    # Pin short-circuit & NoConnect conflict checks
    for pref, nset in sorted(pin_nets.items()):
        if len(nset) > 1:
            failures.append(f"Pin short-circuit conflict: '{pref}' assigned to multiple distinct nets {sorted(nset)}")
        if pref in nc_refs:
            failures.append(f"NoConnect conflict: '{pref}' is marked noConnect AND wired to net(s) {sorted(nset)}")

    # Shorted 2-pin passive check (both pin 1 & pin 2 of R/C/L/D/F wired to the exact same net)
    comp_pin_map: dict[str, dict[str, set[str]]] = {}
    for pref, nset in pin_nets.items():
        if "." in pref:
            d, pn = pref.split(".", 1)
            comp_pin_map.setdefault(d, {})[pn] = nset
    for d, pmap in sorted(comp_pin_map.items()):
        if d and d[0].upper() in ("R", "C", "L", "D", "F") and "1" in pmap and "2" in pmap:
            shared = pmap["1"] & pmap["2"]
            if shared:
                failures.append(f"Shorted 2-pin passive '{d}': pins 1 & 2 both tied to net {sorted(shared)}")

    # Schematic readability score (0-100)
    readability = max(0, min(100, 100 - len(failures) * 20 - len(warnings) * 5))

    return {
        "ok": len(failures) == 0,
        "pageName": plan.get("pageName", "P1"),
        "sheetSize": sheet_size,
        "blockCount": len(blocks),
        "componentCount": len(comp_map),
        "connectionCount": len(plan.get("connections") or []),
        "busCount": len(plan.get("buses") or []),
        "sideStubCount": sum(len(s.get("pins") or []) for s in (plan.get("sideStubs") or [])),
        "staircaseCount": len(plan.get("staircases") or []),
        "noConnectCount": len(nc_refs),
        "readabilityScore": readability,
        "warnings": warnings,
        "failures": failures,
    }


def render_preview_svg(plan: dict) -> str:
    sheet_size = str(plan.get("sheetSize") or "A3").upper()
    sh = SHEETS.get(sheet_size, SHEETS["A3"])
    w, h, m = sh["width"], sh["height"], sh["margin"]
    # Flip Y for SVG (EasyEDA Y increases upward; SVG Y increases downward)
    sy = lambda y: h - float(y)

    comp_xy: dict[str, tuple[float, float]] = {}
    for c in (plan.get("components") or []):
        des = str(c.get("designator") or "").strip()
        if des:
            comp_xy[des] = (float(c["x"]), float(c["y"]))

    elems = [
        f'<rect x="0" y="0" width="{w}" height="{h}" fill="#f8fafc" stroke="#0f172a" stroke-width="4"/>',
        f'<rect x="{w - m - sh["tbW"]}" y="{h - m - sh["tbH"]}" width="{sh["tbW"]}" height="{sh["tbH"]}" '
        f'fill="#e2e8f0" stroke="#475569" stroke-width="2"/>',
        f'<text x="{w - m - sh["tbW"] + 16}" y="{h - m - sh["tbH"] + 36}" font-family="sans-serif" font-size="20" font-weight="bold" fill="#0f172a">Sheet: {html.escape(str(plan.get("pageName","P1")))} ({sheet_size})</text>',
        f'<text x="{w - m - sh["tbW"] + 16}" y="{h - m - sh["tbH"] + 68}" font-family="monospace" font-size="14" fill="#334155">Blocks: {len(plan.get("blocks") or [])} | Parts: {len(plan.get("components") or [])} | Buses: {len(plan.get("buses") or [])}</text>',
        f'<text x="{w - m - sh["tbW"] + 16}" y="{h - m - sh["tbH"] + 98}" font-family="sans-serif" font-size="13" fill="#64748b">Title Block Keepout — eda-concept-to-fab</text>',
    ]
    for b in (plan.get("blocks") or []):
        bx, by, bw, bh = b["x"], sy(b["y"] + b["height"]), b["width"], b["height"]
        elems.append(f'<rect x="{bx}" y="{by}" width="{bw}" height="{bh}" fill="#ffffff" stroke="#3b82f6" stroke-width="2" rx="6"/>')
        elems.append(f'<text x="{bx + 14}" y="{by + 28}" font-family="sans-serif" font-size="22" font-weight="bold" fill="#1d4ed8">{html.escape(str(b.get("title","")))}</text>')

    # Render orthogonal pin-to-pin connections
    for conn in (plan.get("connections") or []):
        d1 = str(conn.get("from", "")).split(".", 1)[0].strip()
        d2 = str(conn.get("to", "")).split(".", 1)[0].strip()
        if d1 in comp_xy and d2 in comp_xy:
            x1, y1 = comp_xy[d1]
            x2, y2 = comp_xy[d2]
            route = str(conn.get("route") or "HV").upper()
            if route == "HVH":
                mx = float(conn.get("midX", (x1 + x2) / 2.0))
                pts_str = f"{x1},{sy(y1)} {mx},{sy(y1)} {mx},{sy(y2)} {x2},{sy(y2)}"
                lbl_x, lbl_y = mx, (y1 + y2) / 2.0
            elif route == "VHV":
                my = float(conn.get("midY", (y1 + y2) / 2.0))
                pts_str = f"{x1},{sy(y1)} {x1},{sy(my)} {x2},{sy(my)} {x2},{sy(y2)}"
                lbl_x, lbl_y = (x1 + x2) / 2.0, my
            else:
                mx, my = (x1, y2) if route == "VH" else (x2, y1)
                pts_str = f"{x1},{sy(y1)} {mx},{sy(my)} {x2},{sy(y2)}"
                lbl_x, lbl_y = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            elems.append(
                f'<polyline points="{pts_str}" '
                f'fill="none" stroke="#6366f1" stroke-width="2.5" opacity="0.85"/>'
            )
            cnet = str(conn.get("net") or "").strip()
            if cnet:
                elems.append(
                    f'<text x="{lbl_x}" y="{sy(lbl_y) - 4}" text-anchor="middle" '
                    f'font-family="monospace" font-size="11" fill="#4338ca">{html.escape(cnet)}</text>'
                )

    # Render buses + perpendicular tap drop-lines + T-junction dots + Power/GND NetFlag markers
    for bus in (plan.get("buses") or []):
        axis = str(bus.get("axis") or "H").upper()
        fixed = float(bus.get("fixed", 0))
        bnet = str(bus.get("net") or "")
        is_gnd = bnet.upper() in ("GND", "VSS", "AGND", "DGND")
        bcolor = "#334155" if is_gnd else "#16a34a"
        tap_coords = []
        for t in (bus.get("taps") or []):
            td = str(t).split(".", 1)[0].strip()
            if td in comp_xy:
                tap_coords.append(comp_xy[td])
        if axis == "H":
            x_min = min((p[0] for p in tap_coords), default=m + 20)
            x_max = max((p[0] for p in tap_coords), default=w - m - 20)
            elems.append(f'<line x1="{x_min}" y1="{sy(fixed)}" x2="{x_max}" y2="{sy(fixed)}" stroke="{bcolor}" stroke-width="2.5" opacity="0.85"/>')
            for tx, ty in tap_coords:
                elems.append(f'<line x1="{tx}" y1="{sy(fixed)}" x2="{tx}" y2="{sy(ty)}" stroke="{bcolor}" stroke-width="2" opacity="0.75"/>')
                elems.append(f'<circle cx="{tx}" cy="{sy(fixed)}" r="3.2" fill="{bcolor}"/>')
        else:
            y_min = min((p[1] for p in tap_coords), default=m + 20)
            y_max = max((p[1] for p in tap_coords), default=h - m - 20)
            elems.append(f'<line x1="{fixed}" y1="{sy(y_min)}" x2="{fixed}" y2="{sy(y_max)}" stroke="{bcolor}" stroke-width="2.5" opacity="0.85"/>')
            for tx, ty in tap_coords:
                elems.append(f'<line x1="{fixed}" y1="{sy(ty)}" x2="{tx}" y2="{sy(ty)}" stroke="{bcolor}" stroke-width="2" opacity="0.75"/>')
                elems.append(f'<circle cx="{fixed}" cy="{sy(ty)}" r="3.2" fill="{bcolor}"/>')
        fl = bus.get("flag")
        if fl:
            fpos = float(fl.get("pos", 0))
            fdir = float(fl.get("dir", 1))
            flen = float(fl.get("stubLen", 30))
            fx, fy = (fpos, fixed + fdir * flen) if axis == "H" else (fixed + fdir * flen, fpos)
            fcol = "#0f172a" if str(fl.get("type", "")).lower() == "ground" else "#dc2626"
            elems.append(f'<line x1="{fpos if axis=="H" else fixed}" y1="{sy(fixed if axis=="H" else fpos)}" x2="{fx}" y2="{sy(fy)}" stroke="{fcol}" stroke-width="2"/>')
            elems.append(f'<circle cx="{fx}" cy="{sy(fy)}" r="6" fill="{fcol}"/>')
            elems.append(f'<text x="{fx + 9}" y="{sy(fy) + 4}" font-family="monospace" font-size="13" font-weight="bold" fill="{fcol}">{html.escape(bnet)}</text>')

    # Render sideStubs & staircases fanout indicators
    for ss in (plan.get("sideStubs") or []):
        des = str(ss.get("comp") or "")
        if des in comp_xy:
            cx, cy = comp_xy[des]
            dir_x = float(ss.get("dirX", 1))
            cnt = len(ss.get("pins") or [])
            x2 = cx + dir_x * 75
            elems.append(f'<line x1="{cx}" y1="{sy(cy)}" x2="{x2}" y2="{sy(cy)}" stroke="#0284c7" stroke-width="3" stroke-dasharray="4,2"/>')
            elems.append(f'<text x="{x2 + (6 if dir_x > 0 else -6)}" y="{sy(cy) + 4}" text-anchor="{"start" if dir_x > 0 else "end"}" font-family="monospace" font-size="12" fill="#0369a1">{cnt} sideStubs</text>')
    for sc in (plan.get("staircases") or []):
        des = str(sc.get("comp") or "")
        if des in comp_xy:
            cx, cy = comp_xy[des]
            dir_y = float(sc.get("dirY", 1))
            cnt = len(sc.get("pins") or [])
            y2 = cy + dir_y * 65
            elems.append(f'<line x1="{cx}" y1="{sy(cy)}" x2="{cx}" y2="{sy(y2)}" stroke="#7c3aed" stroke-width="3" stroke-dasharray="4,2"/>')
            elems.append(f'<text x="{cx + 8}" y="{sy(y2) + 4}" font-family="monospace" font-size="12" fill="#6d28d9">{cnt} stairs</text>')

    comp_palette = {
        "U": ("#dbeafe", "#1d4ed8", "#1e3a8a", 72, 46),
        "J": ("#ccfbf1", "#0f766e", "#134e4a", 68, 42),
        "R": ("#fef3c7", "#b45309", "#78350f", 54, 34),
        "C": ("#cffafe", "#0e7490", "#164e63", 54, 34),
        "D": ("#ffe4e6", "#be123c", "#881337", 54, 34),
        "Q": ("#f3e8ff", "#7e22ce", "#581c87", 58, 38),
        "L": ("#ecfccb", "#4d7c0f", "#365314", 58, 36),
    }
    for c in (plan.get("components") or []):
        cx, cy = float(c["x"]), sy(c["y"])
        raw_des = str(c.get("designator", ""))
        des = html.escape(raw_des)
        lcsc = html.escape(str(c.get("lcsc", "")))
        pref = raw_des[0].upper() if raw_des else "R"
        fill, stroke, txt_c, bw_c, bh_c = comp_palette.get(pref, ("#fef3c7", "#b45309", "#78350f", 56, 36))
        dash = ' stroke-dasharray="4,3"' if c.get("dnp") else ""
        elems.append(f'<rect x="{cx - bw_c/2}" y="{cy - bh_c/2}" width="{bw_c}" height="{bh_c}" fill="{fill}" stroke="{stroke}" stroke-width="2"{dash} rx="4"/>')
        elems.append(f'<text x="{cx}" y="{cy + (1 if lcsc else 5)}" text-anchor="middle" font-family="monospace" font-size="14" font-weight="bold" fill="{txt_c}">{des}</text>')
        if lcsc:
            elems.append(f'<text x="{cx}" y="{cy + 14}" text-anchor="middle" font-family="monospace" font-size="9" fill="#475569">{lcsc}</text>')
        if c.get("dnp"):
            elems.append(f'<line x1="{cx - bw_c/2}" y1="{cy - bh_c/2}" x2="{cx + bw_c/2}" y2="{cy + bh_c/2}" stroke="#dc2626" stroke-width="2.5"/>')

    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">' + "".join(elems) + "</svg>\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline schematic page-plan linter and SVG blueprint previewer")
    ap.add_argument("--plan", type=Path, required=True, help="Path to sch_page_plan.json")
    ap.add_argument("--parts-geom", type=Path, default=None, help="Optional parts_geom.json from inspect_parts_geometry.js for real pin & parity check")
    ap.add_argument("--preview-svg", type=Path, default=None, help="Optional output path for blueprint SVG preview")
    ap.add_argument("--min-comp-spacing", type=float, default=50.0)
    ap.add_argument("--min-flag-spacing", type=float, default=40.0)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
    p_geom = json.loads(args.parts_geom.read_text(encoding="utf-8-sig")) if args.parts_geom and args.parts_geom.exists() else None
    report = lint_plan(plan, min_comp_spacing=args.min_comp_spacing, min_flag_spacing=args.min_flag_spacing, parts_geom=p_geom)

    if args.preview_svg:
        args.preview_svg.parent.mkdir(parents=True, exist_ok=True)
        args.preview_svg.write_text(render_preview_svg(plan), encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"Schematic Plan Lint ({report['pageName']} {report['sheetSize']}): "
            f"blocks={report['blockCount']}, comps={report['componentCount']}, "
            f"conns={report['connectionCount']}, buses={report['busCount']}, staircases={report['staircaseCount']}"
        )
        for w_msg in report["warnings"]:
            print(f"  [WARN] {w_msg}")
        for f_msg in report["failures"]:
            print(f"  [FAIL] {f_msg}")
        if args.preview_svg:
            print(f"Blueprint SVG preview written: {args.preview_svg}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
