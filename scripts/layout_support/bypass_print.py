"""Measure connected ink in horizontally set, single-piece vector lettering on actual top artwork.

These checks describe the printed geometry in the file. They do not recognise words, separate
joined letters or decide whether a particular production process will reproduce the font.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict

from layout_compare import number, require

from . import plane_gerber as gb
from .bypass_geometry import gap, hull, line_gap
from .bypass_legend import bounds, read
from .plane_binding import distance


def profile(data):
    require(
        isinstance(data, dict) and set(data) == {"expectedMarks", "minStrokeMm", "minHeightMm"},
        "Specify expectedMarks, minStrokeMm and minHeightMm for one horizontal font review",
    )
    require(
        type(data["expectedMarks"]) is int and 1 <= data["expectedMarks"] <= 3000,
        "Count all connected marks independently, including symbols",
    )
    for field in ("minStrokeMm", "minHeightMm"):
        require(number(data[field]) and 0 < data[field] <= 100, "Invalid " + field)
    return data


def separation(a, b, c, d):
    if a == b and c == d:
        return math.dist(a, c)
    if a == b:
        return distance(a, c, d)
    if c == d:
        return distance(c, a, b)
    return line_gap(a, b, c, d)


def clusters(segments):
    """Union touching round-ended strokes with a bounded x sweep. Include the aperture radius."""
    n = len(segments)
    require(0 < n <= 8000, "Review one top legend with up to 8000 text strokes")
    areas = [bounds(a, b, w / 2, None) for a, b, w in segments]
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    live = []
    remaining = 2_000_000
    for i in sorted(range(n), key=lambda j: areas[j][0]):
        a, b, w = segments[i]
        keep = []
        remaining -= len(live)
        require(remaining >= 0, "Text geometry exceeds the local overlap budget")
        for j in live:
            if areas[j][2] + 1e-10 < areas[i][0]:
                continue
            keep.append(j)
            if gap(areas[i], areas[j]) > 1e-10 or find(i) == find(j):
                continue
            c, d, v = segments[j]
            if separation(a, b, c, d) <= (w + v) / 2 + 1e-10:
                parent[find(i)] = find(j)
        live = keep + [i]
    groups = defaultdict(list)
    for i in range(n):
        groups[find(i)].append(i)
    return sorted(
        ((hull([areas[i] for i in group]), group) for group in groups.values()),
        key=lambda x: (-round(x[0][3], 4), x[0][0], x[0][2]),
    )


def lettering(archive, limits, *, drawing=False):
    limits = profile(limits)
    records = Counter()
    files = gb.files(archive, legend=True)
    read(files[gb.SILK], "TopSilkscreenLayer", records)
    segments = []
    for x, y, token in records.elements():
        group, aperture, region, mode, dx, dy, delta = token
        if group != "Text":
            continue
        require(
            aperture[0] == "C" and not region and mode == "1" and delta is None,
            "Use straight strokes with round apertures for horizontal lettering",
        )
        segments.append((gb.mm((x, y)), gb.mm((x + dx, y + dy)), float(aperture[1])))
    marks = []
    for area, group in clusters(segments):
        height = area[3] - area[1]
        stroke = min(segments[i][2] for i in group)
        blocked = []
        if height + 1e-10 < limits["minHeightMm"]:
            blocked.append("minHeightMm")
        if stroke + 1e-10 < limits["minStrokeMm"]:
            blocked.append("minStrokeMm")
        mark = dict(
            boxMm=[round(v, 8) for v in area],
            heightMm=round(height, 8),
            strokeMm=round(stroke, 8),
            failures=blocked,
        )
        if drawing:
            mark["segments"] = [segments[i] for i in group]
        marks.append(mark)
    failed = sum(bool(row["failures"]) for row in marks)
    matched = len(marks) == limits["expectedMarks"]
    return dict(
        clear=matched and not failed,
        countMatches=matched,
        limits=limits,
        marks=marks,
        measuredMarks=len(marks),
        flaggedMarks=failed,
        minHeightMm=min(m["heightMm"] for m in marks),
        minStrokeMm=min(m["strokeMm"] for m in marks),
    )
