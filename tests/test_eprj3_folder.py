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
