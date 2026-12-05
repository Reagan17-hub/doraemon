#!/usr/bin/env python3
"""
pcb_freezone_finder.py - 2D occupancy-grid free-zone placement finder for Mode B ECO
and Phase 4 incremental placement.

Given an existing `pcb_snapshot.json` (or `PickAndPlace.csv` + `Gerber.zip`), maps every
existing component's conservative courtyard onto Top/Bottom layers and finds guaranteed
collision-free `(x_mm, y_mm)` placement slots for new ECO parts — optionally sorted by
proximity to a target anchor component (`--near U1`) so new peripherals land right next
to their driving MCU/rail without disturbing locked components.

Usage:
  python scripts/pcb_freezone_finder.py --pnp Board_PnP.csv --gerber Board_Gerber.zip --layer Bottom --need-w 6 --need-h 6 --count 4 --near U1
  python scripts/pcb_freezone_finder.py --snapshot pcb_snapshot.json --layer Bottom --need-w 5 --need-h 5 --count 3 --json
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gerber_dfm_audit import parse_gko_bbox_mm  # noqa: E402
from render_dashboard import load_pnp_points  # noqa: E402


def _prefix(des: str) -> str:
    m = re.match(r"^[A-Za-z]+", des)
    return m.group(0).upper() if m else ""


def _estimate_courtyard_mm(des: str) -> tuple[float, float]:
    """Conservative half-extents (w_mm, h_mm) by reference prefix when exact footprint bbox is absent."""
    p = _prefix(des)
    if p == "U":
        return (12.0, 12.0)
    if p == "J":
        return (11.0, 10.0)
    if p == "SW":
        return (6.8, 6.8)
    if p == "Y":
        return (4.5, 4.0)
    if p in ("F", "L"):
        return (3.6, 2.8)
    return (2.4, 2.0)


def _load_geometry(
    snapshot: Path | None,
    pnp: Path | None,
    gerber: Path | None,
) -> tuple[dict, list[dict]]:
    bbox = None
    pts: list[dict] = []

    if snapshot and snapshot.exists():
        sd = json.loads(snapshot.read_text(encoding="utf-8-sig"))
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
        for c in (sd.get("components") or []):
            ly = c.get("layer")
            layer = "Top" if str(ly).upper() in ("1", "T", "TOP", "TOPLAYER") else "Bottom"
            pts.append({
                "des": str(c.get("designator") or ""),
                "x": float(c.get("x_mm", 0.0)),
                "y": float(c.get("y_mm", 0.0)),
                "layer": layer,
            })

    if pnp and pnp.exists():
        pts = load_pnp_points(pnp)

    if gerber and gerber.exists():
        with zipfile.ZipFile(gerber, "r") as zf:
            for name in zf.namelist():
                if name.upper().endswith(".GKO"):
                    bbox = parse_gko_bbox_mm(zf.read(name).decode("utf-8", errors="replace"))
                    break

    if not bbox:
        if not pts:
            raise ValueError("Provide --gerber or --snapshot with board_outline")
        xs = [p["x"] for p in pts]
        ys = [p["y"] for p in pts]
        bbox = {
            "minX_mm": min(xs) - 2.0,
            "maxX_mm": max(xs) + 2.0,
            "minY_mm": min(ys) - 2.0,
            "maxY_mm": max(ys) + 2.0,
            "width_mm": max(xs) - min(xs) + 4.0,
            "height_mm": max(ys) - min(ys) + 4.0,
        }
    return bbox, pts


def find_free_zones(
    bbox: dict,
    pts: list[dict],
    layer: str,
    need_w: float,
    need_h: float,
    count: int,
    edge_margin: float,
    step_mm: float,
    near_des: str | None,
) -> dict:
    target_layer = "Top" if layer.lower().startswith("t") else "Bottom"

    # Build obstacle boxes (x1, y1, x2, y2) on target layer (through-hole J2 also blocks both sides)
    obstacles: list[tuple[float, float, float, float]] = []
    anchor_pt: tuple[float, float] | None = None
    for p in pts:
        if near_des and p["des"].upper() == near_des.upper():
            anchor_pt = (p["x"], p["y"])
        is_tht_hdr = _prefix(p["des"]) == "J"
        if p["layer"] == target_layer or is_tht_hdr:
            cw, ch = _estimate_courtyard_mm(p["des"])
            obstacles.append((p["x"] - cw / 2.0, p["y"] - ch / 2.0, p["x"] + cw / 2.0, p["y"] + ch / 2.0))

    hw, hh = need_w / 2.0, need_h / 2.0
    x_start = bbox["minX_mm"] + edge_margin + hw
    x_end = bbox["maxX_mm"] - edge_margin - hw
    y_start = bbox["minY_mm"] + edge_margin + hh
    y_end = bbox["maxY_mm"] - edge_margin - hh

    if x_start > x_end or y_start > y_end:
        return {"ok": False, "layer": target_layer, "slots": [], "error": "Requested footprint exceeds usable board area"}

    candidates: list[dict] = []
    y = y_start
    while y <= y_end + 1e-6:
        x = x_start
        while x <= x_end + 1e-6:
            cx1, cy1, cx2, cy2 = x - hw, y - hh, x + hw, y + hh
            blocked = False
            min_clear = float("inf")
            for ox1, oy1, ox2, oy2 in obstacles:
                if not (cx2 <= ox1 or ox2 <= cx1 or cy2 <= oy1 or oy2 <= cy1):
                    blocked = True
                    break
                dx = max(ox1 - cx2, cx1 - ox2, 0.0)
                dy = max(oy1 - cy2, cy1 - oy2, 0.0)
                d = math.hypot(dx, dy)
                if d < min_clear:
                    min_clear = d
            if not blocked:
                d_anchor = math.hypot(x - anchor_pt[0], y - anchor_pt[1]) if anchor_pt else 0.0
                candidates.append({
                    "x_mm": round(x, 2),
                    "y_mm": round(y, 2),
                    "clearance_mm": round(min_clear if math.isfinite(min_clear) else 99.0, 2),
                    "distToAnchor_mm": round(d_anchor, 2) if anchor_pt else None,
                })
            x += step_mm
        y += step_mm

    # Sort: if --near given, prioritize closest to anchor (tie-break by highest clearance); else highest clearance
    if anchor_pt:
        candidates.sort(key=lambda c: (c["distToAnchor_mm"], -c["clearance_mm"]))
    else:
        candidates.sort(key=lambda c: -c["clearance_mm"])

    # Greedily select non-overlapping slots
    chosen: list[dict] = []
    for cand in candidates:
        if all(
            abs(cand["x_mm"] - s["x_mm"]) >= need_w + 0.5 or abs(cand["y_mm"] - s["y_mm"]) >= need_h + 0.5
            for s in chosen
        ):
            chosen.append(cand)
            if len(chosen) >= count:
                break

    return {
        "ok": len(chosen) >= count,
        "layer": target_layer,
        "requestedSize_mm": [need_w, need_h],
        "requestedCount": count,
        "foundCount": len(chosen),
        "nearAnchor": near_des if anchor_pt else None,
        "boardBbox": bbox,
        "slots": chosen,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Find collision-free PCB placement slots for ECO additions")
    ap.add_argument("--snapshot", type=Path, default=None, help="Path to pcb_snapshot.json")
    ap.add_argument("--pnp", type=Path, default=None, help="Path to Pick-and-Place CSV")
    ap.add_argument("--gerber", type=Path, default=None, help="Path to Gerber ZIP (for GKO board outline)")
    ap.add_argument("--layer", default="Bottom", help="Target placement side: Top or Bottom (default Bottom)")
    ap.add_argument("--need-w", type=float, default=5.0, help="Required footprint courtyard width in mm (default 5.0)")
    ap.add_argument("--need-h", type=float, default=5.0, help="Required footprint courtyard height in mm (default 5.0)")
    ap.add_argument("--count", type=int, default=3, help="Number of non-overlapping free slots to return")
    ap.add_argument("--edge-margin", type=float, default=2.0, help="Keepout margin from board edges in mm (default 2.0)")
    ap.add_argument("--step-mm", type=float, default=1.0, help="Grid scan resolution in mm (default 1.0)")
    ap.add_argument("--near", type=str, default=None, help="Optional reference designator (e.g. U1) to place near")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    bbox, pts = _load_geometry(args.snapshot, args.pnp, args.gerber)
    report = find_free_zones(
        bbox, pts, args.layer, args.need_w, args.need_h, args.count, args.edge_margin, args.step_mm, args.near
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"PCB Free-Zone Finder ({report['layer']}, need {args.need_w}x{args.need_h}mm x{args.count}"
            + (f", near {report['nearAnchor']}" if report.get("nearAnchor") else "")
            + f"): found {report['foundCount']}/{args.count}"
        )
        for idx, s in enumerate(report["slots"], 1):
            extra = f" | distTo({report['nearAnchor']})={s['distToAnchor_mm']}mm" if s["distToAnchor_mm"] is not None else ""
            print(f"  #{idx}: ({s['x_mm']:.2f}, {s['y_mm']:.2f}) mm | clearance={s['clearance_mm']}mm{extra}")
        print(f"RESULT: {'PASS' if report['ok'] else 'INSUFFICIENT_SPACE'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
