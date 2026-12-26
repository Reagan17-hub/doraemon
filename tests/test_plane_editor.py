"""Exercise actual EDA bridge scripts without a running client or a user project."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
from eda_invoke import compose_script
from test_trace_editor import FAKE

EXPORT = r"""
let tab="first", visits=0;
const eda={
  dmt_SelectControl:{getCurrentDocumentInfo:()=>({uuid:"b",parentProjectUuid:"p",documentType:3,tabId:tab})},
  pcb_PrimitivePour:{getAll:()=>[{
    getState_PrimitiveId:()=>"pour", getState_Layer:()=>2, getState_Net:()=>"GND",
    getState_PreserveSilos:()=>mode==="island", getState_PourFillMethod:()=>"solid",
    getCopperRegion:()=>mode==="empty"?null:{
      getState_PourPrimitiveId:()=>mode==="other"?"other":"pour",getState_Layer:()=>2,
      getState_PourFills:()=>[{fill:true,lineWidth:0,path:{getSource:()=>[
        mode==="changed"?visits:10,0,"L",50,0,50,50,10,0]}}]
    }
  }]},
  pcb_ManufactureData:{getGerberFile:()=>{visits++;if(mode==="switch")tab="second";
    return {size:mode==="huge"?34*1024*1024:3}}}
};
class FileReader{
  readAsDataURL(){
    if(mode==="error")return this.onerror();
    this.result="data:application/zip;base64,QUJD";this.onload();
  }
}
try{return {reply:await (async()=>{__SCRIPT__})(),visits}}
catch(e){return {error:e.message,visits}}
"""


def run_node(source):
    result = subprocess.run(
        ["node", "-"], input=source, capture_output=True, encoding="utf8", check=True, timeout=20
    )
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "JavaScript runtime unavailable")
class PlaneBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        export = compose_script(
            ROOT / "scripts/eda/export_plane.js",
            "__PLANE_EXPORT__",
            dict(projectId="p", pcbUuid="b", net="GND"),
        )
        modes = ["ok", "island", "empty", "other", "changed", "switch", "huge", "error"]
        runner = "const run = async mode=>{" + EXPORT.replace("__SCRIPT__", export) + "};"
        cls.exports = run_node(
            runner
            + "(async()=>{const out={};for(const name of "
            + json.dumps(modes)
            + ")out[name]=await run(name);console.log(JSON.stringify(out))})();"
        )

    def test_read_same_document_twice(self):
        row = self.exports["ok"]
        self.assertEqual(row["visits"], 1)
        self.assertEqual(row["reply"]["pour"]["id"], "pour")
        self.assertEqual(row["reply"]["zip"], "QUJD")
        self.assertTrue(row["reply"]["ok"])

    def test_fail_before_exporting_an_unreliable_reference(self):
        for mode in ("other", "empty", "island"):
            self.assertIn("error", self.exports[mode])
            self.assertEqual(self.exports[mode]["visits"], 0)

    def test_refuse_stale_or_incomplete_artwork(self):
        for mode in ("changed", "switch", "huge", "error"):
            self.assertIn("error", self.exports[mode])
            self.assertEqual(self.exports[mode]["visits"], 1)

    def slide(self, segments):
        t = dict(
            net="N", layer=1, primitiveLock=False, width_mm=0.254, x1_mm=0, y1_mm=0, x2_mm=2.54, y2_mm=0
        )
        add = [dict(t, x1_mm=a, x2_mm=b) for a, b in segments]
        cfg = dict(
            slide=True,
            net="N",
            layer=1,
            widthMm=0.254,
            projectId="p",
            pcbUuid="b",
            copyName="trial",
            add=add,
            remove=[t],
            source=[t],
        )
        code = compose_script(ROOT / "scripts/eda/shorten_trace.js", "__TRACE_TRIAL__", cfg)
        return run_node(FAKE.replace("__SCRIPT__", code))

    def test_slide_uses_one_group_and_rechecks_after_rebuild(self):
        rows = self.slide([(0, 0.8), (0.8, 2), (2, 2.54)])
        self.assertTrue(rows["ok"]["result"]["saved"])
        self.assertEqual(
            rows["ok"]["events"],
            [
                "check",
                "begin",
                "delete",
                "create",
                "create",
                "create",
                "commit",
                "rebuild",
                "check",
                "save",
            ],
        )
        for mode in ("dirty", "after", "fill", "switch", "ratline", "locked", "duplicate", "wrong"):
            self.assertNotIn("save", rows[mode]["events"])

    def test_no_transaction_on_malformed_chain(self):
        for segments in (
            [(0, 1), (1, 2)],
            [(0, 2.54), (1, 1.1), (1.1, 1)],
            [(0, 2.7), (2.7, 2.54)],
            [(0, 0.5), (1, 2.54)],
            [(0, 1), (1, 2.54), (1, 0.2)],
        ):
            with self.subTest(edges=segments):
                res = self.slide(segments)["ok"]
                self.assertIn("error", res)
                self.assertEqual(res["events"], [])
