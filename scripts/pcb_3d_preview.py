#!/usr/bin/env python3
"""
pcb_3d_preview.py - Zero-CDN Interactive 3D Extruded PCB Visualizer (`eda_skill.py pcb-3d`).

Generates a pure-HTML5-Canvas, zero-external-dependency interactive 3D PCB viewer (`pcb_3d_preview.html`)
directly from `pcb_placement_plan.json` (plus optional `design_spec.json` & `pre_eda_bom.csv`):
  - Mouse-drag 3D orbit (yaw/pitch) + scroll/button zoom + preset views (Isometric, Top, Bottom, Edge)
  - Soldermask theme switcher (JLCPCB Green, Matte Black, Royal Blue, Red, White)
  - Realistic package 3D Z-heights & material colors (metallic RF shields, USB-C shells, black IC epoxy,
    gold/silver SMD ceramics, cylindrical buzzers, bottom-side components, mounting holes)

Usage:
  python scripts/pcb_3d_preview.py --placement pcb_placement_plan.json --spec design_spec.json --out pcb_3d_preview.html
"""
from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

from draft_support.mechanics import board_geometry


def _infer_3d_style(des: str, lcsc: str, zone: str, w: float, h: float) -> tuple[float, str, str]:
    """Return (z_height_mm, body_color, top_accent_color)."""
    d = des.upper()
    z = zone.upper()
    lc = lcsc.upper()
    if "C2913202" in lc or (d.startswith("U") and max(w, h) >= 14.0):
        return (3.2, "#94a3b8", "#cbd5e1")  # Metallic RF shield module (ESP32-WROOM)
    if "C165948" in lc or "USB" in z or (d.startswith("J") and max(w, h) >= 8.0):
        return (3.3, "#cbd5e1", "#e2e8f0")  # Metallic USB-C / connector shell
    if d.startswith(("BZ", "LS")) or "BUZZER" in z:
        return (5.2, "#1e293b", "#334155")  # Tall black buzzer
    if d.startswith(("SW", "KEY", "BTN")):
        return (2.5, "#475569", "#eab308")  # Tactile switch
    if d.startswith("J"):
        return (4.5, "#1e293b", "#f59e0b")  # Pin header / JST connector
    if d.startswith("L") and max(w, h) >= 3.5:
        return (2.2, "#334155", "#64748b")  # Shielded power inductor
    if d.startswith(("U", "IC")):
        return (1.6, "#1f2937", "#374151")  # Molded black IC epoxy
    if d.startswith("Q"):
        return (1.1, "#1f2937", "#4b5563")  # SOT-23 transistor
    if d.startswith(("D", "LED")):
        return (0.9, "#fef08a", "#ef4444")  # Diode / LED
    if d.startswith("C"):
        return (0.85, "#b45309", "#d97706")  # Tan MLCC ceramic
    if d.startswith("F"):
        return (1.0, "#15803d", "#22c55e")  # Green PPTC polyfuse
    return (0.65, "#111827", "#334155")     # Black thick-film SMD resistor


def build_3d_model(placement_path: Path, spec_path: Path | None = None) -> dict:
    pl = json.loads(placement_path.read_text(encoding="utf-8-sig"))
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig")) if (spec_path and spec_path.exists()) else {}
    proj = (spec.get("project") or {}).get("friendly_name") or pl.get("project") or placement_path.parent.name
    bw, bh, holes = board_geometry(spec, pl)
    thick = float((spec.get("mechanical_and_stackup") or {}).get("thickness_mm", 1.6))

    boxes = []
    for p in pl.get("placements") or []:
        des = str(p.get("designator") or "")
        lcsc = str(p.get("lcsc") or "")
        zone = str(p.get("zone") or "")
        w = max(1.0, float(p.get("w_mm", 2.0)))
        h = max(1.0, float(p.get("h_mm", 1.4)))
        z_h, col, top_c = _infer_3d_style(des, lcsc, zone, w, h)
        boxes.append({
            "des": des,
            "lcsc": lcsc,
            "x": round(float(p.get("x_mm", 0.0)), 2),
            "y": round(float(p.get("y_mm", 0.0)), 2),
            "w": round(w, 2),
            "h": round(h, 2),
            "rotation": float(p.get("rotation", 0.0)),
            "zh": round(z_h, 2),
            "layer": "Bottom" if str(p.get("layer", "Top")).lower().startswith("b") else "Top",
            "col": col,
            "topCol": top_c,
        })

    max_z = max([bx["zh"] for bx in boxes] + [1.6])
    return {
        "project": proj,
        "board": {"w": bw, "h": bh, "t": thick},
        "holes": holes,
        "maxComponentZMm": max_z,
        "components": boxes,
    }


def render_3d_html(model: dict) -> str:
    title = html.escape(model["project"])
    payload = json.dumps(model, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>3D PCB Preview — {title}</title>
<style>
  :root{{--bg:#020617;--panel:#0f172a;--border:#1e293b;--text:#f1f5f9;--muted:#94a3b8;--accent:#38bdf8;}}
  *{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--text);font-family:'Segoe UI',system-ui,sans-serif;height:100vh;display:flex;flex-direction:column;overflow:hidden}}
  header{{background:var(--panel);border-bottom:1px solid var(--border);padding:10px 18px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}}
  h1{{margin:0;font-size:16px}} .meta{{font-size:12px;color:var(--muted)}}
  .ctrls{{display:flex;gap:6px;flex-wrap:wrap;align-items:center}}
  button,select{{background:#1e293b;border:1px solid #334155;color:var(--text);padding:5px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600}}
  button:hover{{border-color:var(--accent)}}
  .stage{{flex:1;position:relative;cursor:grab}} .stage:active{{cursor:grabbing}}
  canvas{{width:100%;height:100%;display:block}}
  .hud{{position:absolute;bottom:14px;left:16px;background:rgba(15,23,42,.86);border:1px solid #334155;border-radius:8px;padding:8px 12px;font-size:12px;color:#cbd5e1;pointer-events:none}}
</style></head><body>
<header>
  <div>
    <h1>Interactive 3D PCB Preview — {title}</h1>
    <div class="meta">{model['board']['w']} × {model['board']['h']} × {model['board']['t']} mm | {len(model['components'])} Components | Max Top Z: {model['maxComponentZMm']} mm</div>
  </div>
  <div class="ctrls">
    <button onclick="setView(-0.65,0.68)">Isometric</button>
    <button onclick="setView(0,0.02)">Top</button>
    <button onclick="setView(0,3.12)">Bottom</button>
    <button onclick="setView(0,1.42)">Front Edge</button>
    <button onclick="zoom(1.18)">+</button>
    <button onclick="zoom(0.84)">-</button>
    <select id="maskTheme" onchange="draw()">
      <option value="#065f46,#047857">JLCPCB Green</option>
      <option value="#111827,#1f2937">Matte Black</option>
      <option value="#1e3a8a,#1d4ed8">Royal Blue</option>
      <option value="#7f1d1d,#991b1b">Crimson Red</option>
      <option value="#cbd5e1,#e2e8f0">Arctic White</option>
    </select>
  </div>
</header>
<div class="stage" id="stage">
  <canvas id="cv"></canvas>
  <div class="hud">Drag to Orbit 3D &nbsp;|&nbsp; Scroll to Zoom &nbsp;|&nbsp; Zero-CDN Pure Canvas Engine</div>
</div>
<script>
const M = {payload};
const cv = document.getElementById('cv');
const ctx = cv.getContext('2d');
let yaw = -0.65, pitch = 0.68, zoomScale = 1.0, dragging = false, lx = 0, ly = 0;

function resize(){{ cv.width = cv.clientWidth * devicePixelRatio; cv.height = cv.clientHeight * devicePixelRatio; draw(); }}
window.addEventListener('resize', resize);
cv.addEventListener('mousedown', e => {{ dragging = true; lx = e.clientX; ly = e.clientY; }});
window.addEventListener('mouseup', () => dragging = false);
window.addEventListener('mousemove', e => {{
  if (!dragging) return;
  yaw += (e.clientX - lx) * 0.008;
  pitch = Math.max(0.01, Math.min(3.13, pitch + (e.clientY - ly) * 0.008));
  lx = e.clientX; ly = e.clientY;
  draw();
}});
cv.addEventListener('wheel', e => {{ e.preventDefault(); zoom(e.deltaY < 0 ? 1.1 : 0.9); }}, {{passive:false}});

function setView(y, p){{ yaw = y; pitch = p; draw(); }}
function zoom(f){{ zoomScale = Math.max(0.4, Math.min(3.5, zoomScale * f)); draw(); }}

function proj(x, y, z){{
  const cx = M.board.w / 2, cy = M.board.h / 2;
  const rx = x - cx, ry = y - cy, rz = z;
  const x1 = rx * Math.cos(yaw) - ry * Math.sin(yaw);
  const y1 = rx * Math.sin(yaw) + ry * Math.cos(yaw);
  const y2 = y1 * Math.cos(pitch) - rz * Math.sin(pitch);
  const z2 = y1 * Math.sin(pitch) + rz * Math.cos(pitch);
  const base = Math.min(cv.width, cv.height) / (Math.max(M.board.w, M.board.h) * 1.48) * zoomScale;
  return {{ sx: cv.width/2 + x1 * base, sy: cv.height/2 - y2 * base, depth: z2 }};
}}

function addBoxFaces(faces, x0, y0, z0, x1, y1, z1, sideCol, topCol, label, angle = 0){{
  const cx=(x1+x0)/2, cy=(y1+y0)/2, a=angle*Math.PI/180, c=Math.cos(a), s=Math.sin(a);
  const vertex=(x,y,z)=>proj(cx+(x-cx)*c-(y-cy)*s, cy+(x-cx)*s+(y-cy)*c, z);
  const pts = [
    vertex(x0,y0,z0), vertex(x1,y0,z0), vertex(x1,y1,z0), vertex(x0,y1,z0),
    vertex(x0,y0,z1), vertex(x1,y0,z1), vertex(x1,y1,z1), vertex(x0,y1,z1)
  ];
  const quads = [
    [[4,5,6,7], topCol, label],
    [[0,3,2,1], sideCol, ''],
    [[0,1,5,4], sideCol, ''],
    [[1,2,6,5], sideCol, ''],
    [[2,3,7,6], sideCol, ''],
    [[3,0,4,7], sideCol, '']
  ];
  quads.forEach(([idx, col, lbl]) => {{
    const p = idx.map(i => pts[i]);
    const depth = (p[0].depth + p[1].depth + p[2].depth + p[3].depth) / 4;
    const boardZ = !label && (idx[0]===4 && idx[2]===6 || idx[0]===0 && idx[1]===3) ? (idx[0]===4 ? z1 : z0) : null;
    faces.push({{ p, col, depth, lbl, boardZ }});
  }});
}}

function draw(){{
  ctx.clearRect(0, 0, cv.width, cv.height);
  const [maskSide, maskTop] = document.getElementById('maskTheme').value.split(',');
  const faces = [];
  const t = M.board.t;
  addBoxFaces(faces, 0, 0, -t/2, M.board.w, M.board.h, t/2, maskSide, maskTop, '');
  M.components.forEach(c => {{
    const z0 = c.layer === 'Bottom' ? (-t/2 - c.zh) : (t/2);
    const z1 = c.layer === 'Bottom' ? (-t/2) : (t/2 + c.zh);
    addBoxFaces(faces, c.x - c.w/2, c.y - c.h/2, z0, c.x + c.w/2, c.y + c.h/2, z1, c.col, c.topCol, c.des, c.rotation);
  }});
  faces.sort((a, b) => a.depth - b.depth);
  faces.forEach(f => {{
    ctx.beginPath();
    ctx.moveTo(f.p[0].sx, f.p[0].sy);
    for (let i = 1; i < 4; i++) ctx.lineTo(f.p[i].sx, f.p[i].sy);
    ctx.closePath();
    ctx.fillStyle = f.col;
    ctx.fill();
    ctx.strokeStyle = 'rgba(15,23,42,0.55)';
    ctx.lineWidth = Math.max(1, devicePixelRatio * 0.7);
    ctx.stroke();
    if (f.boardZ !== null) M.holes.forEach(h => {{
      const r = h.diameter_mm/2;
      ctx.beginPath();
      for (let i=0; i<40; i++) {{
        const a=i*Math.PI/20, p=proj(h.x_mm+r*Math.cos(a),h.y_mm+r*Math.sin(a),f.boardZ);
        if (i===0) ctx.moveTo(p.sx,p.sy); else ctx.lineTo(p.sx,p.sy);
      }}
      ctx.closePath(); ctx.fillStyle='#020617'; ctx.fill(); ctx.strokeStyle='#94a3b8'; ctx.stroke();
    }});
    if (f.lbl && zoomScale >= 0.7){{
      const mx = (f.p[0].sx + f.p[2].sx) / 2, my = (f.p[0].sy + f.p[2].sy) / 2;
      ctx.fillStyle = '#0f172a';
      ctx.font = 'bold ' + Math.round(9 * devicePixelRatio) + 'px Consolas,monospace';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(f.lbl, mx, my);
    }}
  }});
}}

resize();
</script></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate a zero-CDN interactive 3D extruded PCB HTML viewer.")
    ap.add_argument("--placement", type=Path, required=True, help="Path to pcb_placement_plan.json")
    ap.add_argument("--spec", type=Path, help="Optional design_spec.json")
    ap.add_argument("--out", type=Path, required=True, help="Output pcb_3d_preview.html path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    model = build_3d_model(args.placement, args.spec)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_3d_html(model), encoding="utf-8")

    res = {"ok": True, "project": model["project"], "componentCount": len(model["components"]), "maxComponentZMm": model["maxComponentZMm"], "outHtml": str(args.out)}
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"[PCB-3D] Built zero-CDN 3D PCB Preview ({model['project']}): {res['componentCount']} parts, max Z={res['maxComponentZMm']}mm -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
