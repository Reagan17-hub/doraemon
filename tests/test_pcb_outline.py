"""Exercise the composed PCB outline initializer against a local editor double."""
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
    def check_script(self, checks, **options):
        board = dict(width_mm=25.4, height_mm=12.7, **options)
        script = compose_script(SCRIPTS / "eda/create_pcb_outline.js", "__BOARD_SPEC__",
                                {"mechanical_and_stackup": board})
        source = "\n".join([EDITOR, "async function run() {", script, "}",
                            "(async () => {", checks,
                            "})().catch(e => { console.error(e); process.exitCode = 1; });"])
        proc = subprocess.run(["node", "-"], input=source, encoding="utf-8",
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)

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
