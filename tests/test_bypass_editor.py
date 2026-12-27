"""Exercise the shipped capacitor bridge and its actual guards with a stateful local API double."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
from eda_invoke import compose_script
from test_bypass_geometry import audit, load

ENGINE = r"""
async function simulate(mode){
  const cfg=JSON.parse(JSON.stringify(fixture));
  const initial=JSON.parse(JSON.stringify(cfg));
  const events=[];
  const round=n=>Math.round(n/.0254*10)/10;
  let x=initial.originMil[0], y=initial.originMil[1], tab=3, drcs=0;
  const before=initial.remove.map((l,i)=>({...l,id:'old'+i}));
  const untouched={...before[0],net:'IN',primitiveLock:true,id:'keep'};
  let traces=[...before,untouched];
  if(mode==='changed') before[0].x1_mm+=.001;
  if(mode==='swap') cfg.nets.reverse();
  if(mode==='shift') cfg.targetMil[0]+=.1;
  if(mode==='split') cfg.add[0].x2_mm+=1;
  if(mode==='extra') cfg.add.push({...cfg.add[0]});
  if(mode==='width') cfg.add[0].width_mm*=.8;
  if(mode==='lock') cfg.cap.primitiveLock=true;
  function state(fields){
    return Object.fromEntries(Object.entries(fields).map(([k,v])=>['getState_'+k,()=>v]));
  }
  function component(p){
    return state({Designator:p.designator,PrimitiveId:p.primitiveId,Layer:1,PrimitiveLock:p.primitiveLock,
        SupplierId:mode==='part'?'other':p.supplierPart,UniqueId:p.uniqueId,Rotation:p.rotation,X:x,Y:y});
  }
  const eda={
    dmt_SelectControl:{getCurrentDocumentInfo:()=>({uuid:'b',parentProjectUuid:'p',documentType:3,tabId:tab})},
    dmt_Project:{getCurrentProjectInfo:()=>({uuid:'p',friendlyName:mode==='wrong'?'Original':'copy'})},
    pcb_PrimitiveComponent:{
      getAll:()=>[initial.ic,initial.cap,...mode==='dup'?[initial.cap]:[]].map(component),
      getAllPinsByPrimitiveId:id=>{
        const cap=id===initial.cap.primitiveId;
        return initial.pins.filter(p=>p.ref===(cap?'C1':'U1')).map(p=>state({
          PadNumber:p.pin, Net:mode==='net'?'wrong':p.net, Layer:1,
          X:round(p.x_mm)+(cap?x-initial.originMil[0]:0),
          Y:round(p.y_mm)+(cap?y-initial.originMil[1]:0)+(cap&&mode==='skid'&&x!==initial.originMil[0]?.2:0)
        }));
      },
      modify:(id,datum)=>{
        events.push('move');
        if(id!==initial.cap.primitiveId||mode==='refuse') return false;
        if(mode!=='stuck') ({x,y}=datum);
        return true;
      }
    },
    pcb_PrimitiveLine:{
      getAll:()=>traces.map(t=>state({Net:t.net,PrimitiveId:t.id,Layer:t.layer,
        PrimitiveLock:t.primitiveLock,LineWidth:t.width_mm/.0254,StartX:t.x1_mm/.0254,
        StartY:t.y1_mm/.0254,EndX:t.x2_mm/.0254,EndY:t.y2_mm/.0254})),
      delete:ids=>{events.push('delete');traces=traces.filter(t=>!ids.includes(t.id));return true},
      create:(net,layer,a,b,c,d,w,lock)=>{
        events.push('create');
        if(mode==='switch')tab=4;
        if(mode==='erase')traces=[];
        traces.push({net,layer,x1_mm:a*.0254,y1_mm:b*.0254,x2_mm:c*.0254,y2_mm:d*.0254,
                     width_mm:w*.0254,primitiveLock:lock,id:'new'+traces.length});
        return mode!=='line';
      }
    },
    pcb_Document:{
      getRatlines:()=>({items:mode==='air'&&drcs>0?[{}]:[],hasMore:false}),
      beginCommandGroup:()=>{events.push('begin');return {groupId:'unique'}},
      commitCommandGroup:()=>{events.push('commit');return true},
      rollbackCommandGroup:()=>{events.push('rollback');return true},
      save:()=>{events.push('save');return true}
    },
    pcb_PrimitivePour:{rebuildAllCopperRegions:()=>{events.push('rebuild');return mode==='noFill'?[]:['fill']}},
    pcb_Drc:{
      getAllDifferentialPairs:()=>[],getAllEqualLengthNetGroups:()=>[],
      getAllPadPairGroups:()=>mode==='group'?{used:true}:{},
      checkDetailed:()=>{
        events.push('check');drcs++;
        const bad=mode==='dirty'||(drcs===2&&mode==='fault');
        return {state:bad?'failed':'passed',failedItems:+bad,totalCount:+bad,violations:bad?[{}]:[]};
      }
    }
  };
  globalThis.__BYPASS_TRIAL__=cfg;
  try{
    const receipt=await(async()=>{__SCRIPT__})();
    return {receipt,events,x,y};
  }catch(e){return {error:e.message,events}}
}
(async()=>{
  const results={};
  for(const mode of ['ok','part','changed','swap','shift','split','width','extra','lock','wrong',
                   'net','dup','group','dirty','refuse','stuck','skid','line','switch','erase','noFill','air','fault'])
    results[mode]=await simulate(mode);
  console.log(JSON.stringify(results));
})().catch(e=>{console.error(e);process.exitCode=1});
"""


@unittest.skipUnless(shutil.which("node"), "Node unavailable")
class Bridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        view, _ = load("far")
        plan = audit("far", explore=True)
        cls.edit = plan["shortlist"][0]
        config = dict(
            projectId="p",
            pcbUuid="b",
            copyName="copy",
            pins=[view.pads[k] for k in plan["pair"].split("/")],
            nets=plan["nets"],
            cap=view.parts["C1"],
            ic=view.parts["U1"],
            **cls.edit,
        )
        code = compose_script(ROOT / "scripts/eda/route_bypass_trial.js", None, None)
        script = "const fixture=" + json.dumps(config) + ";\n" + ENGINE.replace("__SCRIPT__", code)
        proc = subprocess.run(
            ["node", "-"], input=script, encoding="utf-8", capture_output=True, timeout=15, check=False
        )
        if proc.returncode:
            raise AssertionError(proc.stderr)
        cls.rows = json.loads(proc.stdout)

    def test_one_group_then_refill_then_check_then_save(self):
        row = self.rows["ok"]
        self.assertNotIn("error", row)
        self.assertEqual(
            row["events"],
            ["check", "begin", "delete", "move"]
            + ["create"] * len(self.edit["add"])
            + ["commit", "rebuild", "check", "save"],
        )
        self.assertTrue(row["receipt"]["saved"])
        self.assertEqual([row["x"], row["y"]], self.edit["targetMil"])

    def test_bad_binding_or_stale_geometry_never_starts(self):
        for mode in (
            "part",
            "changed",
            "swap",
            "shift",
            "split",
            "width",
            "extra",
            "lock",
            "wrong",
            "net",
            "dup",
            "group",
            "dirty",
        ):
            row = self.rows[mode]
            with self.subTest(mode=mode):
                self.assertIn("error", row)
                self.assertNotIn("begin", row["events"])

    def test_failed_group_rolls_back(self):
        for mode in ("refuse", "stuck", "skid", "line", "switch"):
            row = self.rows[mode]
            with self.subTest(mode=mode):
                self.assertIn("error", row)
                self.assertIn("rollback", row["events"])
                self.assertNotIn("save", row["events"])

    def test_failed_readback_does_not_save(self):
        for mode in ("erase", "noFill", "fault", "air"):
            row = self.rows[mode]
            with self.subTest(mode=mode):
                self.assertIn("commit", row["events"])
                self.assertNotIn("save", row["events"])
                if mode in ("fault", "air"):
                    self.assertFalse(row["receipt"]["saved"])
                else:
                    self.assertIn("error", row)
