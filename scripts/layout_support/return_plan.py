"""Propose positions for named, free reference vias on an audited local copy only."""
from __future__ import annotations

import math

from layout_compare import number, require
from .plane_binding import distance
from .return_artwork import contact
from .return_bundle import free
from .return_paths import approach


def proposal(item, config):
    require(set(config) == {"viaCentersMm", "offsetMm", "clearanceMm"}, "Use an explicit return via allowlist")
    src, offset, gap = config["viaCentersMm"], config["offsetMm"], config["clearanceMm"]
    require(number(offset) and 0 < offset <= item.policy["maxDistanceMm"] and number(gap) and 0 < gap <= 100
            and isinstance(src, list) and 0 < len(src) <= 64
            and all(isinstance(p, list) and len(p) == 2 and all(number(n) and 0 <= n <= 10000 for n in p)
                    for p in src) and len(set(map(tuple, src))) == len(src),
            "Check distinct via centres, offset and clearance in mm")
    data, ref = item.copper, item.policy["reference"]
    targets = [c for c in item.report["switches"] if not c["return"]]
    require(targets and len(targets) == len(src), "Supply one independent free return via per uncovered transition")
    used = {c["return"]["center"] for c in item.report["switches"] if c["return"]}
    candidates = {}
    for row, via in zip(data.rows, item.view.data["vias"], strict=True):
        if list(row["center"]) not in src:
            continue
        require(free(via, item.view, ref) and row["center"] not in used, "Check via lock, trace, pad or prior use")
        candidates[row["center"]] = row
    require(len(candidates) == len(src), "Via centre is absent or not unique")
    keep = [(p, math.hypot(w, h)/2) for p, (_, w, h) in data.top.pads]
    keep.extend((v["center"], v["radius"]) for v in data.rows)
    tracks = data.top.tracks + data.bottom.tracks
    plans = []
    for switch in targets:
        signal = switch["center"]
        # A deterministic local candidate, not an optimizer. Never move a second via implicitly.
        start = min(candidates, key=lambda k: (math.dist(k, signal), k))
        row = candidates.pop(start)
        via = row["radius"]
        for x, y in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            end = round(signal[0] + x*offset, 5), round(signal[1] + y*offset, 5)
            if end == start or min(end) < 0 or math.dist(signal, end) > item.policy["maxDistanceMm"] + 1e-10:
                continue
            if any(abs(v - round(v/.00254)*.00254) > 1e-9 for v in (*start, *end)):
                continue
            if any(math.dist(end, p) < via+r+gap for p, r in keep if p != start):
                continue
            if any(distance(end, a, b) < via+w/2+gap for a, b, w in tracks):
                continue
            if not all(contact(plane, end, via, data.holes)
                       and approach(plane, signal, {**row, "center": end}, item.policy)
                       for plane in data.planes.values()):
                continue
            keep.append((end, via))
            plans.append(dict(index=switch["index"], fromMm=start, toMm=end, net=ref,
                              diameterMm=round(2*via, 8), drillMm=round(2*row["drill"], 8)))
            break
        else:
            raise ValueError("No clear cardinal site in the current artwork for transition " + str(switch["index"]))
    return dict(source=item.report["manifestSha256"], moves=plans, requiresReopen=True)
