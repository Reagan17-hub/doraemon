"""Widen exactly one measured top trace. Never move a junction, pad or neighbouring trace."""

from __future__ import annotations

import math
from collections import Counter
from copy import deepcopy

import trace_trial as files
from layout_compare import named, number, require

from . import series_topology, width_spans
from .bypass_legend import check_artwork
from .bypass_print import profile
from .editor import sessions
from .paths import GRID, cross, vector
from .plane_review import TEMPLATE, fill_template
from .shorten import line, track_key

FIELDS = {
    "mode",
    "pair",
    "net",
    "reference",
    "fromMil",
    "toMil",
    "maxChangeMm",
    "window",
    "marginMm",
    "minTextGapMm",
}


def policy(obj):
    require(
        isinstance(obj, dict) and obj.keys() - {"printProfile"} == FIELDS and obj["mode"] == "widthOnly",
        "Use an explicit widthOnly policy",
    )
    require(
        all(named(obj[k]) and obj[k] == obj[k].strip() for k in ("pair", "net", "reference"))
        and obj["net"] != obj["reference"],
        "Check the named signal and reference",
    )
    for k in ("fromMil", "toMil", "maxChangeMm", "marginMm", "minTextGapMm"):
        require(number(obj[k]) and 0 <= obj[k] <= 1000 and (obj[k] > 0 or k == "marginMm"), "Invalid " + k)
    window = width_spans.validate(obj["window"])
    require(
        all(obj[k] == round(obj[k], 1) for k in ("fromMil", "toMil"))
        and obj["fromMil"] * 0.0254 < window["minWidthMm"] - 1e-10
        and window["minWidthMm"] - 1e-10 <= obj["toMil"] * 0.0254 <= window["maxWidthMm"] + 1e-10,
        "Widen from below the window to a permitted width on the 0.1 mil grid",
    )
    if "printProfile" in obj:
        profile(obj["printProfile"])
    return dict(obj, terminalMm=0.0)


def _point(p):
    return tuple(round(v * GRID) for v in p)


def _straight(a, b, c):
    u, v = vector(a, b), vector(b, c)
    return not cross(u, v) and u[0] * v[0] + u[1] * v[1] > 0


def _continuous(route):
    """Index physical runs in path order, independently of editor IDs and save-time splitting."""
    result = deepcopy(route)
    index = 0
    for leg in result["legs"]:
        rows = []
        for s in leg["segments"]:
            if (
                rows
                and rows[-1]["end"] == s["start"]
                and rows[-1]["layer"] == s["layer"]
                and rows[-1]["widthMm"] == s["widthMm"]
                and _straight(_point(rows[-1]["start"]), _point(s["start"]), _point(s["end"]))
            ):
                rows[-1]["end"] = s["end"]
            else:
                rows.append(dict(s, track=index))
                index += 1
        leg["segments"] = rows
        leg["lengthMm"] = math.fsum(math.dist(_point(s["start"]), _point(s["end"])) / GRID for s in rows)
    result["lengthMm"] = math.fsum(leg["lengthMm"] for leg in result["legs"])
    result["segmentIndex"] = "continuous-path-order"
    return result


def _merge(leg, coverage, old, new):
    """Pro can replace a 10/8/10 straight leg with one new 10 mil primitive."""
    rows = leg["segments"]
    if len(coverage) != 3 or len(rows) != 3 or coverage[1] != old:
        return None
    if any(t["primitiveLock"] or t["width_mm"] != new["width_mm"] for t in coverage[::2]):
        return None
    pts = [_point(rows[0]["start"]), *(_point(s["end"]) for s in rows)]
    if not all(_straight(*pts[i : i + 3]) for i in (0, 1)) or any(
        sorted((a, b)) != list(track_key(t)[-2:]) for a, b, t in zip(pts[:-1], pts[1:], coverage, strict=True)
    ):
        return None
    return {"remove": coverage, "add": [line(1, old["net"], new["width_mm"], pts[0], pts[-1])]}


def measured(route, plane, rules):
    route = _continuous(route)
    stats = width_spans.audit(route, rules["window"])
    problems = list(stats["failures"])
    for leg in route["legs"]:
        rows = leg["segments"]
        points = [rows[0]["start"], *(r["end"] for r in rows)]
        widths = [r["widthMm"] for r in rows]
        cover = plane.assess(points, widths[0], rules["marginMm"], (None, None), 0.0, widths=widths)
        if not cover["clear"]:
            problems.append("ground:" + leg["net"])
    return {
        "eligible": not problems,
        "failures": problems,
        "lengthMm": route["lengthMm"],
        "route": route,
        "width": stats,
    }


def audit(layout, plane, rules, explore=True, *, export_passed=True):
    require(
        not any(
            layout.rules.get(k) for k in ("regions", "differentialPairs", "lengthGroups", "padPairGroups")
        ),
        "Review routing groups in EDA before changing widths",
    )
    require(export_passed, "Check existing legend first. Widening cannot fix it")
    route = series_topology.audit(layout, rules["pair"], editing=True)
    require(
        not route["switches"]
        and not route["stubCount"]
        and not route["inlinePads"]
        and all(layout.pads[p]["layer"] == 1 for p in rules["pair"].split("/"))
        and all(s["layer"] == 1 for leg in route["legs"] for s in leg["segments"]),
        "Use path for inspection. Width trials require unbranched top SMD runs",
    )
    targets = [leg for leg in route["legs"] if leg["net"] == rules["net"]]
    require(len(targets) == 1, "Identify the affected leg by its net")
    base = measured(route, plane, rules)
    result = {"pair": rules["pair"], "baseline": base, "positions": [], "shortlist": [], "stop": None}
    if not explore:
        return result
    if base["eligible"]:
        result["stop"] = "Limits already met"
        return result
    # A run in the report may span several physical lines. Editing is restricted
    # to exactly one complete, unlocked primitive in the original snapshot.
    bad = width_spans.audit(route, rules["window"])["runs"]
    if len(bad) != 1 or len(bad[0]["tracks"]) != 1 or bad[0]["net"] != rules["net"]:
        result["stop"] = "Need exactly one out-of-window segment on the authorised net"
        return result
    run = bad[0]
    old = layout.data["tracks"][run["tracks"][0]]
    if (
        old["primitiveLock"]
        or abs(old["width_mm"] - rules["fromMil"] * 0.0254) > 1e-9
        or run["lengthMm"] > rules["maxChangeMm"] + 1e-10
    ):
        result["stop"] = "Check segment lock, starting width and maximum authorised length"
        return result
    # Match the editor snapshot exactly, including e.g. 12 mil * .0254.
    new = dict(old, width_mm=rules["toMil"] * 0.0254)
    proposed = deepcopy(route)
    hits = [s for s in proposed["legs"][run["leg"]]["segments"] if s["track"] == run["tracks"][0]]
    require(
        len(hits) == 1 and math.isclose(run["lengthMm"], old["length_mm"], abs_tol=1e-7),
        "Do not widen a partial line",
    )
    hits[0]["widthMm"] = new["width_mm"]
    future = measured(proposed, plane, rules)
    name = "res-width"
    result["positions"].append(dict(name=name, **future))
    if future["eligible"]:
        leg = targets[0]
        coverage = [layout.data["tracks"][s["track"]] for s in leg["segments"]]
        require(
            Counter(map(track_key, coverage))
            == Counter(track_key(t) for t in layout.data["tracks"] if t["net"] == rules["net"]),
            "The target leg must cover every physical line exactly once",
        )
        edit = {
            "name": name,
            "net": rules["net"],
            "remove": [old],
            "add": [new],
            "fromMil": rules["fromMil"],
            "toMil": rules["toMil"],
            "maxChangeMm": rules["maxChangeMm"],
            "ends": [leg["from"], leg["to"]],
            "coverage": coverage,
        }
        merge = _merge(leg, coverage, old, new)
        if merge:
            edit["merge"] = merge
        result["shortlist"].append(edit)
    else:
        result["stop"] = "Projected width or reference margin does not qualify"
    return result


def edit(editor, layout, plan, edit):
    editor.owned(sessions(editor.binary))
    pins = [layout.pads[k] for k in edit["ends"]]
    require(
        sum(track_key(t) == track_key(edit["remove"][0]) for t in layout.data["tracks"]) == 1,
        "Missing width target",
    )
    cfg = dict(
        **editor.scope,
        copyName=editor.index.stem,
        **edit,
        pins=[dict(p, id=layout.parts[p["ref"]]["primitiveId"]) for p in pins],
    )
    receipt = editor.invoke("retune_trace", "__WIDTH_TRIAL__", cfg)
    if receipt.get("ok") is True:
        require(all(receipt.get(k) == v for k, v in editor.scope.items()), "Wrong PCB after width edit")
    return receipt


def resolve_change(before, after, edit):
    delta = edit.get("merge", edit)
    require(
        len(before.data["tracks"]) - len(after.data["tracks"]) == len(delta["remove"]) - len(delta["add"]),
        "Unexpected line count after width edit",
    )
    return delta


def compare(base, changed, rules, nets, edit):
    files.assert_scope(base.layout, changed.layout, nets)
    check_artwork(base, changed, (0, 0))
    require(base.plane.top_lands == changed.plane.top_lands, "Changed top pad flashes")


def render(layout, plane, rules, plan, record):
    record = record or {}
    attempts = record.get("attempts", [])
    trial = attempts[0] if attempts else None
    rows = []
    for i, row in enumerate([plan["baseline"], *plan["positions"]]):
        status = "baseline" if i == 0 else trial["status"] if trial else "planned"
        evidence = (
            (record.get("registration") or record.get("baseline", {}).get("registration"))
            if not i
            else (trial.get("registration") if trial else None)
        )
        rows.append(
            {
                "name": "原板" if not i else "复验" if status in ("review", "verified") else "预测",
                "ok": row["eligible"] and status in ("baseline", "verified"),
                "snapshotSha256": layout.sha if not i else trial.get("snapshotSha256") if trial else None,
                "gerberSha256": (evidence or {}).get("gerberSha256"),
                "moved": [],
                "status": status,
                "route": row["route"],
                "width": row["width"],
                "failures": row["failures"],
            }
        )
    data = {
        "kind": "path",
        "pair": rules["pair"],
        "items": rows,
        "widthOnly": True,
        "limits": {},
        "window": rules["window"],
        "decision": record.get("decision", "plan"),
        "selectedProject": record.get("selectedProject"),
        "stop": plan["stop"],
        "checks": trial["checks"] if trial else None,
        "reference": rules["reference"],
        "removed": trial.get("removed") if trial else None,
        "added": trial.get("added") if trial else None,
        "policy": {k: rules[k] for k in ("fromMil", "toMil", "maxChangeMm", "net", "marginMm")},
    }
    return fill_template(TEMPLATE.with_name("series-trial.template.html"), data)
