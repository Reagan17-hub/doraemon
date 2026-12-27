"""Only the authorised out-of-window straight trace may be widened."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import plane_trial as copper
import series_trial as tool
from layout_compare import Layout, decode
from layout_support import width_trial as repair
from test_series_trial import EX, NETS, layers, snapshot

SPEC = decode((EX / "repair-width.json").read_bytes())
RULES = repair.policy(SPEC)


def read(name, rules=RULES):
    return copper.assess(
        Layout.load(snapshot(name)), layers(name).read_bytes(), rules, NETS, method=tool.WIDTH
    )


def plan(view, rules=RULES):
    return copper.planning(view, rules, tool.WIDTH)


class WidthRepair(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.start = read("neck120")
        cls.end = read("widened")
        cls.partial = read("step95")

    def test_only_bounded_widening_from_outside_window_on_grid(self):
        for change in (
            {"net": " GND"},
            {"reference": "DRV"},
            {"mode": "any"},
            {"marginMm": True},
            {"fromMil": 0},
            {"fromMil": 9.5},
            {"toMil": "10"},
            {"toMil": 10.01},
            {"toMil": 12},
            {"toMil": 8},
            {"maxChangeMm": 0},
            {"maxChangeMm": float("inf")},
            {"anything": "extra"},
            {"window": dict(SPEC["window"], maxWidthMm=0.22)},
            {"printProfile": {}},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                repair.policy(dict(SPEC, **change))
        self.assertEqual(repair.policy(dict(SPEC, toMil=9.5))["toMil"], 9.5)

    def test_long_neck_reproduces_the_reopened_merged_leg(self):
        p = plan(self.start)
        (edit,) = p["shortlist"]
        old = edit["remove"][0]
        self.assertEqual(old["length_mm"], 3.048)
        self.assertAlmostEqual(old["width_mm"], 0.2032)
        self.assertEqual(edit["coverage"], edit["merge"]["remove"])
        self.assertEqual(len(edit["coverage"]), 3)
        self.assertAlmostEqual(edit["merge"]["add"][0]["length_mm"], 16.48714)
        result = copper.comparison(self.start, self.end, edit, p, RULES, NETS, tool.WIDTH)
        self.assertAlmostEqual(result["lengthMm"], 18.75028)
        self.assertEqual(result["width"]["totalMm"], 0)
        self.assertEqual(result["width"]["minWidthMm"], 0.254)
        self.assertEqual(p["baseline"]["width"]["failures"], ["maxRunMm", "maxTotalMm"])
        self.assertEqual(len(result["route"]["legs"][0]["segments"]), 1)

    def test_unequal_width_retains_three_distinct_segments_and_the_endpoints(self):
        rules = repair.policy(dict(SPEC, toMil=9.5, maxChangeMm=3.048))
        p = plan(self.start, rules)
        (edit,) = p["shortlist"]
        self.assertNotIn("merge", edit)
        result = copper.comparison(self.start, self.partial, edit, p, rules, NETS, tool.WIDTH)
        self.assertEqual(result["width"]["minWidthMm"], 0.2413)
        self.assertEqual(result["width"]["maxWidthMm"], 0.254)
        self.assertEqual(len(result["route"]["legs"][0]["segments"]), 3)
        self.assertEqual(result["lengthMm"], p["baseline"]["lengthMm"])
        with self.assertRaises(ValueError):
            copper.comparison(self.start, self.end, edit, p, rules, NETS, tool.WIDTH)

    def test_no_edit_for_already_acceptable_or_out_of_scope(self):
        for board in (read("neck20"), self.end, self.partial):
            p = plan(board)
            self.assertTrue(p["baseline"]["eligible"])
            self.assertFalse(p["shortlist"])
        for settings in ({"maxChangeMm": 3.047999}, {"fromMil": 7.9}, {"net": "LINK"}):
            with self.subTest(settings=settings):
                p = plan(self.start, repair.policy(dict(SPEC, **settings)))
                self.assertFalse(p["baseline"]["eligible"])
                self.assertFalse(p["shortlist"])
                self.assertTrue(p["stop"])
        with self.assertRaises(ValueError):
            plan(self.start, repair.policy(dict(SPEC, net="OUT")))

    def test_refuse_stubs_vias_groups_initial_silk_failure_and_locks(self):
        with self.assertRaises(ValueError):
            plan(self.start, repair.policy(dict(SPEC, pair="J1.2/U1.2", net="IN")))
        for group in ("differentialPairs", "regions", "lengthGroups", "padPairGroups"):
            trial = deepcopy(self.start)
            trial.layout.rules[group] = ["foreign"]
            with self.subTest(group=group), self.assertRaises(ValueError):
                plan(trial)
        trial = deepcopy(self.start)
        trial.registration["exportPassed"] = False
        with self.assertRaises(ValueError):
            plan(trial)
        trial = deepcopy(self.start)
        target = plan(trial)["shortlist"][0]["remove"][0]
        target["primitiveLock"] = True
        self.assertFalse(plan(trial)["shortlist"])

    def test_unchanged_or_different_reopen_cannot_use_a_positive_receipt(self):
        p = plan(self.start)
        (edit,) = p["shortlist"]
        for board in (self.start, self.partial, read("near")):
            with self.subTest(board=board.layout.sha), self.assertRaises(ValueError):
                copper.comparison(self.start, board, edit, p, RULES, NETS, tool.WIDTH)
        for key, value in (("x1_mm", 1e-8), ("width_mm", 1e-8), ("primitiveLock", None)):
            board = deepcopy(self.end)
            other = next(t for t in board.layout.data["tracks"] if t["net"] == "LINK")
            other[key] = not other[key] if value is None else other[key] + value
            with self.subTest(changed=key), self.assertRaises(ValueError):
                copper.comparison(self.start, board, edit, p, RULES, NETS, tool.WIDTH)

    def test_no_merge_if_neighbour_is_locked_or_bent(self):
        p = plan(self.start)
        edit = deepcopy(p["shortlist"][0])
        leg = p["baseline"]["route"]["legs"][0]
        rows = edit["coverage"]
        old, new = edit["remove"][0], edit["add"][0]
        rows[0]["primitiveLock"] = True
        self.assertIsNone(repair._merge(leg, rows, old, new))
        rows[0]["primitiveLock"] = False
        leg["segments"][0]["start"][1] += 1
        self.assertIsNone(repair._merge(leg, rows, old, new))

    def test_never_round_original_copper_into_a_straight_join(self):
        for bad in ("gap", "kink", "start"):
            before = deepcopy(self.start)
            first, middle, _ = plan(before)["shortlist"][0]["coverage"]
            if bad == "gap":
                first["x2_mm"] -= 1e-8
            elif bad == "kink":
                first["y2_mm"] += 1e-8
                middle["y1_mm"] += 1e-8
            else:
                first["x1_mm"] += 1e-8
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "Off-grid"):
                plan(before)

    def test_do_not_round_12mil_to_a_different_binary_float(self):
        before = deepcopy(self.start)
        window = dict(SPEC["window"], maxWidthMm=0.31)
        rules = repair.policy(dict(SPEC, window=window, toMil=12))
        for track in before.layout.data["tracks"]:
            if track["net"] == "DRV" and track["width_mm"] == 0.254:
                track["width_mm"] = 12 * 0.0254
        (edit,) = plan(before, rules)["shortlist"]
        self.assertEqual(edit["merge"]["add"][0]["width_mm"], 12 * 0.0254)
