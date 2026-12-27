"""SeriesLab save/reopen evidence and controlled edits of its exact primitives."""

import copy
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from layout_compare import Layout, canonical, digest, micron, read_pin_map
from layout_support.reopen import reopen

EX = ROOT / "examples/serieslab"
POLICY = {"minimize": ["total"]}


def corner(view):
    """The horizontal ground segment at the corner whose last digit changed on save."""
    (track,) = [t for t in view["tracks"] if t["net"] == "GND" and t["y1_mm"] == t["y2_mm"] == 7.62]
    return track


def revision(original, edit):
    """Rebuild the native summaries so rejection must come from the actual comparison."""
    data = copy.deepcopy(original.data)
    edit(data)
    data["summary"]["trackCount"] = len(data["tracks"])
    for net, stats in data["netTrackStats"].items():
        rows = [t for t in data["tracks"] if t["net"] == net]
        for t in rows:
            t["length_mm"] = math.hypot(t["x2_mm"] - t["x1_mm"], t["y2_mm"] - t["y1_mm"])
        widths = [micron(t["width_mm"]) for t in rows]
        stats.update(
            track_count=len(rows),
            layers=sorted({t["layer"] for t in rows}),
            length_mm=sum(micron(t["length_mm"]) for t in rows) / 1000,
            min_width_mm=min(widths) / 1000,
            max_width_mm=max(widths) / 1000,
        )
    return Layout(Path("revision.json"), data, digest(canonical(data).encode()))


class SeriesReopen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = Layout.load(EX / "inline-before.json")
        cls.after = Layout.load(EX / "inline.json")
        cls.nets = read_pin_map((EX / "SeriesLab.net").read_bytes())

    def test_native_one_step_round_trip_preserves_locked_corner(self):
        previous, saved = (corner(s.data) for s in (self.before, self.after))
        self.assertTrue(previous["primitiveLock"] and saved["primitiveLock"])
        self.assertEqual(math.nextafter(previous["x1_mm"], math.inf), saved["x1_mm"])
        for a, b in ((self.before, self.after), (self.after, self.before)):
            self.assertTrue(b.evaluate(a, POLICY, self.nets)["eligible"])
            result = reopen(a, b, self.nets)
            self.assertTrue(result["ok"], result["failures"])
            self.assertEqual(result["decision"], "unchanged")
            self.assertFalse(result["identicalBytes"])
            self.assertEqual((result["removedPrimitives"], result["addedPrimitives"]), (0, 0))
            self.assertFalse(result.get("subgridChanges"))

    def test_orientation_and_inventory_order_do_not_change_copper(self):
        def reverse(data):
            data["tracks"].reverse()
            data["vias"].reverse()
            for t in data["tracks"]:
                for axis in "xy":
                    a, b = axis + "1_mm", axis + "2_mm"
                    t[a], t[b] = t[b], t[a]

        changed = revision(self.after, reverse)
        self.assertTrue(reopen(self.before, changed, self.nets)["ok"])

    def check_locked(self, edit):
        changed = revision(self.after, edit)
        self.assertFalse(changed.evaluate(self.before, POLICY, self.nets)["eligible"])
        result = reopen(self.before, changed, self.nets)
        self.assertFalse(result["ok"])
        self.assertTrue(result["failures"])
        return result

    def test_lock_rejects_real_displacement_even_inside_one_path_grid_cell(self):
        x = corner(self.after.data)["x1_mm"]
        for offset in (8 * math.ulp(x), -1e-8, 1e-8, 0.01):
            with self.subTest(offset=offset):
                self.check_locked(lambda data, dx=offset: corner(data).update(x1_mm=x + dx))
        self.check_locked(lambda data: corner(data).update(y2_mm=7.62000001))

    def test_preserve_net_layer_width_and_lock(self):
        width = corner(self.after.data)["width_mm"]
        for change in (
            {"net": "IN"},
            {"layer": 2},
            {"width_mm": 0.4},
            {"width_mm": math.nextafter(width, math.inf)},
            {"primitiveLock": False},
        ):
            with self.subTest(change=change):
                self.check_locked(lambda data, update=change: corner(data).update(update))

    def test_repeated_locked_trace_retains_multiplicity(self):
        twice = revision(self.after, lambda data: data["tracks"].append(corner(data).copy()))
        added = reopen(self.before, twice, self.nets)
        self.assertFalse(added["ok"])
        self.assertEqual(added["addedPrimitives"], 1)
        self.assertAlmostEqual(added["addedMm"], 2.27076)
        self.assertFalse(self.after.evaluate(twice, POLICY, self.nets)["eligible"])
        missing = reopen(twice, self.after, self.nets)
        self.assertEqual(missing["removedPrimitives"], 1)
        self.assertAlmostEqual(missing["missingMm"], 2.27076)

    def test_vias_keep_exact_geometry_and_lock(self):
        x = self.after.data["vias"][0]["x_mm"]
        for change in ({"x_mm": math.nextafter(x, math.inf)}, {"drill_mil": 13}, {"primitiveLock": False}):
            with self.subTest(change=change):
                self.check_locked(lambda data, update=change: data["vias"][0].update(update))

    def test_unlocked_subgrid_edit_requires_review_without_inventing_visible_length(self):
        for field in ("x1_mm", "width_mm"):
            with self.subTest(field=field):

                def nudge(data, key=field):
                    (drv,) = [t for t in data["tracks"] if t["net"] == "DRV"]
                    self.assertFalse(drv["primitiveLock"])
                    drv[key] += 1e-8

                changed = revision(self.after, nudge)
                result = reopen(self.before, changed, self.nets)
                self.assertFalse(result["ok"])
                self.assertTrue(result["failures"])
                self.assertEqual((result["missingMm"], result["addedMm"]), (0, 0))
                self.assertFalse(result["segmentationOnly"])
                (change,) = result["subgridChanges"]
                self.assertEqual((change["net"], change["layer"], change["locked"]), ("DRV", 1, False))
                for phase, layout in (("before", self.before), ("after", changed)):
                    (entry,) = change[phase]
                    (trace,) = [t for t in layout.data["tracks"] if t["net"] == "DRV"]
                    self.assertEqual(entry["count"], 1)
                    self.assertEqual(entry["widthMm"], trace["width_mm"])
                    self.assertAlmostEqual(entry["endpointsMm"][0][0], trace["x1_mm"], places=13)

    def test_subgrid_edit_is_still_located_alongside_a_visible_edit(self):
        def mixed(data):
            data["tracks"].append(corner(data).copy())
            next(t for t in data["tracks"] if t["net"] == "LINK")["width_mm"] -= 1e-8

        result = reopen(self.before, revision(self.after, mixed), self.nets)
        self.assertFalse(result["ok"])
        self.assertEqual([row["net"] for row in result["added"]], ["GND"])
        self.assertEqual([row["net"] for row in result["subgridChanges"]], ["LINK"])


if __name__ == "__main__":
    unittest.main()
