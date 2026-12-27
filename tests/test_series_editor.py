"""Replay a planned SeriesLab move through the shipped host adapter and JS bridge, offline."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import series_trial as tool
from eda_invoke import compose_script
from layout_compare import Layout, decode, read_pin_map

EX = ROOT / "examples/serieslab"

# Keep the simulated board independent of the requested edits, including all other traces and pads.
ENGINE = r"""
async function exercise(mode) {
  const {parts,pads,tracks,vias,cfg}=JSON.parse(JSON.stringify(fixture));
  const events=[], removed=[], moved=[];
  const drv=parts.U1, load=parts.U2, resistor=parts.R2;
  const mil=v=>Math.round(v/.0254*10)/10;
  const get=data=>Object.fromEntries(Object.entries(data).map(([k,v])=>['getState_'+k,()=>v]));
  let x=mil(resistor.x_mm), y=mil(resistor.y_mm), tab=3, checks=0;
  let lines=tracks.map((t,i)=>({...t,id:'t'+i}));
  const other=lines.find(t=>!cfg.nets.includes(t.net));
  if(mode==='driver') drv.uniqueId=load.uniqueId;
  if(mode==='receiver') load.primitiveId='other';
  if(mode==='unlock') load.primitiveLock=false;
  if(mode==='swap') [cfg.receiver,cfg.driver]=[cfg.driver,cfg.receiver];
  if(mode==='alias') cfg.receiver=cfg.driver;
  if(mode==='sourceNet') pads['U1.4'].net='IN';
  if(mode==='loadNet') pads['U2.2'].net='OUT';
  if(mode==='extraDriver') pads['U1.1'].net='DRV';
  if(mode==='extraReceiver') pads['U2.1'].net='LINK';
  if(mode==='thirdParty') pads['R1.1'].net='LINK';
  if(mode==='expectedNet') cfg.pins[3].net='IN';
  if(mode==='expectedLayer') cfg.pins[0].layer=2;
  if(mode==='pad') cfg.pins[3].pin='4';
  if(mode==='layer') pads['U2.2'].layer=2;
  if(mode==='position') pads['U1.4'].x_mm+=.1;
  if(mode==='extra') lines.push({...cfg.remove[0],id:'stub',y2_mm:10});
  if(mode==='via') vias.push({...vias[0],net:'LINK'});
  if(mode==='duplicateId') other.id=lines.find(t=>t.net==='DRV').id;
  if(mode==='changed') lines.find(t=>t.net==='DRV').width_mm*=.8;
  if(mode==='foreign') cfg.remove.push(other);
  if(mode==='incomplete') cfg.add[1].x2_mm-=.1;
  if(mode==='otherPart') cfg.ref='R1';
  const eda={
    dmt_SelectControl:{getCurrentDocumentInfo:()=>({uuid:'b',parentProjectUuid:'p',documentType:3,tabId:tab})},
    dmt_Project:{getCurrentProjectInfo:()=>({uuid:'p',friendlyName:mode==='wrong'?'Original':'SeriesLab'})},
    pcb_PrimitiveComponent:{
      getAll:()=>Object.values(parts).map(p=>get({
        Designator:p.designator,PrimitiveId:p.primitiveId,Layer:p.layer,PrimitiveLock:p.primitiveLock,
        SupplierId:p.supplierPart,UniqueId:p.uniqueId,Rotation:p.rotation,
        X:p===resistor?x:mil(p.x_mm),Y:p===resistor?y:mil(p.y_mm)
      })),
      getAllPinsByPrimitiveId:id=>Object.values(pads).filter(p=>parts[p.ref].primitiveId===id).map(p=>{
        const mobile=p.ref==='R2';
        return get({PadNumber:p.pin,Net:p.net,Layer:p.layer,
          X:mil(p.x_mm)+(mobile?x-mil(resistor.x_mm):0),
          Y:mil(p.y_mm)+(mobile?y-mil(resistor.y_mm):0)
        });
      }),
      modify:(id,next)=>{
        events.push('move'); moved.push(id);
        if(id!==resistor.primitiveId) return false;
        ({x,y}=next);
        if(mode==='slip') pads['U2.2'].x_mm+=.1;
        return true;
      }
    },
    pcb_PrimitiveLine:{
      getAll:()=>lines.map(t=>get({Net:t.net,PrimitiveId:t.id,Layer:t.layer,PrimitiveLock:t.primitiveLock,
        LineWidth:t.width_mm/.0254,StartX:t.x1_mm/.0254,StartY:t.y1_mm/.0254,
        EndX:t.x2_mm/.0254,EndY:t.y2_mm/.0254})),
      delete:ids=>{
        events.push('delete'); removed.push(...ids);
        lines=lines.filter(t=>!ids.includes(t.id)&&!(mode==='erase'&&t===other));
        return mode!=='refuse';
      },
      create:(net,layer,a,b,c,d,w,lock)=>{
        events.push('create');
        if(mode==='switch') tab++;
        lines.push({net,layer,primitiveLock:lock,width_mm:w*.0254,id:'n'+lines.length,
          x1_mm:a*.0254,y1_mm:b*.0254,x2_mm:c*.0254,y2_mm:d*.0254});
        return true;
      }
    },
    pcb_PrimitivePad:{getAll:()=>Object.values(pads).map(p=>get({Net:p.net,Layer:p.layer,PadNumber:p.pin}))},
    pcb_PrimitiveVia:{getAll:()=>vias.map(v=>get({Net:v.net}))},
    pcb_PrimitivePour:{rebuildAllCopperRegions:()=>{
      events.push('fill');
      if(mode==='lateVia') vias.push({...vias[0],net:'DRV'});
      if(mode==='latePad') pads['U2.1'].net='LINK';
      if(mode==='lateSwap') [pads['U2.1'].net,pads['U2.2'].net]=[pads['U2.2'].net,pads['U2.1'].net];
      return ['gnd'];
    }},
    pcb_Document:{
      beginCommandGroup:()=>{events.push('begin');return {groupId:'g'}},
      rollbackCommandGroup:()=>{events.push('rollback');return true},
      commitCommandGroup:()=>{events.push('commit');return true},
      getRatlines:()=>({items:mode==='air'&&checks>0?[{}]:[],hasMore:false}),
      save:()=>{events.push('save');return true}
    },
    pcb_Drc:{
      getAllDifferentialPairs:()=>mode==='pair'?[{}]:[],
      getAllEqualLengthNetGroups:()=>mode==='length'?{active:true}:{},
      getAllPadPairGroups:()=>mode==='pads'?[{}]:[],
      checkDetailed:()=>{
        events.push('check');
        const bad=++checks===2&&mode==='drc';
        return {state:bad?'failed':'passed',failedItems:+bad,totalCount:+bad,violations:bad?[{}]:[]};
      }
    }
  };
  globalThis.__SERIES_TRIAL__=cfg;
  if(mode==='ambiguous') globalThis.__BYPASS_TRIAL__=cfg;
  else delete globalThis.__BYPASS_TRIAL__;
  const row={events,removed,moved};
  try {
    row.receipt=await(async()=>{__SCRIPT__})();
    row.target=[x,y];
  } catch(error) {row.error=error.message;row.kind=error.name}
  return row;
}
(async()=>{
  const rows={};
  for(const mode of fixture.modes) rows[mode]=await exercise(mode);
  console.log(JSON.stringify(rows));
})().catch(error=>{console.error(error);process.exitCode=1});
"""

BEFORE = (
    "driver",
    "receiver",
    "unlock",
    "swap",
    "alias",
    "sourceNet",
    "loadNet",
    "pad",
    "layer",
    "position",
    "extra",
    "via",
    "changed",
    "foreign",
    "incomplete",
    "otherPart",
    "wrong",
    "ambiguous",
    "pair",
    "length",
    "pads",
    "extraDriver",
    "extraReceiver",
    "thirdParty",
    "expectedNet",
    "expectedLayer",
    "duplicateId",
)
DURING = ("refuse", "slip", "switch")
AFTER = ("erase", "lateVia", "latePad", "lateSwap", "air", "drc")


@unittest.skipUnless(shutil.which("node"), "Node unavailable")
class SeriesEditor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.board = board = Layout.load(EX / "far.json")
        rules = tool.series.policy(decode((EX / "policy.json").read_bytes()))
        nets = read_pin_map((EX / "SeriesLab.net").read_bytes())
        evidence = tool.copper.assess(
            board, (EX / "far.layers.zip").read_bytes(), rules, nets, method=tool.METHOD
        )
        cls.plan = tool.copper.planning(evidence, rules, tool.METHOD)
        cls.edit = cls.plan["shortlist"][0]
        cls.editor = editor = Mock(scope={"projectId": "p", "pcbUuid": "b"}, index=Path("SeriesLab.eprj3"))
        editor.invoke.return_value = {"ok": True, **editor.scope}
        with patch.object(tool, "sessions", return_value={"trial": True}):
            tool.edit_resistor(editor, board, cls.plan, cls.edit)
        editor.owned.assert_called_once_with({"trial": True})
        name, var, cfg = editor.invoke.call_args.args
        if var != "__SERIES_TRIAL__":
            raise AssertionError(var)
        fixture = {
            "modes": ["ok", *BEFORE, *DURING, *AFTER],
            "parts": board.parts,
            "pads": board.pads,
            "tracks": board.data["tracks"],
            "vias": board.data["vias"],
            "cfg": cfg,
        }
        script = compose_script(ROOT / "scripts/eda" / (name + ".js"), None, None)
        code = "const fixture=" + json.dumps(fixture) + ";\n" + ENGINE.replace("__SCRIPT__", script)
        proc = subprocess.run(
            ["node", "-"], input=code, encoding="utf8", capture_output=True, timeout=15, check=False
        )
        if proc.returncode:
            raise AssertionError(proc.stderr)
        cls.rows = json.loads(proc.stdout)

    def test_only_move_r2_and_replace_both_signal_legs(self):
        row = self.rows["ok"]
        self.assertNotIn("error", row)
        self.assertEqual(row["target"], self.edit["targetMil"])
        self.assertEqual(row["moved"], [self.board.parts["R2"]["primitiveId"]])
        self.assertCountEqual(
            row["removed"],
            [f"t{i}" for i, t in enumerate(self.board.data["tracks"]) if t["net"] in ("DRV", "LINK")],
        )
        self.assertEqual(
            row["events"],
            ["check", "begin", "delete", "move"]
            + ["create"] * len(self.edit["add"])
            + ["commit", "fill", "check", "save"],
        )
        self.assertTrue(row["receipt"]["ok"] and row["receipt"]["saved"])
        for key, operation in (("removed", "remove"), ("added", "add")):
            self.assertEqual(row["receipt"][key], len(self.edit[operation]))

    def test_stale_endpoints_groups_or_unaccounted_copper_never_start_an_edit(self):
        for mode in BEFORE:
            with self.subTest(mode=mode):
                row = self.rows[mode]
                self.assertEqual(row.get("kind"), "Error", row)
                self.assertFalse(row["moved"] or row["removed"])
                self.assertNotIn("begin", row["events"])
                self.assertNotIn("save", row["events"])

    def test_failed_edit_rolls_back_before_refill(self):
        for mode in DURING:
            with self.subTest(mode=mode):
                row = self.rows[mode]
                self.assertEqual(row.get("kind"), "Error", row)
                self.assertEqual(row["events"][-1], "rollback")
                self.assertNotIn("commit", row["events"])
                self.assertNotIn("save", row["events"])

    def test_collateral_deletion_or_bad_post_check_blocks_save(self):
        for mode in AFTER:
            with self.subTest(mode=mode):
                row = self.rows[mode]
                self.assertIn("commit", row["events"])
                self.assertNotIn("save", row["events"])
                if mode not in ("air", "drc"):
                    self.assertEqual(row.get("kind"), "Error", row)
                else:
                    self.assertFalse(row["receipt"]["ok"])
                    self.assertFalse(row["receipt"]["saved"])

    def test_python_rejects_a_success_receipt_from_another_board(self):
        for field in ("pcbUuid", "projectId"):
            with self.subTest(field=field), patch.object(tool, "sessions", return_value={}):
                editor = Mock(scope=self.editor.scope, index=self.editor.index)
                editor.invoke.return_value = {**self.rows["ok"]["receipt"], field: "other"}
                with self.assertRaises(ValueError):
                    tool.edit_resistor(editor, self.board, self.plan, self.edit)
                editor.invoke.assert_called_once()

    def test_python_lost_ownership_blocks_invocation(self):
        editor = Mock(scope=self.editor.scope, index=self.editor.index)
        editor.owned.side_effect = ValueError("Lost session")
        with (
            patch.object(tool, "sessions", return_value={}),
            self.assertRaisesRegex(ValueError, "Lost session"),
        ):
            tool.edit_resistor(editor, self.board, self.plan, self.edit)
        editor.invoke.assert_not_called()
