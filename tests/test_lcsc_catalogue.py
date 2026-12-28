"""Offline regression checks for ordering codes, placements and reviewed local lands."""
import csv
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from bom_auto_swap import perform_swap
from bom_cross_audit import run_cross_audit
from draft_support.catalogue import FIELDS, catalogue, load_catalogue, resolve
from eprj3_inspector import inspect_eprj3, write_placement_csv
from layout_support.placement_check import compare_catalogue
from pcb_place_planner import _load_parts_and_nets, plan_placement
from sch_bom_extract import extract_and_audit, render_bom
from sch_netlist_gen import compile_sheets, render_protel2
from sch_plan_lint import lint_plan
from sch_subcircuit_gen import ALL_COMPOSABLE_BLOCKS, MCU_DEFAULT_LCSC, compose_sheets, gen_led_matrix_page


class CatalogueTests(unittest.TestCase):
    def test_templates_only_use_catalogued_parts_and_physical_pins(self):
        pages = [gen_led_matrix_page(2, 2, "D", 1, "P1", "C264407")]
        for block in ALL_COMPOSABLE_BLOCKS:
            pages.extend(compose_sheets([block]))
        codes = set(MCU_DEFAULT_LCSC.values())
        for page in pages:
            data = compile_sheets([page])
            for part in page["components"]:
                codes.add(part["lcsc"])
                self.assertIn(part["footprintSource"], ("jlceda", "lcsc-drawing"))
                self.assertEqual(part["footprint"], catalogue()[part["lcsc"]]["footprint"])
            for net in data["nets"].values():
                for pin in net:
                    ref, number = pin.split("-", 1)
                    code = data["components"][ref]["lcsc"]
                    self.assertIn(number, catalogue()[code]["padNumbers"], (code, pin))
        self.assertLessEqual(codes, catalogue().keys())
        self.assertTrue({"C78988", "C63813", "C964721", "C185866"} <= codes)
        self.assertEqual(resolve({"lcsc": "c78988"})["mpn"], "SY8089AAAC")
        self.assertEqual(len(catalogue()["C63813"]["padNumbers"]), 8)

    def test_round_trip_from_template_to_bom_netlist_and_board(self):
        page = compose_sheets(["buck_dcdc"])[0]
        report, rows = extract_and_audit([("P1", page)])
        self.assertTrue(report["ok"], report)
        csv_data = render_bom(rows)
        by_ref = {row["Designator"]: row for row in csv.DictReader(io.StringIO(csv_data.decode("utf-8-sig")))}
        self.assertEqual(by_ref["U1"]["Manufacturer Part"], "SY8089AAAC")
        self.assertTrue(by_ref["U1"]["LCSC URL"].startswith("https://"))
        with tempfile.TemporaryDirectory() as tmp:
            plan, net, bom = [Path(tmp, name) for name in ("plan.json", "a.net", "a.csv")]
            plan.write_text(json.dumps(page), encoding="utf8")
            net.write_text(render_protel2(compile_sheets([page])), encoding="utf8")
            bom.write_bytes(csv_data)
            audit = run_cross_audit([plan], bom, None, net)
            self.assertTrue(audit["passed"], audit)
            for plans in ([], [plan]):
                parts, nets = _load_parts_and_nets(plans, net)
                placed = {p["designator"]: p for p in plan_placement({}, parts, nets)["placements"]}
                for c in page["components"]:
                    p = placed[c["designator"]]
                    self.assertEqual(p["lcsc"], c["lcsc"])
                    for key in FIELDS:
                        self.assertEqual(p.get(key), c.get(key))
            bom.write_bytes(csv_data.replace(b"SY8089AAAC", b"SY8113BADC"))
            self.assertFalse(run_cross_audit([plan], bom, None, net)["passed"])
            bom.write_bytes(csv_data)
            net.write_text(net.read_text(encoding="utf8").replace(by_ref["U1"]["Footprint"], "SMD"),
                           encoding="utf8")
            self.assertFalse(run_cross_audit([], bom, None, net)["passed"])
            with self.assertRaisesRegex(ValueError, "footprint"):
                _load_parts_and_nets([plan], net)

    def test_ambiguous_catalogue_and_inspected_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp, "catalogue.json")
            file.write_text('{"version":1,"parts":{"C12":{},"C12":{}}}', encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                load_catalogue(file)
            bad = dict(catalogue()["C964721"], drawing="")
            file.write_text(json.dumps({"version": 1, "parts": {"C964721": bad}}), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "drawing"):
                load_catalogue(file)
        original = resolve({"lcsc": "C25744"})
        for key in ("deviceUuid", "footprintUuid", "mpn", "footprintName", "lcsc"):
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, "inspected"):
                resolve(original, {key: "wrong"})
        with self.assertRaises(ValueError):
            resolve(dict(original, lcsc="C123456789"))
        unknown = compile_sheets([{"components": [{"designator": "R1", "lcsc": "C123456789"}]}])
        self.assertIn("UNRESOLVED", render_protel2(unknown))
        self.assertEqual(unknown["components"]["R1"]["footprintSource"], "unverified")

    def test_drawing_only_needs_matching_pro_device(self):
        part = resolve({"lcsc": "C2040"})
        self.assertEqual(part["footprintSource"], "lcsc-drawing")
        geo = dict(footprintName=part["footprint"], mpn=part["mpn"],
                   footprintUuid="a"*32, deviceUuid="b"*32)
        enriched = resolve(part, geo)
        self.assertEqual(enriched["footprintSource"], "inspected")
        self.assertEqual(resolve(enriched), enriched)
        with self.assertRaises(ValueError):
            resolve(part, dict(geo, mpn="another"))
        with self.assertRaises(ValueError):
            resolve(part, dict(geo, deviceUuid="short-project-id"))

    def test_swap_preserves_no_stale_fields_and_fails_atomically(self):
        original = resolve({"lcsc": "C82942"})
        plan = {"components": [dict(original, designator=ref) for ref in ("U1", "U2")]}
        after, audit = perform_swap(plan, "C82942", "C15651")
        self.assertTrue(audit["passed"])
        self.assertEqual(after["components"][0], dict(resolve({"lcsc": "C15651"}), designator="U1"))
        plan["components"][1]["footprint"] = "SOIC-8"
        after, audit = perform_swap(plan, "C82942", "C15651")
        self.assertFalse(audit["passed"])
        self.assertEqual(plan, after)

    def test_lint_and_bom_reject_wrong_footprint_or_pin(self):
        spec = {"functional_blocks": [{"name": "MCU", "lcsc_id": "C8734", "part_model": "STM32F103RBT6"}]}
        with self.assertRaisesRegex(ValueError, "MCU model"):
            compose_sheets(["mcu_core"], spec=spec)
        page = compose_sheets(["opamp_buffer"])[0]
        page["connections"].append({"from": "U1.9", "to": "U1.8", "net": "3V3"})
        self.assertTrue(any("U1.9" in msg for msg in lint_plan(page)["failures"]))
        page["components"][0]["footprint"] = "SMD"
        self.assertFalse(extract_and_audit([("P1", page)])[0]["ok"])
        with self.assertRaisesRegex(ValueError, "footprint"):
            compile_sheets([page])


class OrbitPlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        project = ROOT / "examples/orbit60-lab"
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(project / "Orbit60Lab-JLCEDA-RevC.zip") as archive:
                archive.extractall(tmp)
            cls.report = inspect_eprj3(Path(tmp, "Orbit60Lab/Orbit60Lab.eprj3"),
                                       netlist=project / "Orbit60_NET.net", require_catalogue=True)
        cls.rows = {r["designator"]: r for r in cls.report["placements"]["rows"]}

    def test_published_rev_c_vs_offline_reference(self):
        self.assertTrue(self.report["passed"], self.report["issues"])
        p = self.report["placements"]
        self.assertTrue(p["catalogue_verified"] and p["pin_nets_match"])
        self.assertEqual((p["components"], p["lcsc"], p["physical_pads"]), (255, 49, 805))
        self.assertEqual(p["catalogue_counts"], {"matched": 252, "reviewed-local": 3})
        self.assertEqual({k for k, r in self.rows.items() if r.get("land_review")}, {"J4", "U6", "U7"})
        self.assertEqual(self.rows["J1"]["pad_numbers"].count("7"), 4)
        self.assertEqual(len(catalogue()["C2909890"]["padNumbers"]), 5)
        self.assertEqual(self.rows["U6"]["pads"], 4)

    def test_csv_keeps_the_store_url_and_identifies_local_lands(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp, "placements.csv")
            write_placement_csv(file, self.report)
            with file.open(encoding="utf-8-sig", newline="") as stream:
                rows = {r["位号"]: r for r in csv.DictReader(stream)}
        self.assertEqual(len(rows), 255)
        self.assertEqual(rows["U1"]["立创商品页"], catalogue()["C8734"]["url"])
        self.assertEqual(rows["U6"]["目录核对"], "工程改盘已核对")
        self.assertTrue(rows["J4"]["改盘说明"])
        self.assertEqual(rows["J1"]["物理焊盘编号"].split().count("7"), 4)

    def test_consistent_project_metadata_cannot_override_catalogue(self):
        for ref, field, wrong in [
            ("U1", "mpn", "another"), ("U1", "manufacturer", "another"),
            ("U1", "device_source", "a"*32), ("U1", "footprint_source", "a"*32),
            ("U14", "footprint_name", self.rows["U15"]["footprint_name"]),
            ("U15", "supplier_footprint", self.rows["U14"]["supplier_footprint"]),
            ("J1", "pad_numbers", sorted(set(self.rows["J1"]["pad_numbers"]))),
            ("U6", "land_sha256", "a"*64), ("J4", "footprint_source", "a"*32),
        ]:
            with self.subTest(ref=ref, field=field):
                row = deepcopy(self.rows[ref])
                row[field] = wrong
                issues = []
                self.assertEqual(compare_catalogue([row], catalogue(), issues, [], False), {"mismatch": 1})
                self.assertIn(ref, issues[0])

    def test_unverified_parts_are_never_counted_as_matches(self):
        for strict in (True, False):
            issues, warnings = [], []
            rows = [deepcopy(self.rows[k]) for k in ("U1", "U14")]
            record = dict(catalogue()["C8734"])
            del record["deviceUuid"], record["footprintUuid"]
            counts = compare_catalogue(rows, {"C8734": record}, issues, warnings, strict)
            self.assertEqual(counts, {"drawing-only": 1, "unknown": 1})
            self.assertEqual(bool(issues), strict)
            self.assertEqual(bool(warnings), not strict)


if __name__ == "__main__":
    unittest.main()
