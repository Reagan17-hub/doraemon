"""Validate fabrication responses at the invoke boundary without a live editor."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import eda_invoke


def bundle(connectivity=False):
    binary = ["Gerber.zip", "BOM.xlsx", "PickAndPlace.xlsx"]
    text = ["BOM.csv", "PickAndPlace.csv"]
    if connectivity:
        text.extend(["PCB.net", "IPC.ipc"])
    files = {"V1_" + name: {"encoding": "base64", "data": "YQ=="} for name in binary}
    files.update({"V1_" + name: {"encoding": "utf8", "data": "R1,1"} for name in text})
    return {"ok": True, "prefix": "V1", "files": files, "ratlines": 0,
            "drc": {"passed": True, "totalCount": 0, "state": "passed", "failedItems": 0}}


class FabInvokeTests(unittest.TestCase):
    def invoke(self, value, *, preflight=False, connectivity=False, unpack=False, valid=False):
        config = {"prefix": "V1", "includeConnectivity": connectivity}
        script = "pcb_pre_fab_checklist.js" if preflight else "export_fab_bundle.js"
        args = ["invoke", "--cli-bin", "fake", "run", "--session", "test", "--json",
                "--script", str(SCRIPTS / "eda" / script)]
        if not preflight:
            args += ["--config-var", "__FAB_CFG__", "--config-json", json.dumps(config)]
        response = {"ok": True, "value": value}
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "files"
            if unpack:
                args += ["--unpack-to", str(dest)]
            with patch.object(eda_invoke, "call_cli_json", return_value=(0, response)) as call, \
                 patch.object(sys, "argv", args), contextlib.redirect_stdout(io.StringIO()) as output:
                status = eda_invoke.main()
            call.assert_called_once()
            report = json.loads(output.getvalue())
            self.assertEqual(status, 0 if valid else 1, report)
            self.assertIs(report["ok"], valid, report)
            if not valid:
                self.assertTrue(report["error"])
                self.assertFalse(list(dest.glob("*")))
            elif unpack:
                self.assertEqual({p.name for p in dest.iterdir()}, set(value["files"]))

    def test_complete_bundle(self):
        for connectivity in (False, True):
            self.invoke(bundle(connectivity), connectivity=connectivity, unpack=True, valid=True)

    def test_preflight_requires_explicit_success_and_zero_counts(self):
        passed = {"ok": True, "ratlines": 0, "drcViolations": 0}
        self.invoke(passed, preflight=True, valid=True)
        for value in (None, {}, {"ok": True}, {**passed, "drcViolations": False},
                      {**passed, "ratlines": None}, {**passed, "failures": ["Open outline"]}):
            with self.subTest(value=value):
                self.invoke(value, preflight=True)

    def test_empty_value_or_files_even_without_unpack(self):
        for value in (None, {}, {**bundle(), "files": {}}, {**bundle(), "files": None}):
            with self.subTest(value=value):
                self.invoke(value)

    def test_missing_file_rejected_before_unpack(self):
        for name in bundle(True)["files"]:
            with self.subTest(name=name):
                connectivity = name.endswith((".net", ".ipc"))
                value = bundle(connectivity)
                del value["files"][name]
                self.invoke(value, connectivity=connectivity, unpack=True)

    def test_invalid_export_even_without_unpack(self):
        for name, changes in [
            ("V1_BOM.csv", {"data": ""}),
            ("V1_BOM.csv", {"data": "  "}),
            ("V1_Gerber.zip", {"data": None}),
            ("V1_Gerber.zip", {"data": "!!!!"}),
            ("V1_PickAndPlace.csv", {"encoding": "base64"}),
            ("V1_BOM.xlsx", {"encoding": "utf8"}),
        ]:
            with self.subTest(name=name, changes=changes):
                value = bundle()
                value["files"][name].update(changes)
                self.invoke(value)
        self.invoke({**bundle(), "prefix": "V2"})


if __name__ == "__main__":
    unittest.main()
