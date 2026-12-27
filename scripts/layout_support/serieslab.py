"""Rebuild a saved SeriesLab control with a variant-specific review in JLCEDA Pro."""

from __future__ import annotations

from layout_compare import decode, digest, require

from . import series_topology, width_spans
from .looplab import Lab, rebuild
from .plane_review import TEMPLATE, fill_template

LAB = Lab("SeriesLab", 8, 24, 2)
TRACKS = {"straight": 34, "inline": 33, "dogleg": 36, "neck20": 36, "neck120": 36, "hook": 38}


def diagnostic(variant):
    def render(evidence, net_data, rules):
        neck = variant.startswith("neck")
        pair = rules["pair"] if neck else "J1.2/U1.2"
        route = series_topology.audit(evidence.layout, pair)
        window = decode((LAB.root / "width.json").read_bytes()) if neck else None
        width = width_spans.audit(route, window) if window else None
        issues = width["failures"] if neck else (["maxStubMm"] if route["longestStubMm"] > 2 else [])
        row = {
            "ok": not issues,
            "name": variant,
            "snapshotSha256": evidence.layout.sha,
            "gerberSha256": evidence.registration["gerberSha256"],
            "failures": issues,
            "route": route,
            "width": width,
            "moved": [],
        }
        data = {
            "kind": "path",
            "pair": pair,
            "decision": "review" if issues else "measured",
            "items": [row],
            "reference": "GND",
            "netSha256": digest(net_data),
            "window": window,
            "limits": {"maxStubMm": None if neck else 2, "maxSourceMm": None},
        }
        return fill_template(TEMPLATE.with_name("series-trial.template.html"), data), {
            "pathDecision": data["decision"],
            "path": row,
        }

    return render


def demo(args, method):
    key = args.variant
    require(key in TRACKS, "Unknown SeriesLab control")
    return rebuild(
        args,
        method,
        LAB,
        TRACKS[key],
        {"variant": key},
        "policy.json",
        placement="placement-inline.json" if key == "inline" else "placement.json",
        review_path=None if key in ("straight", "hook") else diagnostic(key),
    )
