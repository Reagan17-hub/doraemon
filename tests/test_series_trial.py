"""SeriesLab inspection, planning and comparison on actual saved snapshots and artwork."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import series_trial as tool
from layout_compare import Layout, canonical, decode, digest, read_pin_map
from layout_support import series_plan as plan

EX = ROOT / "examples/serieslab"
NET = EX / "SeriesLab.net"
POLICY = EX / "policy.json"
BALANCED = EX / "balanced.json"
WINDOW = EX / "width.json"
PAIR = "U1.4/R2.1/R2.2/U2.2"
LIMITS = decode(POLICY.read_bytes())
RULES = plan.policy(LIMITS)
NETS = read_pin_map(NET.read_bytes())


def snapshot(name):
    return EX / (name + ".json")


def layers(name):
    return EX / (name + ".layers.zip")


def evidence(name):
    return tool.copper.assess(
        Layout.load(snapshot(name)), layers(name).read_bytes(), RULES, NETS, method=tool.METHOD
    )


class SeriesCommands(unittest.TestCase):
    def test_one_changed_priority_does_not_relax_limits(self):
        variant = EX / "priority-only.json"
        self.assertEqual(decode(variant.read_bytes()), dict(LIMITS, priority="worstMm"))
        result = self.assess("compare", "far", "spaced", "near", "middle", policy=variant)
        self.assertEqual(result["selectedFile"], "spaced")
        self.assertEqual(result["comparison"]["ranking"], ["spaced", "near"])
        self.assertIn("maxSourceMm", result["positions"][-1]["failures"])

    def test_combined_control_and_mixed_revision_manufacturing_data(self):
        names = ["near", "combined"]
        common = ["--gerber", *map(layers, names), "--reference", "GND", "--ipc"]
        revisions = [EX / (name + ".ipc") for name in names]
        measured = self.path(names, *common, *revisions, "--max-source-mm", 4, "--window", WINDOW)
        self.assertEqual([row["ipc"]["tracks"] for row in measured["items"]], [34, 33])
        for row in measured["items"]:
            self.assertAlmostEqual(row["route"]["legs"][0]["lengthMm"], 1.88214)
            self.assertEqual(row["width"]["totalMm"], 0)
            self.assertEqual(row["registration"]["topTracks"], row["ipc"]["tracks"])
        board = evidence("combined")
        coverage = tool.copper.coverage(board, RULES)
        self.assertEqual(coverage, tool.copper.coverage(evidence("inline"), RULES))
        self.assertEqual((coverage["checkedPairs"], coverage["flaggedPairs"]), (21, 12))
        self.assertCountEqual([g["net"] for g in coverage["groups"]], ["V3V3", "V3V3", "IN", "OUT"])
        branch = self.path(names, *common, *revisions, "--max-stub-mm", 0, pair="J1.2/U1.2", code=1)
        self.assertEqual(branch["items"][1]["route"]["inlinePads"], ["R1.1"])
        self.assertEqual([row["ok"] for row in branch["items"]], [False, True])
        self.path(names, *common, *reversed(revisions), code=2)
        self.assertEqual(self.assess("compare", "inline", "combined")["selectedFile"], "combined")
        self.assess("compare", "far", "combined", code=2)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def store(self, data, name="input.json"):
        path = self.root / name
        path.write_bytes(canonical(data).encode("utf8"))
        return path

    def cli(self, action, *args, code=0, net=NET):
        stream = io.StringIO()
        with redirect_stdout(stream):
            actual = tool.main(list(map(str, (action, "--json", "--net", net, *args))))
        result = json.loads(stream.getvalue())
        self.assertEqual(actual, code, (action, args, result.get("error"), result.get("decision")))
        self.assertEqual(result["ok"], code == 0)
        if code == 2:
            self.assertEqual(result["decision"], "stop")
            self.assertTrue(result["error"])
        return result

    def path(self, names, *args, pair=PAIR, code=0):
        return self.cli("path", "--pair", pair, "--snapshot", *map(snapshot, names), *args, code=code)

    def assess(self, action, name, *candidates, policy=POLICY, code=0):
        options = ["--policy", policy, "--snapshot", snapshot(name), "--gerber", layers(name)]
        for extra in candidates:
            options.extend(["--candidate", snapshot(extra), layers(extra)])
        return self.cli(action, *options, code=code)

    def test_list_distinguishes_a_bias_tap_from_two_point_contacts(self):
        out = self.root / "电阻 清单.json"
        result = self.cli("list", "--snapshot", snapshot("far"), "--out-json", out)
        self.assertEqual(decode(out.read_bytes()), result)
        self.assertEqual(result["netSha256"], digest(NET.read_bytes()))
        r1, r2 = result["resistors"]
        self.assertEqual((r1["ref"], r1["locked"], r1["twoPoint"]), ("R1", True, False))
        self.assertEqual(r1["contacts"][0]["others"], ["J1.2", "U1.2"])
        self.assertEqual(
            (r2["ref"], r2["stock"], r2["locked"], r2["twoPoint"]), ("R2", "C23140", False, True)
        )
        self.assertEqual([c["others"] for c in r2["contacts"]], [["U1.4"], ["U2.2"]])
        self.cli("list", "--snapshot", snapshot("near"), "--out-json", out, code=2)
        self.assertEqual(decode(out.read_bytes()), result)
        self.cli("list", "--snapshot", snapshot("far"), net=EX.parent / "looplab/LoopLab.net", code=2)

    def test_same_main_path_with_direct_dogleg_and_inline_bias(self):
        names = ["far", "dogleg", "inline"]
        report = self.path(
            names,
            "--reference",
            "GND",
            "--gerber",
            *map(layers, names),
            "--max-stub-mm",
            1.78562,
            pair="J1.2/U1.2",
            code=1,
        )
        self.assertEqual(report["decision"], "review")
        direct, bent, inline = rows = report["items"]
        for row in rows:
            self.assertAlmostEqual(row["route"]["lengthMm"], 10.12952)
            self.assertEqual(row["gerberSha256"], digest(layers(row["name"]).read_bytes()))
        self.assertEqual(direct["failures"], [])
        self.assertAlmostEqual(direct["route"]["longestStubMm"], 1.78562)
        self.assertEqual(bent["failures"], ["maxStubMm"])
        self.assertAlmostEqual(bent["route"]["longestStubMm"], 2.91585585695)
        self.assertEqual(bent["route"]["branchPads"], ["R1.1"])
        self.assertEqual((inline["route"]["stubCount"], inline["route"]["inlinePads"]), (0, ["R1.1"]))
        self.assertEqual(inline["moved"], ["R1"])

    def test_source_limit_follows_the_declared_first_leg(self):
        a = self.path(["near"], "--max-source-mm", 1.88214)["items"][0]
        b = self.path(["near"], "--max-source-mm", 1.88214, pair="U2.2/R2.2/R2.1/U1.4", code=1)["items"][0]
        self.assertEqual(a["route"]["lengthMm"], b["route"]["lengthMm"])
        self.assertAlmostEqual(b["route"]["legs"][0]["lengthMm"], 16.86814)
        self.assertEqual(b["failures"], ["maxSourceMm"])

    def test_path_refuses_incomplete_or_cross_paired_evidence(self):
        for names, extra in (
            (["missing"], []),
            (["far", "far"], []),
            (["far"], ["--reference", "GND"]),
            (["far"], ["--gerber", layers("far")]),
            (["far", "near"], ["--reference", "GND", "--gerber", layers("far")]),
            (["far"], ["--reference", "GND", "--gerber", layers("missing")]),
            (["inline-before"], ["--reference", "GND", "--gerber", layers("inline")]),
            (["near"], ["--reference", "GND", "--gerber", layers("far")]),
            (["far"], ["--reference", "DRV", "--gerber", layers("far")]),
            (["far"], ["--max-stub-mm", "nan"]),
            (["far"], ["--max-source-mm", -1]),
            (["far"], ["--window", POLICY]),
        ):
            with self.subTest(names=names, options=extra):
                self.path(names, *extra, code=2)
        self.path(["far"], pair="U1.4/R2.2/R2.1/U2.2", code=2)

    def test_path_requires_a_clean_board_and_consistent_parts_and_pads(self):
        for target, field, value in (
            ("board", "pcbUuid", "other"),
            ("snapshot", "ratlines", 1),
            ("part", "footprint", "other"),
            ("part", "part", "other"),
            ("part", "supplierPart", "other"),
            ("part", "uniqueId", "other"),
            ("pad", "shape_mil", ["RECT", 95, 95, 0]),
            ("pad", "hole_mil", ["ROUND", 8]),
        ):
            with self.subTest(field=field):
                data = decode(snapshot("near").read_bytes())
                meta = data["layoutEvidence"]
                records = {
                    "board": meta,
                    "snapshot": data,
                    "part": next(c for c in data["components"] if c["designator"] == "R2"),
                    "pad": next(p for p in meta["pads"] if p["ref"] == "R2"),
                }
                records[target][field] = value
                self.path(["far"], self.store(data), code=2)

    def test_path_without_stock_id_still_uses_the_declared_part(self):
        data = decode(snapshot("near").read_bytes())
        next(c for c in data["components"] if c["designator"] == "R2").pop("supplierPart")
        file = self.store(data)
        self.path([], file)
        self.path(["far"], file, code=2)

    def test_extra_copper_at_the_driver_needs_review_and_blocks_motion(self):
        data = decode(snapshot("far").read_bytes())
        (trace,) = [t for t in data["tracks"] if t["net"] == "DRV"]
        # Retain the original attachment at U1.4 and add a 1 mm tail past it.
        data["tracks"].append(dict(trace, x1_mm=trace["x1_mm"] - 1, x2_mm=trace["x1_mm"], length_mm=1))
        data["summary"]["trackCount"] += 1
        stats = data["netTrackStats"]["DRV"]
        stats["length_mm"] += 1
        stats["track_count"] += 1
        file = self.store(data)
        (row,) = self.path([], file, code=1)["items"]
        self.assertEqual(row["failures"], ["dangling"])
        self.assertAlmostEqual(row["route"]["lengthMm"], 18.75028)
        self.assertAlmostEqual(row["route"]["branchMm"], 1)
        with self.assertRaises(ValueError):
            plan.identify(Layout.load(file), RULES)

    def test_narrow_segments_have_equal_minimum_but_different_runs(self):
        report = self.path(["neck20", "neck120"], "--window", WINDOW, code=1)
        self.assertEqual(report["windowSha256"], digest(WINDOW.read_bytes()))
        short, long = report["items"]
        for row, length in ((short, 0.508), (long, 3.048)):
            width = row["width"]
            self.assertEqual(width["minWidthMm"], 0.2032)
            self.assertEqual((width["longestRunMm"], width["totalMm"]), (length, length))
            self.assertAlmostEqual(width["percent"], length * 100 / 18.75028)
            self.assertEqual(width["runs"][0]["net"], "DRV")
        self.assertTrue(short["ok"])
        self.assertEqual(long["failures"], ["maxRunMm", "maxTotalMm"])
        self.assess("plan", "neck20", code=2)

    def test_check_and_plan_distinguish_current_failure_from_valid_alternatives(self):
        check = self.assess("check", "far", code=1)
        self.assertEqual(check["decision"], "review")
        self.assertCountEqual(check["baseline"]["failures"], ["maxSourceMm", "maxSourceGapMm"])
        self.assertEqual(self.assess("check", "near")["decision"], "clear")
        result = self.assess("plan", "far")
        self.assertEqual(result["baseline"], check["baseline"])
        self.assertEqual([r["name"] for r in result["shortlist"]], ["res-01", "res-02"])
        rows = {r["name"]: r for r in result["positions"]}
        self.assertIn("minFootprintGapMm", rows["res-04"]["failures"])
        self.assertIn("maxTotalMm", rows["res-05"]["failures"])
        self.assertIn("minClearanceMm", rows["res-06"]["failures"])
        self.assertEqual(self.assess("plan", "near")["shortlist"], [])

    def test_recomputed_rankings_and_rejections(self):
        choices = ("near", "spaced", "middle", "hook")
        original = self.assess("compare", "far", *choices)
        balanced = self.assess("compare", "far", *choices, policy=BALANCED)
        self.assertEqual(original["selectedFile"], "near")
        self.assertEqual(original["comparison"]["ranking"], ["near", "spaced"])
        self.assertEqual(balanced["selectedFile"], "middle")
        for row in [original["baseline"], *original["positions"][:-1]]:
            self.assertEqual(row["totalMm"], 18.75028)
        hook = original["positions"][-1]
        self.assertEqual(hook["sourceGapMm"], original["baseline"]["sourceGapMm"])
        self.assertGreater(hook["sourceMm"], original["baseline"]["sourceMm"])
        self.assertEqual(self.assess("compare", "far", "hook", policy=BALANCED)["decision"], "unchanged")
        no_match = self.assess("compare", "far", "middle", "hook", code=1)
        self.assertEqual((no_match["decision"], no_match["selectedFile"]), ("reject", None))

    def test_compare_protects_unapproved_moves_and_neighbours(self):
        allowed = self.store(dict(LIMITS, offsetsMil=[[-520, 0]]))
        self.assess("compare", "far", "spaced", policy=allowed)
        self.assess("compare", "far", "near", policy=allowed, code=2)
        for name in ("dogleg", "inline", "far"):
            with self.subTest(candidate=name):
                self.assess("compare", "far", name, code=2)

    def test_artwork_limits_block_an_otherwise_valid_selection(self):
        strict = self.store(dict(LIMITS, minTextGapMm=0.5))
        result = self.assess("compare", "far", "near", policy=strict, code=1)
        self.assertIn("minTextGapMm", result["positions"][0]["failures"])
        self.assertIsNone(result["selectedFile"])
        wrong_marks = self.store(dict(LIMITS, printProfile=dict(LIMITS["printProfile"], expectedMarks=59)))
        self.assess("check", "near", policy=wrong_marks, code=2)


class SeriesPlacement(unittest.TestCase):
    def test_planned_positions_match_native_readbacks(self):
        base = evidence("far")
        screen = plan.audit(base.layout, base.plane, RULES)
        edits = {e["name"]: e for e in screen["shortlist"]}
        for key, name in (("res-01", "near"), ("res-02", "spaced"), ("res-03", "middle")):
            with self.subTest(name=name):
                changed = evidence(name)
                plan.check_translation(base, changed, RULES, NETS, edits.get(key))
                actual = plan.audit(changed.layout, changed.plane, RULES, explore=False)["baseline"]
                expected = next(row for row in screen["positions"] if row["name"] == key)
                self.assertEqual(dict(actual, name=key), expected)
        with self.assertRaises(ValueError):
            plan.check_translation(base, evidence("spaced"), RULES, NETS, edits["res-01"])

    def test_invalid_policies_and_ambiguous_authority(self):
        for change in (
            {"priority": "total"},
            {"sourceNet": "LINK"},
            {"reference": "DRV"},
            {"source": "U1.4"},
            {"maxSourceMm": True},
            {"offsetsMil": [[0, 0]]},
            {"offsetsMil": [[5, 2], [5, 2]]},
            {"offsetsMil": [[-1.23, 0]]},
            {"chamferMil": 1.25},
            {"allowMove": ["U2"]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                plan.policy(dict(LIMITS, **change))
        for change in ({"resistorPart": "C25804"}, {"sourceNet": "IN"}, {"load": "R2.2/U1.2"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                plan.identify(Layout.load(snapshot("far")), plan.policy(dict(LIMITS, **change)))

    def test_driver_and_load_locked_only_resistor_mobile(self):
        for ref, change in (
            ("U1", {"primitiveLock": False}),
            ("U2", {"primitiveLock": False}),
            ("R2", {"primitiveLock": True}),
            ("R2", {"rotation": 45}),
        ):
            with self.subTest(ref=ref, change=change), self.assertRaises(ValueError):
                view = Layout.load(snapshot("far"))
                view.parts[ref].update(change)
                plan.identify(view, RULES)


if __name__ == "__main__":
    unittest.main()
