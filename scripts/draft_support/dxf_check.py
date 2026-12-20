"""Read back our rectangular board, hole and connector layers without calling the exporter."""
from __future__ import annotations

from collections import Counter
import math

from draft_support.mechanics import board_geometry


def _entities(text):
    lines = text.splitlines()
    if len(lines) % 2:
        raise ValueError("DXF 组码与数据未成对")
    pairs = [(code.strip(), value) for code, value in zip(lines[::2], lines[1::2])]
    if (pairs[:4] != [("0", "SECTION"), ("2", "HEADER"), ("9", "$ACADVER"), ("1", "AC1009")]
            or pairs[6:9] != [("0", "ENDSEC"), ("0", "SECTION"), ("2", "ENTITIES")]
            or pairs[-2:] != [("0", "ENDSEC"), ("0", "EOF")]):
        raise ValueError("DXF 头、实体段或文件结尾与本地生成格式不符")
    if pairs[4:6] != [("9", "$INSUNITS"), ("70", "4")]:
        raise ValueError("DXF 单位必须标为毫米")
    entity = None
    for code, value in pairs[9:-2]:
        if code == "0":
            if entity is not None:
                yield entity
            entity = {"0": value}
        elif entity is None:
            raise ValueError("DXF 存在不属于实体的数据")
        else:
            if code in entity:
                raise ValueError(f"DXF 实体内组码 {code} 重复")
            entity[code] = value
    if entity is not None:
        yield entity


def _point(x, y):
    if not all(math.isfinite(v) for v in (x, y)):
        raise ValueError("DXF 不可包含无穷大或非数值")
    return round(x, 4), round(y, 4)


def _rect(x0, y0, x1, y1):
    corners = [_point(x0, y0), _point(x1, y0), _point(x1, y1), _point(x0, y1)]
    return [tuple(sorted((a, b))) for a, b in zip(corners, corners[1:] + corners[:1])]


def inspect(text, spec, plan):
    """Compare unordered entities, retaining multiplicity so extra/missing drills cannot cancel out."""
    w, h, holes = board_geometry(spec, plan)
    expected = {"BOARD_OUTLINE": Counter(_rect(0, 0, w, h)), "EDGE_CONNECTORS": Counter(),
                "MOUNTING_HOLES": Counter(), "HOLE_KEEPOUT": Counter(),
                "COMPONENTS_TOP": Counter(), "COMPONENTS_BOT": Counter()}
    for row in holes:
        center = _point(row["x_mm"], row["y_mm"])
        expected["MOUNTING_HOLES"][center, round(row["diameter_mm"] / 2, 4)] += 1
        expected["HOLE_KEEPOUT"][center, round(row["keepout_mm"], 4)] += 1
    names = Counter()
    for part in plan["placements"]:
        x, y = part["x_mm"], part["y_mm"]
        radians = math.radians(part["rotation"] % 180)
        c, s = abs(math.cos(radians)), abs(math.sin(radians))
        dx = (c * part["w_mm"] + s * part["h_mm"]) / 2
        dy = (s * part["w_mm"] + c * part["h_mm"]) / 2
        layer = "COMPONENTS_BOT" if part["layer"] == "Bottom" else "COMPONENTS_TOP"
        if part.get("zone") == "EDGE_CONNECTOR":
            layer = "EDGE_CONNECTORS"
            names[part["designator"], _point(x - dx, y)] += 1
        expected[layer].update(_rect(x - dx, y - dy, x + dx, y + dy))
    observed = {name: Counter() for name in expected}
    labels = Counter()
    codes = {"LINE": {"0", "8", "10", "20", "30", "11", "21", "31"},
             "CIRCLE": {"0", "8", "10", "20", "30", "40"}, "TEXT": {"0", "8", "10", "20", "30", "40", "1"}}
    for item in _entities(text):
        layer, kind = item.get("8"), item["0"]
        if layer not in observed or set(item) != codes.get(kind):
            raise ValueError(f"DXF 出现未识别的图层、实体或组码 · {layer} · {kind}")
        if float(item["30"]) != 0 or float(item.get("31", 0)) != 0:
            raise ValueError("DXF 机械图存在非零 Z 坐标")
        if kind == "LINE" and layer in ("BOARD_OUTLINE", "EDGE_CONNECTORS", "COMPONENTS_TOP", "COMPONENTS_BOT"):
            a = _point(float(item["10"]), float(item["20"]))
            b = _point(float(item["11"]), float(item["21"]))
            observed[layer][tuple(sorted((a, b)))] += 1
        elif kind == "CIRCLE" and layer in ("MOUNTING_HOLES", "HOLE_KEEPOUT"):
            radius = float(item["40"])
            if not math.isfinite(radius) or radius <= 0:
                raise ValueError("DXF 需要正的圆半径")
            observed[layer][_point(float(item["10"]), float(item["20"])), round(radius, 4)] += 1
        elif kind == "TEXT" and layer == "EDGE_CONNECTORS":
            labels[item["1"], _point(float(item["10"]), float(item["20"]))] += 1
        else:
            raise ValueError(f"DXF {layer} 包含意外实体 {kind}")
    differences = [name for name, value in expected.items() if value != observed[name]]
    if names != labels:
        differences.append("接口标号")
    if differences:
        raise ValueError("DXF 实体与机械目标不符 · " + "、".join(differences))
    return {"widthMm": w, "heightMm": h, "boardSegments": sum(observed["BOARD_OUTLINE"].values()),
            "drills": sum(observed["MOUNTING_HOLES"].values()), "keepouts": sum(observed["HOLE_KEEPOUT"].values()),
            "units": "mm", "componentEnvelopes": len(plan["placements"]),
            "ports": sorted(label for label, _ in labels.elements())}
