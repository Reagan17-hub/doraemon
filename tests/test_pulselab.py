"""Cross-check the PulseLab example and replay its routing recipe without EDA."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/pulselab"
sys.path.insert(0, str(ROOT / "scripts"))
from eda_invoke import compose_script
from netlist_audit import parse_protel2


def load(name):
    return json.loads((EXAMPLE / name).read_text(encoding="utf-8"))


class PulseLabTests(unittest.TestCase):
    def test_schematic_and_netlist(self):
        plan = load("P1-plan.json")
        pins = set()
        for edge in plan["connections"]:
            pins.update((edge[key], edge["net"]) for key in ("from", "to"))
        for bus in plan["buses"]:
            pins.update((pin, bus["net"]) for pin in bus["taps"])
        for stub in plan["sideStubs"]:
            pins.update((stub["comp"] + "." + pin["pin"], pin["net"]) for pin in stub["pins"])
        nets = parse_protel2(EXAMPLE / "PulseLab.net")["nets"]
        self.assertEqual(pins, {(pin.replace("-", "."), net) for net, group in nets.items() for pin in group})
        self.assertEqual((len(nets), len(pins), len({pin for pin, _ in pins})), (7, 25, 25))

    def test_snapshots_match_parts_pads_outline_and_placement(self):
        parts = load("P1-plan.json")["components"]
        placements = load("place-C.json")["placements"]
        outline = load("outline.json")
        nets = parse_protel2(EXAMPLE / "PulseLab.net")["nets"]
        self.assertEqual((len(parts), len(placements)), (9, 9))
        for name in ("A-auto-far.json", "B-auto-near.json", "C-critical.json"):
            with self.subTest(snapshot=name):
                board = load(name)
                self.assertEqual(board["board"], {
                    "width_mm": outline["width_mm"], "height_mm": outline["height_mm"],
                    "layers": outline["copper_layers"],
                })
                self.assertCountEqual(board["nets"], nets.keys())
                self.assertCountEqual(
                    [(p["ref"] + "-" + p["pin"], p["net"]) for p in board["layoutEvidence"]["pads"]],
                    [(pin, net) for net, pins in nets.items() for pin in pins])
                components = {c["designator"]: c for c in board["components"]}
                self.assertEqual(len(components), 9)
                self.assertCountEqual([c["designator"] for c in board["components"]],
                                      [p["designator"] for p in placements])
                self.assertCountEqual([(ref, c["supplierPart"]) for ref, c in components.items()],
                                      [(p["designator"], p["lcsc"]) for p in parts])
                moved = set()
                for p in placements:
                    ref = p["designator"]
                    c = components[ref]
                    self.assertEqual((p["layer"], c["layer"], c["primitiveLock"]), ("Top", 1, p["lock"]))
                    self.assertAlmostEqual(c["rotation"] % 360, p["rotation"])
                    if any(abs(c[k] - p[k]) > 0.0005 for k in ("x_mm", "y_mm")):
                        moved.add(ref)
                self.assertEqual(moved, {"C3"} if name.startswith("A-") else set())

    @unittest.skipUnless(shutil.which("node"), "Node is needed for offline routing replay")
    def test_route_c(self):
        script = "\n".join([
            "const assert = require('node:assert/strict');",
            "const board = " + json.dumps(load("C-critical.json")) + ";",
            "(async () => {",
            "async function route(config = {}) { globalThis.__PULSELAB__ = config;",
            compose_script(EXAMPLE / "route-C.js", None, None), "}",
            REPLAY, "})().catch(e => { console.error(e); process.exitCode = 1; });",
        ])
        proc = subprocess.run(["node", "-"], input=script, encoding="utf-8",
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)


REPLAY = """
const {pads, outline_mil, stackup, pcbUuid} = board.layoutEvidence;
// Snapshots round pad coordinates to 0.001 mm. Restore the recipe's 0.1 mil grid.
const mil = mm => Math.round(mm / 0.00254) / 10;
const state = obj => Object.fromEntries(Object.entries(obj).map(([key, value]) =>
  ['getState_' + key, () => value]));
const position = p => ({X: mil(p.x_mm), Y: mil(p.y_mm), Layer: p.layer});
const parts = board.components;
const writes = [], lines = [], vias = [], pours = [], marks = [], labels = [];
const store = items => ({getAll: () => items, create: (...args) => items.push(args)});
const eda = {
  dmt_SelectControl: {getCurrentDocumentInfo: () =>
    ({documentType: 3, uuid: pcbUuid, parentProjectUuid: 'project'})},
  pcb_Layer: {getStackup: () => stackup},
  pcb_PrimitivePolyline: {getAll: () => outline_mil.map(path =>
    state({Polygon: {getSource: () => path}}))},
  pcb_PrimitiveComponent: {
    getAll: () => parts.map(c => state({...position(c), PrimitiveId: c.designator,
      Designator: c.designator, SupplierId: c.supplierPart, Rotation: c.rotation,
      PrimitiveLock: c.primitiveLock})),
    getAllPinsByPrimitiveId: id => pads.filter(p => p.ref === id).map(p =>
      state({...position(p), PadNumber: p.pin, Net: p.net})),
  },
  pcb_PrimitiveAttribute: {
    getAll: () => parts.map(c => state({PrimitiveId: c.designator, Key: 'Designator', Value: c.designator})),
    modify: (id, patch) => labels.push([id, patch]),
  },
  pcb_PrimitiveLine: store(lines), pcb_PrimitiveVia: store(vias), pcb_PrimitiveString: store(marks),
  pcb_MathPolygon: {createPolygon: path => path},
  pcb_PrimitivePour: {...store(pours), rebuildAllCopperRegions: () => pours},
  pcb_Document: {
    getRatlines: () => ({items: writes.includes('save') ? [] : Array.from({length: 18}, () => ({})),
                         hasMore: false}),
    beginCommandGroup: () => { writes.push('begin'); return {groupId: 'g'}; },
    commitCommandGroup: id => writes.push('commit:' + id),
    rollbackCommandGroup: id => writes.push('rollback:' + id),
    save: () => writes.push('save'),
  },
  pcb_Drc: {checkDetailed: () => board.drc},
};
const preview = await route();
assert.deepEqual(preview, {ok: true, preview: true, projectId: 'project', pcbUuid,
                           segments: 42, vias: 5, pins: 25, netCount: 7});
const apply = {action: 'apply', projectId: preview.projectId, pcbUuid: preview.pcbUuid};
await assert.rejects(route({action: 'apply', pcbUuid}), /both IDs/);
await assert.rejects(route({action: 'apply', projectId: 'project'}), /both IDs/);
await assert.rejects(route({...apply, pcbUuid: 'other'}), /expected PCB/);
for (const [obj, key, bad, reason] of [
  [pads.find(p => p.ref === 'J1' && p.pin === '2'), 'net', 'V3V3', /Verify pad/],
  [pads.find(p => p.ref === 'J1'), 'layer', 1, /Verify pad/],
  [parts.find(c => c.designator === 'J1'), 'primitiveLock', false, /Placement/],
  [parts[0], 'layer', 2, /Placement/],
]) {
  const old = obj[key];
  obj[key] = bad;
  await assert.rejects(route(apply), reason);
  obj[key] = old;
}
for (const copper of [lines, vias, pours]) {
  copper.push({});
  await assert.rejects(route(apply), /fresh/);
  copper.pop();
}
assert.deepEqual([writes, lines, vias, pours, marks, labels], [[], [], [], [], [], []]);
const result = await route(apply);
assert.equal(result.ok, true);
assert.deepEqual(writes, ['begin', 'commit:g', 'save']);
assert.deepEqual([result.actualLines, result.actualVias], [preview.segments, preview.vias]);
// This short U1.8 link is requested by the recipe but absent from the captured tracks.
const expected = board.tracks.map(t => [t.net, t.layer, mil(t.x1_mm), mil(t.y1_mm),
  mil(t.x2_mm), mil(t.y2_mm), mil(t.width_mm), t.primitiveLock]);
expected.push(['V3V3', 1, 485, 426.5, 485.3, 426.8, 12, true]);
assert.deepEqual(lines.sort(), expected.sort());
assert.deepEqual(vias.sort(), board.vias.map(v =>
  [v.net, mil(v.x_mm), mil(v.y_mm), v.drill_mil, v.diameter_mil]).sort());
assert.deepEqual(pours, [['GND', 2, board.pours[0].boundary_mil, 'solid', false, 'GND_RETURN', 1, 8, false]]);
assert.deepEqual(labels.map(([id]) => id).sort(), parts.map(c => c.designator).sort());
assert.ok(labels.every(([, patch]) => patch.valueVisible && !patch.keyVisible));
assert.deepEqual(marks.map(m => m[3]), ['3V3', 'GND', 'OUT', 'PULSE', '988 Hz', 'REV A']);
assert.ok(marks.every(m => m[0] === 3));
"""


if __name__ == "__main__":
    unittest.main()
