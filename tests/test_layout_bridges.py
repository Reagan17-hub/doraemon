"""Run the actual PCB bridges with an in-memory editor. No EDA client required."""
import json
import shutil
import subprocess
import sys
import unittest
from unittest import mock
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from eda_invoke import compose_script, invoke_editor

PCB = SCRIPTS / "eda_support/pcb.js"
PLACE = SCRIPTS / "eda/apply_pcb_placement.js"


class ComposeScriptTests(unittest.TestCase):
    def test_only_bundled_inventory_retries_while_project_loads(self):
        inventory = SCRIPTS / "eda/eprj3_project_bootstrap.js"
        loading = (0, {"ok": True, "value": {"ok": False, "code": "PROJECT_LOADING"}})
        success = (0, {"ok": True, "value": {"ok": True}})
        with mock.patch("eda_invoke.time.sleep"), mock.patch("eda_invoke.call_cli_json") as call:
            call.side_effect = [loading, success]
            rc, report = invoke_editor("cli", "sid", inventory, inventory, 20)
            self.assertEqual((rc, report["inventoryAttempts"]), (0, 2))
            self.assertEqual(call.call_count, 2)
            self.assertTrue(all(c.args[1][2] == "sid" for c in call.call_args_list))
            for script, reply, timeout in [
                (PLACE, loading, 20),
                (Path("external") / inventory.name, loading, 20),
                (inventory, loading, 0.5),
                (inventory, (1, {"ok": False, "error": {"code": "REQUEST_TIMEOUT"}}), 20),
                (inventory, (0, {"ok": True, "value": {"ok": False, "error": "changed"}}), 20),
            ]:
                with self.subTest(script=script, reply=reply, timeout=timeout):
                    call.reset_mock()
                    call.side_effect = [reply]
                    self.assertEqual(invoke_editor("cli", "sid", script, script, timeout), reply)
                    self.assertEqual(call.call_count, 1)

    def test_pcb_prelude_and_json_config(self):
        config = {"note": '板 "A"\n\\', "dryRun": True}
        script = compose_script(PLACE, "__PCB_PLACE__", config)
        header, body = script.split("\n", 1)
        self.assertTrue(header.startswith("globalThis.__PCB_PLACE__ = "))
        self.assertEqual(json.loads(header.split(" = ", 1)[1].removesuffix(";")), config)
        self.assertEqual(body, PCB.read_text(encoding="utf-8") + "\n" + PLACE.read_text(encoding="utf-8"))

    def test_unmarked_source_and_invalid_config_name(self):
        self.assertEqual(compose_script(PCB, None, None), PCB.read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError, "config-var"):
            compose_script(PLACE, "plan.extra", {})


# Each invocation has a fresh board. Record every mutation, including attempted
# writes that the fake editor rejects, and return snapshots instead of live objects.
BOARD = """
const events = [];
const active = {documentType: 3, uuid: 'board', parentProjectUuid: 'project'};
const part = {designator: 'R1', primitiveId: 'id1', x: 0, y: 0,
              layer: 2, rotation: 90, primitiveLock: false};
const locked = {...part, designator: 'R2', primitiveId: 'id2', primitiveLock: true};
const move = {designator: ' r1 ', x_mm: 2.54, y_mm: 5.08};
const doc = {
  beginCommandGroup: async () => { events.push('begin'); return {groupId: 'g'}; },
  commitCommandGroup: async id => { events.push('commit:' + id); return true; },
  rollbackCommandGroup: async id => { events.push('rollback:' + id); return true; },
  save: async () => { events.push('save'); return true; },
};
const components = {
  getAll: async () => { events.push('read'); return [{...part}, {...locked}]; },
  modify: async (id, patch) => {
    events.push('modify:' + id);
    Object.assign(part, patch);
    return true;
  },
};
const eda = {
  pcb_Document: doc, pcb_PrimitiveComponent: components,
  dmt_SelectControl: {getCurrentDocumentInfo: async () => active},
};
"""


@unittest.skipUnless(shutil.which("node"), "Node is needed to execute the PCB scripts")
class LayoutBridgeTests(unittest.TestCase):
    def run_js(self, checks):
        # Use stdin so the composed script isn't subject to shell quoting or length limits.
        script = "\n".join([
            "const assert = require('node:assert/strict');",
            "(async () => {", BOARD, PCB.read_text(encoding="utf-8"),
            "async function place(placements, options = {}) {",
            "globalThis.__PCB_PLACE__ = {placements, ...options};",
            compose_script(PLACE, None, None), "}", checks,
            "})().catch(error => { console.error(error); process.exitCode = 1; });",
        ])
        proc = subprocess.run(["node", "-"], input=script, encoding="utf-8",
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)

    def test_lcsc_guard_precedes_every_edit_and_tracks_the_project_footprint(self):
        self.run_js("""
            const identity = {supplierId:'C25744', manufacturerId:'0402WGF1002TCE',
                footprint:{uuid:'project-fp', name:'R0402'}};
            for (const c of [part, locked]) Object.assign(c, identity);
            const p = {...move, lcsc:'C25744', mpn:identity.manufacturerId,
                footprint:'R0402', footprintUuid:'library-fp', footprintSource:'jlceda'};
            assert.equal((await place([p], {dryRun:true})).ok, true);
            for (const drift of [{lcsc:'C25741'}, {mpn:'other'}, {footprint:'R0603'}, {footprint:''}]) {
                const result = await place([p, {...p, designator:'R2', x_mm:0, y_mm:0, ...drift}]);
                assert.equal(result.ok, false);
                assert.deepEqual(result.identityConflicts.map(c => c.designator), ['R2']);
                assert.equal(result.movedCount, 0);
            }
            assert.ok(events.every(e => e === 'read'));
            components.modify = async (id, patch) => {
                Object.assign(part, patch, {footprint:{uuid:'changed', name:'R0402'}});
                return true;
            };
            await assert.rejects(place([p]), /verification failed for R1/);
            assert.ok(events.includes('rollback:g'));
            assert.ok(!events.includes('save'));
        """)

    def test_inventory_waits_for_the_current_project_and_rejects_tab_drift(self):
        body = compose_script(SCRIPTS / "eda/eprj3_project_bootstrap.js", None, None)
        self.run_js("async function inventory() {\n" + body + "\n}\n" + """
            let ready = false, polls = 0;
            const current = {uuid: 'project', friendlyName: 'PulseLab'};
            eda.dmt_Project = {
              getCurrentProjectInfo: () => ++polls > 1 ? current : null,
              waitForReady: id => { assert.equal(id, current.uuid); ready = true; return true; },
            };
            eda.dmt_Schematic = {getAllSchematicPagesInfo: () => {
              assert.equal(ready, true);
              return [{name:'P1', schematicPageUuid:'page'}];
            }};
            eda.dmt_Pcb = {getAllPcbsInfo: () => [{name:'PCB1', uuid:'board'}]};
            assert.equal((await inventory()).code, 'PROJECT_LOADING');
            assert.equal(ready, false);
            const result = await inventory();
            assert.equal(result.ok, true);
            assert.equal(result.project.uuid, 'project');
            assert.equal(result.schematicPages[0].uuid, 'page');
            assert.equal(result.activeDocumentUuid, result.pcbDocuments[0].uuid);
            assert.deepEqual(result.pcbSummary, {components:2, tracks:null, vias:null, pours:null});

            let reads = 0;
            eda.dmt_SelectControl.getCurrentDocumentInfo = () => ++reads === 1 ? active : {uuid:'other'};
            assert.match((await inventory()).error, /changed/);
            eda.dmt_SelectControl.getCurrentDocumentInfo = () => ({...active, tabId: ++reads});
            assert.match((await inventory()).error, /changed/);
            eda.dmt_SelectControl.getCurrentDocumentInfo = () => ({...active, parentProjectUuid:'other'});
            assert.equal((await inventory()).ok, false);
            eda.dmt_SelectControl.getCurrentDocumentInfo = () => null;
            eda.dmt_Project.getCurrentProjectInfo = () => null;
            assert.match((await inventory()).error, /not ready/);
            eda.dmt_Project.getCurrentProjectInfo = () => current;
            eda.dmt_Project.waitForReady = () => false;
            assert.match((await inventory()).error, /not ready/);
            delete eda.dmt_Project.waitForReady;
            eda.dmt_Pcb = {getAllPcbInfo: () => []};
            assert.deepEqual((await inventory()).pcbDocuments, []);
            delete eda.dmt_Pcb;
            assert.equal((await inventory()).ok, false);
        """)

    def test_ratlines_forward_cursor_and_accept_empty_final_page(self):
        self.run_js("""
            const calls = [];
            const a = {primitiveId: 'a'}, b = {primitiveId: 'b'};
            const pages = [
              {items: [a], total: 2, hasMore: true, nextCursor: 'one'},
              {items: [b], total: 2, hasMore: true, nextCursor: 'two'},
              {items: [], total: 2, hasMore: false},
            ];
            doc.getRatlines = async request => { calls.push(request); return pages.shift(); };
            eda.pcb_Drc = {getRatlines: () => assert.fail('unexpected fallback')};
            assert.deepEqual(await readRatlines(), [a, b]);
            assert.deepEqual(calls, [{}, {cursor: 'one'}, {cursor: 'two'}]);
            doc.getRatlines = () => ({items: [], total: 0, hasMore: false});
            assert.deepEqual(await readRatlines(), []);
        """)

    def test_bad_pages_never_fall_back_to_legacy_zero(self):
        self.run_js("""
            eda.pcb_Drc = {getRatlines: () => []};
            const first = {items: [{primitiveId: 'a'}], hasMore: true, nextCursor: 'x', total: 2};
            const last = {items: [{primitiveId: 'b'}], hasMore: false, total: 2};
            for (const pages of [
              [null], [{hasMore: false}], [{items: []}], [{items: [], hasMore: 'false'}],
              [{...first, items: []}], [{...first, nextCursor: undefined}],
              [{...first, nextCursor: 1}], [first, {...last, hasMore: true, nextCursor: 'x'}],
              [first, {...last, items: first.items}], [first, {...last, items: [null]}],
              [first, {...last, total: 3}], [first, {...last, items: []}], [{...last, total: -1}],
            ]) {
              const label = JSON.stringify(pages);
              doc.getRatlines = async () => {
                assert.ok(pages.length, 'unexpected page request');
                return pages.shift();
              };
              await assert.rejects(readRatlines(), /ratline/i, label);
            }
        """)

    def test_paused_before_or_after_modern_and_legacy_reads(self):
        self.run_js("""
            for (const legacy of [true, false]) {
              let reads = 0, status = 'paused';
              doc.getCalculatingRatlineStatus = async () => status;
              const read = async () => {
                reads++;
                status = 'paused';
                return legacy ? [] : {items: [], hasMore: false};
              };
              if (legacy) eda.pcb_Drc = {getRatlines: read};
              else doc.getRatlines = read;
              await assert.rejects(readRatlines(), /not active/);
              assert.equal(reads, 0);
              status = 'active';
              await assert.rejects(readRatlines(), /not active/);
              assert.equal(reads, 1);
            }
        """)

    def test_legacy_requires_an_array(self):
        self.run_js("""
            delete eda.pcb_Document;
            await assert.rejects(readRatlines(), /unavailable/);
            for (const result of [null, {items: []}, 0]) {
              eda.pcb_Drc = {getRatlines: async () => result};
              await assert.rejects(readRatlines(), /unavailable/);
            }
            eda.pcb_Drc = {getRatlines: async () => [{primitiveId: 'old'}]};
            assert.deepEqual(await readRatlines(), [{primitiveId: 'old'}]);
        """)

    def test_group_open_commit_and_rollback_failures(self):
        self.run_js("""
            const edit = async () => events.push('edit');
            doc.commitCommandGroup = async id => { events.push('commit:' + id); return false; };
            await assert.rejects(pcbGroup('test', edit), /commit/);
            assert.deepEqual(events.splice(0), ['begin', 'edit', 'commit:g', 'rollback:g']);
            doc.rollbackCommandGroup = async id => { events.push('rollback:' + id); return false; };
            await assert.rejects(pcbGroup('test', async () => { throw Error('failed edit'); }),
                                 /rollback.*failed edit/);
            assert.deepEqual(events.splice(0), ['begin', 'rollback:g']);
            doc.beginCommandGroup = async () => ({});
            await assert.rejects(pcbGroup('test', edit), /open/);
            assert.deepEqual(events, []);
        """)

    def test_invalid_coordinates_or_duplicate_designators_stop_entire_batch(self):
        self.run_js("""
            for (const patch of [{x_mm: undefined}, {y_mm: null}, {x_mm: '1'}, {x_mm: NaN},
                                 {y_mm: Infinity}, {x_mm: Number.MAX_VALUE}, {lock: 1}]) {
              await assert.rejects(place([move, {...move, designator: 'R2', ...patch}]), /Invalid/);
            }
            await assert.rejects(place([move, {...move, designator: 'R1'}]), /duplicate/);
            await assert.rejects(place([move], {origin_y_mm: '0'}), /Invalid/);
            assert.ok(events.every(event => event === 'read'));
        """)

    def test_lock_missing_part_and_force_unlock_prevent_all_writes(self):
        self.run_js("""
            const conflict = await place([move, {...move, designator: 'R2', lock: false}]);
            assert.deepEqual(conflict.conflicts, ['R2']);
            const missing = await place([move, {...move, designator: 'R3'}]);
            assert.deepEqual(missing.missing, ['R3']);
            for (const result of [conflict, missing, await place([move], {forceUnlock: true})]) {
              assert.equal(result.ok, false);
              assert.deepEqual(result.moved, []);
              assert.equal(result.movedCount, 0);
            }
            const preview = await place([move], {dryRun: true});
            assert.deepEqual(preview.proposed, ['R1']);
            assert.equal(preview.movedCount, 0);
            assert.ok(events.every(event => event === 'read'));
        """)

    def test_wrong_project_or_switched_tab_aborts_before_edit(self):
        self.run_js("""
            await assert.rejects(place([move], {projectId: 'other'}), /expected PCB/);
            eda.dmt_SelectControl.getCurrentDocumentInfo = async () =>
              events.length ? {...active, uuid: 'other'} : active;
            await assert.rejects(place([move]), /expected PCB/);
            assert.deepEqual(events, ['read']);
        """)

    def test_placement_converts_units_preserves_pose_and_reads_back_twice(self):
        self.run_js("""
            const result = await place([{...move, lock: true},
              {designator: 'R2', x_mm: -2.54, y_mm: 0}], {origin_x_mm: 2.54});
            assert.equal(result.ok, true);
            assert.deepEqual(result.moved, ['R1']);
            assert.deepEqual(result.skippedLocked, ['R2']);
            assert.deepEqual([part.x, part.y, part.layer, part.rotation, part.primitiveLock],
                             [200, 200, 2, 90, true]);
            assert.deepEqual(events, ['read', 'begin', 'modify:id1', 'read', 'commit:g', 'save', 'read']);
        """)

    def test_rejected_modify_or_bad_readback_rolls_back_before_save(self):
        self.run_js("""
            components.modify = async () => false;
            await assert.rejects(place([move]), /Cannot place R1/);
            assert.deepEqual(events.splice(0), ['read', 'begin', 'rollback:g']);
            for (const corrupt of [{x: 0}, {primitiveLock: false}, {primitiveId: 'other'}]) {
              components.modify = async (id, patch) => { Object.assign(part, patch, corrupt); return true; };
              await assert.rejects(place([{...move, lock: true}]), /verification failed for R1/);
              assert.deepEqual(events.splice(0), ['read', 'begin', 'read', 'rollback:g']);
              Object.assign(part, {x: 0, y: 0, primitiveLock: false, primitiveId: 'id1'});
            }
        """)

    def test_post_commit_drift_is_reported_without_invalid_rollback(self):
        self.run_js("""
            doc.save = async () => { events.push('save'); part.layer = 1; return true; };
            await assert.rejects(place([move]), /verification failed for R1/);
            assert.deepEqual(events, ['read', 'begin', 'modify:id1', 'read', 'commit:g', 'save', 'read']);
        """)

    def test_failed_save_does_not_retry_or_roll_back_committed_group(self):
        self.run_js("""
            doc.save = async () => { events.push('save'); return false; };
            await assert.rejects(place([move]), /Save failed/);
            assert.deepEqual(events, ['read', 'begin', 'modify:id1', 'read', 'commit:g', 'save']);
        """)


if __name__ == "__main__":
    unittest.main()
