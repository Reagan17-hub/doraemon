#!/usr/bin/env python3
"""
pcb_assembly_map.py - Interactive Top & Mirrored-Bottom SMT Assembly & Polarity Map generator.

Combines Pick-and-Place CSV (`--pnp`) OR `pcb_placement_plan.json` (`--placement`) with optional
`BOM.csv` (`--bom`) and `Gerber.zip` (`--gerber` for exact `.GKO` outline) to emit a single-file,
zero-CDN HTML5 bench-inspection & SMT polarity verification sheet (`assembly_map.html`):
  1. Side-by-side Top Assembly SVG + Bottom Assembly SVG (X-mirrored for real bench flip-over)
  2. Automatic polarity / Pin-1 orientation arrow overlays rotated by exact component angle for
     `U*`, `D*`, `LED*`, `Q*`, `J*`, and `Y*`
  3. Live search & "Polarized Only" filter highlighting parts on both SVG maps & BOM table

Usage:
  python scripts/pcb_assembly_map.py --pnp Board_PnP.csv --bom Board_BOM.csv --gerber Board_Gerber.zip --out-html assembly_map.html
  python scripts/pcb_assembly_map.py --placement pcb_placement_plan.json --out-html assembly_map.html
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import math
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gerber_dfm_audit import parse_gko_bbox_mm  # noqa: E402
from jlc_stock_check import parse_bom_csv  # noqa: E402
from render_dashboard import load_pnp_points  # noqa: E402

POLARIZED_PREFIXES = {"U", "D", "LED", "Q", "J", "Y", "BZ"}


def _prefix(des: str) -> str:
    m = re.match(r"^[A-Za-z]+", des)
    return m.group(0).upper() if m else ""


def _load_bom_lookup(bom_path: Path | None) -> dict[str, dict]:
    lookup: dict[str, dict] = {}
    if not bom_path:
        return lookup
    for code, _qty, des_str in parse_bom_csv(bom_path):
        for d in re.split(r"[,;\s]+", des_str):
            d_clean = d.strip()
            if d_clean:
                lookup[d_clean.upper()] = {"lcsc": code}
    return lookup


def _load_parts(pnp_path: Path | None, placement_path: Path | None, bom_lookup: dict[str, dict]) -> tuple[list[dict], dict | None]:
    parts: list[dict] = []
    bbox: dict | None = None
    if pnp_path and pnp_path.exists():
        for p in load_pnp_points(pnp_path):
            des = str(p["des"]).strip()
            meta = bom_lookup.get(des.upper(), {})
            parts.append({
                "des": des,
                "layer": "Bottom" if str(p.get("layer", "")).lower().startswith("b") else "Top",
                "x": float(p["x"]),
                "y": float(p["y"]),
                "rot": float(p.get("rot", 0)),
                "lcsc": meta.get("lcsc", ""),
                "polarized": _prefix(des) in POLARIZED_PREFIXES,
            })
    elif placement_path and placement_path.exists():
        data = json.loads(placement_path.read_text(encoding="utf-8-sig"))
        bd = data.get("board") or {}
        if bd.get("width_mm") and bd.get("height_mm"):
            bbox = {
                "minX_mm": 0.0,
                "maxX_mm": float(bd["width_mm"]),
                "minY_mm": 0.0,
                "maxY_mm": float(bd["height_mm"]),
                "width_mm": float(bd["width_mm"]),
                "height_mm": float(bd["height_mm"]),
            }
        for p in (data.get("placements") or []):
            des = str(p.get("designator") or "").strip()
            if not des:
                continue
            meta = bom_lookup.get(des.upper(), {})
            parts.append({
                "des": des,
                "layer": "Bottom" if str(p.get("layer", "")).lower().startswith("b") else "Top",
                "x": float(p.get("x_mm", 0)),
                "y": float(p.get("y_mm", 0)),
                "rot": float(p.get("rotation", 0)),
                "lcsc": str(p.get("lcsc") or meta.get("lcsc") or ""),
                "polarized": _prefix(des) in POLARIZED_PREFIXES,
            })
    return parts, bbox


def _render_side_svg(side: str, parts: list[dict], bbox: dict, mirror_x: bool) -> str:
    bw = max(bbox["width_mm"], 1.0)
    bh = max(bbox["height_mm"], 1.0)
    scale = min(460.0 / bw, 340.0 / bh)
    pad = 30.0
    vw = bw * scale + 2 * pad
    vh = bh * scale + 2 * pad

    def sx(x: float) -> float:
        rel = (bbox["maxX_mm"] - x) if mirror_x else (x - bbox["minX_mm"])
        return pad + rel * scale

    def sy(y: float) -> float:
        return pad + (bbox["maxY_mm"] - y) * scale

    side_parts = [p for p in parts if p["layer"] == side]
    title = f"{side} Assembly ({len(side_parts)} parts)" + (" — Mirrored (Bench Flip)" if mirror_x else "")
    elems = [
        f'<rect x="0" y="0" width="{vw:.1f}" height="{vh:.1f}" fill="#0f172a" rx="6"/>',
        f'<rect x="{pad}" y="{pad}" width="{bw*scale:.1f}" height="{bh*scale:.1f}" fill="#14532d" stroke="#facc15" stroke-width="2" rx="4"/>',
        f'<text x="{pad}" y="{pad - 10}" font-family="sans-serif" font-size="13" font-weight="bold" fill="#f8fafc">{html.escape(title)}</text>',
    ]
    for p in side_parts:
        cx, cy = sx(p["x"]), sy(p["y"])
        is_pol = p["polarized"]
        fill = "#f59e0b" if is_pol else "#38bdf8"
        r = 7.5 if is_pol else 5.0
        des_esc = html.escape(p["des"])
        elems.append(
            f'<g class="asm-part" data-des="{des_esc.upper()}" data-lcsc="{html.escape(p["lcsc"].upper())}" data-pol="{1 if is_pol else 0}">'
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" fill="{fill}" fill-opacity="0.35" stroke="{fill}" stroke-width="1.8"/>'
        )
        if is_pol:
            ang_deg = (180.0 - p["rot"]) if mirror_x else p["rot"]
            rad = math.radians(ang_deg)
            ax = cx + (r + 5.5) * math.cos(rad)
            ay = cy - (r + 5.5) * math.sin(rad)
            elems.append(f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{ax:.1f}" y2="{ay:.1f}" stroke="#ef4444" stroke-width="2"/>')
            elems.append(f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="2.2" fill="#ef4444"/>')
        elems.append(
            f'<text x="{cx:.1f}" y="{cy - r - 2:.1f}" text-anchor="middle" font-family="monospace" font-size="9" fill="#f8fafc">{des_esc}</text></g>'
        )

    return f'<svg class="asm-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw:.1f} {vh:.1f}">' + "".join(elems) + "</svg>"


def build_assembly_html(parts: list[dict], bbox: dict, title: str) -> str:
    top_svg = _render_side_svg("Top", parts, bbox, mirror_x=False)
    bot_svg = _render_side_svg("Bottom", parts, bbox, mirror_x=True)
    pol_cnt = sum(1 for p in parts if p["polarized"])

    rows = []
    for p in sorted(parts, key=lambda x: x["des"]):
        badge = '<span style="color:#fbbf24;font-weight:bold">PIN-1 / POL</span>' if p["polarized"] else '<span style="color:#94a3b8">Non-pol</span>'
        rows.append(
            f'<tr class="asm-row" data-des="{html.escape(p["des"].upper())}" data-lcsc="{html.escape(p["lcsc"].upper())}" data-pol="{1 if p["polarized"] else 0}">'
            f'<td><b>{html.escape(p["des"])}</b></td><td>{p["layer"]}</td>'
            f'<td>{p["x"]:.2f}, {p["y"]:.2f}</td><td>{p["rot"]:.0f}°</td>'
            f'<td><code>{html.escape(p["lcsc"] or "-")}</code></td><td>{badge}</td></tr>'
        )

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/>
<title>PCB Assembly &amp; Polarity Map — {html.escape(title)}</title>
<style>
body{{margin:0;padding:18px;background:#0b1120;color:#e2e8f0;font-family:system-ui,sans-serif}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:14px 0}}
.asm-svg{{width:100%;height:auto;border:1px solid #334155;border-radius:8px}}
.bar{{display:flex;gap:12px;align-items:center;margin:10px 0}}
input[type=text]{{padding:6px 10px;border-radius:6px;border:1px solid #334155;background:#111827;color:#f8fafc;width:260px}}
table{{width:100%;border-collapse:collapse;font-size:13px;margin-top:12px}}
th,td{{padding:6px 10px;border-bottom:1px solid #1e293b;text-align:left}}
th{{background:#111827;color:#94a3b8}}
.dim{{opacity:0.15}}
</style></head><body>
<h2 style="margin:0 0 4px">PCB Assembly &amp; SMT Polarity Inspection Map — {html.escape(title)}</h2>
<div style="font-size:13px;color:#94a3b8">Board: {bbox['width_mm']:.2f} × {bbox['height_mm']:.2f} mm | Total Parts: {len(parts)} | Polarized Parts (red Pin-1 arrow): {pol_cnt}</div>
<div class="bar">
  <input id="q" type="text" placeholder="Filter by designator or LCSC (e.g. U1, C307331)..." oninput="applyFilter()"/>
  <label style="font-size:13px;cursor:pointer"><input id="pol" type="checkbox" onchange="applyFilter()"/> Polarized Only</label>
</div>
<div class="grid">{top_svg}{bot_svg}</div>
<table><thead><tr><th>Designator</th><th>Side</th><th>X, Y (mm)</th><th>Rot</th><th>LCSC</th><th>Polarity</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<script>
function applyFilter(){{
  var q=(document.getElementById('q').value||'').trim().toUpperCase();
  var polOnly=document.getElementById('pol').checked;
  document.querySelectorAll('.asm-part').forEach(function(el){{
    var match=(!q || el.dataset.des.indexOf(q)>=0 || el.dataset.lcsc.indexOf(q)>=0) && (!polOnly || el.dataset.pol==='1');
    el.classList.toggle('dim', !match);
  }});
  document.querySelectorAll('.asm-row').forEach(function(el){{
    var match=(!q || el.dataset.des.indexOf(q)>=0 || el.dataset.lcsc.indexOf(q)>=0) && (!polOnly || el.dataset.pol==='1');
    el.style.display=match?'':'none';
  }});
}}
</script>
</body></html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Top & Mirrored-Bottom PCB SMT Assembly & Polarity Map generator")
    ap.add_argument("--pnp", type=Path, help="Exported Pick-and-Place CSV")
    ap.add_argument("--placement", type=Path, help="Alternative pcb_placement_plan.json")
    ap.add_argument("--bom", type=Path, help="Optional BOM CSV to enrich LCSC part numbers")
    ap.add_argument("--gerber", type=Path, help="Optional Gerber ZIP for exact .GKO board outline")
    ap.add_argument("--out-html", type=Path, required=True, help="Output HTML5 Assembly & Polarity Map")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not args.pnp and not args.placement:
        print("Error: provide --pnp or --placement", file=sys.stderr)
        return 2

    try:
        bom_lookup = _load_bom_lookup(args.bom)
    except (OSError, ValueError, csv.Error) as exc:
        print(json.dumps({"ok": False, "failures": [str(exc)]}) if args.json else f"[FAIL] {exc}")
        return 1
    parts, bbox = _load_parts(args.pnp, args.placement, bom_lookup)

    if args.gerber and args.gerber.exists():
        with zipfile.ZipFile(args.gerber, "r") as zf:
            for name in zf.namelist():
                if name.upper().endswith(".GKO"):
                    bbox = parse_gko_bbox_mm(zf.read(name).decode("utf-8", errors="replace"))
                    break
    if not bbox:
        xs = [p["x"] for p in parts] or [0.0, 70.0]
        ys = [p["y"] for p in parts] or [0.0, 50.0]
        bbox = {
            "minX_mm": min(xs) - 3.0, "maxX_mm": max(xs) + 3.0,
            "minY_mm": min(ys) - 3.0, "maxY_mm": max(ys) + 3.0,
            "width_mm": max(xs) - min(xs) + 6.0, "height_mm": max(ys) - min(ys) + 6.0,
        }

    title = (args.pnp or args.placement).stem
    html_out = build_assembly_html(parts, bbox, title)
    args.out_html.parent.mkdir(parents=True, exist_ok=True)
    args.out_html.write_text(html_out, encoding="utf-8")

    summary = {
        "ok": len(parts) > 0,
        "totalParts": len(parts),
        "topCount": sum(1 for p in parts if p["layer"] == "Top"),
        "bottomCount": sum(1 for p in parts if p["layer"] == "Bottom"),
        "polarizedCount": sum(1 for p in parts if p["polarized"]),
        "outHtml": str(args.out_html),
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            f"PCB Assembly Map ({title}): {summary['totalParts']} parts "
            f"(Top={summary['topCount']}, Bottom={summary['bottomCount']}, Polarized={summary['polarizedCount']}) -> {args.out_html}"
        )
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
