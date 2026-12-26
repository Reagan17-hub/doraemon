"""End-to-end offline commands including a known DRC counterexample."""
from pathlib import Path
import contextlib
import io
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import trace_trial as cli
from layout_support import editor
from layout_support.scan import scan

EX = ROOT/"examples/pulselab"
B = EX/"B-auto-near.json"
NET = EX/"PulseLab.net"


class OfflineScan(unittest.TestCase):
    def command(self, *opts, rc=0):
        with contextlib.redirect_stdout(io.StringIO()) as out, patch.object(cli, "CopySession") as session:
            code = cli.main([*opts, "--snapshot", str(B), "--json"])
            session.assert_not_called()
        self.assertEqual(code, rc, out.getvalue()[:400])
        return json.loads(out.getvalue())

    def test_offline_shortlist_is_not_only_sorted_by_saving(self):
        result = self.command("scan", "--net", str(NET))
        self.assertTrue(result["netlistCompared"])
        self.assertEqual(result["checkedPairs"], 42)
        rows = result["candidates"]
        self.assertEqual(len(rows) + sum(result["skipped"].values()), 42)
        self.assertEqual([c["net"] for c in rows if c["directionsWithoutCrossing"]], ["V3V3", "CV"])
        risk, = [c for c in rows if c["net"] == "DRV"]
        self.assertEqual(risk["directionsWithoutCrossing"], [])
        self.assertEqual(risk["crossingNets"], ["TIME"])
        self.assertGreater(risk["savedPathMm"], rows[0]["savedPathMm"])

    def test_one_signal_and_pair_budget(self):
        result = self.command("scan", "--signal", "DRV")
        self.assertFalse(result["netlistCompared"])
        self.assertEqual(result["checkedPairs"], 1)
        self.assertIn("Unknown signal", self.command("scan", "--signal", "bad", rc=2)["error"])
        layout = cli.Layout.load(B)
        layout.pads.update({str(i): {"net": "huge", "layer": 1, "hole_mil": None} for i in range(80)})
        with self.assertRaisesRegex(ValueError, "Too many"):
            scan(layout)

    def test_large_ground_pour_does_not_crowd_out_shorter_detours(self):
        layout = cli.Layout.load(B)
        original = scan(layout)
        layout.pads.update({f"J99.{i}": {"net": "GND", "layer": 1, "hole_mil": None} for i in range(240)})
        result = scan(layout)
        self.assertGreater(result["checkedPairs"], 30000)
        self.assertEqual(result["screenedPairs"], original["screenedPairs"])
        self.assertEqual(result["candidates"], original["candidates"])
        self.assertEqual(result["checkedPairs"], sum(result["skipped"].values()) + len(result["candidates"]))

    def test_predicted_intersections_match_jlceda_drc(self):
        result = self.command("plan", "--pair", "U1.3/R3.1", "--net", str(NET))
        for proposal, x_mil in zip(result["plan"]["candidates"], [584.6585, 584.9985]):
            hit, = proposal["crossings"]
            self.assertEqual((hit["net"], hit["layer"]), ("TIME", 1))
            for actual, mil in zip(hit["pointMm"], (x_mil, 163.6196)):
                self.assertAlmostEqual(actual, mil*.0254, places=6)
        self.assertFalse(cli.clean_checks({key: dict(failedItems=0, state="passed", ok=True,
                                                      ratlines=0, totalCount=1) for key in ("before", "after")}))
        self.assertEqual(self.command("plan", "--pair", "U1.3/R3.1/R3.2/J1.3", rc=1)["decision"], "no-trial")

    def test_output_is_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"choices.json"
            result = self.command("scan", "--out-json", str(out))
            self.assertEqual(cli.decode(out.read_bytes()), result)
            self.command("measure", "--pair", "C3.1/U1.8", "--out-json", str(out), rc=2)
            self.assertEqual(cli.decode(out.read_bytes()), result)

    def test_cleanup_failure_retains_original_error_and_location(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli.tempfile, "mkdtemp", return_value=tmp), \
             patch.object(cli, "copy_project", return_value=Path(tmp)/"copy.eprj3"), \
             patch.object(cli, "unopened", side_effect=editor.EditorError("unclear session")), \
             patch.object(cli, "remove_stage") as clean:
            with self.assertRaises(ValueError) as caught, cli.stage("client", "one", Path("board.eprj3"), {}):
                raise editor.EditorError("timeout at save")
            self.assertIn("unclear session", str(caught.exception))
            self.assertIn("timeout at save", str(caught.exception))
            self.assertIn(str(Path(tmp).resolve()), str(caught.exception))
            clean.assert_not_called()


if __name__ == "__main__":
    unittest.main()
