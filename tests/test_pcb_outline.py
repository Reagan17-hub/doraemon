"""Exercise PCB outline creation and readback against a local editor double."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from eda_invoke import compose_script


EDITOR = """
const assert = require('node:assert/strict');
const writes = [], contours = [];
const empty = {getAll: () => []};
const record = name => (...args) => { writes.push([name, ...args]); return true; };
let copper = 2;
const eda = {
  dmt_SelectControl: {getCurrentDocumentInfo: () =>
    ({documentType: 3, uuid: 'pcb', parentProjectUuid: 'project'})},
  pcb_Layer: {
    getStackup: () => ({layers: [{kind: 'core'}, ...Array(copper).fill({kind: 'copper'})]}),
    setTheNumberOfCopperLayers: record('layers'),
  },
  pcb_Document: {
    beginCommandGroup: () => { writes.push(['begin']); return {groupId: 'g'}; },
    commitCommandGroup: record('commit'), rollbackCommandGroup: record('rollback'),
    save: record('save'),
  },
  pcb_MathPolygon: {createPolygon: points => points},
  pcb_PrimitiveLine: empty, pcb_PrimitiveVia: empty, pcb_PrimitivePour: empty,
  pcb_PrimitivePolyline: {
    getAll: () => contours.slice(),
    create: (...args) => { contours.push({layer: 11}); return record('outline')(...args); },
    delete: record('delete'),
  },
  pcb_PrimitivePad: {create: record('pad')},
};
"""


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the outline script")
class PcbOutlineTests(unittest.TestCase):
    def run_js(self, script, checks):
        source = "\n".join([EDITOR, "async function run() {", script, "}",
                            "(async () => {", checks,
                            "})().catch(e => { console.error(e); process.exitCode = 1; });"])
        proc = subprocess.run(["node", "-"], input=source, encoding="utf-8",
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)

    def check_script(self, checks, **options):
        board = dict(width_mm=25.4, height_mm=12.7, **options)
        script = compose_script(SCRIPTS / "eda/create_pcb_outline.js", "__BOARD_SPEC__",
                                {"mechanical_and_stackup": board})
        self.run_js(script, checks)

    def check_reader(self, checks, name="snapshot_pcb"):
        script = compose_script(SCRIPTS / f"eda/{name}.js", None, None)
        self.run_js(script, """
            const rect = ['R', -100, 700, 1000, 500, 0, 100];
            const silk = [100, 100, 'L', 120, 120];
            const row = (id, layer, path) => ({
              getState_PrimitiveId: () => id, getState_Layer: () => layer,
              getState_Polygon: () => ({getSource: () => path}),
            });
            const api = eda.pcb_PrimitivePolyline;
            const calls = [];
            api.getAll = (...args) => {
              calls.push(args);
              if (!args.length) return [row('mark', 3, silk), row('edge', 11, rect)];
              assert.deepEqual(args, [undefined, 11]);
              return [row('edge', 11, silk)];
            };
            api.get = async id => { calls.push(id); return row(id, 11, rect); };
            eda.pcb_Layer.getAllLayers = () => [{id: 1}, {id: 2}];
            eda.pcb_PrimitiveArc = eda.pcb_PrimitiveFill = eda.pcb_PrimitiveRegion =
              eda.pcb_PrimitiveComponent = empty;
            const none = () => [];
            eda.pcb_Drc = {check: () => true, checkDetailed: () => ({totalCount: 0}),
              getRatlines: none, getCurrentRuleConfiguration: none, getNetRules: none,
              getRegionRules: none, getAllDifferentialPairs: none, getAllEqualLengthNetGroups: none};
        """ + checks)

    def test_silk_path_cannot_replace_the_indexed_board_outline(self):
        self.check_reader("""
            globalThis.__PCB_TARGET__ = {pcbUuid: 'pcb'};
            eda.pcb_PrimitivePour = {getAll: () => [{layer: 1, polygon: ['R', -90, 690, 980, 480]}]};
            const plain = await run();
            assert.deepEqual(plain.board_outline, {min_x_mm: -2.54, max_x_mm: 22.86,
              min_y_mm: 5.08, max_y_mm: 17.78, width_mm: 25.4, height_mm: 12.7});
            assert.equal(plain.pours[0].inset_mm, 0.254);
            assert.deepEqual(calls.splice(0), [[undefined, 11], 'edge']);
            globalThis.__LAYOUT_CAPTURE__ = {};
            const snap = await run();
            assert.deepEqual(snap.layoutEvidence.outline_mil, [rect]);
            assert.deepEqual(snap.board_outline, plain.board_outline);
            assert.deepEqual(calls, [[undefined, 11], 'edge', []]);
        """)

    def test_only_outline_ids_are_fetched_once_each(self):
        self.check_reader("""
            globalThis.__LAYOUT_CAPTURE__ = {};
            const hole = ['CIRCLE', 200, 300, 15];
            const listing = api.getAll;
            api.getAll = (...args) => [...listing(...args), row('slot', 11, silk)];
            api.get = id => {
              calls.push(id);
              return [row(id, 11, id === 'slot' ? hole : rect)];
            };
            assert.deepEqual((await run()).layoutEvidence.outline_mil, [rect, hole]);
            assert.deepEqual(calls, [[undefined, 11], 'edge', 'slot', []]);
        """)

    def test_legacy_capture_uses_one_unfiltered_scan(self):
        self.check_reader("""
            globalThis.__LAYOUT_CAPTURE__ = {};
            delete api.get;
            api.getAll = (...args) => {
              calls.push(args);
              return [{layer: 3, polygon: silk}, {layer: 11, polygon: rect}, {layer: 1}];
            };
            const snap = await run();
            assert.deepEqual(calls, [[]]);
            assert.deepEqual(snap.layoutEvidence.outline_mil, [rect]);
            assert.deepEqual(snap.layoutEvidence.unsupported, {Polyline: 1});
            api.getAll = () => [{polygon: rect}];
            await assert.rejects(run(), /outline layer/);
        """)

    def test_unverified_geometry_never_falls_back_to_silk_or_lines(self):
        self.check_reader("""
            eda.pcb_PrimitiveLine = {getAll: () => assert.fail('Unexpected line fallback')};
            for (const result of [null, [], [{}, {}], row('wrong', 11, rect), row('edge', 3, rect),
                  row('edge', undefined, rect), row('edge', 11, null), row('edge', 11, []),
                  row('edge', 11, ['R', 0, 100, 200]), row('edge', 11, ['CIRCLE', 5, 5, 0]),
                  {...row('edge', 11, null), polygon: rect}, {...row('edge', undefined, rect), layer: 11}]) {
              api.get = () => result;
              await assert.rejects(run(), /PCB outline/);
            }
            api.get = async () => { throw Error('read failed'); };
            await assert.rejects(run(), /read failed/);
            api.get = id => row(id, 11, rect);
            for (const listing of [null, [{}], [row('', 11, rect)], [row('edge', 3, rect)],
                                   [row('edge', 11, rect), row('edge', 11, rect)]]) {
              api.getAll = () => listing;
              await assert.rejects(run(), /PCB outline/);
            }
        """)

    def test_preflight_checks_the_readback_contour(self):
        self.check_reader("""
            const result = await run();
            assert.equal(result.ok, true);
            assert.deepEqual(result.board, {widthMm: 25.4, heightMm: 12.7, outlineSegments: 4});
            assert.deepEqual(calls, [[undefined, 11], 'edge']);
            assert.deepEqual(writes, []);
        """, name="pcb_pre_fab_checklist")

    def test_empty_polyline_index_allows_line_only_outline(self):
        self.check_reader("""
            api.getAll = () => [];
            api.get = () => assert.fail('Unexpected ID lookup');
            eda.pcb_PrimitiveLine = {getAll: () => [
              {layer: 11, startX: 0, startY: 0, endX: 1000, endY: 0},
              {layer: 11, startX: 1000, startY: 0, endX: 1000, endY: 500},
              {layer: 11, startX: 1000, startY: 500, endX: 0, endY: 500},
              {layer: 11, startX: 0, startY: 500, endX: 0, endY: 0},
              {layer: 3, startX: -300, startY: -200, endX: 0, endY: 0},
            ]};
            assert.deepEqual((await run()).board, {width_mm: 25.4, height_mm: 12.7, layers: 2});
        """)

    def test_existing_outline_is_preserved_by_default(self):
        self.check_script("""
            contours.push({primitiveId: 'old', layer: 11});
            await assert.rejects(run(), /outline already exists/i);
            assert.deepEqual(writes, []);
        """)

    def test_upper_left_round_rect_and_relative_npth_pad(self):
        self.check_script("""
            const result = await run();
            assert.equal(result.ok, true);
            assert.equal(result.holesCreated, 1);
            assert.deepEqual(writes, [
              ['begin'], ['outline', '', 11, ['R', -100, 700, 1000, 500, 0, 100], 10, true],
              ['pad', 12, '', 100, 500, 0, ['ELLIPSE', 100, 100], '', ['ROUND', 100],
               0, 0, 0, false, 0],
              ['commit', 'g'], ['save'],
            ]);
        """, origin_x_mm=-2.54, origin_y_mm=5.08, corner_radius_mm=2.54,
            mounting_holes=[dict(x_mm=5.08, y_mm=7.62, diameter_mm=2.54)])

    def test_conflicting_counts_do_not_write(self):
        self.check_script("""
            await assert.rejects(run(), /copper_layers/);
            assert.deepEqual(writes, []);
        """, copper_layers=4, layers=2)

    def test_never_reduces_an_empty_stack(self):
        self.check_script("""
            copper = 4;
            await assert.rejects(run(), /existing stack/);
            assert.deepEqual(writes, []);
        """, layers=2)

    def test_stale_stack_saves_and_stops_before_geometry(self):
        self.check_script("""
            const stack = eda.pcb_Layer.getStackup;
            const readAfter = [];
            eda.pcb_Layer.getStackup = () => { readAfter.push(writes.length); return stack(); };
            const result = await run();
            assert.ok(readAfter.includes(1), 'Read physical stack after layer change, before save');
            assert.deepEqual([result.ok, result.saved, result.reopenRequired,
                              result.requestedLayers, result.observedLayers, result.outlineCreated],
                             [false, true, true, 4, 2, false]);
            assert.deepEqual(writes, [['layers', 4], ['save']]);
        """, copper_layers=4, mounting_holes=[dict(x_mm=5, y_mm=5)])

    def test_failed_native_hole_rolls_back_outline_without_save(self):
        self.check_script("""
            eda.pcb_PrimitiveHole = {create: (...args) => { record('hole')(...args); return false; }};
            await assert.rejects(run(), /Drill creation failed/);
            assert.deepEqual(writes.map(w => w[0]), ['begin', 'outline', 'hole', 'rollback']);
            assert.deepEqual(writes[2], ['hole', 200, 100, 125.98, true]);
            assert.deepEqual(writes[3], ['rollback', 'g']);
        """, mounting_holes=[dict(x_mm=5.08, y_mm=2.54)])


if __name__ == "__main__":
    unittest.main()
