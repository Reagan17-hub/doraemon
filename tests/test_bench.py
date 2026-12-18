"""Bench checks must distinguish a matching plan, an observation, and a human decision."""
import copy
from contextlib import redirect_stdout
import csv
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import bench_check
import bench_trial
import draft_inventory as inventory
from draft_support import bench_records as bench
from skill_router import find_tools


def run(*args, code=0):
    result = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "eda_skill.py"), *args, "--json"],
                            text=True, capture_output=True, encoding="utf-8")
    if result.returncode != code or result.stderr:
        raise AssertionError((result.returncode, result.stderr[-800:], result.stdout[:800]))
    return json.loads(result.stdout)


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def csv_text(rows, delimiter=","):
    stream = io.StringIO(newline="")
    csv.writer(stream, delimiter=delimiter).writerows(rows)
    return stream.getvalue()


class BenchChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name)
        cls.draft = cls.root / "样板 Rev B"
        cls.generated = run("pipeline", "--concept",
                            "双层 USB-C 仅供电 STM32F103C8T6 温湿度计，SHT40，外接 I²C SSD1306 OLED 地址0x3D",
                            "--rev", "Rev B", "--out-dir", cls.draft, "--portable", "--require-coverage")
        cls.config, cls.manifest = bench_check.load_draft(cls.draft)
        cls.log = cls.draft / "bench_test_log.csv"

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.record = bench.blank_record(self.config)
        self.record.update(operator="模拟记录", serial="S-001")
        for step in self.config["steps"]:
            unit = step["unit"]
            value = {"bool": "PASS", "Ohm": "2.1 kΩ", "degC": "35 ℃", "V / ACK": "3.30 V @ 0x44,0x3D"}.get(
                unit, step["target_min"])
            self.record["items"][step["step_id"]].update(value=value, verdict="PASS", note="合成数据，仅用于测试")
        self.rail = next(s for s in self.config["steps"] if "Rail Voltage 3V3" in s["item"])
        self.scan = next(s for s in self.config["steps"] if s["unit"] == "V / ACK")
        self.start = self.work / "初测.json"
        self.end = self.work / "复测.json"
        self.output = self.work / "trial"

    def check(self, path, *args, code=0):
        return run("bench-check", "--draft", self.draft, "--record", path, *args, code=code)

    def trial(self, *args, code=0):
        source = (self.start.read_bytes(), self.end.read_bytes())
        result = run("trial-retest", "--draft", self.draft, "--baseline", self.start, "--record", self.end,
                     "--out-dir", self.output, *args, code=code)
        self.assertEqual(source, (self.start.read_bytes(), self.end.read_bytes()))
        if code != 2:
            self.assertEqual(result, inventory.read_record(self.output / "trial.json"))
            if result["decision"] != "keep":
                self.assertEqual({p.name for p in self.output.iterdir()}, {"trial.json", "changes.html"})
                self.assertNotIn("candidateSha256", result)
        return result

    def test_portal_worksheet_scopes_the_design_and_starts_empty(self):
        page = Path(self.generated["artifacts"]["benchHtml"])
        self.assertIn(page.name, (self.draft / "hardware_portal.html").read_text(encoding="utf-8"))
        self.assertEqual(inventory.recorded(self.draft)[1][page.name], inventory.sha(page))
        data = json.loads(re.search(r'id="bench-data">(.*?)</script>', page.read_text(encoding="utf-8"), re.S)[1])
        self.assertIsNone(data["record"])
        self.assertEqual(data["config"]["scopeSha256"], self.config["scopeSha256"])
        self.assertEqual(data["config"]["revision"], "Rev B")
        result = self.check(self.log, "--require-complete", code=1)
        self.assertFalse(result["scopeBound"])
        self.assertEqual(result["counts"]["OPEN"], len(self.config["steps"]))
        write(self.start, self.record)
        verified = self.check(self.start, "--require-complete", "--expected-sha256", self.manifest.upper())
        self.assertTrue(verified["complete"])
        self.assertFalse(self.generated["handoffPassed"])  # Independent design review still applies.
        self.check(self.start, "--expected-record-sha256", "0" * 64, code=2)
        self.check(self.start, "--expected-sha256", "0" * 64, code=2)

    def test_csv_row_order_bom_multiline_notes_and_escaped_output(self):
        rows = list(csv.reader(io.StringIO(self.log.read_text(encoding="utf-8"))))
        rows[1][6:9] = ["0", "通过", '两行，"示例"\n</script><script>malformed()</script>']
        rows[2][6:8] = ["2 kΩ", "PASS"]
        rows[-1][6:9] = ["29°C", "PASS", "核对记录 001"]
        sample = self.work / "实测.csv"
        page = self.work / "new.html"
        sample.write_text(csv_text([rows[0], *reversed(rows[1:])], ";"), encoding="utf-8-sig", newline="")
        result = self.check(sample, "--out-html", page)
        self.assertEqual(result["rows"][0]["note"], rows[1][-1])
        self.assertEqual(result["rows"][1]["status"], "REVIEW")
        self.assertEqual(result["rows"][-1]["status"], "PASS")
        self.assertFalse(result["scopeBound"] or result["complete"])
        original = page.read_text(encoding="utf-8")
        self.assertNotIn("<script>malformed()", original)
        self.check(sample, "--out-html", page, code=2)
        self.assertEqual(page.read_text(encoding="utf-8"), original)
        self.check(sample, "--out-html", self.draft / "added.html", code=2)
        self.assertFalse((self.draft / "added.html").exists())

    def test_csv_target_unit_or_id_tampering_is_not_a_measurement(self):
        rows = list(csv.reader(io.StringIO(self.log.read_text(encoding="utf-8"))))
        for field, bad in ((0, rows[2][0]), (1, "3-Digital"), (2, "replacement"), (3, "-10"), (4, "99"), (5, "V")):
            changed = copy.deepcopy(rows)
            changed[1][field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                bench.from_csv(self.config, csv_text(changed))
        for changed in (rows[:-1], rows + [rows[1]], [rows[0][:-1], *rows[1:]]):
            with self.assertRaises(ValueError):
                bench.from_csv(self.config, csv_text(changed))

    def test_readings_do_not_trust_a_pass_label(self):
        for step, value, expected in [
            (self.rail, "3300 mV", "PASS"), (self.rail, "3.20 V", "PASS"), (self.rail, "3.4", "PASS"),
            (self.rail, "2.85 V", "FAIL"), (self.rail, "3.400001", "FAIL"),
            (self.rail, "3.30 A", "INVALID"), (self.rail, "NaN", "INVALID"), (self.rail, "Inf", "INVALID"),
            (self.rail, "", "INVALID"), (self.rail, "=3.3", "INVALID"),
            (self.scan, "3300mV @ 0x44 0x3d", "PASS"), (self.scan, "3.3V @ 0x44", "FAIL"),
            (self.scan, "3.3 @ 0x88 0x44", "INVALID"), (self.scan, "3.3", "REVIEW"),
            (self.scan, "3.3 @ NONE", "FAIL"), (self.scan, "3.30 V @ 无应答", "FAIL"),
            (self.scan, "3.3 @ 0x44 0x3D 0x22", "REVIEW"), (self.scan, "3.3 @ 0x44 0x44", "INVALID"),
        ]:
            with self.subTest(value=value):
                result = bench.assess(step, {"value": value, "verdict": "PASS", "note": ""})
                self.assertEqual(result["status"], expected)
        for verdict, status in (("FAIL", "FAIL"), ("", "REVIEW"), ("REVIEW", "REVIEW")):
            row = bench.assess(self.rail, {"value": "3.3", "verdict": verdict, "note": ""})
            self.assertEqual(row["status"], status)
        current = next(s for s in self.config["steps"] if s["unit"] == "mA")
        for value in ("35 mA", "0.035A", "35000µA", "35000uA"):
            self.assertEqual(bench.assess(current, {"value": value, "verdict": "PASS", "note": ""})["status"], "PASS")
        temp = next(s for s in self.config["steps"] if s["unit"] == "degC")
        self.assertEqual(bench.assess(temp, {"value": "28°C", "verdict": "PASS", "note": temp["notes"]})["status"], "REVIEW")

    def test_wrong_design_changed_files_and_duplicate_record_fields(self):
        for key, value in (("revision", "Rev C"), ("project", "Different"), ("scopeSha256", "0" * 64)):
            with self.assertRaises(ValueError):
                bench.validate_record(self.config, {**self.record, key: value})
        self.start.write_text('{"items":{}, "items":{}}', encoding="utf-8")
        self.assertIn("Duplicate", self.check(self.start, code=2)["error"])
        board = shutil.copytree(self.draft, self.work / "stale")
        (board / "pcb_placement_plan.json").write_bytes(b"other layout")
        self.assertIn("pcb_placement", run("bench-check", "--draft", board, code=2)["error"])

    def test_retest_reopens_the_exact_candidate_and_enforces_scope(self):
        first = copy.deepcopy(self.record)
        rail = self.rail["step_id"]
        scan = self.scan["step_id"]
        first["items"][rail]["value"] = "2.85 V"
        first["items"][scan]["value"] = "3.3 V @ 0x44"
        first["items"][scan]["note"] = "<script>private()</script>"
        write(self.start, first)
        write(self.end, self.record)
        result = self.check(self.start, code=1)
        self.assertEqual(result["counts"]["FAIL"], 2)
        self.assertEqual(next(r for r in result["rows"] if r["id"] == scan)["missingAddresses"], ["0x3D"])
        saved = self.trial("--only", rail, scan, "--require-complete", "--expected-baseline-sha256", result["recordSha256"])
        self.assertEqual(saved["decision"], "keep")
        self.assertEqual(saved["resolved"], [rail, scan])
        comparison = (self.output / "changes.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>private()", comparison)
        self.assertIn("初测 · 人工通过", comparison)
        self.assertIn('class="FAIL"', comparison)
        self.assertIn(self.scan["zh"], comparison)
        self.assertIn('href="candidate.json"', comparison)
        candidate = self.output / "candidate.json"
        self.assertEqual(candidate.read_bytes(), self.end.read_bytes())
        self.assertTrue(self.check(candidate, "--expected-record-sha256", saved["candidateSha256"])["complete"])
        self.trial(code=2)
        self.assertEqual(candidate.read_bytes(), self.end.read_bytes())
        self.output = self.work / "limited"
        self.assertIn("--only", self.trial("--only", rail, code=1)["reason"])

    def test_recipient_replays_claims_and_applies_their_own_scope_without_writing(self):
        rail, scan = self.rail["step_id"], self.scan["step_id"]
        first = copy.deepcopy(self.record)
        first["items"][rail]["value"] = "2.85"
        first["items"][scan]["value"] = "3.3 V @ 0x44"
        write(self.start, first)
        write(self.end, self.record)
        receipt = self.trial("--only", rail, scan, "--expected-serial", "S-001")
        cmd = ("trial-retest", "--draft", self.draft, "--baseline", self.start, "--verify", self.output)
        files = inventory.trial_files(self.output)
        checked = run(*cmd, "--record", self.end, "--expected-trial-sha256", files["trial.json"], "--require-complete")
        self.assertTrue(checked["verified"] and checked["recordCompared"])
        self.assertEqual(checked["candidateSha256"], receipt["candidateSha256"])
        self.assertEqual(checked["resolved"], [rail, scan])
        narrower = run(*cmd, "--only", scan, code=1)
        self.assertTrue(narrower["verified"])
        self.assertEqual((narrower["recordedDecision"], narrower["decision"]), ("keep", "discard"))
        mismatch = run(*cmd, "--expected-serial", "S-002", code=1)
        self.assertTrue(mismatch["verified"])
        self.assertIn("指定的实物板号", mismatch["failures"][0])
        self.assertFalse(run(*cmd, "--record", self.start, code=1)["verified"])
        self.assertFalse(run(*cmd, "--expected-trial-sha256", "f"*64, code=1)["verified"])
        self.assertEqual(files, inventory.trial_files(self.output))
        for name in ("changes.html", "candidate.json", "trial.json"):
            path = self.output / name
            original = path.read_bytes()
            if name == "trial.json":
                write(path, dict(receipt, resolved=[scan]))
            else:
                path.write_bytes(original + b" ")
            self.assertFalse(run(*cmd, code=1)["verified"], name)
            path.write_bytes(original)
        (self.output / "unlisted.txt").write_bytes(b"unexpected")
        self.assertFalse(run(*cmd, code=1)["verified"])
        self.output = self.work / "wrong-board"
        self.assertEqual(self.trial("--expected-serial", "S-002", code=1)["decision"], "discard")

    def test_partial_retest_keeps_pending_and_rejects_regression_or_wrong_serial(self):
        rail = self.rail["step_id"]
        scan = self.scan["step_id"]
        self.record["items"][scan]["value"] = "3.30 @ 0x44"
        first = copy.deepcopy(self.record)
        first["items"][rail]["value"] = "2.85"
        write(self.start, first)
        write(self.end, self.record)
        result = self.trial("--only", rail)
        self.assertFalse(result["complete"])
        self.assertEqual(result["remaining"], [scan])
        self.output = self.work / "strict"
        self.assertEqual(self.trial("--require-complete", code=1)["decision"], "discard")
        self.output = self.work / "wrong"
        write(self.end, {**self.record, "serial": "S-009"})
        self.assertIn("板号", self.trial(code=1)["reason"])
        self.output = self.work / "regression"
        self.record["items"]["T01"]["value"] = "2"
        write(self.end, self.record)
        self.assertIn("T01", self.trial(code=1)["reason"])

    def test_retest_cannot_turn_a_failure_green_by_only_relabeling_or_rescaling(self):
        item = self.record["items"][self.rail["step_id"]]
        item.update(value="3.3V", verdict="FAIL")
        write(self.start, self.record)
        write(self.end, self.record)
        self.assertEqual(self.trial()["decision"], "unchanged")
        item.update(value="3300mV", verdict="PASS")
        write(self.end, self.record)
        self.output = self.work / "changed"
        self.assertIn("复测依据", self.trial(code=1)["reason"])

    def test_candidate_corrupted_before_readback_only_publishes_diagnostics(self):
        first = copy.deepcopy(self.record)
        first["items"][self.rail["step_id"]]["value"] = "2.85 V"
        write(self.start, first)
        write(self.end, self.record)
        copy_file = bench_trial.copy_checked

        def corrupt(source, dest, expected):
            copy_file(source, dest, expected)
            dest.write_bytes(dest.read_bytes() + b" ")

        argv = ["trial-retest", "--draft", str(self.draft), "--baseline", str(self.start),
                "--record", str(self.end), "--out-dir", str(self.output), "--json"]
        console = io.StringIO()
        with patch.object(bench_trial, "copy_checked", corrupt), patch.object(sys, "argv", argv), redirect_stdout(console):
            self.assertEqual(bench_trial.main(), 1)
        result = json.loads(console.getvalue())
        self.assertEqual(result["decision"], "discard")
        self.assertIn("SHA-256", result["reason"])
        self.assertNotIn("candidateSha256", result)
        self.assertEqual({p.name for p in self.output.iterdir()}, {"trial.json", "changes.html"})
        self.assertEqual(inventory.read_record(self.start), first)
        self.assertEqual(inventory.read_record(self.end), self.record)

    def test_testplan_does_not_truncate_existing_readings(self):
        data = self.work / "log.csv"
        data.write_bytes(b"operator readings")
        report = self.work / "plan.md"
        run("testplan", "--spec", self.draft / "design_spec.json", "--out-md", report, "--out-csv", data, code=1)
        self.assertEqual(data.read_bytes(), b"operator readings")
        self.assertFalse(report.exists())

    def test_preserved_csv_is_read_only_after_receipt_verification(self):
        draft = shutil.copytree(self.draft, self.work / "src")
        log = draft / self.log.name
        rows = list(csv.reader(io.StringIO(log.read_text(encoding="utf-8"))))
        rows[1][6:8] = ["1", "PASS"]
        log.write_text(csv_text(rows), encoding="utf-8", newline="")
        run("trial-draft", "--draft", draft, "--no-move", "--out-dir", self.output)
        result = run("bench-check", "--trial", self.output, code=1)
        self.assertEqual(result["recordSha256"], inventory.sha(log))
        self.assertEqual(result["counts"]["FAIL"], 1)
        (self.output / "preserved" / log.name).write_bytes(self.log.read_bytes())
        self.assertIn(log.name, run("bench-check", "--trial", self.output, code=2)["error"])
        (draft / "HARNESS_SPEC.md").write_bytes(b"out of date")
        out = self.work / "handoff"
        run("trial-handoff", "--draft", draft, "--out-dir", out)
        checked = run("draft-check", "--trial", out)
        result = run("bench-check", "--trial", out, "--expected-trial-sha256", checked["trialSha256"], code=1)
        self.assertEqual(result["recordSha256"], inventory.sha(log))
        self.assertEqual(result["counts"]["FAIL"], 1)
        (out / "preserved" / log.name).write_bytes(self.log.read_bytes())
        self.assertIn(log.name, run("bench-check", "--trial", out, code=2)["error"])

    @unittest.skipUnless(shutil.which("node"), "Node is needed to exercise the offline form")
    def test_browser_and_cli_agree_on_status_for_all_generated_steps(self):
        # Run the actual offline form's pure functions, including its CSV and JSON import paths.
        page = bench_check.render_html(self.config)
        script = page[page.index("const numberPattern"):page.index("function phaseLink")]
        script += page[page.index("function readCsv"):page.index("function canReplace")]
        values = ["", "0", "1", "0.5", "-1", ".5", "NaN", "3.4", "3.400001", "3200mV", "3.3V",
                  "35 °C", "20℃", "2.2kΩ", "44.4mA", "0.035 A", "3uA", "4 MA", "3.30 @ 0x44,0x3D",
                  "3.2 V @ 0x44", "3.3V @ 无应答", "3.3V @ 0x3D 0x44 0x7f", "3.3V @ 0x44 0x44",
                  "3.3V @ 0x80", "1e10", "PASS", "FAIL", "通过", "不通过", "=1+1"]
        items = [{"value": value, "note": note, "verdict": verdict} for value in values
                 for verdict in ("", "PASS", "FAIL", "REVIEW") for note in ("", "已记录实际判据")]
        expected = [[bench.assess(s, i)["status"] for i in items] for s in self.config["steps"]]
        rows = list(csv.reader(io.StringIO(self.log.read_text(encoding="utf-8"))))
        rows[1][-3:] = ["0", "通过", 'a,"b"\n第二行']
        samples = [csv_text([rows[0], *reversed(rows[1:])], sep) for sep in (",", ";", "\t")]
        payload = {"cfg": self.config, "items": items, "samples": samples}
        body = "const {cfg,items,samples}=JSON.parse(require('node:fs').readFileSync(0,'utf8'));\n" + script + r"""
const csv = samples.map(readCsv);
for (const data of csv) validate(parseJson(JSON.stringify(data)));
require('node:assert').throws(()=>parseJson('{"x":1,"\\u0078":2}'));
console.log(JSON.stringify({csv,status:cfg.steps.map(s=>items.map(i=>evaluate(s,i)[0]))}));
"""
        program = self.work / "evaluate.cjs"
        program.write_text(body, encoding="utf-8")
        proc = subprocess.run(["node", str(program)], input=json.dumps(payload), text=True,
                              capture_output=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        actual = json.loads(proc.stdout)
        self.assertEqual(actual["csv"], [bench.from_csv(self.config, sample) for sample in samples])
        self.assertEqual(actual["status"], expected)

    def test_batch_finds_common_faults_and_enforces_roster_and_complete(self):
        folder = self.work / "样板"
        folder.mkdir()
        ids = ["B-100", "B-101", "B-102", "B-103"]
        rail = self.rail["step_id"]
        scan = self.scan["step_id"]
        for n, serial in enumerate(ids):
            board = copy.deepcopy(self.record)
            board.update(serial=serial, operator="private operator")
            if n < 2:
                board["items"][rail]["value"] = "2.85 V"
            if n == 1:
                board["items"][scan]["value"] = "3.3 V @ 0x44"
            if n == 2:
                board["items"][scan]["value"] = "3.3 V"
                board["items"][scan]["note"] = "private data"
            write(folder / f"{serial}.json", board)
        html = self.work / "核对.html"
        cmd = ("bench-check", "--draft", self.draft, "--records", folder, "--expected-serials", *ids)
        result = run(*cmd, "--out-html", html, code=1)
        self.assertEqual((result["boardCount"], result["completeCount"]), (4, 1))
        self.assertEqual(result["hotspots"][0]["problems"], ids[:2])
        self.assertEqual(result["hotspots"][1]["pending"], [ids[2]])
        page = html.read_text(encoding="utf-8")
        self.assertNotIn("private", page)
        self.assertIn("缺少应答 0x3D", page)
        self.assertIn('href="#b1"', page)
        for serial in ids[:2]:
            write(folder / f"{serial}.json", dict(self.record, serial=serial))
        self.assertFalse(run(*cmd)["complete"])
        self.assertFalse(run(*cmd, "--require-complete", code=1)["ok"])
        write(folder / f"{ids[2]}.json", dict(self.record, serial=ids[2]))
        self.assertTrue(run(*cmd, "--require-complete")["complete"])
        self.assertIn("已存在", run(*cmd, "--out-html", html, code=2)["error"])
        self.assertIn("板号", self.check(folder / "B-100.json", "--expected-serials", "B-101", code=2)["error"])

    def test_batch_never_selects_the_best_duplicate_or_counts_unidentified_records(self):
        write(self.start, self.record)
        write(self.end, dict(self.record, serial=" S-001 "))
        bad = self.work / "other.json"
        unverified = self.work / "blank.json"
        extra = self.work / "unexpected.json"
        write(bad, dict(self.record, revision="Rev A", serial="S-002"))
        write(unverified, dict(self.record, serial=""))
        write(extra, dict(self.record, serial="S-003<script>alert(1)</script>"))
        page = self.work / "batch.html"
        cmd = ("bench-check", "--draft", self.draft, "--records", self.start, self.end,
               self.log, bad, unverified, extra, "--expected-serials", "S-001", "S-002")
        result = run(*cmd, "--out-html", page, code=1)
        self.assertFalse(result["complete"])
        self.assertEqual((result["boardCount"], result["submitted"], len(result["excluded"])), (0, 6, 6))
        self.assertEqual(result["duplicateSerials"], ["S-001"])
        self.assertEqual(result["missingSerials"], ["S-002"])
        self.assertEqual(len(result["unexpectedSerials"]), 1)
        self.assertNotIn("<script>", page.read_text(encoding="utf-8"))
        self.assertIn("重复", run(*cmd, "S-001", code=2)["error"])
        self.assertIn("单份", run(*cmd, "--expected-record-sha256", "0"*64, code=2)["error"])

    def test_real_measurement_policy_is_independent_of_reading_completeness(self):
        old_format = dict(self.record)
        old_format.pop("origin")
        for origin in (None, "simulated"):
            write(self.start, dict(self.record, origin=origin) if origin else old_format)
            confirmed = self.check(self.start, "--require-complete")
            self.assertEqual(confirmed["origin"], origin or "unknown")
            self.assertTrue(confirmed["complete"])
            blocked = self.check(self.start, "--require-measured", code=1)
            self.assertFalse(blocked["ok"])
            self.assertTrue(blocked["policyFailures"])
        write(self.start, dict(self.record, origin="measured"))
        self.assertTrue(self.check(self.start, "--require-measured")["ok"])
        write(self.end, dict(self.record, origin="simulated", serial="S-002"))
        result = run("bench-check", "--draft", self.draft, "--records", self.start, self.end, code=1)
        self.assertEqual(result["origin"], "mixed")
        self.assertEqual(result["originCounts"], {"measured": 1, "simulated": 1})
        self.assertFalse(result["complete"])
        write(self.end, dict(self.record, origin="not-specified"))
        self.assertIn("来源", self.check(self.end, code=2)["error"])

    def test_retest_cannot_relabel_mock_records_as_measured(self):
        first = copy.deepcopy(self.record)
        first["items"][self.rail["step_id"]]["value"] = "2.85 V"
        for initial, updated, flags, code in (
                ("simulated", "measured", [], 1), ("simulated", "simulated", ["--require-measured"], 1),
                ("measured", "measured", ["--require-measured"], 0)):
            write(self.start, dict(first, origin=initial))
            write(self.end, dict(self.record, origin=updated))
            self.output = self.work / (initial + "-" + updated)
            report = self.trial(*flags, code=code)
            self.assertEqual(report["decision"], "keep" if code == 0 else "discard")
            self.assertEqual((report["beforeOrigin"], report["afterOrigin"]), (initial, updated))

    def test_finds_measurements_and_retests(self):
        for phrase in ("实测记录", "核对上电测试表", "check bench readings", "恢复 bench_test_log.csv",
                       "板号重复", "批量实测", "测量记录", "核对实测 CSV", "bench results"):
            self.assertEqual(find_tools(phrase, 1)[0]["subcommand"], "bench-check")
        for phrase in ("对比初测和复测", "更新复测记录", "compare bench retest", "比较两次测试记录", "compare measurements"):
            self.assertEqual(find_tools(phrase, 1)[0]["subcommand"], "trial-retest")
        for phrase in ("生成上电测试表", "测试计划", "bringup plan"):
            self.assertEqual(find_tools(phrase, 1)[0]["subcommand"], "testplan")
        self.assertNotEqual(find_tools("复测网表", 1)[0]["subcommand"], "trial-retest")


if __name__ == "__main__":
    unittest.main()
