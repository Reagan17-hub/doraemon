"""Mechanical changes must be reproducible from the source without promoting hand edits or old evidence."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from test_draft_coverage import run_cli

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import draft_inventory as inventory
from draft_support import fit, manual_files
from netlist_audit import parse_protel2

CONCEPT = """做十块 60mm × 35mm 的双层板，STM32F103，USB-C仅供电，左边居中。
四角各留直径3.2mm安装孔，孔心离板边4mm，禁布直径 7mm。
SHT40，SSD1306 地址 0x3c。不要蜂鸣器和按键。"""


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


class BoardFit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        cls.original = cls.base / "离线 原稿"
        text = cls.base / "原文.txt"
        text.write_text(CONCEPT, encoding="utf-8-sig")
        cls.result = run_cli("pipeline", "--concept-file", text, "--rev", "Rev A", "--out-dir", cls.original,
                             "--require-coverage", "--require-net", "I2C1_SDA:3")
        cls.report = run_cli("fit", "--draft", cls.original, "--export", cls.base / "base.json",
                             "--out-html", cls.base / "outside.html")
        cls.current = inventory.read_record(cls.base / "base.json")

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=self.base))
        self.src = self.root / "工程"
        shutil.copytree(self.original, self.src)
        self.target = deepcopy(self.current)
        self.target["newRevision"] = "Rev B"
        self.path = self.root / "fit.json"
        self.out = self.root / "trial"
        self.plan = inventory.read_record(self.src / fit.PLAN)
        self.spec = inventory.read_record(self.src / fit.SPEC)

    def trial(self, *options, name="trial", expected=0):
        before = manual_files.inputs(self.src)
        result = run_cli("trial-draft", "--draft", self.src, "--fit", save(self.path, self.target), "--out-dir",
                         self.root / name, *options, expected=expected)
        self.assertEqual(before, manual_files.inputs(self.src))
        if expected == 1:
            self.assertEqual(result["decision"], "discard")
            self.assertEqual({p.name for p in (self.root / name).iterdir()}, {"trial.json", "changes.html"})
        return result

    def revise_port(self):
        self.target["board"].update(width_mm=64, height_mm=38)
        self.target["ports"][0].update(edge="right", offset_mm=19)
        self.target["mounting_holes"] = [
            dict(x_mm=x, y_mm=y, diameter_mm=2.7, keepout_mm=3.2)
            for y in (4.5, 33.5) for x in (4.5, 59.5)
        ]

    def test_evidence_and_geometry(self):
        self.assertEqual(self.result["boards"], 10)
        self.assertTrue(self.result["coveragePassed"])
        self.assertEqual(self.report["current"], self.current)
        self.assertEqual(self.spec["project"]["concept_summary"], CONCEPT)
        self.assertEqual(self.report["dxf"], self.result["mechanicalDxf"])
        self.assertEqual(self.report["dxf"]["drills"], 4)
        self.assertEqual(self.report["dxf"]["keepouts"], 4)
        self.assertEqual(self.report["dxf"]["ports"], ["J1"])
        self.assertEqual(self.current["ports"], [dict(designator="J1", edge="left", offset_mm=17.5)])
        self.assertEqual(self.current["board"], dict(width_mm=60, height_mm=35))
        self.assertEqual((self.src / "mechanical_fit.html").read_bytes(), (self.base / "outside.html").read_bytes())
        nets = parse_protel2(self.src / "pre_eda.net")
        self.assertNotIn("SW1", nets["components"])
        self.assertFalse(any(ref.startswith("SW") for ref in nets["components"]))
        self.assertNotIn("C692461", (self.src / "pre_eda_bom.csv").read_text(encoding="utf8"))
        self.assertFalse(any(part["designator"].startswith("SW") for part in self.plan["placements"]))
        self.assertEqual(set(nets["nets"]["NRST"]), {"R3-2", "C10-1", "U1-7"})
        self.assertEqual(set(nets["nets"]["BOOT0"]), {"R4-1", "U1-44"})
        self.assertIn("mechanical_fit.html", inventory.recorded(self.src)[1])
        selected = next(p for p in self.plan["placements"] if p["designator"] == "J1")
        self.assertEqual((selected["x_mm"], selected["y_mm"], selected["rotation"]), (4.3, 17.5, 270))

    def test_read_only_preview_and_source_guards(self):
        self.revise_port()
        source = inventory.trial_files(self.src)
        diff = run_cli("fit", "--draft", self.src, "--target", save(self.path, self.target), expected=1)
        self.assertFalse(diff["targetMatches"])
        self.assertEqual(diff["proposal"]["movedPorts"][0]["after"]["rotation"], 90)
        self.assertIn(dict(port="J1", peer="F1", net="VBUS", beforeMm=8, distanceMm=47.42),
                      diff["proposal"]["portSpans"])
        self.assertEqual(diff["proposal"]["conflicts"], [])
        run_cli("fit", "--draft", self.src, "--out-html", self.src / "extra.html", expected=2)
        run_cli("fit", "--draft", self.src, "--export", self.path, expected=2)
        self.assertEqual(inventory.trial_files(self.src), source)
        self.trial(expected=1)
        self.target["source"]["revision"] = "Rev Z"
        self.trial("--move-port", "J1", expected=1, name="other")
        self.assertEqual(inventory.trial_files(self.src), source)

    def test_apply_then_replay_and_handoff(self):
        self.revise_port()
        result = self.trial("--move-port", "J1")
        self.assertEqual(result["decision"], "keep")
        self.assertFalse(result["manualReview"])
        self.assertEqual(result["pendingManualFiles"], 0)
        self.assertEqual(result["placement"]["moves"], [])
        self.assertEqual(result["fit"]["verifiedDxf"]["drills"], 4)
        revised = self.out / "candidate"
        now = inventory.read_record(revised / fit.PLAN)
        before = {p["designator"]: p for p in self.plan["placements"]}
        after = {p["designator"]: p for p in now["placements"]}
        self.assertEqual({k for k in after if before[k] != after[k]}, {"J1"})
        self.assertEqual(fit.position(after["J1"]), dict(x_mm=59.7, y_mm=19, rotation=90, layer="Top"))
        self.assertEqual(now["mounting_holes"], self.target["mounting_holes"])
        self.assertTrue(after["J1"]["lock"])
        portal = (revised / "hardware_portal.html").read_text(encoding="utf8")
        brief = "本版板框 64 × 38 mm · 安装孔 4 个 · J1 右边 Y=19 mm"
        self.assertIn(brief, portal)
        self.assertLess(portal.index(brief), portal.index('<details class="original">'))
        self.assertIn(CONCEPT, portal.split('<details class="original">', 1)[1].split("</details>", 1)[0])
        notes = (revised / "HW_RELEASE_NOTES.md").read_text(encoding="utf8")
        self.assertIn(brief, notes)
        self.assertIn("最初需求，机械尺寸以本版为准", notes)
        self.assertIn("1 moved part (including J1)", (revised / "PIPELINE_SUMMARY.md").read_text(encoding="utf8"))
        changes = (self.out / "changes.html").read_text(encoding="utf8")
        self.assertEqual(changes.count("板框 60 × 35 mm → 64 × 38 mm"), 1)
        self.assertIn('<li>H4 · ', changes.split('id="mechanical-changes"', 1)[1].split("</section>", 1)[0])
        self.assertIn("VBUS · J1 至 F1 中心距 8.00 → 47.42 mm", changes)
        self.assertIn("VBUS · J1 至 F1 中心距 47.42 mm", (revised / "REQUIREMENTS_REVIEW.md").read_text(encoding="utf8"))
        self.assertIn("VBUS · J1 to F1 · 47.42 mm", (revised / "design_review_checklist.html").read_text(encoding="utf8"))
        for key in inventory.recorded(self.src)[1]:
            if inventory.is_sheet(key) or key in inventory.EXPORTS:
                self.assertEqual((revised / key).read_bytes(), (self.src / key).read_bytes())
        self.assertEqual(inventory.policy(revised)["requireNet"], ["I2C1_SDA:3"])
        self.assertEqual(inventory.policy(revised)["boards"], 10)
        self.assertTrue(run_cli("fit", "--draft", revised, "--target", self.path)["targetMatches"])
        self.assertTrue(run_cli("draft-check", "--trial", self.out, "--original", self.src)["recheck"]["originalCompared"])
        self.assertFalse(run_cli("draft-check", "--trial", self.out, "--recheck")["recheck"]["originalCompared"])
        package = self.root / "send"
        run_cli("handoff", "--draft", revised, "--expected-revision", "Rev B", "--out-dir", package)
        run_cli("handoff", "--verify", package / "handoff.json", "--expected-revision", "Rev B",
                "--out-dir", self.root / "receive")
        incoming = self.root / "receive" / "candidate"
        self.assertTrue(run_cli("fit", "--draft", incoming, "--target", self.path)["targetMatches"])
        self.assertEqual((incoming / fit.PLAN).read_bytes(), (revised / fit.PLAN).read_bytes())
        raw = (self.out / "fit.json").read_bytes()
        (self.out / "fit.json").write_bytes(raw + b" ")
        self.assertFalse(run_cli("draft-check", "--trial", self.out, expected=1)["ok"])
        (self.out / "fit.json").write_bytes(raw)
        report = inventory.read_record(self.out / "trial.json")
        save(self.out / "trial.json", dict(report, externalInputs={}))
        self.assertFalse(run_cli("draft-check", "--trial", self.out, expected=1)["ok"])
        report["fit"]["movedPorts"][0]["after"]["x_mm"] = 55
        save(self.out / "trial.json", report)
        self.assertFalse(run_cli("draft-check", "--trial", self.out, "--recheck", expected=1)["ok"])

    def test_relocation_is_explicit_and_real_edits_are_preserved(self):
        cap = next(p for p in self.plan["placements"] if p["designator"] == "C9")
        self.target["mounting_holes"].append(dict(x_mm=cap["x_mm"], y_mm=round(cap["y_mm"] - 2, 2),
                                                  diameter_mm=2.2, keepout_mm=1.8))
        (self.src / "bench_test_log.csv").write_bytes((self.src / "bench_test_log.csv").read_bytes() + b"test,reading\r\n")
        (self.src / "firmware/custom.c").write_bytes(b"/* keep */")
        (self.src / "firmware/board_pins.h").write_bytes(b"#define MY_EDIT 1234\n")
        fail = self.trial(name="no-move", expected=1)
        self.assertEqual(fail["fit"]["conflicts"], [["mounting-hole", "C9"]])
        self.assertEqual(fail["fit"]["holeConflicts"], [{"designator": "C9", "hole": "H5"}])
        self.assertIn("--only", fail["reason"])
        self.trial("--only", "R1", name="wrong", expected=1)
        lock = save(self.root / "lock.json", {"locked_components": [dict(cap, layer=1)]})
        blocked = self.trial("--only", "C9", "--lock", lock, name="locked", expected=1)
        self.assertIn("C9", blocked["fit"]["protected"])
        result = self.trial("--only", "C9")
        self.assertEqual(result["decision"], "keep")
        self.assertEqual([m["des"] for m in result["placement"]["moves"]], ["C9"])
        self.assertEqual(result["pendingManualFiles"], 3)
        self.assertFalse(result["handoffPassed"])
        for path in ("bench_test_log.csv", "firmware/board_pins.h", "firmware/custom.c"):
            self.assertEqual((self.out / "preserved" / path).read_bytes(), (self.src / path).read_bytes())
        self.assertFalse((self.out / "candidate/firmware/custom.c").exists())
        self.assertTrue(run_cli("draft-check", "--trial", self.out, "--original", self.src)["recheck"]["originalCompared"])

    def test_invalid_inputs_never_leave_a_candidate(self):
        for i, change in enumerate((
                {"newRevision": "Rev C"}, {"format": "wrong"}, {"board": {"width_mm": True, "height_mm": 35}},
                {"ports": []}, {"mounting_holes": [{"x_mm": 20, "y_mm": 5}]},
                {"board": {"width_mm": 61.005, "height_mm": 35}, "newRevision": "Rev B"},
                {"mounting_holes": [dict(self.current["mounting_holes"][0], x_mm=0)]},
                {"pins": {"U1": "unrequested"}}, {"source": {"revision": "Rev A"}},
                {"board": {"width_mm": 61, "height_mm": 35}, "newRevision": "rev a"},
        )):
            with self.subTest(change=change):
                self.target = dict(self.current, **change)
                self.trial(name=f"bad{i}", expected=1)
        self.target = deepcopy(self.current)
        same = self.trial()
        self.assertEqual(same["decision"], "unchanged")
        self.assertFalse((self.out / "candidate").exists())

    def test_missing_mounting_details_need_complete_consistent_evidence(self):
        self.src = self.root / "incomplete"
        result = run_cli("pipeline", "--concept", CONCEPT.replace("孔心离板边4mm，", ""), "--rev", "Rev A",
                         "--out-dir", self.src)
        self.assertEqual(result["unverifiedFunctions"], ["安装孔"])
        self.target = run_cli("fit", "--draft", self.src, expected=1)["current"]
        self.target["newRevision"] = "Rev B"
        holes = deepcopy(self.current["mounting_holes"])
        self.target["mounting_holes"] = holes[:1]
        self.trial(name="missing", expected=1)
        for key, value in (("diameter_mm", 2.7), ("keepout_mm", 3.2), ("x_mm", 48)):
            self.target["mounting_holes"] = [dict(holes[0], **{key: value}), *holes[1:]]
            self.trial(name=key, expected=1)
        self.target["mounting_holes"] = list(reversed(holes))
        kept = self.trial()
        self.assertTrue(kept["recheck"]["coveragePassed"])
        self.assertNotIn("pending_mounting", inventory.read_record(self.out / "candidate" / fit.SPEC)["project"])
        self.assertTrue(run_cli("draft-check", "--trial", self.out, "--original", self.src)["ok"])

    def test_keep_locked_design_and_reject_layout_drift(self):
        self.revise_port()
        lock = save(self.root / "lock.json", {"board_outline": self.plan["board"]})
        self.trial("--move-port", "J1", "--lock", lock, expected=1, name="board")
        port = next(p for p in self.plan["placements"] if p["designator"] == "J1")
        save(lock, {"locked_components": [dict(port, layer=1)]})
        self.trial("--move-port", "J1", "--lock", lock, expected=1, name="lock")
        self.plan["placements"][0]["x_mm"] += .1
        save(self.src / fit.PLAN, self.plan)
        self.target["source"]["placementSha256"] = inventory.sha(self.src / fit.PLAN)
        self.trial("--move-port", "J1", expected=1)

    def test_manifest_and_workbench_tamper(self):
        (self.src / "mechanical_fit.html").write_bytes(b"old")
        result = run_cli("fit", "--draft", self.src, expected=1)
        self.assertIn("mechanical_fit.html", str(result["issues"]))
        text = (self.src / "board_mech.dxf").read_text(encoding="utf8")
        (self.src / "board_mech.dxf").write_text(text.replace("MOUNTING_HOLES", "HOLE_KEEPOUT", 1), encoding="utf8")
        result = run_cli("fit", "--draft", self.src, expected=1)
        self.assertIsNone(result["dxf"])
        self.assertIn("MOUNTING_HOLES", str(result["issues"]))


if __name__ == "__main__":
    unittest.main()
