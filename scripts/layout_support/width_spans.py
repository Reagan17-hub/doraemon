"""Measure out-of-window trace widths along the ordered main path, without branches or barrels."""

from __future__ import annotations

import math
import sys

from .paths import GRID, require

FIELDS = {"minWidthMm", "maxWidthMm", "maxRunMm", "maxTotalMm"}


def _number(value):
    return type(value) in (int, float) and abs(value) <= sys.float_info.max


def validate(window):
    require(
        isinstance(window, dict) and window.keys() == FIELDS,
        "Specify exactly minWidthMm, maxWidthMm, maxRunMm and maxTotalMm",
    )
    for key, value in window.items():
        require(_number(value) and value >= 0, "Invalid " + key)
    require(0 < window["minWidthMm"] <= window["maxWidthMm"], "Invalid trace width range")
    return dict(window)


def _over(value, limit):
    # A native 14 mil trace can be stored as 0.35559999999999997 mm.
    return value > limit and not math.isclose(value, limit, rel_tol=1e-14)


def _point(pt):
    require(
        isinstance(pt, (list, tuple))
        and len(pt) == 2
        and all(_number(v) and abs(v) < sys.float_info.max / GRID for v in pt),
        "Invalid measured point",
    )
    return tuple(round(v * GRID) for v in pt)


def _size(segment):
    require(
        isinstance(segment, dict)
        and type(segment.get("track")) is int
        and segment["track"] >= 0
        and type(segment.get("layer")) is int
        and segment["layer"] > 0
        and _number(segment.get("widthMm"))
        and segment["widthMm"] > 0,
        "Invalid measured trace, layer or width",
    )
    a, b = (_point(segment.get(k)) for k in ("start", "end"))
    # Reconstruct the same integer-grid length as NetGraph, including partial tracks.
    length = math.dist(a, b) / GRID
    require(0 < length < math.inf, "Unmeasurable segment")
    return length


def _runs(index, net, rows, window):
    groups = []
    active = None
    for segment, length in rows:
        width = segment["widthMm"]
        if not (_over(window["minWidthMm"], width) or _over(width, window["maxWidthMm"])):
            active = None
            continue
        if (
            not active
            or active[-1][0]["layer"] != segment["layer"]
            or active[-1][0]["end"] != segment["start"]
        ):
            active = []
            groups.append(active)
        active.append((segment, length))

    for group in groups:
        segments, lengths = zip(*group, strict=True)
        widths = [s["widthMm"] for s in segments]
        first = segments[0]
        yield {
            "leg": index,
            "net": net,
            "layer": first["layer"],
            "start": first["start"],
            "end": segments[-1]["end"],
            "points": [first["start"], *(s["end"] for s in segments)],
            "tracks": [s["track"] for s in segments],
            "widthsMm": widths,
            "minWidthMm": min(widths),
            "maxWidthMm": max(widths),
            "lengthMm": math.fsum(lengths),
        }


def _stats(source, rows, runs):
    length = math.fsum(size for _, size in rows)
    require(
        _number(source.get("lengthMm")) and math.isclose(length, source["lengthMm"], rel_tol=1e-14),
        "Measured path length does not match its segments",
    )
    widths = [s["widthMm"] for s, _ in rows]
    total = math.fsum(run["lengthMm"] for run in runs)
    longest = max((run["lengthMm"] for run in runs), default=0.0)
    return {
        "lengthMm": length,
        "minWidthMm": min(widths),
        "maxWidthMm": max(widths),
        "runCount": len(runs),
        "longestRunMm": longest,
        "totalMm": total,
        "percent": min(1.0, total / length) * 100,
    }


def audit(measurement, window):
    """Check both longest continuous run and cumulative length across all measured legs."""
    window = validate(window)
    require(
        isinstance(measurement, dict) and isinstance(measurement.get("legs"), list) and measurement["legs"],
        "Expected a measured path",
    )
    legs, runs, all_rows = [], [], []
    for index, leg in enumerate(measurement["legs"]):
        keys = ("from", "to", "net")
        require(
            isinstance(leg, dict)
            and all(isinstance(leg.get(k), str) and leg[k].strip() for k in keys)
            and leg["from"] != leg["to"]
            and leg.get("sameNetPour") is False
            and isinstance(leg.get("segments"), list)
            and leg["segments"],
            "Expected a measured leg without same-net pours",
        )
        rows = [(s, _size(s)) for s in leg["segments"]]
        spans = list(_runs(index, leg["net"], rows, window))
        legs.append({**{k: leg[k] for k in keys}, **_stats(leg, rows, spans)})
        runs.extend(spans)
        all_rows.extend(rows)
    stats = _stats(measurement, all_rows, runs)
    failures = [
        key
        for key, metric in (("maxRunMm", "longestRunMm"), ("maxTotalMm", "totalMm"))
        if _over(stats[metric], window[key])
    ]
    return dict(clear=not failures, failures=failures, window=window, legs=legs, runs=runs, **stats)
