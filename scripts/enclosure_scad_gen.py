#!/usr/bin/env python3
"""
enclosure_scad_gen.py - Parametric 3D-Printable OpenSCAD Enclosure Generator (`eda_skill.py enclosure`).

Generates a ready-to-slice, two-piece snap-fit 3D enclosure (`enclosure.scad`) directly from
`design_spec.json` and optional `pcb_placement_plan.json`:
  - Sized automatically to PCB width x height + wall thickness + print clearance
  - Places internal PCB mounting standoffs only at documented mounting holes
  - Detects edge-mounted connectors (`J*`, `CN*`, `USB*`) from placement coordinates and cuts
    aligned port windows through the exact enclosure wall
  - Detects display blocks (E-Paper / OLED / LCD) and buzzers to optionally add a lid viewing
    window and acoustic vent slots

Usage:
  python scripts/enclosure_scad_gen.py --spec design_spec.json --placement pcb_placement_plan.json --out enclosure.scad
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from draft_support.mechanics import board_geometry, mm, rotated_size


def _detect_edge_ports(placement: dict | None, bw: float, bh: float, connectors=()) -> list[dict]:
    if not placement:
        return []
    ports: list[dict] = []
    declared = {c["designator"]: c for c in connectors}
    for p in placement.get("placements") or []:
        des = str(p.get("designator") or "")
        zone = str(p.get("zone") or "").upper()
        if des not in declared and (declared or zone != "EDGE_CONNECTOR"):
            continue
        x = float(p.get("x_mm", 0.0))
        y = float(p.get("y_mm", 0.0))
        w = max(float(p.get("w_mm", 9.0)), 6.0)
        h = max(float(p.get("h_mm", 6.0)), 4.0)
        dists = {"bottom": y, "top": bh - y, "left": x, "right": bw - x}
        connector = declared.get(des, {})
        edge = connector.get("edge", min(dists, key=dists.get)).lower()
        if edge not in dists:
            raise ValueError(f"{des} · 无效接口板边")
        if dists[edge] <= 12.0:
            is_usb = "USB" in str(connector.get("type", "")).upper() or p.get("lcsc") == "C165948"
            rw, rh = rotated_size(w, h, float(p.get("rotation", 0)))
            span = rw if edge in ("top", "bottom") else rh
            ports.append({
                "designator": des,
                "edge": edge,
                "x_mm": round(x, 2),
                "y_mm": round(y, 2),
                "cut_w_mm": round(max(10.5 if is_usb else 8.0, span + 1.5), 1),
                "cut_h_mm": 4.8 if is_usb else 5.5,
                "layer": p.get("layer", "Top"),
                "label": f"{des} ({'USB-C' if is_usb else 'Edge Connector'})",
            })
    return ports


def build_scad(
    spec: dict,
    placement: dict | None = None,
    wall_mm: float = 2.2,
    clearance_mm: float = 0.6,
    standoff_h_mm: float = 4.5,
    inner_h_mm: float = 14.0,
) -> tuple[str, dict]:
    proj = spec.get("project") or {}
    proj_name = proj.get("friendly_name") or proj.get("project_name") or "Hardware Board"
    mech = spec.get("mechanical_and_stackup") or {}
    bw, bh, holes = board_geometry(spec, placement)
    thickness = mm(mech.get("thickness_mm", 1.6), "thickness_mm", positive=True)
    ports = _detect_edge_ports(placement, bw, bh, mech.get("edge_connectors") or [])
    corpus = json.dumps(spec.get("functional_blocks") or [], ensure_ascii=False).upper()
    has_display = bool(re.search(r"E-?PAPER|EPAPER|OLED|LCD|DISPLAY|SCREEN", corpus))
    has_buzzer = bool(re.search(r"BUZZER|SPEAKER|AUDIO", corpus))

    standoff_lines = []
    for idx, h in enumerate(holes, start=1):
        hx, hy, hd = h["x_mm"], h["y_mm"], h["diameter_mm"]
        standoff_lines.append(f"    [{hx}, {hy}, {hd}], // Boss {idx}")

    port_blocks = []
    for pt in ports:
        cw = pt["cut_w_mm"]
        ch = pt["cut_h_mm"]
        z = "port_z" if pt["layer"] != "Bottom" else f"WALL + STANDOFF_H - {ch:.2f} + 0.4"
        if pt["edge"] == "bottom":
            port_blocks.append(
                f"    // {pt['label']} on BOTTOM wall\n"
                f"    translate([pcb_ox + {pt['x_mm']} - {cw/2:.2f}, -0.5, {z}])\n"
                f"      cube([{cw:.2f}, WALL + CLEARANCE + 2.0, {ch:.2f}]);"
            )
        elif pt["edge"] == "top":
            port_blocks.append(
                f"    // {pt['label']} on TOP wall\n"
                f"    translate([pcb_ox + {pt['x_mm']} - {cw/2:.2f}, outer_d - WALL - CLEARANCE - 1.5, {z}])\n"
                f"      cube([{cw:.2f}, WALL + CLEARANCE + 2.0, {ch:.2f}]);"
            )
        elif pt["edge"] == "left":
            port_blocks.append(
                f"    // {pt['label']} on LEFT wall\n"
                f"    translate([-0.5, pcb_oy + {pt['y_mm']} - {cw/2:.2f}, {z}])\n"
                f"      cube([WALL + CLEARANCE + 2.0, {cw:.2f}, {ch:.2f}]);"
            )
        else:
            port_blocks.append(
                f"    // {pt['label']} on RIGHT wall\n"
                f"    translate([outer_w - WALL - CLEARANCE - 1.5, pcb_oy + {pt['y_mm']} - {cw/2:.2f}, {z}])\n"
                f"      cube([WALL + CLEARANCE + 2.0, {cw:.2f}, {ch:.2f}]);"
            )

    display_cutout = ""
    if has_display:
        dw = round(bw * 0.68, 1)
        dh = round(bh * 0.62, 1)
        display_cutout = (
            f"    // Auto-detected Display Viewing Window\n"
            f"    translate([(outer_w - {dw})/2, (outer_d - {dh})/2, -0.5])\n"
            f"      cube([{dw}, {dh}, WALL + 2.0]);"
        )

    buzzer_vents = ""
    if has_buzzer:
        buzzer_vents = (
            "    // Acoustic Vent Grille for Buzzer\n"
            "    for (i = [-2:2])\n"
            "      translate([outer_w - WALL - 12 + i*2.2, outer_d/2 - 5, -0.5])\n"
            "        cube([1.1, 10.0, WALL + 2.0]);"
        )

    scad = f"""// ============================================================================
// Parametric 3D-Printable Enclosure — {proj_name}
// Generated automatically by eda-concept-to-fab (`enclosure_scad_gen.py`)
// ============================================================================

PART = "assembly"; // Options: "assembly", "base", "lid"

BOARD_W      = {bw:.2f};
BOARD_H      = {bh:.2f};
PCB_THICK    = {thickness:g};
WALL         = {wall_mm:.2f};
CLEARANCE    = {clearance_mm:.2f};
STANDOFF_H   = {standoff_h_mm:.2f};
INNER_H      = {inner_h_mm:.2f};
CORNER_R     = 3.00;
LIP_H        = 2.00;
LIP_GAP      = 0.25;
$fn          = 40;

outer_w = BOARD_W + 2 * (WALL + CLEARANCE);
outer_d = BOARD_H + 2 * (WALL + CLEARANCE);
outer_h = WALL + INNER_H;
pcb_ox  = WALL + CLEARANCE;
pcb_oy  = WALL + CLEARANCE;
port_z  = WALL + STANDOFF_H + PCB_THICK - 0.4;

// PCB hole centers and diameters. Verify boss and pilot dimensions against actual hardware.
MOUNT_HOLES = [
{chr(10).join(standoff_lines)}
];

module rounded_box(w, d, h, r) {{
  hull() {{
    for (x = [r, w - r], y = [r, d - r])
      translate([x, y, 0]) cylinder(h = h, r = r);
  }}
}}

module base_shell() {{
  difference() {{
    union() {{
      // Outer shell minus cavity
      difference() {{
        rounded_box(outer_w, outer_d, outer_h, CORNER_R);
        translate([WALL, WALL, WALL])
          rounded_box(outer_w - 2*WALL, outer_d - 2*WALL, INNER_H + 1.0, max(1.0, CORNER_R - WALL));
      }}
      // Internal PCB mounting standoffs
      for (h = MOUNT_HOLES) {{
        translate([pcb_ox + h[0], pcb_oy + h[1], WALL])
          cylinder(h = STANDOFF_H, d = h[2] + 3.2);
      }}
    }}
    // Screw pilot holes in standoffs
    for (h = MOUNT_HOLES) {{
      translate([pcb_ox + h[0], pcb_oy + h[1], WALL + 0.8])
        cylinder(h = STANDOFF_H + 1.0, d = max(1.8, h[2] - 0.3));
    }}
{chr(10).join(port_blocks) if port_blocks else "    // No edge connector cutouts detected"}
  }}
}}

module lid_shell() {{
  difference() {{
    union() {{
      rounded_box(outer_w, outer_d, WALL, CORNER_R);
      // Snap-fit inner alignment lip
      translate([WALL + LIP_GAP, WALL + LIP_GAP, WALL])
        difference() {{
          rounded_box(outer_w - 2*(WALL + LIP_GAP), outer_d - 2*(WALL + LIP_GAP), LIP_H, max(0.8, CORNER_R - WALL));
          translate([1.4, 1.4, -0.5])
            rounded_box(outer_w - 2*(WALL + LIP_GAP + 1.4), outer_d - 2*(WALL + LIP_GAP + 1.4), LIP_H + 1.0, max(0.5, CORNER_R - WALL - 1.4));
        }}
    }}
{display_cutout}
{buzzer_vents}
  }}
}}

if (PART == "base") {{
  base_shell();
}} else if (PART == "lid") {{
  lid_shell();
}} else {{
  color("SlateGray") base_shell();
  translate([0, outer_d + 10, 0]) color("SteelBlue") lid_shell();
}}
"""
    meta = {
        "ok": True,
        "project": proj_name,
        "boardMm": {"width": bw, "height": bh},
        "outerMm": {"width": round(bw + 2 * (wall_mm + clearance_mm), 2), "depth": round(bh + 2 * (wall_mm + clearance_mm), 2), "height": round(wall_mm + inner_h_mm + wall_mm, 2)},
        "standoffCount": len(holes),
        "edgePorts": ports,
        "hasDisplayCutout": has_display,
        "hasBuzzerVents": has_buzzer,
    }
    return scad, meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate a 3D-printable parametric OpenSCAD enclosure (.scad) from board spec & placement.")
    ap.add_argument("--spec", required=True, help="Path to design_spec.json")
    ap.add_argument("--placement", help="Optional pcb_placement_plan.json for exact edge-connector port cutouts")
    ap.add_argument("--wall-mm", type=float, default=2.2, help="Wall thickness in mm (default: 2.2)")
    ap.add_argument("--inner-h-mm", type=float, default=14.0, help="Internal cavity height in mm (default: 14.0)")
    ap.add_argument("--out", required=True, help="Output OpenSCAD file path (e.g. enclosure.scad)")
    ap.add_argument("--json", action="store_true", help="Emit JSON summary")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    placement = json.loads(Path(args.placement).read_text(encoding="utf-8-sig")) if (args.placement and Path(args.placement).exists()) else None

    scad_txt, meta = build_scad(spec, placement=placement, wall_mm=args.wall_mm, inner_h_mm=args.inner_h_mm)
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(scad_txt, encoding="utf-8")
    meta["outScad"] = str(out_p)

    if args.json:
        print(json.dumps(meta, indent=2, ensure_ascii=False))
    else:
        o = meta["outerMm"]
        print(
            f"[ENCLOSURE] Generated {out_p} ({o['width']}x{o['depth']}x{o['height']} mm) | "
            f"Standoffs={meta['standoffCount']} | EdgePorts={len(meta['edgePorts'])} | "
            f"DisplayCutout={meta['hasDisplayCutout']} | BuzzerVents={meta['hasBuzzerVents']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
