// Exercise the generated iframe script in CI with deterministic frames and SSE events.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
class Element {
  children = [];
  dataset = {};
  value = '';
  style = {setProperty() {}};
  classList = {add() {}, remove() {}, toggle() {}};
  get firstChild() { return this.children[0] || null; }
  get nextSibling() {
    const siblings = this.parent.children;
    return siblings[siblings.indexOf(this) + 1] || null;
  }
  remove() {
    if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1);
    this.parent = null;
  }
  insertBefore(child, ref) {
    child.remove();
    child.parent = this;
    this.children.splice(ref ? this.children.indexOf(ref) : this.children.length, 0, child);
  }
  appendChild(child) { this.insertBefore(child, null); }
  querySelector(q) { return this.children.find(c => '.' + c.className === q); }
}
const nodes = new Map(), frames = [], requests = [];
const get = id => {
  if (!nodes.has(id)) nodes.set(id, new Element());
  return nodes.get(id);
};
let stream;
class Source {
  constructor() { stream = this; this.readyState = 1; }
  addEventListener(key, fn) { this[key] = fn; }
  close() { this.readyState = 2; }
  send(name, data) { this[name]({data: JSON.stringify({ok: true, ...data})}); }
}
const window = {};
vm.runInNewContext(fs.readFileSync(0, 'utf8'), {
  window, document: {getElementById: get, createElement: () => new Element(),
    querySelectorAll: () => [], addEventListener() {}},
  EventSource: Source, performance, AbortController,
  requestAnimationFrame: fn => frames.push(fn), setTimeout() {}, clearTimeout() {},
  fetch: (url, options) => new Promise(resolve => requests.push({options, resolve})),
});
function flush() {
  assert.equal(frames.length, 1);
  frames.shift()();
}
function query(value) {
  get('sug-search').value = value;
  window.onSearchInput();
}
const list = get('sug-list');
const item = n => ({id: 'SUG-' + n, text: 'PCB #' + n, status: 'pending', reply: ''});
const suggestions = Array.from({length: 10000}, (_, i) => item(i + 1));
let rev = 1;
function delta(suggestion) { stream.send('delta', {suggestion, prev_rev: rev, rev: ++rev}); }

async function run() {
  stream.send('queue', {rev, suggestions});
  flush();
  assert.equal(list.children.length, 50);
  const first = list.firstChild;
  window.loadMore();
  flush();
  assert.equal(list.firstChild, first);
  assert.equal(list.children.length, 100);
  for (let i = 10001; i <= 10200; i++) delta(item(i));
  flush();
  assert.equal(list.children.length, 100);
  assert.equal(list.firstChild.dataset.id, 'SUG-10200');
  query('pcb');
  query('PCB #17');
  window.setFilter('applied');
  flush();
  assert.ok(list.querySelector('.empty-state'));
  delta({...item(17), status: 'applied', reply: 'DONE'});
  flush();
  assert.equal(list.firstChild.dataset.id, 'SUG-17');
  assert.equal(get('cnt-pending').textContent, '10199');
  query('done');
  flush();
  assert.equal(list.children.length, 1);
  delta({...item(17), status: 'rejected'});
  flush();
  assert.ok(list.querySelector('.empty-state'));
  assert.equal(get('cnt-rejected').textContent, '1');
  assert.equal(get('cnt-applied').textContent, '0');
  query('');
  window.setFilter('all');
  flush();
  const old = stream;
  const task = window.fetchSuggestions(true);
  for (let n = 0; n < 20; n++) {
    stream.send('delta', {prev_rev: rev + 1, rev: rev + 2, suggestion: item(99999)});
  }
  assert.equal(requests.length, 1);
  window.reconnectBridge();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].options.signal.aborted, true);
  stream.send('queue', {rev: 1, suggestions: [item(5)]});
  old.send('queue', {rev, suggestions});
  requests[0].resolve({ok: true, json: async () => ({ok: true, rev, suggestions})});
  await task;
  flush();
  assert.equal(list.children.length, 1);
  assert.equal(list.firstChild.dataset.id, 'SUG-5');
  stream.send('delta', {rev: 2, prev_rev: 1, op: 'resolve',
    suggestion: {...item(5), status: 'applied', priority: 'urgent'}});
  flush();
  assert.match(list.firstChild.className, /prio-urgent/);
  assert.equal(get('prog-pct').textContent, '100%');
  stream.send('delta', {rev: 3, prev_rev: 2, op: 'delete', id: 'SUG-5'});
  flush();
  assert.ok(list.querySelector('.empty-state'));
  assert.equal(get('cnt-all').textContent, '0');
  assert.equal(get('cnt-applied').textContent, '0');
  stream.send('queue', {rev: 4, suggestions: [{...item(5), priority: 'high'}]});
  flush();
  assert.match(list.firstChild.className, /prio-high/);
  assert.equal(get('cnt-pending').textContent, '1');
  console.log('workbench queue OK');
}
run().catch(error => {console.error(error); process.exitCode = 1;});
