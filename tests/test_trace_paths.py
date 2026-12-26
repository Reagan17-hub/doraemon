"""Analytic networks and real, saved PulseLab comparisons. No editor or network required."""
import copy
import math
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from layout_compare import Layout, compare, decode, parse_policy, read_pin_map
from layout_support.paths import Unmeasurable, intersections, measure, parse_pair, project
from layout_support.shorten import check_change, propose
from trace_trial import explain, validate_proposal

EX = ROOT/"examples/pulselab"
PAIR = "U1.8/C3.1"
CHAIN = "U1.3/R3.1/R3.2/J1.3"
TRIAL = "A.1/B.1"


def wire(a, b, layer=1):
    return dict(x1_mm=a[0], y1_mm=a[1], x2_mm=b[0], y2_mm=b[1], net="N", layer=layer,
                length_mm=math.dist(a, b), width_mm=.25, primitiveLock=False)


def terminal(ref, x, y, layer=1):
    return dict(net="N", ref=ref, pin="1", layer=layer, x_mm=x, y_mm=y, hole_mil=None)


def example(*lines, dest=(4, 0, 1)):
    return SimpleNamespace(layers=[1, 2], pads={"A.1": terminal("A", 0, 0), "B.1": terminal("B", *dest)},
                           data=dict(tracks=list(lines), vias=[], pours=[]), evidence=dict(freePads=[]),
                           rules=dict(lengthGroups=[], differentialPairs=[]))


def detour():
    return example(wire((0, 0), (0, 2)), wire((0, 2), (4, 2)), wire((4, 2), (4, 0)))


def route(board):
    return measure(board, TRIAL, {})


class CentreLines(unittest.TestCase):
    def test_crossings_and_projections_do_not_depend_on_track_direction(self):
        # In each case the crossing and the projection of c onto ab round
        # to the same grid point. The last case lies just off a half-grid tie.
        cases = [
            ((-1, -1), (0, 0), (-1, 0), (0, -1), (0, 0)),
            ((1, 2), (2, 3), (1, 3), (2, 2), (2, 2)),
            ((0, 0), (10_000_000, 9_999_999), (9_999_999, 9_999_999),
             (20_000_000, -1), (9_999_999, 9_999_999)),
        ]
        for a, b, c, d, expected in cases:
            for ab in ((a, b), (b, a)):
                with self.subTest(segment=ab, point=c):
                    self.assertEqual(project(*ab, c), expected)
                for cd in ((c, d), (d, c)):
                    with self.subTest(ab=ab, cd=cd):
                        self.assertEqual(list(intersections(*ab, *cd)), [expected])
                        self.assertEqual(list(intersections(*cd, *ab)), [expected])

    def test_shortest_is_not_the_sum_or_air_distance(self):
        board = detour()
        board.data["tracks"].append(wire((0, 1), (4, 1)))
        leg, = route(board)["legs"]
        self.assertEqual((leg["lengthMm"], leg["spanMm"]), (6., 4.))
        self.assertEqual([s["track"] for s in leg["segments"]], [0, 3, 2])
        with self.assertRaisesRegex(Unmeasurable, "partial trace"):
            propose(board, TRIAL)

    def test_crossings_are_layer_local(self):
        board = example(wire((0, 0), (4, 4)), wire((0, 4), (4, 0), 2), dest=(4, 0, 2))
        with self.assertRaises(Unmeasurable):
            route(board)
        board.data["vias"] = [dict(net="N", type=0, x_mm=2, y_mm=2)]
        r = route(board)
        self.assertAlmostEqual(r["lengthMm"], math.sqrt(32))
        self.assertEqual(r["switches"], 1)
        self.assertEqual(r["legs"][0]["transitions"][0]["kind"], "via")
        board.data["vias"][0]["type"] = 1
        with self.assertRaisesRegex(Unmeasurable, "span"):
            route(board)
        board.data["vias"].clear()
        board.data["tracks"][1]["layer"] = board.pads["B.1"]["layer"] = 1
        self.assertEqual(route(board)["switches"], 0)

    def test_equal_diagonals_prefer_fewer_switches_regardless_of_splits(self):
        # The last case puts the two floating-point sums on opposite sides
        # of a rounding boundary at the second via.
        cases = [(4, count, 1, 3) for count in (1, 2, 32)] + [(254.62, 5, 50.924, 203.696)]
        for span, count, left, right in cases:
            with self.subTest(top_segments=count):
                lower = wire((left, left), (right, right), 2)
                points = [(span*i/count, span*i/count) for i in range(count+1)]
                top = [wire(a, b) for a, b in zip(points, points[1:])]
                board = example(*top, lower, dest=(span, span, 1))
                board.data["vias"] = [dict(net="N", type=0, x_mm=i, y_mm=i) for i in (left, right)]
                result = route(board)
                self.assertAlmostEqual(result["lengthMm"], math.hypot(span, span), places=12)
                self.assertEqual(result["switches"], 0)
                self.assertEqual({s["layer"] for s in result["legs"][0]["segments"]}, {1})

    def test_shorter_route_wins_even_when_reported_lengths_round_the_same(self):
        bend = (2, 2.0005)
        board = example(wire((0, 0), (1, 1)), wire((1, 1), bend), wire(bend, (3, 3)),
                        wire((3, 3), (4, 4)), wire((1, 1), (3, 3), 2), dest=(4, 4, 1))
        board.data["vias"] = [dict(net="N", type=0, x_mm=i, y_mm=i) for i in (1, 3)]
        result = route(board)
        self.assertAlmostEqual(result["lengthMm"], math.sqrt(32), places=12)
        self.assertEqual(result["switches"], 2)

    def test_through_terminal_changes_layer_only_if_drilled(self):
        board = example(wire((0, 0), (2, 0)), wire((2, 0), (4, 0), 2), dest=(4, 0, 2))
        board.pads["C.1"] = terminal("C", 2, 0, 12)
        with self.assertRaises(Unmeasurable):
            route(board)
        board.pads["C.1"]["hole_mil"] = ["ROUND", 20]
        self.assertEqual(route(board)["legs"][0]["transitions"][0]["kind"], "through-pad")
        with self.assertRaisesRegex(Unmeasurable, "outer layer"):
            propose(board, TRIAL)

    def test_collinear_overlap_does_not_double_count_or_permit_partial_deletion(self):
        board = example(wire((0, 0), (3, 0)), wire((4, 0), (2, 0)))
        self.assertEqual(route(board)["lengthMm"], 4)
        with self.assertRaises(Unmeasurable):
            propose(board, TRIAL)

    def test_nearby_ends_are_never_snapped_and_no_assumed_pour_path(self):
        board = example(wire((0, 0), (1.9996, 0)), wire((2, 0), (4, 0)))
        board.data["pours"].append(dict(net="N"))
        with self.assertRaisesRegex(Unmeasurable, "No centre-line"):
            route(board)
        board.data["tracks"][1]["net"] = "other"
        with self.assertRaises(Unmeasurable):
            route(board)

    def test_pad_precision_is_tolerated_but_ambiguous_attachment_fails(self):
        board = example(wire((.0004, 0), (4, 0)))
        self.assertAlmostEqual(route(board)["lengthMm"], 3.9996)
        board.data["tracks"].append(wire((0, .0006), (0, 1)))
        with self.assertRaisesRegex(Unmeasurable, "Ambiguous"):
            route(board)

    def test_one_straight_alternative_and_no_saving(self):
        plan = propose(detour(), TRIAL)
        candidate, = plan["candidates"]
        self.assertEqual((candidate["name"], candidate["expectedTotalSavingMm"]), ("direct", 4.))
        with self.assertRaisesRegex(Unmeasurable, "No shorter"):
            propose(example(wire((0, 0), (4, 0))), TRIAL)

    def test_protected_paths_and_accidental_new_junction(self):
        for field, value in (("primitiveLock", True), ("width_mm", .3)):
            board = detour()
            board.data["tracks"][0][field] = value
            with self.subTest(field=field), self.assertRaises(Unmeasurable):
                propose(board, TRIAL)
        for field in ("lengthGroups", "differentialPairs"):
            board = detour()
            board.rules[field] = ["N"]
            with self.subTest(field=field), self.assertRaises(Unmeasurable):
                propose(board, TRIAL)
        for key in ("freePads", "pours"):
            board = detour()
            (board.data if key == "pours" else board.evidence)[key].append(dict(net="N"))
            with self.subTest(field=key), self.assertRaises(Unmeasurable):
                propose(board, TRIAL)
        board = detour()
        board.data["tracks"].append(wire((2, -1), (2, 1)))
        with self.assertRaises(Unmeasurable):
            propose(board, TRIAL)

    def test_multiple_taps_cannot_be_bypassed(self):
        board = detour()
        board.data["tracks"].extend([wire((0, 2), (-1, 2)), wire((4, 2), (5, 2))])
        with self.assertRaisesRegex(Unmeasurable, "Multiple"):
            propose(board, TRIAL)


class RealBranches(unittest.TestCase):
    def setUp(self):
        self.b, self.c, self.d, self.e = (Layout.load(EX/name) for name in
            ("B-auto-near.json", "C-critical.json", "D-diagonal-first.json", "E-diagonal-last.json"))
        self.policy = parse_policy(decode((EX/"shorten-policy.json").read_bytes()))
        self.net = read_pin_map((EX/"PulseLab.net").read_bytes())

    def test_measured_candidates_and_tie_order(self):
        result = compare([self.b, self.d, self.e], self.policy, self.net)
        self.assertEqual(result["ranking"], [1, 2, 0])
        self.assertIsNone(result["decisiveMetric"])
        self.assertEqual(result["decision"], "keep")
        before, first, last = (r["metrics"] for r in result["results"])
        self.assertEqual(first, last)
        self.assertEqual([m["path:"+PAIR] for m in (before, first)], [3.37324, 1.676669])
        self.assertEqual(before["span:"+PAIR], first["span:"+PAIR])
        self.assertEqual(first["hops:"+PAIR], 0)
        self.assertEqual(result["results"][1]["delta"]["path:"+PAIR], -1.696571)
        self.assertEqual(result["results"][1]["delta"]["path:"+CHAIN], 0)

    def test_exact_trial_plans_keep_reset_tap(self):
        plan = propose(self.b, PAIR)
        self.assertEqual(len(plan["retainedTapsMm"]), 1)
        for cand, layout in zip(plan["candidates"], [self.d, self.e]):
            self.assertEqual(len(cand["remove"]), 2)
            self.assertEqual(len(cand["add"]), 2)
            saving = validate_proposal(self.b, layout, plan, cand, self.net)
            self.assertEqual(saving["savedTotalMm"], .460609)
            self.assertGreater(measure(layout, "U1.4/C3.1", {})["lengthMm"], 0)
        with self.assertRaisesRegex(Unmeasurable, "differs"):
            check_change(self.b, self.e, plan["candidates"][0])

    def test_unknown_ground_is_missing_instead_of_zero(self):
        key = "C3.2/U1.1"
        path = measure(self.b, key, {})
        self.assertEqual(path["switches"], 2)
        self.assertTrue(path["legs"][0]["sameNetPour"])
        report = compare([self.b, self.c], {"minimize": ["path:"+key, "hops:"+key]}, self.net)
        self.assertEqual(report["decision"], "unchanged")
        row = report["results"][1]
        self.assertNotIn("path:"+key, row["metrics"])
        self.assertNotIn("hops:"+key, row["delta"])
        self.assertFalse(row["eligible"])
        self.assertIn("Unmeasurable path", str(row["failures"]))

    def test_series_pair_is_explicit_and_two_terminal(self):
        path = measure(self.b, CHAIN, {})
        self.assertEqual([leg["net"] for leg in path["legs"]], ["DRV", "FOUT"])
        self.assertAlmostEqual(path["lengthMm"], 22.748668, places=6)
        self.assertEqual(explain(self.b, CHAIN, self.net)["decision"], "no-trial")
        for spec in ("C3.1/U1.1", "U1.8/U1.8", "U1.3/R3.1/J1.1/U1.8", "U1.3/R3.1/R3.2",
                     "C3.1/U1.8/U1.3/R3.1", "U1.9/C3.1"):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                parse_pair(spec, self.b.pads)

    def test_visible_limit_violation_uses_the_unrounded_geometry(self):
        row = compare([self.b, self.c], {"minimize": ["total"], "max": {"total": 71.158493}})["results"][1]
        self.assertFalse(row["eligible"])
        self.assertEqual(row["metrics"]["total"], 71.158493)
        self.assertEqual(row["exceeded"], ["total"])
        self.assertIn("71.15849344", str(row["failures"]))

    def test_limits_eligibility_and_existing_checks(self):
        for limit in (False, .8):
            with self.assertRaises(ValueError):
                parse_policy({"minimize": ["total"], "max": {"hops:"+PAIR: limit}})
        self.policy["max"]["path:"+PAIR] = 1.5
        self.assertEqual(compare([self.b, self.d], self.policy, self.net)["decision"], "reject")
        del self.policy["max"]["path:"+PAIR]
        self.d.data["drc"]["state"] = "failed"
        self.assertEqual(compare([self.b, self.d], self.policy, self.net)["decision"], "unchanged")
        pins = copy.deepcopy(self.net)
        pins.pop("TIME")
        with self.assertRaisesRegex(ValueError, "Netlist mismatch"):
            explain(self.b, PAIR, pins)
        self.b.data["ratlines"] = 1
        with self.assertRaisesRegex(ValueError, "ratlines"):
            explain(self.b, PAIR, self.net)


if __name__ == "__main__":
    unittest.main()
