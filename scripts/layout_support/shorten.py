"""Generate two local 45-degree alternatives on an explicitly selected branch.

Planning is offline. No new vias, part moves, width changes or edits to protected
nets. The editor and a fresh readback decide whether a proposal survives.
"""
from __future__ import annotations

from collections import Counter
import math

from layout_compare import line_key

from .paths import GRID, NetGraph, intersections, parse_pair, point, require, xy


def track_key(t):
    ends = sorted((xy(t, "1"), xy(t, "2")))
    return (t["net"], t["layer"], t["primitiveLock"], round(t["width_mm"] * GRID), *ends)


def exact_key(t):
    """Retain sub-grid edits and locks independently of the path-finding grid."""
    return line_key(t), t["primitiveLock"]


def line(layer, net, width, a, b):
    return dict(layer=layer, net=net, width_mm=width, primitiveLock=False,
                x1_mm=a[0]/GRID, y1_mm=a[1]/GRID, x2_mm=b[0]/GRID, y2_mm=b[1]/GRID,
                length_mm=math.dist(a, b)/GRID)


def alternatives(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = min(abs(dx), abs(dy))
    da, db = (size if dx > 0 else -size), (size if dy > 0 else -size)
    if not size or abs(dx) == abs(dy):
        yield "direct", (a, b)
    else:
        yield "diagonal-first", (a, (a[0]+da, a[1]+db), b)
        yield "diagonal-last", (a, (b[0]-da, b[1]-db), b)


def crossings(layout, proposed):
    """Only prove literal same-layer crossings. Absence says nothing about clearance."""
    hits = []
    for j, added in enumerate(proposed):
        a, b = xy(added, "1"), xy(added, "2")
        for i, track in enumerate(layout.data["tracks"]):
            if track["layer"] != added["layer"] or track["net"] == added["net"]:
                continue
            pts = sorted(set(intersections(a, b, xy(track, "1"), xy(track, "2"))))
            for pt in pts:
                hits.append(dict(added=j, existing=i, layer=track["layer"], net=track["net"],
                                 pointMm=[n / GRID for n in pt]))
    return hits


def check_trial_net(layout, net):
    require(not any(p["net"] == net for p in layout.data["pours"]), "Selected net uses copper pours")
    require(not any(p.get("net") == net for p in layout.evidence["freePads"]), "Free pads on target net")
    require(not (layout.rules["differentialPairs"] or layout.rules["lengthGroups"] or layout.rules.get("padPairGroups")),
            "Check differential and matched-length constraints in EDA before any local trials")


def propose(layout, pair, graph=None):
    """Remove only one continuous unbranched interval, leaving all taps connected."""
    names = parse_pair(pair, layout.pads)
    require(len(names) == 2, "Select one same-net pad pair for a trial")
    a, b = names
    p, q = layout.pads[a], layout.pads[b]
    net, layer = p["net"], p["layer"]
    require(layer in (1, 2) and q["layer"] == layer and not p["hole_mil"] and not q["hole_mil"],
            "A local trial needs two surface pads on the same outer layer")
    check_trial_net(layout, net)
    graph = graph or NetGraph(layout, net)
    require(graph.net == net and graph.data is layout.data, "Stale net graph")
    walk = graph.walk(a, b)
    require(all(not e.transition and e.start[0] == layer for e in walk),
            "A local trial cannot move vias or change layers")
    rows = [layout.data["tracks"][e.index] for e in walk]
    width = rows[0]["width_mm"]
    require(all(not r["primitiveLock"] for r in rows), "The measured path includes a locked trace")
    require(all(abs(r["width_mm"]-width) < 1e-8 for r in rows), "The measured path has multiple widths")
    # Reject a centre-line cut or overlap inside any source primitive. An editor
    # delete removes the whole primitive, not just the measured part of it.
    for e in walk:
        require({e.start[1:], e.end[1:]} == set(graph.segments[e.index]),
                "An interior junction or a partial trace would be lost")
    nodes = [walk[0].start, *(e.end for e in walk)]
    anchors = [i for i, n in enumerate(nodes[1:-1], 1)
               if len(graph.links[n]) != 2 or graph.contacts[n]]
    # A single middle tap stays connected by keeping one side of the old route.
    # Several taps could create a loop or an isolated branch. Do not automate that case.
    require(len(anchors) <= 1, "Multiple interior taps. Choose a shorter segment or inspect the layout")
    limits = [0, *anchors, len(rows)]
    spans = [(math.fsum(e.length for e in walk[i:j]), i, j) for i, j in zip(limits, limits[1:])]
    removed, lo, hi = max(spans)
    total = math.fsum(e.length for e in walk)
    candidates = []
    for name, pts in alternatives(nodes[0][1:], nodes[-1][1:]):
        proposed = [line(layer, net, width, start, end) for start, end in zip(pts, pts[1:])]
        length = math.fsum(t["length_mm"] for t in proposed)
        if removed - length < .001:
            continue
        # Do not introduce an unplanned same-net junction or overlapping stub.
        # Different nets and finite-width clearance still require the editor's DRC.
        replaced = {step.index for step in walk[lo:hi]}
        endpoints = {pts[0], pts[-1]}
        if any(cut not in endpoints
               for i, (u, v) in graph.segments.items()
               if i not in replaced and layout.data["tracks"][i]["layer"] == layer
               for start, end in zip(pts, pts[1:])
               for cut in intersections(u, v, start, end)):
            continue
        candidates.append(dict(name=name, add=proposed, remove=rows[lo:hi], crossings=crossings(layout, proposed),
                               expectedPathMm=round(length, 6), expectedTotalSavingMm=round(removed-length,6)))
    require(candidates, "No shorter 45-degree route that also saves at least 0.001 mm of copper")
    return dict(pair=pair, net=net, layer=layer, widthMm=width, pathMm=round(total,6),
                sourceTrackIndices=[e.index for e in walk], retainedTapsMm=[point(nodes[i]) for i in anchors],
                candidates=candidates)


def check_change(before, after, candidate, *, key=track_key):
    """A successful DRC alone does not prove that only the intended traces changed."""
    expected = Counter(map(key, before.data["tracks"]))
    removed = Counter(map(key, candidate["remove"]))
    require(not (removed - expected), "Planned source tracks are missing")
    expected = expected - removed + Counter(map(key, candidate["add"]))
    require(expected == Counter(map(key, after.data["tracks"])),
            "Copper differs from the proposed edit. Inspect splits, merges and neighbouring traces.")
