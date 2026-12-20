#!/usr/bin/env python3
"""
pcb_dxf_export.py - CAD-ready AutoCAD R12 (AC1009) ASCII DXF mechanical interface exporter.

Generates a clean, 100% standard-library `.dxf` file (in millimeters) directly importable into
SolidWorks, Fusion 360, FreeCAD, Onshape, and AutoCAD for enclosure & cutout design:
  - Layer `BOARD_OUTLINE`   : Exact closed board contour (with optional corner chamfers)
  - MOUNTING_HOLES contains bore circles only. HOLE_KEEPOUT contains clearance rings.
  - Layer `EDGE_CONNECTORS` : Edge-mounted connector envelopes (USB-C, JST, headers) + labels
  - Layer `COMPONENTS_TOP`  : Top-side component courtyards (from `pcb_placement_plan.json`)
  - Layer `COMPONENTS_BOT`  : Bottom-side component courtyards (from `pcb_placement_plan.json`)

Usage:
  python scripts/pcb_dxf_export.py --spec design_spec.json [--placement pcb_placement_plan.json] --out board_mech.dxf
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pcb_place_planner import LCSC_SIZE_MM, edge_pose
from draft_support.mechanics import board_geometry, rotated_size


def _dxf_line(layer: str, x1: float, y1: float, x2: float, y2: float) -> list[str]:
    return [
        "0", "LINE",
        "8", layer,
        "10", f"{x1:.4f}", "20", f"{y1:.4f}", "30", "0.0",
        "11", f"{x2:.4f}", "21", f"{y2:.4f}", "31", "0.0",
    ]


def _dxf_rect(layer: str, cx: float, cy: float, w: float, h: float) -> list[str]:
    x0, x1 = cx - w / 2.0, cx + w / 2.0
    y0, y1 = cy - h / 2.0, cy + h / 2.0
    return (
        _dxf_line(layer, x0, y0, x1, y0)
        + _dxf_line(layer, x1, y0, x1, y1)
        + _dxf_line(layer, x1, y1, x0, y1)
        + _dxf_line(layer, x0, y1, x0, y0)
    )


def _dxf_circle(layer: str, cx: float, cy: float, r: float) -> list[str]:
    return [
        "0", "CIRCLE",
        "8", layer,
        "10", f"{cx:.4f}", "20", f"{cy:.4f}", "30", "0.0",
        "40", f"{r:.4f}",
    ]


def _dxf_text(layer: str, x: float, y: float, text: str, height: float = 1.4) -> list[str]:
    return [
        "0", "TEXT",
        "8", layer,
        "10", f"{x:.4f}", "20", f"{y:.4f}", "30", "0.0",
        "40", f"{height:.3f}",
        "1", text,
    ]


def build_dxf(spec: dict, placement: dict | None = None, corner_chamfer_mm: float = 0.0) -> tuple[str, dict]:
    mech = spec.get("mechanical_and_stackup") or {}
    w, h, holes = board_geometry(spec, placement)
    cr = max(0.0, min(float(corner_chamfer_mm), min(w, h) / 4.0))

    entities: list[str] = []
    counts = {"outlineSegs": 0, "mountingHoles": 0, "edgeConnectors": 0, "components": 0}

    # 1. BOARD_OUTLINE
    if cr > 0:
        pts = [
            (cr, 0.0), (w - cr, 0.0), (w, cr), (w, h - cr),
            (w - cr, h), (cr, h), (0.0, h - cr), (0.0, cr),
        ]
    else:
        pts = [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]
    for i in range(len(pts)):
        p1 = pts[i]
        p2 = pts[(i + 1) % len(pts)]
        entities.extend(_dxf_line("BOARD_OUTLINE", p1[0], p1[1], p2[0], p2[1]))
        counts["outlineSegs"] += 1

    # 2. MOUNTING_HOLES
    for mh in holes:
        mx, my, dia = mh["x_mm"], mh["y_mm"], mh["diameter_mm"]
        if cr and min(mx, w - mx) + min(my, h - my) <= cr + 2 ** 0.5 * dia / 2:
            raise ValueError("倒角触及安装孔，请复核板框与孔位")
        entities.extend(_dxf_circle("MOUNTING_HOLES", mx, my, dia / 2.0))
        entities.extend(_dxf_circle("HOLE_KEEPOUT", mx, my, mh["keepout_mm"]))
        counts["mountingHoles"] += 1

    # 3. EDGE_CONNECTORS & COMPONENTS
    if placement and isinstance(placement.get("placements"), list):
        for p in placement["placements"]:
            des = str(p.get("designator") or "")
            cx = float(p.get("x_mm", 0))
            cy = float(p.get("y_mm", 0))
            cw = float(p.get("w_mm", 2.0))
            ch = float(p.get("h_mm", 2.0))
            cw, ch = rotated_size(cw, ch, float(p.get("rotation", 0)))
            zone = str(p.get("zone") or "")
            layer = "EDGE_CONNECTORS" if zone == "EDGE_CONNECTOR" else (
                "COMPONENTS_BOT" if str(p.get("layer", "")).lower() == "bottom" else "COMPONENTS_TOP"
            )
            entities.extend(_dxf_rect(layer, cx, cy, cw, ch))
            if zone == "EDGE_CONNECTOR":
                entities.extend(_dxf_text("EDGE_CONNECTORS", cx - cw / 2.0, cy, des, height=1.5))
                counts["edgeConnectors"] += 1
            counts["components"] += 1
    else:
        for ec in (mech.get("edge_connectors") or []):
            des = str(ec.get("designator") or "J1")
            size = LCSC_SIZE_MM.get(ec.get("lcsc"), LCSC_SIZE_MM["C165948"])
            ex, ey, angle = edge_pose(ec, w, h, size)
            entities.extend(_dxf_rect("EDGE_CONNECTORS", ex, ey, *(size[::-1] if angle % 180 else size)))
            entities.extend(_dxf_text("EDGE_CONNECTORS", ex - 4.0, ey, des, height=1.5))
            counts["edgeConnectors"] += 1

    dxf_lines = [
        "0", "SECTION",
        "2", "HEADER",
        "9", "$ACADVER", "1", "AC1009",
        "9", "$INSUNITS", "70", "4",  # 4 = millimeters
        "0", "ENDSEC",
        "0", "SECTION",
        "2", "ENTITIES",
        *entities,
        "0", "ENDSEC",
        "0", "EOF",
    ]
    return "\n".join(dxf_lines) + "\n", {"width_mm": w, "height_mm": h, **counts}


def main() -> int:
    ap = argparse.ArgumentParser(description="Export CAD-ready AutoCAD R12 ASCII DXF mechanical outline & cutouts")
    ap.add_argument("--spec", type=Path, required=True, help="Input design_spec.json")
    ap.add_argument("--placement", type=Path, help="Optional pcb_placement_plan.json for component & connector courtyards")
    ap.add_argument("--corner-chamfer-mm", type=float, default=0.0, help="Optional corner chamfer in mm (default 0)")
    ap.add_argument("--out", type=Path, required=True, help="Output .dxf file path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    placement = json.loads(args.placement.read_text(encoding="utf-8-sig")) if args.placement else None
    try:
        dxf_text, stats = build_dxf(spec, placement=placement, corner_chamfer_mm=args.corner_chamfer_mm)
    except (ValueError, TypeError, KeyError) as error:
        ap.error(str(error))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(dxf_text, encoding="utf-8")

    if args.json:
        print(json.dumps({"ok": True, "outDxf": str(args.out), **stats}, ensure_ascii=False, indent=2))
    else:
        print(
            f"Exported AutoCAD R12 DXF ({stats['width_mm']}x{stats['height_mm']} mm): "
            f"outlineSegs={stats['outlineSegs']}, holes={stats['mountingHoles']}, "
            f"connectors={stats['edgeConnectors']}, comps={stats['components']} -> {args.out}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
