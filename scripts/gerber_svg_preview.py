#!/usr/bin/env python3
"""
gerber_svg_preview.py - Zero-dependency offline RS-274X Gerber & Excellon Drill visual viewer.

Parses a real exported Gerber ZIP (`Gerber_*.zip`) directly with Python stdlib — supporting
`%FSLA...*%` format specs, `%MOMM*%`/`%MOIN*%` units, `%ADD*C/R/O` apertures, `D01` draws,
`D02` moves, `D03` pad flashes, `G36`/`G37` copper pours, and Excellon `.DRL` tool drills —
and renders:
  1. Single-file interactive HTML5 Gerber Layer Viewer (`--out-html gerber_viewer.html`) with
     instant layer toggle checkboxes (`GKO`, `GTL`, `GBL`, `GTP`, `GBP`, `G1`, `G2`, `DRL`),
     Top/Bottom color-coded rendering, and geometry statistics.
  2. Optional standalone composite SVG (`--out-svg gerber_preview.svg`).

Usage:
  python scripts/gerber_svg_preview.py --gerber Board_Gerber.zip --out-html gerber_viewer.html [--out-svg gerber.svg] [--json]
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import zipfile
from pathlib import Path

LAYER_META = {
    ".GKO": ("Outline (GKO)", "#facc15", 1.0, True),
    ".GM1": ("Outline (GM1)", "#facc15", 1.0, True),
    ".GTL": ("Top Copper (GTL)", "#ef4444", 0.85, True),
    ".GBL": ("Bottom Copper (GBL)", "#3b82f6", 0.78, True),
    ".G1":  ("Inner 1 (G1)", "#22c55e", 0.35, False),
    ".G2":  ("Inner 2 (G2)", "#a855f7", 0.35, False),
    ".GTP": ("Top Paste (GTP)", "#fb923c", 0.75, True),
    ".GBP": ("Bottom Paste (GBP)", "#38bdf8", 0.75, False),
    ".GTO": ("Top Silk (GTO)", "#f8fafc", 0.85, True),
    ".GBO": ("Bottom Silk (GBO)", "#cbd5e1", 0.65, False),
    ".DRL": ("Excellon Drills (DRL)", "#ffffff", 1.0, True),
}


def _parse_coord(raw: str, int_digits: int, dec_digits: int, scale_mm: float) -> float:
    sign = -1.0 if raw.startswith("-") else 1.0
    digits = raw.lstrip("+-")
    if "." in digits:
        return sign * float(digits) * scale_mm
    val = int(digits) / (10 ** dec_digits)
    return sign * val * scale_mm


def parse_rs274x(text: str) -> dict:
    scale_mm = 25.4 if "%MOIN" in text.upper() else 1.0
    int_d, dec_d = 4, 4
    m_fs = re.search(r"%FS[LT][AI]X(\d)(\d)Y(\d)(\d)", text, re.I)
    if m_fs:
        int_d, dec_d = int(m_fs.group(1)), int(m_fs.group(2))

    # Apertures: Dcode -> (shape, w_mm, h_mm)
    apertures: dict[int, tuple[str, float, float]] = {}
    for m in re.finditer(r"%ADD(\d+)([CRO]),([0-9.]+)(?:X([0-9.]+))?", text, re.I):
        dc = int(m.group(1))
        shp = m.group(2).upper()
        w = float(m.group(3)) * scale_mm
        h = float(m.group(4)) * scale_mm if m.group(4) else w
        apertures[dc] = (shp, max(w, 0.08), max(h, 0.08))

    cur_d = 10
    cur_x, cur_y = 0.0, 0.0
    in_region = False
    reg_pts: list[tuple[float, float]] = []

    lines: list[tuple[float, float, float, float, float]] = []
    flashes: list[tuple[str, float, float, float, float]] = []
    polygons: list[list[tuple[float, float]]] = []

    tokens = re.split(r"[\r\n*]+", text)
    for tok in tokens:
        t = tok.strip()
        if not t or t.startswith("%") or t.startswith("G04"):
            continue
        if t.startswith("G36"):
            in_region = True
            reg_pts = []
            continue
        if t.startswith("G37"):
            if len(reg_pts) >= 3:
                polygons.append(reg_pts)
            in_region = False
            reg_pts = []
            continue

        m_ap = re.match(r"^(?:G54)?D(\d{2,})$", t)
        if m_ap:
            cur_d = int(m_ap.group(1))
            continue

        mx = re.search(r"X([+-]?[0-9.]+)", t)
        my = re.search(r"Y([+-]?[0-9.]+)", t)
        md = re.search(r"D0([123])", t)
        if not (mx or my or md):
            continue

        nx = _parse_coord(mx.group(1), int_d, dec_d, scale_mm) if mx else cur_x
        ny = _parse_coord(my.group(1), int_d, dec_d, scale_mm) if my else cur_y
        op = int(md.group(1)) if md else 2

        shp, aw, ah = apertures.get(cur_d, ("C", 0.2, 0.2))
        if in_region:
            if op == 2 and reg_pts:
                if len(reg_pts) >= 3:
                    polygons.append(reg_pts)
                reg_pts = [(nx, ny)]
            else:
                reg_pts.append((nx, ny))
        else:
            if op == 1:
                lines.append((cur_x, cur_y, nx, ny, aw))
            elif op == 3:
                flashes.append((shp, nx, ny, aw, ah))
        cur_x, cur_y = nx, ny

    return {"lines": lines, "flashes": flashes, "polygons": polygons}


def parse_excellon_drl(text: str) -> list[tuple[float, float, float]]:
    scale_mm = 1.0 if "METRIC" in text.upper() else 25.4
    tools: dict[str, float] = {}
    cur_tool = "T01"
    drills: list[tuple[float, float, float]] = []

    for raw_line in text.splitlines():
        ln = raw_line.strip()
        if not ln or ln.startswith(";"):
            continue
        mt = re.match(r"^(T\d+)C([0-9.]+)", ln, re.I)
        if mt:
            tools[mt.group(1).upper()] = float(mt.group(2)) * scale_mm
            continue
        ms = re.match(r"^(T\d+)$", ln, re.I)
        if ms:
            cur_tool = ms.group(1).upper()
            continue
        mxy = re.match(r"^X([+-]?[0-9.]+)Y([+-]?[0-9.]+)", ln, re.I)
        if mxy:
            xs, ys = mxy.group(1), mxy.group(2)
            x = float(xs) * scale_mm if "." in xs else (int(xs) / 1000.0) * scale_mm
            y = float(ys) * scale_mm if "." in ys else (int(ys) / 1000.0) * scale_mm
            dia = tools.get(cur_tool, 0.35)
            drills.append((x, y, max(dia, 0.2)))
    return drills


def parse_gerber_zip(gerber_zip: Path) -> dict:
    layers: dict[str, dict] = {}
    min_x, max_x = float("inf"), float("-inf")
    min_y, max_y = float("inf"), float("-inf")

    def _absorb(x: float, y: float) -> None:
        nonlocal min_x, max_x, min_y, max_y
        if x < min_x: min_x = x
        if x > max_x: max_x = x
        if y < min_y: min_y = y
        if y > max_y: max_y = y

    with zipfile.ZipFile(gerber_zip, "r") as zf:
        for name in sorted(zf.namelist()):
            ext = Path(name).suffix.upper()
            if ext not in LAYER_META:
                continue
            txt = zf.read(name).decode("utf-8", errors="replace")
            if ext == ".DRL":
                drills = parse_excellon_drl(txt)
                for x, y, _ in drills:
                    _absorb(x, y)
                layers[ext] = {"file": name, "drills": drills, "lines": [], "flashes": [], "polygons": []}
            else:
                parsed = parse_rs274x(txt)
                for x1, y1, x2, y2, _ in parsed["lines"]:
                    _absorb(x1, y1)
                    _absorb(x2, y2)
                for _, x, y, _, _ in parsed["flashes"]:
                    _absorb(x, y)
                for poly in parsed["polygons"]:
                    for x, y in poly:
                        _absorb(x, y)
                layers[ext] = {"file": name, "drills": [], **parsed}

    if not (min_x < max_x and min_y < max_y):
        min_x, max_x, min_y, max_y = 0.0, 100.0, 0.0, 60.0

    return {
        "bbox": {
            "minX_mm": round(min_x, 3),
            "maxX_mm": round(max_x, 3),
            "minY_mm": round(min_y, 3),
            "maxY_mm": round(max_y, 3),
            "width_mm": round(max_x - min_x, 3),
            "height_mm": round(max_y - min_y, 3),
        },
        "layers": layers,
    }


def build_svg(parsed: dict) -> str:
    bb = parsed["bbox"]
    bw = max(bb["width_mm"], 1.0)
    bh = max(bb["height_mm"], 1.0)
    scale = min(820.0 / bw, 560.0 / bh)
    pad = 36.0
    vw = bw * scale + 2 * pad
    vh = bh * scale + 2 * pad
    sx = lambda x: pad + (x - bb["minX_mm"]) * scale
    sy = lambda y: pad + (bb["maxY_mm"] - y) * scale

    parts = [f'<rect x="0" y="0" width="{vw:.1f}" height="{vh:.1f}" fill="#090d16"/>']
    order = [".G1", ".G2", ".GBL", ".GBP", ".GBO", ".GTL", ".GTP", ".GTO", ".GKO", ".GM1", ".DRL"]
    for ext in order:
        if ext not in parsed["layers"]:
            continue
        ly = parsed["layers"][ext]
        _, color, opacity, default_on = LAYER_META[ext]
        lid = ext.lstrip(".")
        vis = "" if default_on else ' style="display:none"'
        g = [f'<g id="layer-{lid}" opacity="{opacity}"{vis}>']
        for poly in ly["polygons"]:
            pts_str = " ".join(f"{sx(x):.2f},{sy(y):.2f}" for x, y in poly)
            g.append(f'<polygon points="{pts_str}" fill="{color}" fill-opacity="0.45" stroke="{color}" stroke-width="0.6"/>')
        for x1, y1, x2, y2, w in ly["lines"]:
            sw = max(0.8, w * scale)
            g.append(
                f'<line x1="{sx(x1):.2f}" y1="{sy(y1):.2f}" x2="{sx(x2):.2f}" y2="{sy(y2):.2f}" '
                f'stroke="{color}" stroke-width="{sw:.2f}" stroke-linecap="round"/>'
            )
        for shp, x, y, w, h in ly["flashes"]:
            if shp == "R":
                rw, rh = max(1.2, w * scale), max(1.2, h * scale)
                g.append(f'<rect x="{sx(x)-rw/2:.2f}" y="{sy(y)-rh/2:.2f}" width="{rw:.2f}" height="{rh:.2f}" fill="{color}"/>')
            else:
                r = max(0.9, (w * scale) / 2.0)
                g.append(f'<circle cx="{sx(x):.2f}" cy="{sy(y):.2f}" r="{r:.2f}" fill="{color}"/>')
        for x, y, dia in ly["drills"]:
            r = max(1.0, (dia * scale) / 2.0)
            g.append(f'<circle cx="{sx(x):.2f}" cy="{sy(y):.2f}" r="{r:.2f}" fill="#090d16" stroke="#f8fafc" stroke-width="1.1"/>')
        g.append("</g>")
        parts.append("".join(g))

    return f'<svg id="gerber-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw:.1f} {vh:.1f}">' + "".join(parts) + "</svg>\n"


def build_html_viewer(gerber_name: str, parsed: dict) -> str:
    svg = build_svg(parsed)
    bb = parsed["bbox"]
    controls = []
    for ext, ly in parsed["layers"].items():
        label, color, _, default_on = LAYER_META[ext]
        lid = ext.lstrip(".")
        chk = "checked" if default_on else ""
        cnt = len(ly["lines"]) + len(ly["flashes"]) + len(ly["polygons"]) + len(ly["drills"])
        controls.append(
            f'<label style="display:flex;align-items:center;gap:6px;margin:4px 0;font-size:13px;cursor:pointer;">'
            f'<input type="checkbox" {chk} onchange="toggleLayer(\'{lid}\', this.checked)"/>'
            f'<span style="width:12px;height:12px;border-radius:3px;background:{color};display:inline-block;"></span>'
            f'<span>{html.escape(label)} <small style="color:#94a3b8">({cnt})</small></span></label>'
        )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/>
<title>Gerber Viewer — {html.escape(gerber_name)}</title>
<style>
body{{margin:0;background:#0b1120;color:#e2e8f0;font-family:system-ui,sans-serif;display:flex;height:100vh}}
aside{{width:260px;padding:16px;background:#111827;border-right:1px solid #1f2937;overflow:auto}}
main{{flex:1;display:flex;align-items:center;justify-content:center;padding:16px;overflow:auto}}
svg{{max-width:100%;max-height:92vh;border:1px solid #334155;border-radius:8px}}
</style></head><body>
<aside>
  <h2 style="margin:0 0 6px;font-size:16px">Gerber Layer Viewer</h2>
  <div style="font-size:12px;color:#94a3b8;margin-bottom:14px">{html.escape(gerber_name)}<br/>Outline: {bb['width_mm']} × {bb['height_mm']} mm</div>
  {''.join(controls)}
</aside>
<main>{svg}</main>
<script>
function toggleLayer(id, on){{var el=document.getElementById('layer-'+id);if(el)el.style.display=on?'':'none';}}
</script>
</body></html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Zero-dependency offline RS-274X Gerber & Excellon Drill viewer")
    ap.add_argument("--gerber", type=Path, required=True, help="Input Gerber ZIP archive")
    ap.add_argument("--out-html", type=Path, help="Output interactive HTML5 layer viewer")
    ap.add_argument("--out-svg", type=Path, help="Output composite SVG preview")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    parsed = parse_gerber_zip(args.gerber)
    if args.out_svg:
        args.out_svg.parent.mkdir(parents=True, exist_ok=True)
        args.out_svg.write_text(build_svg(parsed), encoding="utf-8")
    if args.out_html:
        args.out_html.parent.mkdir(parents=True, exist_ok=True)
        args.out_html.write_text(build_html_viewer(args.gerber.name, parsed), encoding="utf-8")

    summary = {
        "ok": len(parsed["layers"]) > 0,
        "gerber": args.gerber.name,
        "bbox": parsed["bbox"],
        "layersParsed": {
            k: {
                "lines": len(v["lines"]),
                "flashes": len(v["flashes"]),
                "polygons": len(v["polygons"]),
                "drills": len(v["drills"]),
            }
            for k, v in parsed["layers"].items()
        },
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        bb = summary["bbox"]
        print(f"Gerber Visual Viewer ({args.gerber.name}): {len(parsed['layers'])} layers, bbox {bb['width_mm']}x{bb['height_mm']} mm")
        for k, st in summary["layersParsed"].items():
            print(f"  [{k}] lines={st['lines']}, flashes={st['flashes']}, pours={st['polygons']}, drills={st['drills']}")
        if args.out_html:
            print(f"Interactive HTML5 Gerber viewer -> {args.out_html}")
        if args.out_svg:
            print(f"Composite SVG preview -> {args.out_svg}")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
