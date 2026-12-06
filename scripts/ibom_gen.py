#!/usr/bin/env python3
"""
ibom_gen.py - Zero-CDN Interactive BOM & Hand-Soldering / PCBA Inspection Workbench (`eda_skill.py ibom`).

Generates a KiCad-iBOM-inspired single-file HTML5 workbench (`ibom.html`) supporting BOTH:
  - Pre-EDA mode : `--placement pcb_placement_plan.json` (+ optional `--bom pre_eda_bom.csv`)
  - Post-EDA mode: `--pnp PickAndPlace.csv` (+ optional `--bom BOM.csv`, `--spec design_spec.json`)

Features:
  - Split-pane live workbench: grouped BOM checklist on left, interactive SVG PCB canvas on right
  - Click any BOM row -> highlights ALL matching footprints in neon amber on the PCB with Pin-1 dots
  - Click any PCB footprint -> selects & scrolls to its BOM row
  - Top / Bottom (Mirrored Bench Flip) / All view switcher + Zoom controls
  - Persistent `localStorage` Sourced & Placed checkboxes with real-time completion progress bar

Usage:
  python scripts/ibom_gen.py --placement pcb_placement_plan.json --bom pre_eda_bom.csv --out ibom.html
  python scripts/ibom_gen.py --pnp V1_PnP.csv --bom V1_BOM.csv --spec design_spec.json --out ibom.html
"""
from __future__ import annotations

import argparse
import csv
import html
import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jlc_stock_check import read_text_auto  # noqa: E402


def _parse_csv_rows(path: Path) -> list[dict]:
    text = read_text_auto(path)
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel
    return list(csv.DictReader(io.StringIO(text), dialect=dialect))


def _load_bom_lookup(bom_path: Path | None) -> dict[str, dict]:
    """Return designator -> {value, footprint, lcsc} lookup."""
    lookup: dict[str, dict] = {}
    if not bom_path or not bom_path.exists():
        return lookup
    for row in _parse_csv_rows(bom_path):
        norm = {str(k).strip().lower(): str(v).strip() for k, v in row.items() if k}
        des_str = norm.get("designator") or norm.get("comment_ref") or norm.get("ref") or norm.get("designators") or ""
        val = norm.get("comment") or norm.get("value") or norm.get("name") or norm.get("mpn") or ""
        fp = norm.get("footprint") or norm.get("package") or ""
        lcsc = norm.get("lcsc") or norm.get("lcsc part") or norm.get("supplier part") or norm.get("lcsc part #") or ""
        for d in re.split(r"[,\s;]+", des_str):
            d = d.strip()
            if d:
                lookup[d] = {"value": val, "footprint": fp, "lcsc": lcsc}
    return lookup


def _is_polarized(des: str) -> bool:
    return bool(re.match(r"^(U|IC|D|LED|Q|J|CON|CN|BT|BZ|Y)\d+", des.upper()))


def load_components(
    placement_path: Path | None,
    pnp_path: Path | None,
    bom_path: Path | None,
    spec_path: Path | None,
) -> dict:
    bom_lut = _load_bom_lookup(bom_path)
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig")) if (spec_path and spec_path.exists()) else {}
    proj_name = (spec.get("project") or {}).get("friendly_name") or ""
    mech = spec.get("mechanical_and_stackup") or {}
    board_w = float(mech.get("width_mm", 0.0))
    board_h = float(mech.get("height_mm", 0.0))
    holes: list[dict] = list(mech.get("mounting_holes") or [])
    comps: list[dict] = []

    if placement_path and placement_path.exists():
        pl = json.loads(placement_path.read_text(encoding="utf-8-sig"))
        if not proj_name:
            proj_name = str(pl.get("project") or placement_path.parent.name)
        b = pl.get("board") or {}
        board_w = float(b.get("width_mm", board_w or 70.0))
        board_h = float(b.get("height_mm", board_h or 50.0))
        if pl.get("mounting_holes"):
            holes = list(pl["mounting_holes"])
        for p in pl.get("placements") or []:
            des = str(p.get("designator") or "")
            bm = bom_lut.get(des, {})
            comps.append({
                "des": des,
                "x": round(float(p.get("x_mm", 0.0)), 2),
                "y": round(float(p.get("y_mm", 0.0)), 2),
                "w": round(float(p.get("w_mm", 2.0)), 2),
                "h": round(float(p.get("h_mm", 1.4)), 2),
                "rot": round(float(p.get("rotation", 0.0)), 1),
                "layer": "Bottom" if str(p.get("layer", "Top")).lower().startswith("b") else "Top",
                "lcsc": str(p.get("lcsc") or bm.get("lcsc") or ""),
                "val": bm.get("value") or str(p.get("zone") or ""),
                "fp": bm.get("footprint") or f"{p.get('w_mm', 2)}x{p.get('h_mm', 1.4)}mm",
                "pol": _is_polarized(des),
            })
    elif pnp_path and pnp_path.exists():
        if not proj_name:
            proj_name = pnp_path.stem
        for row in _parse_csv_rows(pnp_path):
            norm = {str(k).strip().lower(): str(v).strip() for k, v in row.items() if k}
            des = norm.get("designator") or norm.get("ref") or ""
            if not des:
                continue
            def _f(keys: list[str], default: float = 0.0) -> float:
                for k in keys:
                    if k in norm and norm[k]:
                        m = re.search(r"-?\d+(?:\.\d+)?", norm[k])
                        if m:
                            return float(m.group(0))
                return default
            x = _f(["mid x", "center-x(mm)", "mid x(mm)", "x", "pos x"])
            y = _f(["mid y", "center-y(mm)", "mid y(mm)", "y", "pos y"])
            rot = _f(["rotation", "rot"])
            lay_s = (norm.get("layer") or norm.get("side") or "Top").lower()
            bm = bom_lut.get(des, {})
            comps.append({
                "des": des,
                "x": round(x, 2),
                "y": round(y, 2),
                "w": 3.0 if des.upper().startswith(("U", "J")) else 1.8,
                "h": 3.0 if des.upper().startswith(("U", "J")) else 1.2,
                "rot": round(rot, 1),
                "layer": "Bottom" if lay_s.startswith("b") else "Top",
                "lcsc": bm.get("lcsc") or "",
                "val": bm.get("value") or norm.get("comment") or norm.get("val") or "",
                "fp": bm.get("footprint") or norm.get("footprint") or norm.get("package") or "",
                "pol": _is_polarized(des),
            })
        if board_w <= 0 and comps:
            board_w = round(max(c["x"] for c in comps) + 6.0, 1)
        if board_h <= 0 and comps:
            board_h = round(max(c["y"] for c in comps) + 6.0, 1)

    # Group BOM rows
    grouped: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for c in sorted(comps, key=lambda item: (re.sub(r"\d+", "", item["des"]), int(re.sub(r"\D+", "", item["des"]) or 0))):
        key = (c["lcsc"] or "-", c["val"] or "-", c["fp"] or "-")
        grouped[key].append(c)

    bom_groups = []
    for idx, ((lcsc, val, fp), items) in enumerate(sorted(grouped.items(), key=lambda kv: (-len(kv[1]), kv[0][0])), start=1):
        layers_set = sorted({i["layer"] for i in items})
        bom_groups.append({
            "id": f"G{idx:03d}",
            "lcsc": lcsc,
            "val": val,
            "fp": fp,
            "qty": len(items),
            "layers": layers_set,
            "refs": [i["des"] for i in items],
        })

    return {
        "project": proj_name or "Hardware Board",
        "board": {"w": round(board_w or 70.0, 2), "h": round(board_h or 50.0, 2)},
        "holes": holes,
        "components": comps,
        "groups": bom_groups,
    }


def render_ibom_html(data: dict) -> str:
    title = html.escape(data["project"])
    payload_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Interactive BOM — {title}</title>
<style>
  :root {{ --bg:#0b1120; --panel:#111827; --card:#1e293b; --border:#334155; --text:#f1f5f9; --muted:#94a3b8; --accent:#38bdf8; --hi:#f59e0b; --ok:#10b981; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--text); font-family:'Segoe UI',system-ui,sans-serif; height:100vh; display:flex; flex-direction:column; overflow:hidden; }}
  header {{ background:var(--panel); border-bottom:1px solid var(--border); padding:10px 16px; display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }}
  header h1 {{ margin:0; font-size:16px; display:flex; align-items:center; gap:8px; }}
  .badge {{ background:#0369a1; color:#e0f2fe; font-size:11px; padding:2px 8px; border-radius:999px; }}
  .controls {{ display:flex; align-items:center; gap:8px; flex-wrap:wrap; }}
  input[type=text] {{ background:#0f172a; border:1px solid var(--border); color:var(--text); padding:6px 10px; border-radius:6px; width:210px; font-size:13px; }}
  button {{ background:var(--card); border:1px solid var(--border); color:var(--text); padding:6px 11px; border-radius:6px; cursor:pointer; font-size:12px; font-weight:600; }}
  button.active {{ background:#0284c7; border-color:#38bdf8; color:#fff; }}
  button:hover {{ border-color:var(--accent); }}
  .progress-wrap {{ display:flex; align-items:center; gap:8px; font-size:12px; color:var(--muted); }}
  .pbar {{ width:120px; height:8px; background:#1e293b; border-radius:999px; overflow:hidden; border:1px solid var(--border); }}
  .pbar-fill {{ height:100%; background:var(--ok); width:0%; transition:width .2s; }}
  main {{ flex:1; display:grid; grid-template-columns:minmax(360px, 44%) 1fr; min-height:0; }}
  .left {{ border-right:1px solid var(--border); overflow-y:auto; background:var(--panel); }}
  table {{ width:100%; border-collapse:collapse; font-size:12px; }}
  thead th {{ position:sticky; top:0; background:#0f172a; padding:8px 6px; text-align:left; border-bottom:1px solid var(--border); color:var(--muted); z-index:2; }}
  tbody tr {{ border-bottom:1px solid #1e293b; cursor:pointer; }}
  tbody tr:hover {{ background:#1e293b; }}
  tbody tr.selected {{ background:#172554; outline:1px solid var(--hi); }}
  tbody tr.done {{ opacity:0.52; text-decoration:line-through; }}
  td {{ padding:7px 6px; vertical-align:middle; }}
  .refs {{ font-family:Consolas,monospace; color:#cbd5e1; word-break:break-word; }}
  .lcsc {{ font-family:Consolas,monospace; color:var(--accent); white-space:nowrap; }}
  .right {{ display:flex; flex-direction:column; background:#020617; min-height:0; position:relative; }}
  .canvas-bar {{ padding:8px 14px; background:#0f172a; border-bottom:1px solid var(--border); display:flex; justify-content:space-between; align-items:center; font-size:12px; color:var(--muted); }}
  .svg-stage {{ flex:1; overflow:auto; display:flex; align-items:center; justify-content:center; padding:18px; }}
  svg {{ max-width:100%; max-height:100%; transition:transform .15s; }}
  .comp {{ cursor:pointer; }}
  .comp rect {{ fill:#1e293b; stroke:#64748b; stroke-width:0.25; }}
  .comp.bot rect {{ fill:#172554; stroke:#60a5fa; stroke-dasharray:0.5 0.3; }}
  .comp.placed rect {{ fill:#064e3b; stroke:#10b981; }}
  .comp.hi rect {{ fill:#78350f !important; stroke:#fbbf24 !important; stroke-width:0.55 !important; }}
  .comp text {{ fill:#e2e8f0; font-family:Consolas,monospace; pointer-events:none; }}
  .comp.hi text {{ fill:#fef08a; font-weight:700; }}
</style>
</head>
<body>
<header>
  <h1>Interactive BOM <span class="badge">{title}</span></h1>
  <div class="controls">
    <input type="text" id="searchBox" placeholder="Search Ref, LCSC, Value..." oninput="renderTable()" />
    <button id="btnAll" class="active" onclick="setLayer('ALL')">All</button>
    <button id="btnTop" onclick="setLayer('Top')">Top</button>
    <button id="btnBot" onclick="setLayer('Bottom')">Bottom (Flip)</button>
    <div class="progress-wrap">
      <div class="pbar"><div class="pbar-fill" id="pbarFill"></div></div>
      <span id="pbarText">0/0 Placed</span>
    </div>
  </div>
</header>
<main>
  <section class="left">
    <table>
      <thead><tr><th>Done</th><th>Qty</th><th>References</th><th>LCSC</th><th>Value / Zone</th><th>Pkg</th></tr></thead>
      <tbody id="bomBody"></tbody>
    </table>
  </section>
  <section class="right">
    <div class="canvas-bar">
      <span id="selInfo">Click any BOM row or PCB footprint to highlight</span>
      <div>
        <button onclick="zoom(1.2)">+</button>
        <button onclick="zoom(0.83)">-</button>
        <button onclick="resetZoom()">100%</button>
      </div>
    </div>
    <div class="svg-stage" id="svgStage"></div>
  </section>
</main>
<script>
const DATA = {payload_json};
const STORE_KEY = 'ibom_placed_' + DATA.project.replace(/\\W+/g, '_');
let placedSet = new Set(JSON.parse(localStorage.getItem(STORE_KEY) || '[]'));
let layerFilter = 'ALL';
let selectedGroupId = null;
let scale = 1.0;

function saveState() {{ localStorage.setItem(STORE_KEY, JSON.stringify([...placedSet])); }}

function setLayer(l) {{
  layerFilter = l;
  ['All','Top','Bot'].forEach(k => document.getElementById('btn'+k).classList.remove('active'));
  document.getElementById(l === 'ALL' ? 'btnAll' : (l === 'Top' ? 'btnTop' : 'btnBot')).classList.add('active');
  renderTable(); renderPcb();
}}

function zoom(f) {{ scale = Math.max(0.5, Math.min(4.0, scale * f)); const s = document.getElementById('pcbSvg'); if (s) s.style.transform = 'scale(' + scale + ')'; }}
function resetZoom() {{ scale = 1.0; zoom(1.0); }}

function toggleGroupPlaced(gid, checked) {{
  const g = DATA.groups.find(x => x.id === gid);
  if (!g) return;
  g.refs.forEach(r => checked ? placedSet.add(r) : placedSet.delete(r));
  saveState(); renderTable(); renderPcb();
}}

function selectGroup(gid) {{
  selectedGroupId = (selectedGroupId === gid) ? null : gid;
  const g = DATA.groups.find(x => x.id === selectedGroupId);
  document.getElementById('selInfo').textContent = g
    ? ('Selected ' + g.lcsc + ' | ' + g.val + ' (' + g.qty + ' pcs): ' + g.refs.join(', '))
    : 'Click any BOM row or PCB footprint to highlight';
  renderTable(); renderPcb();
}}

function renderTable() {{
  const q = document.getElementById('searchBox').value.trim().toUpperCase();
  const tbody = document.getElementById('bomBody');
  tbody.innerHTML = '';
  let totalPlaced = 0;
  DATA.components.forEach(c => {{ if (placedSet.has(c.des)) totalPlaced++; }});
  const pct = DATA.components.length ? Math.round(totalPlaced / DATA.components.length * 100) : 0;
  document.getElementById('pbarFill').style.width = pct + '%';
  document.getElementById('pbarText').textContent = totalPlaced + '/' + DATA.components.length + ' Placed (' + pct + '%)';

  DATA.groups.forEach(g => {{
    if (layerFilter !== 'ALL' && !g.layers.includes(layerFilter)) return;
    const hay = (g.refs.join(' ') + ' ' + g.lcsc + ' ' + g.val + ' ' + g.fp).toUpperCase();
    if (q && !hay.includes(q)) return;
    const allDone = g.refs.every(r => placedSet.has(r));
    const tr = document.createElement('tr');
    if (g.id === selectedGroupId) tr.classList.add('selected');
    if (allDone) tr.classList.add('done');
    tr.onclick = (e) => {{ if (e.target.tagName !== 'INPUT') selectGroup(g.id); }};
    tr.innerHTML =
      '<td><input type="checkbox" ' + (allDone ? 'checked' : '') + ' onchange="toggleGroupPlaced(\\'' + g.id + '\\', this.checked)" /></td>' +
      '<td><b>' + g.qty + '</b></td>' +
      '<td class="refs">' + g.refs.join(', ') + '</td>' +
      '<td class="lcsc">' + g.lcsc + '</td>' +
      '<td>' + g.val + '</td>' +
      '<td>' + g.fp + '</td>';
    tbody.appendChild(tr);
  }});
}}

function renderPcb() {{
  const bw = DATA.board.w, bh = DATA.board.h, pad = 4;
  const flip = (layerFilter === 'Bottom');
  const selG = DATA.groups.find(x => x.id === selectedGroupId);
  const hiRefs = new Set(selG ? selG.refs : []);
  let svg = '<svg id="pcbSvg" xmlns="http://www.w3.org/2000/svg" viewBox="' + (-pad) + ' ' + (-pad) + ' ' + (bw + pad*2) + ' ' + (bh + pad*2) + '" style="transform:scale(' + scale + ')">';
  svg += '<rect x="0" y="0" width="' + bw + '" height="' + bh + '" rx="1.2" fill="#064e3b" fill-opacity="0.35" stroke="#10b981" stroke-width="0.45" />';
  (DATA.holes || []).forEach(h => {{
    const hx = flip ? (bw - (h.x_mm || 0)) : (h.x_mm || 0);
    const hy = bh - (h.y_mm || 0);
    svg += '<circle cx="' + hx + '" cy="' + hy + '" r="' + ((h.drill_mm || 3.2)/2) + '" fill="#020617" stroke="#eab308" stroke-width="0.35" />';
  }});
  DATA.components.forEach(c => {{
    if (layerFilter !== 'ALL' && c.layer !== layerFilter) return;
    const cx = flip ? (bw - c.x) : c.x;
    const cy = bh - c.y;
    const cls = ['comp', c.layer === 'Bottom' ? 'bot' : 'top', placedSet.has(c.des) ? 'placed' : '', hiRefs.has(c.des) ? 'hi' : ''].join(' ');
    const gMatch = DATA.groups.find(g => g.refs.includes(c.des));
    const gid = gMatch ? gMatch.id : '';
    const fs = Math.max(0.85, Math.min(2.1, Math.min(c.w, c.h) * 0.55));
    svg += '<g class="' + cls + '" transform="translate(' + cx + ',' + cy + ') rotate(' + (-c.rot) + ')" onclick="selectGroup(\\'' + gid + '\\')">';
    svg += '<rect x="' + (-c.w/2) + '" y="' + (-c.h/2) + '" width="' + c.w + '" height="' + c.h + '" rx="0.25" />';
    if (c.pol) svg += '<circle cx="' + (-c.w/2 + 0.45) + '" cy="' + (-c.h/2 + 0.45) + '" r="0.32" fill="#f43f5e" />';
    svg += '<text x="0" y="' + (fs*0.35) + '" text-anchor="middle" font-size="' + fs.toFixed(2) + '">' + c.des + '</text>';
    svg += '<title>' + c.des + ' | ' + c.lcsc + ' | ' + c.val + ' (' + c.layer + ' @ ' + c.x + ',' + c.y + 'mm)</title>';
    svg += '</g>';
  }});
  svg += '</svg>';
  document.getElementById('svgStage').innerHTML = svg;
}}

renderTable();
renderPcb();
</script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate a zero-CDN Interactive BOM & hand-soldering PCB workbench.")
    ap.add_argument("--placement", help="Path to pcb_placement_plan.json (Pre-EDA mode)")
    ap.add_argument("--pnp", help="Path to PickAndPlace.csv (Post-EDA mode)")
    ap.add_argument("--bom", help="Optional BOM CSV to enrich Value/Footprint/LCSC")
    ap.add_argument("--spec", help="Optional design_spec.json for board name/size/holes")
    ap.add_argument("--out", required=True, help="Output HTML path (e.g. ibom.html)")
    ap.add_argument("--json", action="store_true", help="Print JSON summary")
    args = ap.parse_args()

    if not args.placement and not args.pnp:
        print("[ERROR] Provide either --placement pcb_placement_plan.json or --pnp PickAndPlace.csv.", file=sys.stderr)
        return 1

    data = load_components(
        Path(args.placement) if args.placement else None,
        Path(args.pnp) if args.pnp else None,
        Path(args.bom) if args.bom else None,
        Path(args.spec) if args.spec else None,
    )
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(render_ibom_html(data), encoding="utf-8")

    summary = {
        "ok": True,
        "project": data["project"],
        "outHtml": str(out_p),
        "componentCount": len(data["components"]),
        "bomGroupCount": len(data["groups"]),
        "boardMm": data["board"],
    }
    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(
            f"[IBOM] Built Interactive BOM ({data['project']}): "
            f"{summary['componentCount']} parts in {summary['bomGroupCount']} groups -> {out_p}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
