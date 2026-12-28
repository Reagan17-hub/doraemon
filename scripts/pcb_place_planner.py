#!/usr/bin/env python3
"""
pcb_place_planner.py - Declarative, collision-free PCB placement planner & SVG floorplan previewer.

Consumes `design_spec.json` + schematic blueprint(s) (`--plans`) or exported Protel 2.0 netlist (`--net`)
and computes a DFM-compliant, proximity-optimized `pcb_placement_plan.json` directly executable by
`scripts/eda/apply_pcb_placement.js`:
  1. Honors `mechanical_and_stackup.edge_connectors` (`lock: true`) & `mounting_holes` (3mm keepout)
  2. Places MCU (`U1`) at core, HSE crystal (`Y*`) + load caps tight to MCU, USB-C ESD/CC/PPTC
     behind `J1`, and decoupling capacitors clustered around their parent ICs
  3. Solves 2D courtyard occupancy with `>= 2.0mm` board-edge clearance for brittle MLCCs/ICs
     and zero same-layer overlaps
  4. Emits an instant 2D SVG floorplan preview (`--preview-svg`) showing board outline, keepouts,
     Top/Bottom courtyards, and critical proximity halos

Usage:
  python scripts/pcb_place_planner.py --spec design_spec.json --plans sch_plans/*_plan.json --out pcb_placement_plan.json --preview-svg pcb_plan.svg
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from netlist_audit import parse_protel2  # noqa: E402
from draft_support.mechanics import board_geometry, checked_holes, hole_conflict  # noqa: E402
from draft_support.catalogue import resolve  # noqa: E402

# Approximate courtyard (w_mm, h_mm) by designator prefix / known LCSC family
LCSC_SIZE_MM = {
    "C2977522": (2.8, 1.9),
    "C2682774": (4.0, 3.3),
    "C8734":    (9.5, 9.5),    # provisional LQFP-48 courtyard
    "C124378":  (10.8, 3.2),
    "C2909890": (2.5, 2.5),
    "C2913202": (18.5, 25.5),  # ESP32-S3-WROOM-1
    "C3001172": (9.5, 9.5),    # CH32V203C8T6 LQFP-48
    "C165948":  (9.5, 7.6),    # USB-C 16P
    "C16581":   (5.8, 6.6),    # TP4056 ESOP-8
    "C6186":    (7.0, 7.2),    # AMS1117 SOT-223
    "C82942":   (3.4, 3.4),    # ME6211 SOT-23-5
    "C78988":   (3.4, 3.4),    # SY8089 SOT-23-5
    "C2827654": (3.4, 3.4),    # USBLC6 SOT-23-6
    "C8963":    (5.5, 6.5),    # SP3485 SOP-8
    "C9002":    (4.0, 3.3),    # SMD3225 XTAL
    "C692461":  (5.8, 5.8),    # Tactile switch
    "C2691448": (10.8, 3.2),   # 1x4 2.54mm header
    "C131337":  (6.8, 5.2),    # JST-PH 2P
    "C131339":  (8.8, 5.2),    # JST-PH 3P
    "C8678":    (5.5, 3.2),    # SS34 SMA
    "C83423":   (4.6, 4.6),    # 2.2uH shielded inductor
    "C2040":    (8.0, 8.0),    # RP2040 LQFN-56
    "C179171":  (6.3, 9.0),    # SOIC-8 208 mil
    "C84681":   (11.0, 7.0),   # CH340C SOP-16
    "C185866":  (16.5, 11.5),  # HK4100F
    "C724871":  (18.0, 17.0),  # Ra-01S
    "C883111":  (2.8, 1.9),    # 0805 PPTC
    "C96446":   (2.3, 1.5),    # 0603 10uF
    "C159801":  (2.3, 1.5),    # 0603 22uF
}

PREFIX_DEFAULT_MM = {
    "U": (6.0, 6.0),
    "J": (8.0, 4.5),
    "SW": (5.5, 5.5),
    "Y": (4.0, 3.3),
    "L": (4.2, 4.2),
    "Q": (3.2, 3.0),
    "F": (2.8, 1.9),
    "D": (2.2, 1.5),
    "LED": (1.8, 1.2),
    "C": (1.8, 1.2),
    "R": (1.8, 1.2),
    "BZ": (9.5, 9.5),
}


def _prefix(des: str) -> str:
    m = re.match(r"^[A-Za-z]+", des)
    return m.group(0).upper() if m else ""


def _courtyard_mm(des: str, lcsc: str) -> tuple[float, float]:
    if lcsc and lcsc.upper() in LCSC_SIZE_MM:
        return LCSC_SIZE_MM[lcsc.upper()]
    return PREFIX_DEFAULT_MM.get(_prefix(des), (2.5, 2.0))


def edge_pose(connector: dict, width: float, height: float, size: tuple[float, float]) -> tuple[float, float, int]:
    """Fill unspecified edge coordinates from the rotated courtyard. Never move a specified center."""
    edge = str(connector.get("edge", "top")).lower()
    angles = {"top": 180, "bottom": 0, "left": 270, "right": 90}
    if edge not in angles:
        raise ValueError(f"Unknown connector edge {edge!r}")
    angle = float(connector.get("rotation", angles[edge]))
    if not math.isfinite(angle) or angle % 90:
        raise ValueError("Edge connector rotation must be a multiple of 90 degrees")
    w, h = size[::-1] if angle % 180 else size
    dx = {"left": w / 2 + 0.5, "right": width - w / 2 - 0.5}.get(edge, width / 2)
    dy = {"bottom": h / 2 + 0.5, "top": height - h / 2 - 0.5}.get(edge, height / 2)
    x, y = float(connector.get("x_mm", dx)), float(connector.get("y_mm", dy))
    if not all(math.isfinite(n) for n in (x, y)):
        raise ValueError("Edge connector coordinates must be finite")
    return round(x, 2), round(y, 2), int(angle) % 360


def mechanical_issues(spec: dict, plan: dict) -> list[str]:
    """Use the same mechanical constraints for independent review and trial replay."""
    mech = spec.get("mechanical_and_stackup") or {}
    board = plan.get("board") or {}
    issues = []
    for key in ("width_mm", "height_mm", "copper_layers"):
        expected = mech.get(key)
        actual = board.get(key)
        if key == "copper_layers" and key not in board:
            continue  # Older placement plans do not store the layer count.
        if expected is not None and actual != expected:
            issues.append(f"板框 {key} · 规格 {expected}，布局 {actual}")
    try:
        width, height = board["width_mm"], board["height_mm"]
        if (checked_holes(plan.get("mounting_holes", []), width, height)
                != checked_holes(mech.get("mounting_holes", []), width, height)):
            issues.append("安装孔位置、孔径或禁布区与规格不一致")
    except (ValueError, KeyError) as error:
        issues.append(str(error))
    placed = {p["designator"]: p for p in plan["placements"]}
    side = mech.get("assembly_side")
    if side is not None:
        if side not in ("Top", "Bottom"):
            issues.append("assembly_side 必须是 Top 或 Bottom")
        elif wrong := sorted(ref for ref, part in placed.items() if part.get("layer") != side):
            issues.append(f"要求仅在 {side} 面装配，板面不符 · {', '.join(wrong)}")
    stats = plan.get("stats", {})
    for layer in ("Top", "Bottom"):
        key = layer.lower() + "Count"
        if key in stats and stats[key] != sum(p.get("layer") == layer for p in placed.values()):
            issues.append(f"布局统计 {key} 与实际位号数量不符")
    seen = set()
    for conn in mech.get("edge_connectors") or []:
        ref = conn["designator"]
        if ref in seen:
            issues.append(f"{ref} · 重复定义板边接口")
        seen.add(ref)
        part = placed.get(ref)
        if part is None:
            issues.append(f"{ref} · 未找到规格中的板边接口")
            continue
        if part.get("zone") != "EDGE_CONNECTOR":
            issues.append(f"{ref} · 布局未将规格中的接口标记为板边接口")
        if conn.get("lock", True) is False:
            continue
        if part.get("lock") is not True:
            issues.append(f"{ref} · 规格要求锁定板边接口")
        size = _courtyard_mm(ref, part["lcsc"])
        x, y, angle = edge_pose(conn, float(board["width_mm"]), float(board["height_mm"]), size)
        for key, expected in (("x_mm", x), ("y_mm", y), ("rotation", angle), ("layer", conn.get("layer"))):
            actual = part.get(key)
            if key == "rotation" and isinstance(actual, (int, float)):
                actual %= 360
            if expected is not None and actual != expected:
                issues.append(f"{ref} · 锁定的 {key} 应为 {expected}，布局为 {actual}")
    return issues


def _load_parts_and_nets(plans: list[Path], net_path: Path | None) -> tuple[dict[str, dict], dict[str, set[str]]]:
    parts: dict[str, dict] = {}
    comp_nets: dict[str, set[str]] = {}

    for p in plans:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        for c in (data.get("components") or []):
            des = str(c.get("designator") or "").strip()
            if not des:
                continue
            if des in parts:
                raise ValueError(f"Duplicate schematic designator {des}")
            parts[des] = {"designator": des, **resolve(c), "page": data.get("pageName", p.stem)}

        def _bind(ref: str, net_name: str) -> None:
            if not net_name:
                return
            d = ref.split(".", 1)[0].strip()
            if d:
                comp_nets.setdefault(d, set()).add(net_name)

        for conn in (data.get("connections") or []):
            n = str(conn.get("net") or "")
            _bind(str(conn.get("from") or ""), n)
            _bind(str(conn.get("to") or ""), n)
        for bus in (data.get("buses") or []):
            n = str(bus.get("net") or "")
            for t in (bus.get("taps") or []):
                _bind(str(t), n)
        for ss in (data.get("sideStubs") or []):
            des = str(ss.get("comp") or "")
            for item in (ss.get("pins") or []):
                _bind(des, str(item.get("net") or ""))
        for sc in (data.get("staircases") or []):
            des = str(sc.get("comp") or "")
            for item in (sc.get("pins") or []):
                _bind(des, str(item.get("net") or ""))

    if net_path and net_path.exists():
        ndata = parse_protel2(net_path)
        for des, meta in ndata["components"].items():
            part = parts.setdefault(des, {"designator": des, "page": "NET"})
            for key in ("lcsc", "footprint"):
                value = meta.get(key)
                if not value or (key == "footprint" and value == "UNRESOLVED"):
                    continue
                if part.get(key) and part[key] != value:
                    raise ValueError(f"{des}: schematic and netlist disagree on {key}")
                part[key] = value
            part.update(resolve(part))
        for net_name, pins in ndata["nets"].items():
            for pin in pins:
                d = pin.split("-", 1)[0].strip()
                if d:
                    comp_nets.setdefault(d, set()).add(net_name)

    return parts, comp_nets


def _rects_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 0.6) -> bool:
    return not (
        a[2] + pad <= b[0]
        or b[2] + pad <= a[0]
        or a[3] + pad <= b[1]
        or b[3] + pad <= a[1]
    )


def plan_placement(
    spec: dict,
    parts: dict[str, dict],
    comp_nets: dict[str, set[str]],
    default_layer: str = "Top",
) -> dict:
    mech = spec.get("mechanical_and_stackup") or {}
    bw, bh, holes = board_geometry(spec)
    bw, bh = float(bw), float(bh)
    edge_conns = mech.get("edge_connectors") or []
    mounting_holes = mech.get("mounting_holes") or []
    side = mech.get("assembly_side")
    if side is not None:
        if side not in ("Top", "Bottom"):
            raise ValueError("assembly_side must be Top or Bottom")
        default_layer = side

    occupied: dict[str, list[tuple[float, float, float, float]]] = {"Top": [], "Bottom": []}
    placements: dict[str, dict] = {}

    def _can_place(x: float, y: float, w: float, h: float, layer: str, edge_margin: float) -> bool:
        if x - w / 2 < edge_margin or x + w / 2 > bw - edge_margin:
            return False
        if y - h / 2 < edge_margin or y + h / 2 > bh - edge_margin:
            return False
        rect = (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
        return not (any(hole_conflict(rect, h, 0.6) for h in holes)
                    or any(_rects_overlap(rect, o) for o in occupied[layer]))

    def _commit(des: str, x: float, y: float, w: float, h: float, layer: str, rot: int, zone: str, lock: bool) -> None:
        rw, rh = (h, w) if rot % 180 else (w, h)
        occupied[layer].append((x - rw / 2, y - rh / 2, x + rw / 2, y + rh / 2))
        placements[des] = {
            "designator": des,
            **resolve(parts[des]),
            "x_mm": round(x, 2),
            "y_mm": round(y, 2),
            "layer": layer,
            "rotation": rot,
            "lock": lock,
            "zone": zone,
            "w_mm": w,
            "h_mm": h,
        }

    def _find_slot_near(tx: float, ty: float, w: float, h: float, layer: str, edge_margin: float) -> tuple[float, float, str] | None:
        if w + 2 * edge_margin > bw or h + 2 * edge_margin > bh:
            return None
        # Spiral search outward from target (tx, ty) in 1.0mm steps
        for rad_i in range(0, int(max(bw, bh)) + 10):
            rad = float(rad_i)
            steps = 1 if rad == 0 else max(8, int(2 * math.pi * rad / 1.5))
            for k in range(steps):
                ang = (2 * math.pi * k) / steps
                cx = round(tx + rad * math.cos(ang), 1)
                cy = round(ty + rad * math.sin(ang), 1)
                if _can_place(cx, cy, w, h, layer, edge_margin):
                    return (cx, cy, layer)
        if side is not None:
            return None
        # Fallback to opposite layer if primary side saturated
        other = "Bottom" if layer == "Top" else "Top"
        for rad_i in range(0, int(max(bw, bh)) + 10):
            rad = float(rad_i)
            steps = 1 if rad == 0 else max(8, int(2 * math.pi * rad / 1.5))
            for k in range(steps):
                ang = (2 * math.pi * k) / steps
                cx = round(tx + rad * math.cos(ang), 1)
                cy = round(ty + rad * math.sin(ang), 1)
                if _can_place(cx, cy, w, h, other, edge_margin):
                    return (cx, cy, other)
        return None

    # 1. Edge connectors (locked mechanical placement)
    edge_placed: list[str] = []
    for ec in edge_conns:
        des = str(ec.get("designator") or "").strip()
        if des not in parts:
            continue
        w, h = _courtyard_mm(des, parts[des]["lcsc"])
        x, y, rot = edge_pose(ec, bw, bh, (w, h))
        layer = ec.get("layer", default_layer)
        if side is not None and layer != side:
            raise ValueError(f"{des} on {layer} conflicts with assembly_side={side}")
        if layer not in occupied or des in placements:
            raise ValueError(f"Invalid layer or duplicate edge connector: {des}")
        _commit(des, x, y, w, h, layer, rot, "EDGE_CONNECTOR", lock=ec.get("lock", True) is not False)
        edge_placed.append(des)

    # 2. Primary MCU (largest U* or U1)
    u_parts = sorted(
        (d for d in parts if _prefix(d) == "U" and d not in placements),
        key=lambda d: (-_courtyard_mm(d, parts[d]["lcsc"])[0] * _courtyard_mm(d, parts[d]["lcsc"])[1], d),
    )
    mcu_des = u_parts[0] if u_parts else None
    if mcu_des:
        w, h = _courtyard_mm(mcu_des, parts[mcu_des]["lcsc"])
        slot = _find_slot_near(bw * 0.5, bh * 0.45, w, h, default_layer, edge_margin=2.2)
        if slot:
            _commit(mcu_des, slot[0], slot[1], w, h, slot[2], 0, "MCU_CORE", lock=False)

    # 3. Crystal (Y*) + OSC load caps tightly near MCU
    mcu_xy = (placements[mcu_des]["x_mm"], placements[mcu_des]["y_mm"]) if mcu_des and mcu_des in placements else (bw * 0.5, bh * 0.5)
    for des in sorted(d for d in parts if _prefix(d) == "Y" and d not in placements):
        w, h = _courtyard_mm(des, parts[des]["lcsc"])
        slot = _find_slot_near(mcu_xy[0] - 8.0, mcu_xy[1], w, h, default_layer, edge_margin=2.2)
        if slot:
            _commit(des, slot[0], slot[1], w, h, slot[2], 0, "CLOCK_XTAL", lock=False)

    # 4. USB-C front-end (ESD, PPTC, CC resistors) inward from J1
    usb = next((d for d in edge_placed if parts[d]["lcsc"] == "C165948"), next(iter(edge_placed), None))
    usb_inward = (bw * 0.5, max(6.0, bh - 14.0))
    if usb:
        anchor = placements[usb]
        edge = next(ec.get("edge", "top").lower() for ec in edge_conns if ec["designator"] == usb)
        dx, dy = {"top": (0, -8), "bottom": (0, 8), "left": (8, 0), "right": (-8, 0)}[edge]
        usb_inward = (anchor["x_mm"] + dx, anchor["y_mm"] + dy)
    for des in sorted(parts):
        if des in placements:
            continue
        ns = {n.upper() for n in comp_nets.get(des, set())}
        if ns & {"VBUS", "USB_CC1", "USB_CC2", "USB_DP", "USB_DM"}:
            w, h = _courtyard_mm(des, parts[des]["lcsc"])
            slot = _find_slot_near(usb_inward[0], usb_inward[1], w, h, default_layer, edge_margin=2.0)
            if slot:
                _commit(des, slot[0], slot[1], w, h, slot[2], 0, "USB_FRONTEND", lock=False)

    # 5. Remaining ICs & power magnetics/transistors
    for des in sorted(d for d in parts if _prefix(d) in ("U", "L", "Q", "J", "SW", "BZ") and d not in placements):
        w, h = _courtyard_mm(des, parts[des]["lcsc"])
        # Pull towards centroid of already-placed net peers, else left/right wings
        peers = [
            placements[od] for od in placements
            if (comp_nets.get(des, set()) - {"GND", "3V3", "5V"}) & (comp_nets.get(od, set()) - {"GND", "3V3", "5V"})
        ]
        if peers:
            tx = sum(p["x_mm"] for p in peers) / len(peers)
            ty = sum(p["y_mm"] for p in peers) / len(peers)
        else:
            tx, ty = bw * 0.25, bh * 0.5
        slot = _find_slot_near(tx, ty, w, h, default_layer, edge_margin=2.2)
        if slot:
            _commit(des, slot[0], slot[1], w, h, slot[2], 0, "IC_POWER_IO", lock=False)

    # 6. Decoupling caps & remaining passives near their strongest connected peer
    for des in sorted(d for d in parts if d not in placements):
        w, h = _courtyard_mm(des, parts[des]["lcsc"])
        sig_peers = [
            placements[od] for od in placements
            if (comp_nets.get(des, set()) - {"GND", "3V3", "5V"}) & (comp_nets.get(od, set()) - {"GND", "3V3", "5V"})
        ]
        if sig_peers:
            tx = sum(p["x_mm"] for p in sig_peers) / len(sig_peers)
            ty = sum(p["y_mm"] for p in sig_peers) / len(sig_peers)
            zone = "LOCAL_PASSIVE"
        elif _prefix(des) == "C" and ("3V3" in comp_nets.get(des, set()) or "5V" in comp_nets.get(des, set())):
            tx, ty = mcu_xy
            zone = "DECOUPLING"
        else:
            tx, ty = bw * 0.5, bh * 0.5
            zone = "GENERAL_PASSIVE"
        edge_m = 2.0 if _prefix(des) in ("C", "U", "Y") else 1.5
        slot = _find_slot_near(tx, ty, w, h, default_layer, edge_margin=edge_m)
        if slot:
            _commit(des, slot[0], slot[1], w, h, slot[2], 0, zone, lock=False)

    ordered = [placements[d] for d in sorted(placements)]
    unplaced = [d for d in sorted(parts) if d not in placements]

    return {
        "schema_version": "1.0",
        "project": (spec.get("project") or {}).get("friendly_name", ""),
        "board": {"width_mm": bw, "height_mm": bh, "copper_layers": mech.get("copper_layers")},
        "mounting_holes": mounting_holes,
        "placements": ordered,
        "unplaced": unplaced,
        "stats": {
            "totalComponents": len(parts),
            "placedCount": len(ordered),
            "unplacedCount": len(unplaced),
            "lockedCount": sum(1 for p in ordered if p["lock"]),
            "topCount": sum(1 for p in ordered if p["layer"] == "Top"),
            "bottomCount": sum(1 for p in ordered if p["layer"] == "Bottom"),
        },
    }


def render_pcb_plan_svg(plan: dict) -> str:
    bw = float(plan["board"]["width_mm"])
    bh = float(plan["board"]["height_mm"])
    scale = 12.0
    pad = 40.0
    vw = bw * scale + 2 * pad
    vh = bh * scale + 2 * pad
    sx = lambda x: pad + x * scale
    sy = lambda y: pad + (bh - y) * scale

    elems = [
        f'<rect x="0" y="0" width="{vw:.1f}" height="{vh:.1f}" fill="#0f172a"/>',
        f'<rect x="{pad}" y="{pad}" width="{bw * scale:.1f}" height="{bh * scale:.1f}" fill="#14532d" stroke="#facc15" stroke-width="3" rx="6"/>',
        f'<text x="{pad}" y="{pad - 12}" font-family="sans-serif" font-size="16" font-weight="bold" fill="#f8fafc">PCB Placement Plan ({bw}x{bh} mm, {len(plan["placements"])} parts)</text>',
    ]
    for mh in checked_holes(plan.get("mounting_holes", []), bw, bh):
        mx, my = sx(float(mh.get("x_mm", 0))), sy(float(mh.get("y_mm", 0)))
        keepout = float(mh.get("keepout_mm", 3.0))
        radius = float(mh.get("diameter_mm", 3.2)) / 2.0
        elems.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="{keepout * scale:.1f}" fill="none" stroke="#ef4444" stroke-dasharray="4,3" stroke-width="1.5"/>')
        elems.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="{radius * scale:.1f}" fill="#0f172a" stroke="#f8fafc" stroke-width="1.5"/>')

    zone_colors = {
        "EDGE_CONNECTOR": "#f59e0b",
        "MCU_CORE": "#38bdf8",
        "CLOCK_XTAL": "#c084fc",
        "USB_FRONTEND": "#fb7185",
        "DECOUPLING": "#4ade80",
        "IC_POWER_IO": "#60a5fa",
    }
    for p in plan["placements"]:
        cx, cy = sx(p["x_mm"]), sy(p["y_mm"])
        rw, rh = p["w_mm"] * scale, p["h_mm"] * scale
        col = zone_colors.get(p.get("zone"), "#cbd5e1")
        dash = ' stroke-dasharray="4,2"' if p["layer"] == "Bottom" else ""
        elems.append(
            f'<rect x="{cx - rw/2:.1f}" y="{cy - rh/2:.1f}" width="{rw:.1f}" height="{rh:.1f}" '
            f'fill="{col}" fill-opacity="0.32" stroke="{col}" stroke-width="2"{dash} rx="3" '
            f'transform="rotate({-float(p.get("rotation", 0)):g} {cx:.1f} {cy:.1f})"/>'
        )
        elems.append(
            f'<text x="{cx:.1f}" y="{cy + 4:.1f}" text-anchor="middle" font-family="monospace" font-size="11" font-weight="bold" fill="#f8fafc">{html.escape(p["designator"])}</text>'
        )

    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw:.1f} {vh:.1f}">' + "".join(elems) + "</svg>\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Collision-free PCB placement planner & SVG floorplan previewer")
    ap.add_argument("--spec", type=Path, required=True, help="Input design_spec.json")
    ap.add_argument("--plans", nargs="*", type=Path, default=[], help="Schematic sch_page_plan.json file(s)")
    ap.add_argument("--net", type=Path, help="Optional Protel 2.0 .net netlist")
    ap.add_argument("--default-layer", choices=["Top", "Bottom"], default="Top")
    ap.add_argument("--out", type=Path, required=True, help="Output pcb_placement_plan.json")
    ap.add_argument("--preview-svg", type=Path, help="Optional 2D SVG floorplan preview")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not args.plans and not args.net:
        print("Error: provide --plans and/or --net", file=sys.stderr)
        return 2

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    try:
        parts, comp_nets = _load_parts_and_nets(args.plans, args.net)
        plan = plan_placement(spec, parts, comp_nets, default_layer=args.default_layer)
    except (TypeError, ValueError, KeyError) as error:
        ap.error(str(error))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.preview_svg:
        args.preview_svg.parent.mkdir(parents=True, exist_ok=True)
        args.preview_svg.write_text(render_pcb_plan_svg(plan), encoding="utf-8")

    if args.json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    else:
        st = plan["stats"]
        print(
            f"PCB Placement Plan ({plan['board']['width_mm']}x{plan['board']['height_mm']} mm): "
            f"placed={st['placedCount']}/{st['totalComponents']} (Top={st['topCount']}, Bottom={st['bottomCount']}, locked={st['lockedCount']})"
        )
        if plan["unplaced"]:
            print(f"  [WARN] Unplaced parts (increase board size or adjust courtyards): {plan['unplaced']}")
        print(f"RESULT: {'PASS' if st['unplacedCount'] == 0 else 'FAIL'}")

    return 0 if plan["stats"]["unplacedCount"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
