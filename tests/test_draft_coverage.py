"""Exercise the actual pipeline and inject defects without changing part or pin counts."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from concept_to_spec import compile_spec
from draft_coverage import audit
from project_audit import draft_status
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
