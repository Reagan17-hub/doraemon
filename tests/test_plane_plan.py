"""Public four-board examples exercise scan, preview, refusal and routing."""

import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import plane_trial as pt
import skill_router
from layout_support import plane_binding as pb
from layout_support import plane_plan as pp
from test_plane_gerber import EX, read_pair


def fixture(name):
    layout, archive = read_pair(name)
    plane, _ = pb.load_plane(layout, archive, "GND")
    return layout, plane


class ReferenceChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = pp.policy(json.loads((EX / "policy.json").read_bytes()))
        cls.view, cls.plane = fixture("notch")
        cls.plan = pp.audit(cls.view, cls.plane, cls.rules)

    def test_policy_requires_limits_and_finite_values(self):
        for opts in (
            None,
            {},
            {"reference": "GND"},
            dict(self.rules, pair=""),
            dict(self.rules, marginMm=-1),
            dict(self.rules, terminalMm=True),
            dict(self.rules, maxLengthMm=0),
            dict(self.rules, minTraceGapMm=None),
            dict(self.rules, terminalMm=math.nan),
            dict(self.rules, maxLengthMm=math.inf),
            dict(self.rules, skipDRC=True),
        ):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                pp.policy(opts)
        self.assertNotIn(
            "maxLengthMm", pp.policy({k: v for k, v in self.rules.items() if k != "maxLengthMm"})
        )

    def test_example_legend_preserves_assembly_cues_and_units(self):
        spec = json.loads((EX / "legend-plan.json").read_bytes())
        self.assertEqual(spec["unit"], "mm")
        self.assertEqual(spec["excludedObject"], "ComponentSilkscreen")
        self.assertNotIn(spec["excludedObject"], spec["retainedObjects"])
        self.assertTrue({"ComponentProperty", "Text", "Line"} <= set(spec["retainedObjects"]))
        self.assertEqual(len(spec["segments"]), spec["nativeRecordsAdded"]["POLY"])
        cues = {}
        for item in spec["segments"]:
            self.assertGreater(item["width"], 0)
            self.assertNotEqual(item["start"], item["end"])
            for p in (item["start"], item["end"]):
                self.assertTrue(all(0 < x < limit for x, limit in zip(p, spec["boardMm"])))
            cues.setdefault(item["mark"], []).append(item)
        self.assertTrue({p["ref"] for p in self.view.pads.values()} <= cues.keys())
        for mark, expected, other in (
            ("U1.1", "U1.1", "U1.8"),
            ("C4 +", "C4.1", "C4.2"),
            ("C4 -", "C4.2", "C4.1"),
        ):

            def closest(key):
                pad = self.view.pads[key]
                return min(math.dist((pad["x_mm"], pad["y_mm"]), part["start"]) for part in cues[mark])

            self.assertLess(closest(expected), closest(other))

    def test_axis_and_edge_are_different(self):
        row = self.plan["baseline"]
        self.assertEqual(
            (row["lengthMm"], row["rawGapMm"], row["gapMm"], row["riskMm"]),
            (12.57412789, 3.03773286, 1.9812, 2.6384),
        )
        self.assertEqual(row["gaps"][0]["points"], [[8.3312, 2.5399924], [6.35, 2.5399924]])
        self.assertEqual(row["gaps"][1]["terminal"], "J1.3")
        self.assertEqual(row["widthsMm"], [0.254, 0.254])
        self.assertFalse(row["eligible"])
        self.assertEqual(row["blocked"], ["gap"])

    def test_hard_filters_before_ranking(self):
        positions = self.plan["positions"]
        self.assertEqual(len(positions), 17)
        self.assertTrue(positions[-1]["original"])
        self.assertEqual(positions[0]["blocked"], ["spacing"])
        self.assertEqual(positions[0]["otherNet"], "DRV")
        self.assertLess(positions[0]["traceGapMm"], 0)
        self.assertEqual(positions[6]["blocked"], ["edge"])
        self.assertEqual(positions[6]["riskMm"], 0.44969997)
        self.assertEqual([i for i, p in enumerate(positions) if p["eligible"]], [1, 2, 3, 4, 5])
        self.assertEqual([k["name"] for k in self.plan["shortlist"]], ["bend-03", "bend-04"])
        for item in self.plan["shortlist"]:
            self.assertEqual([len(item[k]) for k in ("remove", "add")], [2, 3])
        for r in positions:
            self.assertAlmostEqual(r["lengthMm"], self.plan["baseline"]["lengthMm"], delta=pp.LENGTH_EPS)

    def test_reverse_endpoints_move_the_terminal_classification(self):
        rev = pp.audit(self.view, self.plane, dict(self.rules, pair="J1.3/R3.2"))
        self.assertEqual(rev["baseline"]["gaps"][0]["terminal"], "J1.3")
        self.assertEqual(rev["baseline"]["gapMm"], 1.9812)
        self.assertTrue(rev["positions"][0]["original"])
        self.assertEqual(rev["positions"][13]["points"][::-1], self.plan["positions"][3]["points"])

    def test_already_good_does_not_manufacture_a_new_trial(self):
        replay = pp.audit(*fixture("bridge"), self.rules)
        self.assertTrue(replay["baseline"]["eligible"])
        self.assertGreater(replay["baseline"]["rawGapMm"], 1.0)
        self.assertEqual(replay["shortlist"], [])
        self.assertEqual(replay["positions"], [])
        self.assertTrue(pp.audit(*fixture("edge"), self.rules)["baseline"]["blocked"] == ["edge"])

    def test_no_implicit_terminal_waiver(self):
        self.assertFalse(pp.audit(*fixture("bridge"), dict(self.rules, terminalMm=0))["baseline"]["clear"])
        with self.assertRaisesRegex(ValueError, "quarter"):
            pp.audit(self.view, self.plane, dict(self.rules, terminalMm=4))

    def test_no_shortening_or_relaxation_of_user_limits(self):
        limited = pp.audit(self.view, self.plane, dict(self.rules, maxLengthMm=12.574))
        self.assertIn("length", limited["baseline"]["blocked"])
        self.assertEqual(limited["positions"], [])
        self.assertIn("cannot shorten", limited["stop"])
        spaced = pp.audit(self.view, self.plane, dict(self.rules, minTraceGapMm=0.812))
        self.assertTrue(all("spacing" in row["blocked"] for row in spaced["positions"]))
        self.assertEqual(spaced["shortlist"], [])
        self.assertTrue(spaced["stop"])

    def test_no_edit_on_shared_power_branch_or_detour(self):
        for pair, why in [("J1.1/C3.1", "branches"), ("U1.3/R3.1", "shortest")]:
            res = pp.audit(self.view, self.plane, dict(self.rules, pair=pair, maxLengthMm=100))
            self.assertIn(why, res["stop"])
            self.assertEqual(res["shortlist"], [])

    def test_never_move_locked_copper(self):
        locked = deepcopy(self.view)
        next(t for t in locked.data["tracks"] if t["net"] == "FOUT")["primitiveLock"] = True
        res = pp.audit(locked, self.plane, self.rules)
        self.assertEqual(res["shortlist"], [])
        self.assertIn("Locked", res["stop"])

    def test_never_cross_two_nets_or_quote_a_reference_path(self):
        for pair in ["U1.3/J1.3", "U1.3/R3.1/R3.2/J1.3", "J1.2/C3.2", "R3.2/R3.2"]:
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                pp.audit(self.view, self.plane, dict(self.rules, pair=pair))

    def test_five_pair_warnings_share_one_branch(self):
        s = pp.scan(self.view, self.plane, "GND", 0.1, 1.5)
        self.assertEqual((s["totalPairs"], s["checkedPairs"], s["flaggedPairs"]), (27, 27, 6))
        self.assertEqual([g["net"] for g in s["groups"]], ["FOUT", "V3V3"])
        shared = s["groups"][1]
        self.assertEqual(
            (len(shared["pairs"]), shared["state"], shared["lengthMm"]), (5, "edge", 1.67763031)
        )
        self.assertEqual(shared["gaps"], [])
        scoped = pp.scan(self.view, self.plane, "GND", 0.1, 1.5, "FOUT")
        self.assertEqual(scoped["totalPairs"], 1)
        self.assertEqual(scoped["groups"], s["groups"][:1])

    def test_assess_mixed_widths_per_segment_but_never_redraw(self):
        v, p = fixture("mixed")
        s = pp.scan(v, p, "GND", 0.1, 1.5)
        self.assertEqual((s["checkedPairs"], s["unresolvedPairs"], s["flaggedPairs"]), (22, 5, 4))
        self.assertTrue(all("R1.1" in r["pair"] and "gapMm" not in r for r in s["unresolved"]))
        trial = pp.audit(v, p, dict(self.rules, pair="J1.1/U1.4", maxLengthMm=100))
        self.assertEqual(set(trial["baseline"]["widthsMm"]), {0.4064, 0.254})
        self.assertIsNone(trial["widthMm"])
        self.assertIn("Multiple widths", trial["stop"])
        self.assertEqual(trial["shortlist"], [])

    def test_scan_rejects_unknown_signals_and_invalid_windows(self):
        for args in [(0.1, 1, "GND"), (0.1, 1, "CLK-fake"), (-1, 0), (0.1, math.inf)]:
            with self.assertRaises(ValueError):
                pp.scan(self.view, self.plane, "GND", *args)

    def test_no_flags_can_still_cost_more_trace_length(self):
        before = pp.scan(*fixture("bridge"), "GND", 0.1, 1.5)
        after = pp.scan(*fixture("detour"), "GND", 0.1, 1.5)
        self.assertEqual((after["totalPairs"], after["checkedPairs"], after["flaggedPairs"]), (27, 27, 0))
        original = {row["pair"]: row["lengthMm"] for row in before["rows"]}
        diff = {v["pair"]: round(v["lengthMm"] - original[v["pair"]], 7) for v in after["rows"]}
        impacted = {k: v for k, v in diff.items() if v}
        self.assertEqual(set(impacted), set(before["groups"][0]["pairs"]))
        self.assertEqual(len(impacted), 5)
        for d in impacted.values():
            self.assertAlmostEqual(d, 1.33225125, places=6)

    def test_offline_board_report_includes_unknown_pairs_without_active_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            target = path / "筛查.html"
            machine = path / "scan.json"
            with redirect_stdout(io.StringIO()):
                status = pt.main(
                    [
                        "scan",
                        "--snapshot",
                        str(EX / "mixed.json"),
                        "--gerber",
                        str(EX / "mixed.layers.zip"),
                        "--net",
                        str(EX.parent / "PulseLab.net"),
                        "--reference",
                        "GND",
                        "--margin-mm",
                        ".1",
                        "--terminal-mm",
                        "1.5",
                        "--out-json",
                        str(machine),
                        "--out-html",
                        str(target),
                    ]
                )
            self.assertEqual(status, 0)
            report = target.read_text(encoding="utf8")
            self.assertNotIn("@@PLANE@@", report)
            value = json.loads(report.split('id="plane">')[1].split("</script>")[0])
            self.assertEqual(value["result"], json.loads(machine.read_bytes()))
            self.assertEqual(value["result"]["unresolvedPairs"], 5)
            value["result"]["signal"] = "</script><b>&"
            rendered = pt.render_scan(self.view, self.plane, value["result"]).decode()
            self.assertNotIn(value["result"]["signal"], rendered)
            self.assertIn("default-src 'none'", rendered)

    def test_geometric_identity_of_folded_paths(self):
        for a, b in [((0, 0), (13, -9)), ((1, -3), (-5, 15)), ((-2, 6), (-10, -11))]:
            cases = list(pp.options(a, b))
            self.assertEqual(len(cases), len(set(p for _, p in cases)))
            self.assertGreater(len(cases), 1)
            lengths = set()
            for _, pts in cases:
                self.assertEqual((pts[0], pts[-1]), (a, b))
                lengths.add(round(sum(map(math.dist, pts, pts[1:])), 8))
            self.assertEqual(len(lengths), 1)
        self.assertFalse(list(pp.options((1, 1), (2, 2))))
        self.assertFalse(list(pp.options((1, 1), (1, 7))))

    def test_nearest_copper_spacing(self):
        line = [(0, 0), (2, 0)]
        self.assertEqual(pp.nearest(line, [0.2], []), (math.inf, None))
        self.assertEqual(pp.nearest(line, [0.2], [((1, -1), (1, 1), 0.4, "D")])[1], "D")
        self.assertAlmostEqual(pp.nearest(line, [0.2], [((1, -1), (1, 1), 0.4, "D")])[0], -0.3)
        self.assertEqual(
            pp.nearest(line, [0.2], [((0, 1), (1, 1), 0.2, n) for n in ("Z", "A")]), (0.8, "A")
        )

    def test_report_data_is_inert(self):
        bad = "</script><img src=bad>&"
        result = pt.render(self.view, self.plane, dict(self.rules, reference=bad), self.plan, None).decode()
        self.assertNotIn(bad, result)
        self.assertIn(r"\u003c/script\u003e\u003cimg src=bad\u003e\u0026", result)
        self.assertNotIn("@@PLANE@@", result)
        self.assertNotIn("<script src=", result)
        self.assertEqual(result.count('type="application/json"'), 1)

    def test_expected_exit_status_and_no_overwrites(self):
        def cli(action, name, *more, gerber=None):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = pt.main(
                    [
                        action,
                        "--snapshot",
                        str(EX / (name + ".json")),
                        "--gerber",
                        str(EX / ((gerber or name) + ".layers.zip")),
                        "--policy",
                        str(EX / "policy.json"),
                        "--net",
                        str(EX.parent / "PulseLab.net"),
                        "--json",
                        *more,
                    ]
                )
            return rc, json.loads(buf.getvalue())["decision"]

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "地铜 筛查.html"
            self.assertEqual(cli("plan", "notch", "--out-html", str(out)), (0, "plan"))
            original = out.read_bytes()
            self.assertEqual(cli("check", "bridge", "--out-html", str(out)), (2, "stop"))
            self.assertEqual(out.read_bytes(), original)
        self.assertEqual(cli("check", "notch"), (1, "review"))
        self.assertEqual(cli("check", "bridge"), (0, "clear"))
        self.assertEqual(cli("check", "edge"), (1, "review"))
        self.assertEqual(cli("check", "notch", gerber="bridge"), (2, "stop"))

    def test_signal_routes_do_not_steal_length_or_loop_questions(self):
        for phrase in (
            "信号线下方有没有地",
            "走线跨缝",
            "等长移线",
            "参考面缺口",
            "plane-trial",
            "ground plane overlap",
            "interrupted return path",
            "检测地铜缺口并帮我在副本试修",
        ):
            self.assertEqual(skill_router.find_tools(phrase)[0]["subcommand"], "plane-trial")
        for phrase, command in [
            ("AI画板布线对比", "layout-compare"),
            ("回流路径估算", "ret-path"),
            ("这对焊盘走线多长", "trace-trial"),
            ("Gerber DFM", "gerber"),
        ]:
            self.assertEqual(skill_router.find_tools(phrase)[0]["subcommand"], command)
