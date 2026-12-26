"""Exact crossings and conservative whole-width coverage, independent of the editor."""

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from layout_support.plane_geometry import Plane, arc, capsule, disc, merge, subtract
from layout_support.plane_gerber import uncut


def rectangle(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


class Intervals(unittest.TestCase):
    def test_union_and_holes(self):
        self.assertEqual(merge([(1, 2), (3, 4), (-1, 1), (1, 1)]), [(-1, 2), (3, 4)])
        self.assertEqual(subtract([(0, 3), (4, 10)], [(1, 2), (2, 5), (7, 8)]), [(0, 1), (5, 7), (8, 10)])
        self.assertEqual(subtract([(2, 3), (4, 5)], [(1, 6)]), [])
        self.assertEqual(subtract([(0, 1), (2, 3)], []), [(0, 1), (2, 3)])

    def test_disc(self):
        self.assertEqual(list(disc((6, 3), 5)), [(2, 10)])
        self.assertFalse(list(disc((6, 5), 5)))

    def test_caps(self):
        self.assertEqual(merge(capsule((2, 0), (4, 0), 1)), [(1, 5)])
        self.assertEqual(merge(capsule((2, 1), (2, -1), 0.25)), [(1.75, 2.25)])
        self.assertEqual(merge(capsule((2, 3), (2, 4), 1)), [])
        lo, hi = merge(capsule((-1, -1), (1, 1), 0.1))[0]
        self.assertAlmostEqual(lo, -math.sqrt(0.02))
        self.assertAlmostEqual(hi, math.sqrt(0.02))

    def test_arc_both_senses_and_crossing_zero_angle(self):
        self.assertEqual(merge(arc((0, 1), (0, -1), (0, 0), 1, 0.1)), [(-1.1, -0.9)])
        self.assertEqual(merge(arc((0, 1), (0, -1), (0, 0), -1, 0.1)), [(0.9, 1.1)])
        self.assertEqual(merge(arc((-2, 0), (2, 0), (0, 0), 1, 0.2)), [(-2.2, -1.8), (1.8, 2.2)])
        self.assertEqual(merge(arc((0, -1), (0, 1), (0, 0), 1, 1)), [(-0.0, 2.0)])

    def test_gerber_weak_contour(self):
        # A retraced launch edge must not act as a break in the reference.
        contour = [
            (0, 0),
            (1000000, 0),
            (1000000, 1000000),
            (0, 1000000),
            (0, 500000),
            (400000, 500000),
            (400000, 400000),
            (600000, 400000),
            (600000, 600000),
            (400000, 600000),
            (400000, 500000),
            (0, 500000),
            (0, 0),
        ]
        rings = uncut(contour)
        self.assertEqual(len(rings), 2)
        board = Plane(rings, [], [])
        _, bare, edge = board.segment((1, 5), (9, 5), 0.25)
        self.assertEqual(bare, [(3, 5)])
        self.assertEqual(edge, [(2.75, 5.25)])

    def test_open_overlap_and_figure_eight_stop(self):
        for path in [
            [(0, 0), (4, 0), (4, 4), (0, 4)],
            [(0, 0), (4, 4), (4, 0), (0, 4), (0, 0)],
            [(0, 0), (1, 0), (2, 0), (0, 0)],
            [(0, 0), (2, 0), (2, 2), (0, 2), (0, 0), (2, 0), (2, 2), (0, 2), (0, 0)],
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                uncut(path)


class Coverage(unittest.TestCase):
    def setUp(self):
        self.board = Plane([rectangle(0, 0, 10, 10), rectangle(4, 3, 6, 7)], [], [])

    def test_detect_subgrid_gap_and_reversal(self):
        plane = Plane([rectangle(0, 0, 10, 10), rectangle(4, 3, 4.00003, 7)], [], [])
        for pts in [[(1, 5), (9, 5)], [(9, 5), (1, 5)]]:
            row = plane.assess(pts, 0.2, 0.05, [None, None], 0)
            self.assertEqual(row["gapMm"], 0.00003)
            self.assertAlmostEqual(row["riskMm"], 0.30003)
            self.assertFalse(row["clear"])

    def test_diagonal_without_sampling(self):
        row = self.board.assess([(1, 1), (9, 9)], 0.2, 0, [None, None], 0)
        self.assertEqual(row["gaps"][0]["points"], [[4, 4], [6, 6]])
        self.assertAlmostEqual(row["gapMm"], 2 * math.sqrt(2))
        self.assertAlmostEqual(row["riskMm"], 2.2 * math.sqrt(2))

    def test_join_across_bend(self):
        row = self.board.assess([(1, 5), (5, 5), (5, 8)], 0.2, 0.1, [None, None], 0)
        self.assertEqual(row["gapMm"], 3.0)
        self.assertEqual(row["gaps"][0]["points"], [[4, 5], [5, 5], [5, 7]])
        self.assertEqual(row["riskMm"], 3.4)

    def test_stroke_counts_for_axis_but_never_qualifies_a_band(self):
        self.board.strokes = [((4, 3), (4, 7), 0.1, None, 0), ((6, 3), (6, 7), 0.1, None, 0)]
        row = self.board.assess([(1, 5), (9, 5)], 0.2, 0, [None, None], 0)
        self.assertEqual((row["gapMm"], row["riskMm"]), (1.8, 2.2))

    def test_edge_failure_even_if_axis_covered(self):
        row = self.board.assess([(1, 7.1), (9, 7.1)], 0.2, 0.1, [None, None], 0)
        self.assertFalse(row["clear"])
        self.assertEqual(row["gapMm"], 0)
        self.assertAlmostEqual(row["riskMm"], 2 + 2 * math.sqrt(0.03))

    def test_endpoint_allowance_is_not_a_crop(self):
        plane = Plane([rectangle(0, 0, 10, 10), rectangle(0.5, 2, 0.7, 7)], [], [((0, 5), 0.1)])
        row = plane.assess([(0, 5), (9, 5)], 0.04, 0, ["J1.1", None], 1.0)
        self.assertEqual(row["rawGapMm"], 0.3)
        self.assertEqual(row["gapMm"], 0.2)
        self.assertEqual([g["terminal"] for g in row["gaps"]], ["J1.1", None])
        self.assertFalse(row["clear"])
        self.assertEqual(plane.assess([(0, 5), (9, 5)], 0.04, 0, [None, None], 1.0)["gapMm"], 0.3)

    def test_do_not_waive_entire_path_or_partial_gap(self):
        plane = Plane([rectangle(1, 0, 10, 10)], [], [])
        for a, b, limit, length in [(0, 9, 0.75, 1), (0, 0.8, 1, 0.8)]:
            row = plane.assess([(a, 5), (b, 5)], 0.2, 0, ["J1.1", None], limit)
            self.assertEqual(row["gapMm"], length)
            self.assertFalse(row["clear"])

    def test_drill_and_annular_area(self):
        plane = Plane([rectangle(0, 0, 10, 10)], [], [((5, 5), 0.2)])
        row = plane.assess([(1, 5), (9, 5)], 0.2, 0.1, [None, None], 0)
        self.assertEqual((row["gapMm"], row["riskMm"]), (0.4, 0.8))
        self.assertTrue(plane.assess([(1, 6), (9, 6)], 0.2, 0.1, [None, None], 0)["clear"])

    def test_variable_width_is_local(self):
        plane = Plane([rectangle(0, 0, 10, 10)], [], [])
        r = plane.assess([(1, 0.15), (5, 0.15), (9, 0.15)], 0.1, 0.01, [None, None], 0, [0.1, 0.4])
        self.assertEqual(r["riskMm"], 4.0)
        self.assertIsNone(r["widthMm"])
        self.assertFalse(r["clear"])
        with self.assertRaises(ValueError):
            plane.assess([(1, 1), (1, 1)], 0.1, 0, [None, None], 0)
