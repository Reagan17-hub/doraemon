"""Regression checks for the public trial-netlist command."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "scripts" / "eda_skill.py"


class TrialNetlistTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source.net"
        self.plan = self.root / "connections.json"
        self.output = self.root / "trial"

    def trial(self, raw, plan, *options, expected=1):
        self.source.write_bytes(raw)
        self.plan.write_text(plan, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(CLI), "trial-netlist", "--net", str(self.source),
             "--connections", str(self.plan), "--out-dir", str(self.output), *options],
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertEqual(self.source.read_bytes(), raw)
        self.assertEqual(set(self.root.iterdir()), {self.source, self.plan, self.output})
        report = json.loads(result.stdout)
        if expected != 2:
            self.assertEqual(report, json.loads((self.output / "trial.json").read_text(encoding="utf-8")))
            self.assertEqual(report["decision"], "keep" if expected == 0 else "discard")
            self.assertEqual((self.output / "candidate.net").exists(), expected == 0)
        return report

    def test_keeps_verified_change_and_refuses_to_overwrite(self):
        raw = b"\xef\xbb\xbf[\r\nJ1\r\nFP\r\nIC\r\n]\r\n(\r\nSDA\r\nJ1-1\r\n)\r\n"
        plan = '{"SDA":["J1-2"]}'
        report = self.trial(raw, plan, expected=0)
        candidate = (self.output / "candidate.net").read_bytes()
        self.assertEqual(candidate, raw.replace(b")", b"J1-2\r\n)"))
        self.assertEqual(hashlib.sha256(candidate).hexdigest(), report["candidateSha256"])
        self.assertEqual(report["diff"]["modifiedNets"]["SDA"]["addedPins"], ["J1-2"])
        self.trial(raw, plan, expected=2)
        self.assertEqual((self.output / "candidate.net").read_bytes(), candidate)

    def test_discards_short_circuit_despite_cleared_dangling_pin(self):
        report = self.trial(b"[\nR1\n]\n(\nSDA\nR1-1\n)\n", '{"SDA":["R1-2"]}')
        self.assertTrue(report["after"]["ok"])
        self.assertEqual(report["after"]["blockedBy"], ["erc"])
        self.assertTrue(report["after"]["erc"]["failures"])

    def test_keeps_dft_repair_even_when_net_counts_already_pass(self):
        raw = (b"[\nU1\n]\n[\nJ1\n]\n(\nSWDIO\nU1-1\nU1-2\n)\n"
               b"(\nSWCLK\nU1-3\nU1-4\n)\n")
        report = self.trial(raw, '{"SWDIO":["J1-1"],"SWCLK":["J1-2"]}', expected=0)
        self.assertEqual(report["before"]["blockedBy"], ["dft"])
        self.assertTrue(report["after"]["dft"]["debugChannels"]["SWD"]["accessible"])

    def test_preserves_minimum_pin_assertion(self):
        report = self.trial(b"[\nJ1\n]\n(\nSDA\nJ1-1\n)\n", '{"SDA":["J1-2"]}', "--require-net", "SDA:3")
        self.assertEqual(report["after"]["blockedBy"], ["netlist"])

    def test_strict_warnings_block_acceptance(self):
        report = self.trial(b"[\nU1\n]\n(\nSDA\nU1-1\n)\n", '{"SDA":["U1-2"]}', "--strict-warnings")
        self.assertEqual(report["after"]["blockedBy"], ["dft"])
        self.assertTrue(report["after"]["dft"]["warnings"])

    def test_unknown_baseline_component_blocks_repair(self):
        report = self.trial(b"[\nJ1\n]\n(\nSDA\nJ2-1\n)\n", '{"SDA":["J1-1"]}')
        self.assertIn("error", report)
        self.assertNotIn("after", report)

    def test_rejects_reassigned_pin(self):
        raw = b"[\nJ1\n]\n(\nSCL\nJ1-A\nJ1-B\n)\n(\nSDA\nJ1-C\n)\n"
        report = self.trial(raw, '{"SDA":["J1-a"]}')
        self.assertIn("error", report)
        self.assertNotIn("after", report)

    def test_duplicate_keys_do_not_hide_edits(self):
        report = self.trial(b"[\nJ1\n]\n(\nSDA\nJ1-1\n)\n", '{"SDA":["J1-1"],"SDA":["J1-2"]}')
        self.assertIn("error", report)
        self.assertNotIn("after", report)

    def test_rejects_duplicate_baseline_blocks(self):
        raw = b"[\nJ1\n]\n(\nSDA\nJ1-3\n)\n(\nSDA\nJ1-1\n)\n"
        report = self.trial(raw, '{"SDA":["J1-2"]}')
        self.assertIn("error", report)
        self.assertNotIn("after", report)


if __name__ == "__main__":
    unittest.main()
