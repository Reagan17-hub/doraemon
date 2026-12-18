"""Black-box recovery, independent receipt verification and interrupted publication."""
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import draft_inventory as inventory
import draft_trial
from draft_support import schematic_recovery
from concept_to_spec import compile_spec
from draft_coverage import audit, read_json
from pcb_place_planner import mechanical_issues, plan_placement
from project_audit import draft_status
from skill_router import find_tools

IDEA = "做5块 60x40 mm 双层 USB-C 仅供电的 STM32F103C8T6 温湿度计，指定 SHT40，外接 I²C SSD1306 OLED 地址0x3D"
PLAN = "pcb_placement_plan.json"


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def files(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def cli(*args, expected=0):
    proc = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "eda_skill.py"), *args, "--json"],
                          capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != expected or proc.stderr:
        raise AssertionError(f"exit {proc.returncode}: {proc.stdout[:1200]} {proc.stderr[-1200:]}")
    return json.loads(proc.stdout)


def collide(root):
    plan = read_json(root / PLAN)
    by_ref = {p["designator"]: p for p in plan["placements"]}
    for key in ("x_mm", "y_mm"):
        by_ref["R1"][key] = by_ref["R2"][key]
    write(root / PLAN, plan)


class DraftRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.master = cls.root / "原草案 with spaces"
        cls.base = cli("pipeline", "--concept", IDEA, "--out-dir", cls.master, "--boards", "7", "--portable",
                       "--require-coverage", "--require-net", "GND:8", "3V3:5")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.src = shutil.copytree(self.master, self.work / "原稿")

    def run_trial(self, *args, decision="discard", target="attempt"):
        source = files(self.src)
        dest = self.work / target
        result = cli("trial-draft", "--draft", self.src, "--out-dir", dest, *args, expected=int(decision == "discard"))
        self.assertEqual(files(self.src), source)
        self.assertEqual(result, read_json(dest / "trial.json"))
        self.assertEqual(result["decision"], decision, result.get("reason"))
        self.assertEqual(result["ok"], decision != "discard")
        if decision != "keep":
            self.assertEqual(set(files(dest)), {"trial.json", "changes.html"})
            self.assertNotIn('href="candidate/', (dest / "changes.html").read_text(encoding="utf8"))
        if decision == "discard":
            self.assertFalse(result["handoffPassed"])
            self.assertNotIn("manifestSha256", result)
        return result

    def test_current_draft_and_inventory_drift(self):
        summary = (self.master / "PIPELINE_SUMMARY.md").read_text(encoding="utf8")
        self.assertIn(f"$draft = './{self.master.name}'", summary)
        self.assertNotIn(str(self.root), summary)
        digest = self.base["manifestSha256"]
        result = cli("draft-check", "--draft", self.src, "--require-manifest", "--expected-sha256", digest.upper())
        self.assertEqual(result["recordedCount"], len(files(self.src)) - 2)  # log and manifest
        self.assertEqual(result["policy"]["requireNet"], ["3V3:5", "GND:8"])
        (self.src / "bench_test_log.csv").write_bytes(b"real reading")
        (self.src / "firmware/notes.py").write_bytes(b"user")
        self.assertTrue(cli("draft-check", "--draft", self.src)["ok"])
        (self.src / "hardware_portal.html").write_text("old", encoding="utf-8")
        (self.src / "pre_eda.cir").unlink()
        write(self.src / "design_lock.json", {})
        result = cli("draft-check", "--draft", self.src, expected=1)
        self.assertEqual(result["missing"], ["pre_eda.cir"])
        self.assertEqual(result["changed"], ["hardware_portal.html"])
        self.assertEqual(result["added"], ["design_lock.json"])
        self.assertEqual(draft_status(self.src)["state"], "unverified")
        self.assertFalse(audit(self.src)["ok"])

    def test_policy_cannot_be_weakened_by_editing_the_manifest(self):
        path = self.src / inventory.MANIFEST
        data = read_json(path)
        data["policy"]["requireNet"] = []
        write(path, data)
        self.assertIn("policy", str(cli("draft-check", "--draft", self.src, expected=1)))
        self.run_trial("--no-move")
        path.unlink()
        self.assertIn(inventory.MANIFEST, cli("draft-check", "--draft", self.src, expected=1)["missing"])
        self.assertFalse(audit(self.src)["ok"])
        self.assertEqual(draft_status(self.src)["state"], "unverified")
        restored = self.run_trial("--no-move", target="upgrade", decision="keep")
        self.assertTrue(restored["inventoryUpgraded"])
        self.assertEqual(restored["policy"]["requireNet"], ["3V3:5", "GND:8"])
        self.assertEqual(restored["recheck"]["boards"], 7)

    def test_invalid_manifests_and_external_fingerprint(self):
        path = self.src / inventory.MANIFEST
        self.run_trial("--expected-sha256", "0" * 64, target="wrong")
        self.assertFalse(cli("draft-check", "--draft", self.src, "--expected-sha256", "0" * 64, expected=1)["ok"])
        data = read_json(path)
        data["files"]["../private.txt"] = "0" * 64
        write(path, data)
        self.assertIn("../private.txt", str(cli("draft-check", "--draft", self.src, expected=1)))
        path.write_text('{"files": {}, "files": {}}', encoding="utf-8")
        self.assertIn("Duplicate", self.run_trial()["reason"])

    def test_multiple_faults_exact_position_and_portable_receipt(self):
        collide(self.src)
        (self.src / "pre_eda.net").unlink()
        (self.src / "pre_eda_bom.csv").write_bytes(b"unrelated")
        (self.src / "harness_pinout.svg").unlink()
        custom = {"firmware/board_pins.h": b"// local pin change",
                  "firmware/custom/handwritten.cpp": b"// USER_RECORD",
                  "bench_test_log.csv": b"measurement\r\n27.6\r\n"}
        for key, data in custom.items():
            path = self.src / key
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
        (self.src / "private.txt").write_text("SECRET", encoding="utf8")
        result = self.run_trial("--only", "R1", "--require-net", "GND:3", "--expected-sha256",
                                self.base["manifestSha256"], decision="keep")
        trial = self.work / "attempt"
        copy = trial / "candidate"
        self.assertEqual(result["policy"]["requireNet"], ["3V3:5", "GND:8"])
        self.assertEqual([m["des"] for m in result["placement"]["moves"]], ["R1"])
        self.assertEqual(result["placement"]["restoredFromPreview"], inventory.sha(self.master / "pcb_plan_preview.svg"))
        self.assertEqual(result["verified"]["remainingConflicts"], [])
        self.assertTrue(result["recheck"]["connectivityPassed"] and result["recheck"]["coveragePassed"])
        self.assertFalse(result["handoffPassed"])
        for name in (PLAN, "pre_eda.net", "pre_eda_bom.csv", "harness_pinout.svg"):
            self.assertEqual((copy / name).read_bytes(), (self.master / name).read_bytes())
        self.assertEqual(set(result["manualReview"]), set(custom))
        for key, data in custom.items():
            self.assertEqual((trial / "preserved" / key).read_bytes(), data)
            self.assertFalse((copy / key).is_file() and (copy / key).read_bytes() == data)
        self.assertFalse(list(trial.rglob("private.txt")))
        self.assertIn("pre_eda.net", str(result["before"]["artifactIssues"]))
        self.assertNotIn(self.work.name, json.dumps(result))
        self.assertNotIn("USER_RECORD", (trial / "changes.html").read_text(encoding="utf8"))
        self.assertNotIn(str(self.work), (copy / "PIPELINE_SUMMARY.md").read_text(encoding="utf8"))
        moved = shutil.copytree(trial, self.work / "收件")
        receipt = cli("draft-check", "--trial", moved, "--expected-sha256", result["manifestSha256"])
        self.assertEqual(receipt["preservedFiles"], len(custom))
        self.assertEqual(receipt["recordedCount"], len(files(moved)))
        pin = receipt["trialSha256"]
        (moved / "preserved/bench_test_log.csv").write_bytes(b"edited")
        (moved / "placement.html").unlink()
        (moved / "candidate/hardware_portal.html").write_bytes(b"stale")
        (moved / "candidate/extra.py").write_text("# unreviewed", encoding="utf8")
        bad = cli("draft-check", "--trial", moved, "--expected-trial-sha256", pin, expected=1)
        self.assertEqual(bad["missing"], ["placement.html"])
        self.assertEqual(bad["added"], ["candidate/extra.py"])
        self.assertEqual(bad["changed"], ["candidate/hardware_portal.html", "preserved/bench_test_log.csv"])
        (moved / "trial.json").write_bytes(b"{}")
        self.assertIn("SHA-256", str(cli("draft-check", "--trial", moved, "--expected-trial-sha256", pin, expected=1)))
        self.src = copy
        again = self.run_trial("--no-move", target="repeat", decision="unchanged")
        self.assertEqual(again["manifestSha256"], result["manifestSha256"])

    def test_only_locked_radius_and_forbidden_moves(self):
        collide(self.src)
        path = self.work / "lock.json"
        parts = read_json(self.src / PLAN)["placements"]
        write(path, {"locked_components": [next(p for p in parts if p["designator"] == "R1")]})
        options = [("--no-move",), ("--only", "R3"), ("--only", "R1", "--max-move-mm", "0.5"),
                   ("--only", "R1", "--lock", path), ("--only", "unknown")]
        for i, args in enumerate(options):
            with self.subTest(args=args):
                result = self.run_trial(*args, target=f"blocked-{i}")
                self.assertFalse(result.get("placement", {}).get("moves"))
        result = self.run_trial("--only", "R1", "--max-move-mm", "2.5", decision="keep")
        self.assertNotIn("restoredFromPreview", result["placement"])
        self.assertLessEqual(result["placement"]["moves"][0]["dist_mm"], 2.5)
        self.assertNotEqual((self.work / "attempt/candidate" / PLAN).read_bytes(), (self.master / PLAN).read_bytes())

    def test_changed_preview_cannot_supply_coordinates(self):
        collide(self.src)
        (self.src / "pcb_plan_preview.svg").write_bytes(b"<svg>stale</svg>")
        result = self.run_trial("--only", "R1", decision="keep")
        self.assertNotIn("restoredFromPreview", result["placement"])
        self.assertEqual([m["des"] for m in result["placement"]["moves"]], ["R1"])
        self.assertEqual(result["verified"]["remainingConflicts"], [])

    def test_net_count_and_handoff_gate(self):
        result = self.run_trial("--require-net", "GND:250")
        actual = result["recheck"]["netChecks"]["GND"]["pinCount"]
        self.assertGreater(actual, 0)
        self.assertLess(actual, 250)
        page = (self.work / "attempt/changes.html").read_text(encoding="utf8")
        self.assertIn(str(actual) + " 个引脚", page)
        self.assertIn("250", page)
        result = self.run_trial("--require-handoff", target="strict")
        self.assertTrue(result["recheck"]["connectivityPassed"])
        self.assertTrue(result["recheck"]["reviewItems"])
        self.assertFalse(cli("draft-check", "--trial", self.work / "strict", expected=1)["ok"])

    def test_missing_original_sheet_and_unverifiable_exports(self):
        (self.src / inventory.MANIFEST).unlink()
        (self.src / inventory.REVIEW).unlink()
        (self.src / "pre_eda_bom.csv").unlink()
        self.assertIn("--use-sheets", self.run_trial("--no-move")["reason"])
        result = self.run_trial("--use-sheets", "--no-move", target="verified", decision="keep")
        self.assertEqual(result["restoredExports"][0]["basis"], "sheets")
        self.assertTrue(result["inventoryUpgraded"])
        (self.src / "sch_plans/P1_plan.json").unlink()
        shutil.copyfile(self.master / inventory.REVIEW, self.src / inventory.REVIEW)
        result = self.run_trial("--use-sheets", target="missing")
        self.assertIn("P1_plan.json", result["reason"])

    def test_legacy_scope_and_stale_spice_preview(self):
        (self.src / inventory.MANIFEST).unlink()
        review = read_json(self.src / inventory.REVIEW)
        review.pop("draftPolicy")
        write(self.src / inventory.REVIEW, review)
        self.assertFalse(cli("draft-check", "--draft", self.src)["fullInventory"])
        self.assertFalse(cli("draft-check", "--draft", self.src, "--require-manifest", expected=1)["ok"])
        (self.src / "pre_eda.cir").write_bytes(b"* stale")
        (self.src / "sch_plans/P1_preview.svg").unlink()
        before = audit(self.src)
        self.assertFalse(before["ok"])
        for name in ("pre_eda.cir", "P1_preview.svg"):
            self.assertIn(name, str(before["artifactIssues"]))
        result = self.run_trial("--no-move", decision="keep")
        self.assertTrue(result["inventoryUpgraded"])
        self.assertIn("pre_eda.cir", result["correctedFiles"])
        self.assertIn("sch_plans/P1_preview.svg", result["correctedFiles"])

    def damage_sensor(self):
        sheet = self.src / "sch_plans/P2_plan.json"
        plan = read_json(sheet)
        pins = next(stub["pins"] for stub in plan["sideStubs"] if stub["comp"] == "U3")
        pins.remove({"pin": "1", "net": "I2C1_SDA"})
        write(sheet, plan)
        geometry = self.work / "geom.json"
        mapping = self.work / "net.json"
        write(geometry, {"parts": [{"lcsc": "C2909890", "pins": [
            {"pinNumber": str(i), "pinName": name, "side": "right"}
            for i, name in enumerate(("SDA", "SCL", "VDD", "GND"), 1)]}]})
        write(mapping, {"I2C1_SDA": ["U3-1"]})
        return ("--connections", mapping, "--parts-geom", geometry, "--only", "R1")

    def test_repair_missing_function_together_with_layout(self):
        args = self.damage_sensor()
        collide(self.src)
        self.assertIn("--use-sheets", self.run_trial(*args, target="blocked")["reason"])
        lock = self.work / "lock.json"
        write(lock, {"locked_nets": ["I2C1_SDA"]})
        blocked = self.run_trial("--use-sheets", "--lock", lock, *args, target="locked")
        self.assertIn("I2C1_SDA", blocked["reason"])
        write(lock, {"locked_nets": ["GND"]})
        result = self.run_trial("--use-sheets", "--lock", lock, *args, decision="keep")
        self.assertEqual(result["verified"]["lockedNets"], ["GND"])
        self.assertEqual(result["schematic"]["restoredFunctions"], ["Temperature & Humidity Sensor"])
        self.assertEqual([c["endpoint"] for c in result["schematic"]["changes"]], ["U3-1"])
        self.assertEqual([m["des"] for m in result["placement"]["moves"]], ["R1"])
        self.assertTrue(result["recheck"]["coveragePassed"])
        self.src = self.work / "attempt/candidate"
        self.assertEqual((self.src / "pre_eda.net").read_bytes(), (self.master / "pre_eda.net").read_bytes())
        (self.src / "design_lock.json").unlink()
        self.assertIn("design_lock.json", self.run_trial("--use-sheets", target="lost-lock")["reason"])
        bad = cli("pipeline", "--from-draft", self.src, "--out-dir", self.work / "rebuild", expected=1)
        self.assertIn("design_lock.json", bad["error"])
        shutil.copyfile(lock, self.src / "design_lock.json")
        write(self.src / "parts_geom.json", {})
        self.assertIn("parts_geom.json", self.run_trial("--use-sheets", target="edited")["reason"])

    def diagnose(self, *args, expected=1):
        prior = files(self.src)
        report = cli("draft-check", "--draft", self.src, "--diagnose", *args, expected=expected)
        self.assertEqual(files(self.src), prior)
        return report

    def test_locate_and_recover_exact_pin_without_editing_another_source(self):
        self.assertEqual(self.diagnose(expected=0)["recovery"]["status"], "intact")
        self.damage_sensor()
        mismatch = self.diagnose("--expected-sha256", "0" * 64)
        self.assertNotIn("recovery", mismatch)
        pins = audit(self.src)["pinIssues"]
        self.assertEqual([(p["sheet"], p["endpoint"], p["actual"], p["expected"]) for p in pins],
                         [("P2_plan.json", "U3-1", None, "I2C1_SDA")])
        (self.src / "pre_eda.net").unlink()
        (self.src / "pre_eda_bom.csv").unlink()
        plan = self.diagnose("--expected-sha256", self.base["manifestSha256"])["recovery"]
        self.assertEqual(plan["restorePins"], ["U3-1"])
        self.assertEqual(plan["method"], "exact")
        self.assertIn("U3-1", self.run_trial("--restore-pins", "U3-2", target="wrong")["reason"])
        self.run_trial("--restore-pins", "U3-1", "U3-2", target="extra")
        self.run_trial("--restore-pins", "U3-1", "U3-1", target="repeat")
        result = self.run_trial("--restore-pins", "U3-1", decision="keep")
        self.assertTrue(result["policy"]["noMove"])
        self.assertTrue(result["verified"]["originalNetlistMatched"])
        self.assertEqual(result["verified"]["exactSheets"], 1)
        self.assertEqual(result["recovery"], plan)
        trial = self.work / "attempt"
        candidate = trial / "candidate"
        for key in ("sch_plans/P2_plan.json", "sch_plans/P1_plan.json", "pre_eda.net", "pre_eda_bom.csv", PLAN):
            self.assertEqual((candidate / key).read_bytes(), (self.master / key).read_bytes(), key)
        self.assertFalse(audit(candidate)["pinIssues"])
        self.assertTrue(cli("draft-check", "--trial", trial)["ok"])
        self.assertNotIn(str(self.work), (trial / "changes.html").read_text(encoding="utf8"))
        receipt = read_json(trial / "trial.json")
        receipt["supportFiles"].pop("candidate/bench_test_log.csv")
        write(trial / "trial.json", receipt)
        (candidate / "bench_test_log.csv").unlink()
        self.assertFalse(cli("draft-check", "--trial", trial, expected=1)["ok"])

    def test_missing_page_and_network_can_be_reconstructed_only_as_recorded(self):
        sheet = "sch_plans/P2_plan.json"
        (self.src / sheet).unlink()
        (self.src / "pre_eda.net").write_bytes(b"stale")
        plan = self.diagnose()["recovery"]
        self.assertEqual(plan["restorePages"], ["P2_plan.json"])
        self.assertEqual(plan["restorePins"], [])
        self.assertEqual({row["kind"] for row in plan["pins"]}, {"page"})
        self.run_trial("--restore-pages", "P1_plan.json", target="other")
        self.run_trial("--restore-pins", "U3-1", target="pin")
        collision = self.run_trial("--restore-pages", "../P2_plan.json", target="path")
        self.assertIn("--restore-pages", collision["reason"])
        result = self.run_trial("--restore-pages", "P2_plan.json", decision="keep")
        self.assertGreater(result["verified"]["restoredEndpoints"], 1)
        self.assertEqual(result["verified"]["restoredPages"], 1)
        for key in (sheet, "pre_eda.net"):
            self.assertEqual((self.work / "attempt/candidate" / key).read_bytes(), (self.master / key).read_bytes())

    def test_restore_multiple_pin_groups_and_original_placement_together(self):
        self.damage_sensor()
        sheet = self.src / "sch_plans/P2_plan.json"
        data = read_json(sheet)
        data["sideStubs"] = [s for s in data["sideStubs"] if s["comp"] != "U3"]
        next(b for b in data["buses"] if b["net"] == "3V3")["taps"].remove("U3.3")
        write(sheet, data)
        collide(self.src)
        plan = self.diagnose()["recovery"]
        self.assertEqual(plan["restorePins"], ["U3-1", "U3-2", "U3-3"])
        options = ("--restore-pins", "U3-2", "U3-3", "U3-1")
        self.assertIn("--no-move", self.run_trial(*options, target="blocked")["reason"])
        result = self.run_trial(*options, "--only", "R1", decision="keep")
        self.assertEqual([m["des"] for m in result["placement"]["moves"]], ["R1"])
        self.assertEqual(result["verified"]["restoredPins"], 3)
        self.assertEqual((self.work / "attempt/candidate/sch_plans/P2_plan.json").read_bytes(),
                         (self.master / "sch_plans/P2_plan.json").read_bytes())
        trial = self.work / "attempt"
        receipt = read_json(trial / "trial.json")
        receipt["supportFiles"].pop("placement.html")
        write(trial / "trial.json", receipt)
        (trial / "placement.html").unlink()
        self.assertFalse(cli("draft-check", "--trial", trial, expected=1)["ok"])

    def test_modified_sheet_preserves_user_edits_only_with_geometry_and_explicit_scope(self):
        geom = self.damage_sensor()[3]
        sheet = self.src / "sch_plans/P2_plan.json"
        data = read_json(sheet)
        data["notes"] = ["保留本次独立的修订"]
        write(sheet, data)
        plan = self.diagnose()["recovery"]
        self.assertEqual((plan["status"], plan["method"]), ("review", "geometry"))
        opts = ("--restore-pins", "U3-1")
        self.assertIn("--use-sheets", self.run_trial(*opts, "--parts-geom", geom, target="implicit")["reason"])
        self.assertIn("--parts-geom", self.run_trial(*opts, "--use-sheets", target="no-geom")["reason"])
        result = self.run_trial(*opts, "--parts-geom", geom, "--use-sheets", decision="keep")
        dest = self.work / "attempt/candidate"
        self.assertEqual(read_json(dest / "sch_plans/P2_plan.json")["notes"], data["notes"])
        self.assertEqual((dest / "pre_eda.net").read_bytes(), (self.master / "pre_eda.net").read_bytes())
        self.assertEqual(result["verified"]["exactSheets"], 0)
        self.assertTrue(read_json(dest / "rebuild.json")["schematicTrial"])
        self.assertTrue(result["verified"]["originalNetlistMatched"])
        self.run_trial(*opts, "--parts-geom", geom, "--use-sheets", "--reference", self.master,
                       target="via_backup", decision="keep")
        replay = ("draft-check", "--trial", self.work / "via_backup", "--original", self.src)
        self.assertIn("--reference", str(cli(*replay, expected=1)["failures"]))
        self.assertTrue(cli(*replay, "--reference", self.master)["recheck"]["originalCompared"])
        self.assertFalse(cli(*replay, "--reference", self.src, expected=1)["recheck"]["ok"])

    def test_wrong_network_and_additional_edits_cannot_be_silently_removed(self):
        self.damage_sensor()
        sheet = self.src / "sch_plans/P2_plan.json"
        data = read_json(sheet)
        pins = next(s["pins"] for s in data["sideStubs"] if s["comp"] == "U3")
        pins.append({"pin": "1", "net": "I2C1_SCL"})
        write(sheet, data)
        diagnostic = self.diagnose()["recovery"]
        self.assertEqual(diagnostic["status"], "blocked")
        self.assertEqual(diagnostic["pins"][0]["actual"], "I2C1_SCL")
        self.assertEqual(audit(self.src)["pinIssues"][0]["kind"], "wrongNet")
        self.assertIn("I2C1_SCL", self.run_trial("--restore-pins", "U3-1", "--use-sheets")["reason"])
        pins.pop()
        next(c for c in data["components"] if c["designator"] == "U3")["lcsc"] = "C99999"
        write(sheet, data)
        self.assertEqual(self.diagnose()["recovery"]["status"], "blocked")

    def test_locks_nc_and_contradictory_symbol_evidence(self):
        geometry = self.damage_sensor()[3]
        lock = self.src / "design_lock.json"
        for attrs in ({"locked_nets": ["i2c1_sda"]}, {"locked_components": [{"designator": "u3"}]}):
            write(lock, attrs)
            self.assertIn("设计锁", str(self.diagnose()["recovery"]["blockers"]))
        self.run_trial("--restore-pins", "U3-1", target="locked")
        lock.unlink()
        symbol = read_json(geometry)
        for i, name in enumerate(("NC", "N/C", "GND", "SCL", "VDD")):
            symbol["parts"][0]["pins"][0]["pinName"] = name
            write(geometry, symbol)
            result = self.run_trial("--restore-pins", "U3-1", "--parts-geom", geometry, target=f"bad-symbol-{i}")
            self.assertIn("U3-1", result["reason"])
        sheet = self.src / "sch_plans/P2_plan.json"
        data = read_json(sheet)
        data["noConnects"].append("U3.1")
        write(sheet, data)
        self.assertIn("NoConnect", self.run_trial("--restore-pins", "U3-1", "--use-sheets")["reason"])

    def test_backup_is_pinned_to_original_hash_and_never_an_input_to_execute(self):
        key = "sch_plans/P2_plan.json"
        backup = self.work / "手工备份"
        (backup / "sch_plans").mkdir(parents=True)
        page = read_json(self.src / key)
        page["notes"] = ["原有自定义图页"]
        write(backup / key, page)
        (backup / "script.py").write_bytes(b"raise AssertionError()")
        draft = self.work / "custom"
        shutil.copyfile(backup / key, self.src / key)
        cli("pipeline", "--from-draft", self.src, "--out-dir", draft, "--portable")
        self.src = draft
        (draft / key).unlink()
        self.assertEqual(self.diagnose()["recovery"]["status"], "blocked")
        self.assertEqual(self.diagnose("--reference", self.master)["recovery"]["status"], "blocked")
        self.assertIn("SHA-256", self.run_trial("--restore-pages", "P2_plan.json", "--reference", self.master,
                                               target="mismatch")["reason"])
        before = files(backup)
        result = self.run_trial("--restore-pages", "P2_plan.json", "--reference", backup, decision="keep")
        self.assertEqual(files(backup), before)
        dest = self.work / "attempt/candidate"
        self.assertEqual((dest / key).read_bytes(), (backup / key).read_bytes())
        self.assertFalse((dest / "script.py").exists())
        self.assertEqual(result["recovery"]["pages"][0]["source"], "reference")
        (backup / key).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            schematic_recovery.verify_reference(backup, result["recovery"])

    def test_no_history_changed_specs_and_incomplete_pin_evidence(self):
        self.damage_sensor()
        spec = self.src / "design_spec.json"
        spec.write_bytes(spec.read_bytes() + b"\n")
        self.assertEqual(self.diagnose()["recovery"]["status"], "blocked")
        self.run_trial("--use-sheets", "--restore-pins", "U3-1", target="spec")
        shutil.copyfile(self.master / spec.name, spec)
        (self.src / inventory.MANIFEST).unlink()
        (self.src / inventory.REVIEW).unlink()
        self.assertEqual(self.diagnose()["recovery"]["status"], "blocked")
        self.run_trial("--restore-pins", "U3-1", "--reference", self.master)

    def test_receive_and_replay_with_independent_baseline_and_manual_files(self):
        self.damage_sensor()
        collide(self.src)
        (self.src / "bench_test_log.csv").write_bytes(b"recorded reading")
        (self.src / "firmware/custom.cpp").write_bytes(b"private firmware")
        self.run_trial("--restore-pins", "U3-1", "--only", "R1", decision="keep")
        trial = self.work / "attempt"
        original = files(self.src)
        published = files(trial)
        pin = inventory.sha(trial / "trial.json")
        bad = cli("draft-check", "--trial", trial, "--original", self.master, expected=1)
        self.assertTrue(bad["integrityPassed"])
        self.assertFalse(bad["recheck"]["originalCompared"])
        args = ("draft-check", "--trial", trial, "--original", self.src, "--expected-trial-sha256", pin)
        result = cli(*args)
        proof = result["recheck"]
        self.assertTrue(proof["originalCompared"] and proof["ok"])
        self.assertTrue(proof["coveragePassed"] and proof["connectivityPassed"])
        self.assertTrue(proof["verified"]["originalNetlistMatched"])
        self.assertGreater(proof["comparedFiles"], len(inventory.HANDOFF_FILES))
        self.assertEqual(proof["manualReview"], ["bench_test_log.csv", "firmware/custom.cpp"])
        self.assertFalse(proof["handoffPassed"])
        strict = cli("draft-check", "--trial", trial, "--require-handoff", expected=1)
        self.assertTrue(strict["integrityPassed"])
        self.assertFalse(strict["recheck"]["ok"])
        self.assertFalse(strict["recheck"]["handoffPassed"])
        self.assertFalse(strict["recheck"]["originalCompared"])
        self.assertEqual(files(trial), published)
        self.assertEqual(files(self.src), original)
        self.assertEqual(set(p.name for p in self.work.iterdir()), {"原稿", "geom.json", "net.json", "attempt"})

        candidate = trial / "candidate"
        self.assertEqual(inventory.pending_manual(candidate), 2)
        for name in ("hardware_portal.html", "design_review_checklist.html", "PIPELINE_SUMMARY.md", "HW_RELEASE_NOTES.md"):
            text = (candidate / name).read_text(encoding="utf-8")
            self.assertIn(inventory.manual_notice(2), text)
            self.assertNotIn("custom.cpp", text)
            self.assertNotIn("private firmware", text)
        portal = (candidate / "hardware_portal.html").read_text(encoding="utf-8")
        self.assertIn("U3-1 → I2C1_SDA", portal)
        self.assertIn("R1 · 移动", portal)
        summary = (candidate / "PIPELINE_SUMMARY.md").read_text(encoding="utf-8")
        self.assertIn("1 restored endpoint, 1 moved part", summary)

        standalone = cli("draft-check", "--draft", candidate, "--recheck")["recheck"]
        self.assertEqual(standalone["pendingManualFiles"], 2)
        self.assertEqual(standalone["manualReview"], [])
        self.assertFalse(standalone["handoffPassed"])
        following = self.work / "next"
        inherited = cli("pipeline", "--from-draft", candidate, "--out-dir", following)
        self.assertEqual(inherited["pendingManualFiles"], 2)
        self.assertEqual(inventory.pending_manual(following), 2)
        self.assertFalse(inherited["handoffPassed"])
        args = ("pipeline", "--from-draft", candidate, "--manual-reviewed")
        wrong = cli(*args, "0" * 64, "--out-dir", self.work / "wrong", expected=1)
        self.assertIn("manifest SHA-256", wrong["error"])
        reviewed_sha = inventory.sha(candidate / inventory.MANIFEST)
        target = self.work / "acknowledged"
        acknowledged = cli(*args, reviewed_sha, "--out-dir", target)
        self.assertEqual(inventory.pending_manual(target), 0)
        self.assertFalse(acknowledged["handoffPassed"])  # USB power still needs a separate review.
        self.assertEqual(read_json(target / "rebuild.json")["manualReviewAcknowledged"],
                         {"manifestSha256": reviewed_sha, "count": 2})
        self.assertEqual(files(trial), published)
        self.assertEqual(files(self.src), original)
        (following / "firmware/board_pins.h").write_bytes(b"operator changes")
        stale = cli("pipeline", "--from-draft", following, "--manual-reviewed", inherited["manifestSha256"],
                    "--out-dir", self.work / "stale", expected=1)
        self.assertIn("intact draft", stale["error"])

    def test_recheck_does_not_trust_self_consistent_false_evidence(self):
        self.damage_sensor()
        self.run_trial("--restore-pins", "U3-1", decision="keep")
        trial = self.work / "attempt"
        receipt = trial / "trial.json"
        digest = inventory.sha(receipt)
        data = read_json(receipt)
        data["handoffPassed"] = True
        data["recheck"]["handoffPassed"] = True
        write(receipt, data)
        self.assertTrue(cli("draft-check", "--trial", trial)["ok"])
        wrong_version = cli("draft-check", "--trial", trial, "--recheck", "--expected-trial-sha256", digest,
                            expected=1)
        self.assertIn("SHA-256", str(wrong_version["failures"]))
        self.assertFalse(wrong_version["integrityPassed"])
        self.assertFalse(wrong_version["recheck"]["ok"])
        proof = cli("draft-check", "--trial", trial, "--recheck", expected=1)
        self.assertTrue(proof["integrityPassed"])
        self.assertFalse(proof["recheck"]["handoffPassed"])
        self.assertIn("handoffPassed", str(proof["failures"]))
        data["handoffPassed"] = data["recheck"]["handoffPassed"] = False
        data["verified"]["restoredEndpoints"] += 1
        write(receipt, data)
        self.assertIn("restoredEndpoints", str(cli("draft-check", "--trial", trial, "--recheck", expected=1)["failures"]))
        data["verified"]["restoredEndpoints"] -= 1
        data["recovery"]["pins"][0]["actual"] = "SOME_OTHER_NET"
        write(receipt, data)
        bad = cli("draft-check", "--trial", trial, "--original", self.src, expected=1)
        self.assertTrue(bad["integrityPassed"])
        self.assertIn("端点", str(bad["failures"]))

    def test_manual_only_trial_keeps_a_bound_copy_and_preserves_newer_measurements(self):
        reading = b"TP5,2.85V"
        (self.src / "bench_test_log.csv").write_bytes(reading)
        report = self.run_trial("--no-move", decision="keep")
        self.assertEqual(report["correctedFiles"], [])
        self.assertEqual(report["pendingManualFiles"], 1)
        self.assertTrue(report["manualOnly"])
        self.assertEqual(cli("draft-check", "--draft", self.src, "--recheck")["recheck"]["pendingManualFiles"], 1)
        trial = self.work / "attempt"
        receipt = cli("draft-check", "--trial", trial, "--original", self.src)
        self.assertTrue(receipt["recheck"]["originalCompared"])
        self.assertEqual((trial / "preserved/bench_test_log.csv").read_bytes(), reading)
        candidate = trial / "candidate"
        manifest = read_json(candidate / inventory.MANIFEST)
        self.assertEqual(len(manifest["pendingManualIds"]), 1)
        # An in-transit edit to the diary cannot be covered up by changing only trial.json.
        saved = trial / "preserved/bench_test_log.csv"
        saved.write_bytes(b"other board")
        report["manualReview"]["bench_test_log.csv"] = inventory.sha(saved)
        write(trial / "trial.json", report)
        self.assertFalse(cli("draft-check", "--trial", trial, expected=1)["ok"])
        log = candidate / "bench_test_log.csv"
        log.write_bytes(reading)
        self.assertEqual(cli("draft-check", "--draft", candidate)["pendingManualFiles"], 1)
        log.write_bytes(b"TP5,3.30V")
        self.assertEqual(cli("draft-check", "--draft", candidate)["pendingManualFiles"], 2)
        out = self.work / "next"
        following = cli("pipeline", "--from-draft", candidate, "--out-dir", out,
                        "--manual-reviewed", report["manifestSha256"])
        self.assertEqual(following["pendingManualFiles"], 1)
        self.assertNotEqual(read_json(out / inventory.MANIFEST)["pendingManualIds"], manifest["pendingManualIds"])
        self.assertEqual(log.read_bytes(), b"TP5,3.30V")

    def test_recheck_detects_broken_export_even_after_updating_inventory(self):
        target = self.src / "pre_eda.cir"
        target.write_bytes(b"* stale SPICE")
        manifest = read_json(self.src / inventory.MANIFEST)
        manifest["files"][target.name] = inventory.sha(target)
        write(self.src / inventory.MANIFEST, manifest)
        prior = files(self.src)
        self.assertTrue(cli("draft-check", "--draft", self.src)["ok"])
        check = cli("draft-check", "--draft", self.src, "--recheck", expected=1)
        self.assertTrue(check["integrityPassed"])
        self.assertFalse(check["recheck"]["ok"])
        self.assertIn(target.name, check["recheck"]["wouldChange"])
        self.assertEqual(files(self.src), prior)

    def test_recheck_manual_pin_map_and_custom_geometry(self):
        options = self.damage_sensor()
        self.run_trial("--use-sheets", *options, decision="keep")
        proof = cli("draft-check", "--trial", self.work / "attempt", "--original", self.src)["recheck"]
        self.assertTrue(proof["originalCompared"])
        page = self.src / "sch_plans/P2_plan.json"
        data = read_json(page)
        data["notes"] = ["按本次修订保留"]
        write(page, data)
        self.run_trial("--use-sheets", "--restore-pins", "U3-1", "--parts-geom", options[3],
                       decision="keep", target="auto")
        rerun = cli("draft-check", "--trial", self.work / "auto", "--original", self.src)["recheck"]
        self.assertTrue(rerun["originalCompared"] and rerun["verified"]["originalNetlistMatched"])
        self.assertEqual(rerun["verified"]["exactSheets"], 0)

    def test_unverified_pin_and_unrelated_change_are_rejected(self):
        args = self.damage_sensor()
        write(self.work / "net.json", {"I2C1_SDA": ["U3-6"]})
        result = self.run_trial("--use-sheets", *args)
        self.assertIn("U3-6", result["reason"])
        write(self.work / "net.json", {"I2C1_SCL": ["U3-1"]})
        result = self.run_trial("--use-sheets", *args, target="other")
        self.assertFalse(result.get("recheck", {}).get("coveragePassed", False))

    def test_no_overwrite_including_partial_outputs(self):
        for key in ("ibom.html", "hardware_portal.html", "sch_plans/P7_preview.svg", "firmware/src/main.cpp"):
            root = self.work / Path(key).stem
            path = root / key
            path.parent.mkdir(parents=True)
            path.write_bytes(b"keep this")
            result = cli("pipeline", "--concept", IDEA, "--out-dir", root, expected=1)
            self.assertEqual(result["failedStage"], "Workspace")
            self.assertEqual(list(files(root)), [key])
            self.assertEqual(path.read_bytes(), b"keep this")
        for target in (self.src / "nested", self.work, self.src):
            before = files(self.work)
            cli("trial-draft", "--draft", self.src, "--out-dir", target, expected=2)
            self.assertEqual(files(self.work), before)

    def test_lock_limits_keep_unavailable_measurements_pending(self):
        path = self.src / "design_lock.json"
        write(path, {"locked_nets": ["MISSING"], "stackup": {"copper_layers": 4},
                     "budgets": {"max_5v_ma": 0, "max_bom_cost_usd": 25}})
        review = audit(self.src)
        for requirement in ("MISSING", "4 层", "max_5v_ma"):
            self.assertIn(requirement, str(review["artifactIssues"]))
        self.assertIn("max_bom_cost_usd", str(review["reviewItems"]))
        self.assertIn("PCB", str(review["reviewItems"]))
        write(path, {"locked_nets": ["GND"], "stackup": {"copper_layers": 2},
                     "budgets": {"max_3v3_ma": 800}})
        review = audit(self.src, check_inventory=False)
        self.assertTrue(review["ok"])
        self.assertIn("max_3v3_ma", str(review["reviewItems"]))

    def test_source_changes_during_verification(self):
        (self.src / "pre_eda.net").unlink()
        original = draft_trial.inputs
        changes = 0

        def race(root):
            nonlocal changes
            if root == self.src:
                changes += 1
                if changes == 2:
                    (root / "bench_test_log.csv").write_bytes(b"concurrent measurement")
            return original(root)

        dest = self.work / "race"
        args = ["trial-draft", "--draft", str(self.src), "--out-dir", str(dest), "--no-move", "--json"]
        buf = io.StringIO()
        with patch.object(draft_trial, "inputs", side_effect=race), patch.object(sys, "argv", args), redirect_stdout(buf):
            self.assertEqual(draft_trial.main(), 1)
        evidence = json.loads(buf.getvalue())
        self.assertIn("原草案已改变", evidence["reason"])
        self.assertEqual(set(files(dest)), {"trial.json", "changes.html"})
        self.assertNotIn("candidate", evidence)
        self.assertFalse(evidence["handoffPassed"])
        self.assertEqual((self.src / "bench_test_log.csv").read_bytes(), b"concurrent measurement")

    def test_modified_candidate_at_final_readback_only_emits_diagnostics(self):
        (self.src / "pre_eda.net").unlink()
        inspect = inventory.inspect_trial

        def corrupt(root):
            (root / "candidate/firmware/board_pins.h").write_bytes(b"unexpected change")
            return inspect(root)

        dest = self.work / "tamper"
        args = ["trial-draft", "--draft", str(self.src), "--out-dir", str(dest), "--no-move", "--json"]
        buf = io.StringIO()
        with patch.object(inventory, "inspect_trial", side_effect=corrupt), patch.object(sys, "argv", args), redirect_stdout(buf):
            self.assertEqual(draft_trial.main(), 1)
        evidence = json.loads(buf.getvalue())
        self.assertIn("board_pins.h", evidence["reason"])
        self.assertEqual(evidence["decision"], "discard")
        self.assertNotIn("manifestSha256", evidence)
        self.assertFalse(evidence["handoffPassed"])
        self.assertEqual(set(files(dest)), {"trial.json", "changes.html"})

    def test_linked_firmware_is_never_copied(self):
        private = self.work / "private.txt"
        private.write_bytes(b"secret")
        path = self.src / "firmware/extra.cpp"
        try:
            path.symlink_to(private)
        except OSError:
            if os.name != "nt":
                raise
            # Unprivileged Windows accounts can still create directory junctions.
            target = self.work / "outside"
            target.mkdir()
            (target / "extra.cpp").write_bytes(b"personal code")
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            "$ErrorActionPreference = 'Stop'; New-Item -ItemType Junction "
                            "-Path $env:TEST_LINK -Target $env:TEST_DIR | Out-Null"],
                           env={**os.environ, "TEST_LINK": str(path.parent / "linked"), "TEST_DIR": str(target)},
                           check=True)
        self.assertIn("ordinary", self.run_trial()["reason"])
        self.assertEqual(private.read_bytes(), b"secret")

    def test_legacy_title_and_side_mismatch_require_review(self):
        sheet = self.src / "sch_plans/P1_plan.json"
        plan = read_json(sheet)
        title = next(block for block in plan["blocks"] if block["id"] == "BLK_XTAL")
        self.assertTrue(title["title"].startswith("8MHz"))
        title["title"] = "12MHz HSE Crystal"
        write(sheet, plan)
        spec = read_json(self.src / "design_spec.json")
        self.assertEqual(spec["mechanical_and_stackup"]["bottom_face_allocation"], [])
        spec["mechanical_and_stackup"]["bottom_face_allocation"] = ["USB-C"]
        write(self.src / "design_spec.json", spec)
        items = audit(self.src)["reviewItems"]
        self.assertTrue(any("12 MHz" in s and "8 MHz" in s for s in items))
        self.assertTrue(any("底面" in s and "USB-C" in s for s in items))


class DraftControls(unittest.TestCase):
    def test_router_and_html_escape(self):
        for word in ("检查草案漏接", "原理图断线在哪里", "草案收件复验", "重放试修", "diagnose missing pins"):
            self.assertEqual(find_tools(word)[0]["subcommand"], "draft-check", word)
        for word in ("恢复草案缺页", "找回图页", "恢复断线", "restore pins"):
            self.assertEqual(find_tools(word)[0]["subcommand"], "trial-draft", word)
        self.assertEqual(find_tools("修复网表漏接")[0]["subcommand"], "trial-netlist")
        for word in ("修复草案", "草案试修", "恢复网表", "BOM丢失", "recover draft"):
            self.assertEqual(find_tools(word)[0]["subcommand"], "trial-draft", word)
        for word in ("草案完整性", "草案验收", "draft integrity"):
            self.assertEqual(find_tools(word)[0]["subcommand"], "draft-check", word)
        msg = '<script>alert("x")</script>'
        page = draft_trial.review_page({"decision": "discard", "ok": False, "stage": msg, "reason": msg})
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn(msg, page)

    def test_explicit_assembly_side_independent_of_copper_layers(self):
        for text, side in (("双层板，仅底面贴装", "Bottom"), ("双层板，单面贴装", "Top"),
                           ("2-layer top-only assembly", "Top"), ("2 layers bottom side only SMT", "Bottom")):
            spec = compile_spec("STM32F103 " + text)
            mech = spec["mechanical_and_stackup"]
            self.assertEqual(mech["copper_layers"], 2)
            self.assertEqual(mech["assembly_side"], side)
            parts = {"J1": {"lcsc": "C165948"}, "U1": {"lcsc": "C8734"}}
            plan = plan_placement(spec, parts, {})
            self.assertEqual({p["layer"] for p in plan["placements"]}, {side})
            self.assertEqual(mechanical_issues(spec, plan), [])
            plan["placements"][1]["layer"] = "Bottom" if side == "Top" else "Top"
            self.assertIn("板面不符", str(mechanical_issues(spec, plan)))
            mech["edge_connectors"][0]["layer"] = plan["placements"][1]["layer"]
            with self.assertRaisesRegex(ValueError, "assembly_side"):
                plan_placement(spec, parts, {})
        self.assertNotIn("assembly_side", compile_spec("只在顶层走线")["mechanical_and_stackup"])
        with self.assertRaises(ValueError):
            compile_spec("仅顶面装配且仅底面贴装")

    def test_no_fallback_to_unapproved_side_on_tight_board(self):
        mech = {"width_mm": 6, "height_mm": 6, "assembly_side": "Top"}
        spec = {"mechanical_and_stackup": mech}
        parts = {"R1": {"lcsc": "C25905"}, "R2": {"lcsc": "C25905"}}
        plan = plan_placement(spec, parts, {})
        self.assertEqual(len(plan["unplaced"]), 1)
        self.assertEqual(plan["stats"]["bottomCount"], 0)
        del mech["assembly_side"]
        self.assertEqual(plan_placement(spec, parts, {})["stats"]["bottomCount"], 1)


if __name__ == "__main__":
    unittest.main()
