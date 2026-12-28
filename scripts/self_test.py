#!/usr/bin/env python3
"""
self_test.py - Standalone regression test harness for the `eda-concept-to-fab` skill.

Runs offline using temporary synthetic fixtures.
Pass `--online` to additionally verify live JLC SMT API queries and alternative part search.

Usage:
  python scripts/self_test.py
  python scripts/self_test.py --online
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"


def run_cmd(label: str, cmd: list[str], expect_rc: int = 0) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if p.returncode != expect_rc:
        print(f"[FAIL] {label}: exit {p.returncode}, expected {expect_rc}")
        if p.stdout:
            print("  STDOUT:", p.stdout.strip())
        if p.stderr:
            print("  STDERR:", p.stderr.strip())
        raise AssertionError(label)
    print(f"[PASS] {label}")
    return p


def check_docs_and_js(tmp: Path) -> None:
    # 1. SKILL.md YAML frontmatter + relative links across SKILL.md and references/*.md
    skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert skill_md.startswith("---\n"), "SKILL.md missing YAML frontmatter"
    fm = skill_md.split("---", 2)[1]
    assert "name: eda-concept-to-fab" in fm and "description:" in fm, "Invalid SKILL.md frontmatter"

    md_files = [
        SKILL_DIR / "SKILL.md",
        *sorted((SKILL_DIR / "references").glob("*.md")),
        *sorted((SKILL_DIR / "examples").glob("*.md")),
    ]
    checked_links = 0
    for md in md_files:
        txt = md.read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)]+)\)", txt):
            if target.startswith(("http://", "https://", "file://", "#")):
                continue
            resolved = (md.parent / target).resolve()
            assert resolved.exists(), f"Broken relative link in {md.name}: {target}"
            checked_links += 1
    print(f"[PASS] Markdown frontmatter & {checked_links} relative links across {len(md_files)} docs")

    # 2. JSON templates
    for jp in sorted((SKILL_DIR / "resources").glob("*.json")):
        json.loads(jp.read_text(encoding="utf-8"))
    print("[PASS] JSON templates parse cleanly")

    # 3. JS bridges syntax check
    node = shutil.which("node")
    js_files = sorted((SCRIPTS_DIR / "eda").glob("*.js"))
    assert len(js_files) >= 25, f"Expected >= 25 JS bridge files, found {len(js_files)}"
    from eda_invoke import compose_script
    for js in [*js_files, SKILL_DIR / "examples/pulselab/route-C.js"]:
        src = compose_script(js, None, None)
        if node:
            chk = tmp / f"_chk_{js.name}"
            chk.write_text(f"async function __eda_entry__(eda) {{\n{src}\n}}\n", encoding="utf-8")
            run_cmd(f"JS syntax (node --check): {js.name}", [node, "--check", str(chk)], 0)
        else:
            assert "return" in src and src.count("{") == src.count("}"), f"JS check failed: {js.name}"
            print(f"[PASS] JS syntax (brace check): {js.name}")

    # 3b. Functional unit test for sch_geometry_lib.js under Node.js (when available)
    if node:
        geom_src = (SCRIPTS_DIR / "eda" / "sch_geometry_lib.js").read_text(encoding="utf-8")
        unit_js = tmp / "_unit_sch_geom.js"
        unit_js.write_text(
            f"const lib = (() => {{\n{geom_src}\n}})();\n"
            "if (lib.alignAnchor(172, 'odd5') !== 175) throw new Error('odd5 failed');\n"
            "if (lib.alignAnchor(172, 'even10') !== 170) throw new Error('even10 failed');\n"
            "const segs = lib.buildSplitBus('H', 100, [{pos:100,tap:120},{pos:130,tap:120},{pos:160,tap:80}]);\n"
            "if (segs.length !== 5) throw new Error('Expected 2 split trunk + 3 branch segs, got ' + segs.length);\n"
            "const st = lib.buildHorizontalStaircase([{x:200,y:500,net:'PA0'},{x:210,y:500,net:'PA1'}], 1, 20, 20, 1, 70);\n"
            "if (st[0].line[0][1] !== 520 || st[1].line[0][1] !== 540 || st[0].line[0][1] !== st[0].line[0][3]) throw new Error('staircase failed');\n"
            "console.log('sch_geometry_lib unit OK');\n",
            encoding="utf-8",
        )
        run_cmd("JS unit test (node): sch_geometry_lib.js", [node, str(unit_js)], 0)

    # 4. Every Python CLI script cleanly responds to --help
    for py in sorted(SCRIPTS_DIR.glob("*.py")):
        run_cmd(f"CLI --help: {py.name}", [sys.executable, str(py), "--help"], 0)


def check_pcb_copper_geometry(tmp: Path) -> None:
    node = shutil.which("node")
    if not node:
        return
    unit = tmp / "pcb_copper_geometry.js"
    snapshot_path = tmp / "pcb_snapshot_direct.json"
    unit.write_text(r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const invoke = (file, eda) => {
  const body = fs.readFileSync(path.join(process.argv[2], file + '.js'), 'utf8');
  const helpers = body.startsWith('// @eda-invoke pcb') ?
    fs.readFileSync(path.join(process.argv[2], '..', 'eda_support', 'pcb.js'), 'utf8') : '';
  return new AsyncFunction('eda', helpers + body)(eda);
};
const line = (net, layer, startX, startY, endX, endY, lineWidth) =>
  ({ net, layer, startX, startY, endX, endY, lineWidth });
async function main() {
  const pin = (number, x, y, net, layer = 1) => ({ number, x, y, net, layer, pad: ['RECT', 20, 20] });
  const pins = [
    pin(1, 50, 100, 'CLK'), pin(2, 250, 100, 'CLK', 2),
    pin(3, 50, 300, 'P'), pin(4, 550, 300, 'P'),
    pin(5, 50, 370, 'N'), pin(6, 410, 370, 'N'),
  ];
  const blockers = [
    pin(7, 150, 100, 'BLOCK'),
    { ...pin(8, 230, 401, 'BLOCK2'), pad: ['RECT', 340, 16] },
  ];
  const tracks = [], vias = [];
  let saves = 0;
  const eda = {
    pcb_PrimitiveComponent: {
      getAll: () => [{ designator: 'u1', primitiveId: 'u' }],
      getAllPinsByPrimitiveId: () => pins,
    },
    pcb_PrimitivePad: { getAll: () => [...pins, ...blockers] },
    pcb_PrimitivePolyline: { getAll: () => [] },
    pcb_PrimitiveLine: { getAll: () => tracks, create: (...args) => tracks.push(line(...args)) },
    pcb_PrimitiveVia: {
      getAll: () => vias,
      create: (net, x, y, hole, diameter) => vias.push({ net, x, y, diameter }),
    },
    pcb_Document: { save: () => saves++ },
  };
  globalThis.__CRIT_ROUTES__ = {
    dryRun: true,
    routes: [{ from: 'U1.1', to: 'U1.2', addReturnVia: true }],
    diffPairs: [{ posFrom: 'U1.3', posTo: 'U1.4', negFrom: 'U1.5', negTo: 'U1.6', maxSkewMm: 0.01 }],
  };
  const dry = await invoke('pcb_route_critical_nets', eda);
  assert.ok(dry.ok, JSON.stringify(dry.errors));
  assert.equal(tracks.length + vias.length + saves, 0);
  const detour = dry.plannedTracks.filter(t => t.net === 'CLK');
  assert.equal(detour.length, 3);
  assert.ok(detour.every(t => t.topology === 'VHV' && t.collisions === 0));
  assert.ok(Math.abs(detour[1].y1 - 100) > 20);
  assert.ok(dry.collisionAvoidedCount > 0);
  assert.ok(dry.diffResults[0].bumps > 1);
  assert.ok(dry.diffResults[0].skewAfterMm <= 0.01);
  const meander = dry.plannedTracks.filter(t => t.net === 'N');
  assert.ok(meander.some(t => t.y2 < 370) && meander.every(t => t.y2 <= 370));
  assert.ok(meander.some(t => Math.abs(Math.abs(t.x2 - t.x1) - Math.abs(t.y2 - t.y1)) < 0.011 && t.y2 !== t.y1));
  assert.equal(dry.plannedVias.filter(v => v.isReturn && v.net === 'GND').length, 1);
  globalThis.__CRIT_ROUTES__.dryRun = false;
  const live = await invoke('pcb_route_critical_nets', eda);
  assert.deepEqual(live.plannedTracks, dry.plannedTracks);
  assert.equal(live.tracksCreated, tracks.length);
  assert.equal(live.viasCreated, 2);
  assert.equal(live.returnViasCreated, 1);
  assert.equal(vias[1].net, 'GND');
  assert.equal(saves, 1);

  const pours = [{ layer: 16, net: 'OLD', primitiveId: 'old' }];
  const deleted = [];
  let layers = 4, rebuilds = 0, nextId = 0;
  const mil = mm => mm / 0.0254;
  eda.pcb_PrimitivePolyline = { getAll: (...args) => {
    assert.deepEqual(args, []);
    return [{ layer: 11, polygon: [0, 0, 'L', mil(60), 0, mil(60), mil(40), 0, mil(40)] }];
  } };
  eda.pcb_MathPolygon = { createPolygon: pts => ({ getSource: () => pts }) };
  eda.pcb_PrimitivePour = {
    getAll: () => pours,
    delete: ids => {
      deleted.push(...ids);
      for (let i = pours.length - 1; i >= 0; i--) if (ids.includes(pours[i].primitiveId)) pours.splice(i, 1);
    },
    create: (net, layer, complexPolygon, fill, islands, pourName) => {
      assert.equal(fill, 'solid');
      assert.equal(islands, false);
      pours.push({ net, layer, complexPolygon, pourName, primitiveId: String(++nextId) });
    },
    rebuildAllCopperRegions: () => rebuilds++,
  };
  eda.pcb_PrimitivePoured = { getAll: () => pours.map(p => ({ pourPrimitiveId: p.primitiveId })) };
  eda.pcb_Drc = { getRatlines: () => [], checkDetailed: () => ({ totalCount: 0 }) };
  eda.pcb_Layer = {
    setTheNumberOfCopperLayers: n => { layers = n; },
    getAllLayers: () => [1, 2, 15, 16, 17, 18].map((id, i) => ({ id, layerStatus: i < layers ? 1 : 0 })),
  };
  const split = [
    { layer: 16, net: '5V', x1Mm: 0, y1Mm: 0, x2Mm: 29, y2Mm: 40 },
    { layer: 16, net: '3V3', x1Mm: 30, y1Mm: 0, x2Mm: 62, y2Mm: 40 },
  ];
  globalThis.__POUR_CFG__ = { layers: 4, splitPlanes: split,
    rfKeepout: { edge: 'top', depthMm: 10 },
    keepouts: [{ x1Mm: 10, y1Mm: 10, x2Mm: 12, y2Mm: 12, layers: [15] }] };
  const result = await invoke('pcb_pour_planes', eda);
  assert.ok(result.ok && result.rfKeepoutApplied && result.splitPlanesCreated === 2, JSON.stringify(result));
  assert.deepEqual(deleted, ['old']);
  assert.equal(rebuilds, 1);
  assert.deepEqual(pours.filter(p => p.layer === 16).map(p => p.net), ['5V', '3V3']);
  const snapshot = await invoke('snapshot_pcb', eda);
  assert.equal(snapshot.board.layers, 4);
  assert.equal(snapshot.ratlines, 0);
  assert.ok(snapshot.expected_nets.includes('CLK'));
  assert.ok(snapshot.pours.every(p => p.rebuilt && p.bbox_mm.y2 <= 29.501));
  const gnd = snapshot.pours.filter(p => p.layer === 15);
  assert.equal(gnd.length, 4);
  assert.ok(gnd.every(({ bbox_mm: b }) => b.x2 <= 10 || b.x1 >= 12 || b.y2 <= 10 || b.y1 >= 12));
  fs.writeFileSync(process.argv[3], JSON.stringify(snapshot));
  const normalCheck = eda.pcb_Drc.checkDetailed;
  eda.pcb_Drc.checkDetailed = () => ({state: 'passed', totalCount: 0, failedItems: 0, violations: [{}]});
  assert.equal((await invoke('snapshot_pcb', eda)).drc.passed, false);
  eda.pcb_Drc.checkDetailed = normalCheck;

  split[1].x1Mm = 28;
  const invalid = await invoke('pcb_pour_planes', eda);
  assert.ok(!invalid.ok && /overlap/.test(invalid.errors[0]));
  assert.equal(deleted.length, 1);
  assert.equal(rebuilds, 1);

  globalThis.__POUR_CFG__ = { layers: 6 };
  const six = await invoke('pcb_pour_planes', eda);
  assert.ok(six.ok && layers === 6);
  assert.deepEqual(six.createdPours.map(p => p.layer), [15, 16, 17, 18]);

  // Exercise both autorouter pour branches and its post-rebuild stitch pass.
  eda.pcb_AutoRouting = { startAutoRouting: () => 'job', getAutoJobStatus: () => ({ state: 'done' }) };
  const groundPad = pin(9, 700, 500, 'GND');
  pins.push(groundPad);
  const groundLink = { net: 'GND', startX: groundPad.x, startY: groundPad.y, startLayer: 1,
    endX: 760, endY: 500 };
  eda.pcb_Drc.getRatlines = () => vias.some(v => v.net === 'GND' && v.x > 600) ? [] : [groundLink];
  globalThis.__ROUTE_CFG__ = { mode: 'legacy-rebuild', targetLayers: 2, pollMs: 0, autoStitchRatlines: true };
  const incomplete = await invoke('pcb_autoroute_clean', eda);
  assert.equal(incomplete.ok, false);
  assert.match(incomplete.errors.join(' '), /both endpoint layers/);
  assert.equal(incomplete.stitchedViasCreated, 0);
  groundLink.endLayer = 2;
  for (const targetLayers of [2, 4]) {
    globalThis.__ROUTE_CFG__ = { mode: 'legacy-rebuild', targetLayers, rfKeepout: { edge: 'top', depthMm: 10 }, pollMs: 0,
      autoStitchRatlines: targetLayers === 2 };
    const routed = await invoke('pcb_autoroute_clean', eda);
    assert.ok(routed.ok && routed.rfKeepoutApplied, JSON.stringify(routed));
    assert.equal(routed.stitchedViasCreated, targetLayers === 2 ? 1 : 0);
    assert.equal(routed.ratlinesRemaining, 0);
    for (const p of pours.filter(p => targetLayers === 2 ? p.layer <= 2 : p.layer >= 15)) {
      assert.ok(p.complexPolygon.getSource()[6] < mil(30));
    }
  }
}
main().catch(err => { console.error(err); process.exitCode = 1; });
""", encoding="utf-8")
    run_cmd("JS PCB geometry (routing, tuning, stitching, pours, live snapshot)",
            [node, str(unit), str(SCRIPTS_DIR / "eda"), str(snapshot_path)])
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    audit = [sys.executable, str(SCRIPTS_DIR / "pcb_pour_and_conn_audit.py"), "--json", "--snapshot"]
    result = run_cmd("PCB copper audit PASS (direct snapshot_pcb.js output)", [*audit, str(snapshot_path)])
    assert json.loads(result.stdout)["results"]["pour_coverage_pct"] > 25

    snapshot.pop("board")
    fallback = tmp / "pcb_snapshot_stackup.json"
    fallback.write_text(json.dumps(snapshot), encoding="utf-8")
    result = run_cmd("PCB copper audit PASS (stackup and board_outline fallback)", [*audit, str(fallback)])
    assert json.loads(result.stdout)["results"]["layers"] == 4

    for case, expected_issue in (("overlap", "Split-plane overlap"), ("gap", "clearance violation"),
                                 ("width", "width 0.1000"), ("rf", "Copper track")):
        sample = json.loads(snapshot_path.read_text(encoding="utf-8"))
        if case in ("overlap", "gap"):
            next(p for p in sample["pours"] if p["net"] == "3V3")["bbox_mm"]["x1"] = 28 if case == "overlap" else 29.1
        elif case == "width":
            sample["tracks"][0]["width_mm"] = 0.1
        else:
            sample["rf_keepout"] = {"x1": 0, "y1": 30, "x2": 60, "y2": 40}
            sample["tracks"][0]["y2_mm"] = 40
        fixture = tmp / f"pcb_geometry_{case}.json"
        fixture.write_text(json.dumps(sample), encoding="utf-8")
        result = run_cmd(f"PCB copper audit FAIL ({case})", [*audit, str(fixture)], 1)
        assert any(expected_issue in issue for issue in json.loads(result.stdout)["issues"])
        if case == "width":
            run_cmd("PCB copper audit PASS (configured minimum trace width)",
                    [*audit, str(fixture), "--min-trace-mm", "0.10"])


def make_synthetic_fab_fixtures(tmp: Path, drill_mm: float = 0.30, overlap: bool = False, extra_comp: bool = False) -> tuple[Path, Path, Path]:
    g_zip = tmp / f"board_{drill_mm}_{overlap}_{extra_comp}.zip"
    gko = "%MOMM*%\n%FSLAX34Y34*%\nG04 Outline 96.5x49.5mm*\nX000000Y000000D02*\nX965000Y000000D01*\nX965000Y495000D01*\nX000000Y495000D01*\nX000000Y000000D01*\nM02*\n"
    drl = f"M48\nMETRIC,TZ\nT01C{drill_mm:.4f}\n%\nT01\nX10000Y10000\nX20000Y20000\nM30\n"
    copper_sig = "%MOMM*%\n%ADD10C,0.2032*%\nD10*\nX10000Y10000D02*\nX20000Y10000D01*\nM02*\n"
    copper_plane = "%MOMM*%\n%ADD10C,0.2540*%\nG36*\nX5000Y5000D02*\nX90000Y5000D01*\nG37*\nM02*\n"
    paste_layer = "%MOMM*%\n%ADD10R,0.6X0.5*%\nD10*\nX10000Y10000D03*\nM02*\n"
    with zipfile.ZipFile(g_zip, "w") as zf:
        for ext in ("GTL", "GBL"):
            zf.writestr(f"Gerber_{ext}.{ext}", copper_sig)
        for ext in ("G1", "G2"):
            zf.writestr(f"Gerber_{ext}.{ext}", copper_plane)
        for ext in ("GTP", "GBP"):
            zf.writestr(f"Gerber_{ext}.{ext}", paste_layer)
        for ext in ("GTS", "GBS", "GTO", "GBO"):
            zf.writestr(f"Gerber_{ext}.{ext}", "G04 mask/silk*\nM02*\n")
        zf.writestr("Gerber_BoardOutlineLayer.GKO", gko)
        zf.writestr("Drill_PTH_Through.DRL", drl)

    bom = tmp / f"bom_{overlap}_{extra_comp}.csv"
    bom_rows = "Designator,Supplier Part,Quantity\nU1,C3001172,1\nR1,C25744,1\nC1,C307331,1\n"
    if extra_comp:
        bom_rows += "BZ1,C264407,1\n"
    bom.write_text(bom_rows, encoding="utf-8")

    pnp = tmp / f"pnp_{overlap}_{extra_comp}.csv"
    c1_xy = "48.25,45.60" if overlap else "10.00,10.00"
    pnp_rows = f"Designator,Layer,Mid X,Mid Y,Rotation\nU1,B,48.25,45.60,0\nR1,B,20.00,20.00,90\nC1,{'B' if overlap else 'T'},{c1_xy},0\n"
    if extra_comp:
        pnp_rows += "BZ1,B,30.00,30.00,0\n"
    pnp.write_text(pnp_rows, encoding="utf-8")
    return g_zip, bom, pnp


def run_offline_suite(tmp: Path) -> None:
    # 1. lock_manager init -> lock_diff_guard PASS -> drift FAIL -> lock_manager override -> PASS
    snap_v1 = {
        "board_outline": {"width_mm": 96.5, "height_mm": 49.5},
        "stackup": {"copper_layers": 4, "inner_planes": {"In1": "GND", "In2": "5V"}, "inner_signal_track_count": 0},
        "components": [
            {"designator": "J1", "layer": 2, "x_mm": 48.25, "y_mm": 45.6, "rotation": 0},
            {"designator": "D1", "layer": 1, "x_mm": 10.0, "y_mm": 10.0, "rotation": 90},
            {"designator": "R1", "layer": 2, "x_mm": 20.0, "y_mm": 20.0, "rotation": 0},
        ],
        "nets": ["5V", "3V3", "GND", "USB_DP", "USB_DM", "SWDIO", "SWCLK"],
        "metrics": {"bom_cost_usd": 12.5, "peak_5v_ma": 500, "peak_3v3_ma": 150},
    }
    snap_v1_p = tmp / "snap_v1.json"
    snap_v1_p.write_text(json.dumps(snap_v1, indent=2), encoding="utf-8")
    lock_p = tmp / "design_lock.json"
    spec_tpl = SKILL_DIR / "resources" / "design_spec.template.json"

    run_cmd(
        "lock_manager.py init",
        [
            sys.executable, str(SCRIPTS_DIR / "lock_manager.py"), "init",
            "--snapshot", str(snap_v1_p), "--spec", str(spec_tpl),
            # The synthetic Protel comparison below exports these two rails.
            "--lock-nets", "3V3", "GND",
            "--lock-components", "J1", "--lock-prefix", "D", "--out", str(lock_p),
        ],
        0,
    )
    run_cmd(
        "lock_diff_guard.py PASS on baseline",
        [sys.executable, str(SCRIPTS_DIR / "lock_diff_guard.py"), "--lock", str(lock_p), "--snapshot", str(snap_v1_p)],
        0,
    )

    # Move J1 -> must FAIL until explicit override
    snap_v2 = json.loads(json.dumps(snap_v1))
    snap_v2["components"][0]["x_mm"] = 12.0
    snap_v2["components"][0]["rotation"] = 90
    snap_v2_p = tmp / "snap_v2.json"
    snap_v2_p.write_text(json.dumps(snap_v2, indent=2), encoding="utf-8")
    run_cmd(
        "lock_diff_guard.py FAIL on unauthorized J1 move",
        [sys.executable, str(SCRIPTS_DIR / "lock_diff_guard.py"), "--lock", str(lock_p), "--snapshot", str(snap_v2_p)],
        1,
    )
    run_cmd(
        "lock_manager.py override (authorized J1 relocate + re-lock)",
        [
            sys.executable, str(SCRIPTS_DIR / "lock_manager.py"), "override",
            "--lock", str(lock_p), "--rev", "1.1.0", "--summary", "Relocate J1 to left edge",
            "--unlock-component", "J1", "--refresh-from", str(snap_v2_p),
        ],
        0,
    )
    run_cmd(
        "lock_diff_guard.py PASS after audited override",
        [sys.executable, str(SCRIPTS_DIR / "lock_diff_guard.py"), "--lock", str(lock_p), "--snapshot", str(snap_v2_p)],
        0,
    )

    # 2. netlist_audit.py & erc_topology_audit.py (Protel 2.0 KV format + ECO diff + ERC PASS/FAIL)
    net_before = tmp / "before.net"
    net_before.write_text(
        "PROTEL NETLIST 2.0\n"
        "[\nDESIGNATOR\nU1\nFOOTPRINT\nLQFP48\nPARTTYPE\nMCU\nSupplier Part\nC3001172\n]\n"
        "[\nDESIGNATOR\nR1\nFOOTPRINT\n0402\nPARTTYPE\n10K\nSupplier Part\nC25744\n]\n"
        "[\nDESIGNATOR\nC1\nFOOTPRINT\n0402\nPARTTYPE\n100nF\nSupplier Part\nC307331\n]\n"
        "(\n3V3\nU1-1 X Passive\nR1-1 X Passive\nC1-1 X Passive\n)\n"
        "(\nGND\nU1-2 X Passive\nR1-2 X Passive\nC1-2 X Passive\n)\n",
        encoding="utf-8",
    )
    net_after = tmp / "after.net"
    net_after.write_text(
        net_before.read_text(encoding="utf-8")
        + "[\nDESIGNATOR\nBZ1\nFOOTPRINT\nBUZZ\nPARTTYPE\nMLT\nSupplier Part\nC264407\n]\n"
        + "(\nBUZZ_PWM\nU1-5 X Passive\nBZ1-1 X Passive\n)\n",
        encoding="utf-8",
    )
    run_cmd(
        "netlist_audit.py ECO PASS",
        [
            sys.executable, str(SCRIPTS_DIR / "netlist_audit.py"),
            "--before", str(net_before), "--after", str(net_after), "--locked-net", "3V3", "GND",
        ],
        0,
    )
    run_cmd(
        "netlist_audit.py FAIL (locked net absent from baseline)",
        [sys.executable, str(SCRIPTS_DIR / "netlist_audit.py"),
         "--before", str(net_before), "--after", str(net_after), "--locked-net", "SWDIO"],
        1,
    )
    net_broken = tmp / "broken.net"
    net_broken.write_text(net_before.read_text(encoding="utf-8").replace("R1-1 X Passive\n", ""), encoding="utf-8")
    run_cmd(
        "netlist_audit.py FAIL (single-pin + locked-net loss)",
        [
            sys.executable, str(SCRIPTS_DIR / "netlist_audit.py"),
            "--before", str(net_before), "--after", str(net_broken), "--locked-net", "3V3",
        ],
        1,
    )
    run_cmd(
        "erc_topology_audit.py PASS",
        [sys.executable, str(SCRIPTS_DIR / "erc_topology_audit.py"), "--net", str(net_before)],
        0,
    )
    net_erc_bad = tmp / "erc_bad.net"
    net_erc_bad.write_text(
        "PROTEL NETLIST 2.0\n"
        "[\nDESIGNATOR\nU1\nFOOTPRINT\nLQFP48\nPARTTYPE\nMCU\n]\n"
        "[\nDESIGNATOR\nR9\nFOOTPRINT\n0402\nPARTTYPE\n10K\n]\n"
        "(\n3V3\nU1-1 X Passive\nR9-1 X Passive\nR9-2 X Passive\n)\n"
        "(\nI2C1_SCL\nU1-2 X Passive\nU1-3 X Passive\n)\n",
        encoding="utf-8",
    )
    run_cmd(
        "erc_topology_audit.py FAIL (shorted R9 + no decoupling + no I2C pullup)",
        [sys.executable, str(SCRIPTS_DIR / "erc_topology_audit.py"), "--net", str(net_erc_bad)],
        1,
    )
    net_erc_v19 = tmp / "erc_v19.net"
    net_erc_v19.write_text(
        "PROTEL NETLIST 2.0\n"
        "[\nDESIGNATOR\nU1\nFOOTPRINT\nLQFP48\nPARTTYPE\nMCU\n]\n"
        "[\nDESIGNATOR\nC1\nFOOTPRINT\n0402\nPARTTYPE\n100nF\n]\n"
        "[\nDESIGNATOR\nQ1\nFOOTPRINT\nSOT23\nPARTTYPE\nAO3400A\n]\n"
        "[\nDESIGNATOR\nJ1\nFOOTPRINT\nUSBC\nPARTTYPE\nTYPE-C\n]\n"
        "(\n3V3\nU1-1 X Passive\nC1-1 X Passive\n)\n"
        "(\n3.3V\nU1-9 X Passive\n)\n"
        "(\nGND\nU1-2 X Passive\nC1-2 X Passive\nQ1-2 X Passive\n)\n"
        "(\nSPI1_MOSI\nU1-7 X Passive\nJ1-5 X Passive\n)\n"
        "(\nSPI1_MSOI\nU1-8 X Passive\n)\n"
        "(\nBUZZ_GATE\nU1-10 X Passive\nQ1-1 X Passive\n)\n"
        "(\nUSB_DP\nU1-11 X Passive\nJ1-6 X Passive\n)\n"
        "(\nUSB_DM\nU1-12 X Passive\nJ1-7 X Passive\n)\n",
        encoding="utf-8",
    )
    run_cmd(
        "erc_topology_audit.py FAIL (split 3V3/3.3V + strict typo/MOSFET/USB ESD)",
        [sys.executable, str(SCRIPTS_DIR / "erc_topology_audit.py"), "--net", str(net_erc_v19), "--strict-warnings"],
        1,
    )

    # 3. gerber_dfm_audit.py (PASS + --emit-jlc-dir, stacked PnP FAIL, micro-drill FAIL)
    g_ok, bom_ok, pnp_ok = make_synthetic_fab_fixtures(tmp, drill_mm=0.30, overlap=False)
    jlc_out = tmp / "jlc_smt"
    run_cmd(
        "gerber_dfm_audit.py PASS (4L + 96.5x49.5 + 0.30mm drill + JLC SMT emit)",
        [
            sys.executable, str(SCRIPTS_DIR / "gerber_dfm_audit.py"),
            "--gerber", str(g_ok), "--bom", str(bom_ok), "--pnp", str(pnp_ok),
            "--layers", "4", "--width-mm", "96.5", "--height-mm", "49.5",
            "--emit-jlc-dir", str(jlc_out),
        ],
        0,
    )
    assert (jlc_out / "JLC_BOM.csv").exists() and (jlc_out / "JLC_CPL.csv").exists()
    assert "C3001172" in (jlc_out / "SMT_POLARITY_CHECKLIST.md").read_text(encoding="utf-8")

    # 3a2. gerber_layer_audit.py (PASS + empty inner plane / missing paste FAIL) & dft_bringup_audit.py
    run_cmd(
        "gerber_layer_audit.py PASS (RS-274X copper/pours/paste)",
        [sys.executable, str(SCRIPTS_DIR / "gerber_layer_audit.py"), "--gerber", str(g_ok), "--layers", "4", "--pnp", str(pnp_ok)],
        0,
    )
    bad_g_zip = tmp / "bad_layers.zip"
    with zipfile.ZipFile(bad_g_zip, "w") as zf:
        zf.writestr("Gerber_GTL.GTL", "%MOMM*%\n%ADD10C,0.0500*%\nX0Y0D01*\nM02*\n")  # 0.05mm < 0.0889mm
        zf.writestr("Gerber_GBL.GBL", "%MOMM*%\n%ADD10C,0.2000*%\nX0Y0D01*\nM02*\n")
        zf.writestr("Gerber_G1.G1", "%MOMM*%\nM02*\n")  # empty inner plane
        zf.writestr("Gerber_G2.G2", "%MOMM*%\nM02*\n")
    run_cmd(
        "gerber_layer_audit.py FAIL (0.05mm trace + empty G1/G2 + missing GTP/GBP)",
        [sys.executable, str(SCRIPTS_DIR / "gerber_layer_audit.py"), "--gerber", str(bad_g_zip), "--layers", "4", "--pnp", str(pnp_ok)],
        1,
    )

    net_swd_trapped = tmp / "swd_trapped.net"
    net_swd_trapped.write_text(
        net_before.read_text(encoding="utf-8")
        + "(\nSWDIO\nU1-34 X Passive\nR1-1 X Passive\n)\n(\nSWCLK\nU1-37 X Passive\nR1-2 X Passive\n)\n",
        encoding="utf-8",
    )
    run_cmd(
        "dft_bringup_audit.py FAIL (SWD trapped without header/TP)",
        [sys.executable, str(SCRIPTS_DIR / "dft_bringup_audit.py"), "--net", str(net_swd_trapped)],
        1,
    )
    bringup_md = tmp / "bringup.md"
    run_cmd(
        "dft_bringup_audit.py PASS + bringup_checklist.md",
        [sys.executable, str(SCRIPTS_DIR / "dft_bringup_audit.py"), "--net", str(net_before), "--write-checklist", str(bringup_md)],
        0,
    )
    assert bringup_md.exists() and "Step 1" in bringup_md.read_text(encoding="utf-8")
    g_ov, bom_ov, pnp_ov = make_synthetic_fab_fixtures(tmp, drill_mm=0.30, overlap=True)
    run_cmd(
        "gerber_dfm_audit.py FAIL (stacked PnP coordinates)",
        [
            sys.executable, str(SCRIPTS_DIR / "gerber_dfm_audit.py"),
            "--gerber", str(g_ov), "--bom", str(bom_ov), "--pnp", str(pnp_ov), "--layers", "4",
        ],
        1,
    )
    g_micro, bom_m, pnp_m = make_synthetic_fab_fixtures(tmp, drill_mm=0.10, overlap=False)
    run_cmd(
        "gerber_dfm_audit.py FAIL (0.10mm micro-drill < 0.15mm)",
        [
            sys.executable, str(SCRIPTS_DIR / "gerber_dfm_audit.py"),
            "--gerber", str(g_micro), "--bom", str(bom_m), "--pnp", str(pnp_m), "--layers", "4",
        ],
        1,
    )

    # 3b. pcb_layout_audit.py (PASS + courtyard collision FAIL) & visual_png_audit.py (PASS + black PNG FAIL)
    run_cmd(
        "pcb_layout_audit.py PASS",
        [sys.executable, str(SCRIPTS_DIR / "pcb_layout_audit.py"), "--pnp", str(pnp_ok), "--net", str(net_before), "--gerber", str(g_ok)],
        0,
    )
    run_cmd(
        "pcb_layout_audit.py FAIL (same-layer courtyard collision)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_layout_audit.py"), "--pnp", str(pnp_ov), "--gerber", str(g_ov)],
        1,
    )
    run_cmd(
        "pcb_freezone_finder.py PASS (finds 3 collision-free slots near U1)",
        [
            sys.executable, str(SCRIPTS_DIR / "pcb_freezone_finder.py"),
            "--pnp", str(pnp_ok), "--gerber", str(g_ok),
            "--layer", "Bottom", "--need-w", "6", "--need-h", "6", "--count", "3", "--near", "U1",
        ],
        0,
    )

    def _write_png(path: Path, w: int, h: int, blank: bool) -> None:
        def _chunk(tag: bytes, payload: bytes) -> bytes:
            return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        rows = bytearray()
        for y in range(h):
            rows.append(0)
            if blank:
                rows.extend(b"\x00\x00\x00" * w)
            else:
                # White canvas with dark blue circuit band across middle 20%
                px = b"\x10\x40\x90" if (h // 3 <= y <= h // 2) else b"\xff\xff\xff"
                rows.extend(px * w)
        ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        raw = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(rows))) + _chunk(b"IEND", b"")
        path.write_bytes(raw)

    good_png = tmp / "good_sch.png"
    black_png = tmp / "black_sch.png"
    _write_png(good_png, 800, 500, blank=False)
    _write_png(black_png, 800, 500, blank=True)
    run_cmd("visual_png_audit.py PASS (non-blank 800x500 PNG)", [sys.executable, str(SCRIPTS_DIR / "visual_png_audit.py"), "--images", str(good_png)], 0)
    run_cmd("visual_png_audit.py FAIL (all-black PNG detected)", [sys.executable, str(SCRIPTS_DIR / "visual_png_audit.py"), "--images", str(black_png)], 1)

    # 4. spec_budget_audit.py & pinmux_audit.py (PASS + FAIL)
    run_cmd(
        "spec_budget_audit.py PASS",
        [sys.executable, str(SCRIPTS_DIR / "spec_budget_audit.py"), "--spec", str(spec_tpl), "--bom-cost", "12.5"],
        0,
    )
    run_cmd(
        "pinmux_audit.py PASS (design_spec.template.json)",
        [sys.executable, str(SCRIPTS_DIR / "pinmux_audit.py"), "--spec", str(spec_tpl)],
        0,
    )
    # 4b. sch_layout_planner.py (single-page + multi-page array split)
    fp_out = tmp / "floorplan.json"
    run_cmd(
        "sch_layout_planner.py PASS (design_spec.template.json)",
        [sys.executable, str(SCRIPTS_DIR / "sch_layout_planner.py"), "--spec", str(spec_tpl), "--out", str(fp_out)],
        0,
    )
    arr_spec = json.loads(spec_tpl.read_text(encoding="utf-8"))
    arr_spec["functional_blocks"].append({"name": "32x8 LED Matrix Array", "part_model": "16-213/R6C"})
    arr_spec_p = tmp / "arr_spec.json"
    arr_spec_p.write_text(json.dumps(arr_spec, indent=2), encoding="utf-8")
    p_arr = run_cmd(
        "sch_layout_planner.py PASS (auto-splits matrix onto P2)",
        [sys.executable, str(SCRIPTS_DIR / "sch_layout_planner.py"), "--spec", str(arr_spec_p), "--json"],
        0,
    )
    assert json.loads(p_arr.stdout)["pageCount"] == 2, "Expected 2 pages when matrix array block is present"

    # 4c. sch_plan_lint.py (PASS template + SVG preview, FAIL overlapping block + colliding flags + unknown ref)
    sch_tpl = SKILL_DIR / "resources" / "sch_page_plan.template.json"
    sch_svg = tmp / "preview_P1.svg"
    run_cmd(
        "sch_plan_lint.py PASS (sch_page_plan.template.json + SVG blueprint preview)",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(sch_tpl), "--preview-svg", str(sch_svg)],
        0,
    )
    assert sch_svg.exists() and "<svg" in sch_svg.read_text(encoding="utf-8")

    bad_sch = json.loads(sch_tpl.read_text(encoding="utf-8"))
    bad_sch["blocks"].append({"id": "B_OVERLAP", "title": "Overlap", "x": 100, "y": 700, "width": 200, "height": 200})
    bad_sch["connections"].append({"net": "BAD", "from": "U999.1", "to": "F1.1"})
    bad_sch["buses"].append({"net": "BAD_FLAG", "axis": "H", "fixed": 740, "taps": ["J1.GND"], "flag": {"type": "Ground", "pos": 350, "dir": -1, "stubLen": 30}})
    bad_sch_p = tmp / "bad_sch_plan.json"
    bad_sch_p.write_text(json.dumps(bad_sch, indent=2), encoding="utf-8")
    run_cmd(
        "sch_plan_lint.py FAIL (block overlap + colliding flags + unknown U999 ref)",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(bad_sch_p)],
        1,
    )

    # 4d. sch_subcircuit_gen.py (5-block A3 sheet + 8x16 128-LED A3 matrix) -> sch_plan_lint PASS + --parts-geom mismatch FAIL
    p1_gen = tmp / "gen_P1.json"
    run_cmd(
        "sch_subcircuit_gen.py compose (5 blocks -> A3 P1)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "compose",
            "--blocks", "usbc_power", "xtal_hse", "decoupling_bank", "swd_reset_boot", "i2c_pullups",
            "--out", str(p1_gen),
        ],
        0,
    )
    run_cmd("sch_plan_lint.py PASS on composed 5-block A3 sheet", [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(p1_gen)], 0)

    p2_mat = tmp / "gen_P2_matrix.json"
    run_cmd(
        "sch_subcircuit_gen.py led-matrix (8x16 = 128 LEDs on A3)",
        [sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "led-matrix", "--rows", "8", "--cols", "16", "--out", str(p2_mat)],
        0,
    )
    run_cmd("sch_plan_lint.py PASS on 128-LED matrix page", [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(p2_mat)], 0)

    # --parts-geom real pin-name & parity mismatch check
    mock_geom = tmp / "parts_geom.json"
    mock_geom.write_text(json.dumps({
        "parts": [
            {
                "lcsc": "C82942",
                "name": "ME6211C33M5G-N",
                "anchorParityX": "odd5",
                "anchorParityY": "even10",
                "pins": [{"pinNumber": "1", "pinName": "IN"}, {"pinNumber": "2", "pinName": "VSS"}, {"pinNumber": "5", "pinName": "OUT"}],
            }
        ]
    }), encoding="utf-8")
    run_cmd(
        "sch_plan_lint.py FAIL (--parts-geom catches U4.VIN typo & odd5 parity mismatch)",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(sch_tpl), "--parts-geom", str(mock_geom)],
        1,
    )

    # New v1.9.0 sub-circuits (lipo_charger, buck_dcdc, mosfet_driver, rs485_can) + spec-to-plan + sch_multipg_audit
    p1_ext = tmp / "gen_P1_ext.json"
    run_cmd(
        "sch_subcircuit_gen.py compose (lipo + buck + mosfet + rs485 -> A3)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "compose",
            "--blocks", "lipo_charger", "buck_dcdc", "mosfet_driver", "rs485_can",
            "--out", str(p1_ext),
        ],
        0,
    )
    run_cmd("sch_plan_lint.py PASS on composed power/driver/RS485 A3 sheet", [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(p1_ext)], 0)

    spec_plans_dir = tmp / "spec_plans"
    example_spec = SCRIPTS_DIR.parent / "examples" / "esp32-s3-epaper" / "design_spec.json"
    run_cmd(
        "sch_subcircuit_gen.py spec-to-plan (examples/esp32-s3-epaper)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "spec-to-plan",
            "--spec", str(example_spec), "--out-dir", str(spec_plans_dir),
        ],
        0,
    )
    gen_plan_files = sorted(spec_plans_dir.glob("*_plan.json"))
    assert len(gen_plan_files) >= 1, "spec-to-plan produced no sheet plans"
    net_index_md = tmp / "sch_net_index.md"
    run_cmd(
        "sch_multipg_audit.py PASS on spec-to-plan sheets + net index MD",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_multipg_audit.py"),
            "--plans", *[str(p) for p in gen_plan_files],
            "--write-index", str(net_index_md),
        ],
        0,
    )
    assert net_index_md.exists() and "Multi-Page Schematic Net Index" in net_index_md.read_text(encoding="utf-8")

    # Multi-page negative check: duplicate designator + split 3V3/3.3V rail + cross-sheet net typo
    mp_p1 = json.loads(p1_gen.read_text(encoding="utf-8"))
    mp_p2 = json.loads(p2_mat.read_text(encoding="utf-8"))
    mp_p2["components"].append({
        "designator": "R1", "lcsc": "C25744", "x": 1500, "y": 1000, "rotation": 90,
        "anchorParityX": "even10", "anchorParityY": "even10",
    })
    mp_p2["buses"].append({"net": "3.3V", "axis": "H", "fixed": 220, "taps": ["R1.1", "D1.1"]})
    mp_p1["buses"].append({"net": "L_CMO0", "axis": "H", "fixed": 240, "taps": ["R1.1", "R2.1"]})
    mp_p1_f = tmp / "mp_bad_p1.json"
    mp_p2_f = tmp / "mp_bad_p2.json"
    mp_p1_f.write_text(json.dumps(mp_p1, indent=2), encoding="utf-8")
    mp_p2_f.write_text(json.dumps(mp_p2, indent=2), encoding="utf-8")
    run_cmd(
        "sch_multipg_audit.py FAIL (dup R1 + split 3V3/3.3V + L_CMO0/L_COM0 typo)",
        [sys.executable, str(SCRIPTS_DIR / "sch_multipg_audit.py"), "--plans", str(mp_p1_f), str(mp_p2_f)],
        1,
    )

    # v1.10.0 tests: pin-short & NoConnect conflict lint, geometry-aware MCU fanout spec-to-plan, and sch_bom_extract -> bom_optimizer
    short_plan = json.loads(sch_tpl.read_text(encoding="utf-8"))
    short_plan["sideStubs"][0]["pins"].append({"pin": "5", "net": "BAD_SHORT"})
    short_plan["noConnects"].append("U1.42")
    short_plan_f = tmp / "short_plan.json"
    short_plan_f.write_text(json.dumps(short_plan, indent=2), encoding="utf-8")
    run_cmd(
        "sch_plan_lint.py FAIL (pin multi-net short U1.5 & NoConnect conflict U1.42)",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(short_plan_f)],
        1,
    )

    # Geometry-aware MCU auto-fanout + auto-NoConnects via spec-to-plan --parts-geom
    mcu_geom_f = tmp / "mcu_geom.json"
    mcu_geom_f.write_text(json.dumps({
        "parts": [{
            "lcsc": "C2913202",
            "name": "ESP32-S3-WROOM-1-N16R8",
            "anchorParityX": "odd5",
            "anchorParityY": "even10",
            "pins": [
                {"pinNumber": "1",  "pinName": "GND",    "dx": 0,   "dy": -90},
                {"pinNumber": "2",  "pinName": "3V3",    "dx": 0,   "dy": 90},
                {"pinNumber": "3",  "pinName": "EN",     "dx": -85, "dy": 40},
                {"pinNumber": "13", "pinName": "GPIO19", "dx": -85, "dy": 20},
                {"pinNumber": "14", "pinName": "GPIO20", "dx": -85, "dy": 0},
                {"pinNumber": "15", "pinName": "GPIO8",  "dx": 85,  "dy": 20},
                {"pinNumber": "16", "pinName": "GPIO9",  "dx": 0,   "dy": 90},
                {"pinNumber": "40", "pinName": "GPIO47", "dx": 85,  "dy": -40},
            ],
        }]
    }), encoding="utf-8")
    geom_plans_dir = tmp / "spec_plans_geom"
    run_cmd(
        "sch_subcircuit_gen.py spec-to-plan --parts-geom (MCU sideStubs/staircases/noConnects)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "spec-to-plan",
            "--spec", str(example_spec), "--parts-geom", str(mcu_geom_f), "--out-dir", str(geom_plans_dir),
        ],
        0,
    )
    geom_p1 = json.loads((geom_plans_dir / "P1_plan.json").read_text(encoding="utf-8"))
    assert "U1.40" in geom_p1.get("noConnects", []), "Expected unallocated MCU pin U1.40 in noConnects"
    assert len(geom_p1.get("sideStubs", [])) >= 1 and len(geom_p1.get("staircases", [])) >= 1
    run_cmd(
        "sch_multipg_audit.py PASS on geometry-aware spec-to-plan sheets",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_multipg_audit.py"),
            "--plans", *[str(p) for p in sorted(geom_plans_dir.glob("*_plan.json"))],
            "--parts-geom", str(mcu_geom_f),
        ],
        0,
    )

    pre_bom_csv = tmp / "pre_eda_bom.csv"
    run_cmd(
        "sch_bom_extract.py PASS (pre-EDA BOM CSV + refdes hygiene)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_bom_extract.py"),
            "--plans", *[str(p) for p in sorted(geom_plans_dir.glob("*_plan.json"))],
            "--out-bom", str(pre_bom_csv),
        ],
        0,
    )
    assert pre_bom_csv.exists() and "C2913202" in pre_bom_csv.read_text(encoding="utf-8")
    sys.path.insert(0, str(SCRIPTS_DIR))
    import jlc_stock_check as _jsc
    parsed_pre = _jsc.parse_bom_csv(pre_bom_csv)
    assert any(code == "C2913202" for code, _qty, _des in parsed_pre), "jlc_stock_check failed to parse sch_bom_extract CSV"
    print(f"[PASS] jlc_stock_check.parse_bom_csv ingests sch_bom_extract CSV ({len(parsed_pre)} unique SKUs)")
    gap_plan = json.loads(p1_gen.read_text(encoding="utf-8"))
    gap_plan["components"].append({
        "designator": "R99", "lcsc": "C25744", "x": 1500, "y": 1000, "rotation": 90,
        "anchorParityX": "even10", "anchorParityY": "even10",
    })
    gap_plan_f = tmp / "gap_plan.json"
    gap_plan_f.write_text(json.dumps(gap_plan, indent=2), encoding="utf-8")
    run_cmd(
        "sch_bom_extract.py FAIL (--strict-warnings catches R99 numbering gap)",
        [sys.executable, str(SCRIPTS_DIR / "sch_bom_extract.py"), "--plans", str(gap_plan_f), "--strict-warnings"],
        1,
    )

    # v1.11.0 tests: sch_plan_diff.py (CLEAN ECO patch + LOCK CONFLICT exit 2), sch_doc_gen.py (Mermaid + checklist), enhanced SVG preview
    from draft_support.catalogue import resolve
    p1_v2 = json.loads(p1_gen.read_text(encoding="utf-8"))
    for comp in p1_v2["components"]:
        if comp["designator"] == "R1":
            comp.update(resolve({"lcsc": "C25879"}))  # Preserve Unique ID and refresh order and footprint fields.
    p1_v2["components"].append({
        "designator": "BZ1", "lcsc": "C95299", "x": 1460, "y": 540, "rotation": 0,
        "anchorParityX": "even10", "anchorParityY": "even10",
    })
    p1_v2["connections"].append({"net": "BUZZ_PWM", "from": "R1.1", "to": "BZ1.1", "route": "HV"})
    p1_v2_f = tmp / "p1_v2.json"
    p1_v2_f.write_text(json.dumps(p1_v2, indent=2), encoding="utf-8")
    out_eco_f = tmp / "compiled_sch_eco.json"
    run_cmd(
        "sch_plan_diff.py CLEAN (compiles replace R1 + add BZ1 -> apply_sch_eco JSON)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_plan_diff.py"),
            "--before", str(p1_gen), "--after", str(p1_v2_f),
            "--lock", str(lock_p), "--out-eco", str(out_eco_f),
        ],
        0,
    )
    eco_obj = json.loads(out_eco_f.read_text(encoding="utf-8"))
    assert len(eco_obj["replace"]) == 1 and eco_obj["replace"][0]["designator"] == "R1"
    assert eco_obj["replace"][0]["mpn"] == "0402WGF2201TCE" and eco_obj["replace"][0]["footprint"] == "R0402"
    assert len(eco_obj["addComponents"]) == 1 and eco_obj["addComponents"][0]["designator"] == "BZ1"

    p1_bad_lock = json.loads(p1_gen.read_text(encoding="utf-8"))
    p1_bad_lock["components"] = [c for c in p1_bad_lock["components"] if c["designator"] != "J1"]
    p1_bad_lock_f = tmp / "p1_bad_lock.json"
    p1_bad_lock_f.write_text(json.dumps(p1_bad_lock, indent=2), encoding="utf-8")
    run_cmd(
        "sch_plan_diff.py LOCK_CONFLICT (removing locked J1 -> exit 2)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_plan_diff.py"),
            "--before", str(p1_gen), "--after", str(p1_bad_lock_f), "--lock", str(lock_p),
        ],
        2,
    )

    rev_pack_md = tmp / "sch_review_pack.md"
    run_cmd(
        "sch_doc_gen.py PASS (Power Tree + Block Interconnect Mermaid + Review Checklist)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_doc_gen.py"),
            "--plans", *[str(p) for p in sorted(geom_plans_dir.glob("*_plan.json"))],
            "--spec", str(example_spec), "--out", str(rev_pack_md),
        ],
        0,
    )
    rev_txt = rev_pack_md.read_text(encoding="utf-8")
    assert "```mermaid" in rev_txt and "Power Distribution Tree" in rev_txt and "USB-C Input Hygiene" in rev_txt

    rich_svg = tmp / "rich_preview.svg"
    run_cmd(
        "sch_plan_lint.py PASS rich SVG preview (connections + NetFlags + sideStubs)",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(geom_plans_dir / "P1_plan.json"), "--preview-svg", str(rich_svg)],
        0,
    )
    svg_txt = rich_svg.read_text(encoding="utf-8")
    assert "<polyline" in svg_txt and "<circle" in svg_txt and "sideStubs" in svg_txt
    bad_pm = json.loads(spec_tpl.read_text(encoding="utf-8"))
    bad_pm["pin_allocation"]["pins"].append(
        {"mcu_pin": "PB6", "net": "BAD_CONFLICT", "bus": "I2C2", "role": "SCL", "bus_v": 5.0, "ft_5v": False}
    )
    bad_pm_p = tmp / "bad_pinmux.json"
    bad_pm_p.write_text(json.dumps(bad_pm, indent=2), encoding="utf-8")
    run_cmd(
        "pinmux_audit.py FAIL (duplicate PB6 + non-5V-tolerant + incomplete I2C2)",
        [sys.executable, str(SCRIPTS_DIR / "pinmux_audit.py"), "--spec", str(bad_pm_p)],
        1,
    )

    # 5. eco_planner.py (plan PASS + lock conflict + check-uids PASS/FAIL)
    run_cmd(
        "eco_planner.py plan CLEAN (unlocked R1 + new BZ1)",
        [
            sys.executable, str(SCRIPTS_DIR / "eco_planner.py"), "plan",
            "--net", str(net_before), "--lock", str(lock_p),
            "--touch-components", "R1", "--add-components", "BZ1", "--add-nets", "BUZZ_PWM",
        ],
        0,
    )
    run_cmd(
        "eco_planner.py plan CONFLICT (locked J1 touched -> exit 2)",
        [
            sys.executable, str(SCRIPTS_DIR / "eco_planner.py"), "plan",
            "--net", str(net_before), "--lock", str(lock_p), "--touch-components", "J1",
        ],
        2,
    )

    man_before = tmp / "before_manifest.json"
    man_after_ok = tmp / "after_manifest_ok.json"
    man_after_bad = tmp / "after_manifest_bad.json"
    man_before.write_text(json.dumps({"components": [
        {"designator": "U1", "uniqueId": "gge100"},
        {"designator": "R1", "uniqueId": "gge101"},
    ]}), encoding="utf-8")
    man_after_ok.write_text(json.dumps({"components": [
        {"designator": "U1", "uniqueId": "gge100"},
        {"designator": "R1", "uniqueId": "gge101"},
        {"designator": "BZ1", "uniqueId": "gge200"},
    ]}), encoding="utf-8")
    man_after_bad.write_text(json.dumps({"components": [
        {"designator": "U1", "uniqueId": "gge999"},
        {"designator": "R1", "uniqueId": "gge101"},
    ]}), encoding="utf-8")
    run_cmd(
        "eco_planner.py check-uids PASS",
        [sys.executable, str(SCRIPTS_DIR / "eco_planner.py"), "check-uids", "--before", str(man_before), "--after", str(man_after_ok)],
        0,
    )
    run_cmd(
        "eco_planner.py check-uids FAIL (U1 mutated Unique ID)",
        [sys.executable, str(SCRIPTS_DIR / "eco_planner.py"), "check-uids", "--before", str(man_before), "--after", str(man_after_bad)],
        1,
    )

    # 6. pcb_calc.py (IPC-2221 trace, crystal, divider, LED)
    run_cmd("pcb_calc.py trace (1.5A external)", [sys.executable, str(SCRIPTS_DIR / "pcb_calc.py"), "trace", "--amps", "1.5"], 0)
    run_cmd("pcb_calc.py crystal (20pF, 4pF stray)", [sys.executable, str(SCRIPTS_DIR / "pcb_calc.py"), "crystal", "--cl-pf", "20", "--stray-pf", "4"], 0)
    run_cmd("pcb_calc.py divider (0.6V -> 3.3V)", [sys.executable, str(SCRIPTS_DIR / "pcb_calc.py"), "divider", "--vref", "0.6", "--vout", "3.3"], 0)
    run_cmd("pcb_calc.py led (5V, 2V, 10mA)", [sys.executable, str(SCRIPTS_DIR / "pcb_calc.py"), "led", "--vsup", "5.0", "--vf", "2.0", "--ma", "10"], 0)
    p_imp50 = run_cmd("impedance_calc.py single 50R (JLC3313)", [sys.executable, str(SCRIPTS_DIR / "impedance_calc.py"), "single", "--z0", "50", "--stackup", "JLC3313", "--json"], 0)
    w50 = json.loads(p_imp50.stdout)["width_mm"]
    assert 0.14 <= w50 <= 0.25, f"Unexpected JLC3313 50-ohm width: {w50}mm"
    p_imp90 = run_cmd("impedance_calc.py diff 90R USB (JLC3313)", [sys.executable, str(SCRIPTS_DIR / "impedance_calc.py"), "diff", "--zdiff", "90", "--gap-mm", "0.15", "--stackup", "JLC3313", "--json"], 0)
    w90 = json.loads(p_imp90.stdout)["width_mm"]
    assert 0.12 <= w90 <= 0.25, f"Unexpected JLC3313 90-ohm USB width: {w90}mm"
    run_cmd("impedance_calc.py presets", [sys.executable, str(SCRIPTS_DIR / "impedance_calc.py"), "presets"], 0)

    # 7. eda_invoke.py (dry-run config injection for JS bridges)
    run_cmd(
        "eda_invoke.py run --dry-run (config injection into export_fab_bundle.js)",
        [
            sys.executable, str(SCRIPTS_DIR / "eda_invoke.py"), "run",
            "--script", str(SCRIPTS_DIR / "eda" / "export_fab_bundle.js"),
            "--config-var", "__FAB_CFG__", "--config-json", '{"prefix":"SelfTest"}',
            "--dry-run", "--json",
        ],
        0,
    )

    # 8. init_project.py & concept_to_spec.py chained pipeline (Chinese + English one-sentence concepts)
    ws_dir = tmp / "scaffolded_proj"
    run_cmd(
        "init_project.py scaffold workspace",
        [
            sys.executable, str(SCRIPTS_DIR / "init_project.py"),
            "--out-dir", str(ws_dir), "--name", "Demo Sensor", "--concept", "USB-C sensor",
            "--width-mm", "70", "--height-mm", "50", "--layers", "4", "--max-bom-usd", "12",
        ],
        0,
    )
    assert (ws_dir / "design_spec.json").exists() and (ws_dir / "design_lock.json").exists() and (ws_dir / "jlc_smt").is_dir()

    cn_spec = tmp / "cn_concept_spec.json"
    run_cmd(
        "concept_to_spec.py (Chinese ESP32-S3 e-paper + LiPo + buzzer concept)",
        [
            sys.executable, str(SCRIPTS_DIR / "concept_to_spec.py"),
            "--concept", "做一块USB-C供电的ESP32-S3温湿度墨水屏桌搭，带锂电池充电和蜂鸣器，尺寸70x50mm，4层板，BOM控制在15美元内",
            "--out", str(cn_spec),
        ],
        0,
    )
    run_cmd("spec_budget_audit.py PASS on compiled CN concept", [sys.executable, str(SCRIPTS_DIR / "spec_budget_audit.py"), "--spec", str(cn_spec)], 0)
    run_cmd("pinmux_audit.py PASS on compiled CN concept", [sys.executable, str(SCRIPTS_DIR / "pinmux_audit.py"), "--spec", str(cn_spec)], 0)
    run_cmd("sch_layout_planner.py PASS on compiled CN concept", [sys.executable, str(SCRIPTS_DIR / "sch_layout_planner.py"), "--spec", str(cn_spec)], 0)

    en_spec = tmp / "en_concept_spec.json"
    run_cmd(
        "concept_to_spec.py (English CH32V203 LED matrix + IMU badge concept)",
        [
            sys.executable, str(SCRIPTS_DIR / "concept_to_spec.py"),
            "--concept", "Build a 96.5x49.5mm 4-layer CH32V203 LED matrix badge with 6-axis IMU and 3 buttons under $20",
            "--out", str(en_spec),
        ],
        0,
    )
    run_cmd("spec_budget_audit.py PASS on compiled EN concept", [sys.executable, str(SCRIPTS_DIR / "spec_budget_audit.py"), "--spec", str(en_spec)], 0)
    run_cmd("pinmux_audit.py PASS on compiled EN concept", [sys.executable, str(SCRIPTS_DIR / "pinmux_audit.py"), "--spec", str(en_spec)], 0)
    run_cmd("sch_layout_planner.py PASS on compiled EN concept (2 pages)", [sys.executable, str(SCRIPTS_DIR / "sch_layout_planner.py"), "--spec", str(en_spec), "--json"], 0)

    # 8b. gen_board_header.py (C + MicroPython generation + netlist sync PASS/FAIL) & eda_skill.py dispatcher
    hdr_c = tmp / "board_pins.h"
    hdr_py = tmp / "board_pins.py"
    run_cmd(
        "gen_board_header.py PASS (generates C board_pins.h & MicroPython board_pins.py)",
        [sys.executable, str(SCRIPTS_DIR / "gen_board_header.py"), "--spec", str(cn_spec), "--out-c", str(hdr_c), "--out-py", str(hdr_py)],
        0,
    )
    assert "#pragma once" in hdr_c.read_text(encoding="utf-8") and "PINS = {" in hdr_py.read_text(encoding="utf-8")
    run_cmd(
        "gen_board_header.py FAIL (detects spec pin nets missing from netlist)",
        [sys.executable, str(SCRIPTS_DIR / "gen_board_header.py"), "--spec", str(cn_spec), "--verify-net", str(net_before)],
        1,
    )
    run_cmd("eda_skill.py list", [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "list"], 0)
    run_cmd("eda_skill.py calc crystal --cl-pf 20", [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "calc", "crystal", "--cl-pf", "20"], 0)

    # 9. run_gate.py unified FAB + ECO (with Unique ID guard, JLC SMT emit, report & HTML SVG dashboard) + --unpack-bundle
    fab_md = tmp / "fab_report.md"
    fab_html = tmp / "fab_dashboard.html"
    # The mechanical-lock fixture also contains J1 and D1. Add this assembly's actual placements.
    assembly_snapshot = json.loads(snap_v2_p.read_text(encoding="utf-8"))
    assembly_snapshot["components"] = [c for c in assembly_snapshot["components"] if c["designator"] != "R1"]
    assembly_snapshot["components"].extend([
        {"designator": "U1", "layer": 2, "x_mm": 48.25, "y_mm": 45.6, "rotation": 0},
        {"designator": "R1", "layer": 2, "x_mm": 20, "y_mm": 20, "rotation": 90},
        {"designator": "C1", "layer": 1, "x_mm": 10, "y_mm": 10, "rotation": 0},
    ])
    assembly_snap = tmp / "assembly.json"
    assembly_snap.write_text(json.dumps(assembly_snapshot), encoding="utf-8")
    run_cmd(
        "run_gate.py unified FAB PASS (with --emit-jlc-dir, --write-report & --write-html)",
        [
            sys.executable, str(SCRIPTS_DIR / "run_gate.py"),
            "--mode", "fab", "--title", "SelfTest Fab", "--skip-online-stock",
            "--spec", str(spec_tpl),
            "--lock", str(lock_p), "--snapshot", str(assembly_snap), "--same-placement-frame",
            "--net", str(net_before),
            "--gerber", str(g_ok), "--bom", str(bom_ok), "--pnp", str(pnp_ok),
            "--emit-jlc-dir", str(tmp / "gate_jlc"),
            "--write-report", str(fab_md),
            "--write-html", str(fab_html),
        ],
        0,
    )
    assert fab_md.exists() and "Manufacturing Readiness" in fab_md.read_text(encoding="utf-8")
    assert fab_html.exists() and "<svg id=\"pcb-svg\"" in fab_html.read_text(encoding="utf-8")
    assert (tmp / "gate_jlc" / "JLC_BOM.csv").exists()

    g_after, bom_after, pnp_after = make_synthetic_fab_fixtures(tmp, drill_mm=0.30, overlap=False, extra_comp=True)
    lock_eco_data = json.loads(lock_p.read_text(encoding="utf-8"))
    lock_eco_data["locked_nets"] = ["3V3", "GND"]
    lock_eco_p = tmp / "design_lock_eco.json"
    lock_eco_p.write_text(json.dumps(lock_eco_data, indent=2), encoding="utf-8")
    eco_md = tmp / "eco_report.md"
    assembly_snapshot["components"].append({"designator": "BZ1", "layer": 2, "x_mm": 30, "y_mm": 30, "rotation": 0})
    eco_snap = tmp / "eco_assembly.json"
    eco_snap.write_text(json.dumps(assembly_snapshot), encoding="utf-8")
    run_cmd(
        "run_gate.py unified ECO PASS (all offline gates incl. Unique ID & cross_artifact_sync)",
        [
            sys.executable, str(SCRIPTS_DIR / "run_gate.py"),
            "--mode", "eco", "--title", "SelfTest ECO", "--skip-online-stock",
            "--spec", str(spec_tpl), "--before-spec", str(spec_tpl),
            "--lock", str(lock_eco_p), "--snapshot", str(eco_snap), "--same-placement-frame",
            "--net", str(net_after), "--before-net", str(net_before),
            "--before-manifest", str(man_before), "--after-manifest", str(man_after_ok),
            "--gerber", str(g_after), "--bom", str(bom_after), "--pnp", str(pnp_after),
            "--images", str(good_png),
            "--write-eco-report", str(eco_md),
        ],
        0,
    )
    assert eco_md.exists() and "unique_id_guard" in eco_md.read_text(encoding="utf-8")

    # 9b. eco_visual_diff.py (PASS with added BZ1 + FAIL on locked J1 drift)
    eco_diff_html = tmp / "eco_diff.html"
    run_cmd(
        "eco_visual_diff.py PASS (added BZ1, 0 locked drift + SVG HTML)",
        [
            sys.executable, str(SCRIPTS_DIR / "eco_visual_diff.py"),
            "--before-pnp", str(pnp_ok), "--after-pnp", str(pnp_after),
            "--gerber", str(g_ok), "--lock", str(lock_p), "--out-html", str(eco_diff_html),
        ],
        0,
    )
    assert eco_diff_html.exists() and '<svg id="eco-diff-svg"' in eco_diff_html.read_text(encoding="utf-8")
    run_cmd(
        "eco_visual_diff.py FAIL (locked J1 displaced between snap_v1 and snap_v2)",
        [
            sys.executable, str(SCRIPTS_DIR / "eco_visual_diff.py"),
            "--before-snapshot", str(snap_v1_p), "--after-snapshot", str(snap_v2_p),
            "--lock", str(lock_p),
        ],
        1,
    )

    # Stale artifact test: 4-part net_after paired with 3-part bom_ok -> cross_artifact_sync MUST FAIL + emit remediation
    p_stale = run_cmd(
        "run_gate.py FAIL (cross_artifact_sync detects stale BOM vs netlist + emits remediation)",
        [
            sys.executable, str(SCRIPTS_DIR / "run_gate.py"),
            "--mode", "fab", "--skip-online-stock", "--json",
            "--net", str(net_after),
            "--gerber", str(g_ok), "--bom", str(bom_ok), "--pnp", str(pnp_ok),
        ],
        1,
    )
    stale_json = json.loads(p_stale.stdout)
    assert any(a["category"] == "Cross-Artifact Sync" for a in stale_json.get("remediationActions", [])), "Missing Cross-Artifact Sync remediation"

    stale_file = tmp / "stale_gate.json"
    stale_file.write_text(p_stale.stdout, encoding="utf-8")
    run_cmd(
        "remediation_advisor.py CLI on failing gate JSON",
        [sys.executable, str(SCRIPTS_DIR / "remediation_advisor.py"), "--gate-json", str(stale_file)],
        0,
    )
    run_cmd(
        "design_review_score.py FAIL on failing gate JSON (Grade D/F)",
        [sys.executable, str(SCRIPTS_DIR / "design_review_score.py"), "--gate-json", str(stale_file)],
        1,
    )
    assert "readinessScore" in stale_json and stale_json["readinessScore"]["grade"] in ("D", "F")
    ex_spec = SKILL_DIR / "examples" / "esp32-s3-epaper" / "design_spec.json"
    run_cmd("spec_budget_audit.py PASS on examples/esp32-s3-epaper", [sys.executable, str(SCRIPTS_DIR / "spec_budget_audit.py"), "--spec", str(ex_spec)], 0)
    run_cmd("pinmux_audit.py PASS on examples/esp32-s3-epaper", [sys.executable, str(SCRIPTS_DIR / "pinmux_audit.py"), "--spec", str(ex_spec)], 0)

    # 9c. pcb_place_planner.py (collision-free 35-part placement + SVG floorplan on examples/esp32-s3-epaper)
    ex_sch_plans = sorted((SKILL_DIR / "examples" / "esp32-s3-epaper" / "sch_plans").glob("*_plan.json"))
    assert len(ex_sch_plans) >= 1, "Missing examples/esp32-s3-epaper/sch_plans"
    pcb_plan_out = tmp / "pcb_place_plan.json"
    pcb_svg_out = tmp / "pcb_place_plan.svg"
    run_cmd(
        "pcb_place_planner.py PASS (35/35 parts placed, 0 overlaps + SVG floorplan)",
        [
            sys.executable, str(SCRIPTS_DIR / "pcb_place_planner.py"),
            "--spec", str(ex_spec), "--plans", *[str(p) for p in ex_sch_plans],
            "--out", str(pcb_plan_out), "--preview-svg", str(pcb_svg_out),
        ],
        0,
    )
    pp_obj = json.loads(pcb_plan_out.read_text(encoding="utf-8"))
    assert pp_obj["stats"]["placedCount"] == pp_obj["stats"]["totalComponents"] >= 30
    assert pcb_svg_out.exists() and "PCB Placement Plan" in pcb_svg_out.read_text(encoding="utf-8")

    # 9d. concept_pipeline.py one-shot end-to-end compiler (Chinese concept -> full verified hardware workspace)
    pipe_dir = tmp / "oneshot_pipe"
    run_cmd(
        "eda_skill.py pipeline PASS (one-shot Concept -> Spec, Sch, Pre-BOM, Review, PCB Plan & FW)",
        [
            sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "pipeline",
            "--concept", "做一块USB-C供电的ESP32-S3温湿度墨水屏桌搭，带锂电池充电和蜂鸣器，尺寸70x50mm，4层板，BOM控制在15美元内",
            "--out-dir", str(pipe_dir),
        ],
        0,
    )
    for rel in (
        "design_spec.json", "sch_net_index.md", "SCH_ERC_MATRIX_REPORT.md", "SCH_PINOUT_AUDIT.md", "sch_net_classes.json", "SCH_NET_CLASSES.md", "pre_eda.net", "sch_review_pack.md", "sch_explorer.html", "pre_eda_bom.csv",
        "pcb_placement_plan.json", "pcb_plan_preview.svg", "board_mech.dxf", "FAB_SPEC_NOTES.md",
        "POWER_TREE_REPORT.md", "power_tree.svg", "EMC_ESD_AUDIT.md", "BRINGUP_TEST_PLAN.md", "bench_test_log.csv",
        "bench_workbench.html",
        "ibom.html", "enclosure.scad", "HARNESS_SPEC.md", "harness_pinout.svg", "RELIABILITY_REPORT.md",
        "PCBA_QUOTE_ESTIMATE.md", "pcba_cost_curve.svg", "COMPLIANCE_PRECHECK.md", "hw_calculators.html", "BUS_ADDRESS_MAP.md", "design_review_checklist.html", "pcb_3d_preview.html", "pogo_jig.scad", "POGO_JIG_SPEC.md", "POWER_SEQ_AUDIT.md", "power_seq_timing.svg", "sch_viewer.html", "PCB_STACKUP_SPEC.md", "pcb_stackup.svg",
        "PROJECT_AUDIT_CERTIFICATE.md", "HW_RELEASE_NOTES.md",
        "hardware_portal.html", "PIPELINE_SUMMARY.md", "CONNECTIVITY_REVIEW.md", "connectivity_review.json",
        "draft_manifest.json",
        "firmware/board_pins.h", "firmware/board_pins.py", "firmware/bringup_smoke.py", "firmware/bringup_smoke.ino", "firmware/platformio.ini",
        "sch_plans/P1_plan.json", "sch_plans/P1_preview.svg",
    ):
        assert (pipe_dir / rel).exists(), f"Pipeline missing expected artifact: {rel}"
    check_draft = [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "draft-check",
                   "--draft", str(pipe_dir), "--require-manifest"]
    run_cmd("draft-check PASS (full offline inventory)", check_draft, 0)
    bench_check = [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "bench-check",
                   "--draft", str(pipe_dir), "--json"]
    run_cmd("bench-check PASS (match the blank worksheet to this draft)", bench_check, 0)
    run_cmd("bench-check rejects a blank worksheet as proof of completion", [*bench_check, "--require-complete"], 1)
    preview = pipe_dir / "sch_plans/P1_preview.svg"
    original = preview.read_bytes()
    try:
        preview.write_bytes(original + b" ")
        run_cmd("draft-check detects a modified preview", check_draft, 1)
    finally:
        preview.write_bytes(original)

    # 9e. pcb_route_audit.py (PASS on clean 4L snapshot + FAIL on thin rail, USB diff skew, long XTAL & inner tracks)
    route_ok_snap = tmp / "route_ok_snap.json"
    route_ok_snap.write_text(json.dumps({
        "stackup": {"copper_layers": 4, "inner_planes": {"In1": "GND", "In2": "5V"}, "inner_signal_track_count": 0},
        "netTrackStats": {
            "3V3": {"length_mm": 42.0, "min_width_mm": 0.30, "max_width_mm": 0.40, "track_count": 8, "via_count": 2, "layers": [1, 2]},
            "USB_DP": {"length_mm": 18.4, "min_width_mm": 0.20, "max_width_mm": 0.20, "track_count": 3, "via_count": 0, "layers": [1]},
            "USB_DM": {"length_mm": 18.9, "min_width_mm": 0.20, "max_width_mm": 0.20, "track_count": 3, "via_count": 0, "layers": [1]},
            "OSC_IN": {"length_mm": 6.2, "min_width_mm": 0.20, "max_width_mm": 0.20, "track_count": 2, "via_count": 0, "layers": [1]},
            "OSC_OUT": {"length_mm": 6.8, "min_width_mm": 0.20, "max_width_mm": 0.20, "track_count": 2, "via_count": 0, "layers": [1]},
        },
    }), encoding="utf-8")
    run_cmd(
        "pcb_route_audit.py PASS (4L planes, 3V3 IPC-2221 width, 0.5mm USB skew, tight XTAL)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_route_audit.py"), "--snapshot", str(route_ok_snap), "--spec", str(ex_spec)],
        0,
    )
    route_bad_snap = tmp / "route_bad_snap.json"
    route_bad_snap.write_text(json.dumps({
        "stackup": {"copper_layers": 4, "inner_planes": {"In1": "GND", "In2": "5V"}, "inner_signal_track_count": 2},
        "netTrackStats": {
            "3V3": {"length_mm": 42.0, "min_width_mm": 0.10, "max_width_mm": 0.10, "track_count": 8, "via_count": 1, "layers": [1]},
            "USB_DP": {"length_mm": 18.0, "min_width_mm": 0.20, "max_width_mm": 0.20, "track_count": 3, "via_count": 0, "layers": [1]},
            "USB_DM": {"length_mm": 24.5, "min_width_mm": 0.20, "max_width_mm": 0.20, "track_count": 3, "via_count": 0, "layers": [1]},
            "OSC_IN": {"length_mm": 22.0, "min_width_mm": 0.20, "max_width_mm": 0.20, "track_count": 4, "via_count": 3, "layers": [1, 2]},
        },
    }), encoding="utf-8")
    run_cmd(
        "pcb_route_audit.py FAIL (inner tracks + thin 3V3 + 6.5mm USB skew + 22mm XTAL)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_route_audit.py"), "--snapshot", str(route_bad_snap), "--spec", str(ex_spec)],
        1,
    )

    # 9f. pcb_panel_calc.py (JLCPCB V-cut panelization + edge-connector hazard detection + SVG) & run_gate 14th gate
    panel_svg = tmp / "panel_preview.svg"
    p_panel = run_cmd(
        "pcb_panel_calc.py PASS (panel array + V-cut edge-connector warning + SVG)",
        [
            sys.executable, str(SCRIPTS_DIR / "pcb_panel_calc.py"),
            "--spec", str(ex_spec), "--placement", str(SKILL_DIR / "examples" / "esp32-s3-epaper" / "pcb_placement_plan.json"),
            "--preview-svg", str(panel_svg), "--json",
        ],
        0,
    )
    panel_obj = json.loads(p_panel.stdout)
    assert panel_obj["array"]["boardsPerPanel"] >= 4 and panel_svg.exists()
    assert len(panel_obj["vcutHazards"]) >= 1, "Expected V-cut hazard warning for edge-mounted USB-C"

    p_gate14 = run_cmd(
        "run_gate.py FAIL (14th gate pcb_route_audit triggers PI/SI remediation)",
        [
            sys.executable, str(SCRIPTS_DIR / "run_gate.py"),
            "--mode", "fab", "--skip-online-stock", "--json",
            "--spec", str(ex_spec), "--snapshot", str(route_bad_snap),
        ],
        1,
    )
    gate14_obj = json.loads(p_gate14.stdout)
    assert "pcb_route_audit" in gate14_obj.get("gates", {})
    assert any(a["category"] in ("Power Integrity (PI)", "Signal Integrity (SI)") for a in gate14_obj.get("remediationActions", []))

    # 9g. pcb_pdn_thermal.py (ir-drop PASS/FAIL, thermal-vias Tj reduction, and snapshot audit PASS/FAIL)
    run_cmd(
        "pcb_pdn_thermal.py ir-drop PASS (0.5A, 30mm @ 0.5mm on 3.3V)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_pdn_thermal.py"), "ir-drop", "--amps", "0.5", "--length-mm", "30", "--width-mm", "0.5", "--vrail", "3.3"],
        0,
    )
    run_cmd(
        "pcb_pdn_thermal.py ir-drop FAIL (1.5A, 120mm @ 0.15mm > 2% drop)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_pdn_thermal.py"), "ir-drop", "--amps", "1.5", "--length-mm", "120", "--width-mm", "0.15", "--vrail", "3.3"],
        1,
    )
    p_tv = run_cmd(
        "pcb_pdn_thermal.py thermal-vias PASS (9x 0.30mm vias reduce LDO Tj)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_pdn_thermal.py"), "thermal-vias", "--power-w", "0.6", "--vias", "9", "--rth-bare", "90", "--json"],
        0,
    )
    tv_obj = json.loads(p_tv.stdout)
    assert tv_obj["tempReductionC"] > 15.0, f"Expected >15C thermal reduction, got {tv_obj}"
    run_cmd(
        "pcb_pdn_thermal.py audit PASS on route_ok_snap + esp32-s3-epaper spec",
        [sys.executable, str(SCRIPTS_DIR / "pcb_pdn_thermal.py"), "audit", "--spec", str(ex_spec), "--snapshot", str(route_ok_snap)],
        0,
    )
    pdn_bad_snap = tmp / "pdn_bad_snap.json"
    pdn_bad_snap.write_text(json.dumps({
        "stackup": {"copper_layers": 2, "inner_planes": {}, "inner_signal_track_count": 0},
        "netTrackStats": {
            "3V3": {"length_mm": 180.0, "min_width_mm": 0.12, "max_width_mm": 0.12, "track_count": 20, "via_count": 1, "layers": [1]},
            "5V": {"length_mm": 20.0, "min_width_mm": 0.50, "max_width_mm": 0.50, "track_count": 4, "via_count": 2, "layers": [1]},
        },
    }), encoding="utf-8")
    run_cmd(
        "pcb_pdn_thermal.py audit FAIL (excessive IR drop on long thin 3V3 rail)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_pdn_thermal.py"), "audit", "--spec", str(ex_spec), "--snapshot", str(pdn_bad_snap)],
        1,
    )

    # 9h. gerber_svg_preview.py (offline RS-274X + Excellon HTML5/SVG viewer) & pcb_assembly_map.py (Top/Mirrored-Bottom polarity map)
    gerb_html = tmp / "gerber_viewer.html"
    gerb_svg = tmp / "gerber_preview.svg"
    run_cmd(
        "gerber_svg_preview.py PASS (RS-274X + Excellon HTML5 layer viewer & SVG)",
        [sys.executable, str(SCRIPTS_DIR / "gerber_svg_preview.py"), "--gerber", str(g_ok), "--out-html", str(gerb_html), "--out-svg", str(gerb_svg)],
        0,
    )
    assert gerb_html.exists() and "toggleLayer" in gerb_html.read_text(encoding="utf-8")
    assert gerb_svg.exists() and 'id="gerber-svg"' in gerb_svg.read_text(encoding="utf-8")

    asm_html = tmp / "assembly_map.html"
    run_cmd(
        "pcb_assembly_map.py PASS (Top & Mirrored-Bottom SMT polarity map from PnP/BOM/Gerber)",
        [
            sys.executable, str(SCRIPTS_DIR / "pcb_assembly_map.py"),
            "--pnp", str(pnp_ok), "--bom", str(bom_ok), "--gerber", str(g_ok), "--out-html", str(asm_html),
        ],
        0,
    )
    asm_txt = asm_html.read_text(encoding="utf-8")
    assert "Mirrored (Bench Flip)" in asm_txt and "PIN-1 / POL" in asm_txt

    # 9i. pcb_fab_rules.py (IPC-2221B clearance, via AR/aspect PASS & FAIL, fab-notes) & pcb_mech_check.py (3D Z-height PASS & FAIL)
    run_cmd(
        "pcb_fab_rules.py clearance PASS (230V AC IPC-2221B spacing)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_fab_rules.py"), "clearance", "--voltage-v", "230"],
        0,
    )
    run_cmd(
        "pcb_fab_rules.py via-check PASS (0.30/0.55mm 4L standard)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_fab_rules.py"), "via-check", "--drill-mm", "0.30", "--pad-mm", "0.55", "--layers", "4"],
        0,
    )
    run_cmd(
        "pcb_fab_rules.py via-check FAIL (0.12/0.25mm microvia & thin AR)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_fab_rules.py"), "via-check", "--drill-mm", "0.12", "--pad-mm", "0.25", "--layers", "4"],
        1,
    )
    fab_notes_md = tmp / "FAB_SPEC_NOTES.md"
    run_cmd(
        "pcb_fab_rules.py fab-notes PASS (generates factory FAB_SPEC_NOTES.md)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_fab_rules.py"), "fab-notes", "--spec", str(ex_spec), "--out", str(fab_notes_md)],
        0,
    )
    assert fab_notes_md.exists() and "IPC-A-600 Class 2" in fab_notes_md.read_text(encoding="utf-8")

    ex_pcb_place = SKILL_DIR / "examples" / "esp32-s3-epaper" / "pcb_placement_plan.json"
    run_cmd(
        "pcb_mech_check.py PASS (3D Z-height within 9.0mm Top ceiling)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_mech_check.py"), "--placement", str(ex_pcb_place), "--max-top-z-mm", "9.0"],
        0,
    )
    run_cmd(
        "pcb_mech_check.py FAIL (tall header exceeds 4.0mm slim enclosure ceiling)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_mech_check.py"), "--placement", str(ex_pcb_place), "--max-top-z-mm", "4.0"],
        1,
    )

    # 9j. gerber_diff.py (ECO copper/drill diff PASS + outline drift FAIL) & pcb_dxf_export.py (AutoCAD R12 DXF)
    g_eco = tmp / "eco_after_gerber.zip"
    with zipfile.ZipFile(g_ok, "r") as zin, zipfile.ZipFile(g_eco, "w") as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename.upper().endswith(".GTL"):
                raw = raw.replace(b"M02*", b"X100000Y100000D02*\nX250000Y100000D01*\nM02*")
            zout.writestr(item, raw)
    gdiff_html = tmp / "gerber_diff.html"
    p_gd = run_cmd(
        "gerber_diff.py PASS (same outline + added ECO copper track + HTML5 viewer)",
        [sys.executable, str(SCRIPTS_DIR / "gerber_diff.py"), "--before", str(g_ok), "--after", str(g_eco), "--out-html", str(gdiff_html), "--json"],
        0,
    )
    gd_obj = json.loads(p_gd.stdout)
    assert gd_obj["layers"][".GTL"]["linesAdded"] == 1 and gdiff_html.exists()
    assert 'id="gerber-diff-svg"' in gdiff_html.read_text(encoding="utf-8")

    g_drift = tmp / "drift_gerber.zip"
    with zipfile.ZipFile(g_ok, "r") as zin, zipfile.ZipFile(g_drift, "w") as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename.upper().endswith(".GKO"):
                raw = b"%MOMM*%\n%FSLAX44Y44*%\n%ADD10C,0.2000*%\nD10*\nX0Y0D02*\nX1050000Y0D01*\nX1050000Y550000D01*\nX0Y550000D01*\nX0Y0D01*\nM02*\n"
            zout.writestr(item, raw)
    run_cmd(
        "gerber_diff.py FAIL (detects unauthorized .GKO board outline drift)",
        [sys.executable, str(SCRIPTS_DIR / "gerber_diff.py"), "--before", str(g_ok), "--after", str(g_drift)],
        1,
    )

    out_dxf = tmp / "board_mech.dxf"
    run_cmd(
        "pcb_dxf_export.py PASS (exports AutoCAD R12 AC1009 DXF outline & connectors)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_dxf_export.py"), "--spec", str(ex_spec), "--placement", str(ex_pcb_place), "--out", str(out_dxf)],
        0,
    )
    dxf_txt = out_dxf.read_text(encoding="utf-8")
    assert "AC1009" in dxf_txt and "BOARD_OUTLINE" in dxf_txt and "EDGE_CONNECTORS" in dxf_txt

    # 9k. pcb_signoff_pack.py one-shot PCB manufacturing sign-off & handover bundle
    signoff_dir = tmp / "pcb_signoff"
    run_cmd(
        "eda_skill.py pcb-signoff PASS (11-stage PCB sign-off & full handover bundle)",
        [
            sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "pcb-signoff",
            "--spec", str(spec_tpl), "--gerber", str(g_ok), "--bom", str(bom_ok),
            "--pnp", str(pnp_ok), "--net", str(net_before), "--snapshot", str(route_ok_snap),
            "--out-dir", str(signoff_dir),
        ],
        0,
    )
    for rel in (
        "PCB_SIGNOFF_REPORT.md", "FAB_SPEC_NOTES.md", "board_mech.dxf",
        "gerber_viewer.html", "gerber_preview.svg", "assembly_map.html",
        "panel_preview.svg", "jlc_smt/JLC_BOM.csv", "jlc_smt/JLC_CPL.csv",
    ):
        assert (signoff_dir / rel).exists(), f"pcb-signoff missing expected artifact: {rel}"

    # 9l. bom_risk_audit.py (PASS + insufficient-stock FAIL) & bringup_fw_gen.py (MicroPython & Arduino smoke test)
    bom_risk_md = tmp / "bom_risk.md"
    run_cmd(
        "bom_risk_audit.py PASS on examples/esp32-s3-epaper pre_eda_bom.csv",
        [
            sys.executable, str(SCRIPTS_DIR / "bom_risk_audit.py"),
            "--bom", str(SKILL_DIR / "examples" / "esp32-s3-epaper" / "pre_eda_bom.csv"),
            "--boards", "50", "--write-md", str(bom_risk_md),
        ],
        0,
    )
    assert bom_risk_md.exists() and "Readiness Score" in bom_risk_md.read_text(encoding="utf-8")

    bad_stock_f = tmp / "bad_stock.json"
    bad_stock_f.write_text(json.dumps({
        "parts": [{"code": "C2913202", "stock": 5, "libraryType": "expand", "unitPriceUsd": 4.2, "package": "WROOM"}]
    }), encoding="utf-8")
    run_cmd(
        "bom_risk_audit.py FAIL (insufficient stock for 50-board production run)",
        [
            sys.executable, str(SCRIPTS_DIR / "bom_risk_audit.py"),
            "--bom", str(SKILL_DIR / "examples" / "esp32-s3-epaper" / "pre_eda_bom.csv"),
            "--stock-json", str(bad_stock_f), "--boards", "50",
        ],
        1,
    )

    smoke_py = tmp / "bringup_smoke.py"
    smoke_ino = tmp / "bringup_smoke.ino"
    run_cmd(
        "bringup_fw_gen.py PASS (generates MicroPython & Arduino bring-up self-tests)",
        [
            sys.executable, str(SCRIPTS_DIR / "bringup_fw_gen.py"),
            "--spec", str(ex_spec), "--out-py", str(smoke_py), "--out-ino", str(smoke_ino),
        ],
        0,
    )
    assert "SoftI2C" in smoke_py.read_text(encoding="utf-8") and "scanI2C" in smoke_ino.read_text(encoding="utf-8")

    # 9m. eco_pipeline.py (plan CLEAN, plan LOCK_CONFLICT exit 2, verify PASS) & battery_power_calc.py (runtime/charger PASS & FAIL)
    eco_plan_dir = tmp / "eco_plan_out"
    run_cmd(
        "eda_skill.py eco-run plan CLEAN (sch_eco + pcb_unlock + freezones + plan MD)",
        [
            sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "eco-run", "plan",
            "--before-plan", str(p1_gen), "--after-plan", str(p1_v2_f),
            "--before-net", str(net_before), "--lock", str(lock_p),
            "--before-snapshot", str(snap_v2_p), "--out-dir", str(eco_plan_dir),
        ],
        0,
    )
    for rel in ("sch_eco.json", "pcb_unlock.json", "eco_freezones.json", "ECO_EXECUTION_PLAN.md"):
        assert (eco_plan_dir / rel).exists(), f"eco-run plan missing {rel}"

    run_cmd(
        "eda_skill.py eco-run plan LOCK_CONFLICT (removing locked J1 -> exit 2)",
        [
            sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "eco-run", "plan",
            "--before-plan", str(p1_gen), "--after-plan", str(p1_bad_lock_f),
            "--before-net", str(net_before), "--lock", str(lock_p),
            "--out-dir", str(tmp / "eco_plan_bad"),
        ],
        2,
    )

    eco_ver_dir = tmp / "eco_verify_out"
    run_cmd(
        "eda_skill.py eco-run verify PASS (UID + netlist + lock + PCB diff + Gerber diff + report)",
        [
            sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "eco-run", "verify",
            "--before-net", str(net_before), "--after-net", str(net_after),
            "--lock", str(lock_eco_p),
            "--before-snapshot", str(snap_v2_p), "--after-snapshot", str(snap_v2_p),
            "--before-manifest", str(man_before), "--after-manifest", str(man_after_ok),
            "--before-gerber", str(g_ok), "--after-gerber", str(g_eco),
            "--before-spec", str(spec_tpl), "--after-spec", str(spec_tpl),
            "--out-dir", str(eco_ver_dir),
        ],
        0,
    )
    for rel in ("ECO_SIGNOFF_REPORT.md", "eco_visual_diff.html", "gerber_diff.html"):
        assert (eco_ver_dir / rel).exists(), f"eco-run verify missing {rel}"

    run_cmd(
        "battery_power_calc.py runtime PASS (1000mAh deep-sleep >= 14 days)",
        [
            sys.executable, str(SCRIPTS_DIR / "battery_power_calc.py"), "runtime",
            "--capacity-mah", "1000", "--active-ma", "45", "--active-sec", "2",
            "--sleep-ua", "35", "--sleep-sec", "58", "--target-days", "14",
        ],
        0,
    )
    run_cmd(
        "battery_power_calc.py runtime FAIL (200mAh misses 30-day target)",
        [
            sys.executable, str(SCRIPTS_DIR / "battery_power_calc.py"), "runtime",
            "--capacity-mah", "200", "--active-ma", "45", "--active-sec", "2",
            "--sleep-ua", "35", "--sleep-sec", "58", "--target-days", "30",
        ],
        1,
    )
    run_cmd(
        "battery_power_calc.py charger PASS (1000mAh 0.5C TP4056 R_PROG & Tj)",
        [sys.executable, str(SCRIPTS_DIR / "battery_power_calc.py"), "charger", "--capacity-mah", "1000", "--max-c-rate", "0.5"],
        0,
    )
    run_cmd(
        "battery_power_calc.py charger FAIL (1A charge without thermal vias -> Tj > 125C)",
        [sys.executable, str(SCRIPTS_DIR / "battery_power_calc.py"), "charger", "--capacity-mah", "2000", "--max-c-rate", "0.5", "--rth-ja", "150"],
        1,
    )

    # 9n. analog_calc.py (rc-filter, adc-sense PASS/FAIL, shunt, i2c-pullup PASS/FAIL) & project_portal.py
    run_cmd("analog_calc.py rc-filter PASS (1kHz, 100nF)", [sys.executable, str(SCRIPTS_DIR / "analog_calc.py"), "rc-filter", "--fc-hz", "1000", "--cap-nf", "100"], 0)
    run_cmd("analog_calc.py adc-sense PASS (4.2V LiPo -> 3.0V ADC)", [sys.executable, str(SCRIPTS_DIR / "analog_calc.py"), "adc-sense", "--vin-max", "4.2", "--vadc-max", "3.0"], 0)
    run_cmd("analog_calc.py adc-sense FAIL (Vout > Vref clipping)", [sys.executable, str(SCRIPTS_DIR / "analog_calc.py"), "adc-sense", "--vin-max", "12.0", "--vadc-max", "4.0", "--vref", "3.3"], 1)
    run_cmd("analog_calc.py shunt PASS (2A, 100mV -> 50mOhm)", [sys.executable, str(SCRIPTS_DIR / "analog_calc.py"), "shunt", "--imax-a", "2.0", "--vdrop-mv", "100"], 0)
    run_cmd("analog_calc.py i2c-pullup PASS (3.3V, 400kHz, 80pF)", [sys.executable, str(SCRIPTS_DIR / "analog_calc.py"), "i2c-pullup", "--vdd", "3.3", "--speed-khz", "400", "--cb-pf", "80"], 0)
    run_cmd("analog_calc.py i2c-pullup FAIL (excessive 500pF @ 1MHz)", [sys.executable, str(SCRIPTS_DIR / "analog_calc.py"), "i2c-pullup", "--vdd", "3.3", "--speed-khz", "1000", "--cb-pf", "500"], 1)

    portal_out = tmp / "test_portal.html"
    run_cmd(
        "project_portal.py PASS (compiles examples/esp32-s3-epaper interactive portal)",
        [sys.executable, str(SCRIPTS_DIR / "project_portal.py"), "--project-dir", str(SKILL_DIR / "examples" / "esp32-s3-epaper"), "--out", str(portal_out)],
        0,
    )
    ptxt = portal_out.read_text(encoding="utf-8")
    assert "Hardware Engineering Portal" in ptxt and "filterBom" in ptxt and "SoftI2C" in ptxt and "copyCode" in ptxt and "Open Interactive iBOM" in ptxt

    # 9o. power_tree_audit.py (PASS + dropout/overtemp FAIL), emc_esd_audit.py (audit PASS + missing flyback FAIL + clearance), bringup_testplan.py
    pt_md = tmp / "POWER_TREE_REPORT.md"
    pt_svg = tmp / "power_tree.svg"
    run_cmd(
        "power_tree_audit.py PASS on examples/esp32-s3-epaper (+ SVG & MD)",
        [
            sys.executable, str(SCRIPTS_DIR / "power_tree_audit.py"),
            "--spec", str(ex_spec), "--out-md", str(pt_md), "--out-svg", str(pt_svg),
        ],
        0,
    )
    assert pt_md.exists() and "Power Distribution Tree" in pt_md.read_text(encoding="utf-8")
    assert pt_svg.exists() and "<svg" in pt_svg.read_text(encoding="utf-8")

    bad_pt_spec = tmp / "bad_power_tree.json"
    bad_pt_spec.write_text(json.dumps({
        "power_budget": {
            "input_source": "1S LiPo 3.0V-4.2V",
            "rails": [
                {"net": "VBAT", "voltage_v": 3.7, "vin_v": 3.7, "vin_min_v": 3.0, "typical_ma": 10, "peak_ma": 20, "max_current_ma": 1000, "source_rail": "INPUT", "regulator_type": "DIRECT"},
                {"net": "3V3", "voltage_v": 3.3, "vin_v": 3.7, "vin_min_v": 3.0, "typical_ma": 200, "peak_ma": 500, "max_current_ma": 800, "source_rail": "VBAT", "regulator_type": "LDO", "regulator": "AMS1117-3.3"},
            ],
        }
    }), encoding="utf-8")
    run_cmd(
        "power_tree_audit.py FAIL (AMS1117-3.3 dropout violation on 3.0V LiPo cutoff)",
        [sys.executable, str(SCRIPTS_DIR / "power_tree_audit.py"), "--spec", str(bad_pt_spec)],
        1,
    )

    emc_md = tmp / "EMC_ESD_AUDIT.md"
    run_cmd(
        "emc_esd_audit.py audit PASS on examples/esp32-s3-epaper",
        [
            sys.executable, str(SCRIPTS_DIR / "emc_esd_audit.py"), "audit",
            "--spec", str(ex_spec), "--plans", *[str(p) for p in ex_sch_plans], "--out-md", str(emc_md),
        ],
        0,
    )
    assert emc_md.exists() and "ESD-USB" in emc_md.read_text(encoding="utf-8")

    bad_emc_spec = tmp / "bad_emc.json"
    bad_emc_spec.write_text(json.dumps({
        "functional_blocks": [{"name": "Relay Actuator", "part_model": "SRD-05VDC-SL-C", "notes": "5V coil"}],
        "power_budget": {"rails": [{"net": "5V", "voltage_v": 5.0}]},
        "mechanical_and_stackup": {"copper_layers": 2},
    }), encoding="utf-8")
    run_cmd(
        "emc_esd_audit.py audit FAIL (inductive relay missing flyback diode)",
        [sys.executable, str(SCRIPTS_DIR / "emc_esd_audit.py"), "audit", "--spec", str(bad_emc_spec)],
        1,
    )
    run_cmd(
        "emc_esd_audit.py clearance PASS (325V DC coated IPC-2221B & IEC-60664 PD2)",
        [sys.executable, str(SCRIPTS_DIR / "emc_esd_audit.py"), "clearance", "--voltage", "325", "--coated", "--pollution", "2"],
        0,
    )

    tp_md = tmp / "BRINGUP_TEST_PLAN.md"
    tp_csv = tmp / "bench_test_log.csv"
    run_cmd(
        "bringup_testplan.py PASS (Day-1 lab bench bring-up & factory QC CSV)",
        [sys.executable, str(SCRIPTS_DIR / "bringup_testplan.py"), "--spec", str(ex_spec), "--out-md", str(tp_md), "--out-csv", str(tp_csv)],
        0,
    )
    assert tp_md.exists() and "SHT30" in tp_md.read_text(encoding="utf-8") and "1-ColdCheck" in tp_csv.read_text(encoding="utf-8")

    # 9p. dcdc_calc.py (buck/boost PASS + invalid FAIL), ibom_gen.py (Pre-EDA + Post-EDA), enclosure_scad_gen.py
    run_cmd("dcdc_calc.py buck PASS (12V->3.3V @ 1.5A, 500kHz)", [sys.executable, str(SCRIPTS_DIR / "dcdc_calc.py"), "buck", "--vin-max", "12", "--vout", "3.3", "--iout-a", "1.5"], 0)
    run_cmd("dcdc_calc.py buck FAIL (Vin <= Vout)", [sys.executable, str(SCRIPTS_DIR / "dcdc_calc.py"), "buck", "--vin-max", "3.3", "--vout", "5.0", "--iout-a", "1.0"], 1)
    run_cmd("dcdc_calc.py boost PASS (3.3V->12V @ 0.5A, 500kHz)", [sys.executable, str(SCRIPTS_DIR / "dcdc_calc.py"), "boost", "--vin-min", "3.3", "--vout", "12.0", "--iout-a", "0.5"], 0)
    run_cmd("dcdc_calc.py boost FAIL (excessive D > 85%: 3.0V -> 36V)", [sys.executable, str(SCRIPTS_DIR / "dcdc_calc.py"), "boost", "--vin-min", "3.0", "--vout", "36.0", "--iout-a", "0.5"], 1)

    ibom_pre = tmp / "ibom_pre.html"
    run_cmd(
        "ibom_gen.py Pre-EDA PASS (pcb_placement_plan.json + BOM -> interactive ibom.html)",
        [
            sys.executable, str(SCRIPTS_DIR / "ibom_gen.py"),
            "--placement", str(ex_pcb_place), "--bom", str(SKILL_DIR / "examples" / "esp32-s3-epaper" / "pre_eda_bom.csv"),
            "--spec", str(ex_spec), "--out", str(ibom_pre),
        ],
        0,
    )
    ib_txt = ibom_pre.read_text(encoding="utf-8")
    assert "Interactive BOM" in ib_txt and "toggleGroupPlaced" in ib_txt and "Bottom (Flip)" in ib_txt

    ibom_post = tmp / "ibom_post.html"
    run_cmd(
        "ibom_gen.py Post-EDA PASS (PickAndPlace.csv + BOM -> interactive ibom.html)",
        [sys.executable, str(SCRIPTS_DIR / "ibom_gen.py"), "--pnp", str(pnp_ok), "--bom", str(bom_ok), "--out", str(ibom_post)],
        0,
    )
    assert ibom_post.exists() and "renderPcb" in ibom_post.read_text(encoding="utf-8")

    scad_out = tmp / "enclosure.scad"
    run_cmd(
        "enclosure_scad_gen.py PASS (parametric 3D OpenSCAD enclosure with standoffs & port cutouts)",
        [
            sys.executable, str(SCRIPTS_DIR / "enclosure_scad_gen.py"),
            "--spec", str(ex_spec), "--placement", str(ex_pcb_place), "--out", str(scad_out),
        ],
        0,
    )
    scad_txt = scad_out.read_text(encoding="utf-8")
    assert "module base_shell()" in scad_txt and "module lid_shell()" in scad_txt and "MOUNT_HOLES" in scad_txt

    # 9q. harness_gen.py (MD + SVG pinout card) & reliability_audit.py (PASS + under-rated MLCC FAIL)
    h_md = tmp / "HARNESS_SPEC.md"
    h_svg = tmp / "harness_pinout.svg"
    run_cmd(
        "harness_gen.py PASS (connector pinout tables & color-coded SVG reference)",
        [
            sys.executable, str(SCRIPTS_DIR / "harness_gen.py"),
            "--spec", str(ex_spec), "--plans", *[str(p) for p in ex_sch_plans],
            "--out-md", str(h_md), "--out-svg", str(h_svg),
        ],
        0,
    )
    h_text = h_md.read_text(encoding="utf-8")
    assert "## `J2`" in h_text and "| `1` | `VBAT`" in h_text and "| `2` | `GND`" in h_text
    assert "J_BAT" not in h_text and "HDR_" not in h_text and "<svg" in h_svg.read_text(encoding="utf-8")

    rel_md = tmp / "RELIABILITY_REPORT.md"
    run_cmd(
        "reliability_audit.py PASS (parts-count FIT/MTBF & thermal/voltage derating)",
        [
            sys.executable, str(SCRIPTS_DIR / "reliability_audit.py"),
            "--spec", str(ex_spec), "--bom", str(SKILL_DIR / "examples" / "esp32-s3-epaper" / "pre_eda_bom.csv"),
            "--out-md", str(rel_md),
        ],
        0,
    )
    assert rel_md.exists() and "MTBF" in rel_md.read_text(encoding="utf-8")

    bad_cap_bom = tmp / "bad_cap_bom.csv"
    bad_cap_bom.write_text("Designator,Comment,Footprint,LCSC,Quantity\nC1,10uF 6.3V X5R,0603,C19702,1\n", encoding="utf-8")
    bad_cap_spec = tmp / "bad_cap_spec.json"
    bad_cap_spec.write_text(json.dumps({"power_budget": {"rails": [{"net": "12V", "voltage_v": 12.0}]}}), encoding="utf-8")
    run_cmd(
        "reliability_audit.py FAIL (6.3V MLCC placed on 12V rail)",
        [sys.executable, str(SCRIPTS_DIR / "reliability_audit.py"), "--spec", str(bad_cap_spec), "--bom", str(bad_cap_bom)],
        1,
    )

    # 9r. pcba_quote_est.py, rf_hs_calc.py (antenna/timing/link-budget PASS & FAIL), project_audit.py (PASS 100/100 + empty FAIL)
    q_md = tmp / "PCBA_QUOTE_ESTIMATE.md"
    q_svg = tmp / "pcba_cost_curve.svg"
    run_cmd(
        "pcba_quote_est.py PASS (5-500 pcs turnkey PCBA quote + SVG cost curve)",
        [
            sys.executable, str(SCRIPTS_DIR / "pcba_quote_est.py"),
            "--spec", str(ex_spec), "--bom", str(SKILL_DIR / "examples" / "esp32-s3-epaper" / "pre_eda_bom.csv"),
            "--out-md", str(q_md), "--out-svg", str(q_svg),
        ],
        0,
    )
    assert q_md.exists() and "Unit Landed COGS" in q_md.read_text(encoding="utf-8") and "<svg" in q_svg.read_text(encoding="utf-8")

    run_cmd("rf_hs_calc.py antenna PASS (2450MHz FR-4 keepout & EMI via pitch)", [sys.executable, str(SCRIPTS_DIR / "rf_hs_calc.py"), "antenna", "--freq-mhz", "2450"], 0)
    run_cmd("rf_hs_calc.py timing PASS (1ns edge, 65mm trace critical-length check)", [sys.executable, str(SCRIPTS_DIR / "rf_hs_calc.py"), "timing", "--tr-ns", "1.0", "--len-mm", "65"], 0)
    run_cmd("rf_hs_calc.py link-budget PASS (20dBm Wi-Fi 2.4GHz >= 50m indoor)", [sys.executable, str(SCRIPTS_DIR / "rf_hs_calc.py"), "link-budget", "--tx-dbm", "20", "--rx-sens-dbm", "-98", "--freq-mhz", "2450", "--target-range-m", "50"], 0)
    run_cmd("rf_hs_calc.py link-budget FAIL (0dBm BLE misses 500m indoor target)", [sys.executable, str(SCRIPTS_DIR / "rf_hs_calc.py"), "link-budget", "--tx-dbm", "0", "--rx-sens-dbm", "-90", "--freq-mhz", "2450", "--target-range-m", "500"], 1)

    cert_md = tmp / "PROJECT_AUDIT_CERTIFICATE.md"
    run_cmd(
        "project_audit.py PASS (examples/esp32-s3-epaper reaches Grade A+ sign-off)",
        [sys.executable, str(SCRIPTS_DIR / "project_audit.py"), "--project-dir", str(SKILL_DIR / "examples" / "esp32-s3-epaper"), "--min-score", "95", "--out-md", str(cert_md)],
        0,
    )
    assert cert_md.exists() and "Grade `A+`" in cert_md.read_text(encoding="utf-8")
    empty_proj = tmp / "empty_proj"
    empty_proj.mkdir(exist_ok=True)
    run_cmd(
        "project_audit.py FAIL (empty project directory rejected)",
        [sys.executable, str(SCRIPTS_DIR / "project_audit.py"), "--project-dir", str(empty_proj)],
        1,
    )

    # 9s. bom_diff.py (diff + merge with attrition) & thermal_enclosure_calc.py (enclosure/heatsink PASS & FAIL)
    bom_v1 = tmp / "bom_v1.csv"
    bom_v2 = tmp / "bom_v2.csv"
    bom_v1.write_text("Designator,Comment,Footprint,LCSC,Quantity\nR1,10k,0402,C25744,1\nC1,100nF,0402,C307331,1\nU1,AMS1117-3.3,SOT-223,C6186,1\n", encoding="utf-8")
    bom_v2.write_text("Designator,Comment,Footprint,LCSC,Quantity\nR1,4.7k,0402,C25900,1\nC1,100nF,0402,C307331,2\nU1,AMS1117-3.3,SOT-223,C6186,1\nD1,1N4148WS,SOD-323,C2128,1\n", encoding="utf-8")
    bdiff_md = tmp / "BOM_DIFF_REPORT.md"
    run_cmd(
        "bom_diff.py diff PASS (detects added D1, qty-changed C1 & R1 substitution)",
        [sys.executable, str(SCRIPTS_DIR / "bom_diff.py"), "diff", "--before", str(bom_v1), "--after", str(bom_v2), "--out-md", str(bdiff_md)],
        0,
    )
    bdiff_txt = bdiff_md.read_text(encoding="utf-8")
    assert "Designator Part Substitutions" in bdiff_txt and "R1" in bdiff_txt and "C2128" in bdiff_txt

    merged_csv = tmp / "merged_order.csv"
    run_cmd(
        "bom_diff.py merge PASS (consolidates 2 BOMs x 10 sets with SMT attrition)",
        [sys.executable, str(SCRIPTS_DIR / "bom_diff.py"), "merge", "--boms", str(bom_v1), str(bom_v2), "--boards", "10", "--out", str(merged_csv)],
        0,
    )
    assert merged_csv.exists() and "Attrition_Spare" in merged_csv.read_text(encoding="utf-8")

    run_cmd("thermal_enclosure_calc.py enclosure PASS (0.8W in 76x56x18mm plastic)", [sys.executable, str(SCRIPTS_DIR / "thermal_enclosure_calc.py"), "enclosure", "--power-w", "0.8", "--w-mm", "76", "--d-mm", "56", "--h-mm", "18"], 0)
    run_cmd("thermal_enclosure_calc.py enclosure FAIL (8W trapped in tiny sealed plastic box)", [sys.executable, str(SCRIPTS_DIR / "thermal_enclosure_calc.py"), "enclosure", "--power-w", "8.0", "--w-mm", "50", "--d-mm", "40", "--h-mm", "15"], 1)
    run_cmd("thermal_enclosure_calc.py heatsink PASS (4W @ 40C, R_jc=3.0 -> R_sa_max=14 C/W)", [sys.executable, str(SCRIPTS_DIR / "thermal_enclosure_calc.py"), "heatsink", "--power-w", "4.0", "--t-amb", "40", "--r-jc", "3.0"], 0)
    run_cmd("thermal_enclosure_calc.py heatsink FAIL (30W through R_jc=3.0 -> impossible R_sa < 0)", [sys.executable, str(SCRIPTS_DIR / "thermal_enclosure_calc.py"), "heatsink", "--power-w", "30.0", "--t-amb", "40", "--r-jc", "3.0"], 1)

    # 9t. Schematic Deep-Upgrade: 5 new sch_subcircuit_gen.py blocks + shorted-passive lint FAIL + sch_net_tracer.py (trace/path/explore)
    new5_plan = tmp / "P_new5_plan.json"
    run_cmd(
        "sch_subcircuit_gen.py compose PASS (5 new blocks: CH340C, W25Q64, VBAT ADC, BSS138, LEDs/Keys)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "compose",
            "--blocks", "uart_usb_bridge", "spi_flash_sd", "adc_battery_sense", "level_shifter", "status_leds_keys",
            "--out", str(new5_plan),
        ],
        0,
    )
    run_cmd(
        "sch_plan_lint.py PASS on all 5 new sub-circuit blocks (0 errors, 10-grid clean)",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(new5_plan)],
        0,
    )

    shorted_plan = tmp / "shorted_passive_plan.json"
    shorted_plan.write_text(json.dumps({
        "pageName": "P_BAD", "sheetSize": "A4",
        "blocks": [{"id": "B1", "title": "Bad", "x": 40, "y": 200, "width": 300, "height": 200}],
        "components": [{"designator": "R1", "lcsc": "C25744", "x": 120, "y": 300, "rotation": 0, "anchorParityX": "even10", "anchorParityY": "even10"}],
        "connections": [],
        "buses": [{"net": "GND", "axis": "H", "fixed": 240, "taps": ["R1.1", "R1.2"], "flag": {"type": "Ground", "pos": 120, "dir": -1, "stubLen": 30}}],
    }), encoding="utf-8")
    run_cmd(
        "sch_plan_lint.py FAIL (shorted 2-pin passive R1 pins 1 & 2 both on GND)",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(shorted_plan)],
        1,
    )

    run_cmd(
        "sch_net_tracer.py trace PASS (traces 3V3 fanout on examples/esp32-s3-epaper)",
        [sys.executable, str(SCRIPTS_DIR / "sch_net_tracer.py"), "trace", "--plans", *[str(p) for p in ex_sch_plans], "--net", "3V3"],
        0,
    )
    run_cmd(
        "sch_net_tracer.py trace FAIL (unknown net rejected)",
        [sys.executable, str(SCRIPTS_DIR / "sch_net_tracer.py"), "trace", "--plans", *[str(p) for p in ex_sch_plans], "--net", "NONEXISTENT_NET_XYZ"],
        1,
    )
    run_cmd(
        "sch_net_tracer.py path PASS (BFS signal path from J1 USB-C to F1 PPTC via VBUS)",
        [sys.executable, str(SCRIPTS_DIR / "sch_net_tracer.py"), "path", "--plans", *[str(p) for p in ex_sch_plans], "--from", "J1", "--to", "F1", "--include-power"],
        0,
    )
    sch_exp_out = tmp / "test_sch_explorer.html"
    run_cmd(
        "sch_net_tracer.py explore PASS (generates zero-CDN interactive sch_explorer.html)",
        [sys.executable, str(SCRIPTS_DIR / "sch_net_tracer.py"), "explore", "--plans", *[str(p) for p in ex_sch_plans], "--out-html", str(sch_exp_out)],
        0,
    )
    assert sch_exp_out.exists() and "showNet" in sch_exp_out.read_text(encoding="utf-8")

    # 9u. Schematic v3.7: 20-block library (5 newest blocks) + sch_erc_matrix.py (PASS + contention/voltage/diffpair FAIL)
    new5_v37 = tmp / "P_new5_v37_plan.json"
    run_cmd(
        "sch_subcircuit_gen.py compose PASS (blocks 16-20: OLED, DRV8833, MAX98357A, LMV358, TJA1051T CAN)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "compose",
            "--blocks", "oled_i2c_fpc", "motor_hbridge", "audio_i2s_amp", "opamp_buffer", "can_transceiver",
            "--out", str(new5_v37),
        ],
        0,
    )
    run_cmd(
        "sch_plan_lint.py PASS on blocks 16-20 (0 errors, 10-grid clean)",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(new5_v37)],
        0,
    )

    erc_m_md = tmp / "SCH_ERC_MATRIX_REPORT.md"
    run_cmd(
        "sch_erc_matrix.py PASS on examples/esp32-s3-epaper",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_erc_matrix.py"),
            "--plans", *[str(p) for p in ex_sch_plans], "--spec", str(ex_spec), "--out-md", str(erc_m_md),
        ],
        0,
    )
    assert erc_m_md.exists() and "Pin-Direction ERC Matrix" in erc_m_md.read_text(encoding="utf-8")

    bad_erc_plan = tmp / "bad_erc_matrix.json"
    bad_erc_plan.write_text(json.dumps({
        "pageName": "P_ERC_BAD", "sheetSize": "A4",
        "components": [{"designator": "U1", "lcsc": "C1"}, {"designator": "U2", "lcsc": "C2"}],
        "connections": [
            {"net": "BUS_CLASH", "from": "U1.1", "to": "U2.1", "fromDir": "OUTPUT", "toDir": "OUTPUT"},
            {"net": "USB_DP", "from": "U1.2", "to": "U2.2"},
        ],
    }), encoding="utf-8")
    bad_v_spec = tmp / "bad_v_spec.json"
    bad_v_spec.write_text(json.dumps({
        "pin_allocation": {"mcu_vdd_v": 3.3, "pins": [{"mcu_pin": "PA1", "net": "EXT_5V_SIG", "bus_v": 5.0, "ft_5v": False, "level_shifter": False}]}
    }), encoding="utf-8")
    run_cmd(
        "sch_erc_matrix.py FAIL (OUTPUT contention + 5V->3.3V violation + missing USB_DM)",
        [sys.executable, str(SCRIPTS_DIR / "sch_erc_matrix.py"), "--plans", str(bad_erc_plan), "--spec", str(bad_v_spec)],
        1,
    )

    # 9v. Schematic v3.8: sch_netclass_gen.py + sch_netlist_gen.py (Protel 2.0 + SPICE) & interoperability with netlist_audit.py
    nc_json = tmp / "sch_net_classes.json"
    nc_md = tmp / "SCH_NET_CLASSES.md"
    run_cmd(
        "sch_netclass_gen.py PASS (classifies ESP32-S3 nets into PCB Net Classes + IPC widths)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_netclass_gen.py"),
            "--plans", *[str(p) for p in ex_sch_plans], "--spec", str(ex_spec),
            "--out-json", str(nc_json), "--out-md", str(nc_md),
        ],
        0,
    )
    nc_obj = json.loads(nc_json.read_text(encoding="utf-8"))
    nc_names = {c["name"] for c in nc_obj["classes"]}
    assert {"GND", "POWER_HIGH", "POWER_LOGIC", "DIFF_90R_USB", "I2C_OD"}.issubset(nc_names), f"Missing expected net classes: {nc_names}"

    pre_net = tmp / "pre_eda.net"
    pre_cir = tmp / "pre_eda.cir"
    run_cmd(
        "sch_netlist_gen.py PASS (compiles sch_plans -> Protel 2.0 .net & SPICE .cir)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_netlist_gen.py"),
            "--plans", *[str(p) for p in ex_sch_plans],
            "--out-net", str(pre_net), "--out-spice", str(pre_cir),
        ],
        0,
    )
    assert pre_net.exists() and "(3V3" not in pre_net.read_text(encoding="utf-8") and "3V3" in pre_net.read_text(encoding="utf-8")
    assert pre_cir.exists() and ".end" in pre_cir.read_text(encoding="utf-8")
    run_cmd(
        "erc_topology_audit.py PASS on sch_netlist_gen.py compiled Protel 2.0 netlist",
        [sys.executable, str(SCRIPTS_DIR / "erc_topology_audit.py"), "--net", str(pre_net)],
        0,
    )

    # 9w. Schematic v3.9: sch_refdes_renumber.py (geographical + locked refs) & sch_variant_gen.py (DNP/swap PASS + unknown FAIL)
    renum_dir = tmp / "renum_plans"
    renum_map = tmp / "refdes_remap.json"
    run_cmd(
        "sch_refdes_renumber.py PASS (geographical renumbering preserving locked J1 & U1)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_refdes_renumber.py"),
            "--plans", *[str(p) for p in ex_sch_plans], "--out-dir", str(renum_dir),
            "--lock", "J1", "U1", "--out-map", str(renum_map),
        ],
        0,
    )
    rm_obj = json.loads(renum_map.read_text(encoding="utf-8"))
    assert rm_obj["fullMap"]["J1"] == "J1" and rm_obj["fullMap"]["U1"] == "U1"
    run_cmd(
        "sch_plan_lint.py PASS on geographically renumbered schematic plan",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(renum_dir / ex_sch_plans[0].name)],
        0,
    )

    var_dir = tmp / "sch_variants"
    run_cmd(
        "sch_variant_gen.py PASS (generates PROD_LITE DNP/swap BOM, EasyEDA config & matrix)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_variant_gen.py"),
            "--plans", *[str(p) for p in ex_sch_plans],
            "--variant", "PROD_LITE", "--dnp", "Q1", "D1", "--swap", "R1=C25900:4.7k",
            "--out-dir", str(var_dir),
        ],
        0,
    )
    assert (var_dir / "BOM_PROD_LITE.csv").exists() and (var_dir / "dnp_config_PROD_LITE.json").exists()
    assert "SWAP:C25900" in (var_dir / "SCH_VARIANTS_MATRIX.md").read_text(encoding="utf-8")
    run_cmd(
        "sch_variant_gen.py FAIL (unknown designator in --dnp rejected)",
        [
            sys.executable, str(SCRIPTS_DIR / "sch_variant_gen.py"),
            "--plans", *[str(p) for p in ex_sch_plans],
            "--variant", "BAD", "--dnp", "NONEXISTENT_999", "--out-dir", str(tmp / "bad_var"),
        ],
        1,
    )

    # 9x. Schematic v4.0: sch_part_check.py (Golden IC pinout PASS + swapped LDO/pin-range FAIL) & sch_signoff_pack.py (9-stage one-shot)
    pinout_md = tmp / "SCH_PINOUT_AUDIT.md"
    run_cmd(
        "sch_part_check.py PASS on examples/esp32-s3-epaper Golden JLCPCB ICs",
        [sys.executable, str(SCRIPTS_DIR / "sch_part_check.py"), "--plans", *[str(p) for p in ex_sch_plans], "--out-md", str(pinout_md)],
        0,
    )
    assert pinout_md.exists() and "Golden Pinout KB" in pinout_md.read_text(encoding="utf-8")

    bad_pinout_plan = tmp / "bad_pinout_plan.json"
    bad_pinout_plan.write_text(json.dumps({
        "pageName": "P_BAD_PINOUT", "sheetSize": "A4",
        "components": [
            {"designator": "U1", "lcsc": "C6186"},   # AMS1117-3.3: Pin 1 is GND!
            {"designator": "U2", "lcsc": "C179171"}, # W25Q64 SOIC-8: max 8 pins!
        ],
        "buses": [
            {"net": "5V", "axis": "H", "fixed": 200, "taps": ["U1.1"]},
            {"net": "GND", "axis": "H", "fixed": 100, "taps": ["U1.3", "U2.9"]},
        ],
    }), encoding="utf-8")
    run_cmd(
        "sch_part_check.py FAIL (AMS1117 Pin 1 GND tied to 5V & W25Q64 Pin 9 out of range)",
        [sys.executable, str(SCRIPTS_DIR / "sch_part_check.py"), "--plans", str(bad_pinout_plan)],
        1,
    )

    sch_so_dir = tmp / "sch_signoff_out"
    run_cmd(
        "eda_skill.py sch-signoff PASS (one-shot 9-stage Schematic Sign-Off Packager)",
        [
            sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "sch-signoff",
            "--spec", str(ex_spec), "--plans", *[str(p) for p in ex_sch_plans], "--out-dir", str(sch_so_dir),
        ],
        0,
    )
    for rel in (
        "SCH_SIGNOFF_REPORT.md", "SCH_PINOUT_AUDIT.md", "SCH_ERC_MATRIX_REPORT.md",
        "SCH_NET_CLASSES.md", "sch_net_classes.json", "pre_eda.net", "pre_eda.cir",
        "pre_eda_bom.csv", "sch_net_index.md", "sch_review_pack.md", "sch_explorer.html",
    ):
        assert (sch_so_dir / rel).exists(), f"sch-signoff missing expected artifact: {rel}"

    # 9y. v4.1: footprint_calc.py (chip/soic/qfn PASS + invalid FAIL), hw_release_notes.py & calc_workbench.py
    fp_chip_svg = tmp / "r0603.svg"
    fp_qfn_svg = tmp / "qfn32.svg"
    run_cmd("footprint_calc.py chip PASS (0603 Level B + CAD SVG)", [sys.executable, str(SCRIPTS_DIR / "footprint_calc.py"), "chip", "--pkg", "0603", "--out-svg", str(fp_chip_svg)], 0)
    run_cmd("footprint_calc.py qfn PASS (QFN-32 EP 3.2mm + 65% stencil pane + SVG)", [sys.executable, str(SCRIPTS_DIR / "footprint_calc.py"), "qfn", "--pins", "32", "--pitch", "0.5", "--body", "5.0", "--ep", "3.2", "--out-svg", str(fp_qfn_svg)], 0)
    run_cmd("footprint_calc.py soic PASS (SOIC-8 1.27mm)", [sys.executable, str(SCRIPTS_DIR / "footprint_calc.py"), "soic", "--pins", "8", "--pitch", "1.27", "--span", "6.0"], 0)
    run_cmd("footprint_calc.py soic FAIL (odd pin count 7 rejected)", [sys.executable, str(SCRIPTS_DIR / "footprint_calc.py"), "soic", "--pins", "7", "--pitch", "1.27", "--span", "6.0"], 1)
    assert fp_chip_svg.exists() and "<svg" in fp_chip_svg.read_text(encoding="utf-8") and fp_qfn_svg.exists()

    rn_md = tmp / "HW_RELEASE_NOTES.md"
    run_cmd(
        "hw_release_notes.py PASS (aggregates showcase + ECO BOM diff + factory cover letter)",
        [
            sys.executable, str(SCRIPTS_DIR / "hw_release_notes.py"),
            "--project-dir", str(SKILL_DIR / "examples" / "esp32-s3-epaper"),
            "--rev", "V1.0", "--before-bom", str(bom_v1), "--out", str(rn_md),
        ],
        0,
    )
    rn_txt = rn_md.read_text(encoding="utf-8")
    assert "Factory Fab & SMT Assembly Order Checklist" in rn_txt and "ECO BOM Revision Delta" in rn_txt

    calc_html = tmp / "hw_calculators.html"
    run_cmd("calc_workbench.py PASS (8-in-1 offline EE calculator workbench)", [sys.executable, str(SCRIPTS_DIR / "calc_workbench.py"), "--out", str(calc_html)], 0)
    ctxt = calc_html.read_text(encoding="utf-8")
    assert "calcTrace" in ctxt and "calcBuck" in ctxt and "calcRf" in ctxt and "calcTh" in ctxt

    # 9z. v4.2: fw_scaffold_gen.py (strapping PASS + ESP32-S3 PSRAM / ESP32 input-only FAIL) & compliance_audit.py (PASS + leaded RoHS FAIL)
    fw_sc_dir = tmp / "fw_scaf"
    run_cmd(
        "fw_scaffold_gen.py PASS on examples/esp32-s3-epaper (0 strapping errors + platformio.ini)",
        [sys.executable, str(SCRIPTS_DIR / "fw_scaffold_gen.py"), "--spec", str(ex_spec), "--out-dir", str(fw_sc_dir)],
        0,
    )
    assert "esp32-s3-devkitc-1" in (fw_sc_dir / "platformio.ini").read_text(encoding="utf-8")

    bad_psram_spec = tmp / "bad_psram_spec.json"
    bad_psram_spec.write_text(json.dumps({
        "pin_allocation": {"mcu": "ESP32-S3-WROOM-1-N16R8", "pins": [{"mcu_pin": "GPIO35", "net": "SPI_MOSI", "bus": "SPI1", "role": "MOSI"}]}
    }), encoding="utf-8")
    run_cmd(
        "fw_scaffold_gen.py FAIL (ESP32-S3-N16R8 GPIO35 Octal-PSRAM conflict)",
        [sys.executable, str(SCRIPTS_DIR / "fw_scaffold_gen.py"), "--spec", str(bad_psram_spec)],
        1,
    )
    bad_inonly_spec = tmp / "bad_inonly_spec.json"
    bad_inonly_spec.write_text(json.dumps({
        "pin_allocation": {"mcu": "ESP32-WROOM-32E", "pins": [{"mcu_pin": "GPIO34", "net": "I2C_SDA", "bus": "I2C1", "role": "SDA"}]}
    }), encoding="utf-8")
    run_cmd(
        "fw_scaffold_gen.py FAIL (ESP32 input-only GPIO34 used as I2C SDA output)",
        [sys.executable, str(SCRIPTS_DIR / "fw_scaffold_gen.py"), "--spec", str(bad_inonly_spec)],
        1,
    )

    comp_md = tmp / "COMPLIANCE_PRECHECK.md"
    run_cmd(
        "compliance_audit.py PASS on examples/esp32-s3-epaper (RoHS + FCC modular + UN38.3 + SELV)",
        [sys.executable, str(SCRIPTS_DIR / "compliance_audit.py"), "--spec", str(ex_spec), "--out-md", str(comp_md)],
        0,
    )
    assert comp_md.exists() and "RF-MODULAR" in comp_md.read_text(encoding="utf-8")

    bad_rohs_spec = tmp / "bad_rohs.json"
    bad_rohs_spec.write_text(json.dumps({
        "mechanical_and_stackup": {"surface_finish": "HASL (with lead)"},
        "power_budget": {"rails": [{"net": "5V", "voltage_v": 5.0}]},
    }), encoding="utf-8")
    run_cmd(
        "compliance_audit.py FAIL (--strict-rohs rejects leaded HASL finish)",
        [sys.executable, str(SCRIPTS_DIR / "compliance_audit.py"), "--spec", str(bad_rohs_spec), "--strict-rohs"],
        1,
    )

    # 9za. v4.3: skill_doctor.py --strict (0 errors, 0 warnings across entire repo) & 2nd industrial showcase Grade A+ audit
    run_cmd(
        "eda_skill.py doctor --strict PASS (0 AST/link/registry/UTF-8/leak issues)",
        [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "doctor", "--strict"],
        0,
    )
    run_cmd(
        "project_audit.py PASS on 2nd industrial showcase examples/stm32-can-motor-ctrl (Grade A+)",
        [sys.executable, str(SCRIPTS_DIR / "project_audit.py"), "--project-dir", str(SKILL_DIR / "examples" / "stm32-can-motor-ctrl"), "--min-score", "95"],
        0,
    )

    # 9zb. v4.4: bus_addr_audit.py (I2C map PASS, strappable WARN, fixed-address hard collision FAIL) & opamp_filter_calc.py
    bus_md = tmp / "BUS_ADDRESS_MAP.md"
    run_cmd(
        "bus_addr_audit.py flags unresolved sensor options in examples/esp32-s3-epaper",
        [sys.executable, str(SCRIPTS_DIR / "bus_addr_audit.py"), "--spec", str(ex_spec), "--out-md", str(bus_md)],
        0,
    )
    bus_text = bus_md.read_text(encoding="utf-8")
    assert "REVIEW" in bus_text and "SHT30 / AHT20" in bus_text and "0x44" not in bus_text
    run_cmd(
        "bus_addr_audit.py FAIL (two fixed-address 0x38 AHT20 sensors collide on I2C1)",
        [sys.executable, str(SCRIPTS_DIR / "bus_addr_audit.py"), "--devices", "AHT20", "AHT20"],
        1,
    )
    run_cmd(
        "bus_addr_audit.py --strict FAIL (DS3231 0x68 + MPU6050 0x68 default collision)",
        [sys.executable, str(SCRIPTS_DIR / "bus_addr_audit.py"), "--devices", "DS3231", "MPU6050", "--strict"],
        1,
    )
    run_cmd("opamp_filter_calc.py non-inv PASS (Av=5, Rg=10k, 20kHz)", [sys.executable, str(SCRIPTS_DIR / "opamp_filter_calc.py"), "non-inv", "--gain", "5.0", "--rg-k", "10", "--bw-khz", "20"], 0)
    run_cmd("opamp_filter_calc.py inv PASS (Av=-4.7, Rin=10k)", [sys.executable, str(SCRIPTS_DIR / "opamp_filter_calc.py"), "inv", "--gain", "4.7", "--rin-k", "10"], 0)
    run_cmd("opamp_filter_calc.py zener-clamp PASS (24V -> 5.1V @ 10mA)", [sys.executable, str(SCRIPTS_DIR / "opamp_filter_calc.py"), "zener-clamp", "--vin-max", "24", "--vclamp", "5.1", "--iload-ma", "10"], 0)
    run_cmd("opamp_filter_calc.py zener-clamp FAIL (Vin <= Vclamp)", [sys.executable, str(SCRIPTS_DIR / "opamp_filter_calc.py"), "zener-clamp", "--vin-max", "3.3", "--vclamp", "5.1"], 1)

    # 9zc. v4.5: jlc_order_prep.py (BOM/CPL sanitize PASS + mismatch/C99 FAIL) & spec_compare.py (ESP32-S3 vs STM32 showcases)
    raw_bom = tmp / "raw_jlc_bom.csv"
    raw_cpl = tmp / "raw_jlc_cpl.csv"
    raw_bom.write_text("Comment,Designator,Footprint,LCSC Part #\n10k,R1,0402,C25744\nAMS1117-3.3,U1,SOT-223,C6186\n", encoding="utf-8")
    raw_cpl.write_text("Designator,Mid X,Mid Y,Layer,Rotation\nR1,10.5,20.25,TopLayer,-90\nU1,30.0,15.0,BottomLayer,360\n", encoding="utf-8")
    jlc_ready_dir = tmp / "jlc_ready"
    run_cmd(
        "jlc_order_prep.py PASS (sanitizes TopLayer/BottomLayer, -90->270, 360->0 & checklist)",
        [sys.executable, str(SCRIPTS_DIR / "jlc_order_prep.py"), "--bom", str(raw_bom), "--cpl", str(raw_cpl), "--out-dir", str(jlc_ready_dir)],
        0,
    )
    cpl_txt = (jlc_ready_dir / "JLC_CPL_READY.csv").read_text(encoding="utf-8")
    assert "Top,270" in cpl_txt and "Bottom,0" in cpl_txt and (jlc_ready_dir / "JLC_UPLOAD_CHECKLIST.md").exists()

    bad_cpl = tmp / "bad_jlc_cpl.csv"
    bad_cpl.write_text("Designator,Mid X,Mid Y,Layer,Rotation\nR1,10,20,Top,0\nU99,5,5,Top,0\n", encoding="utf-8")
    run_cmd(
        "jlc_order_prep.py FAIL (CPL part U99 missing from BOM)",
        [sys.executable, str(SCRIPTS_DIR / "jlc_order_prep.py"), "--bom", str(raw_bom), "--cpl", str(bad_cpl), "--out-dir", str(tmp / "jlc_bad")],
        1,
    )

    cmp_md = tmp / "SPEC_COMPARE.md"
    run_cmd(
        "spec_compare.py PASS (side-by-side ESP32-S3 E-Paper vs STM32 CAN Motor Controller)",
        [
            sys.executable, str(SCRIPTS_DIR / "spec_compare.py"),
            "--dir-a", str(SKILL_DIR / "examples" / "esp32-s3-epaper"),
            "--dir-b", str(SKILL_DIR / "examples" / "stm32-can-motor-ctrl"),
            "--out-md", str(cmp_md),
        ],
        0,
    )
    cmp_txt = cmp_md.read_text(encoding="utf-8")
    assert "ESP32-S3" in cmp_txt and "STM32" in cmp_txt and "Turnkey COGS (50 pcs)" in cmp_txt

    # 9zd. v4.6: mosfet_calc.py (PASS + non-logic-level Vth FAIL + thermal runaway FAIL) & review_checklist_gen.py
    run_cmd("mosfet_calc.py PASS (AO3400A 12V 2.5A 30mOhm @ 3.3V GPIO, 20kHz)", [sys.executable, str(SCRIPTS_DIR / "mosfet_calc.py"), "--vbus", "12", "--iload-a", "2.5", "--rdson-mohm", "30", "--vdrv", "3.3", "--vth", "1.0", "--fpwm-khz", "20"], 0)
    run_cmd("mosfet_calc.py FAIL (3.3V GPIO driving non-logic-level Vth=3.0V FET)", [sys.executable, str(SCRIPTS_DIR / "mosfet_calc.py"), "--vbus", "12", "--iload-a", "2.0", "--rdson-mohm", "40", "--vdrv", "3.3", "--vth", "3.0"], 1)
    run_cmd("mosfet_calc.py FAIL (thermal runaway Tj > 150C on 8A through 100mOhm SOT-23)", [sys.executable, str(SCRIPTS_DIR / "mosfet_calc.py"), "--vbus", "24", "--iload-a", "8.0", "--rdson-mohm", "100", "--vdrv", "5.0", "--rth-ja", "120"], 1)

    rev_ui_out = tmp / "design_review_checklist.html"
    run_cmd(
        "review_checklist_gen.py PASS (tailored pre-tapeout interactive design review app)",
        [sys.executable, str(SCRIPTS_DIR / "review_checklist_gen.py"), "--spec", str(ex_spec), "--out", str(rev_ui_out)],
        0,
    )
    rv_txt = rev_ui_out.read_text(encoding="utf-8")
    cfg = json.loads(re.search(r'<script id="design" type="application/json">(.*?)</script>', rv_txt).group(1))
    titles = [s["section"] for s in cfg["sections"]]
    assert all(any(item in title for title in titles) for item in ("USB-C", "Lithium Battery", "Wireless RF"))
    assert cfg["scope"] == "spec" and len(cfg["scopeSha256"]) == 64
    record = tmp / "review.json"
    decisions = {item["id"]: {"status": "OPEN", "note": ""} for g in cfg["sections"] for item in g["items"]}
    record.write_text(json.dumps({k: cfg[k] for k in ("format", "scopeSha256", "revision", "project")} |
                                 {"items": decisions, "reviewer": "Offline test"}), encoding="utf-8")
    validate = [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "review-ui",
                "--spec", str(ex_spec), "--record", str(record), "--json"]
    pending = run_cmd("Review record matches current checklist", validate, 0)
    assert len(json.loads(pending.stdout)["remaining"]) == len(decisions)
    run_cmd("Incomplete review does not meet --require-complete", validate + ["--require-complete"], 1)

    # 9ze. v4.7: pcb_3d_preview.py (zero-CDN interactive 3D PCB) & test_fixture_gen.py (PASS + pitch/edge FAIL)
    pcb3d_out = tmp / "pcb_3d_preview.html"
    ex_place = SKILL_DIR / "examples" / "esp32-s3-epaper" / "pcb_placement_plan.json"
    run_cmd(
        "pcb_3d_preview.py PASS (zero-CDN 3D extruded PCB viewer on esp32-s3-epaper)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_3d_preview.py"), "--placement", str(ex_place), "--spec", str(ex_spec), "--out", str(pcb3d_out)],
        0,
    )
    p3d_txt = pcb3d_out.read_text(encoding="utf-8")
    assert "<canvas" in p3d_txt and "Interactive 3D PCB Preview" in p3d_txt and "JLCPCB Green" in p3d_txt

    jig_scad = tmp / "pogo_jig.scad"
    jig_md = tmp / "POGO_JIG_SPEC.md"
    run_cmd(
        "test_fixture_gen.py PASS (auto-synthesized >=2.54mm pogo-pin grid + OpenSCAD cradle)",
        [
            sys.executable, str(SCRIPTS_DIR / "test_fixture_gen.py"),
            "--spec", str(ex_spec), "--placement", str(ex_place),
            "--out-scad", str(jig_scad), "--out-md", str(jig_md),
        ],
        0,
    )
    assert jig_scad.exists() and "module pogo_jig_base()" in jig_scad.read_text(encoding="utf-8")
    assert jig_md.exists() and "P75-E2" in jig_md.read_text(encoding="utf-8") and "**PASS**" in jig_md.read_text(encoding="utf-8")

    bad_probes = tmp / "bad_probes.json"
    bad_probes.write_text(json.dumps([
        {"id": "TP1", "net": "3V3", "x_mm": 10.0, "y_mm": 10.0},
        {"id": "TP2", "net": "GND", "x_mm": 11.2, "y_mm": 10.0},
    ]), encoding="utf-8")
    run_cmd(
        "test_fixture_gen.py FAIL (1.2mm pogo probe pitch collision < 2.54mm)",
        [
            sys.executable, str(SCRIPTS_DIR / "test_fixture_gen.py"),
            "--spec", str(ex_spec), "--probes", str(bad_probes), "--min-pitch-mm", "2.54",
        ],
        1,
    )

    edge_probes = tmp / "edge_probes.json"
    edge_probes.write_text(json.dumps([
        {"id": "TP1", "net": "3V3", "x_mm": 1.0, "y_mm": 10.0},
        {"id": "TP2", "net": "GND", "x_mm": 15.0, "y_mm": 10.0},
    ]), encoding="utf-8")
    run_cmd(
        "test_fixture_gen.py FAIL (probe violates 3.0mm board-edge keepout)",
        [
            sys.executable, str(SCRIPTS_DIR / "test_fixture_gen.py"),
            "--spec", str(ex_spec), "--probes", str(edge_probes), "--edge-keepout-mm", "3.0",
        ],
        1,
    )

    # 9zf. v4.8: test_fixture_gen.py bottom-part collision FAIL + esd_tvs_selector.py (tvs & rpp PASS/FAIL)
    bot_place = tmp / "bot_place.json"
    bot_place.write_text(json.dumps({
        "board": {"width_mm": 70.0, "height_mm": 50.0},
        "mounting_holes": [{"x_mm": 25.0, "y_mm": 25.0, "dia_mm": 3.2}],
        "placements": [{"designator": "U9", "layer": "Bottom", "x_mm": 15.0, "y_mm": 15.0, "w_mm": 6.0, "h_mm": 6.0}],
    }), encoding="utf-8")
    hit_probes = tmp / "hit_probes.json"
    hit_probes.write_text(json.dumps([
        {"id": "TP1", "net": "3V3", "x_mm": 15.5, "y_mm": 15.5},
        {"id": "TP2", "net": "GND", "x_mm": 35.0, "y_mm": 15.5},
    ]), encoding="utf-8")
    run_cmd(
        "test_fixture_gen.py FAIL (probe collides with bottom-side component U9 courtyard)",
        [sys.executable, str(SCRIPTS_DIR / "test_fixture_gen.py"), "--placement", str(bot_place), "--probes", str(hit_probes)],
        1,
    )
    run_cmd(
        "esd_tvs_selector.py tvs PASS (USB2 5V with low-Cj 2.5pF ESD clamp <= 6.5V)",
        [sys.executable, str(SCRIPTS_DIR / "esd_tvs_selector.py"), "tvs", "--interface", "usb2", "--vwork", "5.0", "--ic-abs-max", "6.5", "--vrwm", "5.25", "--vclamp", "5.8", "--cj-pf", "2.5"],
        0,
    )
    run_cmd(
        "esd_tvs_selector.py tvs FAIL (200pF TVS ruins USB2 HS eye + Vclamp > IC abs-max)",
        [sys.executable, str(SCRIPTS_DIR / "esd_tvs_selector.py"), "tvs", "--interface", "usb2", "--vwork", "5.0", "--ic-abs-max", "6.5", "--vrwm", "5.0", "--vclamp", "12.0", "--cj-pf", "200"],
        1,
    )
    run_cmd(
        "esd_tvs_selector.py rpp PASS (24V 2.5A P-MOSFET with 10V gate Zener clamp)",
        [sys.executable, str(SCRIPTS_DIR / "esd_tvs_selector.py"), "rpp", "--vin", "24.0", "--iload-a", "2.5", "--pmos-rdson-mohm", "35", "--with-gate-zener"],
        0,
    )
    run_cmd(
        "esd_tvs_selector.py rpp FAIL (24V P-MOSFET missing gate Zener exceeds |Vgs_max|=20V)",
        [sys.executable, str(SCRIPTS_DIR / "esd_tvs_selector.py"), "rpp", "--vin", "24.0", "--iload-a", "2.5", "--pmos-rdson-mohm", "35"],
        1,
    )

    # 9zg. v4.9: crystal_osc_audit.py (ST AN2867 GM/DL/PPM) & fuse_inrush_calc.py (PPTC derating + USB-IF 10uF)
    run_cmd(
        "crystal_osc_audit.py PASS (8MHz STM32 crystal GM>=5x, DL<=100uW, USB-FS PPM OK)",
        [sys.executable, str(SCRIPTS_DIR / "crystal_osc_audit.py"), "--freq-mhz", "8.0", "--esr-ohm", "60", "--c0-pf", "5", "--cl-pf", "12", "--gm-ma-v", "10", "--protocol", "usb-fs"],
        0,
    )
    run_cmd(
        "crystal_osc_audit.py FAIL (high-CL 25MHz crystal GM < 5x cold-start failure)",
        [sys.executable, str(SCRIPTS_DIR / "crystal_osc_audit.py"), "--freq-mhz", "25.0", "--esr-ohm", "120", "--c0-pf", "7", "--cl-pf", "20", "--gm-ma-v", "5"],
        1,
    )
    run_cmd(
        "crystal_osc_audit.py FAIL (total 70ppm exceeds 40ppm WiFi/BLE ceiling)",
        [sys.executable, str(SCRIPTS_DIR / "crystal_osc_audit.py"), "--freq-mhz", "40.0", "--esr-ohm", "40", "--c0-pf", "3", "--cl-pf", "10", "--gm-ma-v", "25", "--protocol", "wifi-ble", "--initial-ppm", "30", "--temp-ppm", "30", "--aging-ppm", "10"],
        1,
    )
    run_cmd(
        "fuse_inrush_calc.py PASS (USB 5V 0.55A load, 1.1A PPTC @ 55C, 10uF VBUS)",
        [sys.executable, str(SCRIPTS_DIR / "fuse_inrush_calc.py"), "--vin", "5.0", "--iload-max-a", "0.55", "--ihold-20c-a", "1.1", "--tamb-c", "55", "--bulk-uf", "10", "--usb-vbus"],
        0,
    )
    run_cmd(
        "fuse_inrush_calc.py FAIL (0.5A PPTC nuisance-trips at 60C on 0.45A load)",
        [sys.executable, str(SCRIPTS_DIR / "fuse_inrush_calc.py"), "--vin", "5.0", "--iload-max-a", "0.45", "--ihold-20c-a", "0.5", "--tamb-c", "60"],
        1,
    )
    run_cmd(
        "fuse_inrush_calc.py FAIL (47uF bare USB VBUS violates 10uF USB-IF inrush rule)",
        [sys.executable, str(SCRIPTS_DIR / "fuse_inrush_calc.py"), "--vin", "5.0", "--iload-max-a", "0.3", "--ihold-20c-a", "1.1", "--bulk-uf", "47", "--usb-vbus"],
        1,
    )

    # 9zh. v5.0: power_seq_audit.py (PASS + SVG + back-power/fast-reset FAIL) & motor_driver_calc.py (PASS + thermal/stall FAIL)
    seq_md_out = tmp / "POWER_SEQ_AUDIT.md"
    seq_svg_out = tmp / "power_seq_timing.svg"
    run_cmd(
        "power_seq_audit.py PASS (monotonic 5V->3V3 startup + NRST timing SVG on esp32-s3-epaper)",
        [sys.executable, str(SCRIPTS_DIR / "power_seq_audit.py"), "--spec", str(ex_spec), "--out-md", str(seq_md_out), "--out-svg", str(seq_svg_out)],
        0,
    )
    assert seq_svg_out.exists() and "Power-On Sequencing" in seq_svg_out.read_text(encoding="utf-8")
    run_cmd(
        "power_seq_audit.py FAIL (NRST releases at 2ms before 3V3 finishes ramping)",
        [sys.executable, str(SCRIPTS_DIR / "power_seq_audit.py"), "--spec", str(ex_spec), "--rst-hold-ms", "2.0"],
        1,
    )
    run_cmd(
        "motor_driver_calc.py PASS (12V 1.2A RMS / 2.0A stall H-bridge + 0.1Ohm shunt + 30V flyback)",
        [sys.executable, str(SCRIPTS_DIR / "motor_driver_calc.py"), "--vbus", "12", "--irms-a", "1.2", "--istall-a", "2.0", "--rdson-total-mohm", "360", "--ic-imax-a", "2.5", "--diode-vrrm-v", "30"],
        0,
    )
    run_cmd(
        "motor_driver_calc.py FAIL (stall current 4.0A exceeds 2.0A driver OCP & thermal limit)",
        [sys.executable, str(SCRIPTS_DIR / "motor_driver_calc.py"), "--vbus", "12", "--irms-a", "3.0", "--istall-a", "4.0", "--rdson-total-mohm", "400", "--ic-imax-a", "2.0"],
        1,
    )
    run_cmd(
        "motor_driver_calc.py FAIL (20V flyback diode < 1.5x 24V motor bus)",
        [sys.executable, str(SCRIPTS_DIR / "motor_driver_calc.py"), "--vbus", "24", "--irms-a", "1.0", "--istall-a", "1.5", "--ic-imax-a", "3.0", "--diode-vrrm-v", "20"],
        1,
    )

    # 9zi. v5.1: can_rs485_calc.py (CAN stub/cable + RS-485 UL/failsafe) & adc_sensor_calc.py (ADC S&H + NTC)
    run_cmd(
        "can_rs485_calc.py can PASS (1Mbps CAN, 25m trunk, 0.2m stub, 120R 0.25W)",
        [sys.executable, str(SCRIPTS_DIR / "can_rs485_calc.py"), "can", "--bitrate-kbps", "1000", "--cable-m", "25", "--stub-m", "0.2"],
        0,
    )
    run_cmd(
        "can_rs485_calc.py can FAIL (0.5m unterminated stub violates 2Mbps CAN-FD 0.15m limit)",
        [sys.executable, str(SCRIPTS_DIR / "can_rs485_calc.py"), "can", "--bitrate-kbps", "2000", "--cable-m", "15", "--stub-m", "0.5"],
        1,
    )
    run_cmd(
        "can_rs485_calc.py rs485 PASS (16x 1/4-UL nodes, 5V 560R failsafe bias >= 200mV)",
        [sys.executable, str(SCRIPTS_DIR / "can_rs485_calc.py"), "rs485", "--nodes", "16", "--ul-per-node", "0.25", "--vcc", "5.0", "--r-bias-ohm", "560"],
        0,
    )
    run_cmd(
        "can_rs485_calc.py rs485 FAIL (4.7k bias on 3.3V yields < 200mV idle differential noise)",
        [sys.executable, str(SCRIPTS_DIR / "can_rs485_calc.py"), "rs485", "--nodes", "8", "--vcc", "3.3", "--r-bias-ohm", "4700"],
        1,
    )
    run_cmd(
        "adc_sensor_calc.py acq PASS (12-bit ADC, 10k source, 800ns sample settles < 0.5 LSB)",
        [sys.executable, str(SCRIPTS_DIR / "adc_sensor_calc.py"), "acq", "--bits", "12", "--rsource-ohm", "10000", "--cadc-pf", "5", "--tsamp-ns", "800"],
        0,
    )
    run_cmd(
        "adc_sensor_calc.py acq FAIL (100k battery divider @ 300ns sample fails 0.5-LSB settling)",
        [sys.executable, str(SCRIPTS_DIR / "adc_sensor_calc.py"), "acq", "--bits", "12", "--rsource-ohm", "100000", "--cadc-pf", "5", "--tsamp-ns", "300"],
        1,
    )
    run_cmd(
        "adc_sensor_calc.py ntc PASS (10k B3950 NTC + 10k pull-up 0..85C sensitivity OK)",
        [sys.executable, str(SCRIPTS_DIR / "adc_sensor_calc.py"), "ntc", "--r25-ohm", "10000", "--beta", "3950", "--rpull-ohm", "10000", "--bits", "12"],
        0,
    )
    run_cmd(
        "adc_sensor_calc.py ntc FAIL (100 Ohm pull-up saturates 10k NTC at 0C < 2 cnt/C)",
        [sys.executable, str(SCRIPTS_DIR / "adc_sensor_calc.py"), "ntc", "--r25-ohm", "10000", "--beta", "3950", "--rpull-ohm", "100", "--bits", "10", "--tmin-c", "0", "--tmax-c", "85"],
        1,
    )

    # 9zj. v5.2: uart_spi_timing_calc.py (UART baud error + SPI isolator round-trip) & led_driver_calc.py (string + WS2812B)
    run_cmd(
        "uart_spi_timing_calc.py uart PASS (72MHz fractional BRG @ 921600 bps < 2% error)",
        [sys.executable, str(SCRIPTS_DIR / "uart_spi_timing_calc.py"), "uart", "--pclk-mhz", "72", "--baud", "921600", "--fractional"],
        0,
    )
    run_cmd(
        "uart_spi_timing_calc.py uart FAIL (16MHz integer 16x BRG @ 115200 bps = 3.55% garbled UART)",
        [sys.executable, str(SCRIPTS_DIR / "uart_spi_timing_calc.py"), "uart", "--pclk-mhz", "16", "--baud", "115200", "--oversample", "16"],
        1,
    )
    run_cmd(
        "uart_spi_timing_calc.py spi PASS (20MHz SPI, 60mm trace, 12ns tCO + 5ns tSU < 25ns half-cycle)",
        [sys.executable, str(SCRIPTS_DIR / "uart_spi_timing_calc.py"), "spi", "--sclk-mhz", "20", "--trace-mm", "60", "--tco-ns", "12", "--tsu-ns", "5"],
        0,
    )
    run_cmd(
        "uart_spi_timing_calc.py spi FAIL (20MHz SPI through 45ns digital isolator violates 25ns setup budget)",
        [sys.executable, str(SCRIPTS_DIR / "uart_spi_timing_calc.py"), "spi", "--sclk-mhz", "20", "--trace-mm", "60", "--tco-ns", "12", "--tsu-ns", "5", "--iso-rt-ns", "45"],
        1,
    )
    run_cmd(
        "led_driver_calc.py string PASS (5V single 2.1V LED @ 10mA -> E24 300 Ohm 0402)",
        [sys.executable, str(SCRIPTS_DIR / "led_driver_calc.py"), "string", "--vin", "5.0", "--vf", "2.1", "--count", "1", "--iled-ma", "10"],
        0,
    )
    run_cmd(
        "led_driver_calc.py string FAIL (3x 3.2V white LEDs on 5V rail -> negative headroom)",
        [sys.executable, str(SCRIPTS_DIR / "led_driver_calc.py"), "string", "--vin", "5.0", "--vf", "3.2", "--count", "3", "--iled-ma", "15"],
        1,
    )
    run_cmd(
        "led_driver_calc.py rgb PASS (24x WS2812B @ 5V with 74AHCT level shifter & 2A PSU)",
        [sys.executable, str(SCRIPTS_DIR / "led_driver_calc.py"), "rgb", "--count", "24", "--supply-v", "5.0", "--mcu-logic-v", "3.3", "--psu-max-a", "2.0", "--level-shifter"],
        0,
    )
    run_cmd(
        "led_driver_calc.py rgb FAIL (3.3V MCU directly driving 5V WS2812B DIN < 3.5V VIH_min)",
        [sys.executable, str(SCRIPTS_DIR / "led_driver_calc.py"), "rgb", "--count", "16", "--supply-v", "5.0", "--mcu-logic-v", "3.3"],
        1,
    )

    # 9zk. v5.3 Schematic Milestone: 3 new blocks (23 total) + sch_hierarchy_audit.py + sch_diff_pair_audit.py
    sch23_plan = tmp / "P_new3_blocks.json"
    run_cmd(
        "sch_subcircuit_gen.py compose PASS (new blocks: sd_card_slot, rtc_battery, sensor_i2c_env)",
        [sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "compose", "--blocks", "sd_card_slot", "rtc_battery", "sensor_i2c_env", "--out", str(sch23_plan)],
        0,
    )
    run_cmd(
        "sch_plan_lint.py PASS on new 23-block schematic additions",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(sch23_plan)],
        0,
    )
    hier_md = tmp / "SCH_HIERARCHY_MAP.md"
    hier_svg = tmp / "sch_hierarchy.svg"
    stm_plans = sorted((SKILL_DIR / "examples" / "stm32-can-motor-ctrl" / "sch_plans").glob("*_plan.json"))
    run_cmd(
        "sch_hierarchy_audit.py PASS (2-page stm32-can-motor-ctrl hierarchy + SVG)",
        [sys.executable, str(SCRIPTS_DIR / "sch_hierarchy_audit.py"), "--plans", *[str(p) for p in stm_plans], "--out-md", str(hier_md), "--out-svg", str(hier_svg)],
        0,
    )
    assert hier_svg.exists() and "Multi-Page Schematic Hierarchy" in hier_svg.read_text(encoding="utf-8")

    bad_hier = tmp / "bad_hier_plan.json"
    bad_hier.write_text(json.dumps({
        "sheetName": "P1_Bad",
        "components": [{"designator": "U1", "pins": {"1": "PORT_ORPHAN_SIG", "2": "I2C1_SDA"}}],
    }), encoding="utf-8")
    run_cmd(
        "sch_hierarchy_audit.py FAIL (orphan PORT_* + split I2C1_SDA without I2C1_SCL)",
        [sys.executable, str(SCRIPTS_DIR / "sch_hierarchy_audit.py"), "--plans", str(bad_hier)],
        1,
    )

    diff_md = tmp / "SCH_DIFF_PAIR_AUDIT.md"
    run_cmd(
        "sch_diff_pair_audit.py PASS (esp32-s3-epaper symmetric USB/diff pairs)",
        [sys.executable, str(SCRIPTS_DIR / "sch_diff_pair_audit.py"), "--plans", *[str(p) for p in ex_sch_plans], "--out-md", str(diff_md)],
        0,
    )
    bad_diff = tmp / "bad_diff_plan.json"
    bad_diff.write_text(json.dumps({
        "sheetName": "P1_BadDiff",
        "components": [
            {"designator": "U1", "pins": {"1": "USB_DP", "2": "USB_DM"}},
            {"designator": "R1", "value": "22R", "pins": {"1": "USB_DP", "2": "USB_DP_CONN"}},
            {"designator": "J1", "pins": {"1": "USB_DP_CONN", "2": "USB_DM"}},
        ],
    }), encoding="utf-8")
    run_cmd(
        "sch_diff_pair_audit.py FAIL (incomplete/asymmetric USB_DP missing matching resistor on USB_DM)",
        [sys.executable, str(SCRIPTS_DIR / "sch_diff_pair_audit.py"), "--plans", str(bad_diff)],
        1,
    )

    # 9zl. v5.4 Schematic Polish: 26 blocks (eth_rmii_phy, isolated_opto_in, current_sense_ina) + sch_power_integrity.py
    sch26_plan = tmp / "P_new3_v54.json"
    run_cmd(
        "sch_subcircuit_gen.py compose PASS (new blocks: eth_rmii_phy, isolated_opto_in, current_sense_ina)",
        [sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "compose", "--blocks", "eth_rmii_phy", "isolated_opto_in", "current_sense_ina", "--out", str(sch26_plan)],
        0,
    )
    run_cmd(
        "sch_plan_lint.py PASS on new 26-block schematic additions",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(sch26_plan)],
        0,
    )
    pwr_md = tmp / "SCH_POWER_INTEGRITY.md"
    run_cmd(
        "sch_power_integrity.py PASS (esp32-s3-epaper IC decoupling & 3.3V pull-ups OK)",
        [sys.executable, str(SCRIPTS_DIR / "sch_power_integrity.py"), "--plans", *[str(p) for p in ex_sch_plans], "--spec", str(ex_spec), "--out-md", str(pwr_md)],
        0,
    )
    assert pwr_md.exists() and "**PASS**" in pwr_md.read_text(encoding="utf-8")

    bad_pwr = tmp / "bad_pwr_plan.json"
    bad_pwr.write_text(json.dumps({
        "sheetName": "P1_BadPwr",
        "components": [
            {"designator": "U1", "pins": {"1": "3V3", "2": "GND"}},
            {"designator": "R1", "pins": {"1": "5V", "2": "I2C1_SDA"}},
            {"designator": "C1", "pins": {"1": "5V", "2": "5V"}},
        ],
    }), encoding="utf-8")
    run_cmd(
        "sch_power_integrity.py FAIL (missing 3V3 cap on U1 + 5V pull-up on 3.3V I2C + shorted C1)",
        [sys.executable, str(SCRIPTS_DIR / "sch_power_integrity.py"), "--plans", str(bad_pwr), "--spec", str(ex_spec)],
        1,
    )

    # 9zm. v5.5 Schematic Polish: 29 blocks (lora_rf_module, relay_driver, rotary_encoder) + sch_notes_gen.py (--inject)
    sch29_plan = tmp / "P_new3_v55.json"
    run_cmd(
        "sch_subcircuit_gen.py compose PASS (new blocks: lora_rf_module, relay_driver, rotary_encoder)",
        [sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "compose", "--blocks", "lora_rf_module", "relay_driver", "rotary_encoder", "--out", str(sch29_plan)],
        0,
    )
    notes_md = tmp / "SCH_DESIGN_NOTES.md"
    run_cmd(
        "sch_notes_gen.py PASS (--inject titleBlock + SI/power engineering notes into plan)",
        [sys.executable, str(SCRIPTS_DIR / "sch_notes_gen.py"), "--spec", str(ex_spec), "--plans", str(sch29_plan), "--rev", "V1.2", "--inject", "--out-md", str(notes_md)],
        0,
    )
    injected_obj = json.loads(sch29_plan.read_text(encoding="utf-8"))
    assert injected_obj.get("titleBlock", {}).get("revision") == "V1.2" and len(injected_obj.get("notes", [])) >= 4
    assert notes_md.exists() and "PCB STACKUP" in notes_md.read_text(encoding="utf-8")
    run_cmd(
        "sch_plan_lint.py PASS on 29-block plan after sch_notes_gen.py --inject",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(sch29_plan)],
        0,
    )

    # 9zn. v5.6 Schematic Milestone: 30th block (usb_pd_sink) + sch_pin_compat_audit.py (PASS + USB-C CC/I2C FAIL)
    sch30_plan = tmp / "P_usb_pd_v56.json"
    run_cmd(
        "sch_subcircuit_gen.py compose PASS (30th block: usb_pd_sink CH224K)",
        [sys.executable, str(SCRIPTS_DIR / "sch_subcircuit_gen.py"), "compose", "--blocks", "usb_pd_sink", "--out", str(sch30_plan)],
        0,
    )
    run_cmd(
        "sch_plan_lint.py PASS on 30th schematic block (usb_pd_sink)",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(sch30_plan)],
        0,
    )
    compat_md = tmp / "SCH_COMPAT_AUDIT.md"
    run_cmd(
        "sch_pin_compat_audit.py PASS (esp32-s3-epaper dual USB-C CC & I2C pull-ups OK)",
        [sys.executable, str(SCRIPTS_DIR / "sch_pin_compat_audit.py"), "--plans", *[str(p) for p in ex_sch_plans], "--out-md", str(compat_md)],
        0,
    )
    assert compat_md.exists() and "**PASS**" in compat_md.read_text(encoding="utf-8")

    bad_cc_plan = tmp / "bad_cc_plan.json"
    bad_cc_plan.write_text(json.dumps({
        "sheetName": "P1_BadCC",
        "components": [
            {"designator": "J1", "pins": {"1": "USB_CC1", "2": "USB_CC2"}},
            {"designator": "R1", "pins": {"1": "USB_CC1", "2": "USB_CC2"}},
        ],
    }), encoding="utf-8")
    run_cmd(
        "sch_pin_compat_audit.py FAIL (USB-C CC1 & CC2 shorted to one shared resistor R1)",
        [sys.executable, str(SCRIPTS_DIR / "sch_pin_compat_audit.py"), "--plans", str(bad_cc_plan)],
        1,
    )

    bad_i2c_plan = tmp / "bad_i2c_plan.json"
    bad_i2c_plan.write_text(json.dumps({
        "sheetName": "P1_NoI2CPullup",
        "components": [
            {"designator": "U1", "pins": {"1": "I2C1_SDA", "2": "I2C1_SCL"}},
            {"designator": "J2", "pins": {"1": "I2C1_SDA", "2": "I2C1_SCL"}},
        ],
    }), encoding="utf-8")
    run_cmd(
        "sch_pin_compat_audit.py FAIL (missing I2C pull-ups + I2C header J2 missing GND pin)",
        [sys.executable, str(SCRIPTS_DIR / "sch_pin_compat_audit.py"), "--plans", str(bad_i2c_plan)],
        1,
    )

    # 9zo. v5.7 Self-Check Upgrade: bom_cross_audit.py (4-way PASS + qty/LCSC FAIL) & run_gate Gate #14
    ex_bom = SKILL_DIR / "examples" / "esp32-s3-epaper" / "pre_eda_bom.csv"
    cross_md = tmp / "CROSS_ARTIFACT_AUDIT.md"
    run_cmd(
        "bom_cross_audit.py PASS (esp32-s3-epaper schematic plans <-> pre_eda_bom.csv 100% synced)",
        [sys.executable, str(SCRIPTS_DIR / "bom_cross_audit.py"), "--plans", *[str(p) for p in ex_sch_plans], "--bom", str(ex_bom), "--out-md", str(cross_md)],
        0,
    )
    assert cross_md.exists() and "**PASS**" in cross_md.read_text(encoding="utf-8")

    bad_qty_bom = tmp / "bad_qty_bom.csv"
    bad_qty_bom.write_text('Designator,Quantity,LCSC Part #\n"R1,R2",3,C25744\n', encoding="utf-8")
    bad_pnp_sync = tmp / "bad_pnp_sync.csv"
    bad_pnp_sync.write_text("Designator,Mid X,Mid Y,Layer,Rotation\nR1,10,10,Top,0\nR2,15,10,Top,0\n", encoding="utf-8")
    run_cmd(
        "bom_cross_audit.py FAIL (BOM Quantity=3 mismatches 2 designators R1,R2)",
        [sys.executable, str(SCRIPTS_DIR / "bom_cross_audit.py"), "--bom", str(bad_qty_bom), "--pnp", str(bad_pnp_sync)],
        1,
    )

    bad_lcsc_plan = tmp / "bad_lcsc_plan.json"
    bad_lcsc_plan.write_text(json.dumps({"components": [{"designator": "R1", "lcsc": "C25744"}]}), encoding="utf-8")
    bad_lcsc_bom = tmp / "bad_lcsc_bom.csv"
    bad_lcsc_bom.write_text("Designator,Quantity,LCSC Part #\nR1,1,C21190\n", encoding="utf-8")
    run_cmd(
        "bom_cross_audit.py FAIL (schematic LCSC C25744 conflicts with stale BOM C21190)",
        [sys.executable, str(SCRIPTS_DIR / "bom_cross_audit.py"), "--plans", str(bad_lcsc_plan), "--bom", str(bad_lcsc_bom)],
        1,
    )

    p_g14 = run_cmd(
        "run_gate.py Gate #14 power_seq_audit PASS on esp32-s3-epaper spec",
        [sys.executable, str(SCRIPTS_DIR / "run_gate.py"), "--mode", "fab", "--spec", str(ex_spec), "--json"],
        0,
    )
    assert "power_seq_audit" in json.loads(p_g14.stdout).get("gates", {})

    # 9zp. v5.8 Schematic Polish: sch_pin_fanout_audit.py (PASS + single-pin dangling FAIL + floating NRST FAIL)
    fan_ok_plan = tmp / "fan_ok_plan.json"
    fan_ok_plan.write_text(json.dumps({
        "sheetName": "P1_FanOK",
        "components": [
            {"designator": "U1", "pins": {"1": "NRST", "2": "I2C1_SDA", "3": "3V3", "4": "GND"}},
            {"designator": "R1", "pins": {"1": "3V3", "2": "NRST"}},
            {"designator": "J1", "pins": {"1": "I2C1_SDA", "2": "GND"}},
        ],
    }), encoding="utf-8")
    fan_md = tmp / "SCH_FANOUT_AUDIT.md"
    run_cmd(
        "sch_pin_fanout_audit.py PASS (all signal nets >=2 pins & NRST has pull-up R1)",
        [sys.executable, str(SCRIPTS_DIR / "sch_pin_fanout_audit.py"), "--plans", str(fan_ok_plan), "--out-md", str(fan_md)],
        0,
    )
    assert fan_md.exists() and "**PASS**" in fan_md.read_text(encoding="utf-8")

    fan_bad_plan = tmp / "fan_bad_plan.json"
    fan_bad_plan.write_text(json.dumps({
        "sheetName": "P1_FanBad",
        "components": [
            {"designator": "U1", "pins": {"1": "NRST", "2": "TYPO_DANGLING_SIG"}},
            {"designator": "SW1", "pins": {"1": "NRST", "2": "GND"}},
        ],
    }), encoding="utf-8")
    run_cmd(
        "sch_pin_fanout_audit.py FAIL (single-pin dangling TYPO_DANGLING_SIG + floating NRST without pull resistor)",
        [sys.executable, str(SCRIPTS_DIR / "sch_pin_fanout_audit.py"), "--plans", str(fan_bad_plan)],
        1,
    )

    # 9zq. v5.9 Schematic Naming & Orientation: sch_net_naming_audit.py (PASS + case-collision & power-alias FAIL)
    nam_md = tmp / "SCH_NAMING_AUDIT.md"
    run_cmd(
        "sch_net_naming_audit.py PASS (esp32-s3-epaper clean ASCII, case-consistent & canonical power nets)",
        [sys.executable, str(SCRIPTS_DIR / "sch_net_naming_audit.py"), "--plans", *[str(p) for p in ex_sch_plans], "--out-md", str(nam_md)],
        0,
    )
    assert nam_md.exists() and "**PASS**" in nam_md.read_text(encoding="utf-8")

    bad_nam_plan = tmp / "bad_nam_plan.json"
    bad_nam_plan.write_text(json.dumps({
        "sheetName": "P1_BadNaming",
        "components": [
            {"designator": "U1", "pins": {"1": "I2C1_SDA", "2": "3V3"}},
            {"designator": "U2", "pins": {"1": "i2c1_sda", "2": "VCC_3V3", "3": "BAD NET SPACE"}},
        ],
    }), encoding="utf-8")
    run_cmd(
        "sch_net_naming_audit.py FAIL (case collision I2C1_SDA/i2c1_sda + 3V3/VCC_3V3 alias + whitespace)",
        [sys.executable, str(SCRIPTS_DIR / "sch_net_naming_audit.py"), "--plans", str(bad_nam_plan)],
        1,
    )

    # 9zr. v6.0 Schematic Milestone: sch_interactive_viewer.py (zero-CDN interactive multi-page schematic viewer)
    schv_out = tmp / "sch_viewer.html"
    run_cmd(
        "sch_interactive_viewer.py PASS (2-page stm32-can-motor-ctrl interactive schematic viewer)",
        [sys.executable, str(SCRIPTS_DIR / "sch_interactive_viewer.py"), "--plans", *[str(p) for p in stm_plans], "--out", str(schv_out)],
        0,
    )
    sv_txt = schv_out.read_text(encoding="utf-8")
    assert "Interactive Schematic Viewer" in sv_txt and "<canvas" in sv_txt and "showInspector" in sv_txt

    # 9zs. v6.1 Self-Check Upgrade: fab_package_audit.py (PASS + missing 4L/zero-byte FAIL) & self_test_report.py (JUnit + MD)
    fab_pkg_ok = tmp / "fab_pkg_ok"
    fab_pkg_ok.mkdir()
    shutil.copy(g_ok, fab_pkg_ok / "V1_Gerber.zip")
    (fab_pkg_ok / "V1_BOM.csv").write_text("Designator,Quantity,LCSC Part #\nR1,1,C25744\n", encoding="utf-8")
    (fab_pkg_ok / "V1_CPL.csv").write_text("Designator,Mid X,Mid Y,Layer,Rotation\nR1,10,10,Top,0\n", encoding="utf-8")
    fab_aud_md = tmp / "FAB_PACKAGE_AUDIT.md"
    run_cmd(
        "fab_package_audit.py PASS (complete 4L Gerber ZIP + BOM + CPL ready for factory upload)",
        [sys.executable, str(SCRIPTS_DIR / "fab_package_audit.py"), "--dir", str(fab_pkg_ok), "--layers", "4", "--out-md", str(fab_aud_md)],
        0,
    )
    assert fab_aud_md.exists() and "PASS — FOLDER CHECKS ONLY" in fab_aud_md.read_text(encoding="utf-8")

    fab_pkg_bad = tmp / "fab_pkg_bad"
    fab_pkg_bad.mkdir()
    (fab_pkg_bad / "V1_BOM.csv").write_text("", encoding="utf-8")  # zero-byte + missing Gerber & CPL
    run_cmd(
        "fab_package_audit.py FAIL (zero-byte BOM + missing 4L Gerber ZIP + missing CPL)",
        [sys.executable, str(SCRIPTS_DIR / "fab_package_audit.py"), "--dir", str(fab_pkg_bad), "--layers", "4"],
        1,
    )

    sample_log = tmp / "sample_st.log"
    sample_log.write_text("[PASS] sch_plan_lint.py PASS\n[PASS] gerber_dfm_audit.py PASS\n[PASS] mosfet_calc.py PASS\n", encoding="utf-8")
    junit_out = tmp / "self_test_junit.xml"
    qa_md_out = tmp / "SELF_TEST_REPORT.md"
    run_cmd(
        "self_test_report.py PASS (emits JUnit XML & categorized Markdown QA report from log)",
        [sys.executable, str(SCRIPTS_DIR / "self_test_report.py"), "--from-log", str(sample_log), "--out-junit", str(junit_out), "--out-md", str(qa_md_out)],
        0,
    )
    assert junit_out.exists() and "<testsuite" in junit_out.read_text(encoding="utf-8")
    assert qa_md_out.exists() and "Schematic & Netlist" in qa_md_out.read_text(encoding="utf-8")

    fail_log = tmp / "fail_st.log"
    fail_log.write_text("[PASS] sch_plan_lint.py PASS\n[FAIL] broken_gate.py FAIL\n", encoding="utf-8")
    run_cmd(
        "self_test_report.py FAIL (returns exit 1 when log contains [FAIL] assertion)",
        [sys.executable, str(SCRIPTS_DIR / "self_test_report.py"), "--from-log", str(fail_log)],
        1,
    )

    # 9zt. v6.2: pcb_creepage_calc.py (HV clearance/creepage PASS/FAIL) & battery_bms_calc.py (multi-cell BMS PASS/FAIL)
    run_cmd(
        "pcb_creepage_calc.py PASS (230Vrms reinforced insulation with 6.0mm clear / 6.5mm creep)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_creepage_calc.py"), "--vrms", "230", "--insulation", "reinforced", "--actual-clear-mm", "6.0", "--actual-creep-mm", "6.5"],
        0,
    )
    run_cmd(
        "pcb_creepage_calc.py FAIL (230Vrms reinforced insulation with only 2.0mm spacing)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_creepage_calc.py"), "--vrms", "230", "--insulation", "reinforced", "--actual-clear-mm", "2.0", "--actual-creep-mm", "2.0"],
        1,
    )
    run_cmd(
        "battery_bms_calc.py PASS (3S2P 2500mAh Li-Ion, 8A peak, 56 Ohm 0.5W bleed resistor)",
        [sys.executable, str(SCRIPTS_DIR / "battery_bms_calc.py"), "--chem", "li-ion", "--series", "3", "--parallel", "2", "--cell-mah", "2500", "--iload-peak-a", "8", "--r-bal-ohm", "56", "--r-bal-watt", "0.5"],
        0,
    )
    run_cmd(
        "battery_bms_calc.py FAIL (0.1W 0603 bleed resistor burns on 20 Ohm 4.2V balancing)",
        [sys.executable, str(SCRIPTS_DIR / "battery_bms_calc.py"), "--chem", "li-ion", "--series", "3", "--iload-peak-a", "2", "--r-bal-ohm", "20", "--r-bal-watt", "0.1"],
        1,
    )
    run_cmd(
        "battery_bms_calc.py FAIL (sub-zero -5C charging triggers lithium-plating block)",
        [sys.executable, str(SCRIPTS_DIR / "battery_bms_calc.py"), "--chem", "lifepo4", "--series", "4", "--iload-peak-a", "3", "--r-bal-ohm", "56", "--charge-temp-min-c", "-5"],
        1,
    )

    # 9zu. v6.3: audio_dac_amp_calc.py & stepper_driver_calc.py (PASS/FAIL)
    run_cmd(
        "audio_dac_amp_calc.py PASS (5V Class-D BTL into 4R 3.5W speaker, 1.5A rail)",
        [sys.executable, str(SCRIPTS_DIR / "audio_dac_amp_calc.py"), "--vdd", "5.0", "--r-spk", "4.0", "--topology", "btl", "--amp-class", "D", "--spk-max-w", "3.5", "--rail-max-a", "1.5"],
        0,
    )
    run_cmd(
        "audio_dac_amp_calc.py FAIL (12V BTL into 4R overloads 3W speaker & 1A rail)",
        [sys.executable, str(SCRIPTS_DIR / "audio_dac_amp_calc.py"), "--vdd", "12.0", "--r-spk", "4.0", "--spk-max-w", "3.0", "--rail-max-a", "1.0"],
        1,
    )
    run_cmd(
        "stepper_driver_calc.py PASS (TMC2209 24V 1.2A_rms 35V bulk cap)",
        [sys.executable, str(SCRIPTS_DIR / "stepper_driver_calc.py"), "--driver", "tmc2209", "--vm", "24", "--irms-a", "1.2", "--rpm", "300", "--bulk-cap-v", "36"],
        0,
    )
    run_cmd(
        "stepper_driver_calc.py FAIL (TMC2209 36V VM exceeds 29V max & 25V cap blows)",
        [sys.executable, str(SCRIPTS_DIR / "stepper_driver_calc.py"), "--driver", "tmc2209", "--vm", "36", "--irms-a", "1.2", "--bulk-cap-v", "25"],
        1,
    )

    # 9zv. v6.4: touch_cap_calc.py & display_if_calc.py (PASS/FAIL)
    run_cmd(
        "touch_cap_calc.py PASS (10mm pad under 2mm acrylic, 12pF base -> reliable delta)",
        [sys.executable, str(SCRIPTS_DIR / "touch_cap_calc.py"), "--pad-dia-mm", "10", "--overlay-mat", "acrylic", "--overlay-mm", "2.0", "--c-base-pf", "12"],
        0,
    )
    run_cmd(
        "touch_cap_calc.py FAIL (5mm pad under 8mm ABS plastic -> C_touch < 0.35pF dead touch)",
        [sys.executable, str(SCRIPTS_DIR / "touch_cap_calc.py"), "--pad-dia-mm", "5", "--overlay-mat", "abs", "--overlay-mm", "8.0", "--c-base-pf", "20"],
        1,
    )
    run_cmd(
        "display_if_calc.py PASS (320x240x16 @ 20fps over 40MHz SPI + boost backlight)",
        [sys.executable, str(SCRIPTS_DIR / "display_if_calc.py"), "--width", "320", "--height", "240", "--bpp", "16", "--fps", "20", "--interface", "spi", "--bus-mhz", "40", "--bl-series", "4", "--vsys", "3.3", "--has-bl-boost"],
        0,
    )
    run_cmd(
        "display_if_calc.py FAIL (320x240x16 @ 60fps overflows 10MHz SPI & 4x series BL needs boost)",
        [sys.executable, str(SCRIPTS_DIR / "display_if_calc.py"), "--width", "320", "--height", "240", "--bpp", "16", "--fps", "60", "--interface", "spi", "--bus-mhz", "10", "--bl-series", "4", "--vsys", "3.3"],
        1,
    )

    # 9zw. v6.5: pcb_via_current_calc.py & regulator_eff_calc.py (PASS/FAIL)
    run_cmd(
        "pcb_via_current_calc.py PASS (4x 0.3mm vias carrying 3.0A @ 20C rise)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_via_current_calc.py"), "--drill-mm", "0.3", "--current-a", "3.0", "--dt-c", "20", "--actual-vias", "4"],
        0,
    )
    run_cmd(
        "pcb_via_current_calc.py FAIL (single 0.2mm via overloaded by 5.0A power rail)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_via_current_calc.py"), "--drill-mm", "0.2", "--current-a", "5.0", "--actual-vias", "1"],
        1,
    )
    run_cmd(
        "regulator_eff_calc.py PASS (5V->3.3V @ 0.25A SOT-223 LDO is thermally safe)",
        [sys.executable, str(SCRIPTS_DIR / "regulator_eff_calc.py"), "--vin", "5.0", "--vout", "3.3", "--iout-a", "0.25", "--rth-ja-ldo", "90", "--force-ldo"],
        0,
    )
    run_cmd(
        "regulator_eff_calc.py FAIL (12V->3.3V @ 0.5A --force-ldo overheats Tj > 115C -> Buck required)",
        [sys.executable, str(SCRIPTS_DIR / "regulator_eff_calc.py"), "--vin", "12.0", "--vout", "3.3", "--iout-a", "0.5", "--rth-ja-ldo", "90", "--force-ldo"],
        1,
    )

    # 9zx. v6.6: pcb_trace_impedance_audit.py & heatsink_fan_calc.py (PASS/FAIL)
    run_cmd(
        "pcb_trace_impedance_audit.py PASS (JLC3313 0.16mm W / 0.15mm S -> ~90R USB 2.0 HS, 1.5mm skew OK)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_trace_impedance_audit.py"), "--width-mm", "0.16", "--gap-mm", "0.15", "--dielectric-mm", "0.10", "--er", "4.05", "--target-ohm", "90", "--bitrate-mbps", "480", "--skew-mm", "1.5"],
        0,
    )
    run_cmd(
        "pcb_trace_impedance_audit.py FAIL (0.6mm wide trace drops Z_diff far below 90R & 25mm skew blows UI)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_trace_impedance_audit.py"), "--width-mm", "0.60", "--gap-mm", "0.15", "--dielectric-mm", "0.10", "--target-ohm", "90", "--bitrate-mbps", "480", "--skew-mm", "25"],
        1,
    )
    run_cmd(
        "heatsink_fan_calc.py copper PASS (1.2W SMD IC on 14 cm^2 1oz copper stays below 115C)",
        [sys.executable, str(SCRIPTS_DIR / "heatsink_fan_calc.py"), "copper", "--power-w", "1.2", "--tamb-c", "35", "--tj-max-c", "115", "--copper-oz", "1", "--actual-cm2", "14"],
        0,
    )
    run_cmd(
        "heatsink_fan_calc.py copper FAIL (4.0W SMD IC exceeds bare PCB natural-convection asymptote)",
        [sys.executable, str(SCRIPTS_DIR / "heatsink_fan_calc.py"), "copper", "--power-w", "4.0", "--tamb-c", "40", "--tj-max-c", "115", "--actual-cm2", "6"],
        1,
    )
    run_cmd(
        "heatsink_fan_calc.py airflow PASS (45W chassis @ 15C rise cooled by 10 CFM fan)",
        [sys.executable, str(SCRIPTS_DIR / "heatsink_fan_calc.py"), "airflow", "--power-w", "45", "--dt-air-c", "15", "--fan-cfm", "10"],
        0,
    )
    run_cmd(
        "heatsink_fan_calc.py airflow FAIL (45W chassis @ 10C rise under-cooled by 4 CFM fan)",
        [sys.executable, str(SCRIPTS_DIR / "heatsink_fan_calc.py"), "airflow", "--power-w", "45", "--dt-air-c", "10", "--fan-cfm", "4"],
        1,
    )

    # 9zy. v6.7: power_budget_table.py & emi_filter_calc.py (PASS/FAIL)
    ptbl_md = tmp / "POWER_BUDGET_MATRIX.md"
    run_cmd(
        "power_budget_table.py PASS (esp32-s3-epaper multi-mode power matrix + 1200mAh runtime)",
        [sys.executable, str(SCRIPTS_DIR / "power_budget_table.py"), "--spec", str(ex_spec), "--battery-mah", "1200", "--out-md", str(ptbl_md)],
        0,
    )
    assert ptbl_md.exists() and "Operating-Mode Power Budget Matrix" in ptbl_md.read_text(encoding="utf-8")

    run_cmd(
        "emi_filter_calc.py pi PASS (4.7uH + 10uF/10uF Pi-filter @ 500kHz with 0.5R damping)",
        [sys.executable, str(SCRIPTS_DIR / "emi_filter_calc.py"), "pi", "--l-uh", "4.7", "--c1-uf", "10", "--c2-uf", "10", "--esr-ohm", "0.5", "--fsw-khz", "500"],
        0,
    )
    run_cmd(
        "emi_filter_calc.py pi FAIL (undamped 0.02R MLCC Pi-filter rings with Q > 5.0)",
        [sys.executable, str(SCRIPTS_DIR / "emi_filter_calc.py"), "pi", "--l-uh", "10", "--c1-uf", "10", "--c2-uf", "10", "--esr-ohm", "0.02", "--fsw-khz", "500"],
        1,
    )
    run_cmd(
        "emi_filter_calc.py cm PASS (1000R@100MHz CM choke rated 1.0A on 0.5A line)",
        [sys.executable, str(SCRIPTS_DIR / "emi_filter_calc.py"), "cm", "--zcm-ohm", "1000", "--iload-a", "0.5", "--irated-a", "1.0"],
        0,
    )
    run_cmd(
        "emi_filter_calc.py cm FAIL (0.5A CM choke saturates on 0.8A line current)",
        [sys.executable, str(SCRIPTS_DIR / "emi_filter_calc.py"), "cm", "--zcm-ohm", "1000", "--iload-a", "0.8", "--irated-a", "0.5"],
        1,
    )

    # 9zz. v6.8: solar_mppt_calc.py & pcb_copper_weight_calc.py (PASS/FAIL)
    run_cmd(
        "solar_mppt_calc.py PASS (120mW IoT node, 2.5W panel, 5000mAh 5-day autonomy)",
        [sys.executable, str(SCRIPTS_DIR / "solar_mppt_calc.py"), "--load-mw", "120", "--sun-hours", "3.0", "--autonomy-days", "5", "--panel-w", "2.5", "--battery-mah", "5000"],
        0,
    )
    run_cmd(
        "solar_mppt_calc.py FAIL (0.5W panel & 1000mAh battery fail 5-day autonomy + cold Voc blows charger)",
        [sys.executable, str(SCRIPTS_DIR / "solar_mppt_calc.py"), "--load-mw", "120", "--sun-hours", "3.0", "--autonomy-days", "5", "--panel-w", "0.5", "--battery-mah", "1000", "--panel-voc", "22", "--charger-vmax", "24"],
        1,
    )
    run_cmd(
        "pcb_copper_weight_calc.py PASS (2oz 1.5mm x 80mm trace @ 4A/5V stays < 2% IR-drop)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_copper_weight_calc.py"), "--vrail", "5.0", "--current-a", "4.0", "--length-mm", "80", "--width-mm", "1.5", "--copper-oz", "2"],
        0,
    )
    run_cmd(
        "pcb_copper_weight_calc.py FAIL (1oz 0.5mm x 100mm trace @ 4A/5V drops > 2% rail)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_copper_weight_calc.py"), "--vrail", "5.0", "--current-a", "4.0", "--length-mm", "100", "--width-mm", "0.5", "--copper-oz", "1"],
        1,
    )

    # 9zza. v6.9: rf_matching_calc.py & dac_pwm_filter_calc.py (PASS/FAIL)
    run_cmd(
        "rf_matching_calc.py PASS (915MHz LoRa 50R->25R L-network Q=1.0 + lambda/4)",
        [sys.executable, str(SCRIPTS_DIR / "rf_matching_calc.py"), "--freq-mhz", "915", "--z-src", "50", "--r-load", "25"],
        0,
    )
    run_cmd(
        "rf_matching_calc.py FAIL (extreme 50R->0.2R mismatch Q > 10 requires multi-stage match)",
        [sys.executable, str(SCRIPTS_DIR / "rf_matching_calc.py"), "--freq-mhz", "915", "--z-src", "50", "--r-load", "0.2"],
        1,
    )
    run_cmd(
        "dac_pwm_filter_calc.py PASS (50kHz 2nd-order 10k/0.47uF RC achieves < 1 LSB @ 10-bit)",
        [sys.executable, str(SCRIPTS_DIR / "dac_pwm_filter_calc.py"), "--fpwm-khz", "50", "--vdd", "3.3", "--bits", "10", "--r-ohm", "10000", "--c-uf", "0.47", "--order", "2"],
        0,
    )
    run_cmd(
        "dac_pwm_filter_calc.py FAIL (1kHz 1st-order 1k/0.1uF RC has massive ripple > 1 LSB @ 10-bit)",
        [sys.executable, str(SCRIPTS_DIR / "dac_pwm_filter_calc.py"), "--fpwm-khz", "1", "--vdd", "3.3", "--bits", "10", "--r-ohm", "1000", "--c-uf", "0.1", "--order", "1"],
        1,
    )

    # 9zzb. v7.0 Milestone: pcb_stackup_planner.py (SVG + MD) & connector_derating_calc.py (PASS/FAIL)
    stk_md = tmp / "PCB_STACKUP_SPEC.md"
    stk_svg = tmp / "pcb_stackup.svg"
    run_cmd(
        "pcb_stackup_planner.py PASS (4L JLC04161H-7628 stackup + vector cross-section SVG)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_stackup_planner.py"), "--spec", str(ex_spec), "--out-md", str(stk_md), "--out-svg", str(stk_svg)],
        0,
    )
    assert stk_svg.exists() and "PCB Stackup Cross-Section" in stk_svg.read_text(encoding="utf-8")
    run_cmd(
        "connector_derating_calc.py PASS (JST-PH 4-pin 1.5A within 0.85x derated 1.7A limit)",
        [sys.executable, str(SCRIPTS_DIR / "connector_derating_calc.py"), "--family", "jst-ph", "--total-pins", "4", "--power-pins", "1", "--current-a", "1.5"],
        0,
    )
    run_cmd(
        "connector_derating_calc.py FAIL (JST-SH 6-pin overloaded by 1.5A > 0.75A derated limit)",
        [sys.executable, str(SCRIPTS_DIR / "connector_derating_calc.py"), "--family", "jst-sh", "--total-pins", "6", "--power-pins", "1", "--current-a", "1.5"],
        1,
    )

    # 9zzc. v7.1: pcb_stiffness_calc.py & crystal_rtc_drift_calc.py (PASS/FAIL)
    run_cmd(
        "pcb_stiffness_calc.py PASS (40mm span, 40mm wide, 1.6mm FR-4 @ 10N < 500 uE MLCC limit)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_stiffness_calc.py"), "--span-mm", "40", "--width-mm", "40", "--thick-mm", "1.6", "--force-n", "10"],
        0,
    )
    run_cmd(
        "pcb_stiffness_calc.py FAIL (120mm thin 0.8mm PCB @ 20N exceeds 500 uE MLCC flex-crack limit)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_stiffness_calc.py"), "--span-mm", "120", "--width-mm", "30", "--thick-mm", "0.8", "--force-n", "20"],
        1,
    )
    run_cmd(
        "crystal_rtc_drift_calc.py PASS (32.768kHz @ 25C +/-20ppm stays within 90 sec/month)",
        [sys.executable, str(SCRIPTS_DIR / "crystal_rtc_drift_calc.py"), "--temp-c", "25", "--initial-ppm", "20", "--max-sec-per-month", "90"],
        0,
    )
    run_cmd(
        "crystal_rtc_drift_calc.py FAIL (32.768kHz @ -10C drifts > 150 sec/month -> DS3231 TCXO required)",
        [sys.executable, str(SCRIPTS_DIR / "crystal_rtc_drift_calc.py"), "--temp-c", "-10", "--initial-ppm", "20", "--max-sec-per-month", "60"],
        1,
    )

    # 9zzd. v7.2: snubber_rc_calc.py & decoupling_pdn_calc.py (PASS/FAIL)
    run_cmd(
        "snubber_rc_calc.py PASS (24V 500kHz SW node RC snubber with 0.5W resistor)",
        [sys.executable, str(SCRIPTS_DIR / "snubber_rc_calc.py"), "--vbus", "24", "--fsw-khz", "500", "--lpar-nh", "15", "--cpar-pf", "220", "--r-watt", "0.5"],
        0,
    )
    run_cmd(
        "snubber_rc_calc.py FAIL (0.1W 0603 snubber resistor overheats on 48V 500kHz SW node)",
        [sys.executable, str(SCRIPTS_DIR / "snubber_rc_calc.py"), "--vbus", "48", "--fsw-khz", "500", "--lpar-nh", "15", "--cpar-pf", "220", "--r-watt", "0.1"],
        1,
    )
    run_cmd(
        "decoupling_pdn_calc.py PASS (0402 10uF/1uF/0.1uF x2 bank meets 3.3V 0.5A Z_target @ 20MHz)",
        [sys.executable, str(SCRIPTS_DIR / "decoupling_pdn_calc.py"), "--vrail", "3.3", "--di-a", "0.5", "--package", "0402", "--caps-uf", "10", "1", "0.1", "--count-per-val", "2", "--f-target-mhz", "20"],
        0,
    )
    run_cmd(
        "decoupling_pdn_calc.py FAIL (10uF + 0.01uF 1000x anti-resonance gap & Z_bank > Z_target)",
        [sys.executable, str(SCRIPTS_DIR / "decoupling_pdn_calc.py"), "--vrail", "1.8", "--di-a", "2.0", "--package", "0805", "--caps-uf", "10", "0.01", "--count-per-val", "1", "--f-target-mhz", "50"],
        1,
    )

    # 9zze. v7.3: opto_isolator_calc.py & pcb_fiducial_panel_audit.py (PASS/FAIL — crosses 500+ PASS milestone!)
    run_cmd(
        "opto_isolator_calc.py PASS (24V / 4.7k -> 4.85mA LED, 50% EOL CTR saturates 3.3V/10k with 3.67x overdrive)",
        [sys.executable, str(SCRIPTS_DIR / "opto_isolator_calc.py"), "--vin", "24", "--r-in", "4700", "--ctr-min-pct", "50", "--vout", "3.3", "--r-pullup", "10000"],
        0,
    )
    run_cmd(
        "opto_isolator_calc.py FAIL (stiff 1k pull-up starves EOL CTR saturation overdrive < 1.5x)",
        [sys.executable, str(SCRIPTS_DIR / "opto_isolator_calc.py"), "--vin", "24", "--r-in", "4700", "--ctr-min-pct", "50", "--vout", "3.3", "--r-pullup", "1000"],
        1,
    )
    run_cmd(
        "opto_isolator_calc.py FAIL (24V / 470R drives > 20mA accelerated LED aging)",
        [sys.executable, str(SCRIPTS_DIR / "opto_isolator_calc.py"), "--vin", "24", "--r-in", "470", "--ctr-min-pct", "50", "--vout", "3.3", "--r-pullup", "10000"],
        1,
    )
    run_cmd(
        "pcb_fiducial_panel_audit.py PASS (3 asymmetric fiducials, 1.0/2.0mm pad/mask, >=3.8mm edge)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_fiducial_panel_audit.py"), "--board-w", "70", "--board-h", "50", "--fids", "5,5;65,5;5,45", "--pad-mm", "1.0", "--mask-mm", "2.0"],
        0,
    )
    run_cmd(
        "pcb_fiducial_panel_audit.py FAIL (collinear fiducials + edge < 3.8mm + mask < 2x pad)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_fiducial_panel_audit.py"), "--board-w", "70", "--board-h", "50", "--fids", "2,5;35,5;68,5", "--pad-mm", "1.0", "--mask-mm", "1.5"],
        1,
    )
    run_cmd(
        "pcb_fiducial_panel_audit.py FAIL (only 2 fiducials < 3 required for rotation/stretch calibration)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_fiducial_panel_audit.py"), "--board-w", "70", "--board-h", "50", "--fids", "5,5;65,45", "--pad-mm", "1.0", "--mask-mm", "2.0"],
        1,
    )

    # 9zzf. v7.4: buck_inductor_sat_audit.py & level_shifter_calc.py (PASS/FAIL)
    run_cmd(
        "buck_inductor_sat_audit.py PASS (12V->3.3V 2A 500kHz 4.7uH with 4.5A Isat / 3.5A Irms @ 55C)",
        [sys.executable, str(SCRIPTS_DIR / "buck_inductor_sat_audit.py"), "--vin", "12", "--vout", "3.3", "--iout-a", "2.0", "--fsw-khz", "500", "--l-uh", "4.7", "--isat-a", "4.5", "--irms-a", "3.5"],
        0,
    )
    run_cmd(
        "buck_inductor_sat_audit.py FAIL (undersized 2.5A Isat inductor saturates at 85C under 2.5A Buck peak)",
        [sys.executable, str(SCRIPTS_DIR / "buck_inductor_sat_audit.py"), "--vin", "12", "--vout", "3.3", "--iout-a", "2.0", "--fsw-khz", "500", "--l-uh", "4.7", "--isat-a", "2.5", "--irms-a", "2.2", "--tamb-c", "85"],
        1,
    )
    run_cmd(
        "level_shifter_calc.py mosfet PASS (BSS138 3.3V<->5V with 4.7k pull-ups @ 400kHz I2C)",
        [sys.executable, str(SCRIPTS_DIR / "level_shifter_calc.py"), "mosfet", "--vlow", "3.3", "--vhigh", "5.0", "--vth-max", "1.5", "--r-low", "4700", "--r-high", "4700", "--cbus-pf", "50", "--max-tr-ns", "300"],
        0,
    )
    run_cmd(
        "level_shifter_calc.py mosfet FAIL (BSS138 Vth=1.5V on 1.8V rail + 10k pull-up violates 300ns I2C t_r)",
        [sys.executable, str(SCRIPTS_DIR / "level_shifter_calc.py"), "mosfet", "--vlow", "1.8", "--vhigh", "5.0", "--vth-max", "1.5", "--r-low", "10000", "--r-high", "10000", "--cbus-pf", "50", "--max-tr-ns", "300"],
        1,
    )
    run_cmd(
        "level_shifter_calc.py divider PASS (5V->3.3V 1k/2k divider @ 1MHz SPI has >10MHz -3dB BW)",
        [sys.executable, str(SCRIPTS_DIR / "level_shifter_calc.py"), "divider", "--vhigh", "5.0", "--vlow", "3.3", "--r-top", "1000", "--r-bot", "2000", "--cload-pf", "20", "--freq-khz", "1000"],
        0,
    )
    run_cmd(
        "level_shifter_calc.py divider FAIL (100k/200k divider kills 1MHz SPI clock via RC low-pass)",
        [sys.executable, str(SCRIPTS_DIR / "level_shifter_calc.py"), "divider", "--vhigh", "5.0", "--vlow", "3.3", "--r-top", "100000", "--r-bot", "200000", "--cload-pf", "20", "--freq-khz", "1000"],
        1,
    )

    # 9zzg. v7.5: current_sense_amp_calc.py & pcb_teardrop_annular_audit.py (PASS/FAIL)
    run_cmd(
        "current_sense_amp_calc.py PASS (24V 5A 10mOhm G=50 -> 2.5V ADC, 0.25W shunt, 7.5% Vos err @ 0.2A)",
        [sys.executable, str(SCRIPTS_DIR / "current_sense_amp_calc.py"), "--vbus", "24", "--vcm-max", "26", "--imax-a", "5", "--imin-a", "0.2", "--r-shunt-mohm", "10", "--gain", "50", "--vadc", "3.3", "--r-watt", "1.0"],
        0,
    )
    run_cmd(
        "current_sense_amp_calc.py FAIL (48V bus exceeds INA180 26V V_cm_max + output clips 3.3V ADC)",
        [sys.executable, str(SCRIPTS_DIR / "current_sense_amp_calc.py"), "--vbus", "48", "--vcm-max", "26", "--imax-a", "10", "--r-shunt-mohm", "10", "--gain", "50", "--vadc", "3.3", "--r-watt", "0.5"],
        1,
    )
    run_cmd(
        "current_sense_amp_calc.py FAIL (low-current Vos error > 10% at 50mA with 5mOhm shunt & 150uV Vos)",
        [sys.executable, str(SCRIPTS_DIR / "current_sense_amp_calc.py"), "--vbus", "12", "--imax-a", "5", "--imin-a", "0.05", "--r-shunt-mohm", "5", "--gain", "50", "--vos-uv", "150", "--max-err-pct", "10"],
        1,
    )
    run_cmd(
        "pcb_teardrop_annular_audit.py PASS (standard 0.30/0.60mm via on 1.6mm board with 0.90mm antipad)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_teardrop_annular_audit.py"), "--kind", "via", "--fhs-mm", "0.30", "--pad-mm", "0.60", "--board-thick-mm", "1.6", "--antipad-mm", "0.90"],
        0,
    )
    run_cmd(
        "pcb_teardrop_annular_audit.py FAIL (0.30/0.40mm via has 0.025mm AR breakout + 0.15mm drill on 2.0mm > 10:1)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_teardrop_annular_audit.py"), "--kind", "via", "--fhs-mm", "0.15", "--pad-mm", "0.25", "--board-thick-mm", "2.4"],
        1,
    )
    run_cmd(
        "pcb_teardrop_annular_audit.py FAIL (PTH lead 0.80mm FHS with 1.00mm pad < 0.15mm PTH annular ring)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_teardrop_annular_audit.py"), "--kind", "pth", "--fhs-mm", "0.80", "--pad-mm", "1.00", "--board-thick-mm", "1.6"],
        1,
    )

    # 9zzh. v7.6: usb_pd_sink_calc.py & pcb_silkscreen_dfm_audit.py (PASS/FAIL)
    run_cmd(
        "usb_pd_sink_calc.py PASS (20V 3A 60W PD sink with 35V 10uF VBUS cap & 22V TVS)",
        [sys.executable, str(SCRIPTS_DIR / "usb_pd_sink_calc.py"), "--vpd", "20", "--ipd-a", "3.0", "--vcap-v", "35", "--vbus-cap-uf", "10", "--tvs-vrwm", "22"],
        0,
    )
    run_cmd(
        "usb_pd_sink_calc.py FAIL (20V 5A without --emarker-cable + 16V cap + 47uF inrush + 12V TVS)",
        [sys.executable, str(SCRIPTS_DIR / "usb_pd_sink_calc.py"), "--vpd", "20", "--ipd-a", "5.0", "--vcap-v", "16", "--vbus-cap-uf", "47", "--tvs-vrwm", "12"],
        1,
    )
    run_cmd(
        "usb_pd_sink_calc.py PASS (20V 5A 100W PD sink with --emarker-cable & --soft-start load switch)",
        [sys.executable, str(SCRIPTS_DIR / "usb_pd_sink_calc.py"), "--vpd", "20", "--ipd-a", "5.0", "--vcap-v", "35", "--vbus-cap-uf", "47", "--tvs-vrwm", "22", "--emarker-cable", "--soft-start"],
        0,
    )
    run_cmd(
        "pcb_silkscreen_dfm_audit.py PASS (0.15mm stroke, 1.05mm height, 0.20mm pad clearance)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_silkscreen_dfm_audit.py"), "--line-mm", "0.15", "--height-mm", "1.05", "--pad-clr-mm", "0.20"],
        0,
    )
    run_cmd(
        "pcb_silkscreen_dfm_audit.py FAIL (0.10mm hairline stroke < 0.15mm JLCPCB min + 0.08mm pad clipping)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_silkscreen_dfm_audit.py"), "--line-mm", "0.10", "--height-mm", "0.70", "--pad-clr-mm", "0.08"],
        1,
    )
    run_cmd(
        "pcb_silkscreen_dfm_audit.py FAIL (0.15mm stroke ok but 0.10mm pad clearance clips polarity marks)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_silkscreen_dfm_audit.py"), "--line-mm", "0.15", "--height-mm", "1.05", "--pad-clr-mm", "0.10"],
        1,
    )

    # 9zzi. v7.7: pcb_solder_mask_bridge_audit.py & reset_supervisor_calc.py (PASS/FAIL — 140 CLI subcommands!)
    run_cmd(
        "pcb_solder_mask_bridge_audit.py PASS (0.50mm QFN, 0.28mm pad, 0.05mm exp -> 0.12mm dam on green mask)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_solder_mask_bridge_audit.py"), "--pitch-mm", "0.50", "--pad-w-mm", "0.28", "--sm-expansion-mm", "0.05", "--mask-color", "green"],
        0,
    )
    run_cmd(
        "pcb_solder_mask_bridge_audit.py FAIL (same 0.12mm dam fails black matte 0.15mm JLCPCB minimum)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_solder_mask_bridge_audit.py"), "--pitch-mm", "0.50", "--pad-w-mm", "0.28", "--sm-expansion-mm", "0.05", "--mask-color", "black"],
        1,
    )
    run_cmd(
        "pcb_solder_mask_bridge_audit.py FAIL (0.40mm pitch with 0.28mm pad violates 0.127mm copper gap)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_solder_mask_bridge_audit.py"), "--pitch-mm", "0.40", "--pad-w-mm", "0.28", "--sm-expansion-mm", "0.05", "--mask-color", "green"],
        1,
    )
    run_cmd(
        "reset_supervisor_calc.py PASS (3.3V 10k+1uF -> 12.0ms POR > 5ms min & 2x2ms ramp + 2.93V supervisor)",
        [sys.executable, str(SCRIPTS_DIR / "reset_supervisor_calc.py"), "--vdd", "3.3", "--r-kohm", "10", "--c-uf", "1.0", "--t-rst-min-ms", "5", "--t-ramp-ms", "2", "--vth", "2.93", "--vdd-min-mcu", "2.7"],
        0,
    )
    run_cmd(
        "reset_supervisor_calc.py FAIL (tiny 10k+0.01uF = 0.12ms POR fails ESP32 10ms hold & 2ms rail ramp)",
        [sys.executable, str(SCRIPTS_DIR / "reset_supervisor_calc.py"), "--vdd", "3.3", "--r-kohm", "10", "--c-uf", "0.01", "--t-rst-min-ms", "10", "--t-ramp-ms", "2"],
        1,
    )
    run_cmd(
        "reset_supervisor_calc.py FAIL (3.15V supervisor > 93% of 3.3V causes nuisance brown-out resets)",
        [sys.executable, str(SCRIPTS_DIR / "reset_supervisor_calc.py"), "--vdd", "3.3", "--r-kohm", "10", "--c-uf", "1.0", "--t-rst-min-ms", "5", "--t-ramp-ms", "2", "--vth", "3.15", "--vdd-min-mcu", "2.7"],
        1,
    )

    # 9zzj. v7.8: pcb_stencil_aperture_calc.py & relay_coil_driver_calc.py (PASS/FAIL)
    run_cmd(
        "pcb_stencil_aperture_calc.py PASS (0.28x0.80mm QFN pad on 0.12mm stencil -> AreaRatio=0.86 >= 0.66)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_stencil_aperture_calc.py"), "--shape", "rect", "--pad-w-mm", "0.28", "--pad-l-mm", "0.80", "--stencil-mm", "0.12"],
        0,
    )
    run_cmd(
        "pcb_stencil_aperture_calc.py FAIL (0.25mm BGA circle on thick 0.15mm stencil -> AreaRatio=0.42 < 0.60)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_stencil_aperture_calc.py"), "--shape", "circle", "--pad-w-mm", "0.25", "--stencil-mm", "0.15"],
        1,
    )
    run_cmd(
        "pcb_stencil_aperture_calc.py FAIL (narrow 0.18x0.50mm pad on 0.15mm stencil violates AspectRatio < 1.5)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_stencil_aperture_calc.py"), "--shape", "rect", "--pad-w-mm", "0.18", "--pad-l-mm", "0.50", "--stencil-mm", "0.15"],
        1,
    )
    run_cmd(
        "relay_coil_driver_calc.py PASS (5V 70R relay, S8050 BJT 330R base -> 7.9mA beta_f=9.1, 40V/1A flyback)",
        [sys.executable, str(SCRIPTS_DIR / "relay_coil_driver_calc.py"), "--vcoil", "5", "--rcoil-ohm", "70", "--driver", "bjt", "--vgpio", "3.3", "--rbase-ohm", "330", "--flyback-vrrm", "40", "--flyback-if-a", "1.0", "--contact-load-a", "5", "--contact-rated-a", "10", "--load-type", "resistive"],
        0,
    )
    run_cmd(
        "relay_coil_driver_calc.py FAIL (10k base resistor starves BJT forced beta > 15 -> weak pull-in & heat)",
        [sys.executable, str(SCRIPTS_DIR / "relay_coil_driver_calc.py"), "--vcoil", "5", "--rcoil-ohm", "70", "--driver", "bjt", "--vgpio", "3.3", "--rbase-ohm", "10000"],
        1,
    )
    run_cmd(
        "relay_coil_driver_calc.py FAIL (6A inductive motor load on 10A relay > 40% derating + 12V coil with 20V flyback)",
        [sys.executable, str(SCRIPTS_DIR / "relay_coil_driver_calc.py"), "--vcoil", "12", "--rcoil-ohm", "360", "--driver", "mosfet", "--vgpio", "3.3", "--vth-max", "1.5", "--flyback-vrrm", "20", "--contact-load-a", "6", "--contact-rated-a", "10", "--load-type", "inductive"],
        1,
    )

    # 9zzk. v7.9: pcb_trace_crosstalk_calc.py & watchdog_brownout_calc.py (PASS/FAIL — 300 tracked files!)
    run_cmd(
        "pcb_trace_crosstalk_calc.py PASS (4L H=0.20mm, 0.45mm gap, 30mm run -> NEXT=3.3% < 5%)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_trace_crosstalk_calc.py"), "--width-mm", "0.15", "--gap-mm", "0.45", "--height-mm", "0.20", "--parallel-mm", "30", "--tr-ns", "2.0", "--max-xtalk-pct", "5.0"],
        0,
    )
    run_cmd(
        "pcb_trace_crosstalk_calc.py FAIL (2L H=1.5mm with 0.20mm gap over 50mm run causes severe >25% NEXT crosstalk)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_trace_crosstalk_calc.py"), "--width-mm", "0.15", "--gap-mm", "0.20", "--height-mm", "1.50", "--parallel-mm", "50", "--tr-ns", "2.0", "--max-xtalk-pct", "5.0"],
        1,
    )
    run_cmd(
        "watchdog_brownout_calc.py PASS (12V->4.5V Buck 0.5W with 470uF cap survives 37ms > 25ms save time)",
        [sys.executable, str(SCRIPTS_DIR / "watchdog_brownout_calc.py"), "--mode", "buck", "--vstart", "12", "--vmin", "4.5", "--pload-w", "0.5", "--c-uf", "470", "--t-save-ms", "25"],
        0,
    )
    run_cmd(
        "watchdog_brownout_calc.py FAIL (12V->4.5V Buck 2.0W with 100uF cap dies in ~2ms < 25ms Flash write)",
        [sys.executable, str(SCRIPTS_DIR / "watchdog_brownout_calc.py"), "--mode", "buck", "--vstart", "12", "--vmin", "4.5", "--pload-w", "2.0", "--c-uf", "100", "--t-save-ms", "25"],
        1,
    )
    run_cmd(
        "watchdog_brownout_calc.py PASS (5V->3.6V LDO 50mA with 1000uF cap survives 21ms > 15ms EEPROM write)",
        [sys.executable, str(SCRIPTS_DIR / "watchdog_brownout_calc.py"), "--mode", "ldo", "--vstart", "5.0", "--vmin", "3.6", "--iload-ma", "50", "--c-uf", "1000", "--t-save-ms", "15"],
        0,
    )
    run_cmd(
        "watchdog_brownout_calc.py FAIL (5V->3.6V LDO 200mA with 100uF cap dies in <1ms < 15ms save time)",
        [sys.executable, str(SCRIPTS_DIR / "watchdog_brownout_calc.py"), "--mode", "ldo", "--vstart", "5.0", "--vmin", "3.6", "--iload-ma", "200", "--c-uf", "100", "--t-save-ms", "15"],
        1,
    )

    # 9zzl. v8.0: pcb_return_path_audit.py & buzzer_piezo_calc.py (PASS/FAIL — Major v8.0.0!)
    run_cmd(
        "pcb_return_path_audit.py PASS (2ns edge with 3mm GND stitching-via detour -> 2.55nH < 5nH & < 30mm lambda/20)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_return_path_audit.py"), "--tr-ns", "2.0", "--detour-mm", "3.0", "--max-loop-nh", "5.0"],
        0,
    )
    run_cmd(
        "pcb_return_path_audit.py FAIL (1ns fast edge crossing 20mm plane split -> 17nH loop & >15mm lambda/20 EMI slot)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_return_path_audit.py"), "--tr-ns", "1.0", "--detour-mm", "20.0", "--max-loop-nh", "5.0"],
        1,
    )
    run_cmd(
        "buzzer_piezo_calc.py PASS (3.3V 16R magnetic buzzer with transistor driver + flyback diode, 65dB @ 1m)",
        [sys.executable, str(SCRIPTS_DIR / "buzzer_piezo_calc.py"), "--kind", "magnetic", "--vdd", "3.3", "--rcoil-ohm", "16", "--driver", "transistor", "--flyback-diode", "--spl-10cm-db", "85", "--dist-cm", "100"],
        0,
    )
    run_cmd(
        "buzzer_piezo_calc.py FAIL (direct GPIO drive on 16R magnetic buzzer draws 206mA & missing flyback diode)",
        [sys.executable, str(SCRIPTS_DIR / "buzzer_piezo_calc.py"), "--kind", "magnetic", "--vdd", "3.3", "--rcoil-ohm", "16", "--driver", "gpio"],
        1,
    )
    run_cmd(
        "buzzer_piezo_calc.py PASS (single-ended piezo buzzer with 1k bleed resistor & 66dB @ 50cm)",
        [sys.executable, str(SCRIPTS_DIR / "buzzer_piezo_calc.py"), "--kind", "piezo", "--vdd", "3.3", "--driver", "single-ended", "--rbleed-ohm", "1000", "--spl-10cm-db", "80", "--dist-cm", "50"],
        0,
    )
    run_cmd(
        "buzzer_piezo_calc.py FAIL (single-ended piezo buzzer missing parallel bleed resistor stays silent)",
        [sys.executable, str(SCRIPTS_DIR / "buzzer_piezo_calc.py"), "--kind", "piezo", "--vdd", "3.3", "--driver", "single-ended", "--rbleed-ohm", "0"],
        1,
    )

    # 9zzm. v8.1: pcb_gold_finger_audit.py & supercap_backup_calc.py (PASS/FAIL — 40 JS scripts!)
    run_cmd(
        "pcb_gold_finger_audit.py PASS (ENIG 1.6mm board, 0.50mm bevel setback, 1.0mm pitch / 0.70mm pad)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_gold_finger_audit.py"), "--finish", "enig", "--thick-mm", "1.6", "--slot-mm", "1.6", "--edge-setback-mm", "0.50", "--pitch-mm", "1.0", "--pad-w-mm", "0.70"],
        0,
    )
    run_cmd(
        "pcb_gold_finger_audit.py FAIL (HASL finish + 0.20mm setback peeled by chamfer blade + wrong thickness)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_gold_finger_audit.py"), "--finish", "hasl", "--thick-mm", "1.2", "--slot-mm", "1.6", "--edge-setback-mm", "0.20"],
        1,
    )
    run_cmd(
        "supercap_backup_calc.py PASS (0.47F 5.5V cap charged to 3.0V via 100R -> 31.3h EOL @ 4uA > 24h target)",
        [sys.executable, str(SCRIPTS_DIR / "supercap_backup_calc.py"), "--cap-f", "0.47", "--vcap-max", "5.5", "--vsrc", "3.3", "--vdiode", "0.3", "--vmin", "1.8", "--iload-ua", "2.0", "--ileak-ua", "2.0", "--rchg-ohm", "100", "--target-hours", "24"],
        0,
    )
    run_cmd(
        "supercap_backup_calc.py FAIL (0.10F cap gives <9h < 48h target + 10R charge resistor draws 300mA brown-out)",
        [sys.executable, str(SCRIPTS_DIR / "supercap_backup_calc.py"), "--cap-f", "0.10", "--vcap-max", "5.5", "--vsrc", "3.3", "--vdiode", "0.3", "--vmin", "1.8", "--iload-ua", "2.0", "--ileak-ua", "2.0", "--rchg-ohm", "10", "--isrc-max-ma", "50", "--target-hours", "48"],
        1,
    )
    run_cmd(
        "supercap_backup_calc.py FAIL (2.7V supercap over-volted on 3.3V rail -> electrolyte breakdown)",
        [sys.executable, str(SCRIPTS_DIR / "supercap_backup_calc.py"), "--cap-f", "1.0", "--vcap-max", "2.7", "--vsrc", "3.3", "--vdiode", "0.3", "--target-hours", "24"],
        1,
    )
    run_cmd(
        "pcb_gold_finger_audit.py PASS (M.2 0.8mm hard-gold card-edge with 0.45mm setback)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_gold_finger_audit.py"), "--finish", "hard-gold", "--thick-mm", "0.8", "--slot-mm", "0.8", "--edge-setback-mm", "0.45", "--pitch-mm", "0.50", "--pad-w-mm", "0.35"],
        0,
    )

    # 9zzn. v8.2: led_matrix_mux_calc.py & pcb_castellated_hole_audit.py (PASS/FAIL — 150 CLI subcommands!)
    run_cmd(
        "led_matrix_mux_calc.py PASS (4x8 matrix, 3.3V, 100R -> 11mA pk, 2.75mA avg, 88mA row < 200mA @ 120Hz)",
        [sys.executable, str(SCRIPTS_DIR / "led_matrix_mux_calc.py"), "--rows", "4", "--cols", "8", "--vdd", "3.3", "--vf", "2.0", "--r-seg-ohm", "100", "--row-drv-max-ma", "200", "--col-drv-max-ma", "20", "--refresh-hz", "120"],
        0,
    )
    run_cmd(
        "led_matrix_mux_calc.py FAIL (8-col all-ON 88mA exceeds 20mA direct MCU GPIO row pin + 40Hz flicker)",
        [sys.executable, str(SCRIPTS_DIR / "led_matrix_mux_calc.py"), "--rows", "4", "--cols", "8", "--vdd", "3.3", "--vf", "2.0", "--r-seg-ohm", "100", "--row-drv-max-ma", "20", "--refresh-hz", "40"],
        1,
    )
    run_cmd(
        "led_matrix_mux_calc.py FAIL (33R seg resistor exceeds 20mA col driver & 40mA LED pulse limit on 5V)",
        [sys.executable, str(SCRIPTS_DIR / "led_matrix_mux_calc.py"), "--rows", "4", "--cols", "8", "--vdd", "5.0", "--vf", "2.0", "--r-seg-ohm", "33", "--col-drv-max-ma", "20", "--led-imax-ma", "40"],
        1,
    )
    run_cmd(
        "pcb_castellated_hole_audit.py PASS (2.0mm pitch, 0.80mm half-hole, 1.40mm pad -> 0.30mm AR & 0.60mm gap)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_castellated_hole_audit.py"), "--pitch-mm", "2.0", "--hole-mm", "0.80", "--pad-w-mm", "1.40", "--finish", "enig"],
        0,
    )
    run_cmd(
        "pcb_castellated_hole_audit.py FAIL (0.40mm micro half-hole < 0.60mm JLCPCB min + 0.15mm AR peels during routing)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_castellated_hole_audit.py"), "--pitch-mm", "1.27", "--hole-mm", "0.40", "--pad-w-mm", "0.70"],
        1,
    )
    run_cmd(
        "pcb_castellated_hole_audit.py FAIL (1.27mm pitch with 1.15mm pad leaves only 0.12mm gap < 0.30mm burr risk)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_castellated_hole_audit.py"), "--pitch-mm", "1.27", "--hole-mm", "0.60", "--pad-w-mm", "1.15"],
        1,
    )

    # 9zzo. v8.3: pcb_bga_escape_audit.py & thermocouple_rtd_calc.py (PASS/FAIL)
    run_cmd(
        "pcb_bga_escape_audit.py PASS (0.80mm BGA, 0.40mm ball, 0.45mm via -> 0.141mm dogbone clr, 1 tr/ch, 6L)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_bga_escape_audit.py"), "--pitch-mm", "0.80", "--ball-pad-mm", "0.40", "--via-pad-mm", "0.45", "--trace-mm", "0.10", "--space-mm", "0.10", "--rows", "8", "--avail-sig-layers", "4"],
        0,
    )
    run_cmd(
        "pcb_bga_escape_audit.py FAIL (0.50mm fine-pitch BGA cannot fit 0.45mm mechanical dog-bone via without POFV)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_bga_escape_audit.py"), "--pitch-mm", "0.50", "--ball-pad-mm", "0.28", "--via-pad-mm", "0.45", "--trace-mm", "0.10", "--space-mm", "0.10", "--rows", "10"],
        1,
    )
    run_cmd(
        "pcb_bga_escape_audit.py FAIL (16x16 0.80mm BGA needs >= 8 signal layers with 1 tr/ch, fails on 2 sig layers)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_bga_escape_audit.py"), "--pitch-mm", "0.80", "--ball-pad-mm", "0.40", "--via-pad-mm", "0.45", "--rows", "16", "--avail-sig-layers", "2"],
        1,
    )
    run_cmd(
        "thermocouple_rtd_calc.py PASS (PT100 4-wire @ 100C with 1.0mA excitation -> 0.07C self-heat, 0C lead err)",
        [sys.executable, str(SCRIPTS_DIR / "thermocouple_rtd_calc.py"), "--r0-ohm", "100", "--temp-c", "100", "--iexc-ma", "1.0", "--wires", "4", "--rlead-ohm", "0.5", "--rref-ohm", "430"],
        0,
    )
    run_cmd(
        "thermocouple_rtd_calc.py FAIL (PT100 2-wire with 0.5Ohm/wire cable introduces +2.6C lead offset error)",
        [sys.executable, str(SCRIPTS_DIR / "thermocouple_rtd_calc.py"), "--r0-ohm", "100", "--temp-c", "100", "--iexc-ma", "1.0", "--wires", "2", "--rlead-ohm", "0.5", "--rref-ohm", "430"],
        1,
    )
    run_cmd(
        "thermocouple_rtd_calc.py FAIL (PT1000 driven at 2.0mA causes > 2.7C self-heating error + clips 1k R_ref)",
        [sys.executable, str(SCRIPTS_DIR / "thermocouple_rtd_calc.py"), "--r0-ohm", "1000", "--temp-c", "100", "--iexc-ma", "2.0", "--wires", "4", "--rref-ohm", "1000"],
        1,
    )

    # 9zzp. v8.4: crystal_load_cap_tuning.py & pcb_slot_milling_audit.py (PASS/FAIL)
    run_cmd(
        "crystal_load_cap_tuning.py PASS (+45ppm fast 12pF xtal on 15pF caps -> tunes to 18pF E12 within +/-20ppm)",
        [sys.executable, str(SCRIPTS_DIR / "crystal_load_cap_tuning.py"), "--measured-ppm", "45", "--cl-pf", "12", "--c-pin-pf", "15", "--cm-ff", "15", "--c0-pf", "3.0", "--max-ppm", "20"],
        0,
    )
    run_cmd(
        "crystal_load_cap_tuning.py FAIL (-180ppm slow xtal requires negative pin capacitance -> stray cap too high)",
        [sys.executable, str(SCRIPTS_DIR / "crystal_load_cap_tuning.py"), "--measured-ppm", "-180", "--cl-pf", "12", "--c-pin-pf", "10", "--cm-ff", "15", "--c0-pf", "3.0", "--max-ppm", "20"],
        1,
    )
    run_cmd(
        "pcb_slot_milling_audit.py PASS (USB-C plated shell slot 0.65x1.80mm with 0.30mm copper clearance)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_slot_milling_audit.py"), "--kind", "pth", "--width-mm", "0.65", "--length-mm", "1.80", "--copper-clr-mm", "0.30"],
        0,
    )
    run_cmd(
        "pcb_slot_milling_audit.py PASS (NPTH AC air-isolation slot 1.0x8.0mm with 0.50mm corner radius & 0.35mm cu clr)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_slot_milling_audit.py"), "--kind", "npth", "--width-mm", "1.0", "--length-mm", "8.0", "--corner-r-mm", "0.50", "--copper-clr-mm", "0.35"],
        0,
    )
    run_cmd(
        "pcb_slot_milling_audit.py FAIL (0.35mm PTH slot < 0.50mm JLCPCB minimum)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_slot_milling_audit.py"), "--kind", "pth", "--width-mm", "0.35", "--length-mm", "1.50"],
        1,
    )
    run_cmd(
        "pcb_slot_milling_audit.py FAIL (NPTH slot 0.60mm < 0.80mm router bit + sharp 0.10mm corner + 0.15mm cu clr)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_slot_milling_audit.py"), "--kind", "npth", "--width-mm", "0.60", "--length-mm", "5.0", "--corner-r-mm", "0.10", "--copper-clr-mm", "0.15"],
        1,
    )

    # 9zzq. v8.5: pcb_mounting_hole_audit.py & adc_vref_noise_calc.py (PASS/FAIL — crosses 600+ PASS milestone!)
    run_cmd(
        "pcb_mounting_hole_audit.py PASS (M3 3.2mm drill, 7.0mm keepout, 4.0mm edge center -> 2.4mm web)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_mounting_hole_audit.py"), "--screw", "M3", "--drill-mm", "3.2", "--keepout-dia-mm", "7.0", "--edge-center-mm", "4.0", "--board-thick-mm", "1.6"],
        0,
    )
    run_cmd(
        "pcb_mounting_hole_audit.py PASS (M2 2.2mm drill, 5.2mm keepout, 3.0mm edge center -> 1.9mm web)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_mounting_hole_audit.py"), "--screw", "M2", "--drill-mm", "2.2", "--keepout-dia-mm", "5.2", "--edge-center-mm", "3.0"],
        0,
    )
    run_cmd(
        "pcb_mounting_hole_audit.py FAIL (M3 with 2.9mm tight drill + 5.0mm keepout crushed by 6mm screw head)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_mounting_hole_audit.py"), "--screw", "M3", "--drill-mm", "2.9", "--keepout-dia-mm", "5.0", "--edge-center-mm", "4.0"],
        1,
    )
    run_cmd(
        "pcb_mounting_hole_audit.py FAIL (M3 hole 2.5mm from edge leaves 0.9mm web < 1.6mm -> corner fracture)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_mounting_hole_audit.py"), "--screw", "M3", "--drill-mm", "3.2", "--keepout-dia-mm", "7.0", "--edge-center-mm", "2.5", "--board-thick-mm", "1.6"],
        1,
    )
    run_cmd(
        "adc_vref_noise_calc.py PASS (12-bit 3.3V ADC, 150uV VREF + 100uV in -> 11.4 ENOB >= 10.5 & 10kHz < 50kHz Nyquist)",
        [sys.executable, str(SCRIPTS_DIR / "adc_vref_noise_calc.py"), "--bits", "12", "--vref", "3.3", "--vref-noise-uv", "150", "--vin-noise-uv", "100", "--min-enob", "10.5", "--fs-khz", "100", "--fc-khz", "10"],
        0,
    )
    run_cmd(
        "adc_vref_noise_calc.py PASS (16-bit 2.5V ADC with quiet 20uV REF3025 -> 14.3 ENOB >= 13.5)",
        [sys.executable, str(SCRIPTS_DIR / "adc_vref_noise_calc.py"), "--bits", "16", "--vref", "2.5", "--vref-noise-uv", "20", "--vin-noise-uv", "30", "--min-enob", "13.5"],
        0,
    )
    run_cmd(
        "adc_vref_noise_calc.py FAIL (5000uV noisy Buck rail on VREF collapses 12-bit ADC to ~7.5 ENOB)",
        [sys.executable, str(SCRIPTS_DIR / "adc_vref_noise_calc.py"), "--bits", "12", "--vref", "3.3", "--vref-noise-uv", "5000", "--vin-noise-uv", "200", "--min-enob", "10.5"],
        1,
    )
    run_cmd(
        "adc_vref_noise_calc.py FAIL (60kHz RC cutoff >= 50kHz Nyquist at 100kHz sample rate -> aliasing)",
        [sys.executable, str(SCRIPTS_DIR / "adc_vref_noise_calc.py"), "--bits", "12", "--vref", "3.3", "--vref-noise-uv", "100", "--min-enob", "10.5", "--fs-khz", "100", "--fc-khz", "60"],
        1,
    )

    # 9zzr. v8.6: pcb_testpoint_density_audit.py & hall_sensor_magnet_calc.py (PASS/FAIL)
    run_cmd(
        "pcb_testpoint_density_audit.py PASS (ICT 1.0mm pad, 2.54mm pitch, 3.5mm edge, 2.0mm clr to 5mm part)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_testpoint_density_audit.py"), "--mode", "ict", "--pad-mm", "1.0", "--pitch-mm", "2.54", "--edge-mm", "3.5", "--near-comp-h-mm", "5.0", "--near-comp-clr-mm", "2.0"],
        0,
    )
    run_cmd(
        "pcb_testpoint_density_audit.py FAIL (ICT 0.7mm pad + 1.5mm pitch collides + 1.0mm clr under 10mm cap)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_testpoint_density_audit.py"), "--mode", "ict", "--pad-mm", "0.7", "--pitch-mm", "1.5", "--edge-mm", "2.0", "--near-comp-h-mm", "10.0", "--near-comp-clr-mm", "1.0"],
        1,
    )
    run_cmd(
        "pcb_testpoint_density_audit.py PASS (flying-probe 0.85mm pad, 1.30mm pitch, 3.2mm edge)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_testpoint_density_audit.py"), "--mode", "flying-probe", "--pad-mm", "0.85", "--pitch-mm", "1.30", "--edge-mm", "3.2"],
        0,
    )
    run_cmd(
        "hall_sensor_magnet_calc.py PASS (N52 6x3mm cylinder @ 5mm air gap -> ~56mT >> 1.5x 10mT B_op_max)",
        [sys.executable, str(SCRIPTS_DIR / "hall_sensor_magnet_calc.py"), "--grade", "N52", "--dia-mm", "6.0", "--thick-mm", "3.0", "--gap-mm", "5.0", "--bop-max-mt", "10.0", "--tamb-c", "55"],
        0,
    )
    run_cmd(
        "hall_sensor_magnet_calc.py FAIL (tiny N35 3x1mm magnet @ 10mm gap delivers <2mT << 15mT required)",
        [sys.executable, str(SCRIPTS_DIR / "hall_sensor_magnet_calc.py"), "--grade", "N35", "--dia-mm", "3.0", "--thick-mm", "1.0", "--gap-mm", "10.0", "--bop-max-mt", "10.0"],
        1,
    )
    run_cmd(
        "hall_sensor_magnet_calc.py FAIL (N52 magnet at 95C > 80C suffers irreversible demagnetization)",
        [sys.executable, str(SCRIPTS_DIR / "hall_sensor_magnet_calc.py"), "--grade", "N52", "--dia-mm", "6.0", "--thick-mm", "3.0", "--gap-mm", "5.0", "--bop-max-mt", "10.0", "--tamb-c", "95"],
        1,
    )

    # 9zzs. v8.7: sch_module_wire_router.py (audit PASS/FAIL + route 0%->100% real-wire promotion) & sch_geometry_lib.js HVH/T-split
    ex_p1_plan = SKILL_DIR / "examples" / "esp32-s3-epaper" / "sch_plans" / "P1_plan.json"
    wire_audit_md = tmp / "SCH_MODULE_WIRING_AUDIT.md"
    run_cmd(
        "sch_module_wire_router.py audit PASS on examples/esp32-s3-epaper (100% intra-module real-wired)",
        [sys.executable, str(SCRIPTS_DIR / "sch_module_wire_router.py"), "audit", "--plans", str(ex_p1_plan), "--out-md", str(wire_audit_md)],
        0,
    )
    assert wire_audit_md.exists() and "100.0%" in wire_audit_md.read_text(encoding="utf-8")

    stub_island_plan = tmp / "stub_island_plan.json"
    stub_island_plan.write_text(json.dumps({
        "pageName": "P1_STUB_TEST",
        "sheetSize": "A4",
        "blocks": [
            {"id": "BLK_A", "title": "Block A", "x": 100, "y": 100, "width": 400, "height": 300},
            {"id": "BLK_B", "title": "Block B", "x": 560, "y": 100, "width": 300, "height": 300},
        ],
        "components": [
            {"designator": "R1", "lcsc": "C25744", "x": 160, "y": 240, "rotation": 0, "anchorParityX": "even10", "anchorParityY": "even10"},
            {"designator": "C1", "lcsc": "C307331", "x": 280, "y": 240, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
            {"designator": "R2", "lcsc": "C25744", "x": 400, "y": 240, "rotation": 0, "anchorParityX": "even10", "anchorParityY": "even10"},
            {"designator": "U1", "lcsc": "C82942", "x": 660, "y": 240, "rotation": 0, "anchorParityX": "even10", "anchorParityY": "even10"},
        ],
        "connections": [],
        "buses": [],
        "sideStubs": [
            {"comp": "R1", "dirX": 1, "pins": [{"pin": "2", "net": "FILT_NODE"}, {"pin": "1", "net": "SHARED_BUS"}]},
            {"comp": "C1", "dirX": 1, "pins": [{"pin": "1", "net": "FILT_NODE"}, {"pin": "2", "net": "SHARED_BUS"}]},
            {"comp": "R2", "dirX": -1, "pins": [{"pin": "1", "net": "SHARED_BUS"}]},
            {"comp": "U1", "dirX": -1, "pins": [{"pin": "1", "net": "SHARED_BUS"}]},
        ],
    }, indent=2), encoding="utf-8")
    run_cmd(
        "sch_module_wire_router.py audit FAIL (detects 2 disconnected intra-module floating-stub islands in BLK_A)",
        [sys.executable, str(SCRIPTS_DIR / "sch_module_wire_router.py"), "audit", "--plans", str(stub_island_plan)],
        1,
    )
    routed_plan = tmp / "routed_plan.json"
    run_cmd(
        "sch_module_wire_router.py route PASS (promotes 2-pin->connection & 3-pin->T-split bus, 0%->100% real-wired)",
        [sys.executable, str(SCRIPTS_DIR / "sch_module_wire_router.py"), "route", "--plan", str(stub_island_plan), "--out", str(routed_plan)],
        0,
    )
    run_cmd(
        "sch_module_wire_router.py audit PASS on routed_plan.json (verifies 100% real-wired & cross-block stub kept)",
        [sys.executable, str(SCRIPTS_DIR / "sch_module_wire_router.py"), "audit", "--plans", str(routed_plan)],
        0,
    )
    rp_data = json.loads(routed_plan.read_text(encoding="utf-8"))
    assert len(rp_data["connections"]) == 1 and len(rp_data["buses"]) == 1
    assert any(ss["comp"] == "U1" for ss in rp_data.get("sideStubs", []))

    # 9zzt. v8.8: Obstacle-aware VHV/HVH detour + auto GND flag + SVG/HTML HVH/VHV rendering
    obs_plan = tmp / "obs_plan.json"
    obs_plan.write_text(json.dumps({
        "pageName": "P1_OBS",
        "sheetSize": "A4",
        "blocks": [{"id": "BLK_OBS", "title": "Obstacle Block", "x": 100, "y": 100, "width": 500, "height": 300}],
        "components": [
            {"designator": "R1", "lcsc": "C25744", "x": 160, "y": 240, "rotation": 0, "anchorParityX": "even10", "anchorParityY": "even10"},
            {"designator": "U1", "lcsc": "C82942", "x": 300, "y": 240, "rotation": 0, "anchorParityX": "even10", "anchorParityY": "even10"},
            {"designator": "C1", "lcsc": "C307331", "x": 440, "y": 240, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        ],
        "connections": [],
        "buses": [],
        "sideStubs": [
            {"comp": "R1", "dirX": 1, "pins": [{"pin": "2", "net": "BYPASS_SIG"}, {"pin": "1", "net": "GND"}]},
            {"comp": "U1", "dirX": 1, "pins": [{"pin": "2", "net": "GND"}]},
            {"comp": "C1", "dirX": -1, "pins": [{"pin": "1", "net": "BYPASS_SIG"}, {"pin": "2", "net": "GND"}]},
        ],
    }, indent=2), encoding="utf-8")
    obs_routed = tmp / "obs_routed.json"
    run_cmd(
        "sch_module_wire_router.py route PASS (VHV obstacle detour around U1 + auto upright GND flag on bus)",
        [sys.executable, str(SCRIPTS_DIR / "sch_module_wire_router.py"), "route", "--plan", str(obs_plan), "--out", str(obs_routed)],
        0,
    )
    ob_d = json.loads(obs_routed.read_text(encoding="utf-8"))
    assert ob_d["connections"][0]["route"] == "VHV" and "midY" in ob_d["connections"][0]
    assert ob_d["buses"][0]["net"] == "GND" and ob_d["buses"][0].get("flag", {}).get("type") == "Ground"
    obs_svg = tmp / "obs_preview.svg"
    run_cmd(
        "sch_plan_lint.py PASS on obstacle-routed VHV plan + SVG T-junction dots",
        [sys.executable, str(SCRIPTS_DIR / "sch_plan_lint.py"), "--plan", str(obs_routed), "--preview-svg", str(obs_svg)],
        0,
    )
    assert obs_svg.exists() and '<circle cx="160.0"' in obs_svg.read_text(encoding="utf-8")
    obs_html = tmp / "obs_viewer.html"
    run_cmd(
        "sch_interactive_viewer.py PASS rendering VHV/HVH detour wires",
        [sys.executable, str(SCRIPTS_DIR / "sch_interactive_viewer.py"), "--plans", str(obs_routed), "--out", str(obs_html)],
        0,
    )
    assert obs_html.exists() and "VHV" in obs_html.read_text(encoding="utf-8")

    # 9zzu. v8.9: pcb_pour_and_conn_audit.py (4L PASS/FAIL, 2L PASS/FAIL + RF keepout intrusion — 160 CLI subcommands!)
    snap_4l_ok = tmp / "snap_4l_ok.json"
    snap_4l_ok.write_text(json.dumps({
        "board": {"layers": 4, "width_mm": 60, "height_mm": 40},
        "ratlines": 0,
        "expected_nets": ["GND", "5V", "3V3", "I2C_SDA"],
        "tracks": [
            {"layer": 1, "net": "3V3"}, {"layer": 1, "net": "I2C_SDA"}, {"layer": 2, "net": "3V3"},
        ],
        "vias": [{"net": "GND"}, {"net": "GND"}, {"net": "GND"}, {"net": "5V"}],
        "pours": [
            {"layer": 15, "net": "GND", "name": "In1_GND", "inset_mm": 0.5, "rebuilt": True},
            {"layer": 16, "net": "5V",  "name": "In2_5V",  "inset_mm": 0.5, "rebuilt": True},
        ],
    }), encoding="utf-8")
    pour_md = tmp / "PCB_POUR_CONN_AUDIT.md"
    run_cmd(
        "pcb_pour_and_conn_audit.py PASS (4L board: 0 ratlines, In1 GND + In2 5V pours, 0 inner tracks, 3 GND vias)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_pour_and_conn_audit.py"), "--snapshot", str(snap_4l_ok), "--out-md", str(pour_md)],
        0,
    )
    assert pour_md.exists() and "PASS" in pour_md.read_text(encoding="utf-8")

    snap_4l_bad = tmp / "snap_4l_bad.json"
    snap_4l_bad.write_text(json.dumps({
        "board": {"layers": 4, "width_mm": 60, "height_mm": 40},
        "ratlines": 3,
        "tracks": [{"layer": 15, "net": "SPI_CLK"}],
        "vias": [],
        "pours": [],
    }), encoding="utf-8")
    run_cmd(
        "pcb_pour_and_conn_audit.py FAIL (4L board: 3 ratlines + missing In1/In2 pours + illegal inner signal track)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_pour_and_conn_audit.py"), "--snapshot", str(snap_4l_bad)],
        1,
    )

    snap_2l_ok = tmp / "snap_2l_ok.json"
    snap_2l_ok.write_text(json.dumps({
        "board": {"layers": 2, "width_mm": 50, "height_mm": 40},
        "ratlines": 0,
        "tracks": [{"layer": 1, "net": "3V3"}, {"layer": 2, "net": "TXD"}],
        "vias": [{"net": "GND"}, {"net": "GND"}, {"net": "GND"}],
        "pours": [{"layer": 2, "net": "GND", "name": "Bottom_GND", "inset_mm": 0.35, "rebuilt": True, "bbox_mm": {"x1": 0.35, "y1": 0.35, "x2": 49.65, "y2": 28.0}}],
        "rf_keepout": {"x1": 0, "y1": 30, "x2": 50, "y2": 40},
    }), encoding="utf-8")
    run_cmd(
        "pcb_pour_and_conn_audit.py PASS (2L board: Bottom GND pour clear of RF keepout + GND stitching vias)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_pour_and_conn_audit.py"), "--snapshot", str(snap_2l_ok)],
        0,
    )

    snap_2l_rf_bad = tmp / "snap_2l_rf_bad.json"
    snap_2l_rf_bad.write_text(json.dumps({
        "board": {"layers": 2, "width_mm": 50, "height_mm": 40},
        "ratlines": 0,
        "tracks": [{"layer": 1, "net": "3V3"}],
        "vias": [{"net": "GND"}],
        "pours": [{"layer": 2, "net": "GND", "name": "Bottom_GND", "inset_mm": 0.35, "rebuilt": True, "bbox_mm": {"x1": 0.35, "y1": 0.35, "x2": 49.65, "y2": 39.65}}],
        "rf_keepout": {"x1": 0, "y1": 30, "x2": 50, "y2": 40},
    }), encoding="utf-8")
    run_cmd(
        "pcb_pour_and_conn_audit.py FAIL (2L Bottom GND pour intrudes into RF antenna keepout zone)",
        [sys.executable, str(SCRIPTS_DIR / "pcb_pour_and_conn_audit.py"), "--snapshot", str(snap_2l_rf_bad)],
        1,
    )

    check_pcb_copper_geometry(tmp)

    # 9zzv. v10.0: live_eda_orchestrator, skill_router (find/suite), bom_auto_swap, spice_sim_runner & 3rd showcase
    live_md = tmp / "LIVE_RUN_PLAN.md"
    run_cmd(
        "live_eda_orchestrator.py --dry-run PASS (full sch+pcb self-healing DAG plan)",
        [sys.executable, str(SCRIPTS_DIR / "live_eda_orchestrator.py"), "--stage", "all", "--spec", str(ex_spec), "--sch-plan", str(ex_p1_plan), "--dry-run", "--out-report", str(live_md)],
        0,
    )
    live_plan = live_md.read_text(encoding="utf-8")
    assert all(marker in live_plan for marker in ("pcb:route_preflight", "pcb:autoroute", "audit_pcb_rules.js"))
    assert "create_pcb_outline.js" not in live_plan and "pcb_pour_planes.js" not in live_plan

    pulse = SKILL_DIR / "examples/pulselab"
    output = tmp / "layout-report.html"
    comparison = [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "layout-compare", "compare",
                  "--baseline", str(pulse / "A-auto-far.json"),
                  "--candidate", str(pulse / "B-auto-near.json"), str(pulse / "C-critical.json"),
                  "--net", str(pulse / "PulseLab.net"), "--json", "--policy"]
    result = run_cmd("layout-compare PASS (real placements, routing, pad map and constraints)",
                     [*comparison, str(pulse / "policy.json"), "--out-html", str(output)])
    report = json.loads(result.stdout)
    assert report["selected"] == 2 and report["decisiveMetric"] == "length:TIME"
    assert report["ranking"] == [2, 1] and "C-critical.json" in output.read_text(encoding="utf-8")
    policy = report["policy"]
    strict = tmp / "tight.json"
    for limit, expected, rc in [(1, 1, 0), (0, None, 1)]:
        policy["max"]["vias"] = limit
        strict.write_text(json.dumps(policy), encoding="utf-8")
        result = run_cmd(f"layout-compare (same snapshots, allowed vias {limit})", [*comparison, str(strict)], rc)
        assert json.loads(result.stdout)["selected"] == expected

    trial = [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "trace-trial"]
    trace_input = ["--snapshot", str(pulse / "B-auto-near.json"), "--net", str(pulse / "PulseLab.net"), "--json"]
    result = run_cmd("trace-trial scan (check both straight-line crossings and detours)",
                     [*trial, "scan", *trace_input])
    shortlist = json.loads(result.stdout)
    assert shortlist["checkedPairs"] == 42 and shortlist["candidates"][0]["net"] == "V3V3"
    result = run_cmd("trace-trial plan (a failed DRC can have zero ratlines)",
                     [*trial, "plan", *trace_input, "--pair", "U1.3/R3.1"])
    plans = json.loads(result.stdout)["plan"]["candidates"]
    assert len(plans) == 2 and all(p["crossings"][0]["net"] == "TIME" for p in plans)
    result = run_cmd("trace-trial measure (two nets linked by one series resistor)",
                     [*trial, "measure", *trace_input, "--pair", "U1.3/R3.1/R3.2/J1.3"])
    chain = json.loads(result.stdout)["measured"]
    assert len(chain["legs"]) == 2 and abs(chain["lengthMm"] - 22.748668) < 1e-6
    result = run_cmd("layout-compare paths (two actual shortcuts, identical objectives)",
                     [*comparison[:4], "--baseline", str(pulse / "B-auto-near.json"), "--candidate",
                      str(pulse / "D-diagonal-first.json"), str(pulse / "E-diagonal-last.json"),
                      "--policy", str(pulse / "shorten-policy.json"), "--json", "--net", str(pulse / "PulseLab.net")])
    local = json.loads(result.stdout)
    assert local["ranking"] == [1, 2, 0] and local["results"][1]["delta"]["path:U1.8/C3.1"] == -1.696571

    plane = [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "plane-trial"]
    samples = pulse / "plane"
    for action, example, status in (("scan", "mixed", 0), ("plan", "notch", 0),
                                    ("check", "edge", 1), ("check", "bridge", 0)):
        limits = (["--reference", "GND", "--terminal-mm", "1.5", "--margin-mm", "0.1"]
                  if action == "scan" else ["--policy", str(samples / "policy.json")])
        result = run_cmd(f"plane-trial {action} ({example})",
                         [*plane, action, "--snapshot", str(samples / (example + ".json")),
                          "--gerber", str(samples / (example + ".layers.zip")),
                          "--net", str(pulse / "PulseLab.net"), "--json", *limits], status)
        screen = json.loads(result.stdout)
        if example == "mixed":
            assert screen["checkedPairs"] == 22 and screen["unresolvedPairs"] == 5
        elif example == "notch":
            assert screen["baseline"]["gapMm"] == 1.9812
            assert [row["name"] for row in screen["shortlist"]] == ["bend-03", "bend-04"]
        elif example == "edge":
            assert screen["baseline"]["blocked"] == ["edge"] and screen["baseline"]["gapMm"] == 0
        else:
            assert screen["baseline"]["eligible"] and screen["baseline"]["rawGapMm"] > 1

    pair_tool = [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "pair-trial"]
    pair_lab = pulse.parent / "pairlab"
    for action, example, status in (("list", "wide", 0), ("plan", "wide", 0),
                                    ("check", "fast10", 1), ("check", "tuned", 0),
                                    ("compare", "nearLong", 0)):
        cmd = [*pair_tool, action, "--snapshot", str(pair_lab / (example + ".json")),
               "--net", str(pair_lab / "PairLab.net"), "--json"]
        if action != "list":
            policy_name = "watch.json" if action == "compare" else "policy.json"
            cmd.extend(["--gerber", str(pair_lab / (example + ".layers.zip")),
                        "--policy", str(pair_lab / policy_name)])
        if action == "compare":
            for name in ("nearSplit", "nearShort"):
                cmd.extend(["--candidate", str(pair_lab / (name + ".json")),
                            str(pair_lab / (name + ".layers.zip"))])
        measured = json.loads(run_cmd(f"pair-trial {action} ({example})", cmd, status).stdout)
        if action == "list":
            assert [row["pair"] for row in measured["pairs"]] == ["PAIR_A", "PAIR_B"]
        elif action == "plan":
            assert measured["registration"]["thermalAnchors"] == 4
            assert [row["name"] for row in measured["shortlist"]] == ["pair-02", "pair-03"]
        elif action == "compare":
            assert measured["selectedFile"] == "nearShort"
            assert measured["positions"][0]["blocked"] == ["negative.parallelTotal"]
        elif example == "fast10":
            assert measured["baseline"]["localSkewMm"] is None and "axis" in measured["baseline"]["blocked"]
        else:
            assert measured["baseline"]["eligible"] and measured["baseline"]["localSkewMm"] < 1e-8

    loop = SKILL_DIR / "examples" / "looplab"

    def loop_case(command, title, options, status=0):
        result = run_cmd(
            f"{command} {title}",
            [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), command,
             *map(str, options), "--json"], status,
        )
        value = json.loads(result.stdout)
        assert value["ok"] is (status == 0)
        return value

    net = ["--net", loop / "LoopLab.net"]
    for example, status in (("large-left", 0), ("large", 1)):
        result = loop_case("gerber-diff", f"re-export {example} (active apertures)",
                           ["--jlceda-reexport", "--before", loop / (example + ".layers.zip"),
                            "--after", loop / "large-reexport.layers.zip"], status)
        assert result["identicalBytes"] is False and len(result["changed"]) == (3 if status else 0)
    snapshot = ["--snapshot", loop / "far.json"]
    pairs = loop_case("bypass-trial", "list PASS (independent pins)",
                      ["list", *net, *snapshot, "--rail", "V3V3", "--reference", "GND"])
    assert not pairs["ambiguous"] and pairs["devices"][0]["power"] == ["U1.5"]
    for action, example, status in (("check", "far", 1), ("check", "left", 0), ("plan", "far", 0)):
        value = loop_case(
            "bypass-trial", f"{action} {example} (local power and return)",
            [action, *net, "--snapshot", loop / (example + ".json"), "--policy", loop / "policy.json",
             "--gerber", loop / (example + ".layers.zip")], status,
        )
        if action == "plan":
            assert value["screened"] == 43
            assert [x["name"] for x in value["shortlist"]] == ["cap-03", "cap-01"]
        else:
            assert value["baseline"]["totalMm"] == (12.19633229 if status else 6.71354254)
    for example, status in (("early", 1), ("far", 0)):
        result = loop_case("bypass-trial", f"legend {example} (top silk)",
                           ["legend", "--gerber", loop / (example + ".layers.zip"),
                            "--min-text-gap-mm", "0.2"], status)
        assert result["legend"]["clear"] is (status == 0)
    for example, profile, count, status in (("far", "small", 56, 1), ("large-left", "large", 54, 0)):
        result = loop_case("bypass-trial", f"print {example} (actual ink height)",
                           ["legend", "--gerber", loop / (example + ".layers.zip"),
                            "--min-text-gap-mm", "0.2", "--print-profile", loop / f"print-{profile}.json"], status)
        assert result["legend"]["clear"] and result["lettering"]["measuredMarks"] == count
        assert result["lettering"]["flaggedMarks"] == (count if status else 0)
    marked = loop_case(
        "bypass-trial", "compare PASS (shorter supply loses on printed clearance)",
        ["compare", *net, "--policy", loop / "power-first.json",
         "--snapshot", loop / "marked.json", "--gerber", loop / "marked.layers.zip",
         "--candidate", loop / "marked-right.json", loop / "marked-right.layers.zip",
         "--candidate", loop / "marked-left.json", loop / "marked-left.layers.zip"],
    )
    assert marked["selectedFile"] == "marked-left" and marked["positions"][0]["failures"] == ["minTextGapMm"]
    for before, after, loss in (("junction", "junction-after", 32.98952), ("staged", "far", 0)):
        result = loop_case("layout-compare", f"reopen {before} (trace intervals)",
                           ["reopen", *net, "--before", loop / (before + "-before.json"),
                            "--after", loop / (after + ".json")], int(loss > 0))
        assert result["missingMm"] == loss and result["addedMm"] == 0

    link = SKILL_DIR / "examples" / "serieslab"
    verified = ["--net", link / "SeriesLab.net"]
    for policy, winner in (("policy", "near"), ("priority-only", "spaced"), ("balanced", "middle")):
        result = loop_case("series-trial", f"{policy} (same total, different source lengths)", [
            "compare", *verified, "--policy", link / (policy + ".json"),
            "--snapshot", link / "far.json", "--gerber", link / "far.layers.zip",
            "--candidate", link / "spaced.json", link / "spaced.layers.zip",
            "--candidate", link / "middle.json", link / "middle.layers.zip",
            "--candidate", link / "near.json", link / "near.layers.zip",
        ])
        assert result["selectedFile"] == winner
        assert all(row["totalMm"] == result["baseline"]["totalMm"] for row in result["positions"])
    result = loop_case("series-trial", "inline or dogleg (same main path)", [
        "path", *verified, "--snapshot", link / "inline.json", link / "dogleg.json",
        "--pair", "J1.2/U1.2", "--max-stub-mm", "2",
    ], 1)
    direct, bend = result["items"]
    assert direct["route"]["inlinePads"] == ["R1.1"] and direct["route"]["stubCount"] == 0
    assert bend["failures"] == ["maxStubMm"] and bend["route"]["branchPads"] == ["R1.1"]
    result = loop_case("series-trial", "short versus long neck", [
        "path", *verified, "--snapshot", link / "neck20.json", link / "neck120.json",
        "--pair", "U1.4/R2.1/R2.2/U2.2", "--window", link / "width.json",
    ], 1)
    assert [r["width"]["totalMm"] for r in result["items"]] == [0.508, 3.048]
    result = loop_case("series-trial", "bounded width repair", [
        "plan", *verified, "--snapshot", link / "neck120.json", "--gerber", link / "neck120.layers.zip",
        "--policy", link / "repair-width.json",
    ])
    assert result["shortlist"] and result["positions"][0]["width"]["totalMm"] == 0
    assert len(result["shortlist"][0]["merge"]["remove"]) == 3
    result = loop_case("series-trial", "reopened 10 mil and stepped 9.5 mil", [
        "path", *verified, "--snapshot", link / "widened.json", link / "step95.json",
        "--pair", "U1.4/R2.1/R2.2/U2.2", "--window", link / "width.json",
    ])
    assert all(item["width"]["totalMm"] == 0 for item in result["items"])
    result = loop_case("series-trial", "independent JLCEDA IPC export", [
        "path", *verified, "--snapshot", link / "near.json", "--gerber", link / "near.layers.zip",
        "--reference", "GND", "--pair", "U1.4/R2.1/R2.2/U2.2", "--ipc", link / "near.ipc",
    ])
    witness = result["items"][0]["ipc"]
    assert [witness[k] for k in ("pads", "noConnects", "vias", "tracks")] == [24, 2, 2, 34]
    result = loop_case("series-trial", "combined inline and near-source control", [
        "path", *verified, "--snapshot", link / "combined.json", "--gerber", link / "combined.layers.zip",
        "--reference", "GND", "--pair", "J1.2/U1.2", "--ipc", link / "combined.ipc", "--max-stub-mm", "0",
    ])
    assert result["items"][0]["ipc"]["tracks"] == 33 and result["items"][0]["route"]["inlinePads"] == ["R1.1"]
    assert result["items"][0]["registration"]["topTracks"] == 33
    group = ["near", "inline", "combined"]
    result = loop_case("series-trial", "same-board intersection of both path requirements", [
        "screen", *verified, "--snapshot", *(link / (name + ".json") for name in group),
        "--gerber", *(link / (name + ".layers.zip") for name in group),
        "--reference", "GND", "--requirements", link / "requirements.json",
    ])
    assert result["matched"] == ["combined"] and len(result["candidates"]) == 3
    result = loop_case("layout-compare", "unchanged on native reread", [
        "reopen", *verified, "--before", link / "inline-before.json", "--after", link / "inline.json",
    ])
    assert not result.get("subgridChanges")

    run_cmd(
        "skill_router.py find PASS (Chinese LDO thermal symptom routes to reg-calc/thermal)",
        [sys.executable, str(SCRIPTS_DIR / "skill_router.py"), "find", "LDO发烫"],
        0,
    )
    study = run_cmd(
        "lanqiao PASS (17P calibrated thresholds and timed alerts)",
        [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "lanqiao", "--replay",
         str(SKILL_DIR / "examples/lanqiao/17P.json"), "--json"],
    )
    assert json.loads(study.stdout)["trace"]["matched"] is True
    lesson = run_cmd(
        "lanqiao PASS (transfer threshold rules without mixing sessions)",
        [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), "lanqiao", "--paper", "15P",
         "--tips", "09", "--json"],
    )
    selected = json.loads(lesson.stdout)
    assert [p["id"] for p in selected["papers"]] == ["15P2"]
    assert selected["techniques"][0]["examples"][0]["pages"] == "4"
    run_cmd(
        "skill_router.py suite PASS (--profile power on examples/esp32-s3-epaper)",
        [sys.executable, str(SCRIPTS_DIR / "skill_router.py"), "suite", "--profile", "power", "--spec", str(ex_spec)],
        0,
    )
    run_cmd(
        "skill_router.py suite PASS (--profile sch on examples/esp32-s3-epaper P1)",
        [sys.executable, str(SCRIPTS_DIR / "skill_router.py"), "suite", "--profile", "sch", "--plans", str(ex_p1_plan)],
        0,
    )

    swapped_p = tmp / "P1_swapped.json"
    run_cmd(
        "bom_auto_swap.py PASS (pin-compatible SOT-23-5 LDO swap C82942 -> C15651)",
        [sys.executable, str(SCRIPTS_DIR / "bom_auto_swap.py"), "--plan", str(ex_p1_plan), "--from-lcsc", "C82942", "--to-lcsc", "C15651", "--out-plan", str(swapped_p)],
        0,
    )
    assert swapped_p.exists() and "C15651" in swapped_p.read_text(encoding="utf-8")
    run_cmd(
        "bom_auto_swap.py FAIL (rejects incompatible swap from SOT-23-5 LDO C82942 to 0402 resistor C25744)",
        [sys.executable, str(SCRIPTS_DIR / "bom_auto_swap.py"), "--plan", str(ex_p1_plan), "--from-lcsc", "C82942", "--to-lcsc", "C25744"],
        1,
    )

    rc_cir = tmp / "rc_tb.cir"
    run_cmd(
        "spice_sim_runner.py rc-sim PASS (1k + 0.1uF settles in 0.46ms < 1.0ms & emits .cir)",
        [sys.executable, str(SCRIPTS_DIR / "spice_sim_runner.py"), "rc-sim", "--r-ohm", "1000", "--c-uf", "0.1", "--max-settle-ms", "1.0", "--out-cir", str(rc_cir)],
        0,
    )
    run_cmd(
        "spice_sim_runner.py check-cir PASS (validates generated SPICE .cir netlist)",
        [sys.executable, str(SCRIPTS_DIR / "spice_sim_runner.py"), "check-cir", "--cir", str(rc_cir)],
        0,
    )
    run_cmd(
        "spice_sim_runner.py rc-sim FAIL (100k + 1uF settles in 460ms > 10ms limit)",
        [sys.executable, str(SCRIPTS_DIR / "spice_sim_runner.py"), "rc-sim", "--r-ohm", "100000", "--c-uf", "1.0", "--max-settle-ms", "10.0"],
        1,
    )
    run_cmd(
        "project_audit.py PASS on 3rd showcase examples/industrial-2l-rs485-opto (Grade A+)",
        [sys.executable, str(SCRIPTS_DIR / "project_audit.py"), "--project-dir", str(SKILL_DIR / "examples" / "industrial-2l-rs485-opto"), "--min-score", "95"],
        0,
    )

    # 9zzw. v10.1: eprj3_inspector.py (inspect PASS/FAIL, bootstrap workspace & diff)
    eprj_v1 = tmp / "demo_v1.eprj3"
    with zipfile.ZipFile(eprj_v1, "w") as zf:
        zf.writestr("project.json", json.dumps({"friendlyName": "Demo_Board_V1", "uuid": "proj-1"}))
        zf.writestr("SHEET/P1.esch", '["ATTR","Designator","U1"]\n["ATTR","Supplier Part","C82942"]\n["ATTR","Designator","R1"]\n["ATTR","Supplier Part","C25744"]\n')
        zf.writestr("PCB/PCB1.epcb", '{"board":"PCB1"}')
        zf.writestr("SYMBOL/U1.esym", "{}")
        zf.writestr("FOOTPRINT/SOT23.efoo", "{}")

    eprj_v2 = tmp / "demo_v2.eprj3"
    with zipfile.ZipFile(eprj_v2, "w") as zf:
        zf.writestr("project.json", json.dumps({"friendlyName": "Demo_Board_V2", "uuid": "proj-1"}))
        zf.writestr("SHEET/P1.esch", '["ATTR","Designator","U1"]\n["ATTR","Supplier Part","C236551"]\n["ATTR","Designator","R1"]\n["ATTR","Supplier Part","C25744"]\n["ATTR","Designator","C1"]\n["ATTR","Supplier Part","C307331"]\n')
        zf.writestr("PCB/PCB1.epcb", '{"board":"PCB1"}')

    eprj_md = tmp / "EPRJ3_INSPECT.md"
    run_cmd(
        "eprj3_inspector.py inspect PASS (parses .eprj3 sheets, pcbs, symbols, designators & LCSC IDs)",
        [sys.executable, str(SCRIPTS_DIR / "eprj3_inspector.py"), "inspect", "--file", str(eprj_v1), "--out-md", str(eprj_md)],
        0,
    )
    assert eprj_md.exists() and "Demo_Board_V1" in eprj_md.read_text(encoding="utf-8")

    bad_eprj = tmp / "corrupt.eprj3"
    bad_eprj.write_text("NOT_A_ZIP_ARCHIVE", encoding="utf-8")
    run_cmd(
        "eprj3_inspector.py inspect FAIL (rejects non-ZIP corrupted .eprj3 file)",
        [sys.executable, str(SCRIPTS_DIR / "eprj3_inspector.py"), "inspect", "--file", str(bad_eprj)],
        1,
    )

    boot_dir = tmp / "eprj3_boot"
    run_cmd(
        "eprj3_inspector.py bootstrap PASS (initializes design_spec.json, eprj3_bom.csv & START_CLI_WORKFLOW.md)",
        [sys.executable, str(SCRIPTS_DIR / "eprj3_inspector.py"), "bootstrap", "--file", str(eprj_v1), "--out-dir", str(boot_dir)],
        0,
    )
    assert (boot_dir / "design_spec.json").exists() and (boot_dir / "eprj3_bom.csv").exists() and (boot_dir / "START_CLI_WORKFLOW.md").exists()

    eprj_diff_md = tmp / "EPRJ3_DIFF.md"
    run_cmd(
        "eprj3_inspector.py diff PASS (detects LCSC swap C82942->C236551 & added C1/C307331)",
        [sys.executable, str(SCRIPTS_DIR / "eprj3_inspector.py"), "diff", "--before", str(eprj_v1), "--after", str(eprj_v2), "--out-md", str(eprj_diff_md)],
        0,
    )
    assert eprj_diff_md.exists() and "C236551" in eprj_diff_md.read_text(encoding="utf-8")

    # 9zzx. v10.2: jlc_workbench_bridge.py (.eext pack + queue add/list/resolve + live CORS HTTP bridge)
    eext_out = tmp / "jlc_agent_workbench.eext"
    run_cmd(
        "jlc_workbench_bridge.py pack PASS (builds valid JLCEDA Pro .eext extension archive)",
        [sys.executable, str(SCRIPTS_DIR / "jlc_workbench_bridge.py"), "pack", "--out", str(eext_out)],
        0,
    )
    with zipfile.ZipFile(eext_out, "r") as zf:
        znames = set(zf.namelist())
        assert {"extension.json", "dist/index.js", "iframe/index.html", "images/logo.png"}.issubset(znames)
        assert zf.read("images/logo.png").startswith(b"\x89PNG\r\n\x1a\n")

    sug_q = tmp / "eda_workbench_queue.json"
    run_cmd(
        "jlc_workbench_bridge.py add PASS (queues user modification suggestion SUG-1)",
        [sys.executable, str(SCRIPTS_DIR / "jlc_workbench_bridge.py"), "add", "--queue", str(sug_q), "--scope", "eco", "--target", "U1", "--text", "Swap U1 to RT9193"],
        0,
    )
    run_cmd(
        "jlc_workbench_bridge.py resolve PASS (marks SUG-1 applied with Agent reply)",
        [sys.executable, str(SCRIPTS_DIR / "jlc_workbench_bridge.py"), "resolve", "--queue", str(sug_q), "--id", "SUG-1", "--status", "applied", "--reply", "Swapped U1 C82942->C236551"],
        0,
    )
    run_cmd(
        "jlc_workbench_bridge.py live HTTP/1.1+TCP_NODELAY+SSE-delta+ETag+gzip bridge smoke PASS",
        [
            sys.executable, "-c",
            "import sys, threading, json, gzip, urllib.request, urllib.error\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, r'" + str(SCRIPTS_DIR) + "')\n"
            "import jlc_workbench_bridge as jb\n"
            "q = Path(r'" + str(tmp / 'http_q.json') + "')\n"
            "srv = jb.FastBridgeServer(('127.0.0.1', 0), jb.make_bridge_handler(q, 'http://127.0.0.1'))\n"
            "port = srv.server_address[1]\n"
            "threading.Thread(target=srv.serve_forever, daemon=True).start()\n"
            "h_req = urllib.request.Request(f'http://127.0.0.1:{port}/', headers={'Accept-Encoding':'gzip'})\n"
            "h_resp = urllib.request.urlopen(h_req, timeout=5); assert h_resp.headers.get('Content-Encoding')=='gzip'\n"
            "assert 'AI' in gzip.decompress(h_resp.read()).decode('utf-8')\n"
            "for i in range(6):\n"
            "    req = urllib.request.Request(f'http://127.0.0.1:{port}/api/suggestions', data=json.dumps({'scope':'pcb','priority':'high' if i==0 else 'normal','target':f'R{i}','text':f'Repour 4L GND segment {i} with RF antenna keepout clearance'}).encode(), headers={'Content-Type':'application/json'})\n"
            "    r1 = json.loads(urllib.request.urlopen(req, timeout=5).read().decode()); assert r1['ok'] and r1['rev']==i+1\n"
            "g_req = urllib.request.Request(f'http://127.0.0.1:{port}/api/suggestions?pending=1', headers={'Accept-Encoding':'gzip'})\n"
            "g_resp = urllib.request.urlopen(g_req, timeout=5)\n"
            "assert g_resp.headers.get('Content-Encoding')=='gzip'\n"
            "etag = g_resp.headers.get('ETag'); r2 = json.loads(gzip.decompress(g_resp.read()).decode()); assert r2['count']==6 and etag=='\"rev-6\"' and r2['suggestions'][0]['priority']=='high'\n"
            "g_hit = urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{port}/api/suggestions?pending=1', headers={'Accept-Encoding':'gzip'}), timeout=5)\n"
            "assert g_hit.headers.get('X-Cache')=='HIT'; g_hit.read()\n"
            "lim_r = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{port}/api/suggestions?limit=2', timeout=5).read().decode())\n"
            "assert lim_r['count']==2 and lim_r['total']==6\n"
            "try:\n"
            "    urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{port}/api/suggestions', headers={'If-None-Match':etag}), timeout=5)\n"
            "    raise AssertionError('expected 304')\n"
            "except urllib.error.HTTPError as e:\n"
            "    assert e.code==304\n"
            "r2b = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{port}/api/suggestions?since_rev=6', timeout=5).read().decode()); assert r2b.get('unchanged') is True\n"
            "sse_resp = urllib.request.urlopen(f'http://127.0.0.1:{port}/api/events', timeout=5)\n"
            "l1 = sse_resp.readline().decode(); l2 = sse_resp.readline().decode(); sse_resp.readline()\n"
            "assert 'event: queue' in l1 and 'SUG-1' in l2\n"
            "req3 = urllib.request.Request(f'http://127.0.0.1:{port}/api/resolve', data=json.dumps({'id':'SUG-1','status':'applied','reply':'Repoured'}).encode(), headers={'Content-Type':'application/json'})\n"
            "r3 = json.loads(urllib.request.urlopen(req3, timeout=5).read().decode()); assert r3['ok'] and r3['suggestion']['status']=='applied' and r3['rev']==7\n"
            "d1 = sse_resp.readline().decode(); d2 = sse_resp.readline().decode(); sse_resp.readline()\n"
            "assert 'event: delta' in d1 and '\"op\":\"resolve\"' in d2 and 'Repoured' in d2\n"
            "req4 = urllib.request.Request(f'http://127.0.0.1:{port}/api/delete', data=json.dumps({'id':'SUG-2'}).encode(), headers={'Content-Type':'application/json'})\n"
            "r4 = json.loads(urllib.request.urlopen(req4, timeout=5).read().decode()); assert r4['ok'] and r4['deleted']=='SUG-2' and r4['rev']==8\n"
            "d3 = sse_resp.readline().decode(); d4 = sse_resp.readline().decode(); sse_resp.close()\n"
            "assert 'event: delta' in d3 and '\"op\":\"delete\"' in d4 and 'SUG-2' in d4\n"
            "req5 = urllib.request.Request(f'http://127.0.0.1:{port}/api/suggestions', data=json.dumps({'scope':'eco','priority':'urgent','text':'After delete monotonic ID'}).encode(), headers={'Content-Type':'application/json'})\n"
            "r5 = json.loads(urllib.request.urlopen(req5, timeout=5).read().decode()); assert r5['suggestion']['id']=='SUG-7'\n"
            "req6 = urllib.request.Request(f'http://127.0.0.1:{port}/api/clear', data=json.dumps({'status':'resolved'}).encode(), headers={'Content-Type':'application/json'})\n"
            "r6 = json.loads(urllib.request.urlopen(req6, timeout=5).read().decode()); assert r6['ok'] and r6['removed']==1\n"
            "srv.shutdown(); srv.server_close(); print('JLC_BRIDGE_HTTP_SSE_DELTA_OK')\n",
        ],
        0,
    )

    # 10. bom_optimizer.py (offline stock-json) & release_pack.py (pack + verify PASS + tamper FAIL)
    mock_stock = tmp / "mock_stock.json"
    mock_stock.write_text(json.dumps({
        "ok": True, "singleBoardBomUsd": 10.0, "basicPartTypes": 2, "extendedPartTypes": 2,
        "items": [
            {"code": "C25744", "qty": 5, "stock": 100000, "libraryType": "base", "model": "10K", "package": "0402", "status": "OK", "lineCostUsd": 0.01},
            {"code": "C3001172", "qty": 1, "stock": 5000, "libraryType": "expand", "model": "CH32V203", "package": "LQFP-48", "status": "OK", "lineCostUsd": 1.0},
        ],
    }), encoding="utf-8")
    run_cmd(
        "bom_optimizer.py offline cost-curve PASS",
        [sys.executable, str(SCRIPTS_DIR / "bom_optimizer.py"), "--stock-json", str(mock_stock), "--boards", "5"],
        0,
    )

    rel_zip = tmp / "demo_v1.0.0_release.zip"
    run_cmd(
        "release_pack.py pack",
        [
            sys.executable, str(SCRIPTS_DIR / "release_pack.py"), "pack",
            "--name", "demo-board", "--rev", "1.0.0", "--out", str(rel_zip),
            "--files", str(g_ok), str(bom_ok), str(lock_p), str(fab_md), str(fab_html),
            "--dirs", str(tmp / "gate_jlc"),
        ],
        0,
    )
    run_cmd(
        "release_pack.py verify PASS",
        [sys.executable, str(SCRIPTS_DIR / "release_pack.py"), "verify", "--archive", str(rel_zip)],
        0,
    )
    # Tamper with one file in a copy of the archive -> must FAIL SHA-256 check
    tampered_zip = tmp / "tampered.zip"
    with zipfile.ZipFile(rel_zip, "r") as zin, zipfile.ZipFile(tampered_zip, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename.endswith("fab_report.md"):
                data += b"\nTAMPERED\n"
            zout.writestr(info, data)
    run_cmd(
        "release_pack.py verify FAIL (SHA-256 tamper detected)",
        [sys.executable, str(SCRIPTS_DIR / "release_pack.py"), "verify", "--archive", str(tampered_zip)],
        1,
    )

    bundle = tmp / "bundle.json"
    bundle.write_text(
        json.dumps({"value": {"files": {"a.bin": {"encoding": "base64", "data": base64.b64encode(b"OK").decode()}}}}),
        encoding="utf-8",
    )
    run_cmd(
        "run_gate.py --unpack-bundle",
        [sys.executable, str(SCRIPTS_DIR / "run_gate.py"), "--unpack-bundle", str(bundle), "--out-dir", str(tmp / "out")],
        0,
    )
    assert (tmp / "out" / "a.bin").read_bytes() == b"OK"


def run_online_suite() -> None:
    run_cmd(
        "jlc_stock_check.py LIVE strict-stock PASS (Basic passives)",
        [sys.executable, str(SCRIPTS_DIR / "jlc_stock_check.py"), "--parts", "C25744:5", "C307331:10", "--strict-stock"],
        0,
    )
    run_cmd(
        "jlc_stock_check.py LIVE --search Basic resistors",
        [sys.executable, str(SCRIPTS_DIR / "jlc_stock_check.py"), "--search", "10k 0402", "--basic-only", "--limit", "3"],
        0,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Self-test suite for eda-concept-to-fab skill")
    ap.add_argument("--online", action="store_true", help="Also test live JLCPCB SMT API queries")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory(prefix="eda_skill_test_") as td:
        tmp = Path(td)
        check_docs_and_js(tmp)
        run_offline_suite(tmp)
    if args.online:
        run_online_suite()
    print("=== ALL SKILL SELF-TESTS PASSED ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
