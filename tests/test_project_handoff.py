"""A recipient must be able to repeat a design handoff without relying on sender reports."""
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "scripts"), str(HERE)]
import draft_inventory as inventory
import eda_skill
import handoff
import review_checklist_gen as reviews
from draft_support import bench_records as bench, handoff_checks as checks, handoff_data as bundle, handoff_report
from skill_router import find_tools
from test_draft_coverage import geometry, run_cli


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8-sig")


def snapshot(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, inventory.sha(p)) for p in root.rglob("*") if p.is_file()}


class EngineeringHandoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.master = cls.root / "工程 A"
        pins = cls.root / "pins.json"
        save(pins, geometry())
        run_cli("pipeline", "--concept", "做5块 60x40 mm 四层板，USB-C 供电并传输数据的 STM32F103C8T6 温湿度计，"
                "SHT40 和 SSD1306 OLED 地址 0x3D", "--rev", "Rev C", "--out-dir", cls.master,
                "--require-coverage", "--require-net", "USB_DP:4", "--parts-geom", pins)
        cls.checklist = reviews.draft_checklist(cls.master)
        cls.config = bench.configuration(cls.master)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.src = shutil.copytree(self.master, self.work / "源工程")
        self.out = self.work / "交接 package"
        self.received = self.work / "收件 checked"
        self.document = self.out / "handoff.json"
        self.record = bench.blank_record(self.config)
        self.record.update(serial="B01", operator="private technician", origin="simulated")
        for step in self.config["steps"]:
            value = {"bool": "PASS", "Ohm": "2.1 kΩ", "degC": "35 ℃", "V / ACK": "3.30 V @ 0x44,0x3D"}.get(
                step["unit"], step["target_min"])
            self.record["items"][step["step_id"]].update(value=value, verdict="PASS", note="private lab note")
        self.rail = next(s["step_id"] for s in self.config["steps"] if "Rail Voltage 3V3" in s["item"])
        self.initial = copy.deepcopy(self.record)
        self.initial["items"][self.rail]["value"] = "2.85 V"
        self.review = {k: self.checklist[k] for k in ("format", "project", "revision", "scopeSha256")}
        self.review.update(reviewer="private reviewer", items={
            item["id"]: {"status": "PASS", "note": "private evidence"}
            for group in self.checklist["sections"] for item in group["items"]})
        self.start, self.latest, self.notes = [self.work / n for n in ("before.json", "now.json", "review.json")]
        for path, value in ((self.start, self.initial), (self.latest, self.record), (self.notes, self.review)):
            save(path, value)
        self.args = ["--draft", self.src, "--review", self.notes, "--records", self.latest,
                     "--baseline", self.start, "--expected-serials", "B01", "--only", self.rail,
                     "--out-dir", self.out]

    def assert_discarded(self, folder):
        self.assertEqual({p.name for p in folder.iterdir()}, {"report.json", "index.html"})
        report = inventory.read_record(folder / "report.json")
        self.assertFalse(report["ok"] or report["strictPassed"])
        self.assertEqual(report["decision"], "discard")

    def test_portable_roundtrip_rebuilds_without_old_reports_or_executables(self):
        (self.src / "my notes.txt").write_text("SECRET not selected", encoding="utf-8")
        (self.src / "firmware/build").mkdir()
        (self.src / "firmware/build/foo.cpp").write_text("SECRET build", encoding="utf-8")
        original = snapshot(self.src)
        sent = run_cli("handoff", *self.args, "--require-review", "--require-handoff")
        self.assertEqual(snapshot(self.src), original)
        self.assertEqual(sent["decision"], "keep")
        self.assertTrue(sent["design"]["handoffPassed"])
        self.assertEqual(sent["outstanding"], ["requireMeasured"])
        self.assertTrue(sent["bench"]["complete"])
        self.assertFalse(sent["strictPassed"])
        self.assertIn("实物测量", str(sent["strictFailures"]))
        self.assertEqual(sent["failures"], [])
        self.assertEqual(sent["retests"][0]["resolved"], [self.rail])
        self.assertEqual(sent["handoffSha256"], inventory.sha(self.document))
        payload = self.document.read_text(encoding="utf-8")
        self.assertNotIn("SECRET", payload)
        self.assertNotIn(str(self.work).replace("\\", "\\\\"), payload)
        inputs = json.loads(payload)["data"]["draft"]
        self.assertTrue(all(inventory.is_source(k) or k == inventory.MANIFEST for k in inputs))
        copy_path = self.work / "另存.json"
        shutil.copyfile(self.document, copy_path)
        before = snapshot(self.out)
        received = run_cli("handoff", "--verify", copy_path, "--expected-sha256", sent["handoffSha256"],
                           "--expected-manifest-sha256", sent["manifestSha256"], "--expected-revision", "Rev C",
                           "--out-dir", self.received)
        self.assertEqual(before, snapshot(self.out))
        self.assertEqual(received["policy"], sent["policy"])
        self.assertTrue(received["digestCompared"] and received["manifestCompared"])
        self.assertEqual(received["retests"], sent["retests"])
        draft = self.received / "candidate"
        self.assertTrue(inventory.inspect_draft(draft, received["candidateSha256"])["ok"])
        self.assertEqual(inventory.policy(draft)["requireNet"], ["USB_DP:4"])
        self.assertEqual(bench.configuration(draft)["scopeSha256"], self.config["scopeSha256"])
        self.assertEqual(reviews.draft_checklist(draft)["scopeSha256"], self.checklist["scopeSha256"])
        for name, original in (("review.json", self.notes), ("records/0001.json", self.latest),
                               ("baseline/0001.json", self.start)):
            self.assertEqual((self.received / "evidence" / name).read_bytes(), original.read_bytes())
        for path in (self.out, self.received):
            for name in ("index.html", "report.json"):
                self.assertNotIn("private ", (path / name).read_text(encoding="utf-8"))

    def test_stricter_recipient_rejects_a_complete_simulation_wrong_revision_and_roster(self):
        sent = run_cli("handoff", *self.args)
        original = snapshot(self.out)
        result = run_cli("handoff", "--verify", self.document, "--strict", "--expected-revision", "Rev D",
                         "--expected-serials", "B01", "B02", "--out-dir", self.received, expected=1)
        self.assert_discarded(self.received)
        self.assertEqual(snapshot(self.out), original)
        self.assertEqual(result["handoffSha256"], sent["handoffSha256"])
        self.assertEqual(result["bench"]["missingSerials"], ["B02"])
        self.assertTrue(result["policy"]["requireMeasured"])
        self.assertTrue(result["retests"][0]["ok"])
        self.assertFalse(result["strictPassed"])
        for message in ("实物测量", "B02", "Rev D"):
            self.assertIn(message, str(result["failures"]))

    def test_digest_and_shape_before_replay(self):
        args = handoff.parse_args(list(map(str, self.args)))
        raw, unchanged = bundle.collect(args, {})
        self.assertTrue(unchanged())
        data = bundle.open_document(raw, None)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            bundle.open_document(raw, "0" * 64)
        with self.assertRaisesRegex(ValueError, "摘要"):
            bundle.open_document(raw.replace(b"B01", b"B09"), None)
        bad = json.loads(raw)
        bad["ok"] = True
        with self.assertRaises(ValueError):
            bundle.open_document(bundle.encode(bad), None)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            bundle.open_document(b'{"data":{},"data":{},"dataSha256":"x"}', None)
        with self.assertRaises(ValueError):
            bundle.open_document(raw, "")
        for k, value in (("requireMeasured", 1), ("only", "T01"), ("expectedSerials", ["a", "a"])):
            with self.assertRaises(ValueError):
                bundle.check_policy({**data["policy"], k: value})
        for i, key in enumerate(("../escape.json", "hardware_portal.html", "firmware/board_pins.py")):
            hacked = copy.deepcopy(data)
            hacked["draft"][key] = "{}"
            with self.assertRaisesRegex(ValueError, "源文件"):
                bundle.restore(hacked, self.work / f"case{i}", None)
        self.assertFalse((self.work / "escape.json").exists())
        data["draft"]["design_spec.json"] += "\n"
        with self.assertRaisesRegex(ValueError, "摘要"):
            bundle.restore(data, self.work / "changed", None)

    def test_inputs_and_target_protected(self):
        target = self.src / "不能写入"
        original = snapshot(self.src)
        run_cli("handoff", "--draft", self.src, "--out-dir", target, expected=2)
        run_cli("handoff", "--draft", self.src, "--out-dir", self.work, expected=2)
        self.assertEqual(snapshot(self.src), original)
        (self.src / "firmware/private_driver.cpp").write_text("private code", encoding="utf8")
        result = run_cli("handoff", *self.args, expected=1)
        self.assertIn("trial-draft", str(result["failures"]))
        self.assertNotIn("private_driver", str(result))
        self.assert_discarded(self.out)

    def test_other_host_line_endings_and_pending_files_survive_reconstruction(self):
        # Model a source issued on the other platform. The original bytes and
        # approval scopes must be reproduced, even when the receiver uses CRLF.
        manifest = inventory.read_record(self.src / inventory.MANIFEST)
        findings = inventory.read_record(self.src / inventory.REVIEW)
        for name in ("firmware/board_pins.h", "BRINGUP_TEST_PLAN.md", "pre_eda.net"):
            path = self.src / name
            raw = path.read_bytes()
            path.write_bytes(next(v for v in inventory.variants(raw) if v != raw))
            digest = inventory.sha(path)
            manifest["files"][name] = digest
            findings["reviewedFiles"][name] = findings["coverage"]["reviewedFiles"][name] = digest
        save(self.src / inventory.REVIEW, findings)
        pending = {"pendingManualFiles": 2, "pendingManualIds": ["a" * 64, "c" * 64]}
        save(self.src / "rebuild.json", pending)
        manifest.update(pending)
        for key in (inventory.REVIEW, "rebuild.json"):
            manifest["files"][key] = inventory.sha(self.src / key)
        save(self.src / inventory.MANIFEST, manifest)
        expected = bench.configuration(self.src)
        self.assertNotEqual(self.config["scopeSha256"], expected["scopeSha256"])
        save(self.latest, {**self.record, "scopeSha256": expected["scopeSha256"]})
        args = handoff.parse_args(["--draft", str(self.src), "--records", str(self.latest)])
        raw, _ = bundle.collect(args, {})
        source = self.work / "sample.json"
        source.write_bytes(raw)
        received = run_cli("handoff", "--verify", source, "--out-dir", self.received)
        candidate = self.received / "candidate"
        self.assertFalse(received["design"]["handoffPassed"])
        self.assertEqual(inventory.manual_state(candidate), pending)
        self.assertEqual(bench.configuration(candidate)["scopeSha256"], expected["scopeSha256"])
        self.assertEqual(reviews.draft_checklist(candidate)["scopeSha256"],
                         reviews.draft_checklist(self.src)["scopeSha256"])
        self.assertIn("requireHandoff", received["outstanding"])

    def test_invalid_package_publishes_only_diagnostics_even_with_recomputed_internal_digest(self):
        raw, _ = bundle.collect(handoff.parse_args(list(map(str, self.args))), {})
        data = bundle.open_document(raw, None)
        data["draft"]["sch_plans/P1_plan.json"] += "\n"
        bad = self.work / "bad.json"
        bad.write_bytes(bundle.encode({"data": data, "dataSha256": bundle.digest(bundle.encode(data))}))
        result = run_cli("handoff", "--verify", bad, "--out-dir", self.received, expected=1)
        self.assertIn("P1_plan.json", str(result["failures"]))
        self.assert_discarded(self.received)
        result = run_cli("handoff", "--verify", bad, "--expected-sha256", bundle.digest(raw), expected=1)
        self.assertIn("SHA-256", str(result["failures"]))

    def test_mutations_during_recheck_never_publish(self):
        args = handoff.parse_args(list(map(str, self.args)))
        real = checks.evaluate

        def change(*params):
            real(*params)
            self.latest.write_bytes(self.latest.read_bytes() + b"\n")

        with patch.object(checks, "evaluate", change):
            result = handoff.execute(args)
        self.assertIn("发生变化", str(result["failures"]))
        self.assert_discarded(self.out)

    def evaluate(self, *, options=(), records=None, initial=None, review=None):
        args = handoff.parse_args(["--draft", str(self.src), *options])
        def texts(values):
            return [json.dumps(value) for value in values]
        data = {"review": json.dumps(self.review if review is None else review),
                "records": texts([self.record] if records is None else records),
                "baseline": texts([self.initial] if initial is None else initial),
                "policy": bundle.policy(handoff.parse_args(["--draft", str(self.src)]))}
        report = {"ok": False, "design": {"handoffPassed": True}, "failures": [], "stage": "核对", "mode": "verify"}
        with tempfile.TemporaryDirectory(dir=self.work) as temp:
            checks.evaluate(data, self.src, Path(temp), report, bundle.policy(args))
        return report

    def test_policy_distinguishes_fake_labels_missing_notes_and_absent_records(self):
        for record in (self.initial, self.record):
            record["origin"] = "measured"  # synthetic fixture for the declaration path only
        self.assertTrue(self.evaluate(options=["--strict"])["strictPassed"])
        self.review["items"]["R01"] = {"status": "NA", "note": "   "}
        result = self.evaluate(options=["--strict"])
        self.assertEqual(result["review"]["missingNotes"], ["R01"])
        self.assertTrue(result["review"]["complete"])
        self.assertFalse(result["review"]["documented"] or result["strictPassed"])
        self.review["items"]["R01"]["status"] = "FLAG"
        self.assertIn("R01", str(self.evaluate()["failures"]))
        result = self.evaluate(records=[], initial=[], options=["--expected-serials", "B01"])
        self.assertEqual(result["bench"]["missingSerials"], ["B01"])
        self.assertIn("B01", str(result["failures"]))

    def test_no_cherry_picking_or_unscoped_retest(self):
        duplicate = self.evaluate(records=[self.record, self.initial])
        self.assertEqual(duplicate["bench"]["duplicateSerials"], ["B01"])
        self.assertTrue(duplicate["failures"])
        result = self.evaluate(options=["--only", "T01"])
        self.assertIn("--only", str(result["failures"]))
        self.assertTrue(self.evaluate(options=["--only", self.rail], initial=[])["failures"])
        for key, other in (("serial", "B09"), ("origin", "unknown"), ("revision", "Rev A")):
            result = self.evaluate(initial=[{**self.initial, key: other}])
            self.assertTrue(result["failures"])
        self.assertTrue(self.evaluate(initial=[self.initial, self.initial])["failures"])
        self.assertTrue(self.evaluate(initial=[self.record])["failures"])
        self.assertTrue(self.evaluate(records=[{**self.record, "other": "unused"}])["failures"])
        self.assertTrue(self.evaluate(review={**self.review, "revision": "Rev X"})["failures"])

    def test_html_treats_identity_and_readings_as_text(self):
        bad = "</script><script>window.bad=1</script>"
        self.record["serial"] = bad
        self.record["items"][self.rail].update(value=bad)
        report = self.evaluate(initial=[])
        page = handoff_report.render(report)
        self.assertIn("&lt;/script&gt;", page)
        self.assertNotIn(bad, page)
        self.assertNotIn("private ", page)
        self.assertNotIn("https://", page)

    def test_find_distinguishes_design_from_fabrication_and_repairs(self):
        for term in ("收件重建", "发给同事的草案交接包", "工程交接 实测记录 复测", "verify design handoff", "handoff.json",
                     "交接前一起核实评审和实测", "实测与评审一起交接", "确认设计评审和板号", "严格交接", "交接工程",
                     "compare review evidence and measurements", "send draft to teammate"):
            self.assertEqual(find_tools(term, 1)[0]["subcommand"], "handoff")
        for term, expected in (("贴片交付包验收", "release"), ("复验试修目录", "draft-check"), ("实测记录", "bench-check"),
                               ("发给同事的贴片包验收", "release"), ("评审缺依据", "review-ui"), ("实测结果", "bench-check"),
                               ("review evidence", "review-ui"), ("实测计划", "testplan"), ("交付文件试修", "trial-handoff"),
                               ("发送给工厂贴片", "trial-release")):
            self.assertEqual(find_tools(term, 1)[0]["subcommand"], expected)
        for command in eda_skill.COMMANDS:
            self.assertEqual(find_tools(command, 1)[0]["subcommand"], command)


if __name__ == "__main__":
    unittest.main()
