"""Check a top-layer branch and slide a single 45° bend without changing length."""

from __future__ import annotations

import math
from collections import Counter

from layout_compare import named, number, require

from .paths import GRID, Unmeasurable, measure, parse_pair, xy
from .plane_binding import distance
from .shorten import check_trial_net, line, track_key

STEPS = 16
MIL_STEPS = 10000  # 4.1.126 file projects store line vertices at .0001 mil
LENGTH_EPS = 0.00001  # millimetres, readback only


def policy(obj):
    required = {"pair", "reference", "marginMm", "terminalMm", "minTraceGapMm"}
    require(
        isinstance(obj, dict) and required <= obj.keys() <= required | {"maxLengthMm"},
        "Specify pair, reference, marginMm, terminalMm and minTraceGapMm. Optional maxLengthMm.",
    )
    for key in obj:
        value = obj[key]
        if key in ("reference", "pair"):
            require(named(value) and len(value) <= 256, "Invalid " + key)
        else:
            require(
                number(value) and 0 <= value <= 1e4 and (key != "maxLengthMm" or value > 0),
                "Invalid limit " + key,
            )
    return obj


def nearest(points, widths, other):
    """Edge gap only to explicit foreign-net straight lines. Not a DRC."""
    best, name = math.inf, None
    for p, q, width in zip(points, points[1:], widths):
        for a, b, w, net in other:

            def side(x, y, z):
                return (y[0] - x[0]) * (z[1] - x[1]) - (y[1] - x[1]) * (z[0] - x[0])

            if side(a, b, p) * side(a, b, q) < 0 and side(p, q, a) * side(p, q, b) < 0:
                d = 0.0
            else:
                d = min(distance(p, a, b), distance(q, a, b), distance(a, p, q), distance(b, p, q))
            gap = d - (w + width) / 2
            if gap < best or (gap == best and net < name):
                best, name = gap, net
    return best, name


def options(a, b):
    """Spend the same amount of axis-aligned and diagonal travel in a new order."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    diag = min(abs(dx), abs(dy))
    sx, sy = diag if dx > 0 else -diag, diag if dy > 0 else -diag
    run = dx - sx, dy - sy
    if not diag or not any(run):
        return
    seen = set()
    for i in range(STEPS + 1):
        j = a[0] + round(run[0] * i / STEPS), a[1] + round(run[1] * i / STEPS)
        k = j[0] + sx, j[1] + sy
        points = (a, *((j,) if j != a else ()), *((k,) if k != b else ()), b)
        if points not in seen:
            seen.add(points)
            yield f"bend-{i:02}", points


def projection(layout, plane, walk, names, margin, allowance, points=None):
    segs = walk["legs"][0]["segments"]
    width = segs[0]["widthMm"]
    if walk["switches"] or not all(s["layer"] == 1 for s in segs):
        raise Unmeasurable("Use a signal on L1 without a layer change")
    terminals = [n if layout.pads[n]["layer"] == 12 else None for n in names]
    if any(terminals) and allowance > walk["lengthMm"] / 4:
        raise Unmeasurable("Terminal allowance cannot exceed a quarter of this route")
    widths = [s["widthMm"] for s in segs] if points is None else None
    points = points or [segs[0]["start"]] + [s["end"] for s in segs]
    return plane.assess(points, width, margin, terminals, allowance, widths)


def audit(layout, plane, rules, explore=True):
    names = parse_pair(rules["pair"], layout.pads)
    require(len(names) == 2, "Choose one pair of same-net pads")
    pads = [layout.pads[n] for n in names]
    net = pads[0]["net"]
    require(net != rules["reference"], "Choose a signal, not the reference net")
    walk = measure(layout, rules["pair"], {})
    segs = walk["legs"][0]["segments"]
    width = segs[0]["widthMm"]
    tracks = layout.data["tracks"]
    additional = [
        ((t["x1_mm"], t["y1_mm"]), (t["x2_mm"], t["y2_mm"]), t["width_mm"], t["net"])
        for t in tracks
        if t["layer"] == 1 and t["net"] != net
    ]
    cost = len(additional) + len(plane.holes) + len(plane.strokes) + sum(map(len, plane.rings))
    require(len(segs) * cost <= 1_000_000, "Route is too complex for this local check")

    def evaluate(vertices=None):
        row = projection(layout, plane, walk, names, rules["marginMm"], rules["terminalMm"], vertices)
        gap, neighbour = nearest(row["points"], row["widthsMm"], additional)
        reason = []
        if not row["clear"]:
            reason.append("gap" if any(not g["terminal"] for g in row["gaps"]) else "edge")
        if gap <= 0 or gap < rules["minTraceGapMm"]:
            reason.append("spacing")
        if (
            "maxLengthMm" in rules
            and math.fsum(map(math.dist, row["points"], row["points"][1:])) > rules["maxLengthMm"]
        ):
            reason.append("length")
        return {
            **row,
            "otherNet": neighbour,
            "traceGapMm": round(gap, 8) if neighbour else None,
            "eligible": not reason,
            "blocked": reason,
        }

    initial = evaluate()
    points = initial["points"]
    result = dict(
        mode="slide",
        pair=rules["pair"],
        net=net,
        layer=1,
        widthMm=initial["widthMm"],
        baseline=initial,
        positions=[],
        shortlist=[],
        stop=None,
    )
    if not explore or initial["eligible"]:
        return result
    if initial["widthMm"] is None:
        result["stop"] = "Multiple widths. Measure each segment but do not redraw the net."
        return result
    if "length" in initial["blocked"]:
        result["stop"] = "Length budget already exceeded. A slide cannot shorten this route."
        return result
    try:
        check_trial_net(layout, net)
    except Unmeasurable as exc:
        result["stop"] = str(exc)
        return result
    rows = [t for t in tracks if t["net"] == net]
    original = Counter(map(track_key, rows))
    if len(layout.pinmap[net]) != 2 or any(v["net"] == net for v in layout.data["vias"]):
        result["stop"] = "Use a two-terminal net without branches or vias."
        return result
    if any(t["primitiveLock"] for t in rows):
        result["stop"] = "Locked traces are protected."
        return result
    old = [line(1, net, width, xy(tracks[s["track"]], "1"), xy(tracks[s["track"]], "2")) for s in segs]
    if (
        Counter(map(track_key, old)) != original
        or len(old) != len(segs)
        or any(
            {xy(tracks[s["track"]], "1"), xy(tracks[s["track"]], "2")}
            != {tuple(round(v * GRID) for v in vertex) for vertex in (s["start"], s["end"])}
            for s in segs
        )
    ):
        result["stop"] = (
            "The walk must cover the entire net without taps, partial traces or redundant edges."
        )
        return result
    # Slide in native units, then convert to the trace comparison grid. Rounding
    # arbitrary mm offsets after an edit can move a vertex by one comparison tick.
    a, b = (tuple(round(v * MIL_STEPS / 0.0254) for v in pt) for pt in (points[0], points[-1]))
    choices = []
    for key, lattice in options(a, b):
        span = [tuple(round(v * 0.0254 * GRID / MIL_STEPS) for v in pt) for pt in lattice]
        if any(
            tuple(round(v * GRID) for v in p) != q
            for p, q in ((points[0], span[0]), (points[-1], span[-1]))
        ):
            result["stop"] = "Endpoints are not on the supported native grid."
            return result
        added = [line(1, net, width, x, y) for x, y in zip(span, span[1:])]
        if abs(math.fsum(t["length_mm"] for t in added) - walk["lengthMm"]) > LENGTH_EPS:
            result["stop"] = "The route is not a shortest orthogonal plus 45 degree path. Review manually."
            result["positions"].clear()
            return result
        view = [[x / GRID, y / GRID] for x, y in span]
        row = evaluate(view)
        row.update(name=key, original=Counter(map(track_key, added)) == original)
        result["positions"].append(row)
        if not row["original"] and row["eligible"]:
            # Prefer more room to adjacent straight copper, then fewer segments.
            rank = (-(row["traceGapMm"] or 0.0), len(added), key)
            choices.append((rank, dict(name=key, remove=rows, add=added)))
    result["shortlist"] = [edit for _, edit in sorted(choices)[:2]]
    if not result["shortlist"]:
        result["stop"] = "No different equal-length position meets these checks."
    return result


def group_issues(rows):
    """Coalesce only identical polylines, including the reverse traversal."""
    groups = {}
    for row in rows:
        centres = [g for g in row["gaps"] if not g["terminal"]]
        bands = [r for r in row["edgeRisks"] if not r["terminal"]]
        matched = set()
        for region in bands:
            hits = [g for g in centres if g["startMm"] < region["endMm"] and g["endMm"] > region["startMm"]]
            matched.update(g["startMm"] for g in hits)
            add_group(groups, row, region, hits)
        for gap in centres:
            if gap["startMm"] not in matched:
                add_group(groups, row, gap, [gap])
    return list(groups.values())


def add_group(groups, row, region, hits):
    def key(path):
        pts = tuple(tuple(p) for p in path["points"])
        return min(pts, pts[::-1])

    tag = (row["net"], key(region), tuple(sorted(map(key, hits))))
    group = groups.setdefault(
        tag,
        dict(
            net=row["net"],
            state="gap" if hits else "edge",
            lengthMm=region["lengthMm"],
            points=region["points"],
            gaps=[dict(lengthMm=h["lengthMm"], points=h["points"]) for h in hits],
            pairs=[],
        ),
    )
    if row["pair"] not in group["pairs"]:
        group["pairs"].append(row["pair"])


def scan(layout, plane, reference, margin=0.0, allowance=0.0, signal=None):
    """Screen pad pairs. A shared branch can appear in many rows. Never sum the rows."""
    from itertools import combinations

    for v in (margin, allowance):
        require(number(v) and 0 <= v <= 1e4, "Margins and endpoint windows must be finite and non-negative")
    require(not signal or (signal in layout.pinmap and signal != reference), "Select a known signal")
    by_net = {}
    for key, pad in layout.pads.items():
        name = pad["net"]
        if name and name != reference and (not signal or name == signal):
            by_net.setdefault(name, []).append(key)
    graphs, rows, unknown = {}, [], []
    budget, available = 2_000_000, 4096
    unit = len(plane.holes) + len(plane.strokes) + sum(map(len, plane.rings))
    count = 0
    for net, names in sorted(by_net.items(), key=lambda item: (len(item[1]), item[0])):
        n = len(names) * (len(names) - 1) // 2
        count += n
        if n > available:
            unknown.append(
                dict(net=net, pairs=n, reason="Pair limit. Select one signal or a specific pair.")
            )
            continue
        available -= n
        for a, b in combinations(sorted(names), 2):
            pair = f"{a}/{b}"
            try:
                if budget < unit:
                    raise Unmeasurable("Work limit. Check this pair separately.")
                route = measure(layout, pair, graphs)
                segments = route["legs"][0]["segments"]
                budget -= len(segments) * unit
                if budget < 0:
                    raise Unmeasurable("Work limit. Check this pair separately.")
                measured = projection(layout, plane, route, (a, b), margin, allowance)
                if any(not g["terminal"] for g in measured["gaps"]):
                    state = "gap"
                elif not measured["clear"]:
                    state = "edge"
                else:
                    state = "clear"
                rows.append(
                    dict(
                        net=net,
                        pair=pair,
                        state=state,
                        **{
                            k: measured[k]
                            for k in ("lengthMm", "gapMm", "rawGapMm", "riskMm", "gaps", "edgeRisks")
                        },
                    )
                )
            except Unmeasurable as exc:
                unknown.append(dict(net=net, pair=pair, pairs=1, reason=str(exc)))
    rows.sort(key=lambda r: (-r["gapMm"], -r["riskMm"], r["net"], r["pair"]))
    return dict(
        reference=reference,
        marginMm=margin,
        terminalMm=allowance,
        signal=signal,
        groups=group_issues(rows),
        totalPairs=count,
        checkedPairs=len(rows),
        unresolvedPairs=count - len(rows),
        flaggedPairs=sum(r["state"] != "clear" for r in rows),
        rows=rows,
        unresolved=unknown,
        scope="Visible top walks only. Paths can share segments. Do not sum pair gaps or infer current.",
    )
