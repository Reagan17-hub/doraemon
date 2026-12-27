"""Exercise SeriesLab save/reopen decisions with paired exports at a fake editor boundary."""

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
import plane_trial as copper
import series_trial as tool
import skill_router
import trace_trial as files
from layout_compare import Layout, decode
from layout_support import bypass_geometry as geo
from layout_support import looplab, serieslab, width_trial
from test_series_trial import BALANCED, EX, NET, POLICY, layers, snapshot
from test_trace_trial import native_project, pcb_file, rec

WIDTH = EX / "repair-width.json"


def native(view, fault=None):
    resistor = view.parts["R2"]
    x, y = (n / 10 for n in geo.origin(resistor))
    resistor.update(x_mm=x * 0.0254, y_mm=y * 0.0254)
    result = pcb_file(view, fault) + rec(
        "ATTR",
        "designator",
        keyVisible=False,
        value="R2",
        locked=False,
        parentId=resistor["primitiveId"],
        x=x + 6 + int(fault == "silk"),
        y=y - 72,
    )
    if fault in ("groupId", "partitionId", "startX", "width"):
        lines = result.splitlines(keepends=True)
        for i, row in enumerate(lines):
            if '"LINE"' in row and '"IN"' in row:
                header, data = row.strip().rstrip("|").split("||", 1)
                record = json.loads(data)
                if fault in ("startX", "width"):
                    record[fault] += 1e-8 / 0.0254
                else:
                    record[fault] = 7 if fault == "groupId" else "restricted"
                lines[i] = header + "||" + json.dumps(record) + "|\n"
                break
        else:
            raise AssertionError("Missing IN trace")
        result = "".join(lines)
    if fault == "xnet":
        result += rec("X_NET", "sensitive", length=100)
    return result


class Client:
    def __init__(self, binary, index, uid):
        self.binary, self.index = binary, index
        self.scope = {"projectId": "owned", "pcbUuid": uid}
        self.tag = index.parent.parent.name
        self.file = index.parent / "pcb/PCB1.epcb2"

    @contextmanager
    def open(self):
        yield self

    def owned(self, available):
        assert available == {"owned"}

    @property
    def board(self):
        return self.drawn[self.tag] if self.tag in self.edits else self.start

    def capture(self):
        raw = Layout.load(snapshot(self.board)).data
        raw.pop("planeExport")
        return raw

    def invoke(self, action, var, cfg):
        assert all(cfg[k] == v for k, v in self.scope.items())
        if action == "export_plane":
            view = Layout.load(snapshot(self.board))
            return dict(
                ok=True,
                **self.scope,
                pour=view.data["planeExport"]["pour"],
                zip=base64.b64encode(layers(self.board).read_bytes()).decode(),
            )
        assert self.tag not in self.edits and cfg["copyName"] == self.index.stem
        self.edits.append(self.tag)
        ok = {
            "ok": True,
            "ratlines": 0,
            "failedItems": 0,
            "totalCount": 0,
            "state": "passed",
            "violations": [],
        }
        if self.tag in self.failed:
            self.file.write_bytes(b"unsafe autosave")
            return {"ok": False, "saved": False, "before": ok, "after": dict(ok, ok=False, ratlines=1)}
        if action == "retune_trace":
            assert var == "__WIDTH_TRIAL__" and cfg["net"] == "DRV"
            assert cfg["ends"] == ["U1.4", "R2.1"]
            delta = cfg.get("merge", cfg)
        else:
            assert action == "route_bypass_trial" and var == "__SERIES_TRIAL__"
            assert cfg["driver"]["designator"] == "U1" and cfg["receiver"]["designator"] == "U2"
            assert cfg["resistor"]["designator"] == "R2" and cfg["nets"] == ["DRV", "LINK"]
            delta = cfg
        self.file.write_text(native(Layout.load(snapshot(self.board)), self.fault), encoding="utf8")
        return dict(
            ok=True,
            saved=True,
            before=ok,
            after=ok,
            **self.scope,
            added=len(delta["add"]),
            removed=1 if self.fault == "counts" else len(delta["remove"]),
        )


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.out = self.root / "试画"
        self.make("far", POLICY, {"res-01": "near", "res-02": "spaced"})

    def make(self, name, policy, results, fault=None):
        Client.failed, Client.edits, Client.fault = set(), [], fault
        Client.start, Client.drawn = name, results
        view = Layout.load(snapshot(name))
        self.project = native_project(self.root / ("源 " + name), view)
        (self.project.parent / "pcb/PCB1.epcb2").write_text(native(view, fault), encoding="utf8")
        self.initial = files.source_files(self.project)
        self.args = SimpleNamespace(
            action="run", cli_bin=None, project=self.project, net=NET, policy=policy, out_dir=self.out
        )

    def live(self):
        with (
            patch.object(copper, "CopySession", Client),
            patch.object(copper, "unopened"),
            patch.object(copper, "resolve_cli_bin", return_value="offline"),
            patch.object(files, "unopened"),
            patch.object(tool, "sessions", return_value={"owned"}),
            patch.object(width_trial, "sessions", return_value={"owned"}),
        ):
            value = tool.run(self.args)
        self.assertEqual(files.source_files(self.project), self.initial)
        return value

    def replay(self, report=False):
        opt = SimpleNamespace(
            action="report" if report else "verify",
            project=self.project,
            net=self.args.net,
            dir=self.out,
            policy=self.args.policy,
            out_html=self.root / "copy.html",
        )
        with patch.object(copper, "CopySession", side_effect=AssertionError("must be offline")):
            return tool.run(opt)

    def test_translation_replays_offline_after_moving_the_output(self):
        result = self.live()
        self.assertEqual(Client.edits, ["res-01", "res-02"])
        self.assertEqual(result["decision"], "keep")
        self.assertTrue(result["selectedProject"].startswith("res-01/"))
        self.assertAlmostEqual(result["attempts"][0]["measured"]["sourceMm"], 1.88214)
        self.out = Path(shutil.copytree(self.out, self.root / "已归档"))
        self.assertTrue((self.out / result["selectedProject"]).is_file())
        self.assertEqual(result, self.replay(report=True))
        self.assertEqual((self.root / "copy.html").read_bytes(), (self.out / "review.html").read_bytes())

    def test_failed_leader_cannot_leave_autosaved_copper(self):
        Client.failed = {"res-01"}
        result = self.live()
        self.assertTrue(result["selectedProject"].startswith("res-02/"))
        self.assertEqual([r["status"] for r in result["attempts"]], ["rejected", "verified"])
        self.assertFalse(list(self.out.glob("res-01*")))
        self.assertEqual(result, self.replay())

    def test_merging_changes_the_count_but_not_the_length(self):
        self.make("neck120", WIDTH, {"res-width": "widened"})
        value = self.live()
        self.assertEqual(value, self.replay())
        (attempt,) = value["attempts"]
        self.assertEqual((attempt["removed"], attempt["added"], attempt["status"]), (3, 1, "verified"))
        self.assertEqual(value["baseline"]["lengthMm"], attempt["measured"]["lengthMm"])
        self.assertEqual(value["baseline"]["width"]["totalMm"], 3.048)
        self.assertEqual(attempt["measured"]["width"]["totalMm"], 0)
        bad = self.out / "trial.json"
        edited = decode(bad.read_bytes())
        edited["attempts"][0]["removed"] = 1
        bad.write_bytes(files.encoded(edited))
        with self.assertRaises(ValueError):
            self.replay()

    def test_single_width_edit_persists_and_cannot_swap_in_another_export(self):
        policy = self.root / "step.json"
        policy.write_bytes(files.encoded(dict(decode(WIDTH.read_bytes()), toMil=9.5)))
        self.make("neck120", policy, {"res-width": "step95"})
        value = self.live()
        self.assertEqual(value, self.replay())
        self.assertEqual(value["attempts"][0]["removed"], 1)
        self.assertEqual(value["attempts"][0]["measured"]["width"]["minWidthMm"], 0.2413)
        (self.out / "res-width.zip").write_bytes(layers("widened").read_bytes())
        with self.assertRaises(ValueError):
            self.replay()

    def test_no_write_when_width_within_allowance(self):
        self.make("neck20", WIDTH, {})
        self.assertEqual(self.live()["decision"], "unchanged")
        self.assertEqual(Client.edits, [])
        self.assertIsNone(self.replay()["selectedProject"])

    def test_all_failures_leave_only_the_original(self):
        self.make("neck120", WIDTH, {"res-width": "widened"})
        Client.failed = {"res-width"}
        result = self.live()
        self.assertEqual(result["decision"], "reject")
        self.assertIsNone(result["selectedProject"])
        self.assertFalse(list(self.out.glob("res-*")))
        self.assertEqual(result, self.replay())

    def test_native_disagrees_with_clean_memory_or_receipt(self):
        self.make("neck120", WIDTH, {"res-width": "widened"})
        for fault, on_disk in (
            (None, "neck120"),
            ("counts", "widened"),
            ("copper", "widened"),
            ("silk", "widened"),
            (None, "step95"),
        ):
            Client.edits, Client.fault, Client.drawn = [], fault, {"res-width": on_disk}
            with self.subTest(fault=fault, board=on_disk), self.assertRaises(ValueError):
                self.live()
            self.assertFalse(self.out.exists())
            self.assertEqual(files.source_files(self.project), self.initial)

    def test_existing_native_xnet_blocks_edit_before_writing(self):
        self.make("neck120", WIDTH, {"res-width": "widened"}, "xnet")
        with self.assertRaisesRegex(ValueError, "xNet"):
            self.live()
        self.assertFalse(self.out.exists())
        self.assertFalse(Client.edits)

    def test_unreported_native_groups_partitions_and_precise_copper(self):
        for trial in ("move", "width"):
            if trial == "width":
                self.make("neck120", WIDTH, {"res-width": "widened"})
            for key in ("groupId", "partitionId", "startX", "width"):
                Client.edits, Client.fault = [], key
                with (
                    self.subTest(trial=trial, key=key),
                    self.assertRaisesRegex(ValueError, "native copper|Native copper"),
                ):
                    self.live()
                self.assertFalse(self.out.exists())
                self.assertTrue(Client.edits)
                self.assertEqual(files.source_files(self.project), self.initial)

    def test_foreign_plan_report_or_policy_is_not_accepted(self):
        self.live()
        for fn in ("review.html", "plan.json", "baseline.zip", "res-01.json"):
            path = self.out / fn
            before = path.read_bytes()
            path.write_bytes(before + b"\n")
            with self.subTest(name=fn), self.assertRaises(ValueError):
                self.replay()
            path.write_bytes(before)
        self.args.policy = BALANCED
        with self.assertRaises(ValueError):
            self.replay()

    def test_demo_stops_before_opening_populated_projects(self):
        with (
            patch.object(looplab, "unopened"),
            patch.object(looplab, "resolve_cli_bin", return_value="offline"),
            patch.object(looplab, "CopySession") as client,
        ):
            self.args.variant = "inline"
            with self.assertRaises((ValueError, KeyError)):
                serieslab.demo(self.args, tool.METHOD)
            client.assert_not_called()
            self.assertFalse(self.out.exists())

    def test_find_specific_paths_and_keep_existing_generic_queries(self):
        for word in (
            "串联电阻离输出多远",
            "量测试点支线",
            "PCB 上的窄段",
            "trace stub",
            "源端串阻试位",
            "series resistor placement",
            "PCB neck-down",
            "IPC-D-356A 核对",
            "线宽越界长度",
            "同板路径筛选",
            "PCB 同时满足多条路径",
        ):
            with self.subTest(query=word):
                self.assertEqual(skill_router.find_tools(word)[0]["subcommand"], "series-trial")
        for word in ("路径长度", "串阻路径", "trace length"):
            self.assertEqual(skill_router.find_tools(word)[0]["subcommand"], "trace-trial")
        for word in ("软件宽度", "LED 串联电阻怎么算", "stub a database", "短路怎么办"):
            self.assertFalse(skill_router._series_query(word.replace(" ", "")))
            self.assertNotIn("series-trial", [m["subcommand"] for m in skill_router.find_tools(word, 1)])
