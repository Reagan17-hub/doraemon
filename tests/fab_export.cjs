// Exercise the actual EDA snippets with an in-memory board. No EDA session or network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
function load(name) {
  const source = fs.readFileSync(path.join(__dirname, '../scripts/eda', name + '.js'), 'utf8');
  return new AsyncFunction('eda', source);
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
const board = {
  pcb_PrimitiveLine: { getAll: () => [[0,0,100,0],[100,0,100,80],[100,80,0,80],[0,80,0,0]]
    .map(([startX, startY, endX, endY]) => ({layer: 11, startX, startY, endX, endY})) },
  pcb_PrimitiveComponent: { getAll: () => [{designator:'R1', layer:2}] },
  pcb_Drc: {check: () => true, checkDetailed: () => ({totalCount: 0}), getRatlines: () => []},
  pcb_Document: {save: () => {events.push('save'); return true;}},
  pcb_ManufactureData: {
    getGerberFile: () => {events.push('gerber'); return new Blob(['synthetic']);},
    getBomFile: (_, format) => new Blob([format === 'csv' ? Buffer.from('\ufeff' + bom, 'utf16le') : 'xlsx']),
    getPickAndPlaceFile: (_, format) => new Blob([format === 'csv' ? pnp : 'xlsx']),
    getPcbOrderUrl: () => {events.push('url'); return 'mock';}
  }
};

(async function run() {
  for (const incomplete of [
    {getRatlines: undefined}, {getRatlines: () => null}, {getRatlines: () => [{}]},
    {check: () => false}, {checkDetailed: () => ({})}, {checkDetailed: () => ({totalCount: 2})},
    {checkDetailed: () => ({totalCount: 0, errorCount: 1})},
    {checkDetailed: () => { throw Error('API unavailable'); }},
  ]) {
    const eda = {...board, pcb_Drc: {...board.pcb_Drc, ...incomplete}};
    assert.equal((await preflight(eda)).ok, false);
    global.__FAB_CFG__ = {includeOrderUrl: true};
    const result = await produce(eda);
    assert.equal(result.ok, false);
    assert.deepEqual(result.files, {});
    assert.deepEqual(events, []);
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
  assert.deepEqual(events, ['save', 'gerber']);
  process.stdout.write(JSON.stringify(result));
})().catch(err => {console.error(err); process.exitCode = 1;});
