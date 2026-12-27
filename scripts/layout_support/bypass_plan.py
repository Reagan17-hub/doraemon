"""One user-selected IC, one two-pad bypass capacitor, two independently measured surface paths."""

from __future__ import annotations

from layout_compare import angle, require

from .paths import parse_pair
from .two_lead import Leads

MAXIMA = {
    "maxPowerMm": "powerMm",
    "maxReturnMm": "returnMm",
    "maxTotalMm": "totalMm",
    "maxPowerGapMm": "powerGapMm",
}
PRIORITIES = ("totalMm", "powerMm", "returnMm", "worstMm")
FIELDS = {"power", "return", "rail", "reference", "capacitorPart", "priority"}


def policy(obj):
    rules = LEADS.policy(obj, FIELDS)
    require(rules["rail"] != rules["reference"], "Check power and reference nets")
    return rules


def identify(layout, rules):
    require(
        all(len(rules[k].split("/")) == 2 for k in ("power", "return")),
        "Name IC.supply/C.power and C.return/IC.ground",
    )
    names = parse_pair(rules["pair"], layout.pads)
    a, b, c, d = [layout.pads[n] for n in names]
    ref = mobile(rules)
    require(
        a["ref"] == d["ref"] and a["ref"] != ref and b["ref"] == c["ref"] == ref,
        "Choose the same IC and one distinct two-pin capacitor",
    )
    require(
        a["net"] == rules["rail"] and c["net"] == rules["reference"],
        "Power or return polarity does not match the named nets",
    )
    part = layout.parts[ref]
    require(
        ref.upper().startswith("C")
        and part["supplierPart"] == rules["capacitorPart"]
        and part["layer"] == 1
        and not part["primitiveLock"]
        and angle(part) % 90 == 0,
        "Check the unlocked top capacitor, stock number and orientation",
    )
    require(
        layout.parts[a["ref"]]["layer"] == 1 and layout.parts[a["ref"]]["primitiveLock"],
        "Lock the top IC before the trial",
    )
    require(
        not any(
            layout.rules.get(k) for k in ("regions", "differentialPairs", "lengthGroups", "padPairGroups")
        ),
        "Review region, pair and matching constraints in EDA first",
    )
    require(
        len(layout.data["tracks"]) <= 1000 and len(layout.pads) + len(layout.data["vias"]) <= 500,
        "Use a local two-layer trial board within the search budget",
    )
    return names


LEADS = Leads("capacitor", "cap-", ("power", "return"), MAXIMA, PRIORITIES, identify)
mobile = LEADS.mobile
audit = LEADS.audit
rank = LEADS.rank
check_translation = LEADS.check_translation
