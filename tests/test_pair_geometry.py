"""Controlled JLCEDA exports and elementary counterexamples for differential routing."""

import copy
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pair_trial as tool
import plane_trial as plane
from layout_compare import Layout, decode, read_pin_map
from layout_support import pair_geometry as geo
from layout_support import pair_plan as plan
from layout_support import plane_binding as bind
from layout_support import plane_gerber as gb
from layout_support.shorten import check_trial_net
from skill_router import find_tools

EX = ROOT / "examples/pairlab"
NET = EX / "PairLab.net"
NETS = read_pin_map(NET.read_bytes())
RULES = decode((EX / "policy.json").read_bytes())
WATCH = decode((EX / "watch.json").read_bytes())


def load(name):
    return Layout.load(EX / (name + ".json")), (EX / (name + ".layers.zip")).read_bytes()


def evidence(name):
    return plane.assess(*load(name), RULES, NETS)


def audit(name, rules=RULES, explore=False):
    ev = evidence(name)
    return plan.audit(ev.layout, ev.plane, plan.policy(rules), explore=explore)


class Geometry(unittest.TestCase):
    def test_breakpoints_in_both_directions_and_vertical(self):
        # The positive trace climbs first. Both traces have the same total length.
        p = [(0, 2), (1, 3), (4, 3), (5, 2), (10, 2)]
        n = [(0, 0), (5, 0), (6, -1), (9, -1), (10, 0)]
        for axis, sign in [(0, 1), (0, -1), (1, 1), (1, -1)]:

            def transform(path, sign=sign, axis=axis):
                return [((sign * x, y) if axis == 0 else (y, sign * x)) for x, y in path]

            paths = transform(p), transform(n)
            self.assertEqual(geo.direction(*paths), (axis, sign))
            curve = geo.profile(*paths, axis, sign)
            self.assertEqual([r["stationMm"] for r in curve], [0, 1, 4, 5, 6, 9, 10])
            self.assertAlmostEqual(curve[-1]["deltaMm"], 0)
            self.assertAlmostEqual(max(x["deltaMm"] for x in curve), 2 * (math.sqrt(2) - 1))

    def test_no_common_position_for_reverse_or_misaligned_ends(self):
        for leg in (
            [(1, 1), (3, 1)],
            [(0, 1), (4, 1)],
            [(0, 1), (1, 1), (1, 2), (3, 1)],
            [(0, 1), (2, 1), (1, 2), (3, 1)],
        ):
            self.assertEqual(geo.direction([(0, 0), (3, 0)], leg), (None, None))

    def test_project_both_halves_and_trim_actual_intervals(self):
        data = geo.parallel_intervals(
            [(0, 0), (3, 0), (8, 0)], [(1, 1), (4, 1), (6, 1)], [0.2, 0.2], [0.4, 0.4], 0.7, 0.7
        )
        self.assertAlmostEqual(data["pairedMm"], 5)
        self.assertEqual([(e["kind"], e["lengthMm"]) for e in data["outside"]], [("start", 1), ("end", 2)])

    def test_parallel_does_not_count_a_crossing_or_infinite_extension(self):
        for mate in [[(5, 1), (7, 1)], [(0, 1), (4, 1.1)], [(4, 1), (0, 1)], [(0, 1.1), (4, 1.1)]]:
            d = geo.parallel_intervals([(0, 0), (4, 0)], mate, [0.2], [0.2], 0.75, 0.85)
            self.assertEqual(d["pairedMm"], 0)
            self.assertEqual(d["outside"][0]["kind"], "whole")

    def test_diagonal_projection_uses_perpendicular_distance(self):
        d = geo.parallel_intervals(
            [(0, 0), (4, 4)], [(-1, 1), (3, 5)], [0.4], [0.2], math.sqrt(2) - 0.3, math.sqrt(2) - 0.3
        )
        self.assertAlmostEqual(d["pairedMm"], 4 * math.sqrt(2))
        self.assertEqual(d["outside"], [])

    def test_neighbours_merge_per_net_without_doubled_or_signed_lengths(self):
        other = [
            ((4, 0.5), (0, 0.5), 0.2, "X"),
            ((2, -0.5), (5, -0.5), 0.2, "X"),
            ((7, 0.5), (6, 0.5), 0.2, "X"),
            ((2, 0.6), (9, 0.6), 0.4, "Y"),
            ((0, 0.5), (7, 0.7), 0.2, "oblique"),
            ((0, 1), (6, 1), 0.2, "far"),
        ]
        d = geo.parallel_exposure([(0, 0), (1, 0), (8, 0)], [0.2, 0.2], other, 0.3)
        x, y = d["neighbours"]
        self.assertEqual([x["net"], y["net"]], ["X", "Y"])
        self.assertEqual((x["totalMm"], x["longestMm"]), (6, 5))
        self.assertEqual((y["totalMm"], y["longestMm"]), (6, 6))
        self.assertEqual(d["worstTotalMm"], 6)
        self.assertEqual(x["intervals"][0]["points"], [[0, 0], [1, 0], [5, 0]])

    def test_corner_continuity_and_parallel_length_limit(self):
        rows = [((0, 1), (3, 1), 0.2, "X"), ((4, 0), (4, 2), 0.2, "X")]
        d = geo.parallel_exposure([(0, 0), (3, 0), (3, 2)], [0.2, 0.2], rows, 0.8)
        self.assertEqual(d["longestMm"], 5)
        with self.assertRaisesRegex(ValueError, "Too many"):
            geo.parallel_exposure([(0, 0), (3, 0)], [0.2], [rows[0]] * 4097, 0.8)

    def test_invalid_limits_are_not_implicit_defaults(self):
        for bad in [
            {"maxSkewMm": False},
            {"gapMm": 0.01},
            {"straightExit": 1},
            {"excess": 2},
            {"widthMm": 0},
            {"launchMm": [0]},
            {"launchMm": [1, 1.00000001]},
            {"launchMm": [1] * 17},
            {"maxLengthMm": math.inf},
            {"marginMm": math.nan},
            {"positive": " J1.2/J2.2"},
            {"parallelWatch": None},
            {"parallelWatch": {"withinMm": 1}},
            {"parallelWatch": {**WATCH["parallelWatch"], "maxTotalMm": True}},
            {"parallelWatch": {**WATCH["parallelWatch"], "maxRunMm": -1}},
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                plan.policy({**RULES, **bad})
        plan.policy({k: v for k, v in RULES.items() if k != "straightExit"})


class BoardMeasurements(unittest.TestCase):
    def test_declared_nets_locks_and_pin_identity(self):
        view, _ = load("wide")
        info = tool.inventory(view, NET.read_bytes())
        a, b = info["pairs"]
        self.assertEqual((a["pair"], b["pair"]), ("PAIR_A", "PAIR_B"))
        self.assertEqual(a["positive"]["pads"], ["J1.2", "J2.2"])
        self.assertEqual(a["negative"]["net"], "A_N")
        self.assertTrue(b["positive"]["locked"] and b["negative"]["locked"])
        self.assertFalse(a["positive"]["locked"])
        with self.assertRaisesRegex(ValueError, "netlist"):
            tool.inventory(view, NET.read_bytes().replace(b"J1-2", b"J1-8"))
        with self.assertRaisesRegex(ValueError, "differential"):
            check_trial_net(view, "A_P")

    def test_original_error_and_reopened_geometry_agree(self):
        for case, kept in [("wide", "joined"), ("auto1", "tuned")]:
            result = audit(case, explore=True)
            self.assertEqual([p["name"] for p in result["shortlist"]], ["pair-02", "pair-03"])
            actual = audit(kept)["baseline"]
            self.assertEqual(
                actual,
                {
                    k: v
                    for k, v in result["positions"][2].items()
                    if k not in ("name", "original", "launchMm")
                },
            )
            self.assertTrue(actual["eligible"])
            self.assertAlmostEqual(actual["localSkewMm"], 0, places=8)
            self.assertAlmostEqual(actual["minGapMm"], 0.254, places=5)
            self.assertLess(actual["positive"]["outsideMm"], 5)
            self.assertEqual(audit(kept, explore=True)["positions"], [])

    def test_endpoint_match_does_not_prove_path_symmetry(self):
        rules = dict(RULES, maxLengthMm=36, maxTotalMm=15, maxRunMm=4.81, maxInteriorMm=4.81)
        row = audit("stagger", rules)["baseline"]
        self.assertAlmostEqual(row["skewMm"], 0)
        self.assertAlmostEqual(row["localSkewMm"], 0.736472, places=6)
        self.assertEqual(row["blocked"], ["local"])
        self.assertTrue(audit("stagger", dict(rules, maxLocalMm=0.74))["baseline"]["eligible"])
        self.assertIn("skew", audit("skew")["baseline"]["blocked"])

    def test_internal_separation_is_not_terminal_allowance(self):
        row = audit("slot")["baseline"]
        self.assertEqual(row["skewMm"], 0)
        self.assertLess(row["positive"]["longestMm"], RULES["maxRunMm"])
        self.assertIn("positive.interior", row["blocked"])
        self.assertIn("negative.total", row["blocked"])

    def test_fast_engine_readback_can_be_indeterminate(self):
        result = audit("fast10", explore=True)
        self.assertIsNone(result["baseline"]["localSkewMm"])
        self.assertIn("axis", result["baseline"]["blocked"])
        self.assertFalse(result["shortlist"])
        self.assertIn("minGap", audit("auto0")["baseline"]["blocked"])

    def test_thermal_window_can_change_the_winner_or_reject_everything(self):
        for budget, expected in [(1.50, [2, 3]), (1.46, [3, 4]), (1.44, [4]), (1.4, [])]:
            result = audit("wide", dict(RULES, terminalMm=budget), True)
            self.assertEqual([r["name"] for r in result["shortlist"]], [f"pair-{i:02}" for i in expected])
        self.assertTrue(audit("wide", dict(RULES, launchMm=[]), True)["stop"])
        self.assertEqual(
            audit("wide", dict(RULES, launchMm=[50]), True)["positions"][0]["blocked"], ["room"]
        )

    def test_pad_exit_applies_to_existing_and_planned_starts(self):
        result = audit("wide", explore=True)
        self.assertIn("negative.padExit", result["positions"][0]["blocked"])
        self.assertIn("positive.padExit", result["positions"][1]["blocked"])
        self.assertTrue(result["positions"][2]["negative"]["exits"][1]["clear"])
        self.assertIn("positive.padExit", audit("auto1")["baseline"]["blocked"])
        self.assertFalse(
            any(
                k.endswith("padExit")
                for k in audit("auto1", dict(RULES, straightExit=False))["baseline"]["blocked"]
            )
        )
        view, _ = load("joined")
        row = copy.deepcopy(result["positions"][2])
        row["positive"]["points"].insert(1, [3.5, 18.796])
        plan.exit_check(view, row)
        self.assertAlmostEqual(row["positive"]["exits"][0]["straightMm"], 1.016)
        self.assertTrue(row["eligible"])

    def test_polarity_is_not_inferred_or_swapped(self):
        for change in [{"pair": "A_P"}, {"positive": RULES["negative"]}, {"reference": "A_N"}]:
            with self.assertRaises(ValueError):
                audit("wide", dict(RULES, **change))
        both = audit("joined", dict(RULES, positive="J2.2/J1.2", negative="J2.3/J1.3"))["baseline"]
        self.assertEqual(both["direction"], -1)
        self.assertTrue(both["eligible"])
        self.assertIn("axis", audit("joined", dict(RULES, negative="J2.3/J1.3"))["baseline"]["blocked"])
        v, _ = load("wide")
        v.rules["differentialPairs"][1]["positiveNet"] = "A_P"
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            plan.listing(v)

    def test_read_only_for_groups_locks_or_nonuniform_width(self):
        for mode in ("lengthGroups", "padPairGroups", "lock", "width"):
            ev = evidence("wide")
            t = next(v for v in ev.layout.data["tracks"] if v["net"] == "A_N")
            if mode == "lock":
                t["primitiveLock"] = True
            elif mode == "width":
                t["width_mm"] *= 1.5
            else:
                ev.layout.rules[mode] = [{"name": "watch"}]
            result = plan.audit(ev.layout, ev.plane, RULES)
            self.assertTrue(result["stop"])
            self.assertFalse(result["shortlist"])

    def test_no_shortest_path_cherry_picking(self):
        for mode in ("layer", "via", "stub", "freePad", "pour", "pin"):
            v, _ = load("wide")
            t = next(t for t in v.data["tracks"] if t["net"] == "A_N")
            if mode == "layer":
                t["layer"] = 2
            elif mode == "via":
                v.data["vias"].append({"net": "A_N"})
            elif mode == "stub":
                v.data["tracks"].append(dict(t, x2_mm=8, y2_mm=14))
            elif mode == "freePad":
                v.evidence["freePads"].append({"net": "A_N"})
            elif mode == "pour":
                v.data["pours"].append({"net": "A_N"})
            else:
                v.pinmap["A_N"].add("J9-1")
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                plan.route(v, RULES["negative"], "A_N")

    def test_foreign_run_distinguishes_otherwise_equal_cases(self):
        control = {k: v for k, v in WATCH.items() if k != "parallelWatch"}
        before = [audit(n, control)["baseline"] for n in ("nearShort", "nearLong", "nearSplit", "nearFar")]
        self.assertTrue(all(x["eligible"] for x in before))
        for a, b in [("positive", "lengthMm"), ("negative", "otherGapMm")]:
            self.assertEqual(before[0][a][b], before[1][a][b])
        for case, peak, total, blocked in [
            ("nearShort", 2.032, 2.032, []),
            ("nearLong", 6.858, 6.858, ["negative.parallelRun", "negative.parallelTotal"]),
            ("nearSplit", 2.159, 4.318, ["negative.parallelTotal"]),
            ("nearFar", 0, 0, []),
        ]:
            row = audit(case, WATCH)["baseline"]
            self.assertEqual(row["blocked"], blocked)
            self.assertAlmostEqual(row["negative"]["parallel"]["longestMm"], peak)
            self.assertAlmostEqual(row["negative"]["parallel"]["worstTotalMm"], total)
            self.assertFalse(row["positive"]["parallel"]["neighbours"])
        self.assertFalse(audit("nearShort", WATCH, True)["shortlist"])
        self.assertEqual(len(audit("nearLong", WATCH, True)["shortlist"]), 2)

    def test_thermal_requires_each_land_to_reach_the_plane(self):
        ev = evidence("wide")
        self.assertEqual(ev.registration["thermalAnchors"], 4)
        data = gb.files(ev.archive)
        bottom = gb.artwork(data[gb.BOTTOM], "BottomLayer")
        holes = gb.drills(data[gb.PTH])
        count = bind.check_fill(ev.layout.data["planeExport"]["pour"], bottom)
        lands = [(p, min(w, h) / 2, holes[p]) for p, (t, w, h) in bottom.pads if t == "R"]
        self.assertEqual(bind.thermal_contacts(bottom, holes, lands, count), 4)
        for mode in ("missing", "narrow", "short", "direction", "offpad", "drilled", "thinland", "extra"):
            art = copy.deepcopy(bottom)
            drills = holes.copy()
            targets = lands.copy()
            a, b, r, arc, t = art.strokes[count]
            if mode == "missing":
                art.strokes.pop()
            elif mode == "extra":
                art.strokes.append(art.strokes[count])
            elif mode == "direction":
                art.strokes[count] = art.strokes[count + 1]
            elif mode == "narrow":
                art.strokes[count] = (a, b, 0.05, arc, t)
            elif mode == "short":
                art.strokes[count] = (a, (a[0], b[1] - 0.2), r, arc, t)
            elif mode == "offpad":
                art.strokes[count] = ((a[0] + 0.1, a[1]), b, r, arc, t)
            elif mode == "drilled":
                drills[b] = 0.2
            else:
                targets[0] = (a, holes[a], holes[a])
            with self.subTest(mode=mode):
                self.assertEqual(bind.thermal_contacts(art, drills, targets, count), 0)

    def test_skill_router_matches_the_measured_operation(self):
        for q in (
            "差分对布线",
            "差分走线复验",
            "邻线并行长度",
            "PairLab",
            "diff pair gap",
            "differential pair routing",
            "local pair skew",
        ):
            self.assertEqual(find_tools(q, 1)[0]["subcommand"], "pair-trial", q)
        for q in ("差分阻抗", "差分对阻抗计算", "参考面缺口", "旁路电容缩线"):
            self.assertFalse(any(i["subcommand"] == "pair-trial" for i in find_tools(q, 1)), q)


if __name__ == "__main__":
    unittest.main()
