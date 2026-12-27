"""Account for the entire routed tree on each side of a declared series path."""

from __future__ import annotations

import math
from collections import deque

from layout_compare import trace_coordinate

from .paths import GRID, NetGraph, parse_pair, point, require, xy


def _location(node):
    return {"layer": node[0], "at": point(node)}


def _tree(layout, net, editing):
    require(not any(p["net"] == net for p in layout.data["pours"]), f"Same-net pour on {net}")
    free = getattr(layout, "evidence", {}).get("freePads")
    require(
        isinstance(free, list) and all(isinstance(p.get("net"), str) and p["net"] != net for p in free),
        f"Check free pads on {net}",
    )
    # Never let rounding heal a gap, straighten a kink or move an endpoint on an edited leg.
    observed = {}
    for t in layout.data["tracks"]:
        if t["net"] != net:
            continue
        for end in ("1", "2"):
            pos = xy(t, end)
            raw = tuple(trace_coordinate(t[axis + end + "_mm"]) for axis in "xy")
            if editing:
                require(
                    raw == tuple(v / GRID for v in pos),
                    f"Off-grid trace coordinate on {net}. Review exact endpoints",
                )
            require(observed.setdefault((t["layer"], pos), raw) == raw, f"Sub-grid gap on {net}")
    g = NetGraph(layout, net)
    pads = {k for k, p in layout.pads.items() if p["net"] == net}
    missing = pads - g.terminals.keys()
    require(not missing, f"No centre-line contact on {net}: {', '.join(sorted(missing))}")
    require(all(len(names) == 1 for names in g.contacts.values()), f"Coincident contacts on {net}")
    # NetGraph connects all contacted layers of a through hole. A detached
    # via or one with only a single known contact has no traceable transition.
    vias = sum(v["net"] == net for v in layout.data["vias"])
    require(sum("via" in names for names in g.contacts.values()) == 2 * vias, f"Check via contacts on {net}")
    # Count multiedges too. Collinear overlaps create parallel edges after
    # splitting and cannot be hidden by selecting just one shortest route.
    seen = set()
    todo = [next(iter(g.links))]
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            todo.extend(e.end for e in g.links[n])
    require(len(seen) == len(g.links), f"Disconnected copper on {net}")
    require(sum(map(len, g.links.values())) == 2 * (len(seen) - 1), f"Loop or overlap on {net}")
    return g


def _geometry(graph, steps):
    segments, transitions = [], []
    for s in steps:
        if s.transition:
            transitions.append(
                {"kind": s.transition, "fromLayer": s.start[0], "toLayer": s.end[0], "at": point(s.start)}
            )
        else:
            track = graph.data["tracks"][s.index]
            segments.append(
                {
                    "track": s.index,
                    "layer": s.start[0],
                    "widthMm": track["width_mm"],
                    "start": point(s.start),
                    "end": point(s.end),
                }
            )
    return segments, transitions


def _branches(g, spine):
    """Orient each side edge once. Reconstruct shared prefixes only for leaf measurements."""
    trunk = set(spine)
    queue = deque(e for n in spine for e in sorted(g.links[n], key=lambda s: s.end) if e.end not in trunk)
    parent, stubs = {}, []
    while queue:
        edge = queue.popleft()
        tip = edge.end
        parent[tip] = edge
        if len(g.links[tip]) > 1:
            queue.extend(e for e in sorted(g.links[tip], key=lambda s: s.end) if e.end != edge.start)
            continue
        steps, root = [], tip
        while root not in trunk:
            steps.append(parent[root])
            root = parent[root].start
        g.budget(len(steps))
        pads = sorted(g.contacts.get(tip, set()) - {"via"})
        stubs.append(
            {
                "root": _location(root),
                "tip": _location(tip),
                "pads": pads,
                "dangling": not pads,
                "lengthMm": math.fsum(e.length for e in steps),
                "switches": sum(bool(e.transition) for e in steps),
                "points": [_location(root), *(_location(e.end) for e in reversed(steps))],
            }
        )
    return parent.values(), stubs


def _leg(g, a, b):
    path = g.walk(a, b)
    segments, transitions = _geometry(g, path)
    require(segments, f"No measurable wire on {a}/{b}")
    spine = [path[0].start, *(e.end for e in path)]
    branches, stubs = _branches(g, spine)
    side, changes = _geometry(g, branches)
    pads = {k: [_location(n) for n in sorted(g.terminals[k])] for k in sorted(g.terminals)}
    extra = pads.keys() - {a, b}
    trunk = set(spine)
    inline = {k for k in extra if trunk.intersection(g.terminals[k])}
    return {
        "from": a,
        "to": b,
        "net": g.net,
        "sameNetPour": False,
        "lengthMm": math.fsum(e.length for e in path),
        "switches": len(transitions),
        "spanMm": round(math.dist(xy(g.pads[a]), xy(g.pads[b])) / GRID, 6),
        "segments": segments,
        "transitions": transitions,
        "padLocations": pads,
        "inlinePads": sorted(inline),
        "branchPads": sorted(extra - inline),
        "branchSegments": side,
        "branchTransitions": changes,
        "branchSwitches": len(changes),
        "branchMm": math.fsum(e.length for e in branches),
        "stubs": stubs,
        "stubCount": len(stubs),
        "danglingCount": sum(s["dangling"] for s in stubs),
        "longestStubMm": max((s["lengthMm"] for s in stubs), default=0.0),
    }


def audit(layout, spec, *, editing=False):
    """Report geometric branches from an explicit main path, without inferring direction or function."""
    require(isinstance(spec, str), "Supply a pad path")
    names = parse_pair(spec, layout.pads)
    nets = [layout.pads[n]["net"] for n in names[::2]]
    require(len(set(nets)) == len(nets), "A series path cannot revisit a net")
    pairs = zip(nets, names[::2], names[1::2], strict=True)
    legs = [_leg(_tree(layout, net, editing), a, b) for net, a, b in pairs]
    result = {
        "pair": spec,
        "legs": legs,
        "longestStubMm": max(leg["longestStubMm"] for leg in legs),
        "limits": [
            "Planar centre lines only. Excludes component internals and vertical barrel lengths.",
            "Leaf lengths share upstream branches. Only branchMm counts each side segment once.",
            "The declared path sets the endpoints. Confirm source, loads and signal integrity separately.",
        ],
    }
    for key in ("lengthMm", "branchMm"):
        result[key] = math.fsum(leg[key] for leg in legs)
    for key in ("switches", "branchSwitches", "stubCount", "danglingCount"):
        result[key] = sum(leg[key] for leg in legs)
    for key in ("inlinePads", "branchPads"):
        result[key] = sorted(k for leg in legs for k in leg[key])
    return result
