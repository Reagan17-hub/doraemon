"""Planar geometry of one *declared* pair. Length is not delay or impedance."""

from __future__ import annotations

from bisect import bisect_right
import math

from .plane_geometry import EPS, point_at, subtract
from .plane_plan import nearest


def direction(p, n):
    """Find a common coordinate measured from the two source pins to the sinks."""
    for axis in (0, 1):
        if p[0][axis] != n[0][axis] or p[-1][axis] != n[-1][axis]:
            continue
        sign = 1 if p[-1][axis] > p[0][axis] else -1
        if all((b[axis] - a[axis]) * sign > 0 for path in (p, n) for a, b in zip(path, path[1:])):
            return axis, sign
    return None, None


def profile(p, n, axis, sign):
    """Arc length on each trace is affine between consecutive projected vertices.

    Checking the union of breakpoints therefore finds the true maximum difference
    along this axis, including cases with zero mismatch at the destination.
    """
    def table(points):
        positions, lengths = [], [0.0]
        for i, point in enumerate(points):
            positions.append(sign * (point[axis] - points[0][axis]))
            if i:
                lengths.append(lengths[-1] + math.dist(point, points[i-1]))

        def at(t):
            i = min(bisect_right(positions, t), len(points) - 1)
            fraction = (t - positions[i-1]) / (positions[i] - positions[i-1])
            return lengths[i-1] + fraction * (lengths[i] - lengths[i-1])
        return positions, at

    xs, positive = table(p)
    ys, negative = table(n)
    rows = []
    for station in sorted(set(xs + ys)):
        pos, neg = positive(station), negative(station)
        rows.append(dict(stationMm=station, coordinateMm=p[0][axis] + sign * station,
                         positiveMm=pos, negativeMm=neg, deltaMm=pos - neg))
    return rows


def parallel_intervals(path, mate, widths, mate_widths, lower, upper):
    """Project same-direction, parallel copper onto this trace, one side at a time.

    Intersect actual spans, never infinite supporting lines. Merge matches across
    source splits before counting complementary runs, including terminal launches.
    """
    matches, steps, length = [], [], 0.0
    for a, b, width in zip(path, path[1:], widths):
        size = math.dist(a, b)
        ux, uy = (b[0]-a[0]) / size, (b[1]-a[1]) / size
        steps.append((length, size, a, b))
        for c, d, other in zip(mate, mate[1:], mate_widths):
            dx, dy = d[0] - c[0], d[1] - c[1]
            projected = dx * ux + dy * uy
            if projected <= 0 or abs(dx * uy - dy * ux) > EPS:
                continue
            x, y = c[0] - a[0], c[1] - a[1]
            gap = abs(x * uy - y * ux) - (width + other) / 2
            if gap < lower - EPS or gap > upper + EPS:
                continue
            start = x * ux + y * uy
            lo, hi = max(0.0, start), min(size, start + projected)
            if hi - lo > EPS:
                matches.append((length + lo, length + hi))
        length += size

    missing = subtract([(0.0, length)], matches)
    intervals = []
    for start, end in missing:
        points = []
        for offset, size, a, b in steps:
            lo, hi = max(start, offset), min(end, offset + size)
            if hi - lo <= EPS:
                continue
            if not points:
                points.append(point_at(a, b, (lo - offset) / size))
            points.append(point_at(a, b, (hi - offset) / size))
        # A wholly unmatched route has no valid main section to call a launch.
        kind = "whole" if start <= EPS and end >= length-EPS else (
            "start" if start <= EPS else "end" if end >= length-EPS else "interior")
        intervals.append(dict(startMm=start, endMm=end, lengthMm=end-start, kind=kind, points=points))
    total = math.fsum(end-start for start, end in missing)
    return dict(outside=intervals, outsideMm=total, pairedMm=max(0.0, length-total),
                longestMm=max((i["lengthMm"] for i in intervals), default=0.0),
                interiorMm=max((i["lengthMm"] for i in intervals if i["kind"] == "interior"), default=0.0))


def assess_pair(positive, negative, foreign, rules):
    """Compare unrounded lengths. Only top, straight copper is represented."""
    p, n = positive["points"], negative["points"]
    axis, sign = direction(p, n)
    curve = profile(p, n, axis, sign) if axis is not None else []
    peak = max(curve, key=lambda i: abs(i["deltaMm"]), default=None)
    skew = abs(math.fsum(map(math.dist, p, p[1:])) - math.fsum(map(math.dist, n, n[1:])))
    local = abs(peak["deltaMm"]) if peak else None
    lower = rules["gapMm"] - rules["gapToleranceMm"]
    upper = rules["gapMm"] + rules["gapToleranceMm"]
    mate = [(a,b,w,negative["net"]) for a,b,w in zip(n,n[1:],negative["widthsMm"])]
    gap = nearest(p, positive["widthsMm"], mate)[0]
    failures, legs = [], {}
    for key, lane, other in (("positive", positive, negative), ("negative", negative, positive)):
        points, widths = lane["points"], lane["widthsMm"]
        clearance, net = nearest(points, widths, foreign)
        coverage = parallel_intervals(points, other["points"], widths, other["widthsMm"], lower, upper)
        legs[key] = dict(**lane, **coverage, otherGapMm=clearance if net else None, otherNet=net)
        for failed, reason in [
            (not lane["clear"], "reference"),
            (any(abs(w-rules["widthMm"]) > EPS for w in widths), "width"),
            (math.fsum(map(math.dist,points,points[1:])) > rules["maxLengthMm"] + EPS, "length"),
            (coverage["pairedMm"] <= EPS, "noParallel"),
            (coverage["longestMm"] > rules["maxRunMm"] + EPS, "run"),
            (coverage["outsideMm"] > rules["maxTotalMm"] + EPS, "total"),
            (coverage["interiorMm"] > rules["maxInteriorMm"] + EPS, "interior"),
            (clearance <= EPS or clearance < rules["minOtherGapMm"] - EPS, "neighbour"),
        ]:
            if failed:
                failures.append(key + "." + reason)
    if gap < lower - EPS:
        failures.append("minGap")
    if skew > rules["maxSkewMm"] + EPS:
        failures.append("skew")
    if local is None:
        failures.append("axis")
    elif local > rules["maxLocalMm"] + EPS:
        failures.append("local")
    # Restrict the polarity check to the common station at each end. A crossover
    # elsewhere is also caught by the finite-segment minimum separation check.
    if axis is not None:
        cross = 1 - axis
        if (p[0][cross]-n[0][cross])*(p[-1][cross]-n[-1][cross]) <= 0:
            failures.append("order")
    return dict(**legs, axis="xy"[axis] if axis is not None else None, direction=sign,
                skewMm=skew, localSkewMm=local, peakStationMm=peak["stationMm"] if peak else None,
                minGapMm=gap, profile=curve,
                eligible=not failures, blocked=failures)
