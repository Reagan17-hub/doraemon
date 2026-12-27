"""Compare two readbacks of a saved board. Attribute intervals to exact straight primitives."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from math import dist, fsum, gcd

from layout_compare import line_key

from .paths import GRID, require
from .shorten import track_key


def spans(previous, current):
    """Subtract collinear intervals in integer coordinates, retaining width, layer, lock and count."""
    lines = defaultdict(Counter)
    for sign, rows in ((1, previous), (-1, current)):
        for (net, layer, locked, w, a, b), count in rows.items():
            dx, dy = b[0] - a[0], b[1] - a[1]
            scale = gcd(dx, dy)
            require(scale and w, "Sub-resolution segment or width")
            dx, dy = dx // scale, dy // scale
            axis = (net, layer, locked, w, dx, dy, dx * a[1] - dy * a[0])
            lines[axis][a] += sign * count
            lines[axis][b] -= sign * count
    lost, added = [], []
    for (net, layer, locked, w, *_), events in sorted(lines.items()):
        count, start = 0, None
        # track_key orders endpoints lexicographically, which also works on vertical runs.
        for end, n in sorted(events.items()):
            if n == 0:
                continue
            if count:
                row = dict(
                    net=net,
                    layer=layer,
                    locked=locked,
                    widthMm=w / GRID,
                    count=abs(count),
                    startMm=[v / GRID for v in start],
                    endMm=[v / GRID for v in end],
                    lengthMm=dist(start, end) / GRID,
                )
                (lost if count > 0 else added).append(row)
            count += n
            start = end
        require(count == 0, "Unbalanced trace endpoints")
    return lost, added


def subgrid_changes(before, after):
    """A change in width or position can leave the quantised span inventory identical."""
    differences = defaultdict(Counter)
    for sign, view in ((1, before), (-1, after)):
        for trace in view.data["tracks"]:
            differences[track_key(trace)][line_key(trace)] += sign
    rows = []
    for key, counts in sorted(differences.items()):
        left, right = +counts, -counts
        if not left or not right:
            continue

        def variants(counter):
            result = []
            for encoded in sorted(counter):
                _, _, endpoints, width = json.loads(encoded)
                result.append(dict(endpointsMm=endpoints, widthMm=width, count=counter[encoded]))
            return result

        rows.append(dict(net=key[0], layer=key[1], locked=key[2],
                         before=variants(left), after=variants(right)))
    return rows


def reopen(before, after, nets):
    """Compare identity, policy-free hard checks and visible copper. No edit or inferred session history."""
    require(
        before.evidence["pcbUuid"] == after.evidence["pcbUuid"], "Read the same PCB before and after saving"
    )
    require(sum(len(v.data["tracks"]) for v in (before, after)) <= 100000, "Too many traces")
    original = before.evaluate(before, {"minimize": ["total"]}, nets)
    changed = after.evaluate(before, {"minimize": ["total"]}, nets)
    prior, now = [Counter(map(track_key, v.data["tracks"])) for v in (before, after)]
    removed, created = prior - now, now - prior
    lost, added = spans(removed, created)
    precise = subgrid_changes(before, after)
    split = bool(removed or created) and not (lost or added or precise)
    problems = list(dict.fromkeys([*original["failures"], *changed["failures"]]))
    if precise:
        problems.append("Sub-grid trace or width changed. Check subgridChanges")
    if removed or created:
        problems.append(
            "Segment boundaries changed" if split else "Visible trace spans or attributes changed"
        )

    def vias(view):
        return Counter(json.dumps(v, sort_keys=True, allow_nan=False) for v in view.data["vias"])

    if vias(before) != vias(after):
        problems.append("Vias changed")
    for k, p in before.pads.items():
        new = after.pads.get(k)
        if new and (new["x_mm"], new["y_mm"]) != (p["x_mm"], p["y_mm"]):
            problems.append("Pad moved: " + k)

    def describe(view):
        return dict(
            file=view.path.name,
            sha256=view.sha,
            tracks=len(view.data["tracks"]),
            ratlines=view.data.get("ratlines"),
            drc=view.data.get("drc"),
        )

    def length(rows):
        return round(fsum(x["lengthMm"] * x["count"] for x in rows), 8)

    return dict(
        ok=not problems,
        decision="review" if problems else "unchanged",
        before=describe(before),
        after=describe(after),
        failures=problems,
        removedPrimitives=sum(removed.values()),
        addedPrimitives=sum(created.values()),
        segmentationOnly=split,
        **({"subgridChanges": precise} if precise else {}),
        missing=lost,
        added=added,
        missingMm=length(lost),
        addedMm=length(added),
        identicalBytes=before.sha == after.sha,
    )
