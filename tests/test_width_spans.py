"""Width exposure of a routed pad path, independent of editor sessions."""

import copy
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from layout_compare import Layout
from layout_support.paths import measure
from layout_support.width_spans import audit, validate

WINDOW = {"minWidthMm": 0.24, "maxWidthMm": 0.27, "maxRunMm": 1, "maxTotalMm": 2}


def wire(a, b, width, layer=1):
    return {
        "net": "N",
        "layer": layer,
        "width_mm": width,
        "x1_mm": a[0],
        "y1_mm": a[1],
        "x2_mm": b[0],
        "y2_mm": b[1],
    }


def path(*traces, via=None, end=(4, 0)):
    pads = {
        "A.1": {"ref": "A", "net": "N", "layer": 1, "x_mm": 0, "y_mm": 0},
        "B.1": {"ref": "B", "net": "N", "layer": 2 if via else 1, "x_mm": end[0], "y_mm": end[1]},
    }
    holes = [{"net": "N", "type": 0, "x_mm": via[0], "y_mm": via[1]}] if via else []
    board = SimpleNamespace(data={"tracks": traces, "vias": holes, "pours": []}, pads=pads, layers=[1, 2])
    return measure(board, "A.1/B.1", {})


class WidthSpans(unittest.TestCase):
    def test_equal_min_width_different_length(self):
        def screen(mil):
            end = (mil * 0.0254, 0)
            return audit(path(wire((0, 0), end, 0.2032), wire(end, (4, 0), 0.254)), WINDOW)

        short, long = screen(20), screen(120)
        self.assertEqual(short["minWidthMm"], long["minWidthMm"])
        self.assertEqual((short["totalMm"], long["totalMm"]), (0.508, 3.048))
        self.assertTrue(short["clear"])
        self.assertEqual(long["failures"], ["maxRunMm", "maxTotalMm"])
        self.assertAlmostEqual(long["percent"], 76.2)

    def test_bend_then_recovery_then_new_run(self):
        m = path(
            wire((1, 0), (0, 0), 0.2),
            wire((1, 0), (1, 1), 0.3),
            wire((1, 1), (3, 1), 0.25),
            wire((3, 1), (4, 0), 0.19),
        )
        total = 2 + math.sqrt(2)
        limits = dict(WINDOW, maxRunMm=2, maxTotalMm=total)
        result = audit(m, limits)
        self.assertTrue(result["clear"])
        first, second = result["runs"]
        self.assertEqual(first["points"], [[0, 0], [1, 0], [1, 1]])
        self.assertEqual(first["tracks"], [0, 1])
        self.assertEqual((first["minWidthMm"], first["maxWidthMm"]), (0.2, 0.3))
        self.assertEqual((second["start"], second["end"]), ([3, 1], [4, 0]))
        self.assertEqual(result["longestRunMm"], 2)
        self.assertEqual(result["totalMm"], total)
        for key in ("maxRunMm", "maxTotalMm"):
            self.assertEqual(audit(m, {**limits, key: limits[key] - 1e-8})["failures"], [key])

    def test_cut_at_terminal_excludes_other_copper_on_same_net(self):
        m = path(wire((-1, 0), (5, 0), 0.2), wire((2, 0), (2, 5), 0.1))
        result = audit(m, WINDOW)
        (run,) = result["runs"]
        self.assertEqual(result["minWidthMm"], 0.2)
        self.assertEqual((run["lengthMm"], run["start"], run["end"]), (4, [0, 0], [4, 0]))
        self.assertEqual(run["points"], [[0, 0], [2, 0], [4, 0]])
        self.assertEqual(result["percent"], 100)

    def test_layer_changes_and_coordinate_breaks_do_not_join_runs(self):
        m = path(wire((0, 0), (2, 0), 0.2), wire((2, 0), (4, 0), 0.2, 2), via=(2, 0))
        result = audit(m, dict(WINDOW, maxRunMm=2))
        self.assertEqual(result["failures"], ["maxTotalMm"])
        self.assertEqual([r["layer"] for r in result["runs"]], [1, 2])
        self.assertEqual(result["lengthMm"], 4)
        # For disjoint pieces, exclude the gap from both counts.
        m["legs"][0]["segments"][1].update(layer=1, start=[3, 0], end=[5, 0])
        result = audit(m, WINDOW)
        self.assertEqual((result["longestRunMm"], result["totalMm"]), (2, 4))

    def test_real_series_path_does_not_bridge_resistor(self):
        board = Layout.load(ROOT / "examples/pulselab/C-critical.json")
        m = measure(board, "U1.3/R3.1/R3.2/J1.3", {})
        report = audit(m, dict(WINDOW, maxWidthMm=0.25, maxRunMm=13))
        self.assertEqual(report["failures"], ["maxTotalMm"])
        self.assertEqual([(r["leg"], r["net"]) for r in report["runs"]], [(0, "DRV"), (1, "FOUT")])
        self.assertEqual(report["totalMm"], m["lengthMm"])
        self.assertEqual(report["longestRunMm"], m["legs"][1]["lengthMm"])
        self.assertEqual([leg["percent"] for leg in report["legs"]], [100, 100])

    def test_width_boundaries_and_native_conversion(self):
        m = path(wire((0, 0), (2, 0), 14 * 0.0254), wire((2, 0), (4, 0), 0.4))
        exact = {"minWidthMm": 0.3556, "maxWidthMm": 0.4, "maxRunMm": 0, "maxTotalMm": 0}
        clean = audit(m, exact)
        self.assertTrue(clean["clear"])
        self.assertEqual((clean["runs"], clean["totalMm"], clean["percent"]), ([], 0, 0))
        self.assertEqual(audit(m, dict(exact, minWidthMm=0.35560001))["totalMm"], 2)
        self.assertEqual(audit(m, dict(exact, maxWidthMm=0.39999999))["totalMm"], 2)

    def test_invalid_limits_are_not_coerced(self):
        for bad in [
            None,
            {},
            [],
            dict(WINDOW, extra=0),
            dict(WINDOW, minWidthMm=0),
            dict(WINDOW, minWidthMm=0.3),
        ]:
            with self.assertRaises(ValueError):
                validate(bad)
        for key in WINDOW:
            for bad in [False, "1", -1, None, math.nan, math.inf, 10**500]:
                with self.assertRaises(ValueError):
                    validate({**WINDOW, key: bad})

    def test_incomplete_or_contradictory_path_evidence(self):
        m = path(wire((0, 0), (4, 0), 0.25))
        for bad in [None, {}, {"legs": []}, dict(m, lengthMm=5)]:
            with self.assertRaises(ValueError):
                audit(bad, WINDOW)
        for edits in [{"segments": []}, {"sameNetPour": True}, {"net": ""}, {"lengthMm": 1}]:
            broken = copy.deepcopy(m)
            broken["legs"][0].update(edits)
            with self.assertRaises(ValueError):
                audit(broken, WINDOW)
        for edits in [
            {"widthMm": True},
            {"widthMm": 0},
            {"widthMm": math.inf},
            {"layer": False},
            {"track": -1},
            {"start": [0]},
            {"start": [0, math.nan]},
            {"end": [0, 0]},
        ]:
            broken = copy.deepcopy(m)
            broken["legs"][0]["segments"][0].update(edits)
            with self.assertRaises(ValueError):
                audit(broken, WINDOW)


if __name__ == "__main__":
    unittest.main()
