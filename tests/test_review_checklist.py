"""Offline design reviews must stay attached to the specific design and evidence."""
import copy
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import draft_inventory as inventory
import review_checklist_gen as review
from skill_router import find_tools


def record_for(config):
    result = {key: config[key] for key in ("format", "project", "scopeSha256", "revision")}
    result["reviewer"] = "测试工程师"
    result["items"] = {item["id"]: {"status": "PASS", "note": ""}
                       for section in config["sections"] for item in section["items"]}
    return result


class ReviewRecords(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.spec = {"project": {"friendly_name": "温度计甲", "revision": "Rev B", "usb_mode": "power_only"},
                     "mechanical_and_stackup": {"copper_layers": 2, "surface_finish": "HASL"},
                     "functional_blocks": [{"name": "capable of noise cancellation"}]}
        self.path = self.work / "版本 B.json"
        self.path.write_text(json.dumps(self.spec, ensure_ascii=False), encoding="utf-8")
        self.files = {"design_spec.json": inventory.sha(self.path)}
        self.data = review.checklist(self.spec, "温度计甲", self.files)
        self.record = record_for(self.data)

    def cli(self, *args, expected=0):
        proc = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "eda_skill.py"), "review-ui", *args, "--json"],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, expected, proc.stderr or proc.stdout[:600])
        self.assertFalse(proc.stderr, proc.stderr)
        return json.loads(proc.stdout)

    def test_power_only_two_layer_does_not_request_unrelated_checks(self):
        text = json.dumps(self.data["sections"], ensure_ascii=False)
        self.assertIn("仅供电", text)
        for phrase in ("D+/D", "内层", "Wireless RF", "CAN / RS-485"):
            self.assertNotIn(phrase, text)
        self.spec["project"]["usb_mode"] = "data"
        self.spec["mechanical_and_stackup"]["copper_layers"] = 4
        self.spec["functional_blocks"].append({"name": "ESP32 CAN"})
        text = json.dumps(review.build_checklist_items(self.spec), ensure_ascii=False)
        for phrase in ("D+/D", "内层", "Wireless RF", "CAN / RS-485"):
            self.assertIn(phrase, text)

    def test_binding_includes_revision_files_findings_and_pending_files(self):
        first = self.data["scopeSha256"]
        self.assertEqual(first, review.checklist(self.spec, "温度计甲", self.files)["scopeSha256"])
        other_rev = copy.deepcopy(self.spec)
        other_rev["project"]["revision"] = "Rev C"
        status = {"state": "review", "coverage": {"reviewItems": ["[ESD-USB] USB power input protection requires review."]}}
        findings = review.checklist(self.spec, "温度计甲", self.files, status)
        pending = review.checklist(self.spec, "温度计甲", self.files, status, {"pendingManualFiles": 2})
        self.assertIn("需核实 USB", findings["sections"][0]["items"][0]["zh"])
        self.assertEqual(pending["sections"][0]["items"][0]["zh"], inventory.manual_notice(2))
        versions = [self.data, findings, pending, review.checklist(other_rev, "温度计甲", self.files),
                    review.checklist(self.spec, "温度计乙", self.files),
                    review.checklist(self.spec, "温度计甲", {**self.files, "pre_eda.net": "c" * 64})]
        self.assertEqual(len({v["scopeSha256"] for v in versions}), len(versions))
        for other in versions[1:]:
            with self.assertRaises(ValueError):
                review.inspect_record(other, self.record)

    def test_records_require_exact_items_valid_states_and_reviewer(self):
        self.assertTrue(review.inspect_record(self.data, self.record)["complete"])
        for key, value in (("project", "温度计乙"), ("revision", "Rev C"), ("reviewer", "🔬" * 61),
                           ("items", {}), ("format", "2"), ("items", {**self.record["items"], "R99": {}})):
            with self.subTest(key=key), self.assertRaises(ValueError):
                review.inspect_record(self.data, {**self.record, key: value})
        self.record["reviewer"] = " "
        self.assertFalse(review.inspect_record(self.data, self.record)["complete"])
        for row in (None, {"status": "YES", "note": ""}, {"status": "PASS", "note": "🔬" * 4001}):
            self.record["items"]["R01"] = row
            with self.assertRaises(ValueError):
                review.inspect_record(self.data, self.record)

    def test_save_export_read_and_fail_closed_on_drift(self):
        output = self.work / "offline.html"
        report = self.cli("--spec", self.path, "--out", output)
        self.assertEqual(report["scopeSha256"], self.data["scopeSha256"])
        payload = output.read_text(encoding="utf-8")
        self.assertEqual(self.data, json.loads(re.search(r'id="design"[^>]*>(.*?)</script>', payload, re.S)[1]))
        self.cli("--spec", self.path, "--out", output, expected=1)
        self.assertEqual(output.read_text(encoding="utf-8"), payload)
        path = self.work / "review.json"
        args = ("--spec", self.path, "--record", path)
        self.record["items"]["R02"].update(status="NA", note="无此接口")
        path.write_text(json.dumps(self.record), encoding="utf-8-sig")
        self.assertTrue(self.cli(*args, "--require-complete")["complete"])
        self.record["items"]["R01"].update(status="FLAG", note="核实供电")
        path.write_text(json.dumps(self.record), encoding="utf-8")
        report = self.cli(*args)
        self.assertFalse(report["complete"])
        self.assertEqual(report["counts"]["NA"], 1)
        self.assertEqual(report["remaining"][0]["note"], "核实供电")
        self.assertFalse(self.cli(*args, "--require-complete", expected=1)["ok"])
        self.path.write_bytes(self.path.read_bytes() + b"\n")
        self.assertIn("different design", self.cli(*args, expected=1)["error"])
        path.write_text('{"items":{"R01":{}, "R01":{}}}', encoding="utf-8")
        self.assertIn("Duplicate", self.cli(*args, expected=1)["error"])

    def test_notes_are_data_and_unknown_revision_stays_unknown(self):
        title = '</script><script>window.bad = true</script> & "值"'
        data = review.checklist({}, title, self.files, {"state": "review", "issues": [title]})
        page = review.render_html(data)
        self.assertNotIn(title, page)
        self.assertNotIn(".innerHTML", page)
        self.assertNotIn("https://", page)
        self.assertEqual(data["revision"], "")
        self.assertEqual(title, json.loads(re.search(r'id="design"[^>]*>(.*?)</script>', page, re.S)[1])["project"])
        for rev in ("Rev\nB", "<script>", "   ", 3):
            with self.assertRaises(ValueError):
                inventory.revision({}, rev)

    def test_evidence_can_be_required_without_invalidating_older_decisions(self):
        path = self.work / "review.json"
        for item in self.record["items"].values():
            item["note"] = "原型评审表页码"
        self.record["items"]["R01"].update(status="NA", note="  ")
        self.record["items"]["R02"].update(status="PASS", note="")
        path.write_text(json.dumps(self.record), encoding="utf-8")
        args = ("--spec", self.path, "--record", path)
        self.assertTrue(self.cli(*args, "--require-complete")["ok"])
        result = self.cli(*args, "--require-evidence", expected=1)
        self.assertFalse(result["documented"])
        self.assertEqual(result["missingNotes"], ["R01", "R02"])
        for key in result["missingNotes"]:
            self.record["items"][key]["note"] = "测试用依据"
        path.write_text(json.dumps(self.record), encoding="utf-8")
        self.assertTrue(self.cli(*args, "--require-evidence")["documented"])

    def test_finds_review_ui_without_hiding_replay(self):
        for phrase in ("复验草案评审记录", "导入评审工作台进度", "设计检查表", "check review record",
                       "design review checklist"):
            self.assertEqual(find_tools(phrase, 1)[0]["subcommand"], "review-ui")
        self.assertEqual(find_tools("复验试修目录", 1)[0]["subcommand"], "draft-check")


if __name__ == "__main__":
    unittest.main()
