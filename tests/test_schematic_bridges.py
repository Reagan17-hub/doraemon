"""Replay schematic builds and ECOs against independent source and canvas snapshots."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from eda_invoke import compose_script


# The interrupted sheet has R1 but no wires. R2 uses the same library part.
SHEET = """
const target = {projectId: 'proj', schematicName: 'Main', pageName: 'Power'};
const page = {uuid: 'pg', parentSchematicUuid: 'sch', name: 'Power'};
const device = {uuid: 'dev', name: 'Resistor', libraryUuid: 'lib', symbolUuid: 'sym',
  footprintUuid: 'fp', otherProperty: {'Supplier Part': 'C12', Name: '={Value}',
                                       Value: '10k', 'Manufacturer Part': 'R-10K'}};
const r1 = {designator: 'R1', lcsc: ' c12 ', x: 22, y: 30};
const r2 = {...r1, designator: 'R2', lcsc: 'C12', x: 82, anchorParityX: 'odd5'};
const first = {designator: 'R1', primitiveId: 'a', uniqueId: 'u1', supplierId: 'C12',
               footprint: {uuid: 'fp'}, x: 20, y: 30};
const checkpoint = {pageUuid: 'pg', components: [{...first, pageUuid: 'pg',
                    footprint: 'fp', supplierPart: 'C12'}]};
const parts = [first], wires = [], writes = [];
const properties = {...device.otherProperty, 'Unique ID': 'u1', Device: 'dev', Footprint: 'fp'};
const source = {
  a: {designator: 'R1', primitiveId: 'a', rotation: 0, mirror: false, properties},
  b: {designator: 'R2', primitiveId: 'b', properties: {...properties, 'Unique ID': 'u2'}},
};
const eda = {
  lib_Device: {getByLcscIds: () => [device]},
  dmt_Project: {getCurrentProjectInfo: () => ({uuid: 'proj'}), waitForReady: () => true},
  dmt_Schematic: {
    getAllSchematicsInfo: () => [{uuid: 'sch', name: 'Main'}],
    getAllSchematicPagesInfo: () => [page], getCurrentSchematicPageInfo: () => page,
    createSchematicPage: () => writes.push('create'),
  },
  dmt_EditorControl: {openDocument: id => id, waitForDocumentReady: () => true},
  dmt_SelectControl: {getCurrentDocumentInfo: () => ({uuid: 'pg', parentProjectUuid: 'proj'})},
  sch_Document: {waitForAllDocsConsistent: () => true, save: () => writes.push('save')},
  sch_PrimitiveComponent: {getAll: () => parts},
  sch_PrimitiveWire: {getAll: () => wires},
  sch_SourcePrimitiveComponent: {
    get: ({primitiveId}) => ({ok: true, value: source[primitiveId]}),
    add: args => {
      writes.push(['add', args]);
      parts.push({...first, ...args, primitiveId: 'b', uniqueId: 'u2'});
      return {ok: true, value: {primitiveId: 'b'}};
    },
    updateAttribute: args => writes.push(['attribute', args]),
    replace: args => writes.push(['replace', args]),
  },
  sch_SourcePin: {getGeometry: ({primitiveId}) =>
    ({pins: [{pinNumber: '1', x: primitiveId === 'a' ? 30 : 70, y: 30}]})},
  sch_SourcePrimitiveWire: {add: args => writes.push(['wire', args])},
};
"""


@unittest.skipUnless(shutil.which("node"), "Node is needed to execute the schematic scripts")
class SchematicBridgeTests(unittest.TestCase):
    def run_js(self, checks):
        script = "\n".join([
            "const assert = require('node:assert/strict');",
            "(async () => {", SHEET,
            "async function build(options = {}) {",
            "globalThis.__SCH_PLAN__ = {...target, components: [r1, r2], resumeFrom: checkpoint,",
            "  connections: [{from: 'R1.1', to: 'R2.1', net: 'OUT'}], ...options};",
            compose_script(SCRIPTS / "eda/build_sch_sheet.js", None, None), "}",
            "async function change(options) {",
            "globalThis.__SCH_ECO__ = {...target, ...options};",
            compose_script(SCRIPTS / "eda/apply_sch_eco.js", None, None), "}",
            checks, "})().catch(error => { console.error(error); process.exitCode = 1; });",
        ])
        proc = subprocess.run(["node", "-"], input=script, encoding="utf-8",
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)

    def test_lcsc_lookup_blocks_wrong_or_ambiguous_device_before_placement(self):
        self.run_js("""
            device.footprintName = 'R0402';
            for (const conflict of [{deviceUuid:'another'}, {footprintUuid:'another'},
                                    {footprint:'R0603'}, {mpn:'R-100K'}]) {
                await assert.rejects(build({components:[r1, {...r2, ...conflict}]}), /mismatch: R2 C12/);
            }
            eda.lib_Device.getByLcscIds = () => [device, {...device, footprintUuid:'another'}];
            await assert.rejects(build(), /Ambiguous part C12/);
            assert.deepEqual(writes, []);
        """)

    def test_resume_wires_real_pins_and_sets_value_only_on_new_part(self):
        self.run_js("""
            const calls = [];
            eda.lib_Device.getByLcscIds = codes => { calls.push(codes); return [device]; };
            const result = await build({restoreValueNames: true});
            assert.equal(result.ok, true);
            assert.deepEqual(calls, [['C12']]);
            assert.deepEqual(result.componentsReused, ['R1']);
            assert.equal(result.componentsPlaced, 1);
            assert.deepEqual(result.restoredValueNames, ['R2']);
            assert.deepEqual(writes, [
              ['add', {...target, libraryUuid: 'lib', name: 'Resistor', designator: 'R2',
                       x: 85, y: 30, rotation: 0, properties: {Name: '={Value}'}}],
              ['attribute', {...target, primitiveId: 'b', key: 'Name', valueVisible: true}],
              ['wire', {...target, net: 'OUT', line: [[30, 30, 70, 30]]}], 'save',
            ]);
        """)

    def test_hide_name_overrides_value_restoration(self):
        self.run_js("""
            r2.hideName = true;
            const result = await build({restoreValueNames: true});
            assert.equal(result.ok, true);
            assert.deepEqual(result.restoredValueNames, []);
            assert.equal(writes[0][1].properties, undefined);
            assert.deepEqual(writes[1], ['attribute', {...target, primitiveId: 'b',
                                                      key: 'Name', valueVisible: false}]);
        """)

    def test_incomplete_or_ambiguous_library_results_stop_before_page_access(self):
        self.run_js("""
            eda.dmt_Project.getCurrentProjectInfo = () => assert.fail('opened project');
            for (const rows of [[], [{...device, symbolUuid: ''}], [{...device, footprintUuid: ''}]]) {
              eda.lib_Device.getByLcscIds = () => rows;
              await assert.rejects(build(), /Unresolved.*C12/);
            }
            eda.lib_Device.getByLcscIds = () => [device, {...device, uuid: 'other'}];
            await assert.rejects(build(), /Ambiguous.*C12/);
        """)

    def test_resume_never_creates_missing_page_or_guesses_between_duplicates(self):
        self.run_js("""
            await assert.rejects(build({pageName: 'Missing'}), /Select one/);
            eda.dmt_Schematic.getAllSchematicPagesInfo = () => [page, {...page, uuid: 'other'}];
            await assert.rejects(build(), /Select one/);
            eda.dmt_Schematic.getAllSchematicPagesInfo = () => [page];
            eda.dmt_SelectControl.getCurrentDocumentInfo = () => ({uuid: 'other', parentProjectUuid: 'proj'});
            await assert.rejects(build(), /Active page mismatch/);
            assert.deepEqual(writes, []);
        """)

    def test_resume_rejects_wiring_and_snapshot_or_source_drift_before_writes(self):
        self.run_js("""
            await assert.rejects(build({resumeFrom: null}), /already present/);
            wires.push({net: 'OUT'});
            await assert.rejects(build(), /no flags or wires/);
            wires.pop();
            parts.push({componentType: 'netport', net: 'VCC'});
            await assert.rejects(build(), /no flags or wires/);
            parts.pop();
            for (const patch of [{pageUuid: 'other'}, {uniqueId: 'other'}, {x: 30}]) {
              const components = [{...checkpoint.components[0], ...patch}];
              await assert.rejects(build({resumeFrom: {...checkpoint, components}}), /Resume mismatch.*R1/);
            }
            const original = source.a;
            for (const patch of [{rotation: 90}, {mirror: true},
                                 {properties: {...properties, Footprint: 'other'}}]) {
              source.a = {...original, ...patch};
              await assert.rejects(build(), /Resume mismatch.*R1/);
            }
            assert.deepEqual(writes, []);
        """)

    def test_unsettled_source_or_missing_canvas_inventory_blocks_edits(self):
        self.run_js("""
            eda.sch_SourceDocument = {waitForPersistReady: () =>
              ({ok: true, value: {pendingDocs: ['pg']}})};
            await assert.rejects(build(), /still pending/);
            eda.sch_SourceDocument.waitForPersistReady = () => ({pendingDocs: []});
            eda.sch_Document.waitForAllDocsConsistent = () => ({ok: false, error: {code: 'BUSY'}});
            await assert.rejects(build(), /Canvas consistency.*BUSY/);
            eda.sch_Document.waitForAllDocsConsistent = () => true;
            eda.sch_PrimitiveComponent.getAll = () => null;
            await assert.rejects(build({resumeFrom: null}), /Missing component inventory/);
            assert.deepEqual(writes, []);
        """)

    def test_off_grid_pin_cannot_be_rounded_into_a_connection(self):
        self.run_js("""
            const geometry = eda.sch_SourcePin.getGeometry;
            eda.sch_SourcePin.getGeometry = args => args.primitiveId === 'b'
              ? [{pinNumber: '1', x: 71, y: 30}] : geometry(args);
            const result = await build();
            assert.equal(result.ok, false);
            assert.match(result.errors.join(), /off-grid.*R2[.]1/);
            assert.deepEqual(writes.map(entry => entry[0]), ['add']);
        """)

    def test_bad_new_source_binding_or_value_stops_before_wiring_and_save(self):
        self.run_js("""
            for (const patch of [{Device: ''}, {Footprint: ''}, {'Supplier Part': 'C99'},
                                 {Value: '1k'}, {'Manufacturer Part': 'other'}]) {
              source.b.properties = {...properties, 'Unique ID': 'u2', ...patch};
              await assert.rejects(build({restoreValueNames: true}), /Verify source.*R2/);
              assert.deepEqual(writes.splice(0).map(entry => entry[0]), ['add', 'attribute']);
              parts.pop();
            }
        """)

    def test_post_save_identity_drift_is_reported_without_replaying_writes(self):
        self.run_js("""
            eda.sch_Document.save = () => { first.uniqueId = 'changed'; return writes.push('save'); };
            const result = await build();
            assert.equal(result.ok, false);
            assert.match(result.errors.join(), /saved identity.*R1/);
            assert.deepEqual(writes.map(entry => Array.isArray(entry) ? entry[0] : entry),
                             ['add', 'wire', 'save']);
        """)

    def test_eco_checks_every_old_part_number_and_uid_before_first_replace(self):
        self.run_js("""
            parts.push({...first, designator: 'R2', primitiveId: 'b', uniqueId: 'u2'});
            eda.lib_Device.getByLcscIds = () => [{...device, otherProperty: {}, lcscId: 'C34'}];
            const valid = {designator: 'R1', fromLcsc: ' c12 ', lcsc: 'C34', uniqueId: 'u1'};
            const next = {...valid, designator: 'R2', uniqueId: 'u2'};
            for (const patch of [{fromLcsc: 'C99'}, {uniqueId: 'old'}]) {
              await assert.rejects(change({replace: [valid, {...next, ...patch}]}),
                                   /baseline mismatch.*R2/);
            }
            const preview = await change({replace: [valid, next], dryRun: true});
            assert.deepEqual(preview.changed, ['R1', 'R2']);
            assert.deepEqual(writes, []);
        """)


if __name__ == "__main__":
    unittest.main()
