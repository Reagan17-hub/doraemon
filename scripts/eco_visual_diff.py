#!/usr/bin/env python3
"""
eco_visual_diff.py - Before-vs-After PCB ECO placement displacement analyzer &
single-file interactive HTML5 SVG overlay comparator.

Compares pre-ECO and post-ECO `pcb_snapshot.json` or `PickAndPlace.csv` files:
  - Classifies every component into Unchanged, Moved/Rotated, Added, or Removed
  - Computes exact displacement vectors `(dx_mm, dy_mm, dist_mm, d_rot, layer_changed)`
  - Cross-checks against `design_lock.json` to flag any unauthorized locked-part drift
  - Emits an interactive HTML5 SVG overlay map (`--out-html`) with displacement arrows
    and filter toggles for Unchanged / Moved / Added / Removed components

Usage:
  python scripts/eco_visual_diff.py --before-pnp V2_PnP.csv --after-pnp V21_PnP.csv --gerber V2_Gerber.zip --lock design_lock.json --out-html eco_visual_diff.html
  python scripts/eco_visual_diff.py --before-snapshot before_snap.json --after-snapshot after_snap.json --lock design_lock.json --json
"""
from __future__ import annotations

import argparse
import html
import json
import math
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gerber_dfm_audit import parse_gko_bbox_mm  # noqa: E402
from render_dashboard import load_pnp_points  # noqa: E402


def _load_parts(pnp_path: Path | None, snap_path: Path | None) -> tuple[dict[str, dict], dict | None]:
    parts: dict[str, dict] = {}
    bbox = None
    if snap_path and snap_path.exists():
        sd = json.loads(snap_path.read_text(encoding="utf-8-sig"))
        if not isinstance(sd, dict) or not isinstance(sd.get("components"), list):
            raise ValueError(f"{snap_path}: expected a snapshot with a components array")
        bo = sd.get("board_outline") or {}
        if bo.get("width_mm") and bo.get("height_mm"):
            min_x = float(bo.get("min_x_mm", 0.0))
            min_y = float(bo.get("min_y_mm", 0.0))
            bbox = {
                "minX_mm": min_x,
                "maxX_mm": min_x + float(bo["width_mm"]),
                "minY_mm": min_y,
                "maxY_mm": min_y + float(bo["height_mm"]),
                "width_mm": float(bo["width_mm"]),
                "height_mm": float(bo["height_mm"]),
            }
        seen = set()
        for index, c in enumerate(sd["components"]):
            location = f"{snap_path}: components[{index}]"
            if not isinstance(c, dict):
                raise ValueError(f"{location}: expected a component object")
            des = c.get("designator")
            if not isinstance(des, str) or not des.strip():
                raise ValueError(f"{location}: missing designator")
            des = des.strip()
            if des.upper() in seen:
                raise ValueError(f"{location}: duplicate designator {des}")
            seen.add(des.upper())
            side = str(c.get("layer")).strip().upper().replace(" ", "")
            if side in ("1", "T", "TOP", "TOPLAYER", "F.CU", "顶层"):
                layer = "Top"
            elif side in ("2", "B", "BOTTOM", "BOTTOMLAYER", "B.CU", "底层"):
                layer = "Bottom"
            else:
                raise ValueError(f"{location}: {des} has missing or invalid layer")
            part = {"des": des, "layer": layer}
            for field, key in (("x_mm", "x"), ("y_mm", "y"), ("rotation", "rot")):
                raw = c.get(field)
                try:
                    value = float(raw)
                    if isinstance(raw, bool) or not math.isfinite(value):
                        raise ValueError
                except (TypeError, ValueError, OverflowError):
                    raise ValueError(f"{location}: {des} has missing or invalid {field}") from None
                part[key] = value
            parts[des] = part
    elif pnp_path and pnp_path.exists():
        for p in load_pnp_points(pnp_path, strict=True):
            parts[p["des"]] = {
                "des": p["des"],
                "x": float(p["x"]),
                "y": float(p["y"]),
                "rot": float(p["rot"]),
                "layer": p["layer"],
            }
    return parts, bbox


def compute_eco_diff(
    before: dict[str, dict],
    after: dict[str, dict],
    locked_des: set[str],
    tol_mm: float = 0.05,
) -> dict:
    added: list[dict] = []
    removed: list[dict] = []
    moved: list[dict] = []
    unchanged: list[dict] = []
    locked_violations: list[str] = []

    for des in sorted(set(after) - set(before)):
        added.append(after[des])
    for des in sorted(set(before) - set(after)):
        removed.append(before[des])
        if des.upper() in locked_des:
            locked_violations.append(f"Locked component '{des}' was REMOVED")

    for des in sorted(set(before) & set(after)):
        b, a = before[des], after[des]
        dx = a["x"] - b["x"]
        dy = a["y"] - b["y"]
        dist = math.hypot(dx, dy)
        rdiff = abs((a["rot"] - b["rot"]) % 360.0)
        rdiff = min(rdiff, 360.0 - rdiff)
        layer_changed = b["layer"] != a["layer"]
        is_locked = des.upper() in locked_des

        # Allow only numerical noise at the boundary; keep sub-micron drift visible.
        if dist > tol_mm + 1e-12 or rdiff > 0.5 + 1e-12 or layer_changed:
            entry = {
                "des": des,
                "before": b,
                "after": a,
                "dx_mm": dx,
                "dy_mm": dy,
                "dist_mm": dist,
                "dRot_deg": rdiff,
                "layerChanged": layer_changed,
                "locked": is_locked,
            }
            moved.append(entry)
            if is_locked:
                locked_violations.append(
                    f"Locked component '{des}' drifted {dist}mm (dRot={rdiff}deg, layerChanged={layer_changed})"
                )
        else:
            unchanged.append({**a, "locked": is_locked})

    return {
        "ok": len(locked_violations) == 0,
        "beforeCount": len(before),
        "afterCount": len(after),
        "unchangedCount": len(unchanged),
        "movedCount": len(moved),
        "addedCount": len(added),
        "removedCount": len(removed),
        "lockedViolations": locked_violations,
        "unchanged": unchanged,
        "moved": moved,
        "added": added,
        "removed": removed,
    }


def compare_assembly_snapshot(snapshot: Path, pnp: Path, same_frame: bool = False) -> dict:
    """Compare populated references only. A PCB can contain unpopulated footprints."""
    before, _ = _load_parts(None, snapshot)
    after, _ = _load_parts(pnp, None)
    before = {k.upper(): v for k, v in before.items()}
    after = {k.upper(): v for k, v in after.items()}
    diff = compute_eco_diff(before, after, set())
    failures, warnings = [], []
    if not before:
        failures.append("No components in PCB snapshot")
    missing = sorted(after.keys() - before.keys())
    if missing:
        failures.append(f"Placement designators missing from PCB snapshot: {missing[:15]}")
    for entry in diff["moved"]:
        ref = entry["des"]
        if entry["layerChanged"]:
            failures.append(f"{ref}: snapshot side {entry['before']['layer']} differs from PnP {entry['after']['layer']}")
        if entry["dist_mm"] > 0.05 + 1e-12 or entry["dRot_deg"] > 0.5 + 1e-12:
            note = (f"{ref}: snapshot vs PnP distance {entry['dist_mm']:.4f} mm, "
                    f"rotation delta {entry['dRot_deg']:.3f} deg")
            if same_frame:
                failures.append(note)
            else:
                warnings.append(note + ". Confirm origin, package centre and angle convention")
    return {"ok": not failures, "compared": len(before.keys() & after.keys()), "sameFrame": same_frame,
            "snapshotOnly": sorted(before.keys() - after.keys()), "missingInSnapshot": missing,
            "differences": diff["moved"], "failures": failures, "warnings": warnings}


def render_diff_html(diff: dict, bbox: dict | None, title: str) -> str:
    all_pts = (
        diff["unchanged"]
        + diff["added"]
        + diff["removed"]
        + [m["after"] for m in diff["moved"]]
        + [m["before"] for m in diff["moved"]]
    )
    if not bbox and all_pts:
        xs = [p["x"] for p in all_pts]
        ys = [p["y"] for p in all_pts]
        bbox = {
            "minX_mm": min(xs) - 2.0,
            "maxX_mm": max(xs) + 2.0,
            "minY_mm": min(ys) - 2.0,
            "maxY_mm": max(ys) + 2.0,
            "width_mm": max(xs) - min(xs) + 4.0,
            "height_mm": max(ys) - min(ys) + 4.0,
        }
    bbox = bbox or {"minX_mm": 0, "maxX_mm": 100, "minY_mm": 0, "maxY_mm": 50, "width_mm": 100, "height_mm": 50}
    min_x, max_x = float(bbox["minX_mm"]), float(bbox["maxX_mm"])
    min_y, max_y = float(bbox["minY_mm"]), float(bbox["maxY_mm"])
    w, h = max(max_x - min_x, 1.0), max(max_y - min_y, 1.0)
    pad = max(w, h) * 0.06
    vb = f"{min_x - pad:.3f} {-(max_y + pad):.3f} {w + 2*pad:.3f} {h + 2*pad:.3f}"
    r_base = max(w, h) * 0.0085

    elems = [
        '<defs><marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">'
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#f59e0b"/></marker></defs>',
        f'<rect x="{min_x:.3f}" y="{-max_y:.3f}" width="{w:.3f}" height="{h:.3f}" rx="1.2" '
        f'fill="#0b1520" stroke="#334155" stroke-width="{max(w,h)*0.004:.3f}"/>',
    ]

    for p in diff["unchanged"]:
        stroke = "#facc15" if p["locked"] else "#475569"
        sw = r_base * (0.45 if p["locked"] else 0.15)
        tip = html.escape(f"{p['des']} | UNCHANGED | {p['layer']} ({p['x']:.2f}, {p['y']:.2f}) mm" + (" | LOCKED" if p["locked"] else ""))
        elems.append(
            f'<circle class="g-unchanged" cx="{p["x"]:.3f}" cy="{-p["y"]:.3f}" r="{r_base*0.75:.3f}" '
            f'fill="#64748b" fill-opacity="0.45" stroke="{stroke}" stroke-width="{sw:.3f}"><title>{tip}</title></circle>'
        )

    for m in diff["moved"]:
        b, a = m["before"], m["after"]
        col = "#ef4444" if m["locked"] else "#f59e0b"
        tip = html.escape(
            f"{m['des']} | MOVED {m['dist_mm']}mm (dx={m['dx_mm']}, dy={m['dy_mm']}, dRot={m['dRot_deg']}deg)"
            + (" | LOCK VIOLATION!" if m["locked"] else "")
        )
        elems.append(
            f'<g class="g-moved">'
            f'<circle cx="{b["x"]:.3f}" cy="{-b["y"]:.3f}" r="{r_base*0.7:.3f}" fill="none" stroke="{col}" stroke-dasharray="0.6,0.4" stroke-width="{r_base*0.3:.3f}"/>'
            f'<line x1="{b["x"]:.3f}" y1="{-b["y"]:.3f}" x2="{a["x"]:.3f}" y2="{-a["y"]:.3f}" stroke="{col}" stroke-width="{r_base*0.35:.3f}" marker-end="url(#arr)"/>'
            f'<circle cx="{a["x"]:.3f}" cy="{-a["y"]:.3f}" r="{r_base*1.1:.3f}" fill="{col}" stroke="#0f172a" stroke-width="{r_base*0.2:.3f}"><title>{tip}</title></circle>'
            f'</g>'
        )

    for p in diff["added"]:
        tip = html.escape(f"{p['des']} | ADDED | {p['layer']} ({p['x']:.2f}, {p['y']:.2f}) mm")
        elems.append(
            f'<circle class="g-added" cx="{p["x"]:.3f}" cy="{-p["y"]:.3f}" r="{r_base*1.2:.3f}" '
            f'fill="#22c55e" stroke="#dcfce7" stroke-width="{r_base*0.25:.3f}"><title>{tip}</title></circle>'
        )

    for p in diff["removed"]:
        d = r_base * 1.1
        tip = html.escape(f"{p['des']} | REMOVED | was {p['layer']} ({p['x']:.2f}, {p['y']:.2f}) mm")
        elems.append(
            f'<g class="g-removed">'
            f'<line x1="{p["x"]-d:.3f}" y1="{-p["y"]-d:.3f}" x2="{p["x"]+d:.3f}" y2="{-p["y"]+d:.3f}" stroke="#ef4444" stroke-width="{r_base*0.4:.3f}"/>'
            f'<line x1="{p["x"]-d:.3f}" y1="{-p["y"]+d:.3f}" x2="{p["x"]+d:.3f}" y2="{-p["y"]-d:.3f}" stroke="#ef4444" stroke-width="{r_base*0.4:.3f}"/>'
            f'<circle cx="{p["x"]:.3f}" cy="{-p["y"]:.3f}" r="{d*1.1:.3f}" fill="transparent"><title>{tip}</title></circle>'
            f'</g>'
        )

    rows = []
    for m in diff["moved"]:
        rows.append(
            f"<tr><td><code>{html.escape(m['des'])}</code></td><td><b>MOVED</b></td>"
            f"<td>({m['before']['x']:.2f}, {m['before']['y']:.2f}) &rarr; ({m['after']['x']:.2f}, {m['after']['y']:.2f})</td>"
            f"<td>{m['dist_mm']} mm / &Delta;rot {m['dRot_deg']}&deg;{' (LOCK VIOLATION)' if m['locked'] else ''}</td></tr>"
        )
    for p in diff["added"]:
        rows.append(f"<tr><td><code>{html.escape(p['des'])}</code></td><td style='color:#4ade80'><b>ADDED</b></td><td>({p['x']:.2f}, {p['y']:.2f})</td><td>{p['layer']}</td></tr>")
    for p in diff["removed"]:
        rows.append(f"<tr><td><code>{html.escape(p['des'])}</code></td><td style='color:#f87171'><b>REMOVED</b></td><td>was ({p['x']:.2f}, {p['y']:.2f})</td><td>{p['layer']}</td></tr>")

    st_cls = "pass" if diff["ok"] else "fail"
    st_txt = "PASS (0 Lock Drift)" if diff["ok"] else f"FAIL ({len(diff['lockedViolations'])} Lock Violation)"

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><title>{html.escape(title)} — ECO Visual Diff</title>
<style>
  body{{margin:0;font-family:system-ui,sans-serif;background:#0b1120;color:#e5e7eb}}
  .wrap{{max-width:1140px;margin:0 auto;padding:24px}}
  header{{display:flex;justify-content:space-between;align-items:center;margin-bottom:16px}}
  .pill{{padding:4px 12px;border-radius:999px;font-weight:700;font-size:.82rem}}
  .pass{{background:rgba(34,197,94,.2);color:#4ade80;border:1px solid #22c55e}}
  .fail{{background:rgba(239,68,68,.2);color:#f87171;border:1px solid #ef4444}}
  .kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin-bottom:16px}}
  .kpi{{background:#111827;border:1px solid #1f2937;border-radius:10px;padding:12px}}
  .kpi .v{{font-size:1.35rem;font-weight:700;margin-top:4px}}
  .card{{background:#111827;border:1px solid #1f2937;border-radius:12px;padding:16px;margin-bottom:16px}}
  .tb{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px;font-size:.84rem}}
  .tb label{{background:#1e293b;padding:4px 10px;border-radius:6px;cursor:pointer}}
  svg{{width:100%;max-height:420px;background:#020617;border-radius:8px;border:1px solid #1f2937}}
  table{{width:100%;border-collapse:collapse;font-size:.86rem}}
  th,td{{padding:7px 10px;border-bottom:1px solid #1f2937;text-align:left}}
  code{{background:#1e293b;padding:1px 5px;border-radius:4px}}
</style></head><body><div class="wrap">
<header><div><h1 style="margin:0;font-size:1.35rem">{html.escape(title)} — ECO Visual Diff</h1></div><span class="pill {st_cls}">{html.escape(st_txt)}</span></header>
<div class="kpis">
  <div class="kpi"><div>Unchanged</div><div class="v">{diff['unchangedCount']}</div></div>
  <div class="kpi"><div>Moved / Rotated</div><div class="v" style="color:#f59e0b">{diff['movedCount']}</div></div>
  <div class="kpi"><div>ECO Added</div><div class="v" style="color:#4ade80">+{diff['addedCount']}</div></div>
  <div class="kpi"><div>ECO Removed</div><div class="v" style="color:#f87171">-{diff['removedCount']}</div></div>
</div>
<section class="card">
  <div class="tb">
    <label><input type="checkbox" id="c-un" checked/> Unchanged (Grey / Gold=Locked)</label>
    <label><input type="checkbox" id="c-mv" checked/> Moved (Amber Arrow)</label>
    <label><input type="checkbox" id="c-ad" checked/> Added (Green)</label>
    <label><input type="checkbox" id="c-rm" checked/> Removed (Red X)</label>
  </div>
  <svg id="eco-diff-svg" viewBox="{vb}" xmlns="http://www.w3.org/2000/svg">{''.join(elems)}</svg>
</section>
<section class="card">
  <h2 style="margin:0 0 10px 0;font-size:1rem;color:#38bdf8">Placement Delta Table</h2>
  <table><thead><tr><th>Designator</th><th>Change</th><th>Coordinates (mm)</th><th>Details</th></tr></thead>
  <tbody>{''.join(rows) or '<tr><td colspan="4">Zero placement changes detected</td></tr>'}</tbody></table>
</section></div>
<script>
[['c-un','g-unchanged'],['c-mv','g-moved'],['c-ad','g-added'],['c-rm','g-removed']].forEach(([id,cls])=>{{
  document.getElementById(id).addEventListener('change',e=>document.querySelectorAll('.'+cls).forEach(el=>el.style.display=e.target.checked?'':'none'));
}});
</script></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Before-vs-After PCB ECO visual placement diff comparator")
    ap.add_argument("--before-pnp", type=Path, default=None)
    ap.add_argument("--after-pnp", type=Path, default=None)
    ap.add_argument("--before-snapshot", type=Path, default=None)
    ap.add_argument("--after-snapshot", type=Path, default=None)
    ap.add_argument("--gerber", type=Path, default=None, help="Optional Gerber ZIP for GKO outline")
    ap.add_argument("--lock", type=Path, default=None, help="Optional design_lock.json to highlight & guard locked parts")
    ap.add_argument("--tol-mm", type=float, default=0.05)
    ap.add_argument("--title", default="ECO Revision")
    ap.add_argument("--out-html", type=Path, default=None, help="Write interactive HTML5 SVG ECO diff map")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not math.isfinite(args.tol_mm) or args.tol_mm < 0:
        ap.error("--tol-mm must be finite and nonnegative")
    if args.lock and not args.lock.is_file():
        ap.error(f"Lock file not found: {args.lock}")

    try:
        before, bbox_b = _load_parts(args.before_pnp, args.before_snapshot)
        after, bbox_a = _load_parts(args.after_pnp, args.after_snapshot)
    except (ValueError, OSError) as error:
        ap.error(str(error))
    if not before or not after:
        ap.error("Provide both before (--before-pnp or --before-snapshot) and after (--after-pnp or --after-snapshot)")

    bbox = bbox_a or bbox_b
    if args.gerber and args.gerber.exists():
        with zipfile.ZipFile(args.gerber, "r") as zf:
            for name in zf.namelist():
                if name.upper().endswith(".GKO"):
                    bbox = parse_gko_bbox_mm(zf.read(name).decode("utf-8", errors="replace"))
                    break

    locked_des: set[str] = set()
    if args.lock and args.lock.exists():
        ld = json.loads(args.lock.read_text(encoding="utf-8-sig"))
        locked_des = {str(c.get("designator", "")).upper() for c in (ld.get("locked_components") or [])}

    diff = compute_eco_diff(before, after, locked_des, tol_mm=args.tol_mm)
    if args.out_html:
        args.out_html.parent.mkdir(parents=True, exist_ok=True)
        args.out_html.write_text(render_diff_html(diff, bbox, args.title), encoding="utf-8")

    if args.json:
        print(json.dumps(diff, ensure_ascii=False, indent=2))
    else:
        print(
            f"ECO Visual Diff ({args.title}): unchanged={diff['unchangedCount']}, moved={diff['movedCount']}, "
            f"+added={diff['addedCount']}, -removed={diff['removedCount']}"
        )
        for v in diff["lockedViolations"]:
            print(f"  [VIOLATION] {v}")
        if args.out_html:
            print(f"ECO Visual Diff HTML written: {args.out_html}")
        print(f"RESULT: {'PASS' if diff['ok'] else 'FAIL'}")

    return 0 if diff["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
