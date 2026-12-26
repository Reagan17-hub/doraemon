"""Build a portable view of replayed trials. No editor or external assets."""
from __future__ import annotations

import math
from pathlib import Path

from layout_compare import Layout, canonical, decode, digest, number, require


def confirmed_points(candidate, attempt):
    # A DRC violation can be about a pad or a different net, or have no coordinates.
    # Highlight only native track-to-track positions that coincide with a prediction.
    rows = attempt["checks"].get("after", {}).get("violations") or []
    matches = []
    for issue in rows:
        pos = issue.get("position") or {}
        if not (issue.get("obj1Type") == issue.get("obj2Type") == "Track"
                and all(number(pos.get(axis)) for axis in ("x", "y"))):
            continue
        mm = [pos["x"]*.0254, pos["y"]*.0254]
        layers = issue.get("layerIds")
        if not isinstance(layers, list) or not all(type(n) is int for n in layers):
            continue
        for hit in candidate["crossings"]:
            if hit["layer"] in layers and math.dist(hit["pointMm"], mm) < .0001:
                matches.append(dict(pointMm=mm, layer=hit["layer"], net=hit["net"], existing=hit["existing"],
                                    issue=issue.get("errorType") or "DRC"))
    return matches


def visual(root, verified):
    """Keep only the necessary evidence. Never embed project paths or source documents."""
    baseline = Layout.load(root/"baseline.json")
    plan_bytes = (root/"plan.json").read_bytes()
    result = decode(plan_bytes)
    require(verified["replayed"] and baseline.sha == result["snapshotSha256"]
            and result["pair"] == verified["pair"], "Refresh the trial before generating a review")
    plan, branches = result.get("plan"), []
    for candidate, row in zip(plan["candidates"] if plan else [], verified["attempts"]):
        post = row["checks"]["after"]
        branches.append(dict(name=row["name"], status=row["status"], failures=row.get("failures", []),
                             selected=row["project"] is not None and row["project"] == verified["selectedProject"],
                             path=candidate["expectedPathMm"] if row["status"] == "rejected" else row["pathMm"],
                             totalSaving=(candidate["expectedTotalSavingMm"] if row["status"] == "rejected"
                                          else row["savedTotalMm"]),
                             add=candidate["add"], remove=candidate["remove"], crossings=candidate["crossings"],
                             confirmed=confirmed_points(candidate, row), drc=post.get("state"),
                             issues=post.get("totalCount"), ratlines=post.get("ratlines")))
    return dict(name=root.name, pair=verified["pair"], decision=verified["decision"], branches=branches,
                measured=result.get("measured"), reason=result.get("reason"),
                net=plan["net"] if plan else None, layer=plan["layer"] if plan else None,
                snapshot=baseline.sha, plan=digest(plan_bytes), board=baseline.drawing())


def render_review(cases):
    template = Path(__file__).resolve().parents[2]/"resources"/"trace-trial.template.html"
    payload = canonical(cases).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return template.read_text("utf-8").replace("__TRIAL_CASES__", payload)
