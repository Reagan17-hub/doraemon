"""Continuous, one-dimensional tests along a routed centre line, in millimetres.

No pixel sampling. Project a segment to its own x axis. The even/odd polygon
intervals, circular drill hits, stroke endpoints and arc extrema then have
closed forms. Whole-width clearance is deliberately conservative: require the
swept disc to fit in the region itself, without relying on thin outline ink.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .paths import require

EPS = 1e-9
Point = tuple[float, float]


def merge(items):
    out = []
    for a, b in sorted(items):
        if b - a <= EPS:
            continue
        if out and a <= out[-1][1] + EPS:
            out[-1] = out[-1][0], max(out[-1][1], b)
        else:
            out.append((a, b))
    return out


def subtract(items, removed):
    """Intervals in items but not in removed. Inputs may extend beyond the ray."""
    cuts = merge(removed)
    j, out = 0, []
    for a, b in merge(items):
        while j < len(cuts) and cuts[j][1] <= a:
            j += 1
        while j < len(cuts) and cuts[j][0] < b:
            lo, hi = cuts[j]
            if lo > a + EPS:
                out.append((a, lo))
            a = max(a, hi)
            if hi >= b:
                break
            j += 1
        if b > a + EPS:
            out.append((a, b))
    return out


def disc(p, radius):
    x, y = p
    if abs(y) < radius:
        extent = math.sqrt(max(0.0, (radius - y) * (radius + y)))
        yield x - extent, x + extent


def capsule(a, b, radius):
    """Intersect y=0 with a round-ended straight stroke."""
    yield from disc(a, radius)
    yield from disc(b, radius)
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length <= EPS:
        return
    u, v = dx / length, dy / length
    # Project onto the segment and its left normal. Both inequalities must hold.
    lo, hi = min(a[0], b[0]) - radius, max(a[0], b[0]) + radius
    for coef, value, low, high in ((u, -a[1] * v, 0.0, length), (-v, -a[1] * u, -radius, radius)):
        if abs(coef) < 1e-15:
            if not low <= value <= high:
                return
            continue
        bounds = [(z - value) / coef + a[0] for z in (low, high)]
        lo, hi = max(lo, min(bounds)), min(hi, max(bounds))
    if hi > lo:
        yield lo, hi


def angle(p, c):
    return math.atan2(p[1] - c[1], p[0] - c[0])


def arc(a, b, c, sense, radius):
    """Circular-aperture G02/G03 stroke: annular sector plus the two end caps."""
    yield from disc(a, radius)
    yield from disc(b, radius)
    inner, outer = math.dist(a, c) - radius, math.dist(a, c) + radius
    events = [c[0]]
    for r in (inner, outer):
        for x, y in disc(c, r):
            events.extend([x, y])
    # Include radial sector boundaries, even when the ray passes through c.
    for p in (a, b):
        if p[1] != c[1]:
            events.append(c[0] - c[1] * (p[0] - c[0]) / (p[1] - c[1]))
    start = angle(a, c)
    sweep = sense * (angle(b, c) - start) % math.tau
    events.sort()
    for lo, hi in zip(events, events[1:]):
        mid = ((lo + hi) / 2, 0.0)
        if inner <= math.dist(mid, c) <= outer and sense * (angle(mid, c) - start) % math.tau <= sweep:
            yield lo, hi


def polygon(edges):
    """Even/odd horizontal cross section, including interior rings."""
    xs = sorted(x + (u - x) * (-y) / (v - y) for (x, y), (u, v) in edges if (y > 0) != (v > 0))
    require(len(xs) % 2 == 0, "Open copper contour")
    return list(zip(xs[::2], xs[1::2]))


def point_at(a, b, fraction):
    return [round(x + fraction * (y - x), 8) for x, y in zip(a, b)]


@dataclass
class Plane:
    rings: list[list[Point]]  # Closed, simple outer boundary then cutouts
    strokes: list  # (start, end, aperture radius, arc centre or None, sense)
    holes: list  # ((x,y), radius), once per physical hole
    top_lands: dict = field(default_factory=dict, repr=False, compare=False)

    def segment(self, a, b, inset):
        length = math.dist(a, b)
        require(length > EPS and inset > 0, "Empty segment or trace width")
        u, v = (b[0] - a[0]) / length, (b[1] - a[1]) / length

        def project(p):
            x, y = p[0] - a[0], p[1] - a[1]
            return x * u + y * v, y * u - x * v

        def nearby(p, q, r):
            return (
                min(p[1], q[1]) <= r
                and max(p[1], q[1]) >= -r
                and min(p[0], q[0]) <= length + r
                and max(p[0], q[0]) >= -r
            )

        edges = [(project(p), project(q)) for ring in self.rings for p, q in zip(ring, ring[1:])]
        inside = polygon(edges)
        ink = list(inside)
        for p, q, r, centre, sense in self.strokes:
            x, y = project(p), project(q)
            if centre is not None:
                ink.extend(arc(x, y, project(centre), sense, r))
            elif nearby(x, y, r):
                ink.extend(capsule(x, y, r))
        holes = [(project(pos), r) for pos, r in self.holes]
        drilled = [hit for pos, r in holes for hit in disc(pos, r)]
        # Two separate questions. Only the first may credit the rim and thermal spokes.
        axis = subtract(ink, drilled)
        danger = [hit for p, q in edges if nearby(p, q, inset) for hit in capsule(p, q, inset)]
        danger.extend(hit for pos, r in holes for hit in disc(pos, r + inset))
        safe = subtract(inside, danger)
        span = [(0.0, length)]
        return length, subtract(span, axis), subtract(span, safe)

    def assess(self, points, width, margin, terminals, allowance, widths=None):
        """Classify connected missing intervals, never crop a fixed length off both ends.

        A through-hole allowance applies only to a complete interval touching
        that endpoint. It cannot hide a detached slot or mask the entire route.
        """
        steps, gaps, risks, length = [], [], [], 0.0
        local = list(widths) if widths is not None else [width] * (len(points) - 1)
        require(
            len(local) == len(points) - 1 and all(0 < w < math.inf for w in local), "Missing segment width"
        )
        for a, b, w in zip(points, points[1:], local):
            size, axis, edge = self.segment(a, b, w / 2 + margin)
            steps.append((length, size, a, b))
            gaps.extend((lo + length, hi + length) for lo, hi in axis)
            risks.extend((lo + length, hi + length) for lo, hi in edge)
            length += size
        require(length > 0, "No explicit route")
        gaps, risks = merge(gaps), merge(risks)

        def outline(lo, hi):
            pts = []
            for s, size, a, b in steps:
                left, right = max(lo, s), min(hi, s + size)
                if right <= left:
                    continue
                if not pts:
                    pts.append(point_at(a, b, (left - s) / size))
                pts.append(point_at(a, b, (right - s) / size))
            return pts

        def terminal(lo, hi):
            # Both touches and the length bound are determined before rounding.
            if hi - lo > allowance + EPS or hi - lo >= length - EPS:
                return None
            if lo <= EPS and terminals[0]:
                return terminals[0]
            if hi >= length - EPS and terminals[1]:
                return terminals[1]
            return None

        def intervals(rows):
            out = []
            for lo, hi in rows:
                out.append(
                    dict(
                        startMm=round(lo, 8),
                        endMm=round(hi, 8),
                        lengthMm=round(hi - lo, 8),
                        points=outline(lo, hi),
                        terminal=terminal(lo, hi),
                    )
                )
            return out

        def span(rows):
            return round(math.fsum(b - a for a, b in rows if not terminal(a, b)), 8)

        def blocked(rows):
            return any(not terminal(a, b) for a, b in rows)

        return dict(
            lengthMm=round(length, 8),
            widthMm=local[0] if len(set(local)) == 1 else None,
            widthsMm=local,
            points=points,
            gaps=intervals(gaps),
            edgeRisks=intervals(risks),
            gapMm=span(gaps),
            riskMm=span(risks),
            rawGapMm=round(math.fsum(b - a for a, b in gaps), 8),
            clear=not blocked(gaps) and not blocked(risks),
        )
