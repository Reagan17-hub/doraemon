"""Offline checks for the evidence and ranking boundaries of layout-compare."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "pulselab"
sys.path.insert(0, str(ROOT / "scripts"))
from layout_compare import Layout, compare, read_pin_map


class ProtelEndpoints(unittest.TestCase):
    def test_export_columns_and_component_block(self):
        export = ("PROTEL NETLIST 2.0\n[\nDESIGNATOR\nU1\nFOOTPRINT\nSOIC8\n]\n"
                  "(\nCV\nC2-1 X Passive\nU1-5\tCV\tInput\n)\n(\nGND\nU1-1 X Power\n)\n")
        self.assertEqual(read_pin_map(export.encode("utf-8-sig")),
                         {"CV": ["C2-1", "U1-5"], "GND": ["U1-1"]})

    def test_invalid_blocks_cannot_be_merged_or_ignored(self):
        for text, reason in (
            ("(\nCV\nC2-1\n)\n(\nCV\nU1-5\n)", "Duplicate Protel2 net"),
            ("(\nCV\nC2-1\n)\n(\nGND\nU1-1", "incomplete"),
            ("(\nCV\nC2-1\n)\n[\nU1", "incomplete"),
            ("(\nCV\nC2-1\n]", "Invalid Protel2 block"),
            ("(\nCV\n)", "Empty Protel2 net"),
            ("(\nCV\nU1\n)", "Protel2 endpoint"),
            ("(\nCV\nC2-1\nC2-1 X Passive\n)", "duplicate Protel2 endpoint"),
            ("(\nCV\nC2-1\n)\n(\nGND\nC2-1\n)", "duplicate Protel2 endpoint"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                read_pin_map(text.encode())


class LayoutIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Layout.load(EXAMPLE / "C-critical.json")

    def setUp(self):
        self.data = deepcopy(self.base.data)
        self.evidence = self.data["layoutEvidence"]
        self.rules = self.evidence["rules"]["nets"]

    def candidate(self):
        return Layout(Path("candidate.json"), self.data, "")

    def test_net_rule_order_is_irrelevant_but_assignment_matters(self):
        self.rules.reverse()
        policy = {"minimize": ["total"]}
        report = compare([self.base, self.candidate()], policy)
        self.assertEqual(report["ranking"], [0, 1])
        self.rules[0]["Track"] = "wide"
        report = compare([self.base, self.candidate()], policy)
        self.assertEqual(report["results"][1]["failures"], ["Changed rules"])

    def test_conflicting_drc_details_disqualify_an_otherwise_clean_layout(self):
        policy = {"minimize": ["total"]}
        for key in ("violations", "list", "items"):
            for rows in ([{"type": "clearance"}], "unknown", {}, False):
                with self.subTest(key=key, rows=rows):
                    self.data["drc"][key] = rows
                    result = compare([self.base, self.candidate()], policy)
                    self.assertEqual(result["ranking"], [0])
                    self.assertIn("DRC", result["results"][1]["failures"][0])
            self.data["drc"][key] = []
            self.assertEqual(compare([self.base, self.candidate()], policy)["ranking"], [0, 1])

    def test_missing_or_duplicate_assignment(self):
        removed = self.rules.pop()
        with self.assertRaisesRegex(ValueError, "Missing per-net rule"):
            self.candidate()
        self.rules.extend([removed, removed.copy()])
        with self.assertRaisesRegex(ValueError, "duplicate net rule"):
            self.candidate()

    def check_invalid_field(self, obj, key, value, reason):
        original = obj[key]
        obj[key] = value
        try:
            with self.assertRaisesRegex(ValueError, reason):
                self.candidate()
        finally:
            obj[key] = original

    def test_net_summary_must_match_segments(self):
        stats = self.data["netTrackStats"]["V3V3"]
        for field, value, reason in (
            ("min_width_mm", 0.255, "min_width_mm"),
            ("max_width_mm", 0.405, "max_width_mm"),
            ("length_mm", stats["length_mm"] + 0.01, "net length"),
            ("layers", [2], "trace layers"),
            ("layers", [True], "trace layers"),
        ):
            with self.subTest(field=field, value=value):
                self.check_invalid_field(stats, field, value, reason + " on V3V3")

    def test_true_cannot_stand_for_integer_one(self):
        copper = self.evidence["copperLayers"]
        top = next(row for row in self.evidence["stackup"]["layers"] if row["layerId"] == 1)
        for obj, key, reason in (
            (self.evidence, "version", "layout-compare capture"),
            (copper, copper.index(1), "copper layers"),
            (top, "layerId", "layer stack"),
            (self.data["tracks"][0], "layer", "Layer IDs"),
        ):
            with self.subTest(key=key):
                self.assertEqual(obj[key], 1)
                self.check_invalid_field(obj, key, True, reason)

    def test_half_micron_rounds_up_before_consulting_next_priority(self):
        near = Layout.load(EXAMPLE / "B-auto-near.json")
        policy = {"minimize": ["length:DIS", "total"]}
        # C has 4.254954 mm of DIS and the shorter total. Adjust one vertical segment of B.
        for target, winner, metric in ((4.254499, 0, "length:DIS"), (4.254500, 1, "total")):
            with self.subTest(target=target):
                data = deepcopy(near.data)
                track = next(t for t in data["tracks"] if t["net"] == "DIS"
                             and t["x1_mm"] == t["x2_mm"] and t["y2_mm"] > t["y1_mm"])
                track["length_mm"] += target - near.length["DIS"]
                track["y2_mm"] = track["y1_mm"] + track["length_mm"]
                report = compare([Layout(near.path, data, ""), self.base], policy)
                self.assertEqual(report["results"][0]["metrics"]["length:DIS"], target)
                self.assertEqual((report["selected"], report["decisiveMetric"]), (winner, metric))


if __name__ == "__main__":
    unittest.main()
