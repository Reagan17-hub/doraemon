"""Independent v4 file checks for scoped trials on closed project copies."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
from pathlib import Path

from eprj3_inspector import _read_document
from layout_compare import canonical, decode, digest, named, number, require
from .shorten import exact_key, track_key


def native_line(v, key=track_key):
    # The native file stores mils. Use the same orientation-independent key
    # as the reopened capture, keeping the lock, layer, net and width.
    require(type(v["locked"]) is bool and type(v["layerId"]) is int, "Uncertain native trace metadata")
    return key(dict(x1_mm=v["startX"]*.0254, y1_mm=v["startY"]*.0254,
                          x2_mm=v["endX"]*.0254, y2_mm=v["endY"]*.0254,
                          width_mm=v["width"]*.0254, net=v["netName"], layer=v["layerId"],
                          primitiveLock=v["locked"]))


def check_vias(rows, snapshot):
    """Only NORMAL through vias have a verified file-to-API type mapping."""
    native = []
    for v in rows:
        require(isinstance(v, dict) and v.get("viaType") == "NORMAL" and named(v.get("netName"))
                and type(v.get("locked")) is bool and all(number(v.get(k)) for k in
                ("centerX", "centerY", "holeDiameter", "viaDiameter"))
                and 0 < v["holeDiameter"] < v["viaDiameter"], "Invalid or unsupported native via")
        # Mirror snapshot_pcb.js toMm, including Math.round for negative coordinates.
        x, y = (math.floor(v[k] / 39.37007874 * 1000 + .5) / 1000 for k in ("centerX", "centerY"))
        native.append(((v["netName"], x, y, v["locked"]), v["holeDiameter"], v["viaDiameter"]))
    require(all(type(v.get("type")) is int and v["type"] == 0 for v in snapshot),
            "Unsupported via type in snapshot")
    expected = [((v["net"], v["x_mm"], v["y_mm"], v["primitiveLock"]), v["drill_mil"], v["diameter_mil"])
                for v in snapshot]
    # PulseLab B reads back 12.01/24.0199 mil as 12/24. Bound this observed API
    # discrepancy only. The exact dimensions, IDs and mask settings stay protected
    # in the native digest and cannot be reconstructed from the snapshot.
    require(len(native) == len(expected) and all(
        a == b and abs(hole - drill) <= .02 and abs(outer - diameter) <= .02
        for (a, hole, outer), (b, drill, diameter) in zip(sorted(native), sorted(expected))),
        "Native vias differ from snapshot")


def matches_component(raw, c):
    return (raw["attrs"]["Unique ID"] == c["uniqueId"] and raw["layerId"] == c["layer"]
            and raw["locked"] is c["primitiveLock"]
            and abs((raw["angle"] - c["rotation"] + 180) % 360 - 180) < .00001
            and all(abs(raw[a]*.0254 - c[a+"_mm"]) <= .0011 for a in "xy"))


def pour_key(net, layer, name, path, method, islands, rebuilt):
    # The capture can unwrap a single boundary. The native path is a list of rings.
    require(isinstance(path, list) and path and named(method), "Invalid native pour definition")
    rings = path if isinstance(path[0], list) else [path]
    return canonical([net, layer, name, rings, method.lower(), islands, rebuilt])


def has_fill(row):
    # Check for path data, including arcs and thermal spokes. Rebuilding can
    # change both the geometry and the IDs of the individual fill primitives.
    items = row.get("pourFill") if isinstance(row, dict) else None
    if not isinstance(items, list) or not items:
        return False
    for item in items:
        paths = item.get("path") if isinstance(item, dict) else None
        if not isinstance(paths, list) or not paths or not all(
                isinstance(p, list) and len(p) >= 4 and (number(p[0]) or p[0] in ("R", "CIRCLE"))
                and number(p[1]) and number(p[-1]) for p in paths):
            return False
    return True


def relative_record(typ, key, row, mobile, records):
    """Keep everything except a verified rigid translation of one part and its attributes."""
    if not mobile:
        return row
    uid = mobile["primitiveId"]
    if typ == "COMPONENT" and key == uid:
        require(row.get("locked") is False and not row.get("groupId") and not row.get("partitionId")
                and not row["attrs"].get("Reuse Block") and not row["attrs"].get("Group ID"),
                "Only an unlocked, ungrouped part can move")
        # Project file stores mils. The API reads to tenths, the snapshot to .001 mm.
        # Demand a unique .1 mil tick on both axes before normalising the position.
        for axis in "xy":
            tick = round(mobile[axis + "_mm"] / .00254)
            require(abs(row[axis] - tick / 10) < 1e-7
                    and abs(mobile[axis + "_mm"] - tick * .00254) <= .00050001,
                    "Part position differs from the recorded .1 mil grid")
        return dict(row, x=0, y=0)
    if typ == "ATTR" and row.get("parentId") == uid:
        if row.get("x") is None and row.get("y") is None:
            return row
        require(number(row.get("x")) and number(row.get("y")) and row.get("locked") is False,
                "Check part attribute lock and coordinates")
        item = records["COMPONENT", uid]
        return dict(row, **{k: round(row[k] - item[k], 7) for k in "xy"})
    return row


def check_saved_stack(records, layout):
    """Bind the saved Pro 4.1 layer order to the physical stack used for return-path review."""
    physical = {}
    copper = {}
    for (typ, key), row in records.items():
        if typ not in ("LAYER_PHYS", "LAYER"):
            continue
        kind, uid = json.loads(key)
        require(kind == typ and type(uid) is int, "Invalid saved layer key")
        if typ == "LAYER_PHYS":
            require(uid not in physical, "Duplicate physical layer")
            physical[uid] = row
        elif row.get("use") and row.get("layerType") in ("TOP", "BOTTOM", "SIGNAL", "PLANE"):
            require(uid == row["layerId"] and uid not in copper, "Ambiguous saved copper layer")
            copper[uid] = row["layerType"]
    layers = layout.evidence["stackup"]["layers"]
    require(copper == {l["layerId"]: l["layerType"] for l in layers if l["kind"] == "copper"}
            and len(physical) == len(layers) == len({l["layerId"] for l in layers})
            and all(l["layerId"] in physical and physical[l["layerId"]]["zIndex"] == l["zIndex"]
                    and number(physical[l["layerId"]]["thickness"])
                    and math.isclose(physical[l["layerId"]]["thickness"], l["thickness"], abs_tol=1e-8)
                    for l in layers), "Saved copper, thickness or layer order differs from snapshot")
    template = records.get(("RULE_TEMPLATE", "RULE_TEMPLATE"), {})
    require(named(template.get("name")) and template["name"] == layout.rules["current"]["name"],
            "Different saved rule template")


def check_native(index: Path, layout, info, *, translate=None, strict_lines=False, via_moves=(), four_layer=False):
    """Bind reopen evidence to native lines and pins. Fingerprint protected records.

    Only the PCB index clock, straight copper, document revision and rebuilt fill
    geometry may differ by default. A placement trial must independently check
    the exact destination of its single translated part and every pad flash.
    """
    records, embedded = {}, hashlib.sha256()
    mobile = None if translate is None else layout.parts[translate]
    moves = {m["id"]: m for m in via_moves}
    require(len(moves) == len(via_moves), "Duplicate return via change")
    copper_key = exact_key if strict_lines else track_key

    def collect(kind, uid, head, value):
        typ = head["type"]
        if kind != "PCB":
            # Document clocks need not survive a save. Keep library identities
            # and the payload of every embedded library record in file order.
            item = (kind, uid, typ, head.get("id"), value if typ != "DOCHEAD" else None)
            embedded.update((canonical(item) + "\n").encode("utf-8"))
        elif typ != "DOCHEAD":
            key = typ, head["id"]
            if typ == "POURED":
                link = json.loads(head["id"])
                require(isinstance(link, list) and len(link) == 2 and link[0] == typ and named(link[1]),
                        "Invalid native POURED link")
                key = typ, link[1]
            if value is None:
                records.pop(key, None)
            else:
                records[key] = value

    path = index.parent/info["pcbs"][0]
    uid, _, _ = _read_document(path, "PCB", {"SYMBOL": set(), "FOOTPRINT": set(), "DEVICE": {}},
                               observe=collect)
    require(uid == layout.evidence["pcbUuid"], "Native PCB UUID differs")
    if four_layer:
        check_saved_stack(records, layout)
    index_data = decode(index.read_bytes())
    entry = index_data["profile"]["pcbs"][uid]
    for key in ("updateTime", "version"):
        entry.pop(key, None)
    protected = []
    pads, parts, lines, pours, vias = {}, {}, Counter(), Counter(), []
    pair_pins = Counter()
    for (typ, key), row in sorted(records.items()):
        if mobile or strict_lines:
            require(typ not in ("X_NET", "X_NET_GROUP", "X_SIGNAL", "X_SIGNAL_GROUP"),
                    "Review native xNet constraints before changing placement or width")
        if typ == "POURED":
            require(("POUR", key) in records and has_fill(row), f"Orphaned or empty native fill for {key}")
            continue
        if typ == "LINE" and row["layerId"] in layout.layers:
            if strict_lines:
                # LINEs may be replaced, so their IDs cannot protect group metadata.
                ordinary = {"partitionId", "groupId", "zIndex", "netName", "layerId", "locked",
                            "startX", "startY", "endX", "endY", "width"}
                require(row.keys() <= ordinary and row.get("groupId", 0) == 0
                        and row.get("partitionId", "") == "" and row.get("zIndex", -1) == -1,
                        "Review grouped, partitioned or nonstandard native copper before edits")
            lines[native_line(row, copper_key)] += 1
            continue
        item = relative_record(typ, key, row, mobile, records)
        if typ == "VIA" and key in moves:
            move = moves.pop(key)
            x, y = (round(mm/.00254)/10 for mm in move["toMm"])
            require(row["centerX"] == x and row["centerY"] == y and row["locked"] is False
                    and row["netName"] == move["net"] and not row.get("unusedInnerLayers"),
                    "Check saved return via position, layers, net or lock")
            # Preserve the actual rows for the snapshot check. Only the two explicitly approved
            # coordinates are normalized in the comparison with the pre-move file.
            x, y = (round(mm/.00254)/10 for mm in move["fromMm"])
            item = dict(item, centerX=int(x) if x.is_integer() else x, centerY=int(y) if y.is_integer() else y)
        protected.append([typ, key, item])
        if typ == "NET" and row.get("differentialName"):
            label, net = json.loads(key)
            require(label == typ and named(net) and named(row["differentialName"])
                    and type(row.get("isPositiveNet")) is bool, "Invalid native pair member")
            pair_pins[row["differentialName"], net, row["isPositiveNet"]] += 1
        elif typ == "COMPONENT":
            parts[key] = row
        elif typ == "VIA":
            if four_layer:
                require(row.get("unusedInnerLayers") == [] and not row.get("partitionId")
                        and not row.get("groupId"), "Unsupported removed via land, partition or via group")
            vias.append(row)
        elif typ == "POUR":
            require(isinstance(row, dict) and isinstance(row.get("pourType"), dict), "Invalid native pour")
            pours[pour_key(row.get("netName"), row.get("layerId"), row.get("name", ""), row.get("path"),
                           row["pourType"].get("pourType"), row.get("keepIsland"), ("POURED", key) in records)] += 1
        elif typ == "PAD_NET" and row.get("padNet"):
            label, comp, pin, *_ = json.loads(key)
            require(label == typ and (comp, pin) not in pads, "Ambiguous native pad")
            pads[comp, pin] = row["padNet"]
    expected_pours = Counter(pour_key(p["net"], p["layer"], p.get("name", ""), p["boundary_mil"],
                                     p["fill"], p["preserveSilos"], p.get("rebuilt") is True)
                             for p in layout.data["pours"])
    require(pours == expected_pours, "Native pours or rebuilt fills differ from snapshot")
    require(not moves, "Missing saved return via")
    check_vias(vias, layout.data["vias"])
    require(lines == Counter(map(copper_key, layout.data["tracks"])), "Native copper differs from snapshot")
    require(len(parts) == len(layout.parts) and all(
        c["primitiveId"] in parts and matches_component(parts[c["primitiveId"]], c) for c in layout.parts.values()),
        "Native PCB placement or UID differs from snapshot")
    expected = {(layout.parts[p["ref"]]["primitiveId"], p["pin"]): p["net"]
                for p in layout.pads.values() if p["net"]}
    require(expected == pads, "Native pad nets differ from snapshot")
    expected_pairs = Counter((pair["name"], pair[member], positive)
                             for pair in layout.rules["differentialPairs"]
                             for member, positive in (("positiveNet", True), ("negativeNet", False)))
    require(pair_pins == expected_pairs, "Native differential pair or polarity differs from snapshot")
    return digest(canonical([index_data, protected, embedded.hexdigest()]).encode("utf-8"))
