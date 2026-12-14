"""Editable trial and full rebuild, starting with a generated two-page draft."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from concept_to_spec import compile_spec
from pcb_place_planner import _load_parts_and_nets, plan_placement
from sch_netlist_gen import compile_plans_to_netlist, render_protel2
from sch_subcircuit_gen import compile_spec_to_plans
from project_audit import draft_status
from project_portal import review_panel


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class SchematicTrial(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "双页草案"
        self.pages = self.src / "sch_plans"
        self.pages.mkdir(parents=True)
        spec = compile_spec("做5块双层板，USB-C 供电并传输数据的 STM32F103 温湿度计，带 OLED 显示屏")
        write(self.src / "design_spec.json", spec)
        for p in compile_spec_to_plans(spec):
            write(self.pages / (p["pageName"] + "_plan.json"), p)
        sheets = sorted(self.pages.glob("*_plan.json"))
        self.assertGreater(len(sheets), 1)
        self.net = self.src / "pre_eda.net"
        self.net.write_text(render_protel2(compile_plans_to_netlist(sheets)), encoding="utf-8")
        self.layout = self.src / "pcb_placement_plan.json"
        write(self.layout, plan_placement(spec, *_load_parts_and_nets(sheets, None)))
        self.mapping = {"USB_DP": ["J1-A6", "J1-B6"], "USB_DM": ["J1-A7", "J1-B7"]}
        write(self.root / "map.json", self.mapping)
        self.pins = [{"pinNumber": n, "side": "right",
                      "pinName": { "6": "D+", "7": "D-" }.get(n[-1], n)}
                     for n in "A4B9 A1B12 A5 B5 A6 B6 A7 B7".split()]

    def cli(self, *args, expected=0):
        proc = subprocess.run([sys.executable, str(SCRIPTS / "eda_skill.py"), *args],
                              capture_output=True, text=True, encoding="utf-8", cwd=self.root)
        self.assertEqual(proc.returncode, expected, proc.stdout[-1400:] + proc.stderr)
        return json.loads(proc.stdout)

    def run_trial(self, *options, keep=False):
        write(self.root / "geom.json", {"parts": [{"lcsc": "C165948", "pins": self.pins}]})
        before = {p: p.read_bytes() for p in self.src.rglob("*") if p.is_file()}
        report = self.cli("trial-schematic", "--draft", self.src, "--parts-geom", "geom.json",
                          "--connections", "map.json", "--out-dir", "try", *options, expected=int(not keep))
        self.assertEqual(report["decision"], "keep" if keep else "discard")
        self.assertEqual((self.root / "try/candidate").exists(), keep)
        self.assertEqual(before, {p: p.read_bytes() for p in self.src.rglob("*") if p.is_file()})
        self.assertEqual(report, json.loads((self.root / "try/trial.json").read_text(encoding="utf-8")))
        return report

    def rebuild(self, *options, expected=1):
        return self.cli("pipeline", "--from-draft", self.src, "--schematic-trial", "try",
                        "--parts-geom", "geom.json", "--out-dir", "rebuild", "--json", *options, expected=expected)

    def test_rebuild_both_trials_and_repeat_without_losing_changes(self):
        layout = json.loads(self.layout.read_text(encoding="utf-8"))
        target, other = layout["placements"][:2]
        for key in ("x_mm", "y_mm"):
            target[key] = other[key]
        write(self.layout, layout)
        report = self.run_trial(keep=True)
        self.assertTrue(report["afterSheets"]["ok"])
        self.assertIn("USB-C 供电与数据", report["beforeRequirements"]["missingFunctions"])
        self.assertNotIn("USB-C 供电与数据", report["afterRequirements"]["missingFunctions"])
        self.assertIn("USB 数据线保护", report["afterRequirements"]["unverifiedFunctions"])
        self.assertEqual(len(report["changes"]), 4)
        self.assertEqual((self.pages / "P2_plan.json").read_bytes(),
                         (self.root / "try/candidate/sch_plans/P2_plan.json").read_bytes())
        self.cli("trial-placement", "--plan", self.layout, "--net", self.net,
                 "--only", target["designator"], "--out-dir", "place")
        result = self.rebuild("--placement-trial", "place", expected=0)
        self.assertTrue(result["rebuilt"] and result["connectivityPassed"])
        self.assertTrue(result["connectivityWarnings"])
        output = self.root / "rebuild"
        for dest, source in (("pcb_placement_plan.json", "place/candidate.json"),
                             ("pre_eda.net", "try/candidate/pre_eda.net")):
            self.assertEqual((output / dest).read_bytes(), (self.root / source).read_bytes())
        receipt = json.loads((output / "rebuild.json").read_text(encoding="utf-8"))
        net = output / "pre_eda.net"
        self.assertEqual(receipt["netlistSha256"], hashlib.sha256(net.read_bytes()).hexdigest())
        normalized = net.read_text(encoding="utf-8-sig").encode("utf-8")
        self.assertEqual(receipt["canonicalNetlistSha256"], hashlib.sha256(normalized).hexdigest())
        self.assertEqual(len(receipt["moves"]), 1)
        self.assertEqual(len(receipt["connections"]), 4)
        portal = (output / "hardware_portal.html").read_text(encoding="utf-8")
        self.assertIn("J1-A6 → USB_DP", portal)
        self.assertIn("查看本次重建的 5 处变更", portal)
        self.assertEqual(draft_status(output)["state"], "review")
        self.assertNotIn("U1 (C8734): no recognized supply", portal)
        self.assertIn("U2 (C2827654): no recognized supply", portal)
        notes = (output / "HW_RELEASE_NOTES.md").read_text(encoding="utf-8")
        self.assertIn("2 copper layers", notes)
        self.assertNotIn("4-layer", notes)
        repeat = self.cli("pipeline", "--from-draft", output, "--out-dir", "again",
                          "--strict-warnings", "--json", expected=1)
        self.assertIn("warning_policy", repeat["blockingChecks"])
        self.assertEqual(draft_status(self.root / "again")["state"], "blocked")
        for file in ("pcb_placement_plan.json", "pre_eda.net"):
            self.assertEqual((output / file).read_bytes(), (self.root / "again" / file).read_bytes())
        (output / "pre_eda_bom.csv").write_bytes(b"new revision")
        self.assertEqual(draft_status(output)["state"], "unverified")
        self.assertIn("缺少匹配", review_panel(output))

    def test_power_pin_gap_can_be_repaired_when_existing_nets_have_two_pins(self):
        # Synthetic supply pin on a power-only draft. No single-pin signal exists.
        spec = compile_spec("双层板 USB-C 仅供电的 STM32F103 温湿度计，带 OLED 显示屏")
        # Reproduce the legacy incomplete template by explicitly including the data protector.
        spec["project"]["usb_mode"] = "data"
        write(self.src / "design_spec.json", spec)
        for p in compile_spec_to_plans(spec):
            write(self.pages / (p["pageName"] + "_plan.json"), p)
        data = compile_plans_to_netlist(sorted(self.pages.glob("*_plan.json")))
        self.net.write_text(render_protel2(data), encoding="utf-8")
        write(self.root / "map.json", {"VBUS": ["U2-5"]})
        write(self.root / "geom.json", {"parts": [{"lcsc": "C2827654", "pins": [
            {"pinNumber": "2", "pinName": "GND"}, {"pinNumber": "5", "pinName": "VBUS", "side": "left"}]}]})
        rejected = self.cli("trial-schematic", "--draft", self.src, "--parts-geom", "geom.json",
                            "--connections", "map.json", "--out-dir", "no-bypass", expected=1)
        self.assertIn("ZERO decoupling", str(rejected["proposedAudit"]["erc"]["failures"]))
        self.assertFalse((self.root / "no-bypass/candidate").exists())
        # Separate test mapping on a rail with a bypass capacitor.
        write(self.root / "map.json", {"5V": ["U2-5"]})
        report = self.cli("trial-schematic", "--draft", self.src, "--parts-geom", "geom.json",
                          "--connections", "map.json", "--out-dir", "power")
        self.assertTrue(report["before"]["allPassed"])
        self.assertTrue(any("U2" in text for text in report["resolvedSheetFindings"]))
        self.assertFalse(report["newSheetWarnings"])

    def test_ground_pin_not_allowed_on_usb(self):
        self.pins[-1]["pinName"] = "GND"
        self.assertIn("ground pin", self.run_trial()["error"])

    def test_pin_check_rejects_missing_sheet_and_catches_one_wire_ic(self):
        result = self.cli("gate", "--plans", *sorted(self.pages.glob("*_plan.json")),
                          "--strict-warnings", "--json", expected=1)
        self.assertIn("warning_policy", result["gates"])
        self.assertIn("only 1 wired", str(result["gates"]["sch_part_check"]["warnings"]))
        result = self.cli("gate", "--plans", "missing.json", "--json", expected=1)
        self.assertIn("Missing schematic sheet", str(result["gates"]["sch_part_check"]["failures"]))

    def test_tampered_candidate_cannot_be_replayed(self):
        self.run_trial(keep=True)
        (self.root / "try/candidate/sch_plans/P1_plan.json").write_text("{}")
        self.assertIn("changed", self.rebuild()["error"])

    def test_reject_changed_source_revision(self):
        self.run_trial(keep=True)
        sheet = self.pages / "P2_plan.json"
        sheet.write_bytes(sheet.read_bytes() + b" ")
        self.assertIn("changed", self.rebuild()["error"])

    def test_reject_mixed_netlist(self):
        self.net.write_bytes(self.net.read_bytes() + b"stale")
        self.assertIn("reproduce", self.run_trial()["error"])

    def test_design_lock_is_discovered(self):
        write(self.src / "design_lock.json", {"locked_nets": ["USB_DP"]})
        self.assertIn("Locked net", self.run_trial()["error"])

    def test_geometry_required_for_every_new_pin(self):
        self.pins.pop()
        self.assertIn("J1-B7", self.run_trial()["error"])

    def test_unlabelled_reversed_contacts_fail_requirement_recheck(self):
        for pin in self.pins:
            pin["pinName"] = pin["pinNumber"]
        write(self.root / "map.json", {"USB_DP": self.mapping["USB_DM"], "USB_DM": self.mapping["USB_DP"]})
        report = self.run_trial()
        issues = report["afterRequirements"]["artifactIssues"]
        for pin in ("A6", "B6", "A7", "B7"):
            self.assertTrue(any("J1-" + pin in line for line in issues))

    def test_reversed_usb_data_contacts_are_rejected(self):
        self.pins[-1]["pinName"] = "D+"
        self.assertIn("contradicts", self.run_trial()["error"])

    def test_no_connect_cannot_be_bypassed_by_pin_name(self):
        self.pins[-1]["pinName"] = "DM"
        sheet = self.pages / "P1_plan.json"
        plan = json.loads(sheet.read_text(encoding="utf-8"))
        plan["noConnects"].append("J1.DM")
        write(sheet, plan)
        self.assertIn("NoConnect", self.run_trial()["error"])

    def test_strict_warning_keeps_diagnostics_only(self):
        self.assertIn("erc", self.run_trial("--strict-warnings")["reason"])

    def test_chinese_schematic_routing(self):
        found = self.cli("find", "原理图补线", "--json")
        self.assertEqual(found["matches"][0]["subcommand"], "trial-schematic")
