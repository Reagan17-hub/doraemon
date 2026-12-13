"""Offline behavior checks for gate coverage, CLI routing and live-run decisions."""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import eda_invoke
import live_eda_orchestrator as live
from concept_to_spec import compile_spec
from dft_bringup_audit import audit_dft
from sch_netlist_gen import compile_plans_to_netlist
from sch_subcircuit_gen import compile_spec_to_plans


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, *args, expected=0):
        run = subprocess.run([sys.executable, str(SCRIPTS / "eda_skill.py"), *args, "--json"],
                             capture_output=True, text=True, encoding="utf-8", cwd=self.root)
        self.assertEqual(run.returncode, expected, run.stdout + run.stderr)
        return json.loads(run.stdout)

    def test_chinese_quantity_and_layers(self):
        spec = compile_spec("做5块双层板，USB供电，BOM预算72元")
        self.assertEqual(spec["mechanical_and_stackup"]["copper_layers"], 2)
        cost = spec["cost_and_sourcing"]
        self.assertEqual(cost["board_quantity"], 5)
        self.assertEqual(cost["target_single_board_bom_usd"], 10)
        self.assertEqual(compile_spec("打样5块")["cost_and_sourcing"]["target_single_board_bom_usd"], 15)

    def test_connector_assignments_require_complete_usb_geometry(self):
        spec = compile_spec("双层板，USB-C 供电的 STM32F103 温湿度计，带 OLED 显示屏和 USB 数据通信")
        for contacts, expected in [([], False), (["A6", "B6", "A7"], False),
                                   (["A6", "B6", "A7", "B7"], True), (["A6B6", "A7B7"], True)]:
            with self.subTest(contacts=contacts):
                geometry = {"parts": [{"lcsc": "C165948", "pins": [{"pinNumber": p} for p in contacts]}]}
                paths = []
                for i, plan in enumerate(compile_spec_to_plans(spec, geometry)):
                    paths.append(self.root / f"page{i}.json")
                    paths[-1].write_text(json.dumps(plan), encoding="utf-8")
                data = compile_plans_to_netlist(paths)
                channels = audit_dft(data)["debugChannels"]
                self.assertTrue(channels["SWD"]["accessible"])
                self.assertEqual(channels["USB"]["accessible"], expected)
                for net, digit in (("USB_DP", "6"), ("USB_DM", "7")):
                    pins = [p.split("-", 1)[1] for p in data["nets"][net] if p.startswith("J1-")]
                    self.assertEqual(pins, [p for p in contacts if digit in p] if expected else [])

    def test_invalid_fab_bundle_preserves_existing_files(self):
        original = self.root / "bom.csv"
        original.write_bytes(b"original")
        for name, meta in (("bad.zip", {"encoding": "base64", "data": "!!!"}),
                           ("folder/BOM.csv", {"data": "duplicate"})):
            with self.assertRaises(ValueError):
                eda_invoke.unpack_files_map({"bom.csv": {"data": "new"}, name: meta}, self.root)
            self.assertEqual(original.read_bytes(), b"original")
            self.assertEqual(list(self.root.iterdir()), [original])

    def test_find_shorthand_and_original(self):
        for args in [("find", "网表试修"), ("find", "find", "网表试修")]:
            self.assertEqual(self.cli(*args)["matches"][0]["subcommand"], "trial-netlist")
        self.assertEqual(self.cli("find", "布局重叠")["matches"][0]["subcommand"], "trial-placement")

    def test_missing_input_is_not_a_passing_gate(self):
        data = self.cli("gate", "--pnp", "missing.csv", "--write-html", "index.html", expected=1)
        self.assertFalse(data["ok"])
        self.assertIn("input_validation", data["gatesExecuted"])
        self.assertIn("pcb_layout_audit", data["gatesSkipped"])
        self.assertTrue((self.root / "index.html").is_file())

    def test_mixed_revisions_with_same_count(self):
        (self.root / "bom.csv").write_text("Designator,Quantity\nR1,1\n")
        (self.root / "pnp.csv").write_text("Designator,Mid X,Mid Y,Layer,Rotation\nR2,1,1,T,0\n")
        data = self.cli("gate", "--bom", "bom.csv", "--pnp", "pnp.csv", "--skip-online-stock", expected=1)
        sync = data["gates"]["cross_artifact_sync"]
        self.assertFalse(sync["ok"])
        self.assertEqual(sync["diffs"][0]["onlyInA"], ["R1"])
        self.assertEqual(sync["diffs"][0]["onlyInB"], ["R2"])

    def test_partial_pass(self):
        spec = SCRIPTS.parent / "examples/esp32-s3-epaper/design_spec.json"
        data = self.cli("gate", "--spec", str(spec))
        self.assertTrue(data["gates"]["power_seq_audit"]["ok"])
        self.assertTrue(data["readinessScore"]["partial"])
        self.assertIn("gerber_dfm_audit", data["gatesSkipped"])

    def test_bad_spec_reports_stage(self):
        (self.root / "bad.json").write_text("{")
        data = self.cli("pipeline", "--spec", "bad.json", "--out-dir", "draft", expected=1)
        self.assertFalse(data["ok"])
        self.assertIn("design_spec", data["failedStage"])

    def test_stale_sheets_cannot_mix_with_new_revision(self):
        old = self.root / "draft/sch_plans/P9_plan.json"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"original")
        failed = self.cli("pipeline", "--concept", "双层板", "--out-dir", "draft", expected=1)
        self.assertEqual(failed["failedStage"], "Workspace")
        self.assertEqual(old.read_bytes(), b"original")
        self.assertFalse((self.root / "draft/design_spec.json").exists())

    def test_strict_draft_distinguishes_usb_power_and_data(self):
        for usage, expected in [("仅供电", 0), ("供电并传输数据", 1)]:
            with self.subTest(usage=usage):
                draft = f"draft {expected}"
                data = self.cli("pipeline", "--concept", f"做5块双层板，USB-C {usage}的 STM32F103 温湿度计，带 OLED 显示屏",
                                "--require-connectivity", "--out-dir", draft, expected=expected)
                self.assertTrue(data["draftGenerated"])
                self.assertEqual(data["ok"], not expected)
                self.assertEqual(data["connectivityPassed"], not expected)
                self.assertEqual(data["boards"], 5)
                report = self.root / draft / "CONNECTIVITY_REVIEW.md"
                self.assertTrue(report.exists())
                if expected:
                    self.assertIn("netlist_audit", data["blockingChecks"])
                    self.assertIn("USB_DM", report.read_text(encoding="utf-8"))

    def test_doctor_disconnected(self):
        output = io.StringIO()
        with patch.object(eda_invoke, "call_cli_json", return_value=(0, {"ok": True, "value": {"connected": False}})), \
             patch.object(sys, "argv", ["invoke", "--cli-bin", "fake", "preflight", "--json"]), \
             contextlib.redirect_stdout(output):
            self.assertEqual(eda_invoke.main(), 2)
        self.assertFalse(json.loads(output.getvalue())["ok"])

    def simulate_live(self, replies, expected, stage="sch"):
        # Mock only the client boundary. Actual evidence files, exit codes and retry logic run.
        called = []
        def invoke(cmd, **kwargs):
            script = Path(cmd[cmd.index("--script") + 1]).stem
            called.append(script)
            value = replies.pop(0)
            Path(cmd[cmd.index("--save-value") + 1]).write_text(json.dumps(value))
            ok = value.get("ok", True)
            return subprocess.CompletedProcess(cmd, int(not ok), json.dumps({"ok": ok, "transportOk": True}), "")

        argv = ["live-run", "--stage", stage, "--session", "mock", "--json",
                "--max-retries", "1", "--evidence-dir", str(self.root)]
        output = io.StringIO()
        with patch.object(live.subprocess, "run", side_effect=invoke), patch.object(sys, "argv", argv), \
             contextlib.redirect_stdout(output):
            self.assertEqual(live.main(), expected)
        data = json.loads(output.getvalue())
        self.assertEqual(data, json.loads((Path(data["evidenceDir"]) / "run.json").read_text()))
        return called

    def test_heal_requires_final_recheck(self):
        bad = {"ok": False, "disconnectedIslands": ["SDA"]}
        good = {"ok": True, "disconnectedIslands": []}
        export = {"ok": True, "drc": {"passed": True}, "netlistExported": True,
                  "pageCount": 1, "pages": [{"rendered": True}]}
        scripts = self.simulate_live([bad, {"ok": True}, good, export], 0)
        self.assertEqual(scripts.count("sch_intra_module_wire_audit"), 2)
        self.assertEqual(scripts[-1], "export_sch_audit")
        scripts = self.simulate_live([bad, {"ok": True}, bad], 1)
        self.assertNotIn("export_sch_audit", scripts)

    def test_indeterminate_audit_stops_without_editing(self):
        self.assertEqual(self.simulate_live([{"ok": False}], 1), ["sch_intra_module_wire_audit"])

    def test_pcb_requires_clean_recheck_and_matching_snapshot(self):
        ok = {"ok": True}
        bad = {"ok": False, "ratlinesCount": 0, "drc": {"totalCount": 1, "passed": False}}
        clean = {"passed": True, "totalCount": 0}
        good = {"ok": True, "ratlinesCount": 0, "drc": clean}
        start = [{"ok": True, "finalState": "done"}, ok, bad, ok, ok]
        snap = {"ratlines": 0, "drc": clean, "stackup": {"copper_layers": 4}}
        export = {"ok": True, "drc": clean, "files": {name: {"data": "OK"} for name in
                  ("V1_Gerber.zip", "V1_BOM.csv", "V1_PickAndPlace.csv")}}
        calls = self.simulate_live(start + [good, snap, export], 0, "pcb")
        self.assertEqual(calls.count("audit_pcb_rules"), 2)
        self.assertEqual(calls.count("pcb_clean_drc"), 1)
        self.assertEqual(calls.count("export_fab_bundle"), 1)
        for tail in ([bad], [good, dict(snap, ratlines=1)], [good, dict(snap, stackup={})]):
            self.assertNotIn("export_fab_bundle", self.simulate_live(start + tail, 1, "pcb"))
