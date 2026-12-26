"""Read-only shortlist of local detours. No ranking here authorizes a board change."""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations
from math import comb

from .paths import NetGraph, Unmeasurable
from .shorten import check_trial_net, propose


def scan(layout, signal=None):
    pairs = defaultdict(list)
    if signal is not None and signal not in layout.pinmap:
        raise ValueError("Unknown signal " + signal)
    for name, pad in layout.pads.items():
        if pad["net"] and (not signal or pad["net"] == signal):
            pairs[pad["net"]].append(name)
    count = sum(comb(len(ls), 2) for ls in pairs.values())
    # Skip whole protected nets and incompatible pad layers before expanding
    # combinations. A ground pour can otherwise consume the entire scan budget.
    groups, skipped = {}, Counter()
    for net, names in sorted(pairs.items()):
        if len(names) < 2:
            continue
        possible = comb(len(names), 2)
        try:
            check_trial_net(layout, net)
        except Unmeasurable as exc:
            skipped[str(exc)] += possible
            continue
        for layer in (1, 2):
            same = [name for name in names if layout.pads[name]["layer"] == layer
                    and not layout.pads[name]["hole_mil"]]
            if len(same) > 1:
                groups[net, layer] = sorted(same)
                possible -= comb(len(same), 2)
        if possible:
            skipped["A local trial needs two surface pads on the same outer layer"] += possible
    budget = sum(comb(len(ls), 2) for ls in groups.values())
    if budget > 2048 or budget * len(layout.data["tracks"]) > 3_000_000:
        raise ValueError("Too many pad pairs. Narrow the scan with --signal or use plan --pair.")
    rows = []
    for (net, _), names in groups.items():
        try:
            graph = NetGraph(layout, net)
        except Unmeasurable as exc:
            skipped[str(exc)] += comb(len(names), 2)
            continue
        for a, b in combinations(names, 2):
            pair = a + "/" + b
            try:
                plan = propose(layout, pair, graph)
            except ValueError as exc:
                skipped[str(exc)] += 1
                continue
            choices = plan["candidates"]
            clear = [c for c in choices if not c.get("crossings")]
            best = (clear or choices)[0]
            rows.append(dict(pair=pair, net=net, pathMm=plan["pathMm"],
                             plannedPathMm=best["expectedPathMm"],
                             savedPathMm=round(plan["pathMm"] - best["expectedPathMm"], 6),
                             savedTotalMm=best["expectedTotalSavingMm"],
                             directionsWithoutCrossing=[c["name"] for c in clear],
                             crossingNets=sorted({hit["net"] for c in choices for hit in c.get("crossings", [])})))
    rows.sort(key=lambda row: (not row["directionsWithoutCrossing"], -row["savedPathMm"], row["pair"]))
    return dict(signal=signal, checkedPairs=count, screenedPairs=budget, candidates=rows, skipped=dict(skipped),
                scope="Centre-line intersections only. Check pads, pours, clearance, rules and return paths in EDA.")
