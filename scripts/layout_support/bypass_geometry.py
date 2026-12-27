"""Measure a pair of explicit L1 leads and guard the neighbours of a translated part."""

from __future__ import annotations

import math
from collections import defaultdict

from layout_compare import point

from .paths import GRID, NetGraph, intersections, require, xy
from .plane_binding import distance, smd_readback
from .shorten import line

TICK = 25400  # .1 mil, in GRID units
MIL = TICK * 10


def origin(part):
    result = tuple(round(x / 0.00254) for x in point(part))
    require(
        all(abs(v * 0.00254 - x) <= 0.00050001 for v, x in zip(result, point(part))),
        "Expected a part on the editor's .1 mil grid",
    )
    return result


def grid(pt):
    return tuple(round(v * GRID) for v in pt)


def mm(pt):
    return [v / GRID for v in pt]


def shift(pt, delta):
    return tuple(a + b for a, b in zip(pt, delta))


def leads(layout, names, *, exact=False):
    """An IC pad may also feed the board. Nothing else may depend on a removed segment."""
    paths, rows, widths, indices = [], [], [], set()
    for seq, (a, b) in enumerate((names[:2], names[2:])):
        net = layout.pads[a]["net"]
        graph = NetGraph(layout, net)
        walk = graph.walk(a, b)
        require(1 <= len(walk) <= 24, "Expected 1 to 24 segments on " + net)
        nodes = [walk[0].start] + [s.end for s in walk]
        require(
            all(
                not s.transition
                and s.start[0] == 1
                and s.end[0] == 1
                and {s.start[1:], s.end[1:]} == set(graph.segments[s.index])
                for s in walk
            ),
            "No vias, partial segments or interior taps on " + net,
        )
        require(
            all(len(graph.links[n]) == 2 and not graph.contacts[n] for n in nodes[1:-1])
            and len(graph.links[nodes[0 if seq else -1]]) == 1
            and graph.contacts[nodes[0]] == {a}
            and graph.contacts[nodes[-1]] == {b},
            "Branch or shared contact on " + net,
        )
        segments = [layout.data["tracks"][s.index] for s in walk]
        w = segments[0]["width_mm"]
        require(
            all(not t["primitiveLock"] and (t["width_mm"] == w if exact else abs(t["width_mm"] - w) < 1e-9)
                for t in segments),
            "Each lead must be unlocked and have a constant width on " + net,
        )
        paths.append(tuple(n[1:] for n in nodes))
        widths.append(w if exact else round(w, 9))
        indices.update(s.index for s in walk)
        rows.extend(segments)
    require(len(rows) == len(indices), "Repeated lead segment")
    fixed = [t for i, t in enumerate(layout.data["tracks"]) if i not in indices]
    return paths, widths, rows, fixed


def segments(paths, nets, widths):
    return [line(1, net, w, a, b) for pts, net, w in zip(paths, nets, widths) for a, b in zip(pts, pts[1:])]


def pads(layout, plane, names):
    require(plane.top_lands.keys() == layout.pads.keys(), "Missing registered Gerber pad flashes")
    for name in names:
        require(
            smd_readback(layout.pads[name], plane.top_lands[name]),
            "Need axis-aligned rectangular SMD pads matching the top Gerber at " + name,
        )
    return plane.top_lands


def moved_lands(lands, names, delta):
    result = dict(lands)
    for name in names[1:3]:
        p, aperture = lands[name]
        result[name] = (tuple(mm(shift(grid(p), delta))), aperture)
    return result


def box(land):
    (x, y), (_, w, h) = land
    return x - w / 2, y - h / 2, x + w / 2, y + h / 2


def hull(boxes):
    return tuple(fn(values) for fn, values in zip((min, min, max, max), zip(*boxes)))


def gap(a, b):
    return math.hypot(max(0, a[0] - b[2], b[0] - a[2]), max(0, a[1] - b[3], b[1] - a[3]))


def point_gap(p, rect):
    return gap((*p, *p), rect)


def line_box(a, b, rect):
    """Distance to a filled rectangle, not just its centre or four corners."""
    x, y, u, v = rect
    corners = [(x, y), (x, v), (u, v), (u, y)]
    best = min(point_gap(a, rect), point_gap(b, rect))
    if not best:
        return 0.0
    ga, gb = grid(a), grid(b)
    for p, q in zip(corners, corners[1:] + corners[:1]):
        if any(intersections(ga, gb, grid(p), grid(q))):
            return 0.0
        best = min(best, distance(p, a, b))
    return best


def line_gap(a, b, c, d):
    if any(intersections(grid(a), grid(b), grid(c), grid(d))):
        return 0.0
    return min(distance(a, c, d), distance(b, c, d), distance(c, a, b), distance(d, a, b))


def rectangle(layout):
    paths = layout.evidence["outline_mil"]
    require(len(paths) == 1, "One rectangular board required")
    path = paths[0]
    require(
        len(path) == 11 and path[2] == "L" and path[:2] == path[-2:],
        "One axis-aligned board outline required",
    )
    coords = path[:2] + path[3:]
    coords = [(x * 0.0254, y * 0.0254) for x, y in zip(coords[::2], coords[1::2])]
    require(
        len(set(coords)) == 4 and all((p[0] == q[0]) != (p[1] == q[1]) for p, q in zip(coords, coords[1:])),
        "Irregular board outline",
    )
    return hull([(*p, *p) for p in coords])


def inset(rect, limits):
    return min(rect[0] - limits[0], rect[1] - limits[1], limits[2] - rect[2], limits[3] - rect[3])


def ray(a, b, anchor):
    p = b if a == anchor else a
    return p[0] - anchor[0], p[1] - anchor[1]


class Neighbours:
    """Conservative local geometry. IC fan-out can stay, never use a shared part lead."""

    def __init__(self, layout, names, lands, fixed):
        self.names = names
        self.outline = rectangle(layout)
        self.nets = [layout.pads[n]["net"] for n in names[::2]]
        self.traces = [
            (mm(xy(t, "1")), mm(xy(t, "2")), t["width_mm"] / 2, t["net"]) for t in fixed if t["layer"] == 1
        ]
        self.vias = [(point(v), v["diameter_mil"] * 0.0127, v["net"]) for v in layout.data["vias"]]
        self.pad_nets = {k: p["net"] for k, p in layout.pads.items()}
        groups = defaultdict(list)
        for k, pad in layout.pads.items():
            if k not in names[1:3]:
                groups[pad["ref"]].append(box(lands[k]))
        self.groups = {k: hull(b) for k, b in groups.items()}

    def check(self, paths, widths, lands):
        """Reject even off-centre same-net contacts. Changing one could disconnect a tap."""
        names = self.names
        boxes = {k: box(v) for k, v in lands.items()}
        end = [mm(paths[0][0]), mm(paths[1][-1])]
        cap = hull([boxes[k] for k in names[1:3]])
        pitch = min(gap(cap, group) for group in self.groups.values())
        closest = inset(cap, self.outline)
        taps = []

        def update(d, shared=False):
            nonlocal closest
            closest = min(closest, d)
            if shared and d <= 0.002:
                taps.append("Possible shared copper outside the IC terminal")

        # Check the entire moved pad envelope, including the space between lands.
        for name in names[1:3]:
            rect = boxes[name]
            net = self.pad_nets[name]
            for k, other in boxes.items():
                if k != name:
                    update(gap(rect, other), net == self.pad_nets[k])
            for p, r, other in self.vias:
                update(point_gap(p, rect) - r, net == other)
            for a, b, r, other in self.traces:
                update(line_box(a, b, rect) - r, net == other)
        for p, r, _ in self.vias:
            update(point_gap(p, cap) - r)
        for a, b, r, _ in self.traces:
            update(line_box(a, b, cap) - r)
        measured = []
        for i, pts in enumerate(paths):
            path = [mm(p) for p in pts]
            net, r, anchor = self.nets[i], widths[i] / 2, end[i]
            pins = names[2 * i : 2 * i + 2]
            for j, (a, b) in enumerate(zip(path, path[1:])):
                update(min(inset((*p, *p), self.outline) for p in (a, b)) - r)
                for k, rect in boxes.items():
                    if k not in pins:
                        update(line_box(a, b, rect) - r, net == self.pad_nets[k])
                for p, radius, other in self.vias:
                    update(distance(p, a, b) - radius - r, other == net)
                for c, d, radius, other in self.traces:
                    if net == other and anchor in (a, b) and anchor in (c, d):
                        u, v = ray(a, b, anchor), ray(c, d, anchor)
                        if u[0] * v[0] + u[1] * v[1] <= 0:
                            continue
                    update(line_gap(a, b, c, d) - radius - r, other == net)
                for k, m, c, d, radius in measured:
                    if k != i:
                        update(line_gap(a, b, c, d) - radius - r)
                    elif j > m + 1 and line_gap(a, b, c, d) <= radius + r + 0.002:
                        taps.append("Lead curls back into its own copper")
                measured.append((i, j, a, b, r))
        return pitch, closest, sorted(set(taps))
