"""Controlled Pro readbacks, including the same capacitor position with different copper."""

import copy
import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts")]
import bypass_trial as tool
from layout_compare import Layout, canonical, decode, read_pin_map
from layout_support import bypass_geometry as geo
from layout_support import bypass_legend as legend
from layout_support import bypass_plan as plan
from layout_support import plane_binding as binding
from layout_support import plane_gerber as gb
from layout_support import reopen
from layout_support.shorten import line, track_key
from skill_router import find_tools

EX = ROOT / "examples/looplab"
NET = EX / "LoopLab.net"
RAW = NET.read_bytes()
NETS = read_pin_map(RAW)
POLICY = decode((EX / "policy.json").read_bytes())
RULES = plan.policy(POLICY)


def load(name):
    return Layout.load(EX / (name + ".json")), (EX / (name + ".layers.zip")).read_bytes()


def proof(name, rules=RULES):
    return tool.copper.assess(*load(name), rules, NETS, method=tool.METHOD)


def audit(name, rules=RULES, explore=False):
    ev = proof(name, rules)
    return plan.audit(ev.layout, ev.plane, rules, explore)


def mutate(name, member, operation):
    src = gb.files((EX / (name + ".layers.zip")).read_bytes(), legend=True)
    if operation:
        src[member] = operation(src[member])
    else:
        del src[member]
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w") as z:
        for k, v in src.items():
            z.writestr(k, v)
    return target.getvalue()


class ProEvidence(unittest.TestCase):
    def test_supply_pin_inventory_requires_independent_schematic(self):
        view, _ = load("far")
        info = tool.inventory(view, RAW, "V3V3", "GND")
        self.assertEqual(info["icPinPairs"], 1)
        self.assertFalse(info["ambiguous"])
        self.assertEqual(info["devices"][0]["power"], ["U1.5"])
        self.assertEqual(info["capacitors"][0]["ground"], ["C1.2"])
        with self.assertRaisesRegex(ValueError, "schematic"):
            tool.inventory(view, RAW.replace(b"U1-3", b"U1-1"), "V3V3", "GND")
        with self.assertRaisesRegex(ValueError, "distinct"):
            tool.inventory(view, RAW, "GND", "GND")

    def test_reopen_proves_original_choice_and_runner_up(self):
        start = proof("far")
        options = plan.audit(start.layout, start.plane, RULES)
        self.assertEqual(options["screened"], 43)
        self.assertEqual([e["name"] for e in options["shortlist"]], ["cap-03", "cap-01"])
        self.assertEqual(options["baseline"]["totalMm"], 12.19633229)
        self.assertFalse(options["baseline"]["eligible"])
        for key, n in (("near", 1), ("right", 2), ("left", 3)):
            end = proof(key)
            plan.check_translation(start, end, RULES, NETS)
            actual = plan.audit(end.layout, end.plane, RULES, False)["baseline"]
            predicted = options["positions"][n]
            self.assertEqual(canonical(dict(name=predicted["name"], **actual)), canonical(predicted))
            self.assertTrue(actual["eligible"])
            self.assertEqual(end.registration["groundAnchors"], 1)
            self.assertEqual(end.registration["drillCount"], 7)
            self.assertEqual(sum(t["riskMm"] for t in actual["legs"]), 0)
        self.assertEqual(options["positions"][3]["totalMm"], 6.71354254)
        self.assertIn("minClearanceMm", options["positions"][4]["failures"])
        self.assertIn("minFootprintGapMm", options["positions"][4]["failures"])
        self.assertLess(options["positions"][4]["totalMm"], options["positions"][3]["totalMm"])

    def test_identical_edge_gap_different_lead(self):
        a, b = (audit(k)["baseline"] for k in ("near", "hook"))
        self.assertEqual(a["lands"], b["lands"])
        self.assertEqual(a["powerGapMm"], 1.34804)
        self.assertEqual(a["returnMm"], b["returnMm"])
        self.assertEqual((a["powerMm"], b["powerMm"]), (2.09804, 8.3339086))
        self.assertEqual(b["failures"], ["maxPowerMm", "maxTotalMm"])
        self.assertTrue(a["eligible"])

    def test_distinct_goals_and_hard_limits(self):
        a = audit("far", dict(RULES, priority="powerMm"), True)
        self.assertEqual([r["name"] for r in a["shortlist"]], ["cap-02", "cap-03"])
        b = audit("far", dict(RULES, priority="powerMm", maxReturnMm=5.1), True)
        self.assertEqual(b["shortlist"][0]["name"], "cap-03")
        self.assertIn("maxReturnMm", b["positions"][2]["failures"])
        self.assertFalse(audit("far", dict(RULES, maxTotalMm=4), True)["shortlist"])
        self.assertFalse(audit("near", dict(RULES, maxPowerGapMm=1.34803999))["baseline"]["eligible"])

    def test_no_translation_is_a_distinct_trial(self):
        rules = dict(RULES, offsetsMil=[])
        a = audit("hook", rules, True)
        (edit,) = a["shortlist"]
        self.assertEqual(edit["originMil"], edit["targetMil"])
        self.assertEqual(edit["offsetMil"], [0, 0])
        self.assertEqual(a["positions"][0]["totalMm"], 7.11633229)
        self.assertFalse(audit("left", rules, True)["shortlist"])

    def test_ambiguous_or_unbounded_inputs(self):
        for values in [
            dict(offsetsMil=[[0, 0]]),
            dict(offsetsMil=[[1, 2], [1.0, 2]]),
            dict(offsetsMil=[[0.01, 5]]),
            dict(offsetsMil=[[True, 1]]),
            dict(offsetsMil=[[i, 1] for i in range(13)]),
            dict(terminalMm=3),
            dict(priority="length"),
            dict(marginMm=-1),
            dict(maxReturnMm=None),
            dict(chamferMil=float("inf")),
            dict(minTextGapMm=False),
            dict(allowMove=["U1"]),
        ]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                plan.policy({**POLICY, **values})
        for values in [
            dict(power="U1.5/C1.2"),
            {"return": "C1.2/J2.1"},
            dict(capacitorPart="C7836"),
            dict(rail="IN"),
            dict(power="C1.1/U1.5"),
            dict(power="U1.5/C1.1/J2.3"),
        ]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                audit("far", plan.policy({**POLICY, **values}))

    def test_locked_matched_or_via_path_stops(self):
        for key in ("C1", "U1", "group", "shape", "locked", "width", "missing", "via", "bend"):
            with self.subTest(case=key):
                ev = proof("far")
                view = ev.layout
                lead = [t for t in view.data["tracks"] if not t["primitiveLock"]]
                if key in view.parts:
                    view.parts[key]["primitiveLock"] = key == "C1"
                elif key == "group":
                    view.rules["lengthGroups"].append({})
                elif key == "shape":
                    view.pads["C1.1"]["rotation"] = 45
                elif key == "locked":
                    lead[0]["primitiveLock"] = True
                elif key == "width":
                    lead[-1]["width_mm"] += 0.01
                elif key == "missing":
                    view.data["tracks"].remove(lead[-1])
                elif key == "via":
                    view.data["vias"][0].update(x_mm=15.139, y_mm=12.0)
                else:
                    view.data["tracks"].append(
                        line(1, "GND", 0.3048, geo.xy(lead[-1], "1"), geo.grid((14, 8)))
                    )
                with self.assertRaises(ValueError):
                    plan.audit(view, ev.plane, RULES)

    def test_off_center_contact_and_unapproved_move(self):
        ev = proof("far")
        # No centreline crossing, but this new copper touches the side of the moving pad.
        ev.layout.data["tracks"].append(line(1, "GND", 0.2, geo.grid((14, 15.6)), geo.grid((14.7, 15.6))))
        with self.assertRaisesRegex(ValueError, "shared copper"):
            plan.audit(ev.layout, ev.plane, RULES)
        with self.assertRaisesRegex(ValueError, "unapproved"):
            plan.check_translation(proof("far"), proof("near"), dict(RULES, offsetsMil=[]), NETS)

    def test_neighbours_and_flash_registration(self):
        before = proof("far")
        for k in ("flash", "via", "trace", "other", "ground"):
            after = proof("left")
            if k == "flash":
                p, shape = after.plane.top_lands["C1.1"]
                after.plane.top_lands["C1.1"] = ((p[0] + 0.00001, p[1]), shape)
            elif k == "via":
                after.layout.data["vias"][0]["drill_mil"] -= 0.001
            elif k == "trace":
                after.layout.data["tracks"][0]["width_mm"] += 0.001
            elif k == "other":
                after.layout.parts["J2"]["x_mm"] += 0.1
            else:
                after.registration["referenceSha256"] = "different"
            with self.subTest(case=k), self.assertRaises(ValueError):
                plan.check_translation(before, after, RULES, NETS)

    def test_editor_readback_rounding_is_specific_to_surface_pads(self):
        ev = proof("far")
        pad = ev.layout.pads["C1.2"]
        land = ev.plane.top_lands["C1.2"]
        self.assertEqual(land, ((15.13942, 15.748), ("R", 0.8, 0.9)))
        self.assertTrue(binding.smd_readback(pad, land))
        for row in (
            pad,
            dict(pad, layer=12),
            dict(pad, hole_mil=["ROUND", 1]),
            dict(pad, shape_mil=["RECT", 30.0, 35.4, 0]),
        ):
            with self.assertRaisesRegex(ValueError, "Unregistered"):
                binding.register([row], [land], "pad", surface=row is not pad)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            binding.register([pad, pad], [land, (geo.point(pad), land[1])], "pad", surface=True)

    def test_cannot_pair_another_export(self):
        with self.assertRaisesRegex(ValueError, "Mixed"):
            binding.load_plane(load("near")[0], load("hook")[1], "GND")


class TopLegend(unittest.TestCase):
    def test_published_text_overlap_and_fixed_copy(self):
        before = legend.inspect((EX / "early.layers.zip").read_bytes(), 0.2)
        after = legend.inspect(load("far")[1], 0.2)
        self.assertFalse(before["clear"])
        self.assertEqual(before["textToGraphics"]["lowerBoundMm"], 0)
        self.assertTrue(after["clear"])
        self.assertEqual(after["maskOpenings"], 15)
        self.assertEqual(after["textToMask"]["lowerBoundMm"], 0.76688)
        self.assertLess(after["textToGraphics"]["lowerBoundMm"], 0.54765)

    def test_unknown_artwork_or_incomplete_mask_stops(self):
        for k, fn in [
            (gb.SILK, None),
            (gb.MASK, None),
            (gb.MASK, lambda s: s.replace("%AMRoundRect", "%AMUnknown")),
            (gb.MASK, lambda s: s.replace("1513942", "1513941", 1)),
            (gb.SILK, lambda s: s.replace("G75*", "G75*\n%LPC*%", 1)),
            (gb.SILK, lambda s: s.replace("G37*", "", 1)),
            (gb.SILK, lambda s: s.replace("G04 Text Start", "G04 Extra Start", 1)),
        ]:
            with self.subTest(layer=k), self.assertRaises(ValueError):
                legend.inspect(mutate("far", k, fn), 0.2)


class SaveVerification(unittest.TestCase):
    def test_all_five_save_experiments_match_the_supplied_files(self):
        records = json.loads((EX / "junction-results.json").read_bytes())
        self.assertEqual([r["ok"] for r in records], [False, False, True, True, True])
        for row in records:
            with self.subTest(case=row.pop("case")):
                self.assertEqual(set(row.pop("sourceSha256")), {"before", "after"})
                views = [Layout.load(EX / row[stage]["file"]) for stage in ("before", "after")]
                self.assertEqual(reopen.reopen(*views, NETS), row)

    def test_two_lost_trunks_and_staged_control(self):
        before = Layout.load(EX / "junction-before.json")
        after = Layout.load(EX / "junction-after.json")
        summary = reopen.reopen(before, after, NETS)
        self.assertFalse(summary["ok"])
        self.assertEqual(summary["removedPrimitives"], 4)
        self.assertEqual([r["net"] for r in summary["missing"]], ["IN", "V3V3"])
        self.assertEqual(summary["missingMm"], 32.98952)
        self.assertEqual(summary["after"]["ratlines"], 4)
        summary = reopen.reopen(Layout.load(EX / "staged-before.json"), load("far")[0], NETS)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["decision"], "unchanged")

    def test_split_reversal_duplicates_and_subsegments(self):
        from collections import Counter

        def delta(before, after):
            def rows(samples):
                return Counter(track_key(line(1, "A", 0.1, geo.grid(x), geo.grid(y))) for x, y in samples)

            return reopen.spans(rows(before), rows(after))

        for a, b, c, d in (
            ((0, 0), (1, 0), (3, 0), (4, 0)),
            ((5, 0), (5, 1), (5, 3), (5, 4)),
            ((1, 0), (2, -1), (4, -3), (5, -4)),
        ):
            self.assertEqual(delta([(d, a)], [(a, b), (c, b), (c, d)]), ([], []))
            missing, added = delta([(d, a)], [(a, b), (c, d)])
            self.assertFalse(added)
            self.assertEqual(missing[0]["startMm"], list(b))
            self.assertEqual(missing[0]["endMm"], list(c))
            missing, added = delta([(a, d)], [(a, d)] * 3)
            self.assertFalse(missing)
            self.assertEqual(added[0]["count"], 2)

    def test_width_locked_vias_and_mismatched_schematic(self):
        before = load("far")[0]
        after = copy.deepcopy(before)
        after.data["tracks"][1]["width_mm"] += 0.01
        after.data["vias"][0]["primitiveLock"] = False
        result = reopen.reopen(before, after, NETS)
        self.assertFalse(result["ok"])
        self.assertIn("Vias changed", result["failures"])
        self.assertFalse(result["segmentationOnly"])
        self.assertEqual(result["missingMm"], result["addedMm"])
        self.assertFalse(reopen.reopen(before, copy.deepcopy(before), {"GND": ["J1-1"]})["ok"])
        after.evidence["pcbUuid"] = "other"
        with self.assertRaisesRegex(ValueError, "same PCB"):
            reopen.reopen(before, after, NETS)


class Routing(unittest.TestCase):
    def test_bypass_queries_are_specific(self):
        for text in (
            "旁路电容缩线",
            "去耦电容位置与回流",
            "给 C1 挪位置，缩短去耦走线",
            "LoopLab",
            "Gerber 丝印压到封装",
            "比较两版去耦布局的回流长度",
            "bypass capacitor placement",
            "decoupling return path",
        ):
            self.assertEqual(find_tools(text, 1)[0]["subcommand"], "bypass-trial", text)
        for text in ("保存重开后多了飞线", "为什么 PCB 保存后丢线", "trace loss on reopen"):
            self.assertEqual(find_tools(text, 1)[0]["subcommand"], "layout-compare", text)
        for text in ("旁路电容的容值怎么选", "电源纹波计算", "地铜缺口", "回流焊工艺", "差分对走线"):
            self.assertFalse(any(v["subcommand"] == "bypass-trial" for v in find_tools(text, 1)), text)
