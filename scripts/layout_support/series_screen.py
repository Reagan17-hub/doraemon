"""Require all declared routes to pass on one and the same saved board."""

from __future__ import annotations

from layout_compare import named, number, require

from . import series_topology, width_spans

LENGTHS = {"maxStubMm", "maxSourceMm", "maxLoadMm", "maxLengthMm"}


def requirements(data):
    require(isinstance(data, dict) and data.keys() == {"paths"}, "Specify only paths")
    paths = data["paths"]
    require(isinstance(paths, list) and 1 <= len(paths) <= 16, "Declare one to sixteen paths")
    seen = set()
    for row in paths:
        require(
            isinstance(row, dict)
            and named(row.get("pair"))
            and len(row) >= 2
            and row.keys() <= LENGTHS | {"pair", "window"},
            "Supply a pad path and at least one explicit limit per path",
        )
        pair = row["pair"]
        require(pair not in seen, "Combine all limits for the same ordered path")
        seen.add(pair)
        for key in row.keys() & LENGTHS:
            require(number(row[key]) and 0 <= row[key] <= 1e6, "Invalid " + key)
        if "maxLoadMm" in row:
            require(len(pair.split("/")) == 4, "maxLoadMm requires exactly two ordered legs")
        if "window" in row:
            width_spans.validate(row["window"])
    return paths


def evaluate(layout, pair, limits, window):
    """The single-route view and the joint screen use the exact same measurements."""
    route = series_topology.audit(layout, pair)
    metrics = {
        "maxStubMm": route["longestStubMm"],
        "maxSourceMm": route["legs"][0]["lengthMm"],
        "maxLoadMm": route["legs"][-1]["lengthMm"],
        "maxLengthMm": route["lengthMm"],
    }
    issues = ["dangling"] if route["danglingCount"] else []
    for key, value in metrics.items():
        if limits.get(key) is not None and value > limits[key] + 1e-10:
            issues.append(key)
    width = width_spans.audit(route, window) if window else None
    if width:
        issues.extend(width["failures"])
    return {"ok": not issues, "failures": issues, "route": route, "width": width}


def measure(layout, rules):
    row = evaluate(layout, rules["pair"], rules, rules.get("window"))
    route, width = row["route"], row["width"]
    return {
        "pair": rules["pair"],
        "ok": row["ok"],
        "failures": row["failures"],
        "legs": [{k: leg[k] for k in ("from", "to", "net", "lengthMm")} for leg in route["legs"]],
        "lengthMm": route["lengthMm"],
        "longestStubMm": route["longestStubMm"],
        "inlinePads": route["inlinePads"],
        "branchPads": route["branchPads"],
        "danglingCount": route["danglingCount"],
        "width": (
            {
                k: width[k]
                for k in ("minWidthMm", "maxWidthMm", "longestRunMm", "totalMm", "percent", "runCount")
            }
            if width
            else None
        ),
    }


def screen(boards, paths):
    """Drain the entire input even after a match. A bad pairing must invalidate the batch."""
    candidates = []
    seen = set()
    for layout, evidence in boards:
        require(layout.sha not in seen, "Duplicate snapshot in screen")
        seen.add(layout.sha)
        checks = [measure(layout, row) for row in paths]
        candidates.append(dict(**evidence, ok=all(c["ok"] for c in checks), checks=checks))
    matched = [b["name"] for b in candidates if b["ok"]]
    return {
        "ok": bool(matched),
        "decision": "matched" if matched else "review",
        "matched": matched,
        "requirements": paths,
        "candidates": candidates,
    }
