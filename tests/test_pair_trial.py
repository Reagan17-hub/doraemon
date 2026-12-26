"""PairLab end-to-end requests, guarded copy publication and offline verification."""

import base64
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import pair_trial as tool
import plane_trial as plane
import trace_trial as trace
from layout_compare import decode
from test_pair_geometry import EX, NET, RULES, load
from test_trace_trial import native_project, pcb_file, rec


def pair_records(view):
    return "".join(
        rec("NET", json.dumps(["NET", row[key]]), differentialName=row["name"], isPositiveNet=positive)
        for row in view.rules["differentialPairs"]
        for key, positive in (("positiveNet", True), ("negativeNet", False))
    )


class Editor:
    """Replay genuine exports at the editor boundary, including a simulated failed autosave."""

    def __init__(self, binary, index, pcb):
        self.binary, self.index = binary, index
        self.scope = {"projectId": "owned", "pcbUuid": pcb}
        self.key = index.parent.parent.name
        self.file = index.parent / "pcb/PCB1.epcb2"

    @contextmanager
    def open(self):
        yield self

    def owned(self, items):
        assert items == {"sid": "owned"}

    def get(self):
        return load("joined" if self.key in self.attempts else self.base)

    def capture(self):
        data = self.get()[0].data
        data.pop("planeExport")
        return data

    def invoke(self, name, var, cfg):
        assert all(v == cfg[k] for k, v in self.scope.items())
        if name == "export_plane":
            view, archive = self.get()
            assert var == "__PLANE_EXPORT__" and cfg["net"] == "GND"
            return dict(
                ok=True,
                **self.scope,
                pour=view.data["planeExport"]["pour"],
                zip=base64.b64encode(archive).decode(),
            )
        assert name == "route_pair_trial" and var == "__PAIR_TRIAL__"
        assert (
            cfg["nets"] == ["A_P", "A_N"] and cfg["pair"] == "PAIR_A" and cfg["copyName"] == self.index.stem
        )
        assert self.key not in self.attempts
        self.attempts.append(self.key)
        check = {
            "ok": True,
            "state": "passed",
            "failedItems": 0,
            "totalCount": 0,
            "ratlines": 0,
            "violations": [],
        }
        if self.key in self.reject:
            self.file.write_bytes(b"autosaved by an unsuccessful editor")
            return {
                "ok": False,
                "saved": False,
                "before": check,
                "after": dict(check, ok=False, ratlines=1),
            }
        view = self.get()[0]
        self.file.write_text(pcb_file(view) + pair_records(view), encoding="utf8")
        return dict(
            ok=True,
            saved=True,
            before=check,
            after=check,
            **self.scope,
            removed=len(cfg["remove"]),
            added=len(cfg["add"]),
        )


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        Editor.attempts = []
        Editor.base = "wide"
        Editor.reject = {"pair-03"}
        view = load(Editor.base)[0]
        self.project = native_project(self.root / "输入 工程", view)
        self.pcb = self.project.parent / "pcb/PCB1.epcb2"
        self.pcb.write_text(pcb_file(view) + pair_records(view), encoding="utf8")
        self.original = trace.source_files(self.project)
        self.out = self.root / "试修"
        self.policy = EX / "policy.json"
        self.args = SimpleNamespace(
            action="run",
            cli_bin=None,
            project=self.project,
            net=NET,
            policy=self.policy,
            out_dir=self.out,
            reference="GND",
        )

    def run_live(self):
        with (
            patch.object(plane, "CopySession", Editor),
            patch.object(plane, "resolve_cli_bin", return_value="local"),
            patch.object(plane, "unopened"),
            patch.object(trace, "unopened"),
            patch.object(tool, "sessions", return_value={"sid": "owned"}),
        ):
            result = tool.run(self.args)
        self.assertEqual(trace.source_files(self.project), self.original)
        return result

    def verify(self, path=None):
        return plane.verify(path or self.out, self.project, NET, self.policy, method=tool.METHOD)[0]

    def test_readonly_capture_preserves_project(self):
        self.args.action = "capture"
        info = self.run_live()
        self.assertEqual(len(info["pairs"]), 2)
        self.assertEqual(Editor.attempts, [])
        self.assertFalse((self.out / "baseline").exists())
        self.assertEqual((self.out / "verified.net").read_bytes(), NET.read_bytes())

    def test_rejected_autosave_is_discarded_and_good_evidence_replays_elsewhere(self):
        keep = self.run_live()
        self.assertEqual(Editor.attempts, ["pair-02", "pair-03"])
        self.assertEqual(keep["decision"], "keep")
        self.assertTrue((self.out / keep["selectedProject"]).is_file())
        self.assertFalse(any(self.out.glob("pair-03*")))
        self.assertEqual(keep["attempts"][1]["status"], "rejected")
        self.assertTrue(keep["checkedOriginal"] and keep["checkedNetlist"] and keep["checkedPolicy"])
        destination = self.root / "可移动 证据"
        shutil.copytree(self.out, destination)
        with patch.object(plane, "CopySession", side_effect=AssertionError("unexpected editor")):
            self.assertEqual(self.verify(destination), keep)
        html = (self.out / "review.html").read_text(encoding="utf8")
        self.assertIn(keep["selectedProject"], html)
        self.assertIn(keep["attempts"][0]["snapshotSha256"], html)
        self.assertNotIn(str(self.root), html)

    def test_all_bad_does_not_keep_any_file_from_the_failed_projects(self):
        Editor.reject = {"pair-02", "pair-03"}
        result = self.run_live()
        self.assertEqual(result["decision"], "reject")
        self.assertIsNone(result["selectedProject"])
        self.assertEqual(list(self.out.glob("pair-*")), [])
        self.assertFalse(self.verify()["ok"])

    def test_wrong_native_polarity_stops_before_edit(self):
        content = self.pcb.read_text(encoding="utf8").replace(
            '"isPositiveNet": true', '"isPositiveNet": false', 1
        )
        self.pcb.write_text(content, encoding="utf8")
        with self.assertRaisesRegex(ValueError, "polarity"):
            self.run_live()
        self.assertFalse(self.out.exists())
        self.assertFalse(Editor.attempts)

    def test_passing_drc_cannot_select_a_different_position(self):
        Editor.reject = {"pair-02"}  # Replay pair-02 copper when pair-03 was requested.
        with self.assertRaisesRegex(ValueError, "Copper differs"):
            self.run_live()
        self.assertFalse(self.out.exists())
        self.assertEqual(trace.source_files(self.project), self.original)

    def test_do_not_write_inside_original_project(self):
        self.args.out_dir = self.project.parent / "trial"
        with self.assertRaisesRegex(ValueError, "outside"):
            self.run_live()
        self.assertEqual(trace.source_files(self.project), self.original)

    def test_mixed_or_modified_evidence_is_not_replayable(self):
        result = self.run_live()
        for name in [
            "trial.json",
            "review.html",
            "plan.json",
            "verified.net",
            "policy.json",
            "pair-02.json",
            "pair-02.zip",
            "baseline.zip",
            result["selectedProject"],
        ]:
            path = self.out / name
            old = path.read_bytes()
            try:
                path.write_bytes(old + b" ")
                with self.subTest(name=name), self.assertRaises(ValueError):
                    self.verify()
            finally:
                path.write_bytes(old)
        (self.out / "pair-03.zip").write_bytes(b"unexpected")
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            self.verify()

    def test_external_inputs_are_independently_compared(self):
        self.run_live()
        for field, src in [("net", NET), ("external_policy", self.policy)]:
            file = self.root / field
            file.write_bytes(src.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "External"):
                plane.verify(self.out, method=tool.METHOD, **{field: file})
        self.pcb.write_bytes(self.pcb.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "External project"):
            self.verify()


class Compare(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "对比.html"

    @staticmethod
    def files(name):
        return EX / (name + ".json"), EX / (name + ".layers.zip")

    def args(self, base, names, policy="policy"):
        a, b = self.files(base)
        return SimpleNamespace(
            action="compare",
            net=NET,
            snapshot=a,
            gerber=b,
            policy=EX / (policy + ".json"),
            candidate=[self.files(n) for n in names],
            out_json=None,
            out_html=self.out,
        )

    def test_all_results_show_measured_blockers_and_only_eligible_files_rank(self):
        result = tool.compare(self.args("stagger", ["fast10", "tight", "joined", "auto1"]))
        self.assertEqual(result["comparison"]["ranking"], ["joined", "tight"])
        self.assertEqual(result["selectedFile"], "joined")
        self.assertIsNone(result["positions"][0]["localSkewMm"])
        self.assertIsNone(result["stop"])
        self.assertIn("axis", result["positions"][0]["blocked"])
        self.assertIn("stagger", self.out.read_text(encoding="utf8"))
        with self.assertRaises(FileExistsError):
            tool.compare(self.args("wide", ["joined"]))

    def test_close_parallel_run_changes_the_preferred_candidate(self):
        args = self.args("nearLong", ["nearShort", "nearSplit"], "watch")
        result = tool.compare(args)
        self.assertEqual(result["selectedFile"], "nearShort")
        self.assertEqual(result["comparison"]["ranking"], ["nearShort"])
        watch = decode(args.policy.read_bytes())
        watch.pop("parallelWatch")
        args.policy = self.root / "control.json"
        args.policy.write_bytes(trace.encoded(watch))
        args.out_html = None
        control = tool.compare(args)
        self.assertEqual(control["decision"], "unchanged")
        self.assertEqual(control["selectedFile"], "nearLong")

    def test_console_separates_pair_gap_from_neighbour_clearance_and_empty_watch(self):
        args = self.args("nearFar", ["nearLong"], "watch")
        with redirect_stdout(io.StringIO()) as output:
            tool.show(tool.compare(args))
        lines = output.getvalue()
        self.assertIn("对内最近边距 0.24889 mm", lines)
        self.assertIn("A_N  最近邻线 B_P  1.01600 mm  观察范围内无并行段", lines)
        self.assertIn("A_N  最近邻线 B_P  0.25400 mm", lines)
        self.assertIn("并行 A_N / B_P  最长 6.85800 mm  累计 6.85800 mm", lines)
        args.out_html = None
        args.policy = EX / "policy.json"
        with redirect_stdout(io.StringIO()) as output:
            tool.show(tool.compare(args))
        self.assertNotIn("观察范围内无并行段", output.getvalue())

    def test_duplicate_names_or_unpaired_archives_do_not_export_a_winner(self):
        args = self.args("wide", ["wide"])
        with self.assertRaisesRegex(ValueError, "distinct"):
            tool.compare(args)
        args.candidate = [(self.files("tight")[0], self.files("wide")[1])]
        with self.assertRaisesRegex(ValueError, "Mixed"):
            tool.compare(args)
        self.assertFalse(self.out.exists())

    def test_protected_copper_must_be_identical(self):
        # The candidate is a valid PairLab export, but B cannot be treated as changed A.
        args = self.args("wide", ["joined"])
        args.policy = self.root / "locked.json"
        args.policy.write_bytes(
            trace.encoded(dict(RULES, pair="PAIR_B", positive="J3.2/J4.2", negative="J3.3/J4.3"))
        )
        with self.assertRaisesRegex(ValueError, "Copper differs"):
            tool.compare(args)
        self.assertFalse(self.out.exists())

    def test_rejection_status_and_json_on_bad_input(self):
        for case, code in [("wide", 1), ("joined", 0), ("typo", 2)]:
            file, art = self.files(case)
            out = io.StringIO()
            with redirect_stdout(out):
                rc = tool.main(
                    [
                        "check",
                        "--snapshot",
                        str(file),
                        "--gerber",
                        str(art),
                        "--net",
                        str(NET),
                        "--policy",
                        str(EX / "policy.json"),
                        "--json",
                    ]
                )
            self.assertEqual(rc, code)
            self.assertEqual(
                json.loads(out.getvalue())["decision"], {1: "review", 0: "clear", 2: "stop"}[code]
            )

    def test_no_unescaped_data_in_html(self):
        args = self.args("wide", ["tight"])
        src, z = args.candidate[0]
        fname = self.root / "a&b.json"
        shutil.copy(src, fname)
        args.candidate = [(fname, z)]
        result = tool.compare(args)
        self.assertEqual(result["selectedFile"], "a&b")
        self.assertIn(r"a\u0026b", self.out.read_text(encoding="utf8"))
        self.assertNotIn("a&b", self.out.read_text(encoding="utf8"))
