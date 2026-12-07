#!/usr/bin/env python3
"""
sch_interactive_viewer.py - Zero-CDN Interactive Multi-Page Schematic Visual Viewer (`eda_skill.py sch-viewer`).

Compiles `sch_plans/*_plan.json` into a single-file, zero-CDN HTML5 interactive schematic browser
(`sch_viewer.html`) featuring:
  - Multi-page sheet tabs (`P1`, `P2`, ...) with crisp SVG/Canvas pan & zoom
  - Click-to-inspect any component block (Designator, LCSC ID, coordinates, connected nets)
  - Live net & designator search bar with instant glow-highlighting across the active sheet

Usage:
  python scripts/sch_interactive_viewer.py --plans sch_plans/*_plan.json --spec design_spec.json --out sch_viewer.html
"""
from __future__ import annotations

import argparse
import html
import json
from collections import defaultdict
from pathlib import Path


def _build_sheet_model(plan_path: Path) -> dict:
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    title = str(plan.get("sheetName") or plan.get("title") or plan_path.stem)
    comp_nets: dict[str, set[str]] = defaultdict(set)

    for c in (plan.get("components") or []):
        des = str(c.get("designator") or "")
        for n in (c.get("pins") or {}).values():
            ns = str(n or "").strip()
            if ns and ns.upper() != "NC":
                comp_nets[des].add(ns)
    for conn in (plan.get("connections") or []):
        ns = str(conn.get("net") or "").strip()
        for k in ("from", "to"):
            ep = str(conn.get(k) or "")
            if "." in ep and ns:
                comp_nets[ep.split(".", 1)[0]].add(ns)
    for bus in (plan.get("buses") or []):
        ns = str(bus.get("net") or "").strip()
        for t in (bus.get("taps") or []):
            if "." in str(t) and ns:
                comp_nets[str(t).split(".", 1)[0]].add(ns)
    for ss in (plan.get("sideStubs") or []):
        des = str(ss.get("comp") or "")
        for p in (ss.get("pins") or []):
            ns = str(p.get("net") or "").strip()
            if ns:
                comp_nets[des].add(ns)

    comps = []
    for c in (plan.get("components") or []):
        des = str(c.get("designator") or "")
        comps.append({
            "des": des,
            "lcsc": str(c.get("lcsc") or ""),
            "x": float(c.get("x", 100)),
            "y": float(c.get("y", 200)),
            "rot": float(c.get("rotation", 0)),
            "nets": sorted(comp_nets.get(des, set())),
        })

    blocks = []
    for b in (plan.get("blocks") or []):
        blocks.append({
            "title": str(b.get("title") or b.get("id") or ""),
            "x": float(b.get("x", 0)),
            "y": float(b.get("y", 0)),
            "w": float(b.get("width", 200)),
            "h": float(b.get("height", 200)),
        })

    conns = []
    for cn in (plan.get("connections") or []):
        f_ep = str(cn.get("from") or "").split(".", 1)[0]
        t_ep = str(cn.get("to") or "").split(".", 1)[0]
        if f_ep and t_ep:
            entry = {
                "net": str(cn.get("net") or ""),
                "from": f_ep,
                "to": t_ep,
                "route": str(cn.get("route") or "HV").upper(),
            }
            if cn.get("midX") is not None:
                entry["midX"] = float(cn["midX"])
            if cn.get("midY") is not None:
                entry["midY"] = float(cn["midY"])
            conns.append(entry)

    return {
        "file": plan_path.name,
        "name": title,
        "blocks": blocks,
        "components": comps,
        "connections": conns,
        "notes": [str(n.get("text") if isinstance(n, dict) else n) for n in (plan.get("notes") or [])],
    }


def render_html(project: str, sheets: list[dict]) -> str:
    payload = json.dumps({"project": project, "sheets": sheets}, ensure_ascii=False).replace("</", "<\\/")
    esc_proj = html.escape(project)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Interactive Schematic Viewer — {esc_proj}</title>
<style>
  :root{{--bg:#0b1120;--panel:#111827;--border:#1f2937;--text:#f1f5f9;--muted:#94a3b8;--accent:#38bdf8;--hi:#fbbf24;}}
  *{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--text);font-family:'Segoe UI',system-ui,sans-serif;height:100vh;display:flex;flex-direction:column;overflow:hidden}}
  header{{background:var(--panel);border-bottom:1px solid var(--border);padding:10px 18px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}}
  h1{{margin:0;font-size:16px}} .bar{{display:flex;gap:8px;align-items:center;flex-wrap:wrap}}
  button,input{{background:#1e293b;border:1px solid #334155;color:var(--text);padding:5px 10px;border-radius:6px;font-size:12px}}
  button{{cursor:pointer;font-weight:600}} button.active{{background:#2563eb;border-color:#3b82f6}}
  input{{width:230px}}
  .main{{flex:1;display:flex;min-height:0}}
  .canvas-wrap{{flex:1;position:relative;overflow:hidden;cursor:grab}} .canvas-wrap:active{{cursor:grabbing}}
  canvas{{width:100%;height:100%;display:block}}
  aside{{width:300px;background:var(--panel);border-left:1px solid var(--border);padding:14px;overflow:auto;font-size:12px}}
  .card{{background:#0f172a;border:1px solid #1e293b;border-radius:8px;padding:10px;margin-bottom:10px}}
  .pill{{display:inline-block;background:#1e293b;border:1px solid #334155;border-radius:4px;padding:2px 6px;margin:2px;cursor:pointer;font-family:monospace}}
  .pill:hover{{border-color:var(--accent);color:var(--accent)}}
</style></head><body>
<header>
  <div><h1>Interactive Schematic Viewer — {esc_proj}</h1></div>
  <div class="bar" id="tabs"></div>
  <div class="bar">
    <input id="q" placeholder="Search RefDes, LCSC or Net..." oninput="setQuery(this.value)"/>
    <button onclick="zoomBy(1.2)">Zoom +</button>
    <button onclick="zoomBy(0.83)">Zoom -</button>
    <button onclick="resetView()">Fit</button>
  </div>
</header>
<div class="main">
  <div class="canvas-wrap"><canvas id="cv"></canvas></div>
  <aside id="inspector"><div class="card"><b>Inspector</b><p style="color:#94a3b8">Click any symbol on the canvas or search a net/designator above to cross-probe.</p></div></aside>
</div>
<script>
const DATA = {payload};
let curIdx = 0, scale = 0.65, ox = 40, oy = 40, query = '', selDes = null, drag = false, lx = 0, ly = 0;
const cv = document.getElementById('cv'), ctx = cv.getContext('2d');

function buildTabs() {{
  const el = document.getElementById('tabs');
  el.innerHTML = DATA.sheets.map((s,i)=>`<button class="${{i===curIdx?'active':''}}" onclick="selectSheet(${{i}})">${{s.name}} (${{s.components.length}})</button>`).join('');
}}
function selectSheet(i) {{ curIdx = i; selDes = null; buildTabs(); resetView(); }}
function setQuery(v) {{ query = v.trim().toUpperCase(); draw(); }}
function zoomBy(f) {{ scale = Math.max(0.2, Math.min(4.0, scale * f)); draw(); }}
function resetView() {{
  const s = DATA.sheets[curIdx];
  const xs = s.components.map(c=>c.x), ys = s.components.map(c=>c.y);
  const minX = Math.min(...xs, 0) - 80, maxX = Math.max(...xs, 800) + 120;
  const minY = Math.min(...ys, 0) - 80, maxY = Math.max(...ys, 600) + 120;
  scale = Math.min((cv.width - 60) / Math.max(200, maxX - minX), (cv.height - 60) / Math.max(200, maxY - minY));
  ox = 30 - minX * scale; oy = cv.height - 30 + minY * scale;
  draw();
}}
function w2s(x, y) {{ return [ox + x * scale, oy - y * scale]; }}
function matches(c) {{
  if (!query) return false;
  return c.des.toUpperCase().includes(query) || c.lcsc.toUpperCase().includes(query) || c.nets.some(n=>n.toUpperCase().includes(query));
}}
function draw() {{
  const s = DATA.sheets[curIdx];
  ctx.fillStyle = '#0b1120'; ctx.fillRect(0, 0, cv.width, cv.height);
  // Blocks
  for (const b of s.blocks) {{
    const [x1, y1] = w2s(b.x, b.y + b.h), [x2, y2] = w2s(b.x + b.w, b.y);
    ctx.strokeStyle = '#334155'; ctx.lineWidth = 1.2; ctx.setLineDash([5,4]);
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1); ctx.setLineDash([]);
    ctx.fillStyle = '#94a3b8'; ctx.font = '11px Segoe UI'; ctx.fillText(b.title, x1 + 6, y1 + 14);
  }}
  const byDes = Object.fromEntries(s.components.map(c=>[c.des, c]));
  // Connections (HV / VH / HVH / VHV orthogonal wires)
  for (const cn of s.connections) {{
    const a = byDes[cn.from], b = byDes[cn.to]; if (!a || !b) continue;
    const hi = query && cn.net.toUpperCase().includes(query);
    const [x1, y1] = w2s(a.x, a.y), [x2, y2] = w2s(b.x, b.y);
    ctx.strokeStyle = hi ? '#fbbf24' : '#38bdf8'; ctx.lineWidth = hi ? 2.5 : 1.3;
    ctx.beginPath(); ctx.moveTo(x1, y1);
    const rt = (cn.route || 'HV').toUpperCase();
    if (rt === 'HVH') {{
      const [mx] = w2s(cn.midX !== undefined ? cn.midX : (a.x + b.x) / 2, a.y);
      ctx.lineTo(mx, y1); ctx.lineTo(mx, y2); ctx.lineTo(x2, y2);
    }} else if (rt === 'VHV') {{
      const [, my] = w2s(a.x, cn.midY !== undefined ? cn.midY : (a.y + b.y) / 2);
      ctx.lineTo(x1, my); ctx.lineTo(x2, my); ctx.lineTo(x2, y2);
    }} else if (rt === 'VH') {{
      ctx.lineTo(x1, y2); ctx.lineTo(x2, y2);
    }} else {{
      ctx.lineTo(x2, y1); ctx.lineTo(x2, y2);
    }}
    ctx.stroke();
  }}
  // Components
  for (const c of s.components) {{
    const [sx, sy] = w2s(c.x, c.y);
    const hi = c.des === selDes || matches(c);
    const isIC = c.des.startsWith('U') || c.des.startsWith('J');
    const bw = (isIC ? 44 : 26) * Math.max(0.65, scale), bh = (isIC ? 30 : 18) * Math.max(0.65, scale);
    ctx.fillStyle = hi ? '#451a03' : (isIC ? '#1e293b' : '#0f172a');
    ctx.strokeStyle = hi ? '#fbbf24' : (isIC ? '#38bdf8' : '#34d399');
    ctx.lineWidth = hi ? 2.4 : 1.3;
    ctx.fillRect(sx - bw/2, sy - bh/2, bw, bh); ctx.strokeRect(sx - bw/2, sy - bh/2, bw, bh);
    ctx.fillStyle = hi ? '#fde68a' : '#f8fafc'; ctx.font = 'bold 11px monospace'; ctx.textAlign = 'center';
    ctx.fillText(c.des, sx, sy + 4);
  }}
  ctx.textAlign = 'left';
}}
function showInspector(c) {{
  const el = document.getElementById('inspector');
  if (!c) return;
  const pills = c.nets.map(n=>`<span class="pill" onclick="document.getElementById('q').value='${{n}}';setQuery('${{n}}')">${{n}}</span>`).join('');
  el.innerHTML = `<div class="card"><h3 style="margin:0 0 6px;color:#38bdf8">${{c.des}}</h3>
    <div><b>LCSC:</b> ${{c.lcsc || '&mdash;'}}</div><div><b>Pos:</b> (${{c.x}}, ${{c.y}}) rot ${{c.rot}}&deg;</div></div>
    <div class="card"><b>Connected Nets (${{c.nets.length}})</b><div style="margin-top:6px">${{pills || 'None'}}</div></div>`;
}}
cv.addEventListener('mousedown', e => {{ drag = true; lx = e.clientX; ly = e.clientY; }});
window.addEventListener('mouseup', () => drag = false);
window.addEventListener('mousemove', e => {{ if (!drag) return; ox += e.clientX - lx; oy += e.clientY - ly; lx = e.clientX; ly = e.clientY; draw(); }});
cv.addEventListener('wheel', e => {{ e.preventDefault(); zoomBy(e.deltaY < 0 ? 1.12 : 0.89); }});
cv.addEventListener('click', e => {{
  const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
  const s = DATA.sheets[curIdx];
  let best = null, bd = 28;
  for (const c of s.components) {{
    const [sx, sy] = w2s(c.x, c.y); const d = Math.hypot(mx - sx, my - sy);
    if (d < bd) {{ bd = d; best = c; }}
  }}
  if (best) {{ selDes = best.des; showInspector(best); draw(); }}
}});
function resize() {{ cv.width = cv.parentElement.clientWidth; cv.height = cv.parentElement.clientHeight; resetView(); }}
window.addEventListener('resize', resize);
buildTabs(); resize();
</script></body></html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Zero-CDN interactive multi-page schematic viewer generator")
    ap.add_argument("--plans", nargs="+", required=True, help="One or more sch_page_plan.json files")
    ap.add_argument("--spec", help="Optional design_spec.json")
    ap.add_argument("--out", required=True, help="Output HTML path (e.g. sch_viewer.html)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig")) if (args.spec and Path(args.spec).exists()) else {}
    proj = (spec.get("project") or {}).get("friendly_name") or Path(args.plans[0]).parent.parent.name
    sheets = [_build_sheet_model(Path(p)) for p in args.plans]

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(render_html(proj, sheets), encoding="utf-8")

    total_parts = sum(len(s["components"]) for s in sheets)
    res = {"ok": True, "project": proj, "sheets": len(sheets), "components": total_parts, "out": str(out_p)}
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"[sch-viewer] Built zero-CDN Interactive Schematic Viewer ({proj}): {len(sheets)} sheets, {total_parts} parts -> {out_p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
