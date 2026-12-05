#!/usr/bin/env python3
"""
pcb_panel_calc.py - JLCPCB PCB panelization, V-Cut vs Tab-Route & depaneling risk analyzer.

Computes an optimal production SMT panel array for a given single-board outline:
  1. Solves optimal `cols x rows` panel layout within JLCPCB SMT sweet-spot bounds
     (min 70x70 mm for V-cut, default max 250x250 mm, configurable breakaway rails `5 mm`)
  2. Computes exact panel dimensions, boards-per-panel, copper area utilization %, and
     checks JLCPCB `<= 100x100 mm` promo tier eligibility
  3. Inspects optional `--placement pcb_placement_plan.json` for V-Cut hazards:
     - Edge-mounted overhanging connectors (e.g. USB-C `J1`) crossing a V-cut score line
       (flags switch to `tab-route` / `2.0 mm` routing gap!)
     - Brittle MLCC capacitors (`C*`) or ICs (`U*`) within `1.5 mm` of a V-cut line
  4. Emits an instant 2D SVG panel drawing (`--preview-svg panel_preview.svg`) showing
     sub-boards, breakaway rails, tooling holes, optical fiducials, and score/route lines

Usage:
  python scripts/pcb_panel_calc.py --spec design_spec.json --placement pcb_placement_plan.json --preview-svg panel.svg [--json]
  python scripts/pcb_panel_calc.py --width-mm 45 --height-mm 30 --mode vcut --max-panel-mm 100
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path


def _prefix(des: str) -> str:
    m = re.match(r"^[A-Za-z]+", des)
    return m.group(0).upper() if m else ""


def compute_panel(
    w_mm: float,
    h_mm: float,
    mode: str = "vcut",
    rail_mm: float = 5.0,
    max_panel_mm: float = 250.0,
    target_cols: int | None = None,
    target_rows: int | None = None,
    placement: dict | None = None,
) -> dict:
    gap_mm = 0.0 if mode == "vcut" else 2.0  # JLCPCB tab-route standard 2.0mm milling slot
    rail_x = rail_mm  # left & right breakaway rails
    rail_y = rail_mm  # top & bottom breakaway rails

    max_cols = max(1, int(math.floor((max_panel_mm - 2 * rail_x + gap_mm) / (w_mm + gap_mm))))
    max_rows = max(1, int(math.floor((max_panel_mm - 2 * rail_y + gap_mm) / (h_mm + gap_mm))))

    cols = min(target_cols, max_cols) if target_cols else max_cols
    rows = min(target_rows, max_rows) if target_rows else max_rows
    cols = max(1, cols)
    rows = max(1, rows)

    panel_w = round(cols * w_mm + (cols - 1) * gap_mm + 2 * rail_x, 2)
    panel_h = round(rows * h_mm + (rows - 1) * gap_mm + 2 * rail_y, 2)
    boards_per_panel = cols * rows
    utilization_pct = round((boards_per_panel * w_mm * h_mm) / (panel_w * panel_h) * 100.0, 1)

    warnings: list[str] = []
    recommendations: list[str] = []

    if mode == "vcut" and (panel_w < 70.0 or panel_h < 70.0):
        warnings.append(f"V-cut panel ({panel_w}x{panel_h}mm) is smaller than JLCPCB 70x70mm V-cut minimum; increase cols/rows or use tab-route")
    if panel_w <= 100.0 and panel_h <= 100.0:
        recommendations.append(f"Panel ({panel_w}x{panel_h}mm) fits inside JLCPCB 100x100mm promo tier ({boards_per_panel} boards/panel)")
    else:
        recommendations.append(f"Standard SMT panel ({panel_w}x{panel_h}mm) yields {boards_per_panel} boards/panel ({utilization_pct}% area efficiency)")

    vcut_hazards: list[str] = []
    if placement and isinstance(placement.get("placements"), list):
        for p in placement["placements"]:
            des = str(p.get("designator") or "")
            x = float(p.get("x_mm", 0))
            y = float(p.get("y_mm", 0))
            pw = float(p.get("w_mm", 2.0))
            ph = float(p.get("h_mm", 2.0))
            zone = str(p.get("zone") or "")
            d_edge = min(x - pw / 2, w_mm - (x + pw / 2), y - ph / 2, h_mm - (y + ph / 2))
            if mode == "vcut" and zone == "EDGE_CONNECTOR" and d_edge < 1.2:
                vcut_hazards.append(
                    f"Edge connector {des} sits {max(0.0, d_edge):.2f}mm from board edge (V-cut blade overhang risk -> prefer tab-route with 2.0mm gap)"
                )
            elif mode == "vcut" and _prefix(des) in ("C", "U", "Y") and d_edge < 1.5:
                vcut_hazards.append(
                    f"Brittle {_prefix(des)} part {des} body is {d_edge:.2f}mm from V-cut edge (< 1.5mm depaneling stress limit)"
                )

    if vcut_hazards:
        warnings.extend(vcut_hazards)
        recommendations.append("Switch to `--mode tab` (2.0mm stamp-hole milling gap) or shift affected parts >= 1.5mm inward from V-cut lines")

    return {
        "ok": True,
        "mode": mode,
        "singleBoardMm": {"width": w_mm, "height": h_mm},
        "panelMm": {"width": panel_w, "height": panel_h},
        "array": {"cols": cols, "rows": rows, "boardsPerPanel": boards_per_panel},
        "gapMm": gap_mm,
        "railMm": {"x": rail_x, "y": rail_y},
        "areaUtilizationPct": utilization_pct,
        "fits100x100Promo": panel_w <= 100.0 and panel_h <= 100.0,
        "vcutHazards": vcut_hazards,
        "warnings": warnings,
        "recommendations": recommendations,
    }


def render_panel_svg(info: dict) -> str:
    pw = info["panelMm"]["width"]
    ph = info["panelMm"]["height"]
    bw = info["singleBoardMm"]["width"]
    bh = info["singleBoardMm"]["height"]
    cols = info["array"]["cols"]
    rows = info["array"]["rows"]
    gap = info["gapMm"]
    rx = info["railMm"]["x"]
    ry = info["railMm"]["y"]
    mode = info["mode"]

    scale = min(720.0 / max(pw, 1.0), 520.0 / max(ph, 1.0))
    pad = 45.0
    vw = pw * scale + 2 * pad
    vh = ph * scale + 2 * pad
    sx = lambda x: pad + x * scale
    sy = lambda y: pad + (ph - y) * scale

    elems = [
        f'<rect x="0" y="0" width="{vw:.1f}" height="{vh:.1f}" fill="#0f172a"/>',
        f'<rect x="{pad}" y="{pad}" width="{pw*scale:.1f}" height="{ph*scale:.1f}" fill="#1e293b" stroke="#94a3b8" stroke-width="2" rx="4"/>',
        f'<text x="{pad}" y="{pad - 14}" font-family="sans-serif" font-size="15" font-weight="bold" fill="#f8fafc">'
        f'JLCPCB {mode.upper()} Panel: {cols}x{rows} = {cols*rows} boards ({pw}x{ph} mm, {info["areaUtilizationPct"]}% util)</text>',
    ]

    # Sub-boards
    for r in range(rows):
        for c in range(cols):
            bx = rx + c * (bw + gap)
            by = ry + r * (bh + gap)
            elems.append(
                f'<rect x="{sx(bx):.1f}" y="{sy(by + bh):.1f}" width="{bw*scale:.1f}" height="{bh*scale:.1f}" '
                f'fill="#14532d" stroke="#facc15" stroke-width="2" rx="2"/>'
            )
            elems.append(
                f'<text x="{sx(bx + bw/2):.1f}" y="{sy(by + bh/2) + 4:.1f}" text-anchor="middle" '
                f'font-family="monospace" font-size="12" fill="#fde047">B{r*cols + c + 1}</text>'
            )

    # Tooling holes (4 corners on rails, 2.0mm) & 3 asymmetric fiducials
    for hx, hy in [(rx / 2, ry / 2), (pw - rx / 2, ry / 2), (rx / 2, ph - ry / 2), (pw - rx / 2, ph - ry / 2)]:
        elems.append(f'<circle cx="{sx(hx):.1f}" cy="{sy(hy):.1f}" r="{1.0*scale:.1f}" fill="#0f172a" stroke="#e2e8f0" stroke-width="1.5"/>')
    for fx, fy in [(rx + 3.0, ry / 2), (pw - rx - 3.0, ry / 2), (rx + 6.0, ph - ry / 2)]:
        elems.append(f'<circle cx="{sx(fx):.1f}" cy="{sy(fy):.1f}" r="{0.8*scale:.1f}" fill="#f59e0b" stroke="#fef08a" stroke-width="1"/>')

    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw:.1f} {vh:.1f}">' + "".join(elems) + "</svg>\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="JLCPCB PCB panelization & V-cut/tab-route edge-risk analyzer")
    ap.add_argument("--spec", type=Path, help="Optional design_spec.json to read board width_mm/height_mm")
    ap.add_argument("--width-mm", type=float)
    ap.add_argument("--height-mm", type=float)
    ap.add_argument("--mode", choices=["vcut", "tab"], default="vcut")
    ap.add_argument("--rail-mm", type=float, default=5.0)
    ap.add_argument("--max-panel-mm", type=float, default=250.0)
    ap.add_argument("--cols", type=int)
    ap.add_argument("--rows", type=int)
    ap.add_argument("--placement", type=Path, help="Optional pcb_placement_plan.json for V-cut edge-hazard audit")
    ap.add_argument("--preview-svg", type=Path, help="Optional SVG panel drawing output")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    w_mm, h_mm = args.width_mm, args.height_mm
    if args.spec:
        mech = json.loads(args.spec.read_text(encoding="utf-8-sig")).get("mechanical_and_stackup") or {}
        w_mm = w_mm or float(mech.get("width_mm") or 0)
        h_mm = h_mm or float(mech.get("height_mm") or 0)
    if not (w_mm and h_mm and w_mm > 0 and h_mm > 0):
        print("Error: provide --spec or positive --width-mm & --height-mm", file=sys.stderr)
        return 2

    placement = json.loads(args.placement.read_text(encoding="utf-8-sig")) if args.placement else None
    info = compute_panel(
        w_mm, h_mm, mode=args.mode, rail_mm=args.rail_mm, max_panel_mm=args.max_panel_mm,
        target_cols=args.cols, target_rows=args.rows, placement=placement,
    )

    if args.preview_svg:
        args.preview_svg.parent.mkdir(parents=True, exist_ok=True)
        args.preview_svg.write_text(render_panel_svg(info), encoding="utf-8")

    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        a = info["array"]
        p = info["panelMm"]
        print(
            f"PCB Panel Plan ({info['mode'].upper()}): {a['cols']}x{a['rows']} = {a['boardsPerPanel']} boards/panel | "
            f"Panel {p['width']}x{p['height']} mm | Utilization {info['areaUtilizationPct']}%"
        )
        for rec in info["recommendations"]:
            print(f"  [REC]  {rec}")
        for w in info["warnings"]:
            print(f"  [WARN] {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
