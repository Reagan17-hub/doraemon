"""Exercise the user-facing placement trial with real planner and netlist data."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PlacementTrial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "layout plan.json"
        self.output = self.root / "trial"

    def run_case(self, plan, decision, *options):
        self.source.write_text(json.dumps(plan), encoding="utf-8")
        original = self.source.read_bytes()
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts/eda_skill.py"), "trial-placement",
             "--plan", str(self.source), "--out-dir", str(self.output), *options],
            capture_output=True, text=True, encoding="utf-8", cwd=self.root,
        )
        self.assertEqual(proc.returncode, int(decision == "discard"), proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report, json.loads((self.output / "trial.json").read_text(encoding="utf-8")))
        self.assertEqual(report["decision"], decision)
        self.assertEqual(self.source.read_bytes(), original)
        for name in ["changes.html", "candidate.json"]:
            self.assertEqual((self.output / name).exists(), decision == "keep")
        return report

    def test_bound_placement_with_different_netlist_footprint_is_discarded(self):
        net = self.root / "board.net"
        net.write_text("[\nR1\nR0603\n10k\nC25744\n]\n(\nGND\nR1-1\nR1-2\n)\n", encoding="utf8")
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            from draft_support.catalogue import resolve
        finally:
            sys.path.pop(0)
        part = dict(resolve({"lcsc": "C25744"}), designator="R1", x_mm=10, y_mm=10,
                    w_mm=1.8, h_mm=1.2, rotation=0, layer="Top")
        report = self.run_case({"board": {"width_mm": 20, "height_mm": 20},
                                "placements": [part]}, "discard", "--net", str(net))
        self.assertIn("disagree on footprint", report["reason"])

    def test_rechecks_example_and_changes_only_requested_position(self):
        for path in (ROOT / "examples").glob("*/pcb_placement_plan.json"):
            with self.subTest(project=path.parent.name):
                self.output = self.root / path.parent.name
                plan = json.loads(path.read_text(encoding="utf-8"))
                target, other = plan["placements"][:2]
                for field in ("x_mm", "y_mm"):
                    target[field] = other[field]
                report = self.run_case(plan, "keep", "--net", str(path.parent / "pre_eda.net"),
                                       "--only", target["designator"])
                self.assertFalse(report["before"]["ok"])
                self.assertTrue(report["after"]["ok"])
                self.assertEqual(len(report["moves"]), 1)
                candidate = json.loads((self.output / "candidate.json").read_text(encoding="utf-8"))
                corrected = candidate["placements"][0]
                for key in ("x_mm", "y_mm"):
                    target[key] = corrected[key]
                self.assertEqual(plan, candidate)

    def simple_plan(self):
        item = dict(x_mm=5, y_mm=5, layer="Top", rotation=0, w_mm=2, h_mm=2)
        return {"board": dict(width_mm=16, height_mm=16),
                "placements": [dict(item, designator="R1", lock=True), dict(item, designator="R2")]}

    def test_discard_if_locked(self):
        plan = self.simple_plan()
        lock = self.root / "lock.json"
        lock.write_text(json.dumps({"locked_components": [dict(plan["placements"][1], layer=1)]}))
        report = self.run_case(plan, "discard", "--lock", str(lock))
        self.assertEqual(report["locked"], ["R1", "R2"])
        self.assertTrue(report["after"]["conflicts"])

    def test_discard_if_radius_too_small(self):
        self.run_case(self.simple_plan(), "discard", "--max-move-mm", "1")

    def test_opposite_sides_are_independent(self):
        plan = self.simple_plan()
        plan["placements"][1]["layer"] = "Bottom"
        self.run_case(plan, "unchanged")

    def test_mounting_hole_blocks_both_sides(self):
        plan = self.simple_plan()
        plan["placements"].pop(0)
        plan["placements"][0]["layer"] = "Bottom"
        plan["mounting_holes"] = [{"x_mm": 5, "y_mm": 5}]
        self.run_case(plan, "keep")

    def test_rotated_body_exceeds_outline(self):
        plan = self.simple_plan()
        plan["placements"][1].update(x_mm=1, y_mm=10, rotation=90, w_mm=1, h_mm=4)
        self.run_case(plan, "keep")

    def test_bad_geometry_stops_trial(self):
        plan = self.simple_plan()
        plan["placements"][1]["x_mm"] = "NaN"
        self.run_case(plan, "discard")
