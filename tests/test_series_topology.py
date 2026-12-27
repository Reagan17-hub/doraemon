"""Analytic trees, rejected geometry and two native readbacks. No editor required."""

import json
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from layout_compare import Layout
from layout_support.paths import measure
from layout_support.series_topology import audit

PAIR = "A.1/B.1"


def wire(p, q, layer=1, net="N"):
    return {
        "x1_mm": p[0],
        "y1_mm": p[1],
        "x2_mm": q[0],
        "y2_mm": q[1],
        "layer": layer,
        "net": net,
        "width_mm": 0.2,
    }


def pad(ref, x, y, layer=1, net="N"):
    return {
        "ref": ref,
        "x_mm": x,
        "y_mm": y,
        "layer": layer,
        "net": net,
        "hole_mil": ["ROUND", 20] if layer == 12 else None,
    }


def board(*edges):
    return SimpleNamespace(
        layers=[1, 2],
        evidence={"freePads": []},
        pads={"A.1": pad("A", 0, 0), "B.1": pad("B", 8, 0)},
        data={"tracks": [wire((0, 0), (8, 0)), *edges], "vias": [], "pours": []},
    )


class SeriesTrees(unittest.TestCase):
    def test_distinct_endpoints_cannot_be_closed_by_the_grid(self):
        b = board()
        b.data["tracks"] = [wire((0, 0), (4, 0)), wire((4 + 1e-8, 0), (8, 0))]
        with self.assertRaisesRegex(ValueError, "Sub-grid gap"):
            audit(b, PAIR)

    def test_shared_branch_and_dangling_tip(self):
        b = board(wire((4, 0), (4, 5)), wire((4, 2), (6, 2)), wire((0, 0), (-1, -1)))
        b.pads.update({"I.1": pad("I", 3, 0), "M.1": pad("M", 4, 1), "T.1": pad("T", 4, 5)})
        row = audit(b, PAIR)
        self.assertEqual(row["inlinePads"], ["I.1"])
        self.assertEqual(row["branchPads"], ["M.1", "T.1"])
        self.assertEqual((row["stubCount"], row["danglingCount"]), (3, 2))
        self.assertEqual(row["lengthMm"], 8)
        self.assertAlmostEqual(row["branchMm"], 7 + math.sqrt(2))
        self.assertEqual(row["longestStubMm"], 5)
        (leg,) = row["legs"]
        self.assertEqual(len(leg["branchSegments"]), 5)
        self.assertEqual(leg["padLocations"]["M.1"], [{"layer": 1, "at": [4, 1]}])
        (tap,) = [s for s in leg["stubs"] if s["pads"]]
        self.assertEqual(tap["pads"], ["T.1"])
        self.assertEqual([p["at"] for p in tap["points"]], [[4, 0], [4, 1], [4, 2], [4, 5]])
        self.assertAlmostEqual(sum(s["lengthMm"] for s in leg["stubs"]), 9 + math.sqrt(2))
        self.assertEqual(json.loads(json.dumps(row, allow_nan=False)), row)

    def test_branch_via_crosses_main_on_other_layer(self):
        b = board(wire((2, 2), (2, 0)), wire((2, 2), (4, 2), 2), wire((4, 2), (4, -2), 2))
        b.data["vias"].append({"net": "N", "type": 0, "x_mm": 2, "y_mm": 2})
        b.pads["T.1"] = pad("T", 4, -2, 2)
        row = audit(b, PAIR)
        self.assertEqual((row["switches"], row["branchSwitches"], row["branchMm"]), (0, 1, 8))
        (leg,) = row["legs"]
        self.assertEqual(
            leg["branchTransitions"], [{"kind": "via", "fromLayer": 1, "toLayer": 2, "at": [2, 2]}]
        )
        (stub,) = leg["stubs"]
        self.assertEqual((stub["switches"], stub["lengthMm"]), (1, 8))
        self.assertEqual(stub["tip"], {"layer": 2, "at": [4, -2]})
        self.assertEqual(stub["root"], {"layer": 1, "at": [2, 0]})

    def test_inline_through_pad_and_main_layer_transition(self):
        b = board(wire((8, 0), (10, 0), 2))
        b.pads["B.1"] = pad("B", 10, 0, 2)
        b.pads["P.1"] = pad("P", 8, 0, 12)
        row = audit(b, PAIR)
        self.assertEqual((row["lengthMm"], row["switches"], row["branchMm"]), (10, 1, 0))
        self.assertEqual(row["inlinePads"], ["P.1"])
        self.assertEqual(row["legs"][0]["transitions"][0]["kind"], "through-pad")

    def test_chain_combines_distinct_nets_without_counting_components(self):
        b = board(
            wire((0, 0), (0, 1)),
            wire((12, 0), (20, 0), net="Q"),
            wire((18, 0), (18, -3), net="Q"),
            wire((22, 0), (25, 0), net="S"),
        )
        b.pads.update(
            {
                "B.2": pad("B", 12, 0, net="Q"),
                "C.1": pad("C", 20, 0, net="Q"),
                "C.2": pad("C", 22, 0, net="S"),
                "D.1": pad("D", 25, 0, net="S"),
            }
        )
        pair = PAIR + "/B.2/C.1/C.2/D.1"
        for spec in (pair, "/".join(reversed(pair.split("/")))):
            row = audit(b, spec)
            self.assertEqual((row["lengthMm"], row["branchMm"], row["stubCount"]), (19, 4, 2))
            self.assertEqual(row["longestStubMm"], 3)
        b.pads["C.2"]["net"] = b.pads["D.1"]["net"] = "N"
        with self.assertRaisesRegex(ValueError, "revisit"):
            audit(b, pair)

    def test_reject_loop_overlap_or_disconnected_fragments(self):
        for case in (
            board(wire((3, 0), (6, 0))),
            board(wire((8, 0), (0, 0))),
            board(wire((2, 0), (3, 1)), wire((3, 1), (4, 0))),
            board(wire((1, 0.0005), (1, 2))),
            board(wire((3, 0), (6, 0)), wire((0, 1), (1, 1))),
        ):
            with self.subTest(edges=case.data["tracks"]), self.assertRaises(ValueError):
                audit(case, PAIR)

    def test_missing_or_ambiguous_evidence_is_not_a_zero_length_branch(self):
        b = board()
        for field in (b.evidence["freePads"], b.data["pours"], b.data["vias"]):
            item = {"net": "other", "type": 0, "x_mm": 2, "y_mm": 0}
            field.append(item)
            self.assertEqual(audit(b, PAIR)["stubCount"], 0)
            item["net"] = "N"
            with self.assertRaises(ValueError):
                audit(b, PAIR)
            field.clear()
        for location in ((0, 0), (2, 3)):
            b.pads["X.1"] = pad("X", *location)
            with self.assertRaises(ValueError):
                audit(b, PAIR)

    def test_saved_branches_and_cross_net_path(self):
        loop = Layout.load(ROOT / "examples/looplab/far.json")
        row = audit(loop, "J1.2/U1.2")
        self.assertAlmostEqual(row["lengthMm"], 11.39952)
        self.assertAlmostEqual(row["branchMm"], 1.78562)
        self.assertEqual(row["branchPads"], ["R1.1"])
        self.assertEqual(row["legs"][0]["stubs"][0]["root"]["at"], [7.62, 10.16])
        pulse = Layout.load(ROOT / "examples/pulselab/B-auto-near.json")
        pair = "U1.3/R3.1/R3.2/J1.3"
        chain = audit(pulse, pair)
        self.assertEqual((chain["stubCount"], chain["branchMm"]), (0, 0))
        for leg, actual in zip(measure(pulse, pair, {})["legs"], chain["legs"], strict=True):
            self.assertEqual({k: actual[k] for k in leg}, leg)


if __name__ == "__main__":
    unittest.main()
