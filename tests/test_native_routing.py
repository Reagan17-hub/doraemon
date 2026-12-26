"""Exercise the default native router with a simulated four-layer PCB."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from eda_invoke import compose_script

ROUTER = SCRIPTS / "eda/pcb_autoroute_clean.js"

BOARD = """
const active = {documentType: 3, uuid: 'board', parentProjectUuid: 'project'};
const events = [];
const record = name => () => events.push(name);
let routed = false, options;
const eda = {
  dmt_SelectControl: {getCurrentDocumentInfo: async () => active},
  pcb_Layer: {
    getStackup: async () => ({
      layers: [
        {kind: 'dielectric'},
        ...(routed && mock.changedStack ? [1, 2] : [1, 15, 16, 2])
          .map(layerId => ({kind: 'copper', layerId})),
      ],
    }),
    setTheNumberOfCopperLayers: record('resize'), modifyLayer: record('modify'),
  },
  pcb_Net: {getAllNetsName: async () => ['SDA', 'GND']},
  pcb_PrimitiveLine: {delete: record('delete line'), create: record('create line')},
  pcb_PrimitivePour: {
    getAll: async () => [{primitiveId: 'plane', layer: 15}],
    delete: record('delete pour'), create: record('create pour'),
    rebuildAllCopperRegions: async () => { events.push('rebuild'); return ['plane']; },
  },
  pcb_Document: {
    getRatlines: async () => ({
      items: routed ? (mock.remaining ? [{net: 'GND'}] : []) : [{net: 'SDA'}, {net: 'GND'}],
      hasMore: false,
    }),
    autoRouting: async props => {
      events.push('route');
      options = props;
      routed = true;
      const count = props.RoutingNets || props.ignoreNets ? 1 : 2;
      return {success: true, totalNetsCount: count, successNetsCount: count,
              failedNets: [], ...mock.result};
    },
    save: async () => { events.push('save'); return true; },
  },
  pcb_Drc: {checkDetailed: async () => ({
    state: 'passed', totalCount: 0, failedItems: 0, ...mock.drc,
  })},
};
"""


@unittest.skipUnless(shutil.which("node"), "Node is needed to execute the PCB scripts")
class NativeRoutingTests(unittest.TestCase):
    def route(self, plan=None, **mock):
        config = {"targetLayers": 4, **(plan or {})}
        script = "\n".join([
            "const mock = " + json.dumps(mock) + ";", BOARD,
            "(async () => {", compose_script(ROUTER, "__ROUTE_CFG__", config), "})().then(",
            "  result => console.log(JSON.stringify({events, options, result})),",
            "  error => console.log(JSON.stringify({events, error: error.message})));",
        ])
        proc = subprocess.run(["node", "-"], input=script, encoding="utf-8",
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        return json.loads(proc.stdout)

    def test_preview_reads_scope_without_writes(self):
        run = self.route({"dryRun": True})
        self.assertEqual(run["events"], [])
        self.assertEqual(run["result"], {
            "ok": True, "dryRun": True, "pcbUuid": "board", "projectId": "project",
            "before": 2, "stack": [1, 15, 16, 2],
            "props": {"cornerStyle": 0, "existingPrimitiveMode": "keep",
                      "optimization": 1, "layers": [1, 2]},
        })

    def test_invalid_plans_fail_before_routing(self):
        for plan, message in [
            ({"targetLayers": 2}, "targetLayers"),
            ({"routeLayers": [1, 17]}, "routeLayers"),
            ({"nets": ["SDA", "missing"]}, "network"),
            ({"ignoreNets": ["missing"]}, "network"),
            ({"nets": ["SDA"], "ignoreNets": ["SDA"]}, "Conflicting"),
            ({"keepExisting": False}, "native route plan"),
            ({"optimization": 2, "nets": ["SDA"], "dryRun": True}, "engineConfig"),
            ({"optimization": 2, "ignoreNets": ["GND"]}, "startAutoRouting"),
        ]:
            with self.subTest(plan=plan):
                run = self.route(plan)
                self.assertEqual(run["events"], [])
                self.assertIn(message, run["error"])

    def test_scoped_success_is_distinct_from_board_completion(self):
        for scope in [{"nets": ["SDA"]}, {"ignoreNets": ["GND"]},
                      {"nets": ["SDA"], "ignoreNets": ["GND"]}]:
            with self.subTest(scope=scope):
                run = self.route({**scope, "routeLayers": [1, 15]}, remaining=True)
                self.assertEqual(run["options"].get("RoutingNets"), scope.get("nets"))
                self.assertEqual(run["options"].get("ignoreNets"), scope.get("ignoreNets"))
                self.assertEqual(run["options"]["layers"], [1, 15])
                self.assertTrue(run["result"]["ok"])
                self.assertFalse(run["result"]["complete"])
                self.assertEqual(run["result"]["ratlinesRemaining"], 1)

    def test_full_route_preserves_copper_and_rebuilds_existing_pour(self):
        run = self.route()
        self.assertEqual(run["options"]["existingPrimitiveMode"], "keep")
        self.assertEqual(run["events"], ["route", "rebuild", "save"])
        self.assertTrue(run["result"]["ok"])
        self.assertTrue(run["result"]["complete"])
        self.assertEqual(run["result"]["ratlinesRemaining"], 0)

    def test_stack_change_aborts_before_save(self):
        run = self.route(changedStack=True)
        self.assertEqual(run["events"], ["route"])
        self.assertIn("Stack changed", run["error"])

    def test_native_failure_is_not_saved(self):
        for result in [{"success": False}, {"successNetsCount": 1}, {"failedNets": ["GND"]}]:
            with self.subTest(result=result):
                run = self.route(result=result)
                self.assertEqual(run["events"], ["route"])
                self.assertFalse(run["result"]["ok"])
                self.assertIn("Incomplete native routing", run["result"]["error"])

    def test_full_route_requires_zero_ratlines_and_clean_drc(self):
        for mock, expected in [({"remaining": True}, 1), ({"drc": {"failedItems": 1}}, 0)]:
            with self.subTest(mock=mock):
                result = self.route(**mock)["result"]
                self.assertFalse(result["ok"])
                self.assertFalse(result["complete"])
                self.assertEqual(result["ratlinesRemaining"], expected)
