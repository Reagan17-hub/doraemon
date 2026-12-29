"""Check every layer transition on an explicitly selected point-to-point signal."""
from __future__ import annotations

import math
from decimal import Decimal

from layout_compare import named, number, require
from . import paths
from .plane_gerber import UNIT

OUTER = {1: ("L1", "L2"), 2: ("L4", "L3")}


def validate(policy):
    names = ("from", "to", "signal", "reference")
    lengths = ("maxDistanceMm", "viaReliefMm", "padReliefMm", "marginMm", "legendMarginMm")
    require(isinstance(policy, dict) and set(policy) == set(names + lengths)
            and all(named(policy[k]) and len(policy[k]) <= 128 for k in names)
            and policy["from"] != policy["to"] and policy["signal"] != policy["reference"]
            and all(number(policy[k]) and 0 < policy[k] <= 1000 for k in lengths),
            "Specify distinct endpoints, signal, reference and positive review distances")
    return policy


def runs(layout, copper, policy):
    net, start, end = policy["signal"], policy["from"], policy["to"]
    require({name for name, p in layout.pads.items() if p["net"] == net} == {start, end},
            "Select both pads of a point-to-point signal")
    graph = paths.NetGraph(layout, net)
    steps = graph.walk(start, end)
    require(steps and not steps[0].transition and not steps[-1].transition
            and all(len(v) <= 2 for v in graph.links.values())
            and sum(map(len, graph.links.values())) == 2 * len(steps),
            "Cannot audit a branch, loop or partial path")
    transitions, legs = [], []
    vias = {v["center"] for v in copper.rows if v["net"] == net}
    require(0 < len(vias) <= 64, "Expected 1–64 signal vias")
    points, widths = [], []
    for step in steps:
        if step.transition:
            center = tuple(paths.point(step.start))
            require(step.transition == "via" and center in vias and widths and
                    {step.start[0], step.end[0]} == {1, 2}, "Check actual through-via layer changes")
            vias.remove(center)
            transitions.append(dict(center=center, source=OUTER[step.start[0]][0],
                                    destination=OUTER[step.end[0]][0]))
            points, widths = [], []
        else:
            if not widths:
                points.append(paths.point(step.start))
                legs.append((step.start[0], points, widths))
            points.append(paths.point(step.end))
            widths.append(layout.data["tracks"][step.index]["width_mm"])
    require(not vias and len(legs) == len(transitions)+1, "Unaccounted signal via")
    require(sum(len(points) for _, points, _ in legs) *
            sum(len(p.holes) + len(p.strokes) + sum(map(len, p.rings)) for p in copper.planes.values())
            <= 4_000_000, "Signal too complex for the local reference check")
    return transitions, legs


def reference_runs(layout, copper, policy, legs):
    """Allow only contiguous, bounded terminal relief, never a detached slot."""
    out = []
    for i, (layer, pts, widths) in enumerate(legs):
        name, ref = OUTER[layer]
        limits = {"via": policy["viaReliefMm"], "pad": policy["padReliefMm"]}
        ends = ["via", "via"]
        for k, pin in enumerate(("from", "to")):
            if i == (0 if k == 0 else len(legs)-1):
                ends[k] = "pad" if layout.pads[policy[pin]]["layer"] == 12 else None
        plane = copper.planes[ref]
        # Use each relief cap separately. Both passes retain full-precision interval tests.
        def assess(limit):
            return plane.assess(pts, widths[0], policy["marginMm"], ends, limit, widths)

        base = assess(max(limits.values()))
        for kind, limit in limits.items():
            if kind not in ends or limit == max(limits.values()):
                continue
            strict = assess(limit)
            for field in ("gaps", "edgeRisks"):
                for larger, smaller in zip(base[field], strict[field], strict=True):
                    if larger["terminal"] == kind and not smaller["terminal"]:
                        larger["terminal"] = None
                        base["clear"] = False
        out.append(dict(layer=name, reference=ref, lengthMm=base["lengthMm"], points=pts, widths=widths,
                        clear=base["clear"], gaps=base["gaps"], edgeRisks=base["edgeRisks"]))
    return out


def distance2(p, q):
    # No rounding of reported mm before applying the limit. The artwork is on the 4.5 grid.
    return sum((round(x * UNIT) - round(y * UNIT)) ** 2 for x, y in zip(p, q))


def approach(plane, signal, ground, policy):
    """Check the straight radial approach up to the middle of the plated land."""
    target = ground["center"]
    span = math.dist(signal, target)
    stop = (ground["drill"] + ground["radius"]) / 2
    require(span > stop, "Overlapping transition and return via")
    end = tuple(b + (a-b)*stop/span for a, b in zip(signal, target))
    length, gaps, risks = plane.segment(signal, end, policy["marginMm"])
    # Only one bounded antipad interval at the signal end. No holes or slots in between.
    return all(len(v) == 1 and v[0][0] == 0 and v[0][1] < length
               and v[0][1] <= policy["viaReliefMm"] for v in (gaps, risks))


def assignment(options):
    """Maximum cardinality matching. One return cannot silently count twice."""
    used = {}

    def match(i, visited):
        for k in options[i]:
            if k in visited:
                continue
            visited.add(k)
            if k not in used or match(used[k], visited):
                used[k] = i
                return True
        return False

    for i in range(len(options)):
        match(i, set())
    return {i: k for k, i in used.items()}


def review(layout, copper, policy):
    changes, legs = runs(layout, copper, policy)
    coverage = reference_runs(layout, copper, policy, legs)
    candidates = [v for v in copper.rows if v["net"] == policy["reference"]]
    require(candidates and len(changes)*len(candidates) <= 30000, "Check reference via count or signal scope")
    cap = (Decimal(str(policy["maxDistanceMm"])) * UNIT) ** 2
    options, result = [], []
    tested = 0
    for i, change in enumerate(changes, 1):
        at = change["center"]
        nearby, eligible = [], []
        nearest = None
        for d, k in sorted((distance2(at, r["center"]), k) for k, r in enumerate(candidates)):
            row = candidates[k]
            candidate = dict(center=row["center"], distanceMm=round(math.sqrt(d)/UNIT, 8),
                             contacts=row["contacts"])
            if nearest is None:
                nearest = candidate
            if d > cap:
                break
            tested += 1
            require(tested <= 512, "Too many nearby via combinations")
            missing = [name for name in copper.planes if name not in row["contacts"]]
            blocked = [name for name, p in copper.planes.items() if name not in missing
                       and not approach(p, at, row, policy)]
            candidate.update(missing=missing, blocked=blocked)
            if not missing and not blocked:
                eligible.append(k)
            nearby.append(candidate)
        options.append(eligible)
        result.append(dict(**change, index=i, nearest=nearest, nearby=nearby))
    assigned = assignment(options)
    for i, change in enumerate(result):
        if i in assigned:
            center = candidates[assigned[i]]["center"]
            change["return"] = next(p for p in change["nearby"] if p["center"] == center)
            change["status"] = "covered"
        else:
            change["return"] = None
            change["status"] = ("shared" if options[i] else "too-far" if not change["nearby"] else
                                "plane-contact" if all(v["missing"] for v in change["nearby"]) else "blocked")
    ok = len(assigned) == len(result) and all(r["clear"] for r in coverage) and copper.checks["legend"]["clear"]
    return dict(passed=ok, covered=len(assigned), transitions=len(changes), switches=result, runs=coverage,
                signalLengthMm=round(math.fsum(v["lengthMm"] for v in coverage), 8))
