"""Replay a complete, synthetic v4 file project. The only mock is the client boundary."""
import json
from contextlib import contextmanager
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import trace_trial as trial
from layout_compare import Layout, decode, digest

EX = ROOT/"examples/pulselab"
PAIR = "U1.8/C3.1"
NAMES = {"baseline": "B-auto-near", "diagonal-first": "D-diagonal-first", "diagonal-last": "E-diagonal-last"}


def rec(typ, key, **obj):
    return json.dumps(dict(type=typ, id=key)) + "||" + json.dumps(obj) + "|\n"


def doc(typ, uid, **meta):
    return rec("DOCHEAD", "doc", docType=typ, uuid=uid) + rec("META", "meta", **meta)


def pcb_file(layout, change=None):
    # Preserve unrelated records across saves, even when captures differ in ordering.
    text = doc("PCB", layout.evidence["pcbUuid"], board="board")
    for i, name in enumerate(["TOP", "BOTTOM"], 1):
        text += rec("LAYER", str(i), layerId=i, use=True, layerType=name)
    for c in layout.parts.values():
        text += rec("COMPONENT", c["primitiveId"], attrs={"Unique ID": c["uniqueId"]},
                    layerId=c["layer"], x=c["x_mm"]/.0254, y=c["y_mm"]/.0254,
                    angle=round(c["rotation"]) % 360, locked=c["primitiveLock"])
    for row in layout.pads.values():
        ident = json.dumps(["PAD_NET", layout.parts[row["ref"]]["primitiveId"], row["pin"], "pad"])
        text += rec("PAD_NET", ident, padNet="WRONG" if change == "pads" else row["net"])
    for i, t in enumerate(layout.data["tracks"]):
        text += rec("LINE", str(i), netName=t["net"], layerId=t["layer"], locked=t["primitiveLock"],
                    width=t["width_mm"]/.0254, startX=t["x1_mm"]/.0254 + int(change == "copper"),
                    startY=t["y1_mm"]/.0254, endX=t["x2_mm"]/.0254, endY=t["y2_mm"]/.0254)
    for i, v in enumerate(layout.data["vias"]):
        text += rec("VIA", f"via{i}", netName=v["net"], locked=v["primitiveLock"], viaType="NORMAL",
                    centerX=v["x_mm"]/.0254, centerY=v["y_mm"]/.0254,
                    holeDiameter=v["drill_mil"], viaDiameter=v["diameter_mil"])
    for i, p in enumerate(layout.data["pours"]):
        export = layout.data.get("planeExport", {}).get("pour", {})
        uid = export.get("id", f"zone{i}")
        fills = [dict(f, path=f["path"] if isinstance(f["path"][0], list) else [f["path"]])
                 for f in export.get("fills", [])]
        text += rec("POUR", uid, netName=p["net"], layerId=p["layer"], name=p["name"],
                    path=[p["boundary_mil"]], pourType={"pourType": p["fill"].upper(), "fineness": 8},
                    keepIsland=p["preserveSilos"])
        text += rec("POURED", json.dumps(["POURED", uid]), pourFill=fills or [
            dict(id="fill", strokeWidth=0, fill=True, path=[[3, 3, "L", 3, 67, 97, 67, 97, 3, 3, 3]])])
    text += rec("RULE", "keep", spacing=10 if change != "rules" else 5)
    return text


def native_project(folder, layout=None):
    layout = layout or Layout.load(EX/"B-auto-near.json")
    uid = layout.evidence["pcbUuid"]
    profile = dict(boards={"board": {}}, pcbs={uid: dict(board="board")},
                   schematics={"sch": dict(board="board")}, sheets={"sheet": dict(schematic_uuid="sch")})
    path = folder/"板 B.eprj3"
    page = folder/"sch/schematic/P1.esch2"
    pcb = folder/"pcb/PCB1.epcb2"
    for out in [page, pcb]:
        out.parent.mkdir(parents=True)
    path.write_bytes(trial.encoded(dict(profile=profile)))
    source = doc("SCH_PAGE", "sheet", schematic="sch")
    for ref, part in layout.parts.items():
        attrs = {"Designator": ref, "Unique ID": part["uniqueId"], "Footprint": part["footprint"],
                 "Supplier Part": part.get("supplierPart")}
        source += rec("COMPONENT", ref, attrs=attrs)
    page.write_text(source, "utf-8")
    page.with_suffix(".ecfg").write_text(doc("SCH", "sch", board="board"), "utf-8")
    pcb.write_text(pcb_file(layout), "utf-8")
    return path


class LocalClient:
    reject = set()
    edited = []

    def __init__(self, binary, index, uid):
        self.pcb = index.parent/"pcb/PCB1.epcb2"
        self.name = index.parent.parent.name

    @contextmanager
    def open(self):
        yield self

    def capture(self):
        changed = self.name in self.edited
        path = EX/(NAMES[self.name if changed else "baseline"] + ".json")
        # The editor can return fields in a different order from the canonical snapshot.
        raw = decode(path.read_bytes())
        raw["tracks"] = [dict(reversed(list(t.items()))) for t in raw["tracks"]]
        return raw

    def edit(self, current, plan, proposal):
        assert self.name == proposal["name"] and self.name not in self.edited
        self.edited.append(self.name)
        check = dict(ok=True, totalCount=0, failedItems=0, state="passed", ratlines=0, violations=[])
        if self.name in self.reject:
            # JLCEDA can write the temporary PCB even though the bridge never called save.
            self.pcb.write_text("automatic save of failed trial", "utf-8")
            return dict(ok=False, saved=False, before=check, after={**check, "ok": False, "ratlines": 1},
                        error="unrouted")
        layout = Layout.load(EX/(NAMES[self.name] + ".json"))
        self.pcb.write_text(pcb_file(layout), "utf-8")
        return dict(ok=True, saved=True, before=check, after=check, added=2, removed=2)


class TrialReplay(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = native_project(self.root/"原始文件")
        self.original = trial.source_files(self.source)
        self.out = self.root/"试修"
        self.args = SimpleNamespace(project=self.source, net=EX/"PulseLab.net", pair=PAIR, cli_bin=None,
                                    policy=EX/"shorten-policy.json", out_dir=self.out)
        LocalClient.edited = []
        LocalClient.reject = set()

    def launch(self):
        with patch.object(trial, "unopened"), patch.object(trial, "resolve_cli_bin", return_value="client"), \
             patch.object(trial, "CopySession", LocalClient):
            result = trial.run(self.args)
        self.assertEqual(self.original, trial.source_files(self.source))
        return result

    def test_roundtrip_and_move_trial_folder(self):
        result = self.launch()
        self.assertTrue(result["checkedOriginal"] and result["checkedNetlist"] and result["checkedPolicy"])
        self.assertEqual(result["decision"], "keep")
        self.assertEqual(result["selectedProject"], "diagonal-first/板 B/板 B.eprj3")
        self.assertEqual(len(LocalClient.edited), 2)
        copy = self.root/"new location"
        shutil.copytree(self.out, copy)
        second = trial.verify(copy)
        self.assertEqual(second["selectedProject"], result["selectedProject"])
        self.assertTrue(second["replayed"])
        self.assertFalse(second["checkedOriginal"] or second["checkedNetlist"] or second["checkedPolicy"])
        with self.assertRaisesRegex(ValueError, "new output"):
            self.launch()

    def test_rejected_first_attempt_does_not_shift_winner(self):
        LocalClient.reject = {"diagonal-first"}
        result = self.launch()
        self.assertEqual(result["selectedProject"], "diagonal-last/板 B/板 B.eprj3")
        self.assertEqual([a["status"] for a in result["attempts"]], ["rejected", "verified"])
        self.assertTrue(result["attempts"][0]["temporaryFilesChanged"])
        self.assertFalse((self.out/"diagonal-first").exists())
        self.assertIsNone(result["attempts"][0]["project"])

    def test_no_success_is_a_rejection(self):
        LocalClient.reject = set(NAMES)
        result = self.launch()
        self.assertEqual(result["decision"], "reject")
        self.assertIsNone(result["selectedProject"])
        self.assertFalse((self.out/"compare.html").exists())
        (self.out/"diagonal-first").mkdir()
        with self.assertRaisesRegex(ValueError, "Unapproved"):
            trial.verify(self.out)

    def test_equal_policy_keeps_baseline_and_unreachable_goal_rejects_all(self):
        self.args.policy = self.root/"rules.json"
        self.args.policy.write_bytes(trial.encoded({"minimize": ["vias"], "max": {"path:"+PAIR: 5}}))
        self.assertEqual(self.launch()["decision"], "unchanged")
        self.assertIsNone(trial.verify(self.out)["selectedProject"])
        self.args.out_dir = self.root/"again"
        LocalClient.edited.clear()
        self.args.policy.write_bytes(trial.encoded({"minimize": ["path:"+PAIR], "max": {"path:"+PAIR: .1}}))
        self.assertEqual(self.launch()["decision"], "reject")
        self.assertFalse((self.args.out_dir/"diagonal-first").exists())

    def test_changed_editor_baseline_stops_all_trials(self):
        stale = {"ok": False, "saved": False, "before": {"ok": False}, "error": "Baseline not clean"}
        with patch.object(LocalClient, "edit", return_value=stale) as edit:
            with self.assertRaisesRegex(ValueError, "baseline lost"):
                self.launch()
            self.assertEqual(edit.call_count, 1)
        self.assertFalse((self.out/"trial.json").exists())

    def test_no_trial_also_has_an_offline_receipt(self):
        self.args.policy = None
        self.args.pair = "C3.2/U1.1"
        result = self.launch()
        self.assertEqual(result["decision"], "no-trial")
        self.assertTrue(trial.verify(self.out)["reason"])
        self.assertFalse(LocalClient.edited)

    def test_bad_policy_stops_before_writes_to_copper(self):
        self.args.policy = self.root/"bad.json"
        self.args.policy.write_bytes(trial.encoded({"minimize": ["path:"+PAIR], "allowMove": ["BAD"]}))
        with self.assertRaisesRegex(ValueError, "Unknown or locked"):
            self.launch()
        self.assertFalse(LocalClient.edited)
        self.assertFalse((self.out/"diagonal-first").exists())

    def test_tampering_with_any_artifact_or_winner_is_detected(self):
        self.launch()
        for file in ("compare.html", "compare.json", "plan.json", "policy.json", "verified.net", "baseline.json",
                     "diagonal-first.json", "diagonal-last-audit.json", "diagonal-first/板 B/pcb/PCB1.epcb2"):
            target = self.out/file
            original = target.read_bytes()
            target.write_bytes(original+b" ")
            with self.subTest(file=file), self.assertRaises(ValueError):
                trial.verify(self.out)
            target.write_bytes(original)
        receipt = self.out/"trial.json"
        row = decode(receipt.read_bytes())
        row["selectedProject"] = row["attempts"][1]["project"]
        receipt.write_bytes(trial.encoded(row))
        with self.assertRaisesRegex(ValueError, "recommendation"):
            trial.verify(self.out)

    def test_native_vias_bind_to_baseline_before_comparing_projects(self):
        layout = Layout.load(EX/"B-auto-near.json")
        _, info = trial.identity(self.source, self.original)
        pcb = self.source.parent/info["pcbs"][0]
        original = pcb_file(layout)

        def check(extra):
            pcb.write_text(original + extra, "utf-8")
            return trial.check_native(self.source, layout, info)

        # Actual v4 readback is 12/24 mil at (12.925, 6.508) mm.
        via = dict(netName="GND", centerX=508.8587, centerY=256.2293, holeDiameter=12.01,
                   viaDiameter=24.0199, locked=False, viaType="NORMAL")
        protected = check(rec("VIA", "via0", **via))
        rounded = dict(via, holeDiameter=12, viaDiameter=24)
        self.assertNotEqual(protected, check(rec("VIA", "via0", **rounded)))
        cases = {"missing": json.dumps(dict(type="VIA", id="via0")) + "|||\n",
                 "duplicate": rec("VIA", "via1", **via)}
        for field, value in dict(netName="V3V3", centerX=508.90, centerY=256.25, locked=True,
                                 viaType="BLIND", holeDiameter=12.021, viaDiameter=24.021).items():
            cases[field] = rec("VIA", "via0", **{**via, field: value})
        for fault, extra in cases.items():
            with self.subTest(fault=fault), self.assertRaisesRegex(ValueError, "native via|Native vias"):
                check(extra)
        for kind in (False, 1, None):
            layout.data["vias"][0]["type"] = kind
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "via type"):
                check("")

    def test_native_evidence_beats_changed_inventory_hash(self):
        self.launch()
        branch = "diagonal-first"
        pcb = self.out/branch/"板 B/pcb/PCB1.epcb2"
        receipt = self.out/"trial.json"
        layout = Layout.load(self.out/(branch+".json"))
        key = json.dumps(["POURED", "zone0"])
        deleted = json.dumps(dict(type="POURED", id=key)) + "|||\n"
        rebuilt = [dict(id="new", strokeWidth=0, fill=True, path=[[4, 4, "L", 4, 66, 96, 66, 96, 4, 4, 4]]),
                   dict(id="spoke", strokeWidth=1, fill=False, path=[[8, 32, "L", 8, 36]])]
        original = pcb_file(layout)
        cases = {fault: pcb_file(layout, fault) for fault in ("pads", "rules", "copper")}
        cases.update(deleted=original + deleted,
                     empty=original + rec("POURED", key, pourFill=[]),
                     bad_path=original + rec("POURED", key, pourFill=[{"path": [[]]}]),
                     wrong_zone=original + deleted + rec("POURED", json.dumps(["POURED", "other"]), pourFill=rebuilt),
                     wrong_type=original + rec("POURED", json.dumps(["POUR", "zone0"]), pourFill=rebuilt),
                     repoured=original + deleted + rec("POURED", key, pourFill=rebuilt))
        for fault, contents in cases.items():
            pcb.write_text(contents, "utf-8")
            row = decode(receipt.read_bytes())
            first = row["attempts"][0]
            first["files"]["pcb/PCB1.epcb2"] = digest(pcb.read_bytes())
            (self.out/(branch+"-audit.json")).write_bytes(trial.encoded(first))
            receipt.write_bytes(trial.encoded(row))
            with self.subTest(fault=fault):
                if fault == "repoured":
                    self.assertEqual(trial.verify(self.out)["decision"], "keep")
                else:
                    with self.assertRaisesRegex(ValueError, "Native|native"):
                        trial.verify(self.out)

    def test_external_inputs_and_source_inventory(self):
        self.launch()
        other = self.root/"file"
        other.write_bytes(b"changed")
        for args in (dict(net=other), dict(expected_policy=other)):
            with self.assertRaisesRegex(ValueError, "External"):
                trial.verify(self.out, **args)
        self.source.write_bytes(self.source.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError, "Original"):
            trial.verify(self.out, self.source)
        (self.source.parent/"pcb/extra.dat").write_bytes(b"unknown")
        with self.assertRaisesRegex(ValueError, "Unsupported file"):
            trial.source_files(self.source)

    def test_rejects_nested_output_or_unrelated_metric(self):
        self.args.out_dir = self.source.parent/"bad"
        with self.assertRaisesRegex(ValueError, "new output"):
            self.launch()
        self.assertFalse(self.args.out_dir.exists())
        with self.assertRaisesRegex(ValueError, "Include"):
            trial.policy_for(PAIR, trial.encoded({"minimize": ["total"]}))


if __name__ == "__main__":
    unittest.main()
