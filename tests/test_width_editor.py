"""Exercise one real SeriesLab width edit against a stateful, offline editor double."""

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
from layout_support import width_trial
from layout_support.shorten import track_key

EX = ROOT / "examples/serieslab"
BEFORE = (
    "wrong",
    "dirty",
    "otherNet",
    "crossNet",
    "tooLong",
    "lock",
    "move",
    "extra",
    "narrow",
    "unexpectedWidth",
    "missing",
    "duplicate",
    "id",
    "layer",
    "part",
    "position",
    "lateSibling",
    "pinAlias",
    "pinLayer",
    "pinNet",
    "crossLeg",
    "offGrid",
    "widthString",
    "via",
    "pad",
    "pair",
    "length",
    "group",
    "planNoCoverage",
    "planTwo",
    "planDuplicate",
    "planExtra",
    "planNet",
    "planWider",
    "planEnd",
    "planGap",
    "planOverlap",
    "planBend",
    "planNeighborLock",
    "planNeighborWidth",
    "planSourceOffset",
    "planLoadOffset",
    "planOutsideCenter",
    "planLength",
    "planOldLength",
    "planNextLength",
    "planCoverageLength",
    "planRemovedLength",
    "planMissingLength",
    "planLengthType",
)
DURING = (
    "refuse",
    "stuck",
    "shift",
    "wrongNet",
    "switch",
    "disappear",
    "reissued",
    "autoMerged",
)
FAILED_WRITES = ("deleteFailed", "deleteSwitch", "createFailed", "createSwitch")
BAD_MERGES = (
    "mergeShort",
    "mergeShift",
    "mergeWide",
    "mergeLocked",
    "mergeDouble",
    "mergeOther",
    "mergeWrongLayer",
    "mergePartial",
    "mergeReuseId",
    "mergeStaleRead",
    "mergeWrongNet",
    "mergeMissedDelete",
    "mergeNoCreate",
)
AFTER = (
    "otherLine",
    "lostLine",
    "changedId",
    "newVia",
    "newPad",
    "newGroup",
    "mergeLateShift",
    "emptyFill",
    "air",
    "fault",
)

ENGINE = r"""
async function simulate(mode) {
  const copy=JSON.parse(JSON.stringify(fixture));
  const {parts,pads,vias,tracks,targetIndex,combined}=copy;
  const cfg=copy.singleModes.includes(mode)?copy.single:copy.cfg;
  const events=[], writes=[], get=fields=>Object.fromEntries(
    Object.entries(fields).map(([k,v])=>['getState_'+k,()=>v]));
  let lines=tracks.map((t,i)=>({...t,id:'L'+i}));
  const target=lines[targetIndex], other=lines.find(t=>t.net==='LINK');
  let tab=3, checks=0, grouped=false;
  if(mode==='reverse'||mode==='mergeReverse') [target.x1_mm,target.x2_mm]=[target.x2_mm,target.x1_mm];
  if(mode==='equal'||mode==='mergeEqual') cfg.maxChangeMm=3.048;
  if(mode==='tooLong') cfg.maxChangeMm=3.047999;
  if(mode==='otherNet') target.net='LINK';
  if(mode==='crossNet') cfg.add[0].net='LINK';
  if(mode==='lock') target.primitiveLock=true;
  if(mode==='layer') target.layer=2;
  if(mode==='move') cfg.add[0].x1_mm+=.1;
  if(mode==='extra') cfg.remove.push(other);
  if(mode==='narrow') {cfg.toMil=7;cfg.add[0].width_mm=7*.0254}
  if(mode==='unexpectedWidth') cfg.add[0].width_mm=.3;
  if(mode==='missing') lines.splice(targetIndex,1);
  if(mode==='duplicate') lines.push({...target,id:'repeated'});
  if(mode==='id') other.id=target.id;
  if(mode==='part') parts.U1.primitiveId='another';
  if(mode==='position') pads['R2.1'].x_mm+=.1;
  if(mode==='lateSibling') lines.push({...target,id:'stub',y2_mm:10});
  if(mode==='pinAlias') cfg.pins[1]=cfg.pins[0];
  if(mode==='pinLayer') cfg.pins[1].layer=2;
  if(mode==='pinNet') cfg.pins[0].net='LINK';
  if(mode==='crossLeg') cfg.ends=['R2.2','U2.2'];
  if(mode==='offGrid') {cfg.toMil=10.003;cfg.add[0].width_mm=cfg.toMil*.0254}
  if(mode==='widthString') cfg.add[0].width_mm='0.254';
  if(mode==='autoMerged') delete cfg.merge;
  if(mode==='planNoCoverage') cfg.coverage=[];
  if(mode==='planTwo') cfg.merge.remove.pop();
  if(mode==='planDuplicate') cfg.merge.remove[0]=cfg.merge.remove[1];
  if(mode==='planExtra') cfg.merge.add.push(cfg.merge.add[0]);
  if(mode==='planNet') cfg.merge.add[0].net='LINK';
  if(mode==='planWider') cfg.merge.add[0].width_mm+=.001;
  if(mode==='planEnd') cfg.merge.add[0].x2_mm+=.001;
  // Change all three inventories together to isolate the geometric and lock checks.
  for(const row of [cfg.coverage[0],cfg.merge?.remove[0],lines.find(t=>t.net==='DRV')]) {
    if(mode==='planGap') row.x2_mm-=.001;
    if(mode==='planOverlap') row.x2_mm+=.001;
    if(mode==='planBend') row.y1_mm+=.001;
    if(mode==='planNeighborLock') row.primitiveLock=true;
    if(mode==='planNeighborWidth') row.width_mm+=.001;
  }
  if(mode==='planBend') cfg.merge.add[0].y1_mm+=.001;
  const leg=lines.filter(t=>t.net==='DRV');
  if(mode==='planSourceOffset'||mode==='planLoadOffset') {
    const source=mode==='planSourceOffset', i=source?0:2;
    for(const t of [cfg.coverage[i],cfg.merge.remove[i],cfg.merge.add[0],leg[i]]) {
      if(source) t.x1_mm+=.05;
      else t.x2_mm-=.05;
    }
  }
  if(mode==='planOutsideCenter') {
    for(const r of [cfg.coverage,cfg.merge.remove,leg])
      [r[0].width_mm,r[1].width_mm]=[r[1].width_mm,r[0].width_mm];
    cfg.remove[0]={...cfg.coverage[0]};
    cfg.add[0]={...cfg.coverage[0],width_mm:.254};
    cfg.maxChangeMm=6;
  }
  // Keep the claimed lengths consistent for geometry tests, then damage one field at a time.
  if(mode.startsWith('plan')) {
    for(const t of [...cfg.coverage,...cfg.merge.remove,...cfg.merge.add,...leg])
      t.length_mm=Math.hypot(t.x2_mm-t.x1_mm,t.y2_mm-t.y1_mm);
  }
  if(mode==='planLength') cfg.merge.add[0].length_mm=.01;
  if(mode==='planOldLength') cfg.remove[0].length_mm=.1;
  if(mode==='planNextLength') cfg.add[0].length_mm+=.000001;
  if(mode==='planCoverageLength') cfg.coverage[0].length_mm-=.000001;
  if(mode==='planRemovedLength') cfg.merge.remove[2].length_mm+=.000001;
  if(mode==='planMissingLength') delete cfg.merge.add[0].length_mm;
  if(mode==='planLengthType') cfg.merge.add[0].length_mm=String(cfg.merge.add[0].length_mm);
  if(mode==='via') vias.push({...vias[0],net:'DRV'});
  if(mode==='pad') pads['U1.1'].net='DRV';
  const line=t=>get({Net:t.net,PrimitiveId:t.id,Layer:t.layer,PrimitiveLock:t.primitiveLock,
    StartX:t.x1_mm/.0254,StartY:t.y1_mm/.0254,EndX:t.x2_mm/.0254,EndY:t.y2_mm/.0254,
    LineWidth:t.width_mm/.0254});
  const pad=p=>get({Net:p.net,Layer:p.layer,PadNumber:p.pin,
    X:Math.round(p.x_mm/.00254)/10,Y:Math.round(p.y_mm/.00254)/10});
  const eda={
    dmt_SelectControl:{getCurrentDocumentInfo:()=>({uuid:'b',parentProjectUuid:'p',documentType:3,tabId:tab})},
    dmt_Project:{getCurrentProjectInfo:()=>({uuid:'p',friendlyName:mode==='wrong'?'Original':'SeriesLab'})},
    pcb_PrimitivePad:{getAll:()=>Object.values(pads).map(pad)},
    pcb_PrimitiveVia:{getAll:()=>vias.map(v=>get({Net:v.net}))},
    pcb_PrimitiveComponent:{
      getAll:()=>Object.values(parts).map(p=>get({Designator:p.designator,PrimitiveId:p.primitiveId})),
      getAllPinsByPrimitiveId:id=>Object.values(pads).filter(p=>parts[p.ref].primitiveId===id).map(pad)
    },
    pcb_PrimitiveLine:{
      getAll:()=>lines.map(line),
      get:id=>mode==='mergeStaleRead'?line(target):lines.map(line).find(t=>t.getState_PrimitiveId()===id),
      modify:(id,data)=>{
        events.push('modify'); writes.push({id,data});
        if(mode==='refuse') return false;
        const current=lines.find(t=>t.id===id);
        if(mode!=='stuck') current.width_mm=data.lineWidth*.0254;
        if(mode==='wrongNet') current.net='LINK';
        if(mode==='shift') current.y2_mm+=.001;
        if(mode==='switch') tab++;
        const result=line(current);
        if(mode==='disappear') lines=lines.filter(t=>t.id!==id);
        if(mode==='reissued') current.id='new';
        // A successful modify receipt is insufficient if the original primitive vanished.
        if(mode==='autoMerged') {
          lines=lines.filter(t=>t.net!=='DRV');
          lines.push({...combined,id:'combined'});
        }
        return result;
      },
      delete:ids=>{
        events.push('delete');writes.push({ids});
        if(mode==='deleteFailed') return false;
        lines=lines.filter(t=>!ids.includes(t.id)||(mode==='mergeMissedDelete'&&t===target));
        if(mode==='deleteSwitch') tab++;
        return true;
      },
      create:(net,layer,x1,y1,x2,y2,width,lock)=>{
        events.push('create');writes.push({net,layer,x1,y1,x2,y2,width,lock});
        if(mode==='createFailed') return false;
        const joined={net,layer,x1_mm:x1*.0254,y1_mm:y1*.0254,x2_mm:x2*.0254,y2_mm:y2*.0254,
                      width_mm:width*.0254,primitiveLock:lock,id:'combined'};
        if(mode==='createSwitch') tab++;
        if(mode==='mergeShort') joined.x2_mm-=.001;
        if(mode==='mergeShift') joined.y1_mm+=.001;
        if(mode==='mergeWide') joined.width_mm+=.001;
        if(mode==='mergeLocked') joined.primitiveLock=true;
        if(mode==='mergeWrongLayer') joined.layer=2;
        if(mode==='mergeWrongNet') joined.net='LINK';
        if(mode==='mergeReuseId') joined.id=target.id;
        if(mode==='mergePartial') {
          joined.x2_mm=target.x2_mm;
          const tail=tracks.find(t=>t.net==='DRV'&&t.x1_mm===target.x2_mm);
          lines.push({...tail,id:'partial'});
        }
        if(mode==='mergeDouble') lines.push({...joined,id:'extra'});
        if(mode==='mergeOther') other.width_mm+=.001;
        if(mode!=='mergeNoCreate') lines.push(joined);
        return line(joined);
      }
    },
    pcb_Document:{
      beginCommandGroup:()=>{events.push('begin');return {groupId:'g'}},
      commitCommandGroup:()=>{events.push('commit');return true},
      rollbackCommandGroup:()=>{events.push('rollback');return true},
      getRatlines:()=>({items:mode==='air'&&checks>0?[{}]:[],hasMore:false}),
      save:()=>{events.push('save');return true}
    },
    pcb_PrimitivePour:{rebuildAllCopperRegions:()=>{
      events.push('fill');
      if(mode==='otherLine') other.width_mm+=.01;
      if(mode==='mergeLateShift') lines.find(t=>t.id==='combined').y1_mm+=.001;
      if(mode==='lostLine') lines.splice(lines.indexOf(other),1);
      if(mode==='changedId') target.id='replacement';
      if(mode==='newVia') vias.push({...vias[0],net:'DRV'});
      if(mode==='newPad') pads['U1.1'].net='DRV';
      if(mode==='newGroup') grouped=true;
      return mode==='emptyFill'?[]:['gnd'];
    }},
    pcb_Drc:{
      getAllDifferentialPairs:()=>mode==='pair'?[{}]:[],
      getAllEqualLengthNetGroups:()=>mode==='length'?{busy:true}:{},
      getAllPadPairGroups:()=>mode==='group'||grouped?[{}]:[],
      checkDetailed:()=>{
        events.push('check');checks++;
        const bad=mode==='dirty'||(checks===2&&mode==='fault');
        return {state:bad?'failed':'passed',failedItems:+bad,totalCount:+bad,violations:bad?[{}]:[]};
      }
    }
  };
  globalThis.__WIDTH_TRIAL__=cfg;
  const row={events,writes};
  try {row.receipt=await(async()=>{__SCRIPT__})()}
  catch(error) {row.error=error.message;row.kind=error.name}
  return row;
}
(async()=>{
  const results={};
  for(const mode of fixture.modes) results[mode]=await simulate(mode);
  console.log(JSON.stringify(results));
})().catch(error=>{console.error(error);process.exitCode=1});
"""


@unittest.skipUnless(shutil.which("node"), "Node unavailable")
class WidthEditor(unittest.TestCase):
    @staticmethod
    def config(board, plan):
        editor = Mock(scope={"projectId": "p", "pcbUuid": "b"}, index=Path("SeriesLab.eprj3"))
        editor.invoke.return_value = {"ok": True, **editor.scope}
        with patch.object(width_trial, "sessions", return_value={"trial": True}):
            width_trial.edit(editor, board, plan, plan["shortlist"][0])
        editor.owned.assert_called_once_with({"trial": True})
        name, var, cfg = editor.invoke.call_args.args
        if name != "retune_trace" or var != "__WIDTH_TRIAL__":
            raise AssertionError((name, var))
        return cfg

    @classmethod
    def setUpClass(cls):
        cls.board = board = Layout.load(EX / "neck120.json")
        raw = decode((EX / "repair-width.json").read_bytes())
        rules = width_trial.policy(raw)
        nets = read_pin_map((EX / "SeriesLab.net").read_bytes())
        evidence = tool.copper.assess(
            board, (EX / "neck120.layers.zip").read_bytes(), rules, nets, method=tool.WIDTH
        )
        cls.plan = tool.copper.planning(evidence, rules, tool.WIDTH)
        (cls.edit,) = cls.plan["shortlist"]
        cls.target = board.data["tracks"].index(cls.edit["remove"][0])
        cfg = cls.config(board, cls.plan)
        single = tool.copper.planning(evidence, width_trial.policy(dict(raw, toMil=9.5)), tool.WIDTH)
        cls.single = cls.config(board, single)
        far = Layout.load(EX / "far.json")
        (combined,) = (t for t in far.data["tracks"] if t["net"] == "DRV")
        cls.cfg, cls.combined = cfg, combined
        cls.evidence, cls.rules, cls.nets = evidence, rules, nets
        fixture = {
            "modes": [
                "ok",
                "reverse",
                "equal",
                "merge",
                "mergeReverse",
                "mergeEqual",
                *BEFORE,
                *DURING,
                *FAILED_WRITES,
                *BAD_MERGES,
                *AFTER,
            ],
            "singleModes": [
                "ok",
                "reverse",
                "equal",
                *(m for m in DURING if m != "autoMerged"),
                "changedId",
                "air",
                "otherLine",
            ],
            "single": cls.single,
            "cfg": cfg,
            "parts": board.parts,
            "pads": board.pads,
            "tracks": board.data["tracks"],
            "combined": combined,
            "vias": board.data["vias"],
            "targetIndex": cls.target,
        }
        bridge = compose_script(ROOT / "scripts/eda/retune_trace.js", None, None)
        code = "const fixture=" + json.dumps(fixture) + ";\n" + ENGINE.replace("__SCRIPT__", bridge)
        proc = subprocess.run(
            ["node", "-"], input=code, encoding="utf8", capture_output=True, timeout=15, check=False
        )
        if proc.returncode:
            raise AssertionError(proc.stderr)
        cls.rows = json.loads(proc.stdout)

    def test_merge_plan_matches_independent_far_board(self):
        expected = [track_key(t) for t in self.board.data["tracks"] if t["net"] == "DRV"]
        self.assertEqual(len(expected), 3)
        self.assertCountEqual(map(track_key, self.cfg["coverage"]), expected)
        self.assertCountEqual(map(track_key, self.cfg["merge"]["remove"]), expected)
        self.assertEqual(list(map(track_key, self.cfg["merge"]["add"])), [track_key(self.combined)])

        # An independently saved board with that same one-line DRV geometry also
        # has a new track index for LINK. Compare the complete path and both layers.
        far = tool.copper.assess(
            Layout.load(EX / "far.json"),
            (EX / "far.layers.zip").read_bytes(),
            self.rules,
            self.nets,
            method=tool.WIDTH,
        )
        measured = tool.copper.comparison(
            self.evidence, far, self.edit, self.plan, self.rules, self.nets, method=tool.WIDTH
        )
        self.assertTrue(measured["eligible"])
        self.assertEqual(measured["width"]["totalMm"], 0)
        self.assertAlmostEqual(measured["lengthMm"], self.plan["baseline"]["lengthMm"])

    def test_only_widen_the_measured_drv_segment(self):
        target = self.board.data["tracks"][self.target]
        self.assertEqual(target["net"], "DRV")
        self.assertAlmostEqual(target["length_mm"], 3.048)
        self.assertAlmostEqual(target["width_mm"], 8 * 0.0254)
        self.assertNotIn("merge", self.single)
        self.assertEqual(self.single["add"][0]["width_mm"], 9.5 * 0.0254)
        for mode in ("ok", "reverse", "equal"):
            with self.subTest(mode=mode):
                row = self.rows[mode]
                self.assertNotIn("error", row)
                self.assertEqual(row["writes"], [{"id": f"L{self.target}", "data": {"lineWidth": 9.5}}])
                self.assertEqual(
                    row["events"], ["check", "begin", "modify", "commit", "fill", "check", "save"]
                )
                receipt = row["receipt"]
                self.assertTrue(receipt["ok"] and receipt["saved"])
                self.assertEqual((receipt["removed"], receipt["added"]), (1, 1))

    def test_matching_width_redraws_the_whole_leg_without_modify(self):
        ids = [f"L{i}" for i, t in enumerate(self.board.data["tracks"]) if t["net"] == "DRV"]
        for mode in ("merge", "mergeReverse", "mergeEqual"):
            with self.subTest(mode=mode):
                row = self.rows[mode]
                self.assertNotIn("error", row)
                self.assertEqual(
                    row["events"],
                    ["check", "begin", "delete", "create", "commit", "fill", "check", "save"],
                )
                deleted, created = row["writes"]
                self.assertCountEqual(deleted["ids"], ids)
                self.assertEqual([created[k] for k in ("net", "layer", "width")], ["DRV", 1, 10])
                self.assertIs(created["lock"], False)
                for k in ("x1", "y1", "x2", "y2"):
                    self.assertAlmostEqual(created[k] * 0.0254, self.combined[k + "_mm"])
                receipt = row["receipt"]
                self.assertTrue(receipt["ok"] and receipt["saved"])
                self.assertEqual((receipt["removed"], receipt["added"]), (3, 1))

    def test_unbound_or_out_of_scope_widths_stop_before_writing(self):
        for mode in BEFORE:
            with self.subTest(mode=mode):
                row = self.rows[mode]
                self.assertEqual(row.get("kind"), "Error", row)
                self.assertEqual(row["writes"], [])
                self.assertNotIn("begin", row["events"])

    def test_modify_failure_or_wrong_terminal_rolls_back(self):
        for mode in DURING:
            with self.subTest(mode=mode):
                row = self.rows[mode]
                self.assertEqual(row.get("kind"), "Error", row)
                self.assertEqual(row["events"], ["check", "begin", "modify", "rollback"])

    def test_redraw_stops_at_failed_write_and_rolls_back(self):
        for mode in FAILED_WRITES:
            with self.subTest(mode=mode):
                row = self.rows[mode]
                self.assertEqual(row.get("kind"), "Error", row)
                writes = ["delete"] if mode.startswith("delete") else ["delete", "create"]
                self.assertEqual(row["events"], ["check", "begin", *writes, "rollback"])

    def test_only_the_exact_precomputed_three_line_merge_may_be_saved(self):
        for mode in BAD_MERGES:
            with self.subTest(mode=mode):
                row = self.rows[mode]
                self.assertEqual(row.get("kind"), "Error", row)
                self.assertNotIn("save", row["events"])
                if "begin" in row["events"] and "commit" not in row["events"]:
                    self.assertIn("rollback", row["events"])

    def test_after_commit_checks_still_block_save(self):
        for mode in AFTER:
            with self.subTest(mode=mode):
                row = self.rows[mode]
                self.assertIn("commit", row["events"])
                self.assertNotIn("save", row["events"])
                if mode in ("air", "fault"):
                    self.assertFalse(row["receipt"]["ok"])
                    self.assertFalse(row["receipt"]["saved"])
                else:
                    self.assertEqual(row.get("kind"), "Error", row)

    def test_python_rejects_wrong_pcb_and_absent_target(self):
        editor = Mock(scope={"projectId": "p", "pcbUuid": "b"}, index=Path("SeriesLab.eprj3"))
        with patch.object(width_trial, "sessions", return_value={}):
            editor.invoke.return_value = {**self.rows["ok"]["receipt"], "pcbUuid": "wrong"}
            with self.assertRaises(ValueError):
                width_trial.edit(editor, self.board, self.plan, self.edit)
            editor.invoke.assert_called_once()
            editor.invoke.reset_mock()
            with self.assertRaises(ValueError):
                width_trial.edit(editor, Layout.load(EX / "far.json"), self.plan, self.edit)
            editor.invoke.assert_not_called()
