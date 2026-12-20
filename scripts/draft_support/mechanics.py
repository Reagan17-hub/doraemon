"""Board-relative millimetres shared by the planner, trials and mechanical exports."""
from __future__ import annotations

import math


def mm(value, name, *, positive=False):
    if type(value) not in (float, int) or not math.isfinite(value) or (positive and value <= 0):
        raise ValueError(f"{name} 需要{'正' if positive else '有限'}数值，单位 mm")
    return value


def hole(raw, label="安装孔"):
    """Read legacy names without allowing two different physical values for one field."""
    if not isinstance(raw, dict):
        raise ValueError(f"{label} 必须为安装孔对象")

    def field(names, default=None):
        values = [mm(raw[key], f"{label} · {key}", positive=True) for key in names if key in raw]
        if len(set(values)) > 1:
            raise ValueError(f"{label} · {' / '.join(names)} 的数值互相矛盾")
        return values[0] if values else default

    diameter = field(("diameter_mm", "drill_mm", "dia_mm"), 3.2)
    radius = field(("keepout_mm", "keepout_radius_mm"))
    full = field(("keepout_dia_mm", "keepout_diameter_mm"))
    if full is not None:
        if radius is not None and full != 2 * radius:
            raise ValueError(f"{label} · 禁布直径与半径不符")
        radius = full / 2
    radius = 3.0 if radius is None else radius
    if radius < diameter / 2:
        raise ValueError(f"{label} · 禁布半径小于孔半径")
    result = {"diameter_mm": diameter, "keepout_mm": radius}
    for axis in ("x", "y"):
        key = axis + "_mm"
        result[key] = mm(raw.get(key, raw.get(axis)), f"{label} · {key}")
        if axis in raw and result[key] != mm(raw[axis], label):
            raise ValueError(f"{label} · {axis} 与 {key} 不符")
    return result


def checked_holes(raw, width, height):
    """Check the actual bores. Component keepouts may extend past the board edge."""
    mm(width, "width_mm", positive=True)
    mm(height, "height_mm", positive=True)
    if not isinstance(raw, list):
        raise ValueError("mounting_holes 必须为数组")
    result = []
    for i, item in enumerate(raw, 1):
        value = hole(item, f"安装孔 H{i}")
        x, y, r = value["x_mm"], value["y_mm"], value["diameter_mm"] / 2
        if min(x, y, width - x, height - y) <= r:
            raise ValueError(f"安装孔 H{i} · 孔壁接触或超出板框 ({x:g}, {y:g}) mm")
        for j, other in enumerate(result, 1):
            if math.hypot(other["x_mm"] - x, other["y_mm"] - y) <= r + other["diameter_mm"] / 2:
                raise ValueError(f"安装孔 H{i} 与 H{j} 重复、相切或重叠")
        result.append(value)
    return result


def board_geometry(spec, placement=None):
    """Resolve both sources explicitly. An empty hole list means zero mounting holes."""
    mech = spec.get("mechanical_and_stackup") or {}
    plan = placement or {}
    board = plan.get("board") or {}
    dims = []
    for key, default in (("width_mm", 70.0), ("height_mm", 50.0)):
        value = mm(mech.get(key, board.get(key, default)), key, positive=True)
        if key in board and mm(board[key], key, positive=True) != value:
            raise ValueError(f"{key} · 规格与布局的板框不一致")
        dims.append(value)
    holes = checked_holes(mech.get("mounting_holes", plan.get("mounting_holes", [])), *dims)
    if "mounting_holes" in plan and checked_holes(plan["mounting_holes"], *dims) != holes:
        raise ValueError("安装孔位置、孔径或禁布区与规格不一致")
    return dims[0], dims[1], holes


def rotated_size(w, h, angle):
    """Axis-aligned envelope for a rotated rectangular part."""
    a = math.radians(angle % 180)
    c, s = abs(math.cos(a)), abs(math.sin(a))
    return w * c + h * s, w * s + h * c


def hole_conflict(rect, value, gap):
    """Distance from the hole centre to the nearest point of a component envelope."""
    x, y, r = value["x_mm"], value["y_mm"], value["keepout_mm"]
    return math.hypot(max(rect[0] - x, 0, x - rect[2]), max(rect[1] - y, 0, y - rect[3])) < r + gap


def port_spans(plan, nets, ports, previous=None):
    """Measure two-component nets at moved connectors. Centres are not routed lengths."""
    if not ports:
        return []
    positions = {p["designator"]: (p["x_mm"], p["y_mm"]) for p in plan["placements"]}
    before = {**positions, **(previous or {})}
    result = []
    for name, pins in sorted(nets.items()):
        refs = {pin.split("-", 1)[0] for pin in pins}
        if len(refs) != 2 or not refs.issubset(positions):
            continue
        moved = sorted(refs.intersection(ports))
        if not moved:
            continue
        a = moved[0]
        b, = refs - {a}
        item = {"net": name, "port": a, "peer": b, "distanceMm": round(math.dist(positions[a], positions[b]), 2)}
        if previous is not None:
            item["beforeMm"] = round(math.dist(before[a], before[b]), 2)
        result.append(item)
    return sorted(result, key=lambda item: -item["distanceMm"])


def span_label(item):
    before = f"{item['beforeMm']:.2f} → " if "beforeMm" in item else ""
    return f"{item['net']} · {item['port']} 至 {item['peer']} 中心距 {before}{item['distanceMm']:.2f} mm"


def current_brief(spec):
    """Keep the initial request separate from dimensions that supersede it."""
    project = spec.get("project") or {}
    if not project.get("mechanical_revision"):
        return ""
    mech = spec["mechanical_and_stackup"]
    holes = mech.get("mounting_holes") or []
    summary = [f"本版板框 {mech['width_mm']:g} × {mech['height_mm']:g} mm", f"安装孔 {len(holes)} 个"]
    labels = {"top": "上边", "bottom": "下边", "left": "左边", "right": "右边"}
    for port in mech.get("edge_connectors") or []:
        edge = port.get("edge", "top").lower()
        axis = "X" if edge in ("top", "bottom") else "Y"
        offset = port.get(axis.lower() + "_mm")
        position = f" {axis}={offset:g} mm" if offset is not None else ""
        summary.append(f"{port['designator']} {labels.get(edge, edge)}{position}")
    return " · ".join(summary)
