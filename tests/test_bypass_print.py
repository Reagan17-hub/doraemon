"""Real vector lettering and analytic limits for the horizontal ink review."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import bypass_trial as tool
from layout_support import bypass_print as ink
from layout_support.bypass_plan import policy
from skill_router import find_tools
from test_bypass_geometry import EX, POLICY, load, proof


def read(key):
    return json.loads((EX / (key + ".json")).read_bytes())


class PrintTests(unittest.TestCase):
    def test_route_ink_but_not_trace_width_or_font_design(self):
        for phrase in ("丝印字高不够", "Gerber 文字太小", "silkscreen stroke width", "顶层文字笔画"):
            self.assertEqual(find_tools(phrase, 1)[0]["subcommand"], "bypass-trial")
        for phrase in ("丝印层颜色", "走线宽度", "字体笔画"):
            self.assertNotEqual(
                find_tools(phrase, 1)[0].get("subcommand") if find_tools(phrase, 1) else "", "bypass-trial"
            )

    def test_count_every_connected_mark_at_actual_export_size(self):
        for name, kind, n, passed, height, stroke in [
            ("far", "small", 56, False, 0.5842, 0.1524),
            ("large", "large", 54, True, 1.07696, 0.1778),
            ("large-left", "large", 54, True, 1.07696, 0.1778),
        ]:
            with self.subTest(example=name):
                result = ink.lettering(load(name)[1], read("print-" + kind))
                self.assertEqual(result["minHeightMm"], height)
                self.assertEqual(result["minStrokeMm"], stroke)
                self.assertEqual(result["measuredMarks"], n)
                self.assertEqual(result["flaggedMarks"], 0 if passed else n)
                self.assertTrue(result["countMatches"])
                self.assertEqual(result["clear"], passed)

    def test_crossings_touching_round_caps_and_separate_points(self):
        segments = [
            ((0, 0), (2, 2), 0.1),
            ((0, 2), (2, 0), 0.1),
            ((2.1, 2), (2.1, 2), 0.1),
            ((2.2, 2), (2.2, 2), 0.1),
            ((2.30001, 2), (2.30001, 2), 0.1),
            ((0, 1.5), (0, 1.5), 0.1),
        ]
        self.assertEqual(
            sorted(sorted(items) for box, items in ink.clusters(segments)), [[0, 1, 2, 3], [4], [5]]
        )
        with self.assertRaises(ValueError):
            ink.clusters(segments * 1500)

    def test_letter_count_is_independent_of_height_and_stroke(self):
        for override in [dict(expectedMarks=53), dict(minStrokeMm=0.18), dict(minHeightMm=3)]:
            profile = dict(read("print-large"), **override)
            result = ink.lettering(load("large")[1], profile)
            self.assertFalse(result["clear"])
            self.assertEqual(result["countMatches"], "expectedMarks" not in override)
            self.assertEqual(result["flaggedMarks"], 0 if "expectedMarks" in override else 54)
        for override in [
            dict(expectedMarks=True),
            dict(expectedMarks=0),
            dict(minStrokeMm=None),
            dict(minHeightMm=True),
            dict(extra=1),
            dict(minStrokeMm=float("nan")),
        ]:
            with self.assertRaises(ValueError):
                policy(dict(POLICY, printProfile=dict(read("print-large"), **override)))

    def test_move_cannot_claim_it_enlarged_fixed_text(self):
        with self.assertRaisesRegex(ValueError, "height"):
            proof("far", policy(dict(POLICY, printProfile=read("print-small"))))
        for k in ["large", "large-left"]:
            verified = proof(k, policy(read("large-type")))
            self.assertTrue(verified.accepted())
            self.assertEqual(verified.registration["legend"]["lettering"]["measuredMarks"], 54)

    def test_report_matches_json_and_does_not_rewrite_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "丝印.html"
            args = SimpleNamespace(
                action="legend",
                gerber=EX / "far.layers.zip",
                min_text_gap_mm=0.2,
                print_profile=EX / "print-small.json",
                out_html=dest,
                out_json=None,
            )
            marked = tool.run(args)
            self.assertFalse(marked["ok"])
            self.assertTrue(marked["legend"]["clear"])
            self.assertNotIn("segments", marked["lettering"]["marks"][0])
            contents = dest.read_text("utf8")
            data = json.loads(
                contents.split('id="evidence" type="application/json">')[1].split("</script>")[0]
            )
            self.assertEqual(len(data["lettering"]["marks"]), 56)
            self.assertEqual(sum(len(m["segments"]) for m in data["lettering"]["marks"]), 444)
            with self.assertRaises((ValueError, FileExistsError)):
                tool.run(args)
            self.assertEqual(contents, dest.read_text("utf8"))
            args.out_html = None
            self.assertEqual(marked, tool.run(args))
