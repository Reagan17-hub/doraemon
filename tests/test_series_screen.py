"""Independent limits must intersect on the same native readback, even with many plausible boards."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import series_trial as tool
from layout_compare import digest
from layout_support.series_screen import requirements

LAB = ROOT / "examples/serieslab"
POLICY = LAB / "requirements.json"
NET = LAB / "SeriesLab.net"
SOURCE = "U1.4/R2.1/R2.2/U2.2"
INPUT = "J1.2/U1.2"
SAMPLES = [
    "far",
    "near",
    "spaced",
    "middle",
    "inline",
    "hook",
    "dogleg",
    "neck20",
    "neck120",
    "step95",
    "widened",
    "combined",
]


class ScreenTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.chart = self.tmp / "结果.html"

    def policy(self, *rows):
        f = self.tmp / "requirements.json"
        f.write_bytes(json.dumps({"paths": rows}).encode())
        return f

    def screen(self, names, *options, code=0, policy=POLICY, layers=None, plain=False):
        args = [
            "screen",
            "--net",
            NET,
            "--requirements",
            policy,
            "--snapshot",
            *(s if isinstance(s, Path) else LAB / (s + ".json") for s in names),
            "--gerber",
            *(LAB / (s + ".layers.zip") for s in (layers or names)),
            "--reference",
            "GND",
            *options,
        ]
        if not plain:
            args.append("--json")
        stream = io.StringIO()
        with redirect_stdout(stream):
            rc = tool.main(list(map(str, args)))
        text = stream.getvalue()
        self.assertEqual(rc, code, text[:380])
        return text if plain else json.loads(text)

    def test_no_mixing_ok_columns_from_different_boards(self):
        r = self.screen(["near", "inline"], "--out-html", self.chart, code=1)
        self.assertEqual((r["matched"], r["decision"], r["ok"]), ([], "review", False))
        self.assertEqual(
            [[c["ok"] for c in b["checks"]] for b in r["candidates"]], [[False, True], [True, False]]
        )
        self.assertTrue(self.chart.is_file())
        self.assertIn("同板满足全部路径限制 无", self.screen(["inline", "near"], code=1, plain=True))

    def test_all_controls_once_each_and_only_one_match(self):
        path = self.tmp / "report.json"
        with mock.patch.object(tool.copper, "assess", wraps=tool.copper.assess) as assess:
            r = self.screen(SAMPLES, "--out-json", path, "--out-html", self.chart)
        self.assertEqual(assess.call_count, len(SAMPLES))
        self.assertEqual(json.loads(path.read_bytes()), r)
        self.assertEqual(r["matched"], ["combined"])
        self.assertEqual(r["netSha256"], digest(NET.read_bytes()))
        self.assertEqual(r["requirementsSha256"], digest(POLICY.read_bytes()))
        self.assertNotIn("selectedProject", r)
        rows = {b["name"]: b for b in r["candidates"]}
        self.assertEqual(list(rows), SAMPLES)
        self.assertEqual(rows["combined"]["registration"]["topTracks"], 33)
        self.assertEqual(rows["combined"]["checks"][0]["inlinePads"], ["R1.1"])
        self.assertAlmostEqual(rows["combined"]["checks"][1]["legs"][0]["lengthMm"], 1.88214)
        self.assertEqual(rows["near"]["checks"][0]["failures"], ["maxStubMm"])
        self.assertEqual(rows["hook"]["checks"][1]["failures"], ["maxSourceMm", "maxLengthMm"])
        self.assertEqual(rows["neck120"]["checks"][1]["failures"], ["maxSourceMm", "maxRunMm", "maxTotalMm"])
        for key in SAMPLES:
            self.assertEqual(rows[key]["snapshotSha256"], digest((LAB / (key + ".json")).read_bytes()))
            self.assertEqual(rows[key]["gerberSha256"], digest((LAB / (key + ".layers.zip")).read_bytes()))

    def test_multiple_matches_retain_input_order_and_do_not_approve_any_edit(self):
        names = ["spaced", "combined", "near", "inline"]
        p = self.policy({"pair": INPUT, "maxStubMm": 1.78562}, {"pair": SOURCE, "maxSourceMm": 4})
        r = self.screen(names, policy=p)
        self.assertEqual(r["matched"], names[:3])
        self.assertEqual(self.screen(names[::-1], policy=p)["matched"], names[:3][::-1])
        self.assertIn("spaced、combined、near", self.screen(names, policy=p, plain=True))

    def test_path_limits_are_inclusive_and_separate(self):
        limits = {"pair": SOURCE, "maxSourceMm": 1.88214, "maxLoadMm": 16.86814, "maxLengthMm": 18.75028}
        r = self.screen(["combined"], policy=self.policy(limits))
        self.assertTrue(r["ok"])
        for k in ("maxSourceMm", "maxLoadMm", "maxLengthMm"):
            smaller = dict(limits, **{k: limits[k] - 0.000001})
            row = self.screen(["combined"], policy=self.policy(smaller), code=1)["candidates"][0]
            self.assertEqual(row["checks"][0]["failures"], [k])

    def test_mispairing_invalidates_even_a_previous_match(self):
        names = ["combined", "near"]
        ipc = [LAB / (n + ".ipc") for n in names]
        good = self.screen(names, "--ipc", *ipc)
        self.assertEqual([b["ipc"]["tracks"] for b in good["candidates"]], [33, 34])
        self.assertEqual(good["matched"], ["combined"])
        for bad in ([ipc[0]], [ipc[0], ipc[0]], ipc[::-1]):
            result = self.screen(names, "--ipc", *bad, "--out-html", self.chart, code=2)
            self.assertNotIn("matched", result)
        for bad in (names[:1], names[::-1], ["combined", "inline"]):
            self.assertEqual(self.screen(names, layers=bad, code=2)["decision"], "stop")
        self.assertFalse(self.chart.exists())

    def test_same_snapshot_twice_and_changed_board(self):
        extra = self.tmp / "another.json"
        original = (LAB / "combined.json").read_bytes()
        extra.write_bytes(original)
        names = ["combined", extra]
        self.assertIn("Duplicate", self.screen(names, code=2, layers=["combined"] * 2)["error"])
        for update in ({"ratlines": 1}, {"drc": {}}, {"components": []}):
            extra.write_bytes(json.dumps(dict(json.loads(original), **update)).encode())
            self.assertEqual(self.screen(names, code=2, layers=["combined"] * 2)["decision"], "stop")
        self.screen(["near", "near"], code=2)

    def test_reject_empty_unknown_or_ambiguous_requirements(self):
        row = {"pair": INPUT, "maxStubMm": 0}
        bad = [
            {},
            None,
            [],
            {"paths": []},
            {"paths": [row], "sort": "x"},
            {"paths": [row, row]},
            {"paths": [dict(row, pair=str(i)) for i in range(17)]},
            {"paths": [{"pair": INPUT}]},
            {"paths": [dict(row, maxLoadMm=4)]},
            {"paths": [dict(row, width={})]},
            {"paths": [dict(row, window=None)]},
            {"paths": [dict(row, pair=" ")]},
        ]
        for k in ("maxLengthMm", "maxStubMm", "maxSourceMm", "maxLoadMm"):
            for value in (-1, None, False, "0", 1e7, float("nan")):
                bad.append({"paths": [{"pair": SOURCE, k: value}]})
        for example in bad:
            with self.subTest(example=example), self.assertRaises(ValueError):
                requirements(example)
        self.screen(["combined"], policy=self.policy(row, dict(row, pair="J1.2/U2.2")), code=2)
        p = self.tmp / "bad.json"
        p.write_bytes(b'{"paths":[{"pair":"J1.2/U1.2","maxStubMm":0,"maxStubMm":2}]}')
        self.screen(["combined"], policy=p, code=2)

    def test_untrusted_labels_are_text_and_report_is_deterministic(self):
        f = self.tmp / "R&U.json"
        f.write_bytes((LAB / "combined.json").read_bytes())
        other = self.tmp / "again.html"
        for out in (self.chart, other):
            self.screen([f], "--out-html", out, layers=["combined"])
        self.assertEqual(self.chart.read_bytes(), other.read_bytes())
        blob = self.chart.read_text("utf8")
        self.assertIn(r"R\u0026U", blob)
        self.assertNotIn("innerHTML", blob)
        self.assertNotIn(str(self.tmp), blob)
        self.assertNotIn("@@PLANE@@", blob)

    def test_generated_screen_contains_all_nonoverlapping_failures(self):
        p = self.policy({"pair": SOURCE, "window": json.loads((LAB / "width.json").read_bytes())})
        r = self.screen(["neck120", "neck20", "widened", "step95"], policy=p)
        self.assertEqual(r["matched"], ["neck20", "widened", "step95"])
        self.assertEqual([b["checks"][0]["width"]["totalMm"] for b in r["candidates"]], [3.048, 0.508, 0, 0])


if __name__ == "__main__":
    unittest.main()
