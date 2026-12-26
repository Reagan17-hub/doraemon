"""Run the offline report's embedded script against a minimal DOM and recording canvas."""
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_trace_review as fixtures

NODE = shutil.which("node")
REPLAY = r"""
const assert = require("node:assert/strict");
const html = require("node:fs").readFileSync(0, "utf8");
function element() {
    return {
        children: [], dataset: {},
        append(...nodes) { this.children.push(...nodes); },
        replaceChildren(...nodes) { this.children = nodes; },
        setAttribute(key, value) { this[key] = String(value); }
    };
}
const nodes = Object.fromEntries(Array.from(html.matchAll(/\bid="([^"]+)"/g), m => [m[1], element()]));
nodes.cases.textContent = html.match(/<script\b[^>]*id="cases"[^>]*>([\s\S]*?)<\/script>/)[1];
const document = {
    createElement: element,
    getElementById: id => nodes[id],
    querySelectorAll(selector) {
        assert.equal(selector, "thead th");
        return Array.from(html.matchAll(/<th>(.*?)<\/th>/g), m => ({textContent: m[1]}));
    }
};

const {map, tabs, direction, rows, zoom, badge, dots} = nodes;
let lines, labels;
Object.assign(map, {
    clientWidth: 760, clientHeight: 400,
    getContext(type) {
        assert.equal(type, "2d");
        lines = [];
        labels = [];
        return {
            scale() {}, fillRect() {}, beginPath() {}, moveTo() {}, stroke() {}, fill() {},
            save() {}, translate() {}, rotate() {}, restore() {}, setLineDash() {},
            rect() {}, ellipse() {}, roundRect() {}, arc() {},
            measureText: text => ({width: text.length * 8}),
            fillText(text) { labels.push(text); },
            lineTo(x, y) {
                assert.ok(Number.isFinite(x) && Number.isFinite(y));
                lines.push([x, y]);
            }
        };
    }
});
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
require("node:vm").runInNewContext(script, {document, devicePixelRatio: 2, addEventListener() {}});

assert.equal(tabs.children.length, 3);
assert.equal(badge.textContent, "保留副本");
assert.equal(direction.value, "1");
assert.equal(rows.children[1].className, "selected");
assert.equal(rows.children[1].children.at(-1).dataset.label, "结果");
assert.equal(rows.children[1].children.at(-1).textContent, "已选中");
assert.match(map["aria-label"], /先直后斜 已选中/);
assert.ok(lines.length && labels.includes("U1.8"));

const kept = lines;
direction.value = "0";
direction.onchange();
assert.equal(rows.children[0].className, "selected");
assert.match(map["aria-label"], /先斜后直 未通过检查/);
assert.match(nodes.caption.textContent, /未采用/);
assert.notDeepEqual(lines, kept);

tabs.children[1].onclick();
assert.equal(badge.textContent, "全部淘汰");
assert.equal(tabs.children[0]["aria-pressed"], "false");
assert.equal(tabs.children[1]["aria-pressed"], "true");
assert.match(dots.children[0].textContent, /TIME/);
assert.ok(labels.includes("!"));
const local = lines;
const inside = ([x, y]) => x >= 0 && x <= map.clientWidth && y >= 0 && y <= map.clientHeight;
assert.ok(local.some(p => !inside(p)));
zoom.onclick();
assert.equal(zoom["aria-pressed"], "false");
assert.ok(lines.length && lines.every(inside));
zoom.onclick();
assert.deepEqual(lines, local);

tabs.children[2].onclick();
assert.equal(badge.textContent, "未试修");
assert.ok(direction.hidden && zoom.hidden);
assert.equal(rows.children.length + dots.children.length, 0);
assert.ok(lines.length && !labels.includes("!"));

tabs.children[0].onclick();
assert.ok(!direction.hidden && !zoom.hidden);
assert.equal(direction.value, "1");
assert.deepEqual(lines, kept);
"""


@unittest.skipUnless(NODE, "Node.js required for the embedded report script")
class TraceRendering(unittest.TestCase):
    def test_select_switch_and_zoom(self):
        report = fixtures.TrialReport()
        self.addCleanup(report.doCleanups)
        report.setUp()
        kept = report.launch("kept", reject=["diagonal-first"])
        rejected = report.launch("rejected", "U1.3/R3.1", reject=["diagonal-first", "diagonal-last"])
        empty = report.launch("empty", "C3.2/U1.1")
        report.report(kept, rejected, empty)
        result = subprocess.run([NODE, "-e", REPLAY], input=report.html.read_text("utf-8"),
                                encoding="utf-8", capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
