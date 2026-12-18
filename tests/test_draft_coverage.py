"""Exercise the actual pipeline and inject defects without changing part or pin counts."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from concept_to_spec import compile_spec
from draft_coverage import audit
from harness_gen import _extract_connectors
from project_audit import HANDOFF_FILES, draft_files, draft_status
from project_portal import requirements_panel
from sch_netlist_gen import compile_plans_to_netlist, render_protel2
from sch_subcircuit_gen import compile_spec_to_plans
from schematic_trial import pages, read_json


def geometry():
    # Synthetic unit test fixtures. Never use these as a CAD symbol library.
    return {"parts": [
        {"lcsc": "C165948", "pins": [{"pinNumber": n, "side": "right", "pinName": n}
                                    for n in "A4B9 A1B12 A5 B5 A6 A7 B6 B7".split()]},
        {"lcsc": "C2827654", "pins": [{"pinNumber": str(i), "pinName": label}
            for i, label in enumerate(["I/O1", "GND", "I/O2", "I/O2", "VBUS", "I/O1"], 1)]},
    ]}


def run_cli(*args, expected=0):
    proc = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "eda_skill.py"), *args, "--json"],
                          text=True, encoding="utf-8", capture_output=True)
    if proc.returncode != expected:
        raise AssertionError((proc.returncode, proc.stdout[-1200:], proc.stderr[-500:]))
    return json.loads(proc.stdout)


class DraftCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        cls.src = cls.base / "温湿度计 demo"
        geom = cls.base / "geom.json"
        geom.write_text(json.dumps(geometry()), encoding="utf8")
        cls.result = run_cli("pipeline", "--concept", "做5块双层板，USB-C 供电并传输数据的 STM32F103C8T6 温湿度计，带 OLED 显示屏",
                             "--parts-geom", geom, "--out-dir", cls.src, "--strict-warnings", "--require-coverage")

    def copy_draft(self):
        root = self.base / self._testMethodName
        root.mkdir()
        for name in [*read_json(self.src / "connectivity_review.json")["reviewedFiles"], "connectivity_review.json"]:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.src / name, root / name)
        return root

    def test_usb_data_and_supply_verified(self):
        self.assertTrue(self.result["connectivityPassed"] and self.result["coveragePassed"])
        report = run_cli("coverage", "--draft", self.src)
        self.assertEqual(len(report["checks"]), 8)
        self.assertEqual(report, draft_status(self.src)["coverage"])
        model = compile_plans_to_netlist(pages(self.src))
        self.assertTrue({"U1-1", "U1-9", "U1-24", "U1-36", "U1-48"} <= set(model["nets"]["3V3"]))
        self.assertIn("U1-44", model["nets"]["BOOT0"])
        parts = {c["lcsc"] for c in model["components"].values()}
        self.assertTrue({"C2909890", "C124378", "C2682774", "C2977522"} <= parts)
        self.assertFalse({"C160404", "C9002", "C883111"} & parts)
        self.assertNotIn("level_shifter", [b["template"] for p in pages(self.src) for b in read_json(p)["blocks"]])

    def test_no_silent_sensor_substitution(self):
        root = self.base / "unsupported"
        result = run_cli("pipeline", "--concept", "双层板，USB-C 仅供电的 STM32F103 BME280 温湿度计，带 OLED 显示屏",
                         "--out-dir", root, "--require-coverage", expected=1)
        self.assertTrue(result["connectivityPassed"])
        self.assertFalse(result["coveragePassed"])
        self.assertIn("Temperature & Humidity Sensor", result["missingFunctions"])
        self.assertIn("BME280", (root / "REQUIREMENTS_REVIEW.md").read_text(encoding="utf8"))
        net = (root / "pre_eda.net").read_text(encoding="utf8")
        for item in ("C2909890", "C2827654", "USB_DP", "USB_DM"):
            self.assertNotIn(item, net)

    def test_swapped_bus_in_both_schematic_and_export(self):
        root = self.copy_draft()
        sheet = next(p for p in pages(root) if "C2909890" in p.read_text(encoding="utf8"))
        plan = read_json(sheet)
        sensor = next(c["designator"] for c in plan["components"] if c["lcsc"] == "C2909890")
        pair = next(s["pins"] for s in plan["sideStubs"] if s["comp"] == sensor)
        pair[0]["net"], pair[1]["net"] = pair[1]["net"], pair[0]["net"]
        sheet.write_text(json.dumps(plan), encoding="utf8")
        (root / "pre_eda.net").write_text(render_protel2(compile_plans_to_netlist(pages(root))), encoding="utf8")
        report = audit(root)
        self.assertFalse(report["ok"])
        self.assertIn("Temperature & Humidity Sensor", report["missingFunctions"])
        self.assertIn(sensor + "-1", str(report["artifactIssues"]))
        self.assertEqual(draft_status(root)["state"], "unverified")

    def test_wrong_bom_code(self):
        root = self.copy_draft()
        path = root / "pre_eda_bom.csv"
        path.write_text(path.read_text(encoding="utf8").replace("C2909890", "C1234567"), encoding="utf8")
        report = run_cli("coverage", "--draft", root, expected=1)
        self.assertIn("C1234567", str(report["artifactIssues"]))

    def test_generated_handoff_and_report_scope(self):
        result = self.result
        self.assertEqual(set(result["matchedDeliverables"]), set(HANDOFF_FILES))
        self.assertFalse(result["handoffPassed"])
        self.assertTrue(any("OLED" in note for note in result["reviewItems"]))
        self.assertIn("交接前待确认", requirements_panel(self.src))
        self.assertIn("SWD Debug", requirements_panel(self.src))
        self.assertIn("I2C OLED Display Header", requirements_panel(self.src))
        self.assertIn("Review before handoff", (self.src / "HW_RELEASE_NOTES.md").read_text(encoding="utf-8"))
        portal = (self.src / "hardware_portal.html").read_text(encoding="utf-8")
        for name in ("PIPELINE_SUMMARY.md", "PROJECT_AUDIT_CERTIFICATE.md", "HW_RELEASE_NOTES.md"):
            self.assertIn(f"<h3>{name}</h3>", portal)
        self.assertIn(f"**Completed stages**: {result['stagesPassed']}", portal)
        self.assertIn('data-ref="U3"', portal)
        spec = read_json(self.src / "design_spec.json")
        connectors = _extract_connectors(spec, pages(self.src))
        self.assertEqual([c["designator"] for c in connectors], ["J1", "J2", "J3"])
        self.assertEqual([(p["pin"], p["net"]) for p in connectors[-1]["pins"]],
                         [("1", "GND"), ("2", "3V3"), ("3", "I2C1_SCL"), ("4", "I2C1_SDA")])
        self.assertNotIn("HDR_I2C", (self.src / "HARNESS_SPEC.md").read_text(encoding="utf-8"))
        ET.parse(self.src / "harness_pinout.svg")

    def test_portal_keeps_all_rows_and_special_characters_outside_executable_code(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            bom = root / "pre_eda_bom.csv"
            value = "</script><script>window.bad=true</script>Ω&"
            lines = ["Designator,Comment,Quantity"] + [f"R{i},电阻,1" for i in range(1, 202)]
            lines.append(f'"C1,C2",{value},2')
            bom.write_text("\n".join(lines), encoding="utf-8-sig")
            output = root / "portal.html"
            result = run_cli("portal", "--project-dir", root, "--out", output)
            self.assertEqual(result["bomRowCount"], 202)
            page = output.read_text(encoding="utf8")
            self.assertNotIn(value, page)
            self.assertNotIn('<tr class="bom-row"', page)
            payload = page.split('<script id="bom-data" type="application/json">', 1)[1].split("</script>", 1)[0]
            data = json.loads(payload)
            self.assertEqual(data["refIndex"], 0)
            self.assertEqual(len(data["rows"]), 202)
            self.assertEqual(data["rows"][-1], ["C1,C2", value, "2"])

    def test_document_drift_invalidates_old_evidence_but_not_bench_measurements(self):
        root = self.copy_draft()
        (root / "bench_test_log.csv").write_text("measured,3.31\n", encoding="utf-8")
        self.assertTrue(draft_status(root)["coverage"]["ok"])
        for name in HANDOFF_FILES:
            with self.subTest(file=name):
                path = root / name
                original = path.read_bytes()
                path.write_bytes(original + b"x")
                self.assertEqual(draft_status(root)["state"], "unverified")
                self.assertEqual(requirements_panel(root), "")
                report = audit(root)
                self.assertFalse(report["ok"])
                self.assertEqual(report["mismatchedDeliverables"], [name])
                path.write_bytes(original)
        (root / "firmware/pins_map.json").unlink()
        self.assertEqual(audit(root)["mismatchedDeliverables"], ["firmware/pins_map.json"])
        self.assertEqual(draft_status(root)["state"], "unverified")

    def test_handoff_trial_keeps_verified_copy_and_never_overwrites_source(self):
        root = self.copy_draft()
        (root / "HARNESS_SPEC.md").write_text("mixed revisions\n", encoding="utf-8")
        firmware = root / "firmware/bringup_smoke.ino"
        firmware.write_text("// <script>marker</script>\nWire.begin(7, 6);\n", encoding="utf-8")
        (root / "firmware/board_pins.h").unlink()
        log = root / "bench_test_log.csv"
        log.write_bytes(b"my measurements")
        before = draft_files(root)
        out = self.base / "试修 '输出'"
        report = run_cli("trial-handoff", "--draft", root, "--out-dir", out, "--strict-warnings")
        self.assertEqual(report["decision"], "keep")
        self.assertEqual(report, read_json(out / "trial.json"))
        changes = (out / "changes.html").read_text(encoding="utf-8")
        self.assertIn("candidate/hardware_portal.html", changes)
        self.assertIn("&lt;script&gt;marker&lt;/script&gt;", changes)
        self.assertNotIn("<script>marker</script>", changes)
        self.assertEqual(set(report["correctedFiles"]),
                         {"HARNESS_SPEC.md", "firmware/bringup_smoke.ino", "firmware/board_pins.h"})
        copy = out / "candidate"
        self.assertEqual(draft_files(copy), report["candidateFiles"])
        self.assertTrue(audit(copy)["ok"])
        self.assertTrue(report["recheck"]["coveragePassed"])
        self.assertFalse(report["recheck"]["handoffPassed"])
        self.assertEqual(report["pendingManualFiles"], 2)
        self.assertEqual(set(report["manualReview"]), {"bench_test_log.csv", "firmware/bringup_smoke.ino"})
        for name in report["manualReview"]:
            self.assertEqual((out / "preserved" / name).read_bytes(), (root / name).read_bytes())
        self.assertEqual(read_json(copy / "draft_manifest.json")["pendingManualFiles"], 2)
        received = run_cli("draft-check", "--trial", out, "--original", root)
        self.assertEqual(received["trialKind"], "handoff")
        self.assertTrue(received["recheck"]["originalCompared"])
        self.assertFalse(received["recheck"]["handoffPassed"])
        self.assertEqual(received["recheck"]["pendingManualFiles"], 2)
        log.write_bytes(b"changed after handoff")
        changed = run_cli("draft-check", "--trial", out, "--original", root, expected=1)
        self.assertTrue(changed["integrityPassed"])
        self.assertFalse(changed["recheck"]["originalCompared"])
        log.write_bytes(b"my measurements")
        self.assertIn("Wire.setSCL(PB6)", (copy / "firmware/bringup_smoke.ino").read_text(encoding="utf8"))
        summary = (copy / "PIPELINE_SUMMARY.md").read_text(encoding="utf8")
        paths = [line.removeprefix("$draft = ") for line in summary.splitlines() if line.startswith("$draft = ")]
        self.assertEqual(len(paths), 1)
        self.assertIn("''输出''", paths[0])
        self.assertTrue(paths[0].startswith("'") and paths[0].endswith("'"))
        # TEMP on hosted Windows runners may use the 8.3 alias for the same user directory.
        dest = Path(paths[0][1:-1].replace("''", "'"))
        self.assertTrue(dest.samefile(copy))
        self.assertEqual(log.read_bytes(), b"my measurements")
        self.assertEqual(draft_files(root), before)
        same = self.base / "unchanged"
        self.assertEqual(run_cli("trial-handoff", "--draft", copy, "--out-dir", same)["decision"], "unchanged")
        self.assertFalse((same / "candidate").exists())
        for bad in (root, root / "nested", out):
            refuse = run_cli("trial-handoff", "--draft", root, "--out-dir", bad, expected=2)
            self.assertEqual(refuse["decision"], "discard")
        self.assertEqual(draft_files(root), before)

    def test_handoff_policy_rejects_pending_items_and_publishes_only_report(self):
        root = self.copy_draft()
        (root / "BUS_ADDRESS_MAP.md").unlink()
        out = self.base / "strict"
        result = run_cli("trial-handoff", "--draft", root, "--out-dir", out, "--require-handoff", expected=1)
        self.assertEqual(result["decision"], "discard")
        self.assertEqual(result["recheck"]["failedStage"], "Draft handoff")
        self.assertIn("OLED", str(result["recheck"]["reviewItems"]))
        self.assertEqual([p.name for p in out.iterdir()], ["trial.json"])

    def test_initial_generation_protects_bench_logs_and_user_firmware(self):
        for index, name in enumerate(("bench_test_log.csv", "firmware/src/main.cpp")):
            root = self.base / f"existing-{index}"
            path = root / name
            path.parent.mkdir(parents=True)
            path.write_bytes(b"my data")
            result = run_cli("pipeline", "--concept", "STM32F103", "--out-dir", root, expected=1)
            self.assertEqual(result["failedStage"], "Workspace")
            self.assertEqual(path.read_bytes(), b"my data")
            self.assertFalse((root / "design_spec.json").exists())

    def test_confirmed_data_fixture_passes_strict_handoff(self):
        output = self.base / "confirmed"
        result = run_cli("pipeline", "--concept",
                         "做5块 60x40 mm 四层板，USB-C 供电并传输数据的 STM32F103C8T6 温湿度计，SHT40 和 SSD1306 OLED 地址 0x3D",
                         "--parts-geom", self.base / "geom.json", "--out-dir", output, "--require-handoff",
                         "--rev", "Rev B")
        self.assertEqual(result["revision"], "Rev B")
        self.assertEqual(read_json(output / "design_spec.json")["project"]["revision"], "Rev B")
        for name in ("PIPELINE_SUMMARY.md", "HW_RELEASE_NOTES.md", "hardware_portal.html", "design_review_checklist.html"):
            self.assertIn("Rev B", (output / name).read_text(encoding="utf8"))
        relabelled = run_cli("pipeline", "--from-draft", output, "--rev", "Rev C",
                             "--out-dir", self.base / "rename-only", expected=1)
        self.assertIn("project.revision", relabelled["error"])
        self.assertTrue(result["handoffPassed"] and result["coveragePassed"] and result["connectivityPassed"])
        self.assertEqual(result["reviewItems"], [])
        self.assertIn("0x3D", requirements_panel(output))
        self.assertIn("ENABLE_CDC", (output / "firmware/platformio.ini").read_text(encoding="utf8"))
        self.assertEqual(audit(output), draft_status(output)["coverage"])
        # A later repair must inherit this strict handoff without repeating the switch.
        (output / "pre_eda.net").unlink()
        (output / "harness_pinout.svg").unlink()
        repaired = run_cli("trial-draft", "--draft", output, "--out-dir", self.base / "strict-repair", "--no-move")
        self.assertTrue(repaired["policy"]["requireHandoff"] and repaired["handoffPassed"])
        self.assertEqual(repaired["decision"], "keep")
        self.assertIn("Rev B", (self.base / "strict-repair/candidate/HW_RELEASE_NOTES.md").read_text(encoding="utf8"))
        self.assertTrue(run_cli("draft-check", "--trial", self.base / "strict-repair")["ok"])
        log = output / "bench_test_log.csv"
        log.write_bytes(b"recorded by operator")
        blocked = run_cli("trial-draft", "--draft", output, "--out-dir", self.base / "strict-custom", expected=1)
        self.assertTrue(blocked["recheck"]["handoffPassed"])
        self.assertFalse(blocked["handoffPassed"])
        self.assertNotIn("candidate", blocked)
        self.assertEqual(log.read_bytes(), b"recorded by operator")

    def test_direct_rebuild_and_handoff_cannot_drop_operator_files_and_pass(self):
        source = self.base / "measured-input"
        approved = run_cli("pipeline", "--concept",
                           "四层 USB-C 供电并传输数据 STM32F103C8T6 温湿度计，SHT40 和 SSD1306 OLED 地址 0x3D",
                           "--parts-geom", self.base / "geom.json", "--out-dir", source, "--require-handoff")
        self.assertTrue(approved["handoffPassed"])
        edits = {"bench_test_log.csv": b"TP5,2.85V", "firmware/custom.cpp": b"// user code",
                 "firmware/board_pins.h": b"// manual pin assignments"}
        for name, content in edits.items():
            (source / name).write_bytes(content)
        target = self.base / "rebuild-blocked"
        direct = run_cli("pipeline", "--from-draft", source, "--out-dir", target, expected=1)
        self.assertTrue(direct["coveragePassed"] and direct["connectivityPassed"])
        self.assertFalse(direct["handoffPassed"])
        self.assertEqual(direct["pendingManualFiles"], len(edits))
        self.assertEqual(direct["localManualFiles"], sorted(edits))
        self.assertIn("原工程", direct["error"])
        self.assertIn("保留在原工程", (target / "PIPELINE_SUMMARY.md").read_text(encoding="utf-8"))
        self.assertNotIn("custom.cpp", (target / "rebuild.json").read_text(encoding="utf-8"))
        blocked = self.base / "handoff-blocked"
        handoff = run_cli("trial-handoff", "--draft", source, "--out-dir", blocked, expected=1)
        self.assertEqual(handoff["decision"], "discard")
        self.assertFalse(handoff["handoffPassed"])
        self.assertEqual(handoff["pendingManualFiles"], 3)
        self.assertEqual([p.name for p in blocked.iterdir()], ["trial.json"])
        for name, content in edits.items():
            self.assertEqual((source / name).read_bytes(), content)

    def test_legacy_review_can_already_contain_the_hash_of_handwritten_firmware(self):
        root = self.copy_draft()
        name = "firmware/bringup_smoke.ino"
        firmware = root / name
        original = firmware.read_bytes() + b"\n// board-specific setup\n"
        firmware.write_bytes(original)
        # The original review records the edited bytes. A rebuild cannot reproduce them.
        path = root / "connectivity_review.json"
        review = read_json(path)
        for section in (review, review["coverage"]):
            section["reviewedFiles"] = draft_files(root)
        path.write_text(json.dumps(review, ensure_ascii=False), encoding="utf-8")
        out = self.base / "already-reviewed"
        trial = run_cli("trial-handoff", "--draft", root, "--out-dir", out)
        self.assertEqual(trial["decision"], "keep")
        self.assertEqual(trial["pendingManualFiles"], 1)
        self.assertFalse(trial["handoffPassed"])
        self.assertEqual((out / "preserved" / name).read_bytes(), original)
        self.assertNotEqual((out / "candidate" / name).read_bytes(), original)
        self.assertEqual(firmware.read_bytes(), original)

    def test_mechanical_locks_drift_and_collisions_block_independent_coverage(self):
        root = self.copy_draft()
        path = root / "pcb_placement_plan.json"
        plan = read_json(path)
        anchor = next(c for c in plan["placements"] if c["designator"] == "J1")
        for key, value in (("rotation", 90), ("lock", False), ("x_mm", 42.5), ("y_mm", 80)):
            old = anchor[key]
            anchor[key] = value
            path.write_text(json.dumps(plan), encoding="utf8")
            review = audit(root)
            self.assertFalse(review["ok"])
            self.assertIn("J1", str(review["artifactIssues"]))
            anchor[key] = old
        report = run_cli("pipeline", "--from-draft", root, "--out-dir", self.base / "unsafe-replay",
                         "--require-coverage", expected=1)
        self.assertIn("J1", report["error"])
        out = self.base / "rejected"
        result = run_cli("trial-handoff", "--draft", root, "--out-dir", out, expected=1)
        self.assertEqual(result["decision"], "discard")
        self.assertFalse((out / "candidate").exists())
        part = next(p for p in plan["placements"] if not p["lock"])
        part.update(x_mm=anchor["x_mm"], y_mm=anchor["y_mm"], layer=anchor["layer"])
        path.write_text(json.dumps(plan), encoding="utf8")
        self.assertIn("同面器件重叠", str(audit(root)["artifactIssues"]))
        plan["board"]["width_mm"] += 1
        plan["mounting_holes"] = [{"x_mm": 9, "y_mm": 9}]
        path.write_text(json.dumps(plan), encoding="utf8")
        issues = str(audit(root)["artifactIssues"])
        self.assertIn("width_mm", issues)
        self.assertIn("安装孔", issues)

    def test_same_count_wrong_export(self):
        path = self.copy_draft() / "pre_eda.net"
        text = path.read_text(encoding="utf8")
        for source, target in [("U1-42", "U1-41"), ("C2682774", "C9002")]:
            path.write_text(text.replace(source, target), encoding="utf8")
            self.assertTrue(audit(path.parent)["artifactIssues"])

    def test_explicit_exclusions_and_unsupported_profiles(self):
        spec = compile_spec("STM32F103，温湿度计，不要 OLED 和蜂鸣器、按键")
        self.assertEqual(len(spec["functional_blocks"]), 2)
        for concept in ("STM32F407", "RP2350", "STM32F103 8层板", "STM32F103 独立VBAT"):
            with self.subTest(concept=concept), self.assertRaises(ValueError):
                compile_spec(concept)

    def test_inconsistent_protection_and_component_values(self):
        spec = compile_spec("STM32F103 USB-C data")
        geom = geometry()
        geom["parts"][1]["pins"][1]["pinName"] = "VBUS"
        with self.assertRaisesRegex(ValueError, "expected GND"):
            compile_spec_to_plans(spec, geom)
        spec["crystals"][0]["freq_mhz"] = 16
        with self.assertRaisesRegex(ValueError, "HSE"):
            compile_spec_to_plans(spec)
        spec["crystals"][0]["freq_mhz"] = 8
        spec["power_budget"]["protection"]["hold_ma"] = 975
        with self.assertRaisesRegex(ValueError, "PPTC"):
            compile_spec_to_plans(spec)
