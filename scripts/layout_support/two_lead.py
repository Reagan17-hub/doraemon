"""Two independently measured top leads and one approved rigid translation on a board copy."""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from dataclasses import dataclass

from layout_compare import canonical, named, number, require

from . import bypass_geometry as geo
from .bypass_legend import check_artwork
from .shorten import alternatives, exact_key, track_key

MINIMA = {"minClearanceMm": "clearanceMm", "minFootprintGapMm": "footprintGapMm"}


@dataclass(frozen=True)
class Leads:
    part: str
    prefix: str
    sides: tuple[str, str]
    maxima: dict
    priorities: tuple
    identify: Callable
    exact: bool = False

    def order(self, rules):
        return list(dict.fromkeys((rules["priority"], *self.priorities, self.sides[0] + "GapMm")))

    def rank(self, row, rules):
        return tuple(row[k] for k in self.order(rules))

    def policy(self, obj, fields):
        if isinstance(obj, dict) and "printProfile" in obj:
            from .bypass_print import profile

            base = self.policy({k: v for k, v in obj.items() if k != "printProfile"}, fields)
            return {**base, "printProfile": profile(obj["printProfile"])}
        required = (
            fields
            | self.maxima.keys()
            | MINIMA.keys()
            | {"offsetsMil", "chamferMil", "marginMm", "minTextGapMm"}
        )
        require(
            isinstance(obj, dict) and obj.keys() == required,
            f"Supply exactly these {self.part} fields: " + ", ".join(sorted(required)),
        )
        for k in fields:
            require(named(obj[k]) and len(obj[k]) <= 160 and obj[k] == obj[k].strip(), "Invalid " + k)
        require(obj["priority"] in self.priorities, "Check priority")
        for k in required - fields - {"offsetsMil"}:
            require(
                number(obj[k]) and 0 <= obj[k] <= 1000 and (obj[k] > 0 or k == "marginMm"), "Invalid " + k
            )
        sites = obj["offsetsMil"]
        require(isinstance(sites, list) and len(sites) <= 12, "Specify up to twelve approved translations")
        seen = {(0, 0)}
        for row in sites:
            require(
                isinstance(row, list)
                and len(row) == 2
                and all(number(v) and abs(v) <= 5000 and v == round(v, 1) for v in row)
                and tuple(row) not in seen,
                "Use distinct nonzero [dx,dy] translations on the 0.1 mil grid. In-place is implicit.",
            )
            seen.add(tuple(row))
        require(round(obj["chamferMil"], 1) == obj["chamferMil"], "Chamfer must use 0.1 mil steps")
        first, second = self.sides
        require(all(len(obj[k].split("/")) == 2 for k in self.sides), "Name two pad pairs")
        return {**obj, "pair": obj[first] + "/" + obj[second], "terminalMm": 0.0}

    def mobile(self, rules):
        return rules[self.sides[0]].split("/")[1].rsplit(".", 1)[0]

    def measure(self, plane, rules, origin, paths, widths, lands, neighbours):
        pitch, clearance, problems = neighbours.check(paths, widths, lands)
        legs = []
        for i, (path, width) in enumerate(zip(paths, widths, strict=True)):
            pins = neighbours.names[2 * i : 2 * i + 2]
            points = [geo.mm(q) for q in path]
            span = math.fsum(math.dist(a, b) for a, b in itertools.pairwise(points))
            straight = math.dist(points[0], points[-1])
            first, last = (geo.box(lands[n]) for n in pins)
            gap = geo.gap(first, last)
            projection = plane.assess(points, width, rules["marginMm"], (None, None), 0.0)
            if not projection["clear"]:
                problems.append(self.sides[i] + " lacks continuous ground coverage")
            legs.append(
                {
                    "pins": list(pins),
                    "widthMm": width,
                    "points": points,
                    "lengthMm": span,
                    "padGapMm": gap,
                    "excessMm": round(span - straight, 8),
                    "gapMm": projection["gapMm"],
                    "riskMm": projection["riskMm"],
                }
            )
        values = {"clearanceMm": clearance, "footprintGapMm": pitch}
        for label, leg in zip(self.sides, legs, strict=True):
            values[label + "Mm"] = leg["lengthMm"]
            values[label + "GapMm"] = leg["padGapMm"]
        values["totalMm"] = legs[0]["lengthMm"] + legs[1]["lengthMm"]
        values["worstMm"] = max(leg["lengthMm"] for leg in legs)
        # Test before rounding. Printed metrics and ordering use the same precision.
        for key, metric in self.maxima.items():
            if values[metric] > rules[key] + 1e-10:
                problems.append(key)
        for key, metric in MINIMA.items():
            if values[metric] < rules[key] - 1e-10:
                problems.append(key)
        for leg in legs:
            for key in ("lengthMm", "padGapMm"):
                leg[key] = round(leg[key], 8)
        return dict(
            eligible=not problems,
            failures=problems,
            centerMil=[x / 10 for x in origin],
            lands={k: lands[k] for k in neighbours.names},
            legs=legs,
            **{k: round(v, 8) for k, v in values.items()},
        )

    def audit(self, layout, plane, rules, explore=True, *, export_passed=True):
        names = self.identify(layout, rules)
        ref = self.mobile(rules)
        lands = geo.pads(layout, plane, names)
        paths, widths, remove, fixed = geo.leads(layout, names, exact=self.exact)
        neighbours = geo.Neighbours(layout, names, lands, fixed)
        origin = geo.origin(layout.parts[ref])
        baseline = self.measure(plane, rules, origin, paths, widths, lands, neighbours)
        if not export_passed:
            baseline["eligible"] = False
            baseline["failures"].append("minTextGapMm")
        require(
            not neighbours.check(paths, widths, lands)[2], "Resolve shared copper before moving this part"
        )
        plan = dict(
            baseline=baseline,
            pair=rules["pair"],
            **{self.part: ref},
            nets=neighbours.nets,
            priorities=self.order(rules),
            positions=[],
            shortlist=[],
            stop=None,
            screened=0,
            skipped=[],
        )
        if not explore:
            return plan
        a, b = paths[0][0], paths[0][-1]
        c, d = paths[1][0], paths[1][-1]
        chamfer = round(rules["chamferMil"] * geo.MIL)
        options = []
        existing = sorted(map(track_key, remove))
        for i, offset in enumerate([[0, 0], *rules["offsetsMil"]]):
            ticks = tuple(round(v * 10) for v in offset)
            dest = geo.shift(origin, ticks)
            delta = tuple(v * geo.TICK for v in ticks)
            translated = geo.moved_lands(lands, names, delta)
            first = choices(a, geo.shift(b, delta), chamfer)
            second = choices(geo.shift(c, delta), d, chamfer)
            name = f"{self.prefix}{i:02d}"
            ranked = []
            for routes in itertools.product(first, second):
                add = geo.segments(routes, neighbours.nets, widths)
                if sorted(map(track_key, add)) == existing:
                    continue
                row = self.measure(plane, rules, dest, routes, widths, translated, neighbours)
                plan["screened"] += 1
                ranked.append(
                    (
                        (
                            not row["eligible"],
                            # If no route qualifies, show a clear route that misses a length
                            # target before showing a tempting shortcut across another pad.
                            bool(set(row["failures"]) - self.maxima.keys()),
                            len(row["failures"]),
                            self.rank(row, rules),
                            len(add),
                            -row["clearanceMm"],
                        ),
                        row,
                        add,
                    )
                )
            if not ranked:
                plan["skipped"].append({"name": name, "offsetMil": offset, "reason": "no distinct route"})
                continue
            _, row, add = min(ranked, key=lambda r: r[0])
            plan["positions"].append(dict(name=name, **row))
            if row["eligible"] and (
                not baseline["eligible"] or self.rank(row, rules) < self.rank(baseline, rules)
            ):
                edit = {
                    "name": name,
                    "ref": ref,
                    "originMil": baseline["centerMil"],
                    "targetMil": row["centerMil"],
                    "offsetMil": offset,
                    "remove": remove,
                    "add": add,
                }
                options.append((self.rank(row, rules), edit))
        plan["shortlist"] = [e for _, e in sorted(options, key=lambda row: row[0])[:2]]
        if not plan["shortlist"]:
            plan["stop"] = (
                "No better eligible route" if baseline["eligible"] else "No approved site qualifies"
            )
        return plan

    def check_translation(self, base, changed, rules, nets, edit=None):
        """A genuine move translates *both* pad flashes. Compare every other primitive as well."""
        ref = self.mobile(rules)
        original, after = base.layout, changed.layout
        names = self.identify(original, rules)
        require(names == self.identify(after, rules), "Selected pins changed")
        result = after.evaluate(original, {"allowMove": [ref], "minimize": ["total"]}, nets)
        require(result["eligible"], "Readback rejected. " + " | ".join(result["failures"]))
        require(
            sorted(map(canonical, original.data["vias"])) == sorted(map(canonical, after.data["vias"])),
            "Vias changed",
        )
        old, new = (geo.origin(view.parts[ref]) for view in (original, after))
        ticks = tuple(y - x for x, y in zip(old, new, strict=True))
        offset = [v / 10 for v in ticks]
        require(offset == [0, 0] or offset in rules["offsetsMil"], "Part moved to an unapproved site")
        if edit is not None:
            require(
                edit["ref"] == ref
                and edit["offsetMil"] == offset
                and edit["originMil"] == [v / 10 for v in old]
                and edit["targetMil"] == [v / 10 for v in new],
                "Unexpected part translation",
            )
        expected = geo.moved_lands(base.plane.top_lands, names, tuple(v * geo.TICK for v in ticks))
        require(expected == changed.plane.top_lands, "Top pad flashes differ from the exact translation")
        check_artwork(base, changed, offset)
        fixed = []
        for layout in (original, after):
            _, widths, _, rest = geo.leads(layout, names, exact=self.exact)
            fixed.append((widths, sorted(map(exact_key if self.exact else track_key, rest))))
        require(fixed[0] == fixed[1], "Changed lead widths or neighbouring traces")
        require(
            base.registration["referenceSha256"] == changed.registration["referenceSha256"],
            "Ground artwork or drill locations changed",
        )


def choices(a, b, chamfer):
    """Finite search of monotone axis/45-degree runs. Do not generate a square inside corner."""
    if a == b:
        return
    for _, pts in alternatives(a, b):
        yield pts
    x, y = a
    u, v = b
    if min(abs(u - x), abs(v - y)) > chamfer:
        dx = chamfer if u > x else -chamfer
        dy = chamfer if v > y else -chamfer
        yield (a, (x, v - dy), (x + dx, v), b)
        yield (a, (u - dx, y), (u, y + dy), b)
