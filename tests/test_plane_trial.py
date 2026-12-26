"""Offline replay through the real native inventory, geometry and receipt checks."""

import base64
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import plane_trial as tool
import trace_trial as trial
from layout_compare import Layout, canonical, decode, digest
from test_plane_gerber import EX, read_pair
from test_trace_trial import native_project, pcb_file


class Recording:
    """Only the editor calls are simulated. Fixtures are captured from the real client."""

    edits = []
    reject = set()
    base = "notch"
    opened = 0
    bad_scope = False

    def __init__(self, binary, index, pcb):
        self.index = index
        self.file = index.parent / "pcb/PCB1.epcb2"
        self.scope = dict(projectId="example", pcbUuid=pcb)
        self.key = index.parent.parent.name

    @contextmanager
    def open(self):
        Recording.opened += 1
        yield self

    @property
    def pair(self):
        return read_pair("bridge" if self.key in self.edits else self.base)

    def capture(self):
        layout, _ = self.pair
        layout.data.pop("planeExport")
        return layout.data

    def invoke(self, name, var, cfg):
        assert name == "export_plane" and cfg == {**self.scope, "net": "GND"}
        view, z = self.pair
        reply = dict(
            ok=True, **self.scope, pour=view.data["planeExport"]["pour"], zip=base64.b64encode(z).decode()
        )
        if self.bad_scope:
            reply["pcbUuid"] = "another-project"
        return reply

    def edit(self, current, plan, proposal):
        assert self.key == proposal["name"] and self.key not in self.edits
        assert plan["mode"] == "slide" and current.data["tracks"] == read_pair(self.base)[0].data["tracks"]
        self.edits.append(self.key)
        clean = dict(ok=True, state="passed", ratlines=0, totalCount=0, failedItems=0, violations=[])
        if self.key in self.reject:
            self.file.write_bytes(b"autosaved invalid edit")
            return dict(
                before=clean,
                after={
                    **clean,
                    "ok": False,
                    "state": "failed",
                    "totalCount": 1,
                    "violations": [{"errorType": "Safe Spacing"}],
                },
                ok=False,
                saved=False,
            )
        view, _ = self.pair
        self.file.write_text(pcb_file(view), encoding="utf8")
        return dict(
            ok=True,
            saved=True,
            before=clean,
            after=clean,
            added=len(proposal["add"]),
            removed=len(proposal["remove"]),
        )


class PlaneTrial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = native_project(self.root / "基线 工程", read_pair("notch")[0])
        self.original = trial.source_files(self.project)
        self.out = self.root / "试修"
        self.args = SimpleNamespace(
            project=self.project,
            net=EX.parent / "PulseLab.net",
            policy=EX / "policy.json",
            cli_bin=None,
            out_dir=self.out,
            action="run",
        )
        Recording.edits = []
        Recording.reject = {"bend-04"}
        Recording.base = "notch"
        Recording.opened = 0
        Recording.bad_scope = False

    def launch(self):
        with (
            patch.object(trial, "unopened"),
            patch.object(tool, "unopened"),
            patch.object(tool, "CopySession", Recording),
            patch.object(tool, "resolve_cli_bin", return_value="client"),
        ):
            res = tool.live(self.args)
        self.assertEqual(trial.source_files(self.project), self.original)
        return res

    def test_keep_and_portable_replay(self):
        res = self.launch()
        self.assertEqual(res["decision"], "keep")
        self.assertEqual(res["selectedProject"], "bend-03/板 B/板 B.eprj3")
        self.assertEqual(Recording.edits, ["bend-03", "bend-04"])
        self.assertEqual(Recording.opened, 4)
        self.assertTrue(
            all(res[k] for k in ("checkedOriginal", "checkedNetlist", "checkedPolicy", "replayed"))
        )
        self.assertEqual(res["attempts"][1]["status"], "rejected")
        self.assertEqual(len(res["coverage"]["before"]["groups"]), 2)
        self.assertEqual(len(res["coverage"]["after"]["groups"]), 1)
        self.assertFalse((self.out / "bend-04").exists())
        self.assertFalse((self.out / "bend-04.json").exists())
        other = self.root / "new directory"
        shutil.copytree(self.out, other)
        with patch.object(tool, "CopySession", side_effect=AssertionError):
            replay, html = tool.verify(other)
        self.assertEqual(replay["selectedProject"], res["selectedProject"])
        self.assertFalse(replay["checkedOriginal"])
        self.assertEqual(html, (other / "review.html").read_bytes())
        self.assertIn("位置".encode(), html)
        self.assertNotIn(str(self.root).encode(), html)

    def test_only_capture_never_writes_to_copper(self):
        self.args.action = "capture"
        self.args.reference = "GND"
        self.args.signal = "FOUT"
        self.args.margin_mm = 0.1
        self.args.terminal_mm = 1.5
        result = self.launch()
        self.assertEqual(Recording.edits, [])
        self.assertEqual(Recording.opened, 1)
        self.assertEqual(result["flaggedPairs"], 1)
        self.assertEqual(
            {p.name for p in self.out.iterdir()},
            {"baseline.zip", "baseline.json", "verified.net", "scan.json"},
        )
        board = Layout.load(self.out / "baseline.json")
        self.assertEqual(
            board.data["planeExport"]["gerberSha256"], digest((self.out / "baseline.zip").read_bytes())
        )

    def test_no_saved_rejected_project_even_when_editor_autosaves(self):
        Recording.reject.add("bend-03")
        r = self.launch()
        self.assertEqual(r["decision"], "reject")
        self.assertFalse(r["ok"])
        self.assertIsNone(r["selectedProject"])
        self.assertEqual(len(list(self.out.rglob("*.eprj3"))), 1)
        self.assertFalse(list(self.out.glob("bend-*")))
        self.assertEqual(tool.verify(self.out)[0]["decision"], "reject")

    def test_already_clear_avoids_new_edits(self):
        Recording.base = "bridge"
        self.args.project = self.project = native_project(self.root / "good", read_pair("bridge")[0])
        self.original = trial.source_files(self.project)
        self.assertEqual(self.launch()["decision"], "unchanged")
        self.assertEqual(Recording.edits, [])
        self.assertEqual(Recording.opened, 1)

    def test_hard_limit_does_not_relax_itself(self):
        limits = {**decode(self.args.policy.read_bytes()), "maxLengthMm": 12}
        self.args.policy = self.root / "short.json"
        self.args.policy.write_bytes(trial.encoded(limits))
        self.assertEqual(self.launch()["decision"], "reject")
        self.assertEqual(Recording.edits, [])

    def test_source_directory_or_existing_path(self):
        for parent in (self.project.parent, self.root):
            self.args.out_dir = parent if parent == self.root else parent / "nested"
            with self.assertRaisesRegex(ValueError, "fresh"):
                self.launch()
        self.assertFalse(Recording.opened)

    def test_bad_scope_cannot_publish(self):
        Recording.bad_scope = True
        with self.assertRaisesRegex(ValueError, "Mismatched"):
            self.launch()
        self.assertFalse(self.out.exists())
        self.assertFalse(Recording.edits)

    def test_offline_rejects_tampering(self):
        self.launch()
        for rel in (
            "review.html",
            "plan.json",
            "baseline.json",
            "bend-03.json",
            "baseline.zip",
            "bend-03.zip",
            "policy.json",
            "verified.net",
            "trial.json",
        ):
            target = self.out / rel
            old = target.read_bytes()
            target.write_bytes(old + b" ")
            with self.subTest(rel=rel), self.assertRaises(ValueError):
                tool.verify(self.out)
            target.write_bytes(old)
        (self.out / "bend-04").mkdir()
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            tool.verify(self.out)

    def test_cannot_reassign_winner_or_hide_a_failed_attempt(self):
        self.launch()
        record = self.out / "trial.json"
        original = decode(record.read_bytes())
        for edits in (
            dict(selectedProject="../source"),
            dict(attempts=original["attempts"][:1]),
            dict(index="..\\file.eprj3"),
            dict(coverage={}),
            dict(decision="unchanged"),
        ):
            record.write_bytes(trial.encoded({**original, **edits}))
            with self.assertRaises(ValueError):
                tool.verify(self.out)

    def test_mismatched_external_evidence(self):
        self.launch()
        invalid = self.root / "invalid.txt"
        invalid.write_bytes(b"not the input")
        for field in ("net", "external_policy"):
            with self.assertRaisesRegex(ValueError, "External"):
                tool.verify(self.out, **{field: invalid})
        self.project.write_bytes(self.project.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "External project"):
            tool.verify(self.out, self.project)

    def test_modified_native_copper_even_with_new_hash(self):
        self.launch()
        doc = self.out / "bend-03/板 B/pcb/PCB1.epcb2"
        doc.write_text(pcb_file(read_pair("bridge")[0], "copper"), encoding="utf8")
        record = self.out / "trial.json"
        data = decode(record.read_bytes())
        data["attempts"][0]["files"]["pcb/PCB1.epcb2"] = digest(doc.read_bytes())
        record.write_bytes(trial.encoded(data))
        with self.assertRaisesRegex(ValueError, "Native copper"):
            tool.verify(self.out)

    def test_native_fill_proof_survives_recomputed_file_hashes(self):
        self.launch()
        target = self.out / "bend-03/板 B/pcb/PCB1.epcb2"
        lines = target.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if '"POURED"' in line:
                head, body = line.split("||")
                row = json.loads(body[:-1])
                row["pourFill"][0]["path"][0][0] += 1
                lines[i] = head + "||" + canonical(row) + "|"
        target.write_text("\n".join(lines) + "\n", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "Saved native fill"):
            tool.verify(self.out)

    def test_checks_stop_on_conflicts(self):
        good = dict(ok=True, state="passed", ratlines=0, totalCount=0, failedItems=0, violations=[])
        self.assertTrue(tool.validate_checks(dict(before=good, after=good)))
        for row in (
            None,
            [],
            True,
            {k: v for k, v in good.items() if k != "violations"},
            dict(good, violations=False),
        ):
            with self.assertRaises(ValueError):
                tool.validate_checks(dict(before=good, after=row))
            with self.assertRaises(ValueError):
                tool.validate_checks(dict(before=row, after=good))
        for change in (
            {"ok": False},
            {"ok": False, "state": "unknown"},
            {"ratlines": 1},
            {"totalCount": True},
            {"violations": [{}]},
            {"failedItems": 1},
        ):
            with self.assertRaises(ValueError):
                tool.validate_checks(dict(before=good, after={**good, **change}))
