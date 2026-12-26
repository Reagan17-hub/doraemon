"""Layer-aware, measured straight copper paths. No inferred connections through pours or parts."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from heapq import heappop, heappush
import math


# Native pad/via coordinates are stored to .001 mm. Track endpoints retain finer precision.
# Never apply this tolerance between two wire ends: a small gap is still a gap.
TERMINAL_MM = .0011
GRID = 10_000_000  # quantise only to suppress floating point noise in line intersections
# Compare cumulative lengths at 1e-10 mm. Keep 15 guard digits in integer
# square roots so even long runs of split edges stay well below one rank unit.
RANK_UNIT = 10**15
TICKS_PER_GRID = 10**10 * RANK_UNIT // GRID
PATH_KEYS = ("path:", "hops:")


class Unmeasurable(ValueError):
    """The named geometry cannot be proven from the available copper."""


def require(ok, why):
    if not ok:
        raise Unmeasurable(why)


def xy(row, suffix=""):
    return tuple(round(row[axis + suffix + "_mm"] * GRID) for axis in "xy")


def point(node):
    return [v / GRID for v in node[1:]]


def vector(a, b):
    return b[0] - a[0], b[1] - a[1]


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def contains(a, b, p):
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def _grid_point(a, u, num, den):
    # Round the exact absolute coordinate so half-grid ties use the same
    # even neighbour from either end, and near ties stay on the correct side.
    return tuple(round(Fraction(a[i] * den + u[i] * num, den)) for i in (0, 1))


def intersections(a, b, c, d):
    """Exact integer orientation for T junctions, crossings and collinear overlap."""
    u, v, w = vector(a, b), vector(c, d), vector(a, c)
    den = cross(u, v)
    if not den:
        if not cross(w, u):
            for p in {a, b, c, d}:
                if contains(a, b, p) and contains(c, d, p):
                    yield p
        return
    s, t = cross(w, v), cross(w, u)
    lo, hi = sorted((0, den))
    if lo <= s <= hi and lo <= t <= hi:
        yield _grid_point(a, u, s, den)


def project(a, b, p):
    u, v = vector(a, b), vector(a, p)
    den = u[0]**2 + u[1]**2
    num = min(den, max(0, u[0]*v[0] + u[1]*v[1]))
    return _grid_point(a, u, num, den)


def parse_pair(spec, pads):
    names = spec.split("/")
    if len(names) < 2 or len(names) % 2 or len(set(names)) != len(names):
        raise ValueError(f"Specify distinct pad pairs, e.g. U1.3/R3.1/R3.2/J1.3 ({spec})")
    if any(name not in pads for name in names):
        raise ValueError(f"Unknown pad in {spec}")
    terminals = defaultdict(set)
    if len(names) > 2:
        for name, pad in pads.items():
            terminals[pad["ref"]].add(name)
    for i in range(0, len(names), 2):
        a, b = (pads[names[i+j]] for j in (0, 1))
        if not a["net"] or a["net"] != b["net"]:
            raise ValueError(f"Both pads of each leg must be on one named net in {spec}")
        if i:
            prev = pads[names[i-1]]
            if terminals[a["ref"]] != {names[i-1], names[i]} or a["net"] == prev["net"]:
                raise ValueError(f"Name both terminals of the same series part across different nets in {spec}")
    return names


@dataclass(frozen=True)
class Step:
    start: tuple
    end: tuple
    index: int | None
    length: float
    transition: str
    length_ticks: int


class NetGraph:
    """One same-net centre-line graph. Coordinates are local to a copper layer."""

    def __init__(self, layout, net):
        self.net = net
        self.data = layout.data
        self.pads = layout.pads
        self.layers = layout.layers
        self.links = defaultdict(list)
        self.terminals = defaultdict(set)
        self.contacts = defaultdict(set)
        self.segments = {}
        self.by_layer = defaultdict(list)
        self.cuts = {}
        self.tests = 0
        for i, track in enumerate(self.data["tracks"]):
            if track["net"] != net:
                continue
            a, b = xy(track, "1"), xy(track, "2")
            require(a != b, f"Sub-resolution track on {net}")
            self.segments[i] = (a, b)
            self.cuts[i] = {a, b}
            layer = track["layer"]
            self.by_layer[layer].append((min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1]), i))
        require(self.segments, f"No explicit tracks for {net}")
        for entries in self.by_layer.values():
            entries.sort()
            self.split_junctions(entries)
        for name, pad in self.pads.items():
            if pad["net"] != net:
                continue
            through = pad["layer"] == 12
            if through and not pad["hole_mil"]:
                continue
            self.attach(name, xy(pad), self.layers if through else [pad["layer"]], "through-pad" if through else "")
        for row in self.data["vias"]:
            if row["net"] == net:
                require(type(row.get("type")) is int and row["type"] == 0, f"Unknown via span on {net}")
                self.attach(None, xy(row), self.layers, "via")
        for i, cuts in self.cuts.items():
            t = self.data["tracks"][i]
            pts = [(t["layer"], *p) for p in sorted(cuts)]
            for a, b in zip(pts, pts[1:]):
                self.connect(a, b, i, math.dist(a[1:], b[1:]) / GRID)

    def budget(self, count):
        self.tests += count
        require(self.tests <= 3_000_000, f"Too many potential intersections on {self.net}. Inspect in EDA.")

    def split_junctions(self, entries):
        active = []
        for x, hi, lo_y, hi_y, i in entries:
            self.budget(len(active))
            active = [item for item in active if item[1] >= x]
            for _, _, y0, y1, j in active:
                if y1 >= lo_y and y0 <= hi_y:
                    for p in intersections(*self.segments[i], *self.segments[j]):
                        self.cuts[i].add(p)
                        self.cuts[j].add(p)
            active.append((x, hi, lo_y, hi_y, i))

    def connect(self, a, b, index, length, transition=""):
        dx, dy = vector(a[1:], b[1:])
        ticks = 0 if transition else math.isqrt((dx*dx + dy*dy) * TICKS_PER_GRID**2)
        self.links[a].append(Step(a, b, index, length, transition, ticks))
        self.links[b].append(Step(b, a, index, length, transition, ticks))

    def attach(self, name, pos, layers, kind):
        # Terminals join only an explicitly drawn centre line per layer. Never
        # form an in-plane shortcut by jumping between nearby unconnected nodes.
        nodes = []
        tol = round(TERMINAL_MM * GRID)
        for layer in layers:
            close = defaultdict(list)
            entries = self.by_layer[layer]
            self.budget(len(entries))
            for xl, xh, yl, yh, i in entries:
                if xl > pos[0] + tol:
                    break
                if xh < pos[0] - tol or yl > pos[1] + tol or yh < pos[1] - tol:
                    continue
                a, b = self.segments[i]
                q = min((a, b), key=lambda t: math.dist(pos, t))
                if math.dist(pos, q) > tol:
                    q = project(a, b, pos)
                if math.dist(pos, q) <= tol:
                    close[q].append(i)
            if not close:
                continue
            require(len(close) == 1, f"Ambiguous centre line at {name or kind} on {self.net}")
            q, = close
            for i in close[q]:
                self.cuts[i].add(q)
            node = (layer, *q)
            nodes.append(node)
            self.contacts[node].add(name or kind)
            if name:
                self.terminals[name].add(node)
        if kind:
            for k, a in enumerate(nodes):
                for b in nodes[k+1:]:
                    self.connect(a, b, None, 0., kind)

    def walk(self, a, b):
        """Shortest lateral route, then fewest transitions. No fictitious pad or via length."""
        start, end = self.terminals[a], self.terminals[b]
        require(start and end, f"No explicit trace at {a if not start else b}")
        require(not start.intersection(end), f"Coincident terminals {a}/{b}")
        costs = {node: (0, 0, 0) for node in start}
        prev, todo = {}, []
        for node in sorted(start):
            heappush(todo, (costs[node], node))
        while todo:
            current, node = heappop(todo)
            if costs.get(node) != current:
                continue
            if node in end:
                path = []
                while node not in start:
                    edge = prev[node]
                    path.append(edge)
                    node = edge.start
                return path[::-1]
            _, switches, ticks = current
            for step in sorted(self.links[node], key=lambda e: (e.end, e.index is None)):
                # Round only the ranking key. Extend the path with its full sum.
                total = ticks + step.length_ticks
                rank = (total + RANK_UNIT // 2) // RANK_UNIT
                cost = rank, switches + bool(step.transition), total
                if step.end not in costs or cost < costs[step.end]:
                    costs[step.end], prev[step.end] = cost, step
                    heappush(todo, (cost, step.end))
        raise Unmeasurable(f"No centre-line path {a}/{b} on {self.net}. Check planes, pad contact or open wires.")


def measure(layout, spec, graphs):
    names = parse_pair(spec, layout.pads)
    legs = []
    for a, b in zip(names[::2], names[1::2]):
        net = layout.pads[a]["net"]
        if net not in graphs:
            graphs[net] = NetGraph(layout, net)
        steps = graphs[net].walk(a, b)
        segments, transitions = [], []
        for step in steps:
            if step.transition:
                transitions.append({"kind": step.transition, "fromLayer": step.start[0],
                                    "toLayer": step.end[0], "at": point(step.start)})
            else:
                track = layout.data["tracks"][step.index]
                segments.append({"track": step.index, "layer": step.start[0], "widthMm": track["width_mm"],
                                 "start": point(step.start), "end": point(step.end)})
        require(segments, f"No measurable wire on {a}/{b}")
        length = math.fsum(step.length for step in steps)
        span = math.dist(xy(layout.pads[a]), xy(layout.pads[b])) / GRID
        legs.append({"from": a, "to": b, "net": net, "lengthMm": length, "spanMm": round(span, 6),
                     "segments": segments, "transitions": transitions,
                     "sameNetPour": any(p["net"] == net for p in layout.data["pours"])})
    return {"lengthMm": math.fsum(leg["lengthMm"] for leg in legs),
            "switches": sum(len(leg["transitions"]) for leg in legs), "legs": legs}
