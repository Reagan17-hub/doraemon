"""Read a mechanical target, constrain the edit to the private copy and verify the result."""
from __future__ import annotations

import copy

import draft_inventory as inventory
from draft_support.mechanics import board_geometry, checked_holes, hole_conflict, mm, port_spans, span_label
from netlist_audit import parse_protel2
from pcb_place_planner import edge_pose, mechanical_issues
import placement_trial

SPEC = "design_spec.json"
PLAN = "pcb_placement_plan.json"
FORMAT = "eda-concept-to-fab/fit/1"
EDGES = {"left", "right", "top", "bottom"}
HOLE_FIELDS = {"x_mm", "y_mm", "diameter_mm", "keepout_mm"}


def read_target(path):
    if not inventory.regular(path) or path.stat().st_size > 512 * 1024:
        raise ValueError("请提供不大于 512 KiB 的机械目标 JSON")
    data = inventory.read_record(path)
    fields = {"format", "source", "newRevision", "board", "mounting_holes", "ports"}
    if not isinstance(data, dict) or set(data) != fields or data["format"] != FORMAT:
        raise ValueError("机械目标格式不符，请从当前工程机械工作台重新导出 fit.json")
    if not isinstance(data["newRevision"], str):
        raise ValueError("newRevision 必须为文本")
    if data["newRevision"] and inventory.revision({}, data["newRevision"]) != data["newRevision"]:
        raise ValueError("新修订号两端不能含空格")
    board = data["board"]
    if not isinstance(board, dict) or set(board) != {"width_mm", "height_mm"}:
        raise ValueError("board 必须明确 width_mm 和 height_mm")
    holes = data["mounting_holes"]
    ports = data["ports"]
    if not isinstance(holes, list) or len(holes) > 256 or any(not isinstance(h, dict) or set(h) != HOLE_FIELDS for h in holes):
        raise ValueError("安装孔需要 x_mm、y_mm、diameter_mm 和 keepout_mm，最多 256 个")
    checked_holes(holes, board["width_mm"], board["height_mm"])
    if not isinstance(ports, list):
        raise ValueError("ports 必须为板边接口列表")
    for port in ports:
        if (not isinstance(port, dict) or set(port) != {"designator", "edge", "offset_mm"}
                or not isinstance(port["designator"], str) or not isinstance(port["edge"], str) or port["edge"] not in EDGES):
            raise ValueError("每个接口都需要位号、板边和沿边中心坐标")
        mm(port["offset_mm"], "offset_mm", positive=True)
    for n in [*board.values(), *(v for h in holes for v in h.values()), *(p["offset_mm"] for p in ports)]:
        if round(n, 2) != n:
            raise ValueError("机械试修仅接受精确到 0.01 mm 的目标，不能自动舍入")
    return data


def target(spec, plan, files):
    w, h, holes = board_geometry(spec, plan)
    placed = {p["designator"]: p for p in plan["placements"]}
    ports = []
    for conn in (spec.get("mechanical_and_stackup") or {}).get("edge_connectors") or []:
        ref = conn["designator"]
        edge = conn.get("edge", "top").lower()
        if edge not in EDGES or ref not in placed:
            raise ValueError(f"{ref} · 缺少可核实的接口和板边")
        ports.append({"designator": ref, "edge": edge,
                      "offset_mm": placed[ref]["y_mm" if edge in ("left", "right") else "x_mm"]})
    return {"format": FORMAT, "source": {"revision": inventory.revision(spec), "specSha256": files[SPEC],
                                         "placementSha256": files[PLAN]}, "newRevision": "",
            "board": {"width_mm": w, "height_mm": h}, "mounting_holes": holes, "ports": ports}


def shape(item):
    return {k: item[k] for k in ("board", "mounting_holes", "ports")}


def position(part):
    return {key: part[key] for key in ("x_mm", "y_mm", "rotation", "layer")}


def revision_record(source, report):
    return {"source": source, "changed": report["changes"],
            "movedPorts": [p["designator"] for p in report["movedPorts"]]}


def spans(root, plan, report, moves=()):
    previous = {p["designator"]: (p["before"]["x_mm"], p["before"]["y_mm"]) for p in report["movedPorts"]}
    if not previous:
        return []
    ports = set(previous)
    previous.update({p["des"]: (p["before"]["x"], p["before"]["y"]) for p in moves})
    return port_spans(plan, parse_protel2(root / "pre_eda.net")["nets"], ports, previous)


def may_change_edge(conn, part, board):
    """Use the built-in pose only when the original connector actually uses that pose."""
    if part["lcsc"] != "C165948" or conn.get("type", "").upper() not in ("USB-C", "TYPE-C"):
        return False
    edge = conn.get("edge", "top").lower()
    axis = "y_mm" if edge in ("left", "right") else "x_mm"
    pose = edge_pose({"edge": edge, axis: part[axis]}, board["width_mm"], board["height_mm"],
                     (part["w_mm"], part["h_mm"]))
    return pose == (part["x_mm"], part["y_mm"], part["rotation"] % 360)


def resolve_mounting(project, holes, width, height):
    """Discharge only the original incomplete requirement and only with all stated values."""
    request = project.get("pending_mounting")
    if not request or not holes:
        return
    if request["count"] is not None and len(holes) != request["count"]:
        raise ValueError(f"原需求指定 {request['count']} 个安装孔，目标给出了 {len(holes)} 个")
    corners = set()
    for index, row in enumerate(holes, 1):
        for key, label in (("diameter_mm", "孔径"), ("keepout_mm", "禁布半径")):
            value = request[key]
            if value is not None and row[key] != value:
                raise ValueError(f"H{index} · 原需求指定{label} {value:g} mm，请核实目标")
        x, y = row["x_mm"], row["y_mm"]
        dx, dy = min(x, width - x), min(y, height - y)
        inset = request["inset_mm"]
        if inset is not None:
            distances = [dx, dy] if request["corners"] else [min(dx, dy)]
            if any(abs(n - inset) > 1e-8 for n in distances):
                raise ValueError(f"H{index} · 原需求指定孔心边距 {inset:g} mm，请核实目标")
        if x != width / 2 and y != height / 2:
            corners.add((x < width / 2, y < height / 2))
    if request["corners"] and len(corners) != 4:
        raise ValueError("原需求指定四角布孔，请核实四个角各有一个安装孔")
    project["unresolved_requirements"] = [s for s in project.get("unresolved_requirements", [])
                                          if s != request["requirement"]]
    del project["pending_mounting"]


def project(spec, plan, files, desired, lock, report):
    """Derive exact changes. No user file is modified here."""
    errors = mechanical_issues(spec, plan)
    if errors:
        raise ValueError("原规格与布局不一致 · " + " / ".join(errors[:6]))
    base = target(spec, plan, files)
    if desired["source"] != base["source"]:
        raise ValueError("目标对应其他规格、布局或修订号，请从原稿重新导出 fit.json")
    old = base["source"]["revision"]
    new = desired["newRevision"]
    if [p["designator"] for p in base["ports"]] != [p["designator"] for p in desired["ports"]]:
        raise ValueError("接口位号和顺序必须与原稿一致，不允许新增或删除端口")
    report.update(before=shape(base), after=shape(desired), previousRevision=old, newRevision=new,
                  movedPorts=[], changes=[], conflicts=[], protected=[])
    changed = report["changes"]
    next_spec, next_plan = copy.deepcopy(spec), copy.deepcopy(plan)
    mech = next_spec["mechanical_and_stackup"]
    board = desired["board"]
    w, h = board["width_mm"], board["height_mm"]
    if board != base["board"]:
        if lock.get("board_outline"):
            raise ValueError("design_lock.json 已锁定板框，无法更改板框尺寸")
        mech.update(board)
        next_plan["board"].update(board)
        changed.append("board")
    if desired["mounting_holes"] != base["mounting_holes"]:
        if "mounting_holes" in lock:
            raise ValueError("design_lock.json 包含安装孔约束，不能覆盖")
        if any(set(row) - (HOLE_FIELDS | {"drill_mm", "dia_mm", "x", "y", "keepout_radius_mm",
                                        "keepout_dia_mm", "keepout_diameter_mm"}) for row in mech.get("mounting_holes", [])):
            raise ValueError("已有安装孔含额外属性，请核实并单独修改，不能丢弃原约束")
        mech["mounting_holes"] = next_plan["mounting_holes"] = desired["mounting_holes"]
        changed.append("mounting_holes")
    locked = {p["designator"].upper() for p in lock.get("locked_components", [])}
    placements = {p["designator"]: p for p in next_plan["placements"]}
    for conn, before, after in zip(mech.get("edge_connectors") or [], base["ports"], desired["ports"]):
        ref = conn["designator"]
        part = placements[ref]
        edge = after["edge"]
        normal = "width_mm" if edge in ("left", "right") else "height_mm"
        if before == after and (edge in ("left", "bottom") or board[normal] == base["board"][normal]):
            continue
        if (ref.upper() in locked or part.get("primitiveLock") or not part.get("lock") or conn.get("lock") is False
                or part.get("zone") != "EDGE_CONNECTOR"):
            raise ValueError(f"{ref} · 仅允许调整规格中的固定板边接口，不覆盖设计锁、图元锁或自定义器件")
        size = (part["w_mm"], part["h_mm"])
        axis = "y_mm" if edge in ("left", "right") else "x_mm"
        # Keep a nonstandard normal offset and orientation for a slide along the same edge.
        prior = position(part)
        if edge == before["edge"]:
            part[axis] = after["offset_mm"]
            if edge in ("top", "right"):
                key = "x_mm" if edge == "right" else "y_mm"
                part[key] = round(part[key] + board[normal] - base["board"][normal], 2)
        else:
            if not may_change_edge(conn, part, base["board"]):
                raise ValueError(f"{ref} · 自定义接口不可自动换边，请核对实际封装、方向和法向偏移")
            x, y, rot = edge_pose({"edge": edge, axis: after["offset_mm"]}, w, h, size)
            part.update(x_mm=x, y_mm=y, rotation=rot)
        conn.update(edge=edge, x_mm=part["x_mm"], y_mm=part["y_mm"], rotation=part["rotation"])
        report["movedPorts"].append({"designator": ref, "before": prior, "after": position(part)})
    if report["movedPorts"]:
        changed.append("ports")
    if not changed:
        if new and new != old:
            raise ValueError("机械尺寸未改变，不能只改修订号")
        return next_spec, next_plan
    if not new or new.casefold() == old.casefold():
        raise ValueError("机械改版需要不同的 newRevision，例如 Rev B")
    project_info = next_spec["project"]
    project_info["revision"] = new
    if "rev" in project_info:
        project_info["rev"] = new
    project_info["mechanical_revision"] = revision_record(base["source"], report)
    if "board" in changed:
        project_info["assumptions"] = [s for s in project_info.get("assumptions", []) if not s.startswith("未指定板框尺寸，")]
    if "mounting_holes" in changed:
        resolve_mounting(project_info, desired["mounting_holes"], w, h)
        project_info["assumptions"] = [s for s in project_info.get("assumptions", []) if not s.startswith("安装孔禁布半径暂用")]
    errors = mechanical_issues(next_spec, next_plan)
    if errors:
        raise ValueError(" / ".join(errors))
    parts, holes, size = placement_trial.geometry(next_plan)
    conflicts = placement_trial.conflicts(parts, holes, size, 0.6 - 1e-9)
    report["conflicts"] = [list(row) for row in conflicts]
    report["holeConflicts"] = [
        {"designator": ref, "hole": f"H{i}"} for kind, ref, *_ in conflicts if kind == "mounting-hole"
        for i, item in enumerate(holes, 1) if hole_conflict(placement_trial.rectangle(parts[ref]), item, 0.6 - 1e-9)
    ]
    frozen = locked | {ref for ref, p in parts.items() if p.get("lock") or p.get("primitiveLock")}
    report["protected"] = sorted({ref for _, *refs in conflicts for ref in refs if ref in frozen})
    return next_spec, next_plan


def apply(root, path, prior, files, allowed_ports, report, save):
    """Only operate on a private draft copy with known source fingerprints."""
    if any(prior.get(k) != files.get(k) for k in set(prior) | set(files) if inventory.is_source(k)
           and k not in inventory.CONSTRAINTS):
        raise ValueError("原始规格、布局或图页已改变，先复核并重建为独立草案")
    spec, plan = (inventory.read_record(root / name) for name in (SPEC, PLAN))
    lock = inventory.read_record(root / "design_lock.json") if "design_lock.json" in files else {}
    desired = read_target(path)
    revised_spec, revised_plan = project(spec, plan, files, desired, lock, report)
    report["portSpans"] = spans(root, revised_plan, report)
    changed_ports = [row["designator"] for row in report["movedPorts"]]
    if sorted(allowed_ports) != sorted(changed_ports):
        if not changed_ports:
            raise ValueError("目标没有接口移动，请去掉 --move-port")
        raise ValueError("移动板边接口须逐个明确授权 · --move-port " + " ".join(changed_ports))
    if report["changes"]:
        save(root / SPEC, revised_spec)
        save(root / PLAN, revised_plan)


def confirm(root, path, report, inputs, moves=()):
    actual = inventory.snapshot(root)
    spec, plan = (inventory.read_record(root / name) for name in (SPEC, PLAN))
    desired = read_target(path)
    source = desired["source"]
    expected = target(spec, plan, actual)
    if (source != {"revision": report["previousRevision"], "specSha256": inputs[SPEC], "placementSha256": inputs[PLAN]}
            or report["after"] != shape(desired) or shape(expected) != shape(desired)
            or report["newRevision"] != desired["newRevision"]):
        raise ValueError("机械目标、原始依据与候选文件不符")
    if report["changes"]:
        if (inventory.revision(spec) != desired["newRevision"]
                or spec["project"].get("mechanical_revision") != revision_record(source, report)):
            raise ValueError("候选的机械改版依据或硬件版本与目标不符")
    elif inventory.revision(spec) != source["revision"]:
        raise ValueError("没有机械变化时不允许改变修订号")
    parts = {p["designator"]: p for p in plan["placements"]}
    if any(position(parts[row["designator"]]) != row["after"] for row in report["movedPorts"]):
        raise ValueError("候选接口位置、板面或方向与目标不符")
    if report["portSpans"] != spans(root, plan, report, moves):
        raise ValueError("接口网络的器件中心距与实际布局不符")
    # Mechanical-only edits must not touch the netlist, bill of materials or any schematic page.
    for name in inputs:
        if inventory.is_sheet(name) or name in inventory.EXPORTS:
            if actual.get(name) != inputs[name] and (inventory.is_sheet(name) or
                    inventory.recorded_bytes((root / name).read_bytes(), inputs[name]) is None):
                raise ValueError(f"机械改版不允许改变电路文件 · {name}")
    from draft_support.dxf_check import inspect

    return inspect((root / "board_mech.dxf").read_text(encoding="utf-8-sig"), spec, plan)


def describe(report):
    old, new = report["before"], report["after"]
    def dimensions(item):
        return f"{item['board']['width_mm']:g} × {item['board']['height_mm']:g} mm"

    rows = [f"板框 {dimensions(old)} → {dimensions(new)}"]
    for n in range(max(len(old["mounting_holes"]), len(new["mounting_holes"]))):
        def details(item):
            if n >= len(item["mounting_holes"]):
                return "无"
            h = item["mounting_holes"][n]
            return f"({h['x_mm']:g}, {h['y_mm']:g}) Ø{h['diameter_mm']:g} 禁布 R{h['keepout_mm']:g}"
        if details(old) != details(new):
            rows.append(f"H{n+1} · {details(old)} → {details(new)} mm")
    for port in report["movedPorts"]:
        def pose(item, point):
            edge = next(p["edge"] for p in item["ports"] if p["designator"] == port["designator"])
            face = {"top": "上边", "bottom": "下边", "left": "左边", "right": "右边"}[edge]
            return f"{face} ({point['x_mm']:g}, {point['y_mm']:g}) {point['rotation']:g}°"
        rows.append(f"{port['designator']} · {pose(old, port['before'])} → {pose(new, port['after'])}")
    for item in report.get("holeConflicts", []):
        rows.append(f"避让前 · {item['designator']} 与 {item['hole']} 禁布区间距不足 0.6 mm")
    for kind, *refs in report.get("conflicts", []):
        if kind != "mounting-hole":
            reason = "超出板框" if kind == "outside" else "同面器件间距不足"
            rows.append(f"避让前 · {'、'.join(refs)} · {reason}")
    if report.get("protected"):
        rows.append("避让时需保持锁定 · " + "、".join(report["protected"]))
    rows.extend(span_label(item) for item in report.get("portSpans", []))
    if report["movedPorts"]:
        rows.append("中心距只统计连接两个器件的网络。请在可编辑工程复核走线、保护器件位置、回流路径和实际开窗。")
    return rows
