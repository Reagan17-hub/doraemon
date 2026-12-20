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
from string import Template
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jlc_stock_check import read_text_auto  # noqa: E402
from draft_inventory import manual_notice, review_message, revision
from draft_support.mechanics import current_brief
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
    messages = [f"<li>{html.escape(review_message(m))}</li>" for m in review["issues"] + review["warnings"]]
    changes = []
    repair_notes = ""
    receipt = root / "rebuild.json"
    if receipt.is_file() and state != "unverified":
        try:
            data = json.loads(receipt.read_text(encoding="utf-8-sig"))
            repair = data.get("repair", {})
            restored = repair.get("restored", [])
            for item in restored or data.get("connections", []):
                changes.append(f"{item['sheet']} · {item['endpoint']} → {item['net']}")
            for move in data.get("moves", []):
                changes.append(f"{move['des']} · 移动 {move['dist_mm']:.2f} mm · {move['after']['layer']}")
            messages.extend(f"<li>布局提示 · {html.escape(str(w))}</li>" for w in data.get("layoutWarnings", []))
            if repair:
                counts = [f"已修复 {len(repair['files'])} 份文件"]
                if repair.get("pages"):
                    counts.append(f"找回 {len(repair['pages'])} 张图页")
                if restored:
                    counts.append(f"还原 {len(restored)} 个端点")
                names = "".join(f"<li>{html.escape(name)}</li>" for name in repair["files"])
                repair_notes = (f'<details><summary>{" · ".join(counts)}</summary><ul>{names}</ul></details>')
            if data.get("pendingManualFiles"):
                warning = html.escape(manual_notice(data["pendingManualFiles"]))
                repair_notes = f'<p class="manual-alert"><strong>交接待确认</strong>　{warning}</p>' + repair_notes
        except (KeyError, TypeError, ValueError, OSError, AttributeError):
            changes = ["无法读取重建记录，请核对 rebuild.json。"]
    details = ""
    if changes:
        rows = "".join(f"<li>{html.escape(line)}</li>" for line in changes)
        expanded = " open" if repair_notes and len(changes) <= 8 else ""
        details = f"<details{expanded}><summary>查看本次重建的 {len(changes)} 处变更</summary><ul>{rows}</ul></details>"
    if state == "unverified":
        messages.append("<li>重新生成草案并复验，确认报告与当前原理图、网表、布局和物料清单一致。</li>")
    elif state == "blocked":
        messages.append("<li>打开 CONNECTIVITY_REVIEW.md，核对失败网络和引脚，再在副本里试修。</li>")
    if state in ("passed", "review") and review.get("coverage"):
        details += ('<details><summary>交接给同事或换电脑</summary>'
                    '<p>在技能目录执行下面的命令，把 draft 换成本版草案目录。默认仅检查设计。</p>'
                    '<code>python scripts/eda_skill.py handoff --draft "draft" --out-dir send --json</code>'
                    '<p>可用 --review 和 --records 附同版记录。核对分享范围后传递 handoff.json，'
                    '另行提供摘要。收件时使用 handoff --verify，具体见 send/index.html。</p></details>')
    return (f'<div class="card review" style="border-left:4px solid {color}">'
            f'<h3 style="color:{color}">{title}</h3>'
            f'<div>检查 {review["checks"]} 项　阻断 {len(review["blocking"])} 项　警告 {len(review["warnings"])} 条</div>'
            f'<ul>{"".join(messages)}</ul>{repair_notes}{details}'
            '<div class="sub">离线设计草案 · 投板前仍需复核实际工程的 DRC、飞线和生产文件。</div></div>')


def requirements_panel(root, review=None, *, link_refs=False):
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
        if link_refs and item["designators"]:
            refs = " ".join(f'<button type="button" class="ref" data-ref="{html.escape(ref)}" '
                            f'title="在 BOM 中定位 {html.escape(ref)}">{html.escape(ref)}</button>'
                            for ref in item["designators"])
        rows.append(f'<tr><td>{label}</td><td style="color:{color}">{state}</td><td>{refs}</td>'
                    f'<td>{html.escape(item["detail"])}</td></tr>')
    pending = coverage.get("reviewItems", [])
    matched = len(coverage.get("matchedDeliverables", []))
    notes = "".join(f'<li>{html.escape(str(note))}</li>' for note in coverage["artifactIssues"] + coverage["assumptions"])
    reviews = "".join(f'<li>{html.escape(review_message(str(note)))}</li>' for note in pending)
    handoff = f'<p>已比对 {matched} 份交付文件 · 交接前待确认的设计事项 {len(pending)} 项</p><ul>{reviews}</ul>' if matched or pending else ""
    if matched:
        handoff += wiring_panel(coverage)
    title = "规格与草案一致" if coverage["ok"] else "有功能或文件需要核对"
    return (f'<div class="card review"><h3>需求核对 · {title}</h3>'
            '<table class="requirements"><thead><tr><th>功能</th><th>结果</th><th>位号</th><th>引脚与依据</th></tr></thead>'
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


def build_portal(project_dir: Path, *, review=None) -> tuple[str, dict]:
    spec_p = _find_first(project_dir, ["design_spec.json"])
    spec = json.loads(spec_p.read_text(encoding="utf-8-sig")) if spec_p else {}

    proj = spec.get("project") or {}
    mech = spec.get("mechanical_and_stackup") or {}
    title = proj.get("friendly_name") or project_dir.name
    concept = html.escape(proj.get("concept_summary") or "")
    if brief := current_brief(spec):
        original = (f'<details class="original"><summary>查看最初需求，机械尺寸以本版为准</summary>'
                    f'<p class="sub">{concept}</p></details>') if concept else ""
        concept = f'<p class="sub">{html.escape(brief)}</p>' + original
    else:
        concept = f'<p class="sub">{concept}</p>'
    board_w, board_h, layers = (html.escape(str(mech.get(key, "-"))) for key in ("width_mm", "height_mm", "copper_layers"))
    if review is None:
        review = draft_status(project_dir)

    # 1. Discover SVGs
    svg_files = sorted(blueprints(project_dir))
    svg_cards = []
    for sp in svg_files:
        rel = sp.relative_to(project_dir).as_posix()
        image = base64.b64encode(sp.read_bytes()).decode("ascii")
        svg_cards.append(
            f'<div class="card"><h3>{html.escape(rel)}</h3><div class="svg-wrap">'
            f'<img loading="lazy" decoding="async" alt="{html.escape(rel)}" src="data:image/svg+xml;base64,{image}"></div></div>'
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
    bom_th = "".join(f'<th scope="col">{html.escape(str(k))}</th>' for k in bom_headers)
    # Serialize once. Only the current page becomes DOM nodes. Escape HTML delimiters even in inert JSON.
    ref_index = next((i for i, name in enumerate(bom_headers)
                      if str(name).strip().casefold() in ("designator", "designators", "reference", "refdes", "位号")), -1)
    data = {"refIndex": ref_index, "rows": [[str(row.get(k) or "") for k in bom_headers] for row in bom_rows]}
    bom_json = (json.dumps(data, ensure_ascii=False, separators=(",", ":"))
                .replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026"))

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
            f'<button class="copy-btn">复制</button></div>'
            f'<pre><code>{code}</code></pre></div>'
        )

    def link(name, label, title, css="nav-link"):
        if not (project_dir / name).is_file():
            return ""
        return (f'<a class="{css}" href="{name}" title="{title}" target="_blank" rel="noopener">'
                f'{label} <span aria-hidden="true">↗</span></a>')

    tools = "".join(link(*entry) for entry in (
        ("bench_workbench.html", "实测工作台", "Bench measurements and retests"),
        ("mechanical_fit.html", "机械工作台", "尺寸、安装孔、板边接口与原尺寸打印"),
        ("sch_explorer.html", "网络检索", "Open Schematic Explorer"),
        ("sch_viewer.html", "原理图", "Schematic Viewer"),
        ("ibom.html", "交互 BOM", "Open Interactive iBOM"),
        ("hw_calculators.html", "工程计算", "EE Calculators"),
        ("pcb_3d_preview.html", "3D 预览", "3D PCB Preview"),
    ))
    review_button = link("design_review_checklist.html", "设计评审", "Design Review", "primary")

    # 5. Markdown reports & sibling artifact links
    md_files = sorted(p for p in project_dir.glob("*.md") if p.is_file())
    first = ["PIPELINE_SUMMARY.md", "REQUIREMENTS_REVIEW.md", "CONNECTIVITY_REVIEW.md", "HW_RELEASE_NOTES.md"]
    md_files.sort(key=lambda p: first.index(p.name) if p.name in first else len(first))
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

    template = Path(__file__).resolve().parents[1] / "resources" / "project_portal.template.html"
    page = Template(template.read_text(encoding="utf-8")).substitute(
        title=html.escape(title), concept=concept, revision=html.escape(revision(spec) or "未指定"),
        width=board_w, height=board_h, layers=layers, tools=tools, review_button=review_button,
        review=review_panel(project_dir, review), requirements=requirements_panel(project_dir, review, link_refs=ref_index >= 0),
        mcu=html.escape(str((spec.get("pin_allocation") or {}).get("mcu", ""))),
        rails="".join(rail_rows) or '<tr><td colspan="5">没有电源预算数据</td></tr>',
        pins="".join(pin_rows) or '<tr><td colspan="5">没有引脚分配数据</td></tr>',
        bom_name=html.escape(bom_rel or "未找到 BOM"), bom_th=bom_th, bom_json=bom_json, bom_count=len(bom_rows),
        svgs="".join(svg_cards) or '<div class="card">没有可预览的 SVG 图纸</div>', svg_count=len(svg_files),
        firmware="".join(fw_blocks) or '<div class="card">没有固件或测试文件</div>', firmware_count=len(fw_candidates),
        reports="".join(md_blocks), report_count=len(md_files),
    )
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
