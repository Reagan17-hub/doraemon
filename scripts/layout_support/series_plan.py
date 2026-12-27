"""Move one explicitly identified source series resistor on an unbranched two-net path."""

from __future__ import annotations

from layout_compare import angle, require

from . import series_topology
from .paths import parse_pair
from .two_lead import Leads

FIELDS = {"source", "load", "sourceNet", "loadNet", "resistorPart", "reference", "priority"}
MAXIMA = {
    "maxSourceMm": "sourceMm",
    "maxLoadMm": "loadMm",
    "maxTotalMm": "totalMm",
    "maxSourceGapMm": "sourceGapMm",
}


def policy(obj):
    rules = LEADS.policy(obj, FIELDS)
    require(
        len({rules[k] for k in ("sourceNet", "loadNet", "reference")}) == 3,
        "Specify distinct driver, load and reference nets",
    )
    return rules


def identify(layout, rules):
    names = parse_pair(rules["pair"], layout.pads)
    drv, left, right, load = (layout.pads[n] for n in names)
    ref = mobile(rules)
    require(
        len({drv["ref"], ref, load["ref"]}) == 3
        and left["ref"] == right["ref"] == ref
        and drv["net"] == rules["sourceNet"]
        and load["net"] == rules["loadNet"],
        "Check the declared driver / resistor / load, net order and resistor terminals",
    )
    part = layout.parts[ref]
    require(
        ref.upper().startswith("R")
        and part.get("supplierPart") == rules["resistorPart"]
        and not part["primitiveLock"]
        and angle(part) % 90 == 0
        and all(layout.parts[p["ref"]]["layer"] == p["layer"] == 1 for p in (drv, left, right, load))
        and all(layout.parts[p["ref"]]["primitiveLock"] for p in (drv, load)),
        "Lock the top driver and receiver. Verify the unlocked top resistor, orientation and stock number",
    )
    require(
        not any(
            layout.rules.get(k) for k in ("regions", "differentialPairs", "lengthGroups", "padPairGroups")
        )
        and len(layout.data["tracks"]) <= 1000
        and len(layout.pads) + len(layout.data["vias"]) <= 500,
        "Review routing constraints and board size before a local two-layer trial",
    )
    route = series_topology.audit(layout, rules["pair"], editing=True)
    require(
        not route["switches"]
        and not route["inlinePads"]
        and not route["stubCount"]
        and all(len(layout.pinmap[net]) == 2 for net in (drv["net"], load["net"])),
        "Use path for inspection. Only two independent, unbranched two-pin nets may be edited",
    )
    return names


LEADS = Leads(
    "resistor",
    "res-",
    ("source", "load"),
    MAXIMA,
    ("totalMm", "sourceMm", "loadMm", "worstMm"),
    identify,
    exact=True,
)
mobile = LEADS.mobile
audit = LEADS.audit
rank = LEADS.rank
check_translation = LEADS.check_translation
