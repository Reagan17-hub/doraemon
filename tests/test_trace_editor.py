"""Check edit isolation and real JavaScript guard behaviour without a client."""
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import call, patch

SCRIPTS = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0, str(SCRIPTS))
from eda_invoke import compose_script
from layout_support import editor


class Sessions(unittest.TestCase):
    def setUp(self):
        self.path = (Path.cwd()/"trial/sample.eprj3").resolve()
        self.session = editor.CopySession("client", self.path, "board")
        self.owned = dict(headless=True, sessionId="ours", status="alive", origin="cli", path=str(self.path))
        self.other = dict(self.owned, sessionId="their", headless=False, origin="ui", path=str(self.path.parent/"user"))

    @contextmanager
    def generic_window(self, name="sample", project_uuid="project", pcb_uuid="board"):
        self.session.sid = "ours"
        active = {"ours": dict(self.owned, title="EasyEDA Pro")}
        inventory = dict(ok=True, project=dict(name=name, uuid=project_uuid), pcbDocuments=[dict(uuid=pcb_uuid)])
        opened = dict(ok=True, projectId="project", pcbUuid="board")
        with patch.object(editor, "sessions", return_value=active), \
             patch.object(editor, "time") as clock, patch.object(self.session, "invoke") as invoke:
            clock.monotonic.return_value = 100

            def advance(seconds):
                clock.monotonic.return_value += seconds

            def respond(script, *args):
                self.assertEqual(clock.monotonic.return_value, 112)
                return {"eprj3_project_bootstrap": inventory, "open_trial_pcb": opened}[script]

            clock.sleep.side_effect = advance
            invoke.side_effect = respond
            yield invoke

    def test_generic_title_waits_for_inventory_before_opening_linked_pcb(self):
        with self.generic_window() as invoke:
            self.session.ready()
            scope = {"projectId": "project", "pcbUuid": "board"}
            self.assertEqual(self.session.scope, scope)
            self.assertEqual(invoke.call_args_list, [
                call("eprj3_project_bootstrap"),
                call("open_trial_pcb", "__OPEN_TRIAL_PCB__", scope),
            ])

    def test_generic_title_rejects_wrong_inventory_before_activation(self):
        for invalid in (dict(name="live"), dict(project_uuid=""), dict(pcb_uuid="other")):
            with self.subTest(invalid=invalid), self.generic_window(**invalid) as invoke:
                with self.assertRaisesRegex(editor.EditorError, "Unexpected project name or PCB inventory"):
                    self.session.ready()
                invoke.assert_called_once_with("eprj3_project_bootstrap")
                self.assertIsNone(self.session.scope)

    def test_only_readonly_project_loading_is_polled(self):
        self.session.sid = "ours"
        active = {"ours": dict(self.owned, title="sample")}
        loading = dict(ok=False, code="PROJECT_LOADING")
        ready = dict(ok=True, project=dict(name="sample", uuid="p"), pcbDocuments=[dict(uuid="board")])
        with patch.object(editor, "sessions", return_value=active), patch.object(editor.time, "sleep"), \
             patch.object(self.session, "invoke") as invoke:
            invoke.side_effect = [loading, loading, ready, dict(ok=True, projectId="p", pcbUuid="board")]
            self.session.ready()
            self.assertEqual([c.args[0] for c in invoke.call_args_list],
                             ["eprj3_project_bootstrap"]*3 + ["open_trial_pcb"])
            invoke.reset_mock()
            invoke.side_effect = [loading]*8
            with self.assertRaisesRegex(editor.EditorError, "loading"):
                self.session.ready()
            self.assertEqual(invoke.call_count, 7)
            invoke.reset_mock()
            invoke.side_effect = [editor.EditorError("timeout")]
            with self.assertRaisesRegex(editor.EditorError, "timeout"):
                self.session.ready()
            self.assertEqual(invoke.call_count, 1)

    def test_duplicate_or_missing_active_ids_fail_closed(self):
        for bad in (None, {}, {"sessionId": " "}, {**self.other, "sessionId": "ours"}):
            with self.subTest(bad=bad), patch.object(editor, "call", return_value=[bad, self.owned]):
                with self.assertRaises(editor.EditorError):
                    editor.sessions("client")

    def test_reports_write_error_and_close_error_together(self):
        with patch.object(editor, "sessions", side_effect=[{}, {"ours": self.owned}]), \
             patch.object(editor, "call", side_effect=[self.owned, editor.EditorError("close failed")]), \
             patch.object(self.session, "ready"):
            with self.assertRaisesRegex(editor.EditorError, "save timed out.*close failed"), self.session.open():
                raise editor.EditorError("save timed out")

    def test_never_closes_a_user_session(self):
        with patch.object(editor, "sessions", return_value={"their": self.other}), \
             patch.object(editor, "call", return_value=self.other) as call:
            with self.assertRaises(editor.EditorError), self.session.open():
                self.fail("Not our session")
            self.assertEqual(call.call_count, 1)
            self.assertEqual(call.call_args.args[1], "open")

    def test_refuses_an_already_open_source_or_trial(self):
        with patch.object(editor, "sessions", return_value={"ours": self.owned}), patch.object(editor, "call") as call:
            with self.assertRaisesRegex(editor.EditorError, "close"):
                editor.unopened("client", self.path)
            with self.assertRaisesRegex(editor.EditorError, "already open"), self.session.open():
                self.fail("Already open")
            call.assert_not_called()

    def test_timeout_closes_only_our_copy_and_never_repeats_a_write(self):
        during = {"their": self.other, "ours": self.owned}
        with patch.object(editor, "sessions", side_effect=[{"their": self.other}, during]), \
             patch.object(editor, "call", side_effect=[self.owned, {"status":"closed"}]) as call, \
             patch.object(self.session, "ready"), \
             patch.object(editor, "invoke_editor", return_value=(1, {"ok":False, "error":"timeout"})) as invoke:
            with self.assertRaisesRegex(editor.EditorError, "timeout"), self.session.open():
                self.session.invoke("shorten_trace", "__TRACE_TRIAL__", {"plan": True})
            self.assertEqual(invoke.call_count, 1)
            self.assertEqual(call.call_args.args[1:], ("session", "close", "--session", "ours", "--destroy"))

    def test_changed_path_stops_cleanup(self):
        with patch.object(editor, "sessions", side_effect=[{}, {"ours": dict(self.owned, path=self.other["path"])}]), \
             patch.object(editor, "call", return_value=self.owned) as call, patch.object(self.session, "ready"):
            with self.assertRaisesRegex(editor.EditorError, "no longer"), self.session.open():
                pass
            self.assertEqual(call.call_count, 1)


FAKE = r"""
const run = async(mode) => {
const events=[];let count=0,tab="first";
const record={getState_Net:()=>"N",getState_Layer:()=>1,getState_PrimitiveLock:()=>mode==="locked",
  getState_StartX:()=>0,getState_StartY:()=>0,getState_EndX:()=>mode==="different"?91:100,
  getState_EndY:()=>0,getState_LineWidth:()=>10,getState_PrimitiveId:()=>"remove-id"};
const eda={
 dmt_SelectControl:{getCurrentDocumentInfo:()=>({uuid:"b",parentProjectUuid:"p",documentType:3,tabId:tab})},
 dmt_Project:{getCurrentProjectInfo:()=>({uuid:"p",friendlyName:mode==="wrong"?"live":"trial"})},
 pcb_PrimitiveLine:{getAll:()=>mode==="duplicate"?[record,record]:[record],
   delete:(ids)=>{events.push("delete");return ids[0]==="remove-id"},
   create:()=>{events.push("create");if(mode==="switch")tab="second";return mode!=="create"}},
 pcb_Document:{getRatlines:()=>({items:mode==="ratline"&&count?[{id:"r"}]:[],hasMore:false}),
   beginCommandGroup:()=>{events.push("begin");return {groupId:"g"}},
   commitCommandGroup:()=>{events.push("commit");return mode!=="commit"},
   rollbackCommandGroup:()=>{events.push("rollback");return true},
   save:()=>{events.push("save");return mode!=="save"}},
 pcb_Drc:{checkDetailed:()=>{count++;events.push("check");
  const bad=mode==="dirty"||mode==="after"&&count>1;
  return {state:bad?"failed":"passed",failedItems:bad?1:0,totalCount:bad?1:0,violations:[]}}},
 pcb_PrimitivePour:{getAll:()=>[{}],rebuildAllCopperRegions:()=>{events.push("rebuild");return mode==="fill"?[]:[{}]}}
};
try{
const result=await (async()=>{__SCRIPT__})();
return {events,result};
}catch(e){return {events,error:e.message}}
};
(async()=>{const out={};for(const mode of ["ok","locked","different","duplicate","wrong","dirty","create",
 "commit","switch","after","ratline","fill","save"])out[mode]=await run(mode);
 process.stdout.write(JSON.stringify(out))})().catch(e=>{console.error(e);process.exitCode=1});
"""


@unittest.skipUnless(shutil.which("node"), "JavaScript runtime unavailable")
class Bridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        trace = dict(net="N", layer=1, primitiveLock=False, width_mm=.254, x1_mm=0, y1_mm=0, x2_mm=2.54, y2_mm=0)
        cfg = dict(net="N", layer=1, widthMm=.254, projectId="p", pcbUuid="b", copyName="trial",
                   add=[dict(trace, x2_mm=2)], remove=[trace], source=[trace])
        code = compose_script(SCRIPTS/"eda/shorten_trace.js", "__TRACE_TRIAL__", cfg)
        run = subprocess.run(["node", "-"], input=FAKE.replace("__SCRIPT__", code), capture_output=True,
                             encoding="utf8", timeout=20, check=True)
        cls.values = json.loads(run.stdout)

    def test_correct_editor_sequence(self):
        row = self.values["ok"]
        self.assertTrue(row["result"]["saved"])
        self.assertEqual(row["events"], ["check", "begin", "delete", "create", "commit", "rebuild", "check", "save"])

    def test_no_write_on_stale_source_or_bad_baseline(self):
        for name in ("locked", "different", "duplicate", "wrong", "dirty"):
            with self.subTest(name=name):
                self.assertNotIn("begin", self.values[name]["events"])
                self.assertNotIn("save", self.values[name]["events"])
        self.assertFalse(self.values["dirty"]["result"]["saved"])

    def test_group_rollback_on_creation_commit_or_tab_failure(self):
        for name in ("create", "commit", "switch"):
            with self.subTest(name=name):
                self.assertIn("error", self.values[name])
                self.assertEqual(self.values[name]["events"][-1], "rollback")

    def test_no_save_after_failed_rebuild_drc_or_ratlines(self):
        for name in ("after", "ratline", "fill"):
            with self.subTest(name=name):
                self.assertNotIn("save", self.values[name]["events"])
        self.assertIn("error", self.values["save"])
        self.assertEqual(self.values["save"]["events"].count("save"), 1)


if __name__ == "__main__":
    unittest.main()
