"""Bounded pair trial. No discovery or polarity inference from suffixes."""

from __future__ import annotations

import itertools
import math
from collections import Counter

from layout_compare import named, number, require

from .pair_geometry import assess_pair
from .paths import GRID, measure, parse_pair
from .plane_geometry import EPS
from .plane_plan import MIL_STEPS, projection
from .shorten import line, track_key

LANES = ("positive", "negative")
STEP = 0.0254 / MIL_STEPS


def policy(data):
    text = {"pair", "positive", "negative", "reference"}
    limits = {
        "widthMm",
        "gapMm",
        "gapToleranceMm",
        "maxSkewMm",
        "maxLocalMm",
        "maxLengthMm",
        "maxRunMm",
        "maxTotalMm",
        "maxInteriorMm",
        "minOtherGapMm",
        "marginMm",
        "terminalMm",
    }
    require(
        isinstance(data, dict)
        and (set(data) - {"straightExit", "parallelWatch"}) == text | limits | {"launchMm"},
        "Use the full differential pair policy. Check missing or unknown fields.",
    )
    require(type(data.get("straightExit", False)) is bool, "straightExit must be true or false")
    if "parallelWatch" in data:
        watch = data["parallelWatch"]
        require(
            isinstance(watch, dict)
            and set(watch) == {"withinMm", "maxRunMm", "maxTotalMm"}
            and all(number(x) and 0 <= x <= 10000 for x in watch.values())
            and watch["withinMm"] > 0,
            "parallelWatch needs a positive edge gap withinMm, maxRunMm and maxTotalMm",
        )
    for key in text:
        require(
            named(data[key]) and data[key] == data[key].strip() and len(data[key]) <= 256, "Check " + key
        )
    for key in limits:
        require(number(data[key]) and 0 <= data[key] <= 10000, "Invalid limit " + key)
    require(
        data["widthMm"] > 0 and data["maxLengthMm"] > 0 and data["gapMm"] > data["gapToleranceMm"],
        "Check width, length and positive edge gap",
    )
    launches = data["launchMm"]
    require(
        isinstance(launches, list)
        and len(launches) <= 16
        and all(number(v) and STEP <= v <= 1000 for v in launches)
        and len({round(v / STEP) for v in launches}) == len(launches),
        "Use up to 16 distinct positive launch lengths or [] for review only",
    )
    return data


def declared(layout):
    used, result = set(), {}
    for row in layout.rules["differentialPairs"]:
        name, p, n = (row[k] for k in ("name", "positiveNet", "negativeNet"))
        require(
            all(map(named, (name, p, n)))
            and name not in result
            and p != n
            and {p, n} <= layout.pinmap.keys()
            and not used.intersection((p, n)),
            "Ambiguous, empty or duplicated native pair",
        )
        used.update((p, n))
        result[name] = (p, n)
    return result


def listing(layout):
    """Show editable project names and pin choices. Do not infer which end is the driver."""
    groups = []
    for name, members in sorted(declared(layout).items()):
        lanes = {}
        for key, net in zip(LANES, members):
            pins = sorted(k for k, v in layout.pads.items() if v["net"] == net)
            legs = [t for t in layout.data["tracks"] if t["net"] == net]
            lanes[key] = {
                "net": net,
                "pads": pins,
                "locked": any(t["primitiveLock"] for t in legs),
                "layers": sorted({t["layer"] for t in legs}),
                "widthsMm": sorted({t["width_mm"] for t in legs}),
                "vias": sum(v["net"] == net for v in layout.data["vias"]),
            }
        groups.append(dict(pair=name, **lanes))
    return groups


def route(layout, spec, net):
    pins = parse_pair(spec, layout.pads)
    require(
        len(pins) == 2
        and len(layout.pinmap[net]) == 2
        and all(layout.pads[name]["net"] == net for name in pins),
        f"Use the two pads of the declared {net} net. Check polarity.",
    )
    require(
        not any(v["net"] == net for v in layout.data["vias"])
        and not any(p["net"] == net for p in layout.data["pours"])
        and not any(p.get("net") == net for p in layout.evidence["freePads"]),
        f"Review vias, pours and free pads on {net} in the editor",
    )
    tracks = [t for t in layout.data["tracks"] if t["net"] == net]
    require(
        0 < len(tracks) <= 256 and all(t["layer"] == 1 for t in tracks),
        f"Expected 1 to 256 straight top segments on {net}",
    )
    walk = measure(layout, spec, {})
    segs = walk["legs"][0]["segments"]
    # A shortest path by itself would discard stubs, partially used lines and loops.
    require(
        not walk["switches"]
        and len(tracks) == len(segs)
        and Counter(map(track_key, tracks))
        == Counter(
            track_key(
                {
                    "layer": 1,
                    "net": net,
                    "width_mm": s["widthMm"],
                    "primitiveLock": layout.data["tracks"][s["track"]]["primitiveLock"],
                    "x1_mm": s["start"][0],
                    "y1_mm": s["start"][1],
                    "x2_mm": s["end"][0],
                    "y2_mm": s["end"][1],
                }
            )
            for s in segs
        ),
        f"Check taps, partial tracks or an alternate path on {net}",
    )
    return pins, tracks, walk


def planned_path(start, end, axis, advance, offset, launch):
    """One straight launch and one 45-degree fan-in at each end, in native units."""

    def step(p, along, across=0):
        x = list(p)
        x[axis] += along * advance
        x[1 - axis] += across
        return tuple(x)

    length = (end[axis] - start[axis]) * advance
    if 2 * (launch + abs(offset)) >= length:
        return None
    a, b = step(start, launch), step(end, -launch)
    return (start, a, step(a, abs(offset), offset), step(b, -abs(offset), offset), b, end)


def pad_extent(pad, axis):
    """Conservative envelope of a cardinal pad along the launch axis, in mm."""
    shape = pad["shape_mil"]
    require(
        shape[0] in ("RECT", "ELLIPSE", "OVAL")
        and len(shape) >= 3
        and all(number(x) and x > 0 for x in shape[1:3])
        and abs((pad["rotation"] + 45) % 90 - 45) < 1e-5,
        "Check pad shape or angle before automatic fan-in",
    )
    return shape[1 + (axis + round(pad["rotation"] / 90)) % 2] * 0.0254 / 2


def exit_check(layout, row):
    """Apply the same optional straight-launch rule to captures and proposals.

    A collinear split inside the pad is not a turn. Check the full straight part
    from each end, including small endpoint offsets returned by native routing.
    """
    if not row["axis"]:
        return  # Already blocked. There is no shared launch direction to measure.
    axis = "xy".index(row["axis"])
    for key in LANES:
        lane = row[key]
        checks = []
        for sign, pin in zip((1, -1), lane["pads"].split("/")):
            path = lane["points"][::sign]
            pad = layout.pads[pin]
            heading = sign * row["direction"]
            required = pad_extent(pad, axis) - heading * (path[0][axis] - pad[row["axis"] + "_mm"])
            length = 0.0
            for start, end in itertools.pairwise(path):
                if start[1 - axis] != end[1 - axis]:
                    break
                length += heading * (end[axis] - start[axis])
            checks.append(
                {
                    "pad": pin,
                    "straightMm": length,
                    "requiredMm": required,
                    "clear": length + EPS >= required,
                }
            )
        lane["exits"] = checks
        if not all(c["clear"] for c in checks):
            row["blocked"].append(key + ".padExit")
            row["eligible"] = False


def audit(layout, plane, rules, explore=True):
    pairs = declared(layout)
    name = rules["pair"]
    require(name in pairs, "Declare the chosen pair in the native differential pair manager")
    nets = pairs[name]
    require(rules["reference"] not in nets, "Reference net cannot be part of the pair")
    lanes = [route(layout, rules[key], net) for key, net in zip(LANES, nets)]
    other = [
        ((t["x1_mm"], t["y1_mm"]), (t["x2_mm"], t["y2_mm"]), t["width_mm"], t["net"])
        for t in layout.data["tracks"]
        if t["layer"] == 1 and t["net"] not in nets
    ]
    workload = len(other) + len(plane.holes) + len(plane.strokes) + sum(map(len, plane.rings))
    source = [t for _, tracks, _ in lanes for t in tracks]
    require(
        workload * (len(source) + 10 * len(rules["launchMm"])) <= 2_000_000,
        "Pair too complex for this geometric check",
    )

    def assess(paths=(None, None)):
        sides = []
        for (pins, _, walk), net, vertices, key in zip(lanes, nets, paths, LANES):
            section = projection(
                layout, plane, walk, pins, rules["marginMm"], rules["terminalMm"], vertices
            )
            require(
                not any(layout.pads[p]["layer"] == 12 for p in pins)
                or rules["terminalMm"] <= section["lengthMm"] / 4,
                "Through-hole allowance too large for this candidate",
            )
            sides.append(dict(net=net, pads=rules[key], **section))
        result = assess_pair(*sides, other, rules)
        if rules.get("straightExit"):
            exit_check(layout, result)
        return result

    base = assess()
    plan = {
        "mode": "differential",
        "pair": name,
        "nets": list(nets),
        "baseline": base,
        "positions": [],
        "shortlist": [],
        "stop": None,
    }
    if not explore or base["eligible"]:
        return plan

    def stop(reason):
        plan["stop"] = reason
        return plan

    if not rules["launchMm"]:
        return stop("Review only. No launch lengths requested.")
    if not base["axis"] or "order" in base["blocked"]:
        return stop(
            "Check launch alignment, endpoint order and backtracking. Local comparison needs a common axis."
        )
    if layout.rules["lengthGroups"] or layout.rules.get("padPairGroups"):
        return stop("Check matched-length and pad-pair groups in EDA.")
    if any(t["primitiveLock"] for t in source):
        return stop("A locked track protects the entire pair.")
    if any(abs(t["width_mm"] - rules["widthMm"]) > EPS for t in source):
        return stop("Use a common, unchanged trace width on both nets.")
    axis = "xy".index(base["axis"])

    def tick(point):
        return tuple(round(x / STEP) for x in point)

    def grid(point):
        return tuple(round(x * STEP * GRID) for x in point)

    ends = [[tick(base[key]["points"][i]) for i in (0, -1)] for key in LANES]
    if any(a[1 - axis] != b[1 - axis] for a, b in ends):
        return stop("This trial requires aligned pad rows at both ends.")
    for key, row in zip(LANES, ends):
        if any(tuple(round(x * GRID) for x in base[key]["points"][i]) != grid(row[i]) for i in (0, -1)):
            return stop("The endpoints cannot be reproduced on the native grid.")
    separation = ends[0][0][1 - axis] - ends[1][0][1 - axis]
    pitch = (rules["gapMm"] + rules["widthMm"]) / STEP
    offset = round((abs(separation) - pitch) / 2) * (1 if separation > 0 else -1)
    if not offset or abs(separation) < pitch or 2 * abs(offset) >= abs(separation):
        return stop("Fan-in requires pad pitch larger than target centre spacing.")
    original = Counter(map(track_key, source))
    choices = []
    for i, launch in enumerate(rules["launchMm"]):
        count = round(launch / STEP)
        label = f"pair-{i:02}"
        info = {"name": label, "launchMm": count * STEP}
        paths = [
            planned_path(a, b, axis, base["direction"], shift, count)
            for (a, b), shift in zip(ends, (-offset, offset))
        ]
        if not all(paths):
            plan["positions"].append(dict(**info, eligible=False, blocked=["room"]))
            continue
        spans = [[grid(point) for point in path] for path in paths]
        vertices = [[[x / GRID, y / GRID] for x, y in path] for path in spans]
        row = assess(vertices)
        edits = [
            line(1, net, rules["widthMm"], a, b)
            for net, span in zip(nets, spans)
            for a, b in itertools.pairwise(span)
        ]
        original_route = Counter(map(track_key, edits)) == original
        plan["positions"].append(dict(**info, original=original_route, **row))
        if row["eligible"] and not original_route:
            worst = max(row[k]["outsideMm"] for k in LANES)
            clearance = min(
                (row[k]["otherGapMm"] for k in LANES if row[k]["otherGapMm"] is not None), default=math.inf
            )
            rank = (worst, -clearance, label)
            choices.append((rank, dict(**info, remove=source, add=edits)))
    plan["shortlist"] = [edit for _, edit in sorted(choices)[:2]]
    if not plan["shortlist"]:
        return stop("No different symmetric fan-in meets the requested limits.")
    return plan
