#!/usr/bin/env python3
"""
project_portal.py - Zero-CDN Single-File Interactive Hardware Engineering Portal (`eda_skill.py portal`).

Scans a generated hardware project directory (`concept_pipeline.py`, `pcb_signoff_pack.py`, or
`examples/esp32-s3-epaper/`) and compiles a self-contained, tabbed HTML5 workbench (`hardware_portal.html`):
  - Tab 1 (Overview)   : Board specs, power rails budget, MCU pin-mux table, artifact inventory
  - Tab 2 (Blueprints) : Inline SVG gallery (schematic previews, PCB floorplan, panelization, Gerber SVG)
  - Tab 3 (BOM)        : Live searchable BOM table parsed from `pre_eda_bom.csv` / `*BOM*.csv`
  - Tab 4 (Firmware)   : Copyable `board_pins.h`, `board_pins.py`, `bringup_smoke.py`, `bringup_smoke.ino`
  - Tab 5 (Reports)    : Embedded Markdown reports (`sch_review_pack.md`, `FAB_SPEC_NOTES.md`, `BOM_RISK_REPORT.md`, etc.)

Usage:
  python scripts/project_portal.py --project-dir examples/esp32-s3-epaper --out examples/esp32-s3-epaper/hardware_portal.html
"""
from __future__ import annotations

import argparse
import csv
import base64
import html
import io
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jlc_stock_check import read_text_auto  # noqa: E402
from project_audit import draft_status


def _find_first(root: Path, patterns: list[str]) -> Path | None:
    for pat in patterns:
        hits = sorted(root.glob(pat))
        if hits:
            return hits[0]
    return None


def _load_bom_table(root: Path) -> tuple[str, list[dict]]:
    bom_p = _find_first(root, ["pre_eda_bom.csv", "*BOM*.csv", "jlc_smt/JLC_BOM.csv", "outputs/*BOM*.csv"])
    if not bom_p:
        return "", []
    text = read_text_auto(bom_p)
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    return bom_p.relative_to(root).as_posix(), rows


def review_panel(root, review=None):
    if review is None:
        review = draft_status(root)
    state = review["state"]
    title, color = {
        "unverified": ("缺少匹配当前文件的复验记录", "#cbd5e1"),
        "blocked": ("连通性复验未通过", "#fca5a5"),
        "review": ("连通性检查通过，仍有警告", "#fcd34d"),
        "passed": ("已执行的连通性检查通过", "#5eead4"),
    }[state]
    messages = [f"<li>{html.escape(m)}</li>" for m in review["issues"] + review["warnings"]]
    changes = []
    receipt = root / "rebuild.json"
    if receipt.is_file() and state != "unverified":
        try:
            data = json.loads(receipt.read_text(encoding="utf-8-sig"))
            for item in data.get("connections", []):
                changes.append(f"{item['sheet']} · {item['endpoint']} → {item['net']}")
            for move in data.get("moves", []):
                changes.append(f"{move['des']} · 移动 {move['dist_mm']:.2f} mm · {move['after']['layer']}")
            messages.extend(f"<li>布局提示 · {html.escape(str(w))}</li>" for w in data.get("layoutWarnings", []))
        except (KeyError, TypeError, ValueError, OSError, AttributeError):
            changes = ["无法读取重建记录，请核对 rebuild.json。"]
    details = ""
    if changes:
        rows = "".join(f"<li>{html.escape(line)}</li>" for line in changes)
        details = f"<details><summary>查看本次重建的 {len(changes)} 处变更</summary><ul>{rows}</ul></details>"
    if state == "unverified":
        messages.append("<li>重新生成草案并复验，确认报告与当前原理图、网表、布局和物料清单一致。</li>")
    elif state == "blocked":
        messages.append("<li>打开 CONNECTIVITY_REVIEW.md，核对失败网络和引脚，再在副本里试修。</li>")
    return (f'<div class="card review" style="border-left:4px solid {color}">'
            f'<h3 style="color:{color}">{title}</h3>'
            f'<div>检查 {review["checks"]} 项　阻断 {len(review["blocking"])} 项　警告 {len(review["warnings"])} 条</div>'
            f'<ul>{"".join(messages)}</ul>{details}'
            '<div class="sub">离线设计草案 · 投板前仍需复核实际工程的 DRC、飞线和生产文件。</div></div>')


def requirements_panel(root, review=None):
    coverage = (draft_status(root) if review is None else review).get("coverage")
    if not coverage:
        return ""
    states = {"checked": ("已核对", "#5eead4"), "missing": ("缺失或接线不符", "#fca5a5"),
              "review": ("待核对", "#fcd34d")}
    rows = []
    for item in coverage["checks"]:
        state, color = states[item["status"]]
        label = html.escape(item["name"])
        refs = html.escape(", ".join(item["designators"]) or "—")
        rows.append(f'<tr><td>{label}</td><td style="color:{color}">{state}</td><td>{refs}</td>'
                    f'<td>{html.escape(item["detail"])}</td></tr>')
    pending = coverage.get("reviewItems", [])
    matched = len(coverage.get("matchedDeliverables", []))
    notes = "".join(f'<li>{html.escape(str(note))}</li>' for note in coverage["artifactIssues"] + coverage["assumptions"])
    reviews = "".join(f'<li>{html.escape(str(note))}</li>' for note in pending)
    handoff = f'<p>已比对 {matched} 份交付文件 · 交接前待确认 {len(pending)} 项</p><ul>{reviews}</ul>' if matched or pending else ""
    if matched:
        handoff += wiring_panel(coverage)
    title = "规格与草案一致" if coverage["ok"] else "有功能或文件需要核对"
    return (f'<div class="card review"><h3>需求核对 · {title}</h3>'
            '<table><thead><tr><th>功能</th><th>结果</th><th>位号</th><th>引脚与依据</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>{handoff}<ul>{notes}</ul>'
            '<div class="sub">核对范围限于规格文件中的功能和已知连接规则。实际器件、装配和性能仍需验证。</div></div>')


def wiring_panel(coverage):
    """Show only evidence that belongs to this revision."""
    def esc(value):
        return html.escape(str(value))

    cards = []
    for connector in coverage.get("wiredConnectors", []):
        rows = "".join(f'<tr><td>{esc(pin["pin"])}</td><td>{esc(pin["net"])}</td></tr>'
                       for pin in connector["pins"])
        cards.append(f'<div><b>{esc(connector["designator"])} · {esc(connector["name"])}</b>'
                     '<table><thead><tr><th>脚号</th><th>网络</th></tr></thead>'
                     f'<tbody>{rows}</tbody></table></div>')
    addresses = [f'<tr><td>{esc(d["bus"])}</td><td>{esc(d["part"])}</td>'
                 f'<td>{esc(d["addr7Hex"])}</td><td>{"规格指定" if d["source"] == "spec" else "资料默认值"}</td></tr>'
                 for d in coverage.get("i2cDevices", [])]
    addresses.extend(f'<tr><td>{esc(d["bus"])}</td><td>{esc(d["part"])}</td>'
                     '<td style="color:#fcd34d">待确认</td><td>核对模块与地址配置</td></tr>'
                     for d in coverage.get("unverifiedDevices", []))
    lines = ['<details class="wiring"><summary>查看原理图接口脚序与 I²C 地址</summary>']
    if cards:
        lines.extend(['<p>以下仅列出已连接的引脚。接线前核对实物脚序、极性和插接方向。</p>',
                      '<div class="pin-grid">', *cards, '</div>'])
    if addresses:
        lines.extend(['<table><thead><tr><th>总线</th><th>器件</th><th>7 位地址</th><th>依据</th></tr></thead>',
                      '<tbody>', *addresses, '</tbody></table>'])
    lines.append('</details>')
    return "".join(lines) if cards or addresses else ""


def blueprints(root):
    for directory, subdirs, files in os.walk(root):
        subdirs[:] = [s for s in subdirs if s not in {".pio", ".git", "node_modules", "__pycache__", ".venv"}]
        for name in files:
            if name.lower().endswith(".svg"):
                path = Path(directory) / name
                if not path.is_symlink() and path.is_file() and path.stat().st_size < 1_500_000:
                    yield path


def build_portal(project_dir: Path) -> tuple[str, dict]:
    spec_p = _find_first(project_dir, ["design_spec.json"])
    spec = json.loads(spec_p.read_text(encoding="utf-8-sig")) if spec_p else {}

    proj = spec.get("project") or {}
    mech = spec.get("mechanical_and_stackup") or {}
    title = proj.get("friendly_name") or project_dir.name
    concept = proj.get("concept_summary") or ""
    board_w, board_h, layers = (html.escape(str(mech.get(key, "-"))) for key in ("width_mm", "height_mm", "copper_layers"))
    review = draft_status(project_dir)

    # 1. Discover SVGs
    svg_files = sorted(blueprints(project_dir))
    svg_cards = []
    for sp in svg_files:
        rel = sp.relative_to(project_dir).as_posix()
        image = base64.b64encode(sp.read_bytes()).decode("ascii")
        svg_cards.append(
            f'<div class="card"><h3>{html.escape(rel)}</h3><div class="svg-wrap">'
            f'<img loading="lazy" alt="{html.escape(rel)}" src="data:image/svg+xml;base64,{image}"></div></div>'
        )

    # 2. Power rails & pinmux tables
    rail_rows = []
    for r in ((spec.get("power_budget") or {}).get("rails") or []):
        rail_rows.append(
            f"<tr><td><b>{html.escape(str(r.get('net','')))}</b></td>"
            f"<td>{html.escape(str(r.get('voltage_v','-')))} V</td>"
            f"<td>{html.escape(str(r.get('typical_ma','-')))} / {html.escape(str(r.get('peak_ma','-')))} mA</td>"
            f"<td>{html.escape(str(r.get('regulator_type','')))}</td>"
            f"<td>{html.escape(str(r.get('regulator','')))}</td></tr>"
        )

    pin_rows = []
    for p in ((spec.get("pin_allocation") or {}).get("pins") or []):
        pin_rows.append(
            f"<tr><td><code>{html.escape(str(p.get('mcu_pin','')))}</code></td>"
            f"<td><b>{html.escape(str(p.get('net','')))}</b></td>"
            f"<td>{html.escape(str(p.get('bus','')))}</td>"
            f"<td>{html.escape(str(p.get('role','')))}</td>"
            f"<td>{html.escape(str(p.get('pull','')))}</td></tr>"
        )

    # 3. BOM Table
    bom_rel, bom_rows = _load_bom_table(project_dir)
    bom_headers = list(bom_rows[0].keys()) if bom_rows else []
    bom_th = "".join(f"<th>{html.escape(str(k))}</th>" for k in bom_headers)
    bom_tr = []
    for row in bom_rows:
        search_txt = " ".join(str(v) for v in row.values()).upper()
        tds = "".join(f"<td>{html.escape(str(row.get(k, '')))}</td>" for k in bom_headers)
        bom_tr.append(f'<tr class="bom-row" data-s="{html.escape(search_txt)}">{tds}</tr>')

    # 4. Firmware, 3D CAD & QC files
    fw_candidates = []
    for pat in ("board_pins.h", "board_pins.py", "bringup_smoke.py", "bringup_smoke.ino", "platformio.ini",
                "firmware/board_pins.h", "firmware/board_pins.py", "firmware/bringup_smoke.py", "firmware/bringup_smoke.ino", "firmware/platformio.ini",
                "firmware/src/main.cpp", "firmware/pins_map.json", "enclosure.scad", "pogo_jig.scad", "bench_test_log.csv"):
        fp = project_dir / pat
        if fp.exists() and fp.is_file():
            fw_candidates.append(fp)
    fw_blocks = []
    for fp in fw_candidates:
        rel = fp.relative_to(project_dir).as_posix()
        code = html.escape(fp.read_text(encoding="utf-8", errors="replace"))
        fw_blocks.append(
            f'<div class="card"><div class="card-head"><h3>{html.escape(rel)}</h3>'
            f'<button class="copy-btn" onclick="copyCode(this)">Copy</button></div>'
            f'<pre><code>{code}</code></pre></div>'
        )

    has_ibom = (project_dir / "ibom.html").exists()
    has_schexp = (project_dir / "sch_explorer.html").exists()
    has_calc = (project_dir / "hw_calculators.html").exists()
    has_rev = (project_dir / "design_review_checklist.html").exists()
    has_3d = (project_dir / "pcb_3d_preview.html").exists()
    has_schv = (project_dir / "sch_viewer.html").exists()
    ibom_btn = '<a class="nav-link" href="ibom.html" target="_blank">Open Interactive iBOM &#8599;</a>' if has_ibom else ""
    schexp_btn = '<a class="nav-link" href="sch_explorer.html" target="_blank">Open Schematic Explorer &#8599;</a>' if has_schexp else ""
    schv_btn = '<a class="nav-link" href="sch_viewer.html" target="_blank">Schematic Viewer &#8599;</a>' if has_schv else ""
    calc_btn = '<a class="nav-link" href="hw_calculators.html" target="_blank">EE Calculators &#8599;</a>' if has_calc else ""
    rev_btn = '<a class="nav-link" href="design_review_checklist.html" target="_blank">Design Review &#8599;</a>' if has_rev else ""
    pcb3d_btn = '<a class="nav-link" href="pcb_3d_preview.html" target="_blank">3D PCB Preview &#8599;</a>' if has_3d else ""

    # 5. Markdown reports & sibling artifact links
    md_files = sorted(p for p in project_dir.glob("*.md") if p.is_file())
    md_blocks = []
    for mp in md_files:
        txt = html.escape(mp.read_text(encoding="utf-8", errors="replace"))
        md_blocks.append(f'<div class="card"><h3>{html.escape(mp.name)}</h3><pre class="doc">{txt}</pre></div>')

    stats = {
        "project": title,
        "svgCount": len(svg_files),
        "bomRowCount": len(bom_rows),
        "firmwareFileCount": len(fw_candidates),
        "reportCount": len(md_files),
    }

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Hardware Portal — {html.escape(title)}</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;background:#0b1120;color:#e2e8f0;font-family:system-ui,-apple-system,sans-serif}}
header{{padding:18px 24px;background:#111827;border-bottom:1px solid #1f2937;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px}}
h1{{margin:0;font-size:20px;color:#f8fafc}}
.sub{{font-size:13px;color:#94a3b8;margin-top:4px}}
.kpis{{display:flex;gap:10px;flex-wrap:wrap}}
.kpi{{background:#1e293b;border:1px solid #334155;border-radius:8px;padding:8px 12px;font-size:12px}}
.kpi b{{color:#38bdf8;font-size:14px;display:block}}
nav{{display:flex;gap:6px;padding:10px 24px;background:#0f172a;border-bottom:1px solid #1e293b;flex-wrap:wrap}}
nav button{{background:#1e293b;color:#cbd5e1;border:1px solid #334155;border-radius:6px;padding:7px 14px;cursor:pointer;font-size:13px;font-weight:600}}
nav button.active{{background:#2563eb;border-color:#3b82f6;color:#fff}}
section.tab{{display:none;padding:20px 24px}}
section.tab.active{{display:block}}
.grid2{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(420px,100%),1fr));gap:16px}}
.card{{overflow:auto;min-width:0}}
.review{{font-size:14px;line-height:1.65;overflow-wrap:anywhere}}
.review summary{{cursor:pointer;color:#93c5fd}}
.wiring{{border-top:1px solid #334155;padding-top:12px}}
.pin-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr));gap:14px;margin:16px 0}}
.pin-grid b{{color:#5eead4}}
.review ul:empty{{display:none}}
@media print{{nav,.copy-btn{{display:none}}body,.card,header,.kpi,pre{{background:white!important;color:black!important}}}}
.card{{background:#111827;border:1px solid #1f2937;border-radius:10px;padding:16px;margin-bottom:16px}}
.card h3{{margin:0 0 10px;font-size:15px;color:#93c5fd}}
.card-head{{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}}
.card-head h3{{margin:0}}
.copy-btn{{background:#1e293b;color:#38bdf8;border:1px solid #334155;border-radius:6px;padding:4px 10px;cursor:pointer;font-size:12px;font-weight:600}}
.copy-btn:hover{{border-color:#38bdf8;background:#0f172a}}
.nav-link{{background:#065f46;color:#ecfdf5;border:1px solid #10b981;border-radius:6px;padding:7px 14px;text-decoration:none;font-size:13px;font-weight:600;margin-left:auto}}
.nav-link:hover{{background:#047857}}
.svg-wrap img{{width:100%;height:auto;max-height:520px;object-fit:contain;border-radius:6px;border:1px solid #334155}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{padding:7px 10px;border-bottom:1px solid #1e293b;text-align:left}}
th{{background:#0f172a;color:#94a3b8}}
pre{{background:#090d16;border:1px solid #1e293b;border-radius:6px;padding:12px;overflow:auto;max-height:420px;font-size:12px;line-height:1.45;color:#e2e8f0}}
pre.doc{{white-space:pre-wrap;font-family:ui-monospace,Consolas,monospace}}
input.search{{padding:7px 12px;width:min(300px,100%);border-radius:6px;border:1px solid #334155;background:#0f172a;color:#f8fafc;margin-bottom:12px}}
@media(max-width:540px){{header,nav,section.tab{{padding:13px}}.card{{padding:12px}}h1,.sub,.card h3{{overflow-wrap:anywhere}}.card-head{{gap:8px}}.nav-link{{margin-left:0}}}}
</style></head><body>
<header>
  <div>
    <h1>{html.escape(title)} — Hardware Engineering Portal</h1>
    <div class="sub">{html.escape(concept)}</div>
  </div>
  <div class="kpis">
    <div class="kpi"><b>{board_w} × {board_h} mm</b>{layers}-Layer PCB</div>
    <div class="kpi"><b>{len(bom_rows)}</b>BOM SKUs</div>
    <div class="kpi"><b>{len(svg_files)}</b>SVG Blueprints</div>
    <div class="kpi"><b>{len(fw_candidates)}</b>Firmware Files</div>
    <div class="kpi"><b>{len(md_files)}</b>Reports</div>
  </div>
</header>
<nav>
  <button class="active" onclick="showTab('overview',this)">Overview &amp; Pin-Mux</button>
  <button onclick="showTab('blueprints',this)">Visual Blueprints ({len(svg_files)})</button>
  <button onclick="showTab('bom',this)">BOM ({len(bom_rows)})</button>
  <button onclick="showTab('firmware',this)">Firmware &amp; 3D CAD ({len(fw_candidates)})</button>
  <button onclick="showTab('reports',this)">Engineering Reports ({len(md_files)})</button>
  {schexp_btn}
  {schv_btn}
  {ibom_btn}
  {calc_btn}
  {rev_btn}
  {pcb3d_btn}
  <button onclick="window.print()">Print / PDF</button>
</nav>
<section id="tab-overview" class="tab active">
  {review_panel(project_dir, review)}
  {requirements_panel(project_dir, review)}
  <div class="grid2">
    <div class="card"><h3>Power Tree &amp; Rails</h3>
      <table><thead><tr><th>Net</th><th>Voltage</th><th>Typ / Peak</th><th>Type</th><th>Regulator</th></tr></thead>
      <tbody>{''.join(rail_rows) or '<tr><td colspan="5">No design_spec.json rails found</td></tr>'}</tbody></table>
    </div>
    <div class="card"><h3>MCU Pin Allocation ({html.escape(str((spec.get('pin_allocation') or {}).get('mcu','')))})</h3>
      <table><thead><tr><th>Pin</th><th>Net</th><th>Bus</th><th>Role</th><th>Pull</th></tr></thead>
      <tbody>{''.join(pin_rows) or '<tr><td colspan="5">No pin allocation found</td></tr>'}</tbody></table>
    </div>
  </div>
</section>
<section id="tab-blueprints" class="tab">
  {''.join(svg_cards) or '<div class="card">No SVG blueprints found in project directory.</div>'}
</section>
<section id="tab-bom" class="tab">
  <div class="card">
    <h3>Bill of Materials ({html.escape(bom_rel or 'Not Found')})</h3>
    <input class="search" type="text" placeholder="Filter by designator, LCSC, value..." oninput="filterBom(this.value)"/>
    <table><thead><tr>{bom_th}</tr></thead><tbody>{''.join(bom_tr) or '<tr><td>No BOM CSV found</td></tr>'}</tbody></table>
  </div>
</section>
<section id="tab-firmware" class="tab">
  {''.join(fw_blocks) or '<div class="card">No firmware headers or smoke tests found.</div>'}
</section>
<section id="tab-reports" class="tab">
  <input class="search" type="search" placeholder="搜索报告名称、网络或位号" aria-label="搜索工程报告" oninput="filterReports(this.value)">
  {''.join(md_blocks) or '<div class="card">No Markdown reports found.</div>'}
</section>
<script>
function showTab(id, btn){{
  document.querySelectorAll('section.tab').forEach(function(s){{s.classList.remove('active');}});
  document.querySelectorAll('nav button').forEach(function(b){{b.classList.remove('active');}});
  var t=document.getElementById('tab-'+id); if(t) t.classList.add('active');
  if(btn) btn.classList.add('active');
}}
function filterReports(q){{
  const needle=q.trim().toLowerCase();
  document.querySelectorAll('#tab-reports .card').forEach(card=>{{card.hidden=!card.textContent.toLowerCase().includes(needle);}});
}}
function filterBom(q){{
  q=(q||'').trim().toUpperCase();
  document.querySelectorAll('.bom-row').forEach(function(r){{
    r.style.display=(!q || r.dataset.s.indexOf(q)>=0)?'':'none';
  }});
}}
async function copyCode(btn){{
  var pre = btn.closest('.card').querySelector('pre');
  if (!pre) return;
  try {{
    await navigator.clipboard.writeText(pre.innerText);
    btn.textContent = 'Copied!';
  }} catch (_) {{
    const selection=window.getSelection(), range=document.createRange();
    range.selectNodeContents(pre);selection.removeAllRanges();selection.addRange(range);
    btn.textContent = '请手动复制';
  }}
  setTimeout(function(){{ btn.textContent = 'Copy'; }}, 1800);
}}
</script>
</body></html>
"""
    return page, stats


def main() -> int:
    ap = argparse.ArgumentParser(description="Compile a single-file zero-CDN Interactive Hardware Engineering Portal")
    ap.add_argument("--project-dir", type=Path, required=True, help="Hardware project directory to index")
    ap.add_argument("--out", type=Path, required=True, help="Output hardware_portal.html path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    html_text, stats = build_portal(args.project_dir.resolve())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html_text, encoding="utf-8")

    if args.json:
        print(json.dumps({"ok": True, "outHtml": str(args.out), **stats}, ensure_ascii=False, indent=2))
    else:
        print(
            f"Hardware Portal built ({stats['project']}): {stats['svgCount']} SVGs, {stats['bomRowCount']} BOM SKUs, "
            f"{stats['firmwareFileCount']} firmware files, {stats['reportCount']} reports -> {args.out}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
