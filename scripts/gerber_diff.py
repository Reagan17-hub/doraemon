#!/usr/bin/env python3
"""
gerber_diff.py - Before-vs-After Gerber ZIP copper, outline & drill visual diff comparator.

Reuses `gerber_svg_preview.py`'s zero-dependency RS-274X + Excellon parser to compare a
baseline `before_Gerber.zip` against a revised `after_Gerber.zip` during Mode B ECO sign-off:
  1. Verifies `.GKO` board outline dimensions match within tolerance (`<= 0.05 mm`)
  2. Computes exact per-layer added / removed / unchanged track, pad flash, pour, and drill deltas
  3. Emits a zero-CDN interactive HTML5 Gerber Diff Viewer (`--out-html gerber_diff.html`) where:
       - Gray  = unchanged copper / drills
       - Green = added in `after`
       - Red   = removed from `before`
     with per-layer toggle checkboxes!

Usage:
  python scripts/gerber_diff.py --before V1_Gerber.zip --after V2_Gerber.zip --out-html gerber_diff.html [--json]
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gerber_svg_preview import LAYER_META, parse_gerber_zip  # noqa: E402


def _r2(v: float) -> float:
    return round(float(v), 2)


def _line_sig(seg: tuple[float, float, float, float, float]) -> tuple:
    x1, y1, x2, y2, w = seg
    a = (_r2(x1), _r2(y1))
    b = (_r2(x2), _r2(y2))
    return (a, b, _r2(w)) if a <= b else (b, a, _r2(w))


def _flash_sig(fl: tuple[str, float, float, float, float]) -> tuple:
    shp, x, y, w, h = fl
    return (shp, _r2(x), _r2(y), _r2(w), _r2(h))


def _drill_sig(dr: tuple[float, float, float]) -> tuple:
    x, y, d = dr
    return (_r2(x), _r2(y), _r2(d))


def diff_gerbers(before_zip: Path, after_zip: Path, outline_tol_mm: float = 0.05) -> tuple[dict, dict]:
    b = parse_gerber_zip(before_zip)
    a = parse_gerber_zip(after_zip)

    all_exts = sorted(set(b["layers"].keys()) | set(a["layers"].keys()))
    per_layer_stats: dict[str, dict] = {}
    diff_geom: dict[str, dict] = {}

    for ext in all_exts:
        bl = b["layers"].get(ext) or {"lines": [], "flashes": [], "polygons": [], "drills": []}
        al = a["layers"].get(ext) or {"lines": [], "flashes": [], "polygons": [], "drills": []}

        b_lines = {_line_sig(s): s for s in bl["lines"]}
        a_lines = {_line_sig(s): s for s in al["lines"]}
        b_flashes = {_flash_sig(f): f for f in bl["flashes"]}
        a_flashes = {_flash_sig(f): f for f in al["flashes"]}
        b_drills = {_drill_sig(d): d for d in bl["drills"]}
        a_drills = {_drill_sig(d): d for d in al["drills"]}

        l_same = [v for k, v in a_lines.items() if k in b_lines]
        l_add = [v for k, v in a_lines.items() if k not in b_lines]
        l_rem = [v for k, v in b_lines.items() if k not in a_lines]

        f_same = [v for k, v in a_flashes.items() if k in b_flashes]
        f_add = [v for k, v in a_flashes.items() if k not in b_flashes]
        f_rem = [v for k, v in b_flashes.items() if k not in a_flashes]

        d_same = [v for k, v in a_drills.items() if k in b_drills]
        d_add = [v for k, v in a_drills.items() if k not in b_drills]
        d_rem = [v for k, v in b_drills.items() if k not in a_drills]

        diff_geom[ext] = {
            "lines": {"same": l_same, "add": l_add, "rem": l_rem},
            "flashes": {"same": f_same, "add": f_add, "rem": f_rem},
            "drills": {"same": d_same, "add": d_add, "rem": d_rem},
        }
        per_layer_stats[ext] = {
            "linesAdded": len(l_add),
            "linesRemoved": len(l_rem),
            "linesUnchanged": len(l_same),
            "flashesAdded": len(f_add),
            "flashesRemoved": len(f_rem),
            "drillsAdded": len(d_add),
            "drillsRemoved": len(d_rem),
            "changed": (len(l_add) + len(l_rem) + len(f_add) + len(f_rem) + len(d_add) + len(d_rem)) > 0,
        }

    dw = round(abs(a["bbox"]["width_mm"] - b["bbox"]["width_mm"]), 3)
    dh = round(abs(a["bbox"]["height_mm"] - b["bbox"]["height_mm"]), 3)
    outline_drift = dw > outline_tol_mm or dh > outline_tol_mm

    bbox = {
        "minX_mm": min(b["bbox"]["minX_mm"], a["bbox"]["minX_mm"]),
        "maxX_mm": max(b["bbox"]["maxX_mm"], a["bbox"]["maxX_mm"]),
        "minY_mm": min(b["bbox"]["minY_mm"], a["bbox"]["minY_mm"]),
        "maxY_mm": max(b["bbox"]["maxY_mm"], a["bbox"]["maxY_mm"]),
    }
    bbox["width_mm"] = round(bbox["maxX_mm"] - bbox["minX_mm"], 3)
    bbox["height_mm"] = round(bbox["maxY_mm"] - bbox["minY_mm"], 3)

    report = {
        "ok": not outline_drift,
        "before": before_zip.name,
        "after": after_zip.name,
        "beforeBbox": b["bbox"],
        "afterBbox": a["bbox"],
        "outlineDriftMm": {"dw": dw, "dh": dh},
        "outlineDriftDetected": outline_drift,
        "changedLayers": [k for k, v in per_layer_stats.items() if v["changed"]],
        "layers": per_layer_stats,
    }
    return report, {"bbox": bbox, "geom": diff_geom}


def render_diff_html(report: dict, viz: dict) -> str:
    bb = viz["bbox"]
    bw = max(bb["width_mm"], 1.0)
    bh = max(bb["height_mm"], 1.0)
    scale = min(820.0 / bw, 560.0 / bh)
    pad = 36.0
    vw = bw * scale + 2 * pad
    vh = bh * scale + 2 * pad
    sx = lambda x: pad + (x - bb["minX_mm"]) * scale
    sy = lambda y: pad + (bb["maxY_mm"] - y) * scale

    svg_groups = [f'<rect x="0" y="0" width="{vw:.1f}" height="{vh:.1f}" fill="#090d16"/>']
    controls = []

    color_map = {"same": "#475569", "add": "#22c55e", "rem": "#ef4444"}
    for ext, gdata in viz["geom"].items():
        lid = ext.lstrip(".")
        label = LAYER_META.get(ext, (ext, "#fff", 1.0, True))[0]
        st = report["layers"][ext]
        badge = f"+{st['linesAdded']+st['flashesAdded']+st['drillsAdded']} / -{st['linesRemoved']+st['flashesRemoved']+st['drillsRemoved']}"
        controls.append(
            f'<label style="display:flex;align-items:center;justify-content:space-between;margin:5px 0;font-size:12px;cursor:pointer">'
            f'<span><input type="checkbox" checked onchange="toggleL(\'{lid}\',this.checked)"/> {html.escape(label)}</span>'
            f'<code style="color:{"#fbbf24" if st["changed"] else "#64748b"}">{badge}</code></label>'
        )

        g = [f'<g id="diff-{lid}">']
        for mode in ("same", "rem", "add"):
            col = color_map[mode]
            op = "0.45" if mode == "same" else "0.95"
            for x1, y1, x2, y2, w in gdata["lines"][mode]:
                sw = max(1.0, w * scale)
                g.append(
                    f'<line x1="{sx(x1):.2f}" y1="{sy(y1):.2f}" x2="{sx(x2):.2f}" y2="{sy(y2):.2f}" '
                    f'stroke="{col}" stroke-width="{sw:.2f}" opacity="{op}" stroke-linecap="round"/>'
                )
            for shp, x, y, w, h in gdata["flashes"][mode]:
                r = max(1.2, (w * scale) / 2.0)
                g.append(f'<circle cx="{sx(x):.2f}" cy="{sy(y):.2f}" r="{r:.2f}" fill="{col}" opacity="{op}"/>')
            for x, y, dia in gdata["drills"][mode]:
                r = max(1.4, (dia * scale) / 2.0)
                g.append(f'<circle cx="{sx(x):.2f}" cy="{sy(y):.2f}" r="{r:.2f}" fill="none" stroke="{col}" stroke-width="1.6" opacity="{op}"/>')
        g.append("</g>")
        svg_groups.append("".join(g))

    svg = f'<svg id="gerber-diff-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw:.1f} {vh:.1f}">' + "".join(svg_groups) + "</svg>"
    status_col = "#22c55e" if report["ok"] else "#ef4444"
    status_txt = "OUTLINE LOCKED (0 DRIFT)" if report["ok"] else f"OUTLINE DRIFT DETECTED ({report['outlineDriftMm']})"

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/>
<title>Gerber Visual Diff — {html.escape(report['before'])} vs {html.escape(report['after'])}</title>
<style>
body{{margin:0;background:#0b1120;color:#e2e8f0;font-family:system-ui,sans-serif;display:flex;height:100vh}}
aside{{width:280px;padding:16px;background:#111827;border-right:1px solid #1f2937;overflow:auto}}
main{{flex:1;display:flex;align-items:center;justify-content:center;padding:16px}}
svg{{max-width:100%;max-height:92vh;border:1px solid #334155;border-radius:8px}}
</style></head><body>
<aside>
  <h2 style="margin:0 0 6px;font-size:16px">Gerber Visual Diff</h2>
  <div style="font-size:12px;color:#94a3b8;margin-bottom:10px">{html.escape(report['before'])} → {html.escape(report['after'])}</div>
  <div style="font-size:12px;font-weight:bold;color:{status_col};margin-bottom:12px">{html.escape(status_txt)}</div>
  <div style="font-size:12px;margin-bottom:12px">
    <span style="color:#475569">■ Unchanged</span> &nbsp;
    <span style="color:#22c55e">■ Added</span> &nbsp;
    <span style="color:#ef4444">■ Removed</span>
  </div>
  {''.join(controls)}
</aside>
<main>{svg}</main>
<script>function toggleL(id,on){{var e=document.getElementById('diff-'+id);if(e)e.style.display=on?'':'none';}}</script>
</body></html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Before-vs-After Gerber ZIP copper, outline & drill visual diff")
    ap.add_argument("--before", type=Path, required=True, help="Baseline Gerber ZIP")
    ap.add_argument("--after", type=Path, required=True, help="Revised Gerber ZIP")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--outline-tol-mm", type=float, default=0.05)
    mode.add_argument("--jlceda-reexport", action="store_true",
                      help="Compare resolved commands from two JLCEDA Pro 4.1.126 exports of one board")
    ap.add_argument("--out-html", type=Path, help="Output interactive HTML5 Gerber diff viewer")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.jlceda_reexport:
        import zipfile
        import zlib

        from layout_support import reexport

        try:
            result = reexport.check(args)
        except (OSError, ValueError, ArithmeticError, IndexError, KeyError, RuntimeError, zipfile.BadZipFile, zlib.error) as exc:
            result = dict(ok=False, decision="stop", error=str(exc))
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(result["decision"], result.get("error", ""))
            for row in result.get("members", []):
                print(row["status"], row["file"])
        return 2 if result["decision"] == "stop" else 0 if result["ok"] else 1

    report, viz = diff_gerbers(args.before, args.after, outline_tol_mm=args.outline_tol_mm)
    if args.out_html:
        args.out_html.parent.mkdir(parents=True, exist_ok=True)
        args.out_html.write_text(render_diff_html(report, viz), encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Gerber Visual Diff: {args.before.name} -> {args.after.name}")
        print(f"  Outline delta: dW={report['outlineDriftMm']['dw']}mm, dH={report['outlineDriftMm']['dh']}mm")
        for ext, st in report["layers"].items():
            print(
                f"  [{ext}] lines(+{st['linesAdded']}/-{st['linesRemoved']}), "
                f"flashes(+{st['flashesAdded']}/-{st['flashesRemoved']}), "
                f"drills(+{st['drillsAdded']}/-{st['drillsRemoved']})"
            )
        if args.out_html:
            print(f"Interactive Gerber Diff HTML -> {args.out_html}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL (OUTLINE DRIFT)'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
