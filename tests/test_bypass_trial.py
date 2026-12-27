"""Round-trip a closed LoopLab with real native readbacks at the mocked client boundary."""

import base64
import copy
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
import bypass_trial as tool
import plane_trial as plane
import trace_trial as trace
from layout_compare import decode
from layout_support import bypass_geometry as geo
from layout_support import looplab
from test_bypass_geometry import EX, NET, POLICY, load
from test_trace_trial import native_project, pcb_file, rec


def pcb(view, fault=None):
    native = copy.deepcopy(view)
    cap = native.parts["C1"]
    x, y = (v / 10 for v in geo.origin(cap))
    cap.update(x_mm=(x + (0.001 if fault == "origin" else 0)) * 0.0254, y_mm=y * 0.0254)
    return pcb_file(native, fault) + rec(
        "ATTR",
        "designator",
        keyVisible=False,
        value="C1",
        locked=False,
        parentId=cap["primitiveId"],
        x=x - 100 + int(fault == "label"),
        y=y + 5,
    )


class Editor:
    def __init__(self, binary, index, uid):
        self.binary = binary
        self.index = index
        self.name = index.parent.parent.name
        self.scope = dict(projectId="owned", pcbUuid=uid)
        self.file = index.parent / "pcb/PCB1.epcb2"

    @contextmanager
    def open(self):
        yield self

    def owned(self, items):
        assert items == {"ours"}

    def load(self):
        return load(self.outputs[self.name] if self.name in self.edits else self.source)

    def capture(self):
        view, _ = self.load()
        view.data.pop("planeExport")
        return view.data

    def invoke(self, action, variable, cfg):
        assert all(cfg[k] == v for k, v in self.scope.items())
        if action == "export_plane":
            view, art = self.load()
            assert cfg["net"] == "GND"
            return dict(
                ok=True,
                **self.scope,
                pour=view.data["planeExport"]["pour"],
                zip=base64.b64encode(art).decode(),
            )
        assert action == "route_bypass_trial" and variable == "__BYPASS_TRIAL__"
        assert (
            cfg["ref"] == "C1"
            and cfg["ic"]["designator"] == "U1"
            and cfg["cap"]["supplierPart"] == "C14663"
        )
        assert cfg["copyName"] == self.index.stem and cfg["nets"] == ["V3V3", "GND"]
        assert self.name not in self.edits
        self.edits.append(self.name)
        ok = dict(ok=True, ratlines=0, failedItems=0, totalCount=0, state="passed", violations=[])
        if self.name in self.failed:
            self.file.write_bytes(b"unsafe autosave")
            return dict(ok=False, saved=False, before=ok, after=dict(ok, ok=False, ratlines=1))
        self.file.write_text(pcb(self.load()[0], self.problem), encoding="utf8")
        return dict(
            ok=True,
            saved=True,
            before=ok,
            after=ok,
            **self.scope,
            added=len(cfg["add"]),
            removed=len(cfg["remove"]),
        )


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.out = self.root / "试修"
        self.policy = self.root / "limits.json"
        Editor.failed = set()
        Editor.edits = []
        Editor.problem = None
        self.make("far", POLICY, {"cap-03": "left", "cap-01": "near"})

    def make(self, name, policy, outputs):
        Editor.source = name
        Editor.outputs = outputs
        view = load(name)[0]
        self.project = native_project(self.root / ("源 " + name), view)
        (self.project.parent / "pcb/PCB1.epcb2").write_text(pcb(view), encoding="utf8")
        self.initial = trace.source_files(self.project)
        self.policy.write_bytes(trace.encoded(policy))
        self.args = SimpleNamespace(
            action="run", cli_bin=None, project=self.project, net=NET, policy=self.policy, out_dir=self.out
        )

    def live(self):
        with (
            patch.object(plane, "CopySession", Editor),
            patch.object(plane, "unopened"),
            patch.object(plane, "resolve_cli_bin", return_value="fake"),
            patch.object(trace, "unopened"),
            patch.object(tool, "sessions", return_value={"ours"}),
        ):
            outcome = tool.run(self.args)
        self.assertEqual(trace.source_files(self.project), self.initial)
        return outcome

    def replay(self):
        return plane.verify(self.out, self.project, NET, self.policy, method=tool.METHOD)[0]

    def test_two_sites_and_portable_project(self):
        result = self.live()
        self.assertEqual(Editor.edits, ["cap-03", "cap-01"])
        self.assertEqual(result["decision"], "keep")
        self.assertTrue(result["selectedProject"].startswith("cap-03/"))
        self.assertTrue((self.out / result["selectedProject"]).is_file())
        self.assertEqual(result["coverage"]["before"], result["coverage"]["after"])
        self.assertEqual(len(result["coverage"]["after"]["groups"]), 4)
        self.assertTrue(result["checkedOriginal"] and result["checkedNetlist"] and result["checkedPolicy"])
        self.out = Path(shutil.copytree(self.out, self.root / "Portable result"))
        with patch.object(plane, "CopySession", side_effect=AssertionError("must be offline")):
            self.assertEqual(result, self.replay())
        self.assertNotIn(str(self.root), (self.out / "review.html").read_text(encoding="utf8"))

    def test_export_failure_replays_without_publishing_that_project(self):
        self.make(
            "marked", dict(POLICY, priority="powerMm"), {"cap-02": "marked-right", "cap-03": "marked-left"}
        )
        result = self.live()
        self.assertEqual([a["status"] for a in result["attempts"]], ["review", "verified"])
        self.assertTrue(result["selectedProject"].startswith("cap-03/"))
        self.assertNotIn("project", result["attempts"][0])
        self.assertFalse((self.out / "cap-02").exists())
        self.assertTrue((self.out / "cap-02.zip").is_file())
        self.assertEqual(self.replay(), result)
        (self.out / "cap-02").mkdir()
        with self.assertRaisesRegex(ValueError, "candidate evidence"):
            self.replay()

    def test_cannot_drop_an_eligible_project_as_a_review_row(self):
        self.live()
        path = self.out / "trial.json"
        info = decode(path.read_bytes())
        info["attempts"][0]["status"] = "review"
        path.write_bytes(trace.encoded(info))
        with self.assertRaisesRegex(ValueError, "eligible copy"):
            self.replay()

    def test_drc_fallback_and_no_autosaved_project(self):
        Editor.failed = {"cap-03"}
        result = self.live()
        self.assertEqual(result["attempts"][0]["status"], "rejected")
        self.assertTrue(result["selectedProject"].startswith("cap-01/"))
        self.assertFalse(list(self.out.glob("cap-03*")))
        self.assertEqual(result, self.replay())

    def test_all_bad_retains_only_baseline(self):
        Editor.failed = set(Editor.outputs)
        result = self.live()
        self.assertEqual(result["decision"], "reject")
        self.assertFalse(result["ok"])
        self.assertFalse(list(self.out.glob("cap-*")))
        self.assertIsNone(self.replay()["selectedProject"])

    def test_stay_in_place(self):
        self.make("hook", dict(POLICY, offsetsMil=[]), {"cap-00": "near"})
        result = self.live()
        self.assertEqual(Editor.edits, ["cap-00"])
        self.assertEqual(result["attempts"][0]["measured"]["centerMil"], result["baseline"]["centerMil"])

    def test_unchanged_and_no_edit(self):
        self.make("left", dict(POLICY, offsetsMil=[]), {})
        self.assertEqual(self.live()["decision"], "unchanged")
        self.assertEqual(Editor.edits, [])

    def test_changed_attribute_or_unrecorded_native_translation_fails(self):
        for issue in ("label", "origin", "copper", "rules"):
            Editor.problem = issue
            Editor.edits = []
            with self.subTest(issue=issue), self.assertRaises(ValueError):
                self.live()
            self.assertFalse(self.out.exists())
            self.assertEqual(trace.source_files(self.project), self.initial)

    def test_unplanned_position_and_original_edits_fail_closed(self):
        Editor.outputs["cap-03"] = "right"
        with self.assertRaisesRegex(ValueError, "translation"):
            self.live()
        self.assertFalse(self.out.exists())
        self.args.out_dir = self.project.parent / "wrong"
        with self.assertRaises(ValueError):
            self.live()

    def test_edited_evidence_or_external_limits(self):
        self.live()
        doc = self.out / "review.html"
        previous = doc.read_bytes()
        doc.write_bytes(previous + b"delta")
        with self.assertRaisesRegex(ValueError, "Report"):
            self.replay()
        doc.write_bytes(previous)
        self.policy.write_bytes(trace.encoded(dict(POLICY, maxReturnMm=8.0)))
        with self.assertRaisesRegex(ValueError, "policy"):
            self.replay()

    def test_demo_refuses_populated_file_project_before_opening(self):
        with (
            patch.object(looplab, "unopened"),
            patch.object(looplab, "resolve_cli_bin", return_value="client"),
            patch.object(looplab, "CopySession") as session,
        ):
            with self.assertRaises((ValueError, KeyError)):
                looplab.demo(self.args, tool.METHOD)
            session.assert_not_called()
        self.assertFalse(self.out.exists())


class Comparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "方案.html"

    def compare(self, first, *candidates, policy="policy"):
        def snap(k):
            return EX / (k + ".json")

        def archive(k):
            return EX / (k + ".layers.zip")

        return tool.run(
            SimpleNamespace(
                action="compare",
                snapshot=snap(first),
                gerber=archive(first),
                net=NET,
                policy=snap(policy),
                candidate=[(snap(k), archive(k)) for k in candidates],
                out_html=self.out,
                out_json=None,
            )
        )

    def test_gerber_veto_is_applied_before_recommendation(self):
        result = self.compare("marked", "marked-right", "marked-left", policy="power-first")
        self.assertEqual(result["selectedFile"], "marked-left")
        self.assertEqual(result["positions"][0]["failures"], ["minTextGapMm"])
        self.assertTrue(self.out.exists())
        data = self.out.read_bytes()
        with self.assertRaises((OSError, ValueError)):
            self.compare("far", "near", "left")
        self.assertEqual(self.out.read_bytes(), data)

    def test_a_shorter_but_failed_original_does_not_block_repair(self):
        options = dict(
            snapshot=EX / "marked-right.json",
            gerber=EX / "marked-right.layers.zip",
            net=NET,
            policy=EX / "silk-repair.json",
            out_html=None,
            out_json=None,
        )
        status = tool.run(SimpleNamespace(action="check", **options))
        self.assertFalse(status["ok"])
        self.assertFalse(status["baseline"]["eligible"])
        self.assertEqual(status["baseline"]["failures"], ["minTextGapMm"])
        trial = tool.run(SimpleNamespace(action="plan", **options))
        self.assertEqual(trial["shortlist"][0]["name"], "cap-01")
        self.assertTrue(all(row["powerMm"] > trial["baseline"]["powerMm"] for row in trial["positions"]))
        selected = self.compare("marked-right", "marked-left", policy="silk-repair")
        self.assertEqual(selected["selectedFile"], "marked-left")

    def test_no_good_export_and_no_silent_drop_of_bad_label(self):
        result = self.compare("marked", "marked-right", policy="power-first")
        self.assertEqual(result["decision"], "reject")
        self.assertIsNone(result["selectedFile"])
        self.assertEqual(result["comparison"]["ranking"], [])

    def test_unrelated_legend_or_duplicate_names_rejected(self):
        with self.assertRaisesRegex(ValueError, "legend|ink|silk"):
            self.compare("far", "marked")
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.compare("far", "far")
        self.assertFalse(self.out.exists())
