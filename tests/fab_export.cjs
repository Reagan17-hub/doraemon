// Exercise the actual EDA snippets with an in-memory board. No EDA session or network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
function load(name) {
  const source = fs.readFileSync(path.join(__dirname, '../scripts/eda', name + '.js'), 'utf8');
  const marker = source.match(/^\/\/ @eda-invoke (pcb|schematic)\r?\n/);
  const common = marker ? fs.readFileSync(path.join(__dirname, '../scripts/eda_support', marker[1] + '.js'), 'utf8') : '';
  return new AsyncFunction('eda', common + '\n' + source);
}
const preflight = load('pcb_pre_fab_checklist');
const produce = load('export_fab_bundle');

global.FileReader = class {
  async readAsDataURL(blob) {
    this.result = 'data:application/octet-stream;base64,' + Buffer.from(await blob.arrayBuffer()).toString('base64');
    this.onloadend();
  }
};
const events = [];
const bom = '位号,立创编号,数量\nR1,C25744,1\n';
const pnp = 'Designator,Mid X,Mid Y,Layer,Rotation\nR1,10,10,Bottom,90\n';
const active = {documentType: 3, uuid: 'A', parentProjectUuid: 'P', tabId: 'TA'};
const board = {
  dmt_SelectControl: {getCurrentDocumentInfo: () => ({...active})},
  // This fixture's layer 11 contains line segments only. An unavailable
  // polyline API must not be mistaken for a successful empty enumeration.
  pcb_PrimitivePolyline: { getAll: () => [] },
  pcb_PrimitiveLine: { getAll: () => [[0,0,100,0],[100,0,100,80],[100,80,0,80],[0,80,0,0]]
    .map(([startX, startY, endX, endY]) => ({layer: 11, startX, startY, endX, endY})) },
  pcb_PrimitiveComponent: { getAll: () => [{designator:'R1', layer:2}] },
  pcb_Drc: {check: () => true, checkDetailed: () => ({totalCount: 0}), getRatlines: () => []},
  pcb_Document: {save: () => {events.push('save'); return true;}},
  pcb_ManufactureData: {
    getGerberFile: () => {events.push('gerber'); return new Blob(['synthetic']);},
    getBomFile: (_, format) => {
      events.push('bom.' + format);
      return new Blob([format === 'csv' ? Buffer.from('\ufeff' + bom, 'utf16le') : 'xlsx']);
    },
    getPickAndPlaceFile: (_, format) => {
      events.push('pnp.' + format);
      return new Blob([format === 'csv' ? pnp : 'xlsx']);
    },
    getNetlistFile: () => {events.push('net'); return new Blob(['netlist']);},
    getIpcD356AFile: () => {events.push('ipc'); return new Blob(['ipc']);},
    getPcbOrderUrl: () => {events.push('url'); return 'mock';}
  }
};

const exportSteps = ['save', 'gerber', 'bom.xlsx', 'bom.csv', 'pnp.xlsx', 'pnp.csv'];
const allSteps = ['drc', ...exportSteps, 'net', 'ipc', 'url'];
async function checkTabSwitch(script, after, changed = {uuid: 'B', tabId: 'TB'}) {
  const eda = {
    ...board,
    dmt_SelectControl: {getCurrentDocumentInfo: () => events.includes(after)
      ? {...active, ...changed} : {...active}},
    pcb_Drc: {...board.pcb_Drc, checkDetailed: () => {
      events.push('drc');
      return {totalCount: 0, state: 'passed', failedItems: 0};
    }},
  };
  const result = await script(eda).catch(error => ({ok: false, error}));
  assert.equal(result.ok, false, 'changed board after ' + after);
  assert.deepEqual(result.files ?? {}, {});
  assert.deepEqual(events, allSteps.slice(0, allSteps.indexOf(after) + 1), 'switch after ' + after);
  events.length = 0;
}

(async function run() {
  global.__FAB_CFG__ = {includeOrderUrl: true, includeConnectivity: true};
  await assert.rejects(preflight({...board, pcb_PrimitivePolyline: undefined}),
                       /Cannot enumerate PCB outline polylines/);
  assert.deepEqual(events, []);
  for (const incomplete of [
    {getRatlines: undefined}, {getRatlines: () => null}, {getRatlines: () => [{}]},
    {check: () => false}, {checkDetailed: () => ({})}, {checkDetailed: () => ({totalCount: 2})},
    {checkDetailed: () => ({totalCount: 0, errorCount: 1})},
    {checkDetailed: () => ({totalCount: 0, warningCount: 1})},
    {checkDetailed: () => ({totalCount: 0, error: 'DRC unavailable'})},
    {checkDetailed: () => ({totalCount: 0, passed: false})},
    {checkDetailed: () => ({totalCount: 0, violations: [{}]})},
    {checkDetailed: () => ({totalCount: 0, violations: 'unavailable'})},
    {checkDetailed: () => ({totalCount: 0, state: 'failed'})},
    {checkDetailed: () => ({totalCount: 0, state: 'passed', failedItems: 1})},
    {checkDetailed: () => { throw Error('API unavailable'); }},
  ]) {
    const eda = {...board, pcb_Drc: {...board.pcb_Drc, ...incomplete}};
    assert.equal((await preflight(eda)).ok, false);
    const result = await produce(eda);
    assert.equal(result.ok, false);
    assert.deepEqual(result.files, {});
    assert.deepEqual(events, []);
  }
  await checkTabSwitch(preflight, 'drc');
  for (const step of allSteps) await checkTabSwitch(produce, step);
  for (const script of [preflight, produce]) {
    await checkTabSwitch(script, 'drc', {tabId: 'TB'});
    await checkTabSwitch(script, 'drc', {parentProjectUuid: 'Q'});
  }
  for (const [source, closed] of [
    [[0,0,'L',100,0,100,80,0,80,0,0], true],
    [['R',0,80,100,80,0,5], true],
    [[0,0,'L',100,0,100,80,0,80,0,1], false],
  ]) {
    const report = await preflight({
      ...board, pcb_PrimitiveLine: {getAll: () => []},
      pcb_PrimitivePolyline: {getAll: () => [{
        getState_Layer: () => 11, getState_Polygon: () => ({getSource: () => source}),
      }]},
    });
    assert.equal(report.ok, closed, JSON.stringify(report.failures));
    if (closed) assert.deepEqual([report.board.widthMm, report.board.heightMm], [2.54, 2.03]);
  }
  assert.equal((await preflight(board)).ok, true);
  assert.equal((await produce({...board, pcb_Document: {save: () => false}})).ok, false);
  assert.deepEqual(events, []);
  global.__FAB_CFG__ = {prefix: 'V1'};
  const result = await produce(board);
  assert.equal(result.ok, true);
  assert.equal(result.ratlines, 0);
  assert.equal(result.drc.totalCount, 0);
  assert.equal(result.files['V1_BOM.csv'].data, bom);
  assert.equal(result.files['V1_PickAndPlace.csv'].data, pnp);
  assert.deepEqual(events, exportSteps);
  process.stdout.write(JSON.stringify(result));
})().catch(err => {console.error(err); process.exitCode = 1;});
