"""Exercise the v4 project reader with synthetic documents and a legacy archive."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from eprj3_inspector import bootstrap_workspace, diff_eprj3, inspect_eprj3


def record(kind, value, key=None):
    head = {"type": kind}
    if key is not None:
        head["id"] = key
    body = "" if value is None else json.dumps(value)
    return json.dumps(head) + "||" + body + "|\n"


def document(kind, uid, **meta):
    return (record("DOCHEAD", {"docType": kind, "uuid": uid})
            + record("META", meta, "meta"))


def attr(key, value):
    return record("ATTR", {"parentId": "part", "key": key, "value": value}, key)


def layer(number, kind, enabled=True):
    return record("LAYER", {"layerId": number, "layerType": kind, "use": enabled}, str(number))


class FileProject(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "测试 project"
        self.index = self.root / "example.eprj3"
        self.sheet = self.root / "sch/group/main.esch2"
        self.pcb = self.root / "pcb/layout.epcb2"
        self.panel = self.root / "panel/array.epan2"
        self.out = Path(temp.name) / "workspace"
        for path in (self.sheet, self.pcb, self.panel):
            path.parent.mkdir(parents=True)
        profile = {
            "boards": {"board": {"uuid": "board"}},
            "schematics": {"group": {"uuid": "group", "board": "board"}},
            "sheets": {"page": {"uuid": "page", "schematic_uuid": "group"}},
            "pcbs": {"layout": {"uuid": "layout", "board": "board"}},
            "panels": {"array": {"uuid": "array"}},
        }
        self.index.write_text(json.dumps({"friendlyName": "测试板", "profile": profile}), encoding="utf-8-sig")
        # The final configuration record can omit its delimiter.
        config = document("SCH", "group", board="board").rstrip("|\n")
        self.sheet.with_suffix(".ecfg").write_text(config, encoding="utf-8")
        self.panel.write_text(document("PANEL", "array", title="Array"), encoding="utf-8")
        self.sheet.write_text(
            document("SYMBOL", "symbol", title="C910001")
            + attr("Designator", "X998")
            + document("FOOTPRINT", "package", title="Package")
            + document("DEVICE", "unused", attributes={"Supplier Part": "C910002"})
            + document("DEVICE", "device", attributes={"Supplier Part": "C910003", "Footprint": "package"})
            + document("SCH_PAGE", "page", schematic="group")
            + record("COMPONENT", {"attrs": {"Unique ID": "instance"}}, "part")
            + attr("Designator", "R37") + attr("Device", "device") + attr("Supplier Part", None)
            + record("TEXT", {"Designator": "X999", "text": "C910004"}, "label"),
            encoding="utf-8-sig")
        self.pcb.write_text(
            document("FOOTPRINT", "package", title="Package") + layer(9, "SIGNAL")
            + document("PCB", "layout", board="board")
            + layer(1, "TOP") + layer(2, "BOTTOM") + layer(3, "SIGNAL") + layer(4, "PLANE")
            + layer(5, "SIGNAL", False) + layer(6, "SILKSCREEN"),
            encoding="utf-8")

    def placed(self, *, name_only=False, width=51.18):
        def library(size):
            pad = {"num": "7", "centerX": 10, "centerY": 20, "layerId": 12,
                   "hole": {"holeType": "SLOT", "width": 30, "height": 15},
                   "defaultPad": {"padType": "OVAL", "width": size, "height": 37.4}}
            return (document("SYMBOL", "symbol", title="USB")
                    + record("PART", {"title": "USB.1"}, "unit")
                    + record("PIN", {"partId": "unit"}, "one")
                    + record("PIN", {"partId": "unit"}, "two")
                    + record("ATTR", {"parentId": "one", "key": "Pin Number", "value": "7"}, "p7")
                    + record("ATTR", {"parentId": "two", "key": "Pin Number", "value": "8"}, "p8")
                    + document("FOOTPRINT", "package", title="USB")
                    + record("PAD", pad, "a")
                    + record("PAD", dict(pad, centerX=27), "b")
                    + record("PAD", dict(pad, num="8"), "c")
                    + document("DEVICE", "device", attributes={
                        "Supplier Part": "C910003", "Supplier": "LCSC", "Footprint": "package",
                        "Symbol": "symbol", "Supplier Footprint": "SMD",
                        "Manufacturer": "Example", "Manufacturer Part": "USB-A"}))

        def part(serialized=False):
            data = {"Unique ID": "instance", "DeviceName": json.dumps({"name": "USB-A", "uuid": "device"})}
            return (record("COMPONENT", {"attrs": data, "partId": "unit"}, "part") + attr("Designator", "J1")
                    + ("" if serialized else attr("Device", "device")))

        def pin(p, oid):
            return json.dumps(["PAD_NET", "part", p, oid])
        self.shell = pin("7", "b")
        self.sheet.write_text(library(51.18) + document("SCH_PAGE", "page", schematic="group")
                              + part() + attr("Footprint", None), encoding="utf-8")
        self.pcb.write_text(library(width) + document("PCB", "layout", board="board")
                            + layer(1, "TOP") + layer(2, "BOTTOM") + part(name_only)
                            + record("PAD_NET", {"padNet": "GND"}, pin("7", "a"))
                            + record("PAD_NET", {"padNet": "GND"}, self.shell)
                            + record("PAD_NET", {"padNet": ""}, pin("8", "c"))
                            + record("PAD", {"num": "TP1"}, "free"), encoding="utf-8")

    def placement_report(self):
        return inspect_eprj3(self.index, placements=True)

    def test_verify_placements_counts_physical_lands_and_resolves_inherited_fp(self):
        for via_name in (False, True):
            with self.subTest(via_name=via_name):
                self.placed(name_only=via_name)
                report = self.placement_report()
                self.assertTrue(report["passed"], report["issues"])
                p = report["placements"]
                self.assertEqual((p["physical_pads"], p["logical_pins"], p["inherited_footprints"]), (3, 2, 1))
                self.assertFalse(p["catalogue_verified"])
                self.assertEqual(p["rows"][0]["lcsc"], "C910003")
                self.assertEqual(p["rows"][0]["footprint_name"], "USB")
                self.assertEqual(p["rows"][0]["supplier_footprint"], "SMD")
                self.assertEqual(p["rows"][0]["pin_numbers"], ["7", "8"])
                self.assertEqual(p["rows"][0]["page"], "sch/group/main.esch2")
                self.assertNotIn("placements", inspect_eprj3(self.index))

    def test_strict_symbol_and_supplier_metadata(self):
        for old, new in [('"value": "8"', '"value": "9"'), ('"partId": "unit"', '"partId": "absent"'),
                         ('"Symbol": "symbol"', '"Symbol": "missing"'),
                         ('"Supplier Footprint": "SMD"', '"Supplier Footprint": "TH"')]:
            with self.subTest(change=new):
                self.placed()
                before = self.sheet.read_text(encoding="utf-8")
                self.assertIn(old, before)
                self.sheet.write_text(before.replace(old, new), encoding="utf-8")
                self.assertFalse(self.placement_report()["passed"])
        self.placed()
        self.sheet.write_text(self.sheet.read_text(encoding="utf-8") + attr("Supplier Footprint", "DIP"), encoding="utf-8")
        self.assertIn("Supplier Footprint override", str(self.placement_report()["issues"]))

    def test_same_lcsc_id_on_two_different_parts(self):
        self.placed()
        for file, kind in ((self.sheet, "SCH_PAGE"), (self.pcb, "PCB")):
            old = file.read_text(encoding="utf-8")
            offset = old.index('{"type": "DOCHEAD"}||{"docType": "' + kind + '"')
            another = document("DEVICE", "other", attributes={
                "Supplier Part": "C910003", "Supplier": "LCSC", "Manufacturer Part": "different",
                "Footprint": "package", "Symbol": "symbol"})
            old += record("COMPONENT", {"attrs": {"Unique ID": "second", "Designator": "J2", "Device": "other"},
                                        "partId": "unit"}, "other-part")
            if kind == "PCB":
                for num, pid in (("7", "a"), ("7", "b"), ("8", "c")):
                    old += record("PAD_NET", {"padNet": ""}, json.dumps(["PAD_NET", "other-part", num, pid]))
            file.write_text(old[:offset] + another + old[offset:], encoding="utf-8")
        result = self.placement_report()
        self.assertFalse(result["passed"])
        self.assertIn("C910003 conflicting mpn", str(result["issues"]))

    def test_explicit_instance_and_attribute_disagreement(self):
        self.placed()
        changed = self.pcb.read_text(encoding="utf-8").replace(
            '"Unique ID": "instance"', '"Unique ID": "instance", "Footprint": "other"')
        self.pcb.write_text(changed + attr("Footprint", "package"), encoding="utf-8")
        report = self.placement_report()
        self.assertFalse(report["passed"])
        self.assertIn("conflicting inline and ATTR Footprint", str(report["issues"]))

    def test_swapped_pin_numbers_and_external_pin_map(self):
        self.placed()
        net = self.root / "board.net"
        net.write_text("(\nGND\nJ1-7\n)\n", encoding="utf-8")
        good = inspect_eprj3(self.index, netlist=net)
        self.assertTrue(good["passed"], good["issues"])
        self.assertTrue(good["placements"]["pin_nets_match"])
        net.write_text("[\nJ1\nWrongFootprint\nConnector\nC123456789\n]\n(\nGND\nJ1-7\n)\n", encoding="utf-8")
        wrong = inspect_eprj3(self.index, netlist=net)
        self.assertFalse(wrong["passed"])
        self.assertTrue(wrong["placements"]["pin_nets_match"])
        for key in ("lcsc", "footprint"):
            self.assertIn("external netlist " + key, str(wrong["issues"]))
        for corrupt in ["(\nSIG\nJ1-7\n)", "(\nGND\nJ1-7\nJ1-7\n)", "(\nGND\nJ1-7\nJ1-8\n)"]:
            net.write_text(corrupt, encoding="utf-8")
            self.assertFalse(inspect_eprj3(self.index, netlist=net)["passed"])
        raw = self.sheet.read_text(encoding="utf-8")
        raw = (raw.replace('"value": "7"', '"value": "X"').replace('"value": "8"', '"value": "7"')
                  .replace('"value": "X"', '"value": "8"'))
        self.sheet.write_text(raw, encoding="utf-8")
        result = self.placement_report()
        self.assertFalse(result["passed"])
        self.assertIn("pin IDs", str(result["issues"]))

    def test_same_id_same_name_but_changed_copper(self):
        self.placed(width=47.4)
        result = self.placement_report()
        self.assertFalse(result["passed"])
        self.assertIn("land_sha256", str(result["issues"]))
        self.assertTrue(inspect_eprj3(self.index)["passed"])

    def test_blank_identity_and_mismatched_assignments_are_not_inherited(self):
        for key, value in [("Supplier Part", ""), ("Supplier Part", "C999999"), ("Manufacturer Part", "USB-B"),
                           ("Footprint", ""), ("Supplier", "other"), ("Unique ID", "other"),
                           ("Device", ""), ("Designator", "J2")]:
            with self.subTest(key=key, value=value):
                self.placed()
                with self.pcb.open("a", encoding="utf-8") as f:
                    f.write(attr(key, value))
                self.assertFalse(self.placement_report()["passed"])

    def test_pad_net_tombstones_duplicates_and_orphans(self):
        self.placed()
        extra = json.dumps(["PAD_NET", "part", "8", "other"])
        for key, val, pattern in [(self.shell, None, "missing PAD_NET"),
                                  (self.shell, {"padNet": "VBUS"}, "conflicting nets"),
                                  (extra, {"padNet": "VBUS"}, "orphan PAD_NET"),
                                  ("malformed", {"padNet": "VBUS"}, "native record")]:
            with self.subTest(key=key, val=val):
                self.placed()
                with self.pcb.open("a", encoding="utf-8") as f:
                    f.write(record("PAD_NET", val, key))
                report = self.placement_report()
                self.assertFalse(report["passed"])
                self.assertIn(pattern, str(report["issues"]))

    def test_catalogue_text_and_unrelated_sheet_cannot_fill_missing_pcb_library(self):
        self.placed()
        raw = self.pcb.read_text(encoding="utf-8")
        raw = raw[raw.index('{"type": "DOCHEAD"}||{"docType": "PCB"'):]
        self.pcb.write_text(raw + record("TEXT", {"text": "C910003 USB-A"}, "fake"), encoding="utf-8")
        report = self.placement_report()
        self.assertFalse(report["passed"])
        self.assertIn("missing embedded footprint", str(report["issues"]))

    def test_inspection_requires_opt_in_for_bare_layout_and_rejects_legacy_mode(self):
        self.assertTrue(inspect_eprj3(self.index)["passed"])
        self.assertFalse(self.placement_report()["passed"])
        archive = self.root / "legacy.epro"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("project.json", "{}")
        legacy = inspect_eprj3(archive, placements=True)
        self.assertFalse(legacy["passed"])
        self.assertIn("v4 file project", str(legacy["issues"]))

    def test_only_placed_parts_inherit_device_fields(self):
        result = inspect_eprj3(self.index)
        self.assertTrue(result["passed"], result["issues"])
        self.assertEqual(result["format"], "file-project")
        self.assertEqual(result["project_name"], "测试板")
        self.assertEqual(result["sheets"], ["sch/group/main.esch2"])
        self.assertEqual(result["pcbs"], ["pcb/layout.epcb2"])
        self.assertEqual(result["symbol_count"], 1)
        self.assertEqual(result["footprint_count"], 1)
        self.assertEqual(result["designators"], ["R37"])
        self.assertEqual(result["lcsc_hits"], {"C910003": 1})
        self.assertEqual(result["components"], [
            {"designator": "R37", "lcsc": "C910003", "unique_id": "instance",
             "footprint": "package", "page": "sch/group/main.esch2", "board": "board"}])

    def test_latest_explicit_attribute_wins_even_if_blank_or_free_text(self):
        for value, expected in [("c910005", {"C910005": 1}), ("", {}), ("see C910006", {})]:
            with self.subTest(value=value):
                with self.sheet.open("a", encoding="utf-8") as stream:
                    stream.write(attr("Supplier Part", value))
                result = inspect_eprj3(self.index)
                self.assertTrue(result["passed"], result["issues"])
                self.assertEqual(result["lcsc_hits"], expected)
                if not expected:
                    self.assertTrue(result["warnings"])

    def test_deleted_component_does_not_leave_an_orphan_bom_entry(self):
        with self.sheet.open("a", encoding="utf-8") as stream:
            stream.write(record("COMPONENT", None, "part"))
        result = inspect_eprj3(self.index)
        self.assertTrue(result["passed"], result["issues"])
        self.assertEqual(result["designators"], [])
        self.assertEqual(result["lcsc_hits"], {})

    def test_bootstrap_uses_only_enabled_board_copper_and_verified_fields(self):
        original = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        result = bootstrap_workspace(self.index, self.out)
        self.assertTrue(result["passed"], result["issues"])
        self.assertEqual(result["copper_layers"], {"pcb/layout.epcb2": 4})
        spec = json.loads((self.out / "design_spec.json").read_text(encoding="utf-8"))
        self.assertEqual(spec["mechanical_and_stackup"], {"layers": 4})
        self.assertEqual(spec["power_budget"]["rails"], [])
        with (self.out / "eprj3_bom.csv").open(encoding="utf-8", newline="") as stream:
            self.assertEqual([row[:2] for row in list(csv.reader(stream))[1:]], [["C910003", "1"]])
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}, original)

    def test_incomplete_stack_does_not_supply_a_default_layer_count(self):
        with self.pcb.open("a", encoding="utf-8") as stream:
            stream.write(record("LAYER", None, "2"))
        result = bootstrap_workspace(self.index, self.out)
        self.assertTrue(result["passed"], result["issues"])
        self.assertTrue(result["warnings"])
        spec = json.loads((self.out / "design_spec.json").read_text(encoding="utf-8"))
        self.assertNotIn("layers", spec["mechanical_and_stackup"])

    def test_multiple_boards_keep_separate_counts_and_no_global_stack(self):
        index = json.loads(self.index.read_text(encoding="utf-8-sig"))
        profile = index["profile"]
        profile["boards"]["second"] = {"uuid": "second"}
        profile["pcbs"]["small"] = {"uuid": "small", "board": "second"}
        profile["schematics"]["aux"] = {"uuid": "aux", "board": "second"}
        profile["sheets"]["other"] = {"uuid": "other", "schematic_uuid": "aux"}
        self.index.write_text(json.dumps(index), encoding="utf-8")
        self.pcb.with_name("small.epcb2").write_text(
            document("PCB", "small", board="second") + layer(1, "TOP") + layer(2, "BOTTOM"),
            encoding="utf-8")
        aux = self.root / "sch/aux"
        aux.mkdir()
        (aux / "aux.ecfg").write_text(document("SCH", "aux", board="second"), encoding="utf-8")
        (aux / "other.esch2").write_text(
            document("SCH_PAGE", "other", schematic="aux")
            + record("COMPONENT", {"attrs": {"Designator": "R37", "Supplier Part": "C910003"}}, "second-part"),
            encoding="utf-8")
        result = bootstrap_workspace(self.index, self.out)
        self.assertTrue(result["passed"], result["issues"])
        self.assertEqual(result["lcsc_hits"], {"C910003": 2})
        self.assertEqual(result["copper_layers"], {"pcb/layout.epcb2": 4, "pcb/small.epcb2": 2})
        spec = json.loads((self.out / "design_spec.json").read_text(encoding="utf-8"))
        self.assertNotIn("layers", spec["mechanical_and_stackup"])

    def test_isolated_index_cannot_bootstrap(self):
        isolated = self.root.parent / self.index.name
        isolated.write_bytes(self.index.read_bytes())
        result = bootstrap_workspace(isolated, self.out)
        self.assertFalse(result["passed"])
        for kind in ("SCH_PAGE", "SCH", "PCB", "PANEL"):
            self.assertIn("Missing " + kind + " ", "\n".join(result["issues"]))
        self.assertFalse(self.out.exists())

    def test_malformed_empty_or_ambiguous_index_cannot_bootstrap(self):
        valid = self.index.read_text(encoding="utf-8-sig")
        for text in ('{"profile":', '{"profile": {"sheets": {}}}', '{"profile": {},' + valid[1:]):
            with self.subTest(prefix=text[:20]):
                self.index.write_text(text, encoding="utf-8")
                result = bootstrap_workspace(self.index, self.out)
                self.assertFalse(result["passed"])
                self.assertTrue(result["issues"])
                self.assertFalse(self.out.exists())

    def test_unindexed_and_duplicate_sheets_are_rejected(self):
        extra = self.sheet.with_name("extra.esch2")
        for uid, problem in [("other", "Unindexed"), ("page", "Duplicate")]:
            with self.subTest(uid=uid):
                extra.write_text(document("SCH_PAGE", uid, schematic="group"), encoding="utf-8")
                result = inspect_eprj3(self.index)
                self.assertFalse(result["passed"])
                self.assertIn(problem, " ".join(result["issues"]))

    def test_wrong_document_associations_are_rejected(self):
        self.sheet.write_text(document("SCH_PAGE", "page", schematic="other"), encoding="utf-8")
        self.pcb.write_text(document("PCB", "layout", board="other"), encoding="utf-8")
        result = inspect_eprj3(self.index)
        self.assertFalse(result["passed"])
        for problem in ("Schematic association", "Board association"):
            self.assertIn(problem, " ".join(result["issues"]))

    def test_broken_native_records_and_plain_text_are_rejected(self):
        for text in ('"Designator":"R37" C910003', '{"type":"META"}||{', '{"type":"META","type":"META"}||{}|'):
            with self.subTest(text=text):
                self.sheet.write_text(document("SCH_PAGE", "page", schematic="group") + text, encoding="utf-8")
                result = inspect_eprj3(self.index)
                self.assertFalse(result["passed"])
                self.assertIn("main.esch2 line 3", " ".join(result["issues"]))

    def test_legacy_zip_can_still_be_inspected_and_compared(self):
        archive = self.root / "legacy.epro"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("project.json", json.dumps({"name": "Legacy"}))
            zf.writestr("SHEET/old.esch", json.dumps({"Designator": "D42", "part": "C910007"}))
            zf.writestr("PCB/old.epcb", "")
        legacy_index = archive.with_suffix(".eprj3")
        legacy_index.write_bytes(archive.read_bytes())
        for path in (archive, legacy_index):
            with self.subTest(extension=path.suffix):
                result = inspect_eprj3(path)
                self.assertTrue(result["passed"], result["issues"])
                self.assertEqual(result["format"], "zip-archive")
                self.assertEqual(result["project_name"], "Legacy")
                self.assertEqual(result["sheets"], ["SHEET/old.esch"])
                self.assertEqual(result["pcbs"], ["PCB/old.epcb"])
        delta = diff_eprj3(archive, self.index)
        self.assertTrue(delta["passed"], delta.get("issues"))
        self.assertEqual(delta["lcsc_removed"], ["C910007"])
        self.assertEqual(delta["lcsc_added"], ["C910003"])
        self.assertEqual(delta["designators_removed"], ["D42"])
        self.assertEqual(delta["designators_added"], ["R37"])


if __name__ == "__main__":
    unittest.main()
