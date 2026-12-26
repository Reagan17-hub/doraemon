"""Run the actual JS bridge against a small, stateful local test double."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
from eda_invoke import compose_script
from test_pair_geometry import RULES, audit

BINDING = r"""
const run=async(name,problem)=>{
  const input=JSON.parse(JSON.stringify(templates[name]));
  const sheet=name==='P1-plan';
  if(problem==='bound') input.projectId='another';
  const page={uuid:'page',name:'P1',parentSchematicUuid:'sch'};
  const project={uuid:'proj',friendlyName:problem==='other'?'Other':'PairLab'};
  let tabId=0;
  const all=rows=>({getAll:async()=>rows});
  const contacts=['J1','J2','J3','J4'].map(ref=>({
    getState_Designator:()=>problem==='duplicate'?'J1':ref,
    getState_SupplierId:()=>problem==='supplier'?'other':'C49257'
  }));
  const eda={
    dmt_Project:{getCurrentProjectInfo:async()=>project,waitForReady:async()=>true},
    dmt_Schematic:{getAllSchematicPagesInfo:async()=>problem==='extra'?[page,page]:[page]},
    dmt_Board:{getAllBoardsInfo:async()=>[{schematic:{uuid:problem==='link'?'bad':'sch'},pcb:{uuid:'pcb'}}]},
    dmt_SelectControl:{getCurrentDocumentInfo:async()=>({
      parentProjectUuid:project.uuid,tabId:problem==='switch'?tabId++:0,
      uuid:problem==='wrong'?'other':sheet?'page':'pcb',documentType:sheet?1:3
    })},
    sch_PrimitiveComponent:all(problem==='part'?[{componentType:'part',designator:'U1'}]:[]),
    sch_PrimitiveWire:all(problem==='wire'?[{}]:[]),
    pcb_PrimitiveComponent:all(contacts),pcb_PrimitiveLine:all(problem==='line'?[{}]:[]),
    pcb_PrimitivePour:all([]),pcb_PrimitiveVia:all(problem==='via'?[{}]:[])
  };
  globalThis.__PAIRLAB_INPUT__=input;
  try {return await(async()=>{__BIND__})()} catch(e){return {error:e.message}}
};
(async()=>{
  const results={};
  for (const key of Object.keys(templates)){
    const rows={};results[key]=rows;
    for (const test of ['ok','wrong','other','extra','switch','bound','link',
        ...(key==='P1-plan'?['wire','part']:['supplier','duplicate','line','via'])])
      rows[test]=await run(key,test);
  }
  console.log(JSON.stringify(results));
})().catch(e=>{console.error(e);process.exitCode=1});
"""


@unittest.skipUnless(shutil.which("node"), "Node unavailable")
class TeachingInputs(unittest.TestCase):
    def test_only_bind_inputs_for_the_linked_and_expected_stage(self):
        folder = ROOT / "examples/pairlab"
        inputs = {
            key: json.loads((folder / (key + ".json")).read_text(encoding="utf8"))
            for key in ("P1-plan", "outline", "placement")
        }
        code = compose_script(folder / "bind.js", None, None)
        script = "const templates=" + json.dumps(inputs) + ";\n" + BINDING.replace("__BIND__", code)
        result = subprocess.run(
            ["node", "-"], input=script, encoding="utf-8", capture_output=True, timeout=15, check=False
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = json.loads(result.stdout)
        self.assertEqual(rows.keys(), inputs.keys())
        for key, cases in rows.items():
            scope = {"projectId": "proj"}
            if key != "P1-plan":
                scope["pcbUuid"] = "pcb"
            self.assertEqual(cases.pop("ok"), {**inputs[key], **scope})
            for scenario, outcome in cases.items():
                with self.subTest(template=key, problem=scenario):
                    self.assertIn("error", outcome)


ENGINE = r"""
const run=async(mode)=>{
 const events=[];let tab="first",count=0,records=[],created=0,changed=false;
 const start=__CONFIG__;
 const config=JSON.parse(JSON.stringify(start));
 const ids=[];
 function segment(t,id) {
  return {getState_Net:()=>t.net,getState_Layer:()=>t.layer,getState_PrimitiveId:()=>id,
  getState_PrimitiveLock:()=>t.primitiveLock,getState_StartX:()=>t.x1_mm/.0254,getState_EndX:()=>t.x2_mm/.0254,
  getState_StartY:()=>t.y1_mm/.0254,getState_EndY:()=>t.y2_mm/.0254,getState_LineWidth:()=>t.width_mm/.0254}
 }
 for(const [i,t] of start.remove.entries()){
   if(i===1&&mode==='locked')t.primitiveLock=true;
   if(i===1&&mode==='moved')t.y2_mm+=.01;
   records.push(segment(t,mode==='id'?'duplicate':'s'+i))
 }
 records.push(segment({...start.remove[0],net:'B_P',primitiveLock:true},'keep'));
 if(mode==='polarity')config.nets.reverse();
 if(mode==='endpoint')config.add[0].x1_mm+=.1;
 if(mode==='split')config.add[1].y2_mm+=.1;
 if(mode==='width')config.add[1].width_mm+=.1;
 if(mode==='other')config.add[1].net='B_P';
 if(mode==='bottom')config.add[1].layer=2;
 const eda={
  dmt_SelectControl:{getCurrentDocumentInfo:()=>({uuid:'b',parentProjectUuid:'p',documentType:3,tabId:tab})},
  dmt_Project:{getCurrentProjectInfo:()=>({uuid:'p',friendlyName:mode==='wrong'?'user':'copy'})},
  pcb_PrimitiveLine:{
   getAll:()=>records,
   delete:keys=>{
    events.push("delete");ids.push(...keys);
    records=records.filter(l=>!keys.includes(l.getState_PrimitiveId()));
    if(mode==='lostOther')records=[];
    return mode!=='delete';
   },
   create:(net,layer,x,y,u,v,w,lock)=>{
    events.push("create");created++;
    if(mode==='switch')tab='second';
    records.push(segment({net,layer,x1_mm:x*.0254,y1_mm:y*.0254,x2_mm:u*.0254,
      y2_mm:v*.0254,width_mm:w*.0254,primitiveLock:lock},'c'+created));
    return mode!=='create'||created!==6;
   }
  },
  pcb_Document:{
   getRatlines:()=>({items:mode==='ratline'&&count?[{}]:[],hasMore:false}),
   beginCommandGroup:()=>{events.push('begin');return {groupId:'abc'}},
   commitCommandGroup:()=>{events.push('commit');changed=true;return mode!=='commit'},
   rollbackCommandGroup:()=>{events.push('rollback');return true},
   save:()=>{events.push('save');return mode!=='save'}
  },
  pcb_Drc:{
   getAllDifferentialPairs:()=>[{name:'PAIR_A',positiveNet:'A_P',negativeNet:(mode==='afterPair'&&changed)?'B_P':'A_N'},
     {name:'PAIR_B',positiveNet:'B_P',negativeNet:mode==='duplicate'?'A_P':'B_N'}],
   getAllEqualLengthNetGroups:()=>mode==='match'?[{}]:[],
   getAllPadPairGroups:()=>mode==='groups'?{g:{}}:{},
   checkDetailed:()=>{
    events.push('check');count++;
    const bad=mode==='dirty'||mode==='after'&&count===2;
    return {state:bad?'failed':'passed',failedItems:bad?1:0,totalCount:bad?1:0,
       violations:bad?[{errorType:'Clearance'}]:[]}
   }
  },
  pcb_PrimitivePour:{rebuildAllCopperRegions:()=>{events.push('rebuild');return mode==='pour'?[]:[{}]}}
 };
 try{const result=await(async()=>{__SCRIPT__})();return {result,events,ids}}
 catch(e){return {error:e.message,events,ids}}
};
(async()=>{const results={};
 for(const key of ['ok','locked','id','moved','wrong','polarity','duplicate','endpoint','width','other','split','bottom',
 'match','groups','dirty','delete','create','commit','switch','pour','after','ratline','afterPair','lostOther','save'])
 results[key]=await run(key);
 console.log(JSON.stringify(results))})().catch(err=>{console.error(err);process.exitCode=1});
"""


@unittest.skipUnless(shutil.which("node"), "Node unavailable")
class PairBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        proposal = audit("wide", explore=True)
        edit = proposal["shortlist"][0]
        cfg = {
            "projectId": "p",
            "pcbUuid": "b",
            "pair": RULES["pair"],
            "nets": proposal["nets"],
            "copyName": "copy",
            "add": edit["add"],
            "remove": edit["remove"],
        }
        code = compose_script(ROOT / "scripts/eda/route_pair_trial.js", None, None)
        script = ENGINE.replace("__CONFIG__", json.dumps(cfg)).replace(
            "__SCRIPT__", "globalThis.__PAIR_TRIAL__=config;\n" + code
        )
        result = subprocess.run(
            ["node", "-"], input=script, encoding="utf-8", capture_output=True, timeout=15, check=False
        )
        if result.returncode:
            raise AssertionError(result.stderr)
        cls.out = json.loads(result.stdout)

    def test_both_lanes_in_one_group_preserving_other_ids(self):
        row = self.out["ok"]
        self.assertNotIn("error", row)
        self.assertEqual(row["ids"], ["s0", "s1"])
        self.assertEqual(
            row["events"],
            ["check", "begin", "delete"] + ["create"] * 10 + ["commit", "rebuild", "check", "save"],
        )
        self.assertTrue(row["result"]["saved"])
        self.assertEqual(row["result"]["added"], 10)
        self.assertEqual(row["result"]["removed"], 2)

    def test_no_write_when_the_scope_or_either_lane_changed(self):
        for mode in (
            "locked",
            "id",
            "moved",
            "wrong",
            "polarity",
            "duplicate",
            "endpoint",
            "width",
            "other",
            "split",
            "bottom",
            "match",
            "groups",
            "dirty",
        ):
            with self.subTest(mode=mode):
                self.assertIn("error", self.out[mode])
                self.assertNotIn("begin", self.out[mode]["events"])

    def test_roll_back_when_second_lane_fails_or_active_tab_changes(self):
        for mode in ("delete", "create", "commit", "switch"):
            self.assertIn("rollback", self.out[mode]["events"])
            self.assertNotIn("save", self.out[mode]["events"])
        self.assertEqual(self.out["create"]["events"].count("create"), 6)

    def test_save_is_conditional_on_rebuild_identity_and_final_checks(self):
        for mode in ("after", "ratline", "afterPair", "lostOther", "pour"):
            self.assertNotIn("save", self.out[mode]["events"])
        for mode in ("after", "ratline"):
            self.assertFalse(self.out[mode]["result"]["saved"])
        self.assertIn("error", self.out["save"])
