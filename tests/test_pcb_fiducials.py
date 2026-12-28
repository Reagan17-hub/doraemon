"""Check optical mark counts in the read-only preflight using a local PCB double."""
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
const state = fields => Object.fromEntries(Object.entries(fields)
  .map(([key, value]) => ['getState_' + key, () => value]));
const pad = (n, fields = {}) => state({PrimitiveId: 'p' + n, PadNumber: 'F' + n,
  Layer: 1, X: n * 100, Y: 100 + n % 2 * 200, Net: '', Hole: null,
  Pad: ['ELLIPSE', 39.4, 39.4], ...fields});
const pads = [], parts = new Map();
const eda = {
  dmt_SelectControl: {getCurrentDocumentInfo: () =>
    ({documentType: 3, uuid: 'pcb', parentProjectUuid: 'project'})},
  pcb_PrimitivePolyline: {getAll: () => [{layer: 11, polygon: ['R', 0, 600, 2000, 600]}]},
  pcb_PrimitivePad: {getAll: () => pads},
  pcb_PrimitiveComponent: {
    getAll: () => [...parts.keys()].map(id => state({Designator: id, PrimitiveId: id, Layer: 1})),
    getAllPinsByPrimitiveId: id => parts.get(id),
  },
  pcb_PrimitivePour: {getAll: () => [{layer: 2}]},
  pcb_Drc: {getRatlines: () => [], check: () => true, checkDetailed: () => ({totalCount: 0})},
};
globalThis.__PRE_FAB_CFG__ = {requireFiducials: true};
"""


@unittest.skipUnless(shutil.which("node"), "Node is needed for PCB preflight tests")
class PcbFiducialTests(unittest.TestCase):
    def check(self, assertions):
        body = compose_script(SCRIPTS / "eda/pcb_pre_fab_checklist.js", None, None)
        source = "\n".join([EDITOR, "async function run() {", body, "}",
                            "(async () => {", assertions,
                            "})().catch(e => { console.error(e); process.exitCode = 1; });"])
        result = subprocess.run(["node", "-"], input=source, capture_output=True,
                                encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_native_marks_need_no_width_getter(self):
        self.check("""
            pads.push(pad(1), pad(2), pad(3), pad(4, {PadNumber: 'TP4'}),
                      pad(5, {Layer: 12, Hole: ['ROUND', 25]}));
            const result = await run();
            assert.equal(result.ok, true);
            assert.deepEqual(result.fiducialsBySide, {top: 3, bottom: 0});
            assert.equal(result.fiducials, 3);
            assert.deepEqual(result.warnings, []);
        """)

    def test_ordinary_pads_never_fill_a_missing_mark(self):
        self.check("""
            pads.push(pad(1), pad(2));
            for (const invalid of [
              {PadNumber: ''}, {PadNumber: 'NC'}, {PadNumber: 'TP1'}, {PadNumber: '1'},
              {PadNumber: 'MARKER'}, {Net: 'GND'}, {Layer: 12}, {Hole: ['ROUND', 10]},
              {Hole: ['SLOT', 5, 12]}, {HoleDiameter: 5}, {Pad: ['RECT', 39, 39]},
              {Pad: ['ELLIPSE', 39, 38]}, {Pad: ['ELLIPSE', 50, 50]},
              {Pad: ['ELLIPSE', 25, 25]}, {Pad: null, Width: 39}, {X: NaN},
            ]) {
              pads[2] = pad(3, invalid);
              const result = await run();
              assert.equal(result.fiducials, 2, JSON.stringify(invalid));
              assert.equal(result.ok, false);
            }
            globalThis.__PRE_FAB_CFG__.requireFiducials = false;
            const advisory = await run();
            assert.equal(advisory.ok, true);
            assert.match(advisory.warnings[0], /fiducial/i);
        """)

    def test_component_pins_and_duplicate_records_are_not_extra_marks(self):
        self.check("""
            parts.set('U1', [pad(1), pad(2)]);
            parts.set('F3', [pad(3)]);
            parts.set('FID4', [pad(4, {PadNumber: '1'})]);
            parts.set('MARK5', [pad(5), pad(6)]);
            parts.set('FID7', [pad(7, {Pad: ['RECT', 39, 39]})]);
            parts.set('FID8', [pad(8, {PadNumber: 'TP1'})]);
            pads.push(...[...parts.values()].flat(), pad(4), pad(9), pad(9),
                      pad(10, {PrimitiveId: 'p9'}), pad(11, {X: 900, Y: 300}),
                      pad(12, {X: 100, Y: 300}));
            const result = await run();
            assert.equal(result.fiducials, 2);
            assert.equal(result.ok, false);
            delete eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId;
            const unknown = await run();
            assert.equal(unknown.fiducials, 0);
            assert.match(unknown.warnings[0], /ownership/);
        """)

    def test_unreadable_pad_or_owner_is_excluded(self):
        self.check("""
            pads.push(pad(1), pad(2), pad(3));
            for (const field of ['getState_Hole', 'getState_Net', 'getState_Layer']) {
              pads[2] = pad(3);
              delete pads[2][field];
              assert.equal((await run()).fiducials, 2);
            }
            pads[2] = pad(3, {PrimitiveId: undefined});
            parts.set('J1', [{primitiveId: 'anonymous-location'}]);
            const result = await run();
            assert.equal(result.ok, false);
            assert.match(result.warnings[0], /ownership/);
        """)

    def test_one_face_must_have_a_full_set_of_distinct_marks(self):
        self.check("""
            pads.push(pad(1, {PadNumber: 'FID1_BL', Layer: 2}),
                      pad(2, {PadNumber: 'MARK2', Layer: 2}),
                      {padNumber: 'FID3_TL', layer: 1, x: 300, y: 300, net: '',
                       pad: ['ELLIPSE', 39, 39], holeDiameter: 0});
            const mixed = await run();
            assert.deepEqual(mixed.fiducialsBySide, {top: 1, bottom: 2});
            assert.equal(mixed.ok, false);
            pads[2].layer = 2;
            assert.equal((await run()).ok, true);
        """)


if __name__ == "__main__":
    unittest.main()
