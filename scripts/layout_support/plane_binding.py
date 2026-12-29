"""Bind the v4 snapshot, saved pour fills and same-session Gerber/drill export."""

from __future__ import annotations

import base64
import json
import math
from collections import Counter

from eprj3_inspector import _read_document
from layout_compare import angle as pad_angle
from layout_compare import canonical, digest, named, number, point, require

from . import plane_gerber as gb
from .plane_geometry import Plane, angle

PITCH = 0.00001  # 4.5 mm format
POS = 0.0011  # native snapshot terminals round to .001 mm


def sha(data):
    return digest(canonical(data).encode("utf8"))


def bind(snap, result):
    require(
        "planeExport" not in snap
        and result.get("ok") is True
        and result["pcbUuid"] == snap["layoutEvidence"]["pcbUuid"],
        "Mismatched PCB export",
    )
    archive = base64.b64decode(result["zip"], validate=True)
    return {
        **snap,
        "planeExport": dict(
            version=1, snapshotSha256=sha(snap), gerberSha256=digest(archive), pour=result["pour"]
        ),
    }, archive


def normal(fills):
    """The observed 4.1 file uses 10 mil steps here, unlike the mil pour boundary."""
    out = []
    for f in fills:
        width = f["strokeWidth"]
        require(type(f["fill"]) is bool and number(width) and 0 <= width < 1e4, "Invalid fill width")
        paths = f["path"]
        require(isinstance(paths, list) and paths, "Missing native fill path")
        if not isinstance(paths[0], list):
            paths = [paths]
        for path in paths:
            require(
                isinstance(path, list)
                and all(k in ("L", "ARC") or (number(k) and abs(k) < 1e6) for k in path),
                "Unknown fill command",
            )
        out.append(
            dict(
                fill=f["fill"],
                strokeWidth=round(width, 8),
                path=[[round(float(k), 8) if number(k) else k for k in path] for path in paths],
            )
        )
    return out


def native_plane(index, info, layout, plane, *, layer=2, pour=None):
    if pour is None:
        pour = layout.data["planeExport"]["pour"]
    records = {}

    def collect(kind, uid, head, value):
        typ = head["type"]
        if kind == "PCB" and typ in ("POUR", "POURED"):
            key = head["id"]
            if typ == "POURED":
                link = json.loads(key)
                require(isinstance(link, list) and len(link) == 2 and link[0] == typ, "Unknown fill link")
                key = link[1]
            if key == pour["id"]:
                records[typ] = value

    uid, _, _ = _read_document(
        index.parent / info["pcbs"][0],
        "PCB",
        {"SYMBOL": set(), "FOOTPRINT": set(), "DEVICE": {}},
        observe=collect,
    )
    require(
        uid == layout.evidence["pcbUuid"]
        and records.get("POUR")
        and records.get("POURED")
        and records["POUR"]["netName"] == pour["net"]
        and records["POUR"]["layerId"] == layer
        and normal(records["POURED"]["pourFill"]) == normal(pour["fills"]),
        "Saved native fill differs from the export",
    )
    mil = records["POUR"]["pourType"].get("fineness")
    require(
        number(mil) and abs(mil * 0.0254 - 2 * plane.strokes[0][2]) <= PITCH,
        "Saved pour fineness differs from exported rim width",
    )
    return sha(normal(pour["fills"]))


def primitives(path):
    require(len(path) >= 5, "Empty fill boundary")

    def coord(i):
        require(i + 1 < len(path) and number(path[i]) and number(path[i + 1]), "Missing fill coordinates")
        return path[i] * 0.254, path[i + 1] * 0.254

    a, i = coord(0), 2
    while i < len(path):
        degrees = 0.0
        if path[i] == "ARC":
            require(
                i + 1 < len(path) and number(path[i + 1]) and 0 < abs(path[i + 1]) <= 180.0001,
                "Unsupported native arc",
            )
            degrees = path[i + 1]
            i += 2
        elif path[i] == "L":
            i += 1
        b = coord(i)
        require(math.dist(a, b) > 1e-8, "Zero-length fill stroke")
        yield a, b, degrees
        a, i = b, i + 2


def on_stroke(p, stroke):
    a, b, _, c, sense = stroke
    if min(math.dist(a, p), math.dist(b, p)) < PITCH * 2:
        return True
    if c:
        return (
            abs(math.dist(c, p) - math.dist(c, a)) < PITCH * 3
            and (sense * (angle(p, c) - angle(a, c))) % math.tau
            < (sense * (angle(b, c) - angle(a, c))) % math.tau
        )
    return (
        abs(gb.cross(a, b, p)) <= PITCH * 2 * math.dist(a, b)
        and (p[0] - a[0]) * (p[0] - b[0]) + (p[1] - a[1]) * (p[1] - b[1]) <= 0
    )


def rim_chords(ring, rim, cutpoints):
    """Check a full chord even if a retraced inner cut-in bisects it.

    The exporter can attach a bridge to the interior of a straight chord
    approximating an arc. Its junction is off the mathematical arc. Remove
    that vertex for this correspondence test only, never from the artwork.
    """
    if not cutpoints:
        return ring
    keep = [p for p in ring[:-1] if p not in cutpoints or any(on_stroke(p, s) for s in rim)]
    require(len(keep) >= 3, "Missing uncut rim")
    kept = set(keep)
    start = ring.index(keep[0])
    pending = []
    a = keep[0]
    for b in ring[start+1:-1] + ring[:start+1]:
        if b not in kept:
            pending.append(b)
            continue
        last = 0
        for p in pending:
            reach = math.dist(a, p)
            require(last < reach < math.dist(a, b) and distance(p, a, b) <= 2 * PITCH,
                    "Inner cut-in left its chord")
            last = reach
        pending.clear()
        a = b
    return keep + [keep[0]]


def check_fill(pour, bottom):
    """Check the drawn rim and thermal spokes against native fill coordinates."""
    fills = normal(pour["fills"])
    require(
        fills
        and fills[0]["fill"]
        and not any(f["fill"] for f in fills[1:])
        and len(fills[0]["path"]) == len(bottom.rings),
        "Need a single solid, connected region",
    )
    cursor, rim = 0, []
    for fill in fills:
        for path in fill["path"]:
            strokes = []
            for a, b, degrees in primitives(path):
                require(cursor < len(bottom.strokes), "Missing outline stroke")
                item = bottom.strokes[cursor]
                start, end, r, c, sense = item
                require(
                    math.dist(a, start) < PITCH and math.dist(b, end) < PITCH and bool(c) == bool(degrees),
                    "Native fill and Gerber stroke differ",
                )
                if c:
                    sweep = math.degrees((sense * (angle(end, c) - angle(start, c))) % math.tau)
                    require(abs(degrees - sense * sweep) < 0.05, "Mismatched Gerber arc")
                if not fill["fill"]:
                    require(abs(fill["strokeWidth"] * 0.254 - 2 * r) <= PITCH, "Thermal width mismatch")
                cursor += 1
                strokes.append(item)
            if fill["fill"]:
                require(strokes[0][0] == strokes[-1][1], "Unclosed rim")
                rim.extend(strokes)
    require(
        cursor == len(bottom.strokes) and len({item[2] for item in rim}) == 1, "Unexpected fill strokes"
    )
    vertices = {x for ring in bottom.rings for x in ring}
    require(all(s[0] in vertices and s[1] in vertices for s in rim), "Missing fill vertices")
    for ring in bottom.rings:
        ring = rim_chords(ring, rim, bottom.cutpoints)
        for a, b in zip(ring, ring[1:]):
            # The observed export uses chords with at most 5 um of sagitta.
            # Endpoints alone would allow a chord across an entire void.
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            require(
                any(
                    on_stroke(a, s)
                    and on_stroke(b, s)
                    and (not s[3] or abs(math.dist(mid, s[3]) - math.dist(s[0], s[3])) <= 0.005 + 3 * PITCH)
                    for s in rim
                ),
                "Gerber region outside the native rim",
            )
    # check_fill has matched every subsequent stroke to an unfilled native path.
    return len(rim)


def check_boundary(path, bottom):
    """A closed, straight-sided boundary must enclose the entire solid region."""
    require(
        isinstance(path, list) and 9 <= len(path) <= 1025 and path[2] == "L",
        "Use a single straight-sided pour boundary",
    )
    coords = path[:2] + path[3:]
    require(
        len(coords) % 2 == 0 and all(number(i) and abs(i) < 1e7 for i in coords), "Invalid pour boundary"
    )
    grid = [
        (round(x * 0.0254 * gb.UNIT), round(y * 0.0254 * gb.UNIT))
        for x, y in zip(coords[::2], coords[1::2])
    ]
    rings = gb.uncut(grid)
    require(len(rings) == 1 and len(rings[0]) == len(grid), "Unexpected boundary cut-in")
    outer = rings[0]
    region = bottom.rings[0]
    require(gb.inside(region[0], outer), "Fill outside the saved pour boundary")
    require(
        all(gb.disjoint(a, b, p, q) for a, b in zip(region, region[1:]) for p, q in zip(outer, outer[1:])),
        "Fill crosses the saved pour boundary",
    )


def edge(a, b, width):
    return (round(width * gb.UNIT), *sorted((round(x * gb.UNIT), round(y * gb.UNIT)) for x, y in (a, b)))


def wire_matches(layout, top, bottom, outline):
    coords = layout.evidence["outline_mil"]
    require(len(coords) == 1 and len(coords[0]) == 11 and coords[0][2] == "L", "Use a simple rectangle")
    box = layout.data["board_outline"]
    a, b = box["min_x_mm"], box["min_y_mm"]
    x, y = box["max_x_mm"], box["max_y_mm"]
    pts = [(a, b), (a, y), (x, y), (x, b), (a, b)]
    ref = Counter(edge(p, q, 0) for p, q in zip(pts, pts[1:]))
    v = coords[0][:2] + coords[0][3:]
    require(all(number(k) for k in v), "Missing outline dimensions")
    native = [(0.0254 * i, 0.0254 * j) for i, j in zip(v[::2], v[1::2])]
    require(
        Counter(edge(p, q, 0) for p, q in zip(native, native[1:]))
        == Counter(edge(p, q, 0) for p, q, _ in outline.tracks)
        == ref,
        "Outline or export origin mismatch",
    )
    for layer, art in ((1, top), (2, bottom)):
        expected = Counter(
            edge((t["x1_mm"], t["y1_mm"]), (t["x2_mm"], t["y2_mm"]), t["width_mm"])
            for t in layout.data["tracks"]
            if t["layer"] == layer
        )
        require(
            expected == Counter(edge(*item) for item in art.tracks), f"L{layer} track geometry mismatch"
        )


def smd_readback(row, feature):
    """Reproduce the observed 4.1.126 pad readback, without relaxing hole or wire checks."""
    (x, y), (kind, w, h) = feature
    shape = row.get("shape_mil")
    if (row.get("layer") != 1 or row.get("hole_mil") or kind != "R" or not isinstance(shape, list)
            or len(shape) != 4 or shape[0] != "RECT" or not all(map(number, shape[1:]))
            or shape[3] != 0 or pad_angle(row) % 90):
        return False
    if pad_angle(row) % 180:
        w, h = h, w

    # getState_X/Y reports tenths of a mil, then snapshot_pcb rounds to .001 mm.
    # Check both dimensions as well. Never match to the nearest of several pads.
    def units(mm):
        return math.floor(mm / .00254 + .5)

    return (point(row) == tuple(math.floor(units(v) * 2.54 + .5) / 1000 for v in (x, y))
            and shape[1:3] == [units(w) / 10, units(h) / 10])


def register(rows, features, label, *, surface=False):
    # Index on a sparse grid. No nearest-neighbour guesses if more than one
    # hole, pad or via could be the same terminal.
    from collections import defaultdict

    pitch = .002 if surface else POS  # 0.05 mil + .0005 mm per axis
    bins = defaultdict(list)
    for i, (p, _) in enumerate(features):
        bins[math.floor(p[0] / pitch), math.floor(p[1] / pitch)].append(i)
    used, result = set(), []
    require(len(rows) == len(features), f"{label} count differs")
    for row in rows:
        p = point(row)
        x, y = (math.floor(k / pitch) for k in p)
        choices = [
            i
            for u in range(x - 1, x + 2)
            for v in range(y - 1, y + 2)
            for i in bins.get((u, v), ())
            if math.dist(p, features[i][0]) <= POS or (surface and smd_readback(row, features[i]))
        ]
        require(len(choices) == 1 and choices[0] not in used, f"Unregistered or ambiguous {label}")
        used.add(choices[0])
        result.append(features[choices[0]])
    return result


def distance(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    factor = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)
    t = min(1.0, max(0.0, factor))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def thermal_contacts(bottom, holes, targets, rim_count):
    """Recognise the four straight thermal spokes on PairLab's rectangular PTHs.

    A pad in a void, or just four lines near a hole, is insufficient. Require a
    continuous radial path from the plated land across each stroked rim and into
    the actual region. Do not credit unrelated tracks or a neighbouring pad.
    """
    rim, spokes = bottom.strokes[:rim_count], bottom.strokes[rim_count:]
    if not targets or len(spokes) != len(targets) * 4 or len(targets) > 128:
        return 0
    plane = Plane(bottom.rings, bottom.strokes, sorted(holes.items()))
    for p, land, drill in targets:
        voids = [ring for ring in bottom.rings[1:] if gb.inside(p, ring)]
        if len(voids) != 1 or not gb.inside(p, bottom.rings[0]) or land <= drill + 4 * PITCH:
            return 0
        sides = {tuple(sorted((a, b))) for a, b in zip(voids[0], voids[0][1:])}
        directions = set()
        for a, b, radius, arc, _ in spokes:
            if a != p:
                continue
            if arc or radius <= 4 * PITCH or (a[0] == b[0]) == (a[1] == b[1]):
                return 0
            axis = int(a[0] == b[0])
            sign = 1 if b[axis] > a[axis] else -1
            if math.dist(a, b) <= drill + radius:
                return 0
            # In 4.1.126 the spoke centreline stops at the near edge of the rim
            # stroke. Its round aperture must bridge from there to the filled side.
            hit = [
                (c, r) for c, d, r, centre, _ in rim
                if not centre and c[axis] == d[axis] and tuple(sorted((c, d))) in sides
                and min(c[1-axis], d[1-axis]) < p[1-axis] < max(c[1-axis], d[1-axis])
                and abs((c[axis] - b[axis]) * sign - r) <= 3 * PITCH
                and radius > r + 3 * PITCH and r > 3 * PITCH
            ]
            if len(hit) != 1:
                return 0
            c, edge_radius = hit[0]
            start, end = list(p), list(p)
            start[axis] += sign * (land + drill) / 2
            end[axis] = c[axis] + sign * edge_radius / 2
            if (not gb.inside(end, bottom.rings[0]) or any(gb.inside(end, ring) for ring in bottom.rings[1:])
                    or any(distance(q, p, end) <= size + PITCH for q, size in holes.items() if q != p)
                    or plane.segment(start, end, PITCH)[1]):
                return 0
            directions.add((axis, sign))
        if len(directions) != 4:
            return 0
    return len(targets)


def terminals(layout, reference, top, bottom, holes, via_subset, rim_count=None, details=None, lands=None):
    pads, vias = list(layout.pads.values()), layout.data["vias"]
    require(
        not layout.evidence["freePads"] and all(p["layer"] in (1, 12) for p in pads),
        "Only placed top and through-hole pads supported",
    )
    through = [p for p in pads if p["layer"] == 12]
    for pad in through:
        require(pad.get("hole_mil") and pad["hole_mil"][0] == "ROUND", "Only round PTH holes supported")
    matched = register(pads, top.pads, "top pad", surface=True)
    if lands is not None:
        lands.update(zip(layout.pads, matched))
    bottom_pads = register(through, bottom.pads, "bottom pad")
    require(Counter(top.vias) == Counter(bottom.vias), "Via flashes do not match")
    via_flashes = register(vias, bottom.vias, "via")
    all_holes = register(through + vias, list(holes.items()), "PTH drill")
    require(
        via_subset is None or dict(all_holes[len(through) :]) == via_subset, "Via drill subset mismatch"
    )
    anchors, targets = 0, []
    for i, (row, (centre, r)) in enumerate(zip(through + vias, all_holes)):
        via = i >= len(through)
        d = row["drill_mil"] if via else row["hole_mil"][1]
        require(number(d) and abs(d * 0.0254 - 2 * r) < 0.0006, "Drill size differs")
        p, (shape, w, h) = via_flashes[i - len(through)] if via else bottom_pads[i]
        require(math.dist(centre, p) <= PITCH and min(w, h) > 2 * r, "Drill and copper not aligned")
        if via:
            require(
                row.get("type") == 0 and shape == "C" and abs(w - row["diameter_mil"] * 0.0254) <= 0.0006,
                "Expected matching ordinary through via",
            )
        if row["net"] != reference:
            require(
                not gb.inside(p, bottom.rings[0]) or any(gb.inside(p, ring) for ring in bottom.rings[1:]),
                "Non-reference terminal inside the ground fill",
            )
        elif gb.inside(p, bottom.rings[0]) and not any(gb.inside(p, ring) for ring in bottom.rings[1:]):
            if all(distance(p, a, b) > r + PITCH for ring in bottom.rings for a, b in zip(ring, ring[1:])):
                anchors += 1
        if not via and row["net"] == reference and shape == "R" and centre == p:
            targets.append((p, min(w, h) / 2, r))
    if (not anchors and rim_count is not None and not vias
            and len(targets) == sum(p["net"] == reference for p in through)):
        anchors = thermal_contacts(bottom, holes, targets, rim_count)
        if anchors and details is not None:
            details["thermalAnchors"] = anchors
    require(anchors, "Cannot identify a reference annulus inside this pour")
    return anchors


def load_plane(layout, archive, reference):
    snap = layout.data
    link = snap.get("planeExport")
    require(
        isinstance(link, dict) and type(link.get("version")) is int and link["version"] == 1,
        "Use the paired snapshot and export from plane-trial",
    )
    require(
        link["gerberSha256"] == digest(archive)
        and link["snapshotSha256"] == sha({k: v for k, v in snap.items() if k != "planeExport"}),
        "Mixed Gerber and snapshot pair",
    )
    require(layout.layers == [1, 2] and len(snap["pours"]) == 1, "Use a two-layer board with one pour")
    fill, p = link["pour"], snap["pours"][0]
    require(
        named(fill["id"])
        and fill["net"] == p["net"] == reference
        and p["layer"] == 2
        and p["fill"] == "solid"
        and p["preserveSilos"] is False
        and p["rebuilt"] is True,
        "Need a rebuilt solid L2 ground pour without retained islands",
    )
    require(
        reference in layout.pinmap
        and all(t["layer"] == 1 or t["net"] == reference for t in snap["tracks"]),
        "Only reference traces allowed on bottom",
    )
    require(
        len(snap["tracks"]) <= 20000 and len(layout.pads) + len(snap["vias"]) <= 5000,
        "Board outside trial budget",
    )
    layers = gb.files(archive)
    top = gb.artwork(layers[gb.TOP], "TopLayer")
    bottom = gb.artwork(layers[gb.BOTTOM], "BottomLayer")
    outline = gb.artwork(layers[gb.OUTLINE], "BoardOutlineLayer")
    require(bottom.rings and bottom.strokes, "Missing plane artwork")
    rim_count = check_fill(fill, bottom)
    check_boundary(p["boundary_mil"], bottom)
    wire_matches(layout, top, bottom, outline)
    holes = gb.drills(layers[gb.PTH]) if gb.PTH in layers else {}
    via_only = gb.drills(layers[gb.VIA]) if gb.VIA in layers else None
    require(len(holes) * sum(map(len, bottom.rings)) <= 2_000_000, "Too many holes for plane review")
    details = {}
    plane = Plane(bottom.rings, bottom.strokes, sorted(holes.items()))
    anchors = terminals(layout, reference, top, bottom, holes, via_only, rim_count, details, plane.top_lands)
    reference_shape = dict(rings=plane.rings, strokes=plane.strokes, holes=plane.holes)
    checked = dict(
        gerberSha256=digest(archive),
        topTracks=len(top.tracks),
        bottomTracks=len(bottom.tracks),
        pads=len(top.pads),
        drillCount=len(holes),
        contourCount=len(bottom.rings),
        groundAnchors=anchors,
        **details,
        referenceSha256=sha([reference_shape, bottom.tracks, bottom.vias, bottom.pads]),
    )
    return plane, checked
