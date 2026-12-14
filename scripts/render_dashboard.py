#!/usr/bin/env python3
"""
render_dashboard.py - Generates a single-file, zero-CDN interactive HTML5 Engineering
& ECO Review Dashboard from `run_gate.py --json` output (+ optional PnP CSV & design_lock.json).

Features:
  - Executive KPI cards (Gate status, BOM cost, Power/Fuse headroom bar, Max LDO Tj, Board size/stackup)
  - Interactive SVG PCB Placement Map (board outline + Top/Bottom layer toggle + Locked part highlight + hover tooltips)
  - Audit scorecard with findings and skipped checks
  - ECO Netlist Diff & Before/After Key-Metric Delta tables (in ECO mode)
  - Interactive SMT Polarity & Orientation checklist (in-browser checkboxes)

Usage:
  python scripts/render_dashboard.py --gate-json gate_report.json --pnp Board_PnP.csv --lock design_lock.json --title "Prompt Badge V2" --out review_dashboard.html
"""
from __future__ import annotations

import argparse
import csv
import html
import io
import json
import math
import re
import sys
from pathlib import Path


def _read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def _col(row: dict, *keys: str) -> str:
    for k in keys:
        if k in row and row[k] is not None:
            return str(row[k]).strip()
    lmap = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
    for k in keys:
        v = lmap.get(k.lower())
        if v is not None:
            return str(v).strip()
    return ""


def _parse_mm(val: str) -> float | None:
    if not val:
        return None
    s = val.strip().lower()
    fac = 0.0254 if s.endswith("mil") else 1.0
    s = re.sub(r"(mil|mm)$", "", s).strip()
    try:
        return float(s) * fac
    except ValueError:
        return None


def load_pnp_points(pnp_path: Path | None, *, strict: bool = False, validate_positions: bool = False) -> list[dict]:
    """Layout checks require coordinates. Orientation comparisons also require side and angle."""
    if not pnp_path or not pnp_path.exists():
        if strict or validate_positions:
            raise ValueError(f"Missing placement file: {pnp_path}")
        return []
    text = _read_text_auto(pnp_path)
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in sample.partition("\n")[0] else csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect, strict=strict)
    if strict or validate_positions:
        headers = [h.strip().casefold() for h in reader.fieldnames or [] if h.strip()]
        if len(headers) != len(set(headers)):
            raise ValueError(f"{pnp_path}:1: duplicate placement column")
    pts = []
    seen = set()
    for row in reader:
        d = _col(row, "Designator", "Ref", "RefDes", "Reference", "位号")
        x = _parse_mm(_col(row, "Mid X", "Mid X(mm)", "Center-X(mm)", "PosX", "Pos X", "X", "中心点X"))
        y = _parse_mm(_col(row, "Mid Y", "Mid Y(mm)", "Center-Y(mm)", "PosY", "Pos Y", "Y", "中心点Y"))
        if strict or validate_positions:
            location = f"{pnp_path}:{reader.line_num}"
            if None in row:
                raise ValueError(f"{location}: unexpected extra CSV fields")
            if not d:
                raise ValueError(f"{location}: missing designator")
            if d.upper() in seen:
                raise ValueError(f"{location}: duplicate designator {d}")
            seen.add(d.upper())
            for axis, value in (("X", x), ("Y", y)):
                if value is None or not math.isfinite(value):
                    raise ValueError(f"{location}: {d} has missing or invalid {axis} coordinate")
        if not d or x is None or y is None:
            continue
        ly_raw = _col(row, "Layer", "Side", "层").upper()
        rot = _col(row, "Rotation", "Rot", "旋转角度")
        side = ly_raw.replace(" ", "")
        if side in ("T", "TOP", "TOPLAYER", "F.CU", "FRONT", "顶层"):
            layer = "Top"
        elif side in ("B", "BOT", "BOTTOM", "BOTTOMLAYER", "B.CU", "BACK", "底层"):
            layer = "Bottom"
        elif strict:
            raise ValueError(f"{location}: {d} has missing or invalid board side {ly_raw!r}")
        else:
            layer = "Bottom" if ly_raw.startswith("B") else "Top"
        if strict:
            angle = re.sub(r"(deg|°)$", "", rot, flags=re.IGNORECASE).strip()
            try:
                degrees = float(angle)
                if not math.isfinite(degrees):
                    raise ValueError
            except ValueError:
                raise ValueError(f"{location}: {d} has missing or invalid rotation {rot!r}") from None
            rot = str(degrees)
        else:
            rot = rot or "0"
        pts.append({"des": d, "x": x, "y": y, "layer": layer, "rot": rot})
    if (strict or validate_positions) and not pts:
        raise ValueError(f"{pnp_path}: no placement rows")
    return pts


def build_svg_board(pts: list[dict], gko_bbox: dict | None, locked_des: set[str], added_des: set[str]) -> str:
    if not pts and not gko_bbox:
        return '<div class="muted">No PnP / board geometry provided for SVG map.</div>'

    if gko_bbox:
        min_x, max_x = float(gko_bbox["minX_mm"]), float(gko_bbox["maxX_mm"])
        min_y, max_y = float(gko_bbox["minY_mm"]), float(gko_bbox["maxY_mm"])
    else:
        xs = [p["x"] for p in pts]
        ys = [p["y"] for p in pts]
        min_x, max_x = min(xs) - 2.0, max(xs) + 2.0
        min_y, max_y = min(ys) - 2.0, max(ys) + 2.0

    w = max(max_x - min_x, 1.0)
    h = max(max_y - min_y, 1.0)
    pad = max(w, h) * 0.06
    vb_x, vb_y, vb_w, vb_h = min_x - pad, -(max_y + pad), w + 2 * pad, h + 2 * pad

    elems = [
        f'<rect x="{min_x:.3f}" y="{-max_y:.3f}" width="{w:.3f}" height="{h:.3f}" rx="1.2" '
        f'fill="#0b1f17" stroke="#22c55e" stroke-width="{max(w,h)*0.005:.3f}" />'
    ]
    r_base = max(w, h) * 0.0085
    for p in pts:
        cx, cy = p["x"], -p["y"]
        des = p["des"]
        is_top = p["layer"] == "Top"
        is_locked = des.upper() in locked_des
        is_added = des.upper() in added_des
        cls = "layer-top" if is_top else "layer-bot"
        fill = "#4ade80" if is_added else ("#f97316" if is_top else "#38bdf8")
        stroke = "#facc15" if is_locked else "#0f172a"
        sw = r_base * (0.55 if is_locked else 0.18)
        r = r_base * (1.45 if des.upper().startswith(("U", "J")) else (1.15 if des.upper().startswith(("SW", "Y")) else 0.85))
        tip = html.escape(f"{des} | {p['layer']} | ({p['x']:.2f}, {p['y']:.2f}) mm | {p['rot']} deg" + (" | LOCKED" if is_locked else ""))
        elems.append(
            f'<circle class="part {cls}" cx="{cx:.3f}" cy="{cy:.3f}" r="{r:.3f}" '
            f'fill="{fill}" fill-opacity="0.88" stroke="{stroke}" stroke-width="{sw:.3f}">'
            f'<title>{tip}</title></circle>'
        )

    return (
        f'<svg id="pcb-svg" viewBox="{vb_x:.3f} {vb_y:.3f} {vb_w:.3f} {vb_h:.3f}" '
        f'xmlns="http://www.w3.org/2000/svg" role="img" aria-label="PCB Component Placement Map">'
        + "".join(elems)
        + "</svg>"
    )


def render_html(gate_report: dict, title: str, pnp_path: Path | None, lock_path: Path | None) -> str:
    ok = bool(gate_report.get("ok"))
    mode = str(gate_report.get("mode", "fab")).upper()
    gates = gate_report.get("gates") or {}

    lock_data = json.loads(lock_path.read_text(encoding="utf-8-sig")) if lock_path and lock_path.exists() else {}
    locked_des = {str(c.get("designator", "")).upper() for c in (lock_data.get("locked_components") or [])}

    net_g = gates.get("netlist_audit") or {}
    eco_diff = net_g.get("ecoDiff") or {}
    added_des = {str(d).upper() for d in (eco_diff.get("addedComponents") or [])}

    gerb_g = gates.get("gerber_dfm_audit") or {}
    gko_bbox = (gerb_g.get("gerber") or {}).get("gkoBbox")
    drl = (gerb_g.get("gerber") or {}).get("drill") or {}
    pnp_info = gerb_g.get("pnp") or {}

    jlc_g = gates.get("jlc_stock_check") or {}
    spec_g = gates.get("spec_budget_audit") or {}
    spec_sum = spec_g.get("summary") or {}

    pts = load_pnp_points(pnp_path)
    svg_map = build_svg_board(pts, gko_bbox, locked_des, added_des)

    bom_usd = jlc_g.get("singleBoardBomUsd")
    bom_str = f"${bom_usd:.2f}" if isinstance(bom_usd, (int, float)) else "N/A"
    ext_fee = jlc_g.get("estimatedExtendedFeeUsd")
    ext_str = "Unavailable" if jlc_g else "Offline"
    if isinstance(ext_fee, (int, float)):
        ext_str = f"Basic {jlc_g.get('basicPartTypes', 0)} / Ext {jlc_g.get('extendedPartTypes', 0)} (Fee ~${ext_fee:.0f})"

    peak_ma = spec_sum.get("totalInputPeak_ma")
    hold_ma = spec_sum.get("protectionHold_ma")
    headroom = spec_sum.get("fuseHeadroomPct")
    ldo_tj = spec_sum.get("maxLdoTj_c")
    dim_str = f"{gko_bbox['width_mm']} × {gko_bbox['height_mm']} mm" if gko_bbox else "N/A"
    layers = gerb_g.get("expectedLayers") or spec_sum.get("copperLayers") or "?"

    # Build gate scorecard rows
    gate_rows = []
    for gname, gdata in gates.items():
        g_ok = bool(gdata.get("ok"))
        fails = gdata.get("failures") or gdata.get("violations") or []
        warns = gdata.get("warnings") or []
        badge = '<span class="pill pass">PASS</span>' if g_ok else '<span class="pill fail">FAIL</span>'
        detail_items = "".join(f'<div class="err">[FAIL] {html.escape(str(f))}</div>' for f in fails)
        detail_items += "".join(f'<div class="warn">[WARN] {html.escape(str(w))}</div>' for w in warns)
        if not detail_items:
            detail_items = '<span class="muted">Clean (0 issues)</span>'
        gate_rows.append(f"<tr><td><code>{html.escape(gname)}</code></td><td>{badge}</td><td>{detail_items}</td></tr>")
    for name, reason in gate_report.get("gatesSkipped", {}).items():
        gate_rows.append(
            f'<tr class="muted"><td><code>{html.escape(name)}</code></td>'
            f'<td>SKIPPED</td><td>{html.escape(reason)}</td></tr>'
        )

    # Build optional ECO delta section
    eco_section = ""
    if "ecoMetricDelta" in spec_g or eco_diff or "ecoBomDelta" in jlc_g:
        delta_rows = []
        for r in (spec_g.get("ecoMetricDelta") or []):
            dv = r.get("delta")
            d_s = f"{dv:+.3g}" if isinstance(dv, (int, float)) else "-"
            delta_rows.append(
                f"<tr><td>{html.escape(str(r['metric']))}</td><td>{html.escape(str(r['before']))}</td>"
                f"<td>{html.escape(str(r['after']))}</td><td><code>{html.escape(d_s)}</code></td></tr>"
            )
        eco_section = f"""
        <section class="card">
          <h2>ECO Regression &amp; Impacted Metrics</h2>
          <div class="grid2">
            <div>
              <h3>Netlist Diff</h3>
              <ul class="kv">
                <li><b>Added Components:</b> <code>{html.escape(str(eco_diff.get('addedComponents', [])))}</code></li>
                <li><b>Removed Components:</b> <code>{html.escape(str(eco_diff.get('removedComponents', [])))}</code></li>
                <li><b>Added Nets:</b> <code>{html.escape(str(eco_diff.get('addedNets', [])))}</code></li>
                <li><b>Modified Nets:</b> <code>{html.escape(str(list((eco_diff.get('modifiedNets') or {}).keys())))}</code></li>
                <li><b>Locked Net Violations:</b> <code>{html.escape(str(eco_diff.get('lockedNetViolations', [])))}</code></li>
              </ul>
            </div>
            <div>
              <h3>Key Metric Delta</h3>
              <table>
                <thead><tr><th>Metric</th><th>Before</th><th>After</th><th>Delta</th></tr></thead>
                <tbody>{''.join(delta_rows) or '<tr><td colspan="4" class="muted">No spec delta provided</td></tr>'}</tbody>
              </table>
            </div>
          </div>
        </section>
        """

    # Build interactive polarity checklist from PnP points
    polar_prefixes = ("U", "D", "LED", "Q", "J", "SW", "Y", "IC")
    pgroups: dict[tuple[str, str, str], list[str]] = {}
    for p in pts:
        m = re.match(r"^[A-Za-z]+", p["des"])
        if m and m.group(0).upper() in polar_prefixes:
            pgroups.setdefault((m.group(0).upper(), p["layer"], p["rot"]), []).append(p["des"])
    polar_rows = []
    for (pref, ly, rot), dlist in sorted(pgroups.items()):
        sample = ", ".join(dlist[:6]) + (f" ... (+{len(dlist)-6})" if len(dlist) > 6 else "")
        polar_rows.append(
            f'<tr><td><input type="checkbox" /></td><td><code>{html.escape(pref)}*</code></td>'
            f'<td>{html.escape(ly)}</td><td>{html.escape(rot)}&deg;</td><td>{len(dlist)}</td><td>{html.escape(sample)}</td></tr>'
        )

    # Build automated remediation section if any failures/warnings triggered actions
    rem_items = gate_report.get("remediationActions") or []
    rem_section = ""
    if rem_items:
        rem_rows = "".join(
            f"<tr><td><span class=\"pill {'fail' if r.get('level')=='FAIL' else 'pass'}\">{html.escape(str(r.get('severity','')))}</span></td>"
            f"<td><code>{html.escape(str(r.get('gate','')))}</code></td>"
            f"<td>{html.escape(str(r.get('trigger','')))}</td>"
            f"<td>{html.escape(str(r.get('action','')))}</td></tr>"
            for r in rem_items
        )
        rem_section = f"""
        <section class="card">
          <h2>Automated Remediation &amp; Next Actions</h2>
          <table>
            <thead><tr><th>Severity</th><th>Gate</th><th>Finding</th><th>Recommended Fix</th></tr></thead>
            <tbody>{rem_rows}</tbody>
          </table>
        </section>
        """

    status_cls = "pass" if ok else "fail"
    status_txt = "PASS" if ok else "FAIL"
    sc = gate_report.get("readinessScore") or {}
    if sc.get("partial"):
        status_txt += " · PARTIAL COVERAGE"
    score_badge = (
        f'<span class="pill {status_cls}" style="margin-right:8px;">SCORE {sc.get("totalScore")}/{sc.get("maxScore")} ({html.escape(str(sc.get("grade","")))})</span>'
        if sc
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(title)} — EDA Verification Dashboard</title>
<style>
  :root {{ --bg:#0b1120; --card:#111827; --border:#1f2937; --fg:#e5e7eb; --muted:#9ca3af; --accent:#38bdf8; --pass:#22c55e; --fail:#ef4444; --warn:#f59e0b; }}
  body {{ margin:0; font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; background:var(--bg); color:var(--fg); line-height:1.45; }}
  .wrap {{ max-width:1180px; margin:0 auto; padding:24px; }}
  header {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; margin-bottom:20px; }}
  h1 {{ margin:0; font-size:1.45rem; }}
  h2 {{ margin:0 0 12px 0; font-size:1.05rem; color:var(--accent); }}
  h3 {{ margin:0 0 8px 0; font-size:0.92rem; color:var(--muted); }}
  .pill {{ display:inline-block; padding:3px 10px; border-radius:999px; font-weight:700; font-size:0.78rem; }}
  .pill.pass {{ background:rgba(34,197,94,.18); color:#4ade80; border:1px solid rgba(34,197,94,.4); }}
  .pill.fail {{ background:rgba(239,68,68,.18); color:#f87171; border:1px solid rgba(239,68,68,.4); }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:12px; margin-bottom:18px; }}
  .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px; }}
  .kpi .lbl {{ font-size:0.76rem; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }}
  .kpi .val {{ font-size:1.35rem; font-weight:700; margin-top:4px; }}
  .kpi .sub {{ font-size:0.78rem; color:var(--muted); margin-top:4px; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:18px; margin-bottom:18px; }}
  .grid2 {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:18px; }}
  table {{ width:100%; border-collapse:collapse; font-size:0.86rem; }}
  th, td {{ text-align:left; padding:8px 10px; border-bottom:1px solid var(--border); vertical-align:top; }}
  th {{ color:var(--muted); font-weight:600; }}
  code {{ background:#1e293b; padding:1px 5px; border-radius:4px; font-size:0.82rem; }}
  .err {{ color:#f87171; }} .warn {{ color:#fbbf24; }} .muted {{ color:var(--muted); }}
  .toolbar {{ display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin-bottom:10px; font-size:0.84rem; }}
  .toolbar label {{ display:inline-flex; align-items:center; gap:5px; cursor:pointer; background:#1e293b; padding:4px 10px; border-radius:6px; }}
  .dot {{ width:10px; height:10px; border-radius:50%; display:inline-block; }}
  #pcb-svg {{ width:100%; max-height:380px; background:#020617; border-radius:8px; border:1px solid var(--border); }}
  .kv {{ margin:0; padding-left:18px; font-size:0.86rem; }}
  .kv li {{ margin-bottom:5px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>{html.escape(title)}</h1>
      <div class="muted">eda-concept-to-fab Closed-Loop Verification Dashboard &middot; Mode: <code>{mode}</code></div>
    </div>
    <div>{score_badge}<span class="pill {status_cls}">OVERALL {status_txt}</span></div>
  </header>

  <div class="kpis">
    <div class="kpi">
      <div class="lbl">Board &amp; Stackup</div>
      <div class="val">{html.escape(dim_str)}</div>
      <div class="sub">{layers}L &middot; Min Drill {drl.get('minDrill_mm', 'N/A')} mm ({drl.get('drillHits', 0)} hits)</div>
    </div>
    <div class="kpi">
      <div class="lbl">Components &amp; Nets</div>
      <div class="val">{net_g.get('componentCount', pnp_info.get('pnpCount', 'N/A'))} parts</div>
      <div class="sub">{net_g.get('netCount', 'N/A')} nets &middot; {net_g.get('singlePinNetCount', 0)} dangling &middot; {pnp_info.get('byLayer', {})}</div>
    </div>
    <div class="kpi">
      <div class="lbl">Single-Board BOM</div>
      <div class="val">{html.escape(bom_str)}</div>
      <div class="sub">{html.escape(ext_str)}</div>
    </div>
    <div class="kpi">
      <div class="lbl">Power &amp; Thermal</div>
      <div class="val">{peak_ma if peak_ma is not None else 'N/A'} mA</div>
      <div class="sub">Fuse hold {hold_ma} mA (headroom {headroom}%) &middot; Max LDO Tj {ldo_tj}&deg;C</div>
    </div>
  </div>

  <section class="card">
    <h2>Interactive PCB Component Placement Map (Hover any part for coordinates)</h2>
    <div class="toolbar">
      <label><input type="checkbox" id="chk-top" checked /><span class="dot" style="background:#f97316"></span>Top Layer</label>
      <label><input type="checkbox" id="chk-bot" checked /><span class="dot" style="background:#38bdf8"></span>Bottom Layer</label>
      <span class="muted"><span class="dot" style="background:#facc15"></span> Gold ring = Locked in <code>design_lock.json</code> &middot; <span class="dot" style="background:#4ade80"></span> Green = ECO Added</span>
    </div>
    {svg_map}
  </section>

  <section class="card">
    <h2>Closed-Loop Verification Gate Scorecard</h2>
    <table>
      <thead><tr><th>Gate</th><th>Status</th><th>Findings</th></tr></thead>
      <tbody>{''.join(gate_rows)}</tbody>
    </table>
  </section>

  {eco_section}

  {rem_section}

  <section class="card">
    <h2>Interactive SMT Polarity &amp; Orientation Sign-Off Checklist</h2>
    <table>
      <thead><tr><th>OK</th><th>Group</th><th>Layer</th><th>Rotation</th><th>Qty</th><th>Designators</th></tr></thead>
      <tbody>{''.join(polar_rows) or '<tr><td colspan="6" class="muted">No polarized placements loaded</td></tr>'}</tbody>
    </table>
  </section>
</div>
<script>
  const toggle = (id, cls) => {{
    const cb = document.getElementById(id);
    if (!cb) return;
    cb.addEventListener('change', () => {{
      document.querySelectorAll('.' + cls).forEach(el => {{ el.style.display = cb.checked ? '' : 'none'; }});
    }});
  }};
  toggle('chk-top', 'layer-top');
  toggle('chk-bot', 'layer-bot');
</script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Render interactive HTML5 Engineering & ECO Review Dashboard")
    ap.add_argument("--gate-json", type=Path, required=True, help="JSON output from run_gate.py --json")
    ap.add_argument("--pnp", type=Path, default=None, help="Optional Pick-and-Place CSV for SVG board map")
    ap.add_argument("--lock", type=Path, default=None, help="Optional design_lock.json to highlight locked parts")
    ap.add_argument("--title", default="PCB Verification Report")
    ap.add_argument("--out", type=Path, required=True, help="Output HTML file path")
    args = ap.parse_args()

    gate_report = json.loads(args.gate_json.read_text(encoding="utf-8-sig"))
    doc = render_html(gate_report, args.title, args.pnp, args.lock)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(doc, encoding="utf-8")
    print(f"Dashboard written: {args.out} ({args.out.stat().st_size} B)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
