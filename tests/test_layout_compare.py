"""Offline regression tests for the public layout-compare command."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "pulselab"
A, B, C = (EXAMPLE / name for name in ("A-auto-far.json", "B-auto-near.json", "C-critical.json"))
POLICY = EXAMPLE / "policy.json"
NET = EXAMPLE / "PulseLab.net"
SPAN = "span:U1.8/C3.1"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


class LayoutCompare(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.html = self.work / "report files" / "compare.html"
        self.output = self.html.with_suffix(".json")

    def save(self, name, obj):
        path = self.work / name
        path.write_text(json.dumps(obj), encoding="utf-8")
        return path

    def compare(self, *options, baseline=A, candidates=(B, C), policy=POLICY, net=NET, rc=0):
        cmd = [sys.executable, ROOT / "scripts/eda_skill.py", "layout-compare", "compare",
               "--baseline", baseline, "--candidate", *candidates, "--policy", policy, "--json"]
        if net:
            cmd.extend(["--net", net])
        proc = subprocess.run(cmd + list(options), cwd=self.work, capture_output=True,
                              encoding="utf-8", env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(proc.returncode, rc, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertIs(report["ok"], rc == 0)
        if rc == 2:
            self.assertTrue(report["error"])
            self.assertNotIn("decision", report)
        if rc == 1:
            self.assertEqual(report["decision"], "reject")
            self.assertIsNone(report["selected"])
            self.assertIsNone(report["selectedFile"])
            for row in report["results"]:
                self.assertFalse(row["eligible"])
                self.assertTrue(row["failures"])
        return report

    def test_pulselab_metrics_selection_and_provenance(self):
        files = (A, B, C, POLICY, NET)
        original = [path.read_bytes() for path in files]
        report = self.compare("--out-html", self.html, "--out-json", self.output)
        self.assertEqual([path.read_bytes() for path in files], original)
        self.assertEqual(read(self.output), report)
        self.assertTrue(self.html.is_file())
        self.assertTrue(report["netlistCompared"])
        self.assertEqual((report["decision"], report["selected"], report["selectedFile"]),
                         ("keep", 2, C.name))
        rows = report["results"]
        self.assertEqual([r["sha256"] for r in rows] + [report["policySha256"], report["netSha256"]],
                         [hashlib.sha256(data).hexdigest() for data in original])
        self.assertEqual([r["eligible"] for r in rows], [False, True, True])
        self.assertIn(SPAN, rows[0]["failures"][0])
        self.assertEqual([r["moved"] for r in rows], [[], ["C3"], ["C3"]])
        for key, expected in {SPAN: [10.123, 1.652, 1.652], "vias": [0, 1, 5],
                              "total": [131.889, 122.939, 71.158],
                              "length:TIME": [10.314, 16.011, 10.312]}.items():
            self.assertEqual([round(r["metrics"][key], 3) for r in rows], expected)
        self.assertAlmostEqual(rows[2]["delta"]["total"], -60.730986, places=5)

    def test_via_limit_and_priority_can_each_select_b(self):
        for change in ({"max": {SPAN: 2, "vias": 1}},
                       {"minimize": ["vias", "length:TIME", "length:DRV", "total"]}):
            with self.subTest(change=change):
                policy = self.save("policy.json", read(POLICY) | change)
                report = self.compare(policy=policy)
                self.assertEqual(report["selectedFile"], B.name)
                self.assertEqual(report["results"][2]["eligible"], "max" not in change)
                if "minimize" in change:
                    self.assertEqual(report["policy"]["max"]["vias"], 5)
                    self.assertEqual(report["ranking"], [1, 2])
                    self.assertEqual(report["decisiveMetric"], "vias")

    def test_no_eligible_layout_still_writes_reports(self):
        policy = read(POLICY)
        policy["max"]["vias"] = 0
        report = self.compare("--out-json", self.output, "--out-html", self.html,
                              policy=self.save("tight.json", policy), rc=1)
        self.assertEqual(read(self.output), report)
        self.assertTrue(self.html.is_file())
        self.assertEqual(report["policy"], policy)

    def test_width_floor_checks_narrowest_segment_and_accepts_equality(self):
        policy = read(POLICY)
        policy["minWidthMm"]["V3V3"] = 0.254
        self.assertEqual(self.compare(policy=self.save("equal.json", policy))["selectedFile"], C.name)
        policy["minWidthMm"]["V3V3"] = 0.255
        report = self.compare(policy=self.save("higher.json", policy), rc=1)
        for row in report["results"]:
            self.assertIn("width for V3V3", " ".join(row["failures"]))

    def test_disallowed_move_and_reference_plane_are_hard_limits(self):
        fixed = self.save("fixed.json", read(POLICY) | {"allowMove": []})
        for row in self.compare(policy=fixed, rc=1)["results"][1:]:
            self.assertIn("Unauthorized movement of C3", row["failures"])
        top = self.save("plane.json", read(POLICY) | {"plane": {"layer": 1, "net": "GND"}})
        for row in self.compare(policy=top, rc=1)["results"]:
            self.assertIn("Expected solid GND pour on L1", row["failures"])
            self.assertIn("Other traces on reference layer L1", row["failures"])

    def test_submicrometre_difference_defers_to_next_priority(self):
        policy = self.save("rounded.json", read(POLICY) | {"minimize": ["length:DIS", "total"]})
        report = self.compare(policy=policy)
        b, c = (row["metrics"] for row in report["results"][1:])
        self.assertLess(b["length:DIS"], c["length:DIS"])
        self.assertEqual(round(b["length:DIS"], 3), round(c["length:DIS"], 3))
        self.assertEqual(report["selectedFile"], C.name)

    def test_tied_scores_keep_baseline_or_first_eligible_candidate(self):
        policy = self.save("span.json", read(POLICY) | {"minimize": [SPAN]})
        report = self.compare(baseline=B, candidates=(C,), policy=policy, net=None)
        self.assertEqual((report["decision"], report["selected"]), ("unchanged", 0))
        self.assertFalse(report["netlistCompared"])
        self.assertNotIn("netSha256", report)
        for order in ((B, C), (C, B)):
            report = self.compare(candidates=order, policy=policy)
            self.assertEqual(report["selectedFile"], order[0].name)

    def test_locked_connector_and_pad_offsets(self):
        moved, shifted = read(C), read(C)
        next(c for c in moved["components"] if c["designator"] == "J1")["x_mm"] += 1
        for pad in moved["layoutEvidence"]["pads"]:
            if pad["ref"] == "J1":
                pad["x_mm"] += 1
        shifted["layoutEvidence"]["pads"][0]["y_mm"] += 0.1
        report = self.compare(candidates=(self.save("moved.json", moved), self.save("pad.json", shifted)), rc=1)
        self.assertIn("Unauthorized movement of J1", report["results"][1]["failures"])
        self.assertIn("relative to component", report["results"][2]["failures"][0])

    def test_locked_copper_survives_reversed_endpoints_but_not_unlock_or_move(self):
        base = read(C)
        base["vias"][0]["primitiveLock"] = True
        baseline = self.save("base.json", base)
        unlocked, moved, reversed_line = (read(baseline) for _ in range(3))
        unlocked["tracks"][0]["primitiveLock"] = False
        moved["vias"][0]["x_mm"] += 0.1
        track = reversed_line["tracks"][0]
        for a, b in (("x1_mm", "x2_mm"), ("y1_mm", "y2_mm")):
            track[a], track[b] = track[b], track[a]
        candidates = [self.save(f"{i}.json", s) for i, s in enumerate((unlocked, moved, reversed_line))]
        rows = self.compare(baseline=baseline, candidates=candidates)["results"]
        self.assertEqual([r["eligible"] for r in rows], [True, False, False, True])
        for row in rows[1:3]:
            self.assertIn("Locked trace or via changed", row["failures"])

    def test_independent_netlist_mismatch(self):
        net = self.work / "other.net"
        net.write_text(NET.read_text(encoding="utf-8").replace("U1-8", "U1-9"), encoding="utf-8")
        for row in self.compare(net=net, rc=1)["results"]:
            self.assertIn("Netlist mismatch on V3V3", row["failures"])

    def test_failed_checks_exclude_an_otherwise_better_candidate(self):
        dirty, open_net, unfilled, other = (read(C) for _ in range(4))
        dirty["drc"]["warningCount"] = 1
        open_net["ratlines"] = 1
        unfilled["pours"][0]["rebuilt"] = False
        other["layoutEvidence"]["pcbUuid"] = "other-board"
        bad = [self.save(f"{i}.json", s) for i, s in enumerate((dirty, open_net, unfilled, other))]
        report = self.compare(candidates=(B, *bad))
        self.assertEqual(report["selectedFile"], B.name)
        for row, expected in zip(report["results"][2:], ("DRC", "ratlines", "fill", "PCB identity"), strict=True):
            self.assertFalse(row["eligible"])
            self.assertIn(expected, " ".join(row["failures"]))

    def test_invalid_policy_and_duplicate_keys(self):
        for change in ({"allowMove": ["J1"]}, {"minimize": ["length:UNKNOWN"]},
                       {"minimize": ["vias", "vias"]}, {"max": {"vias": False}}, {"typo": 1}):
            with self.subTest(change=change):
                self.compare(policy=self.save("invalid.json", read(POLICY) | change), rc=2)
        path = self.work / "duplicate.json"
        path.write_text('{"minimize":["total"],"minimize":["vias"]}', encoding="utf-8")
        self.assertIn("Duplicate", self.compare(policy=path, rc=2)["error"])

    def test_invalid_evidence_stops_ranking_before_writing(self):
        missing, duplicate, wrong_length, nonfinite = (read(C) for _ in range(4))
        del missing["layoutEvidence"]
        pads = duplicate["layoutEvidence"]["pads"]
        pads.append(pads[0])
        wrong_length["tracks"][0]["length_mm"] += 1
        nonfinite["tracks"][0]["x1_mm"] = float("nan")
        for i, obj in enumerate((missing, duplicate, wrong_length, nonfinite)):
            with self.subTest(case=i):
                self.compare("--out-json", self.output, candidates=(B, self.save("bad.json", obj)), rc=2)
                self.assertFalse(self.output.exists())

    def test_colliding_or_existing_output_is_not_overwritten(self):
        self.compare("--out-html", self.html, "--out-json", self.html, rc=2)
        self.assertFalse(self.html.exists())
        self.save("kept.json", {"retain": True})
        self.compare("--out-html", self.html, "--out-json", "kept.json", rc=2)
        self.assertFalse(self.html.exists())
        self.assertEqual(read(self.work / "kept.json"), {"retain": True})

    def test_html_embeds_untrusted_data_as_json(self):
        name = '板 & </script><script id="unexpected">42</script>'
        net = self.work / "extra.net"
        net.write_text(NET.read_text(encoding="utf-8") + f"\n(\n{name}\nU1-9\n)\n", encoding="utf-8")
        report = self.compare("--out-html", self.html, net=net, rc=1)
        html = self.html.read_text(encoding="utf-8")
        self.assertIn(name, " ".join(report["results"][0]["failures"]))
        self.assertNotIn('<script id="unexpected">', html)
        data = re.search(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', html, re.S)
        self.assertIsNotNone(data)
        payload = json.loads(data.group(1))
        self.assertEqual(payload["report"], report)
        self.assertEqual(len(payload["views"]), 3)
        self.assertNotIn(".innerHTML", html)


if __name__ == "__main__":
    unittest.main()
