#!/usr/bin/env python3
"""
run_gate.py - Unified closed-loop verification gate for both Mode A (Concept-to-Fab)
and Mode B (Incremental ECO) in `eda-concept-to-fab`.

Orchestrates up to 5 auditors in one shot, auto-wiring locked parameters from
design_lock.json / design_spec.json, and optionally emits a pre-filled eco_report.md:
  1. spec_budget_audit.py  (power tree, LDO thermal, crystal C_L, 5V tolerance, ECO metric delta)
  2. jlc_stock_check.py    (live JLC SMT stock, Basic/Extended, BOM cost & ECO BOM delta)
  3. netlist_audit.py      (0 single-pin nets, required buses, ECO before/after diff & locked-net guard)
  4. lock_diff_guard.py    (outline, stackup, inner planes, locked component coords, locked nets, budgets)
  5. gerber_dfm_audit.py   (Gerber layers + GKO board size + DRL min drill + BOM LCSC + PnP overlaps)

Also provides `--unpack-bundle <fab_bundle.json> --out-dir <dir>` to decode the JSON
returned by `scripts/eda/export_fab_bundle.js` directly to disk.
"""
from __future__ import annotations

import argparse
import base64
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent


def _run_py(script_name: str, extra_args: list[str]) -> tuple[int, dict]:
    cmd = [sys.executable, str(SCRIPTS_DIR / script_name), *extra_args, "--json"]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict) and not isinstance(data.get("ok"), bool) and isinstance(data.get("passed"), bool):
        data["ok"] = data["passed"]
    if not isinstance(data, dict) or not isinstance(data.get("ok"), bool):
        detail = proc.stderr.strip().splitlines()
        reason = detail[-1] if detail else "expected a JSON report with a boolean ok field"
        data = {"ok": False, "failures": [f"{script_name}: {reason}"]}
    if proc.returncode or not data["ok"]:
        data["ok"] = False
        if not (data.get("failures") or data.get("violations")):
            data["failures"] = [data.get("error") or f"{script_name} reported failure (exit {proc.returncode})"]
        return proc.returncode or 1, data
    return 0, data


def unpack_bundle(bundle_path: Path, out_dir: Path) -> int:
    raw = json.loads(bundle_path.read_text(encoding="utf-8-sig"))
    payload = raw.get("value") if isinstance(raw, dict) and "value" in raw else raw
    files = (payload or {}).get("files") or {}
    if not files:
        print(f"[FAIL] No 'files' map found in {bundle_path}")
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)
    for fname, meta in files.items():
        dest = out_dir / Path(fname).name
        enc = (meta.get("encoding") or "utf8").lower()
        data = meta.get("data") or ""
        if enc == "base64":
            dest.write_bytes(base64.b64decode(data))
        else:
            dest.write_text(data, encoding="utf-8")
        print(f"Wrote {dest} ({dest.stat().st_size} B)")
    if payload.get("orderUrl"):
        print(f"Order URL: {payload['orderUrl']}")
    return 0


def render_report_markdown(gate_report: dict, title: str) -> str:
    today = datetime.date.today().isoformat()
    mode = gate_report.get("mode", "fab").upper()
    gates = gate_report["gates"]
    header_title = (
        f"# ECO Closed-Loop Verification Report — {title}"
        if mode == "ECO"
        else f"# Manufacturing Readiness & Verification Report — {title}"
    )
    sc = gate_report.get("readinessScore") or {}
    score_line = (
        f"- **Hardware Readiness Score**: **{sc.get('totalScore')}/{sc.get('maxScore')} (Grade {sc.get('grade')})** — {sc.get('verdict')}"
        if sc
        else ""
    )
    lines = [
        header_title,
        "",
        f"- **Date**: {today}",
        f"- **Mode**: `{mode}`",
        f"- **Overall Gate Result**: **{'PASS' if gate_report['ok'] else 'FAIL'}**",
        *([score_line] if score_line else []),
        "",
        "## 1. Closed-Loop Gate Scorecard",
        "",
        "| Gate | Status | Key Findings |",
        "| --- | --- | --- |",
    ]
    for gname, gdata in gates.items():
        status = "PASS" if gdata.get("ok") else "FAIL"
        fails = gdata.get("failures") or gdata.get("violations") or []
        warns = gdata.get("warnings") or []
        note = "; ".join(fails[:2]) if fails else (f"{len(warns)} warning(s): {warns[0]}" if warns else "Clean")
        lines.append(f"| `{gname}` | **{status}** | {note} |")

    # Netlist summary / ECO diff
    net_g = gates.get("netlist_audit") or {}
    if "ecoDiff" in net_g:
        d = net_g["ecoDiff"]
        lines.extend([
            "",
            "## 2. Netlist Diff Regression",
            "",
            f"- **Components**: total `{net_g.get('componentCount')}` | Added: `{d['addedComponents']}` | Removed: `{d['removedComponents']}` | Changed: `{d['changedComponents']}`",
            f"- **Nets**: total `{net_g.get('netCount')}` | Single-pin nets: `{net_g.get('singlePinNetCount')}`",
            f"- **Net Changes**: Added: `{d['addedNets']}` | Removed: `{d['removedNets']}` | Modified: `{list(d['modifiedNets'].keys())}`",
            f"- **Locked Net Violations**: `{d['lockedNetViolations']}`",
        ])
    elif net_g:
        lines.extend([
            "",
            "## 2. Netlist & Electrical Connectivity",
            "",
            f"- **Components**: `{net_g.get('componentCount')}` | **Nets**: `{net_g.get('netCount')}` | **Single-pin nets**: `{net_g.get('singlePinNetCount')}`",
        ])

    if net_g.get("singlePinNets"):
        lines.extend(["", "### Nets with fewer than two connected pins", ""])
        for item in net_g["singlePinNets"]:
            endpoints = ", ".join(item["pins"]) or "(no pins)"
            lines.append(f"- `{item['net']}` — `{endpoints}`")

    # Key electrical/thermal metrics (baseline or ECO delta)
    spec_g = gates.get("spec_budget_audit") or {}
    if "ecoMetricDelta" in spec_g:
        lines.extend([
            "",
            "## 3. Impacted Key Metrics Regression",
            "",
            "| Metric | Before | After | Delta |",
            "| --- | ---: | ---: | ---: |",
        ])
        for r in spec_g["ecoMetricDelta"]:
            d_s = f"{r['delta']:+.3g}" if isinstance(r.get("delta"), (int, float)) else "-"
            lines.append(f"| {r['metric']} | {r['before']} | {r['after']} | {d_s} |")
    elif spec_g.get("summary"):
        s = spec_g["summary"]
        lines.extend([
            "",
            "## 3. Electrical, Thermal & Budget Summary",
            "",
            f"- **Total Input Peak Current**: `{s.get('totalInputPeak_ma')} mA` (Protection hold: `{s.get('protectionHold_ma')} mA`, Headroom: `{s.get('fuseHeadroomPct')}%`)",
            f"- **Max LDO Junction Temp**: `{s.get('maxLdoTj_c')} °C`",
            f"- **Board Area / Stackup**: `{s.get('boardArea_cm2')} cm²` (`{s.get('copperLayers')}L`, Density: `{s.get('componentDensity_per_cm2')} parts/cm²`)",
        ])

    # BOM cost (baseline or ECO delta)
    jlc_g = gates.get("jlc_stock_check") or {}
    if "ecoBomDelta" in jlc_g:
        bd = jlc_g["ecoBomDelta"]
        lines.extend([
            "",
            "## 4. BOM Cost & Sourcing Delta",
            "",
            f"- **Single-Board BOM**: `${bd['beforeBomUsd']:.2f}` -> `${bd['afterBomUsd']:.2f}` (`{bd['deltaBomUsd']:+.2f}` USD)",
            f"- **Extended Feeder Fee**: `${bd['beforeExtendedFeeUsd']:.0f}` -> `${bd['afterExtendedFeeUsd']:.0f}` (`{bd['deltaExtendedFeeUsd']:+.0f}` USD)",
            f"- **Added LCSC Codes**: `{bd['addedCodes']}` | **Removed**: `{bd['removedCodes']}` | **Qty Changed**: `{bd['qtyChangedCodes']}`",
        ])
    elif jlc_g:
        lines.extend([
            "",
            "## 4. BOM Cost & JLC SMT Sourcing",
            "",
            f"- **Single-Board BOM**: `${jlc_g.get('singleBoardBomUsd', 0):.2f}` USD | **Basic**: `{jlc_g.get('basicPartTypes')}` | **Extended**: `{jlc_g.get('extendedPartTypes')}` (est. feeder fee `${jlc_g.get('estimatedExtendedFeeUsd', 0):.0f}`)",
        ])

    # Gerber DFM + JLC SMT Package
    gerb_g = gates.get("gerber_dfm_audit") or {}
    if gerb_g:
        gb = (gerb_g.get("gerber") or {}).get("gkoBbox") or {}
        drl = (gerb_g.get("gerber") or {}).get("drill") or {}
        pnp = gerb_g.get("pnp") or {}
        jpkg = gerb_g.get("jlcSmtPackage") or {}
        lines.extend([
            "",
            "## 5. Manufacturing & DFM Summary",
            "",
            f"- **Gerber**: `{gerb_g.get('expectedLayers')}L`, GKO `{gb.get('width_mm')}x{gb.get('height_mm')}mm`, min drill `{drl.get('minDrill_mm')}mm` ({drl.get('drillHits')} hits)",
            f"- **PnP**: `{pnp.get('pnpCount')}` placements (`{pnp.get('byLayer')}`), stacked overlaps: `{len(pnp.get('stackedOverlaps') or [])}`",
        ])
        if jpkg:
            lines.append(
                f"- **JLCPCB SMT Package**: `{jpkg.get('jlcBomCsv')}`, `{jpkg.get('jlcCplCsv')}`, `{jpkg.get('polarityChecklistMd')}` ({jpkg.get('polarityGroupCount')} orientation groups)"
            )

    rem = gate_report.get("remediationActions") or []
    if rem:
        lines.extend([
            "",
            "## 6. Automated Remediation Actions",
            "",
        ])
        for a in rem:
            lines.append(f"- **[{a['severity']} / `{a['gate']}`]** ({a['category']}): {a['action']}")

    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Unified closed-loop verification gate for eda-concept-to-fab")
    ap.add_argument("--unpack-bundle", type=Path, help="Decode export_fab_bundle.js JSON output to --out-dir and exit")
    ap.add_argument("--out-dir", type=Path, help="Output directory for --unpack-bundle")
    ap.add_argument("--mode", choices=["fab", "eco"], default="fab")
    ap.add_argument("--title", default="PCB Revision")
    ap.add_argument("--spec", type=Path)
    ap.add_argument("--before-spec", type=Path)
    ap.add_argument("--lock", type=Path)
    ap.add_argument("--snapshot", type=Path)
    ap.add_argument("--net", type=Path)
    ap.add_argument("--before-net", type=Path)
    ap.add_argument("--before-manifest", type=Path, help="Pre-ECO sch_manifest.json for Unique ID guard")
    ap.add_argument("--after-manifest", type=Path, help="Post-ECO sch_manifest.json for Unique ID guard")
    ap.add_argument("--allow-removed", nargs="*", default=[])
    ap.add_argument("--allow-replaced", nargs="*", default=[])
    ap.add_argument("--require-net", nargs="*", default=[])
    ap.add_argument("--gerber", type=Path)
    ap.add_argument("--bom", type=Path)
    ap.add_argument("--before-bom", type=Path)
    ap.add_argument("--pnp", type=Path)
    ap.add_argument("--images", nargs="*", type=Path, default=[], help="Rendered schematic/PCB PNGs for visual_png_audit.py")
    ap.add_argument("--layers", type=int, default=None)
    ap.add_argument("--boards", type=int, default=1)
    ap.add_argument("--strict-stock", action="store_true")
    ap.add_argument("--strict-warnings", action="store_true", help="Treat any gate warning as a blocking failure (production sign-off mode)")
    ap.add_argument("--skip-online-stock", action="store_true", help="Skip live JLC HTTP query (offline test mode)")
    ap.add_argument("--emit-jlc-dir", type=Path, help="Emit JLCPCB-ready JLC_BOM.csv, JLC_CPL.csv & SMT_POLARITY_CHECKLIST.md")
    ap.add_argument("--write-report", "--write-eco-report", dest="write_report", type=Path, help="Write pre-filled Markdown Fab/ECO report to this path")
    ap.add_argument("--write-html", type=Path, help="Write single-file interactive HTML5 review dashboard with SVG board map")
    ap.add_argument("--write-bringup", type=Path, help="Write tailored hardware lab bringup_checklist.md")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.unpack_bundle:
        if not args.out_dir:
            ap.error("--unpack-bundle requires --out-dir")
        return unpack_bundle(args.unpack_bundle, args.out_dir)

    if args.write_bringup and not args.net:
        ap.error("--write-bringup requires --net")
    if args.emit_jlc_dir:
        missing = [f"--{name}" for name in ("gerber", "bom", "pnp") if getattr(args, name) is None]
        if missing:
            ap.error("--emit-jlc-dir requires " + ", ".join(missing))

    lock_data = json.loads(args.lock.read_text(encoding="utf-8-sig")) if args.lock and args.lock.exists() else {}
    spec_data = json.loads(args.spec.read_text(encoding="utf-8-sig")) if args.spec and args.spec.exists() else {}

    layers = (
        args.layers
        or ((lock_data.get("stackup") or {}).get("copper_layers"))
        or ((spec_data.get("mechanical_and_stackup") or {}).get("copper_layers"))
        or 4
    )
    board_outline = lock_data.get("board_outline") or spec_data.get("mechanical_and_stackup") or {}
    width_mm = board_outline.get("width_mm")
    height_mm = board_outline.get("height_mm")
    max_bom_cost = (lock_data.get("budgets") or {}).get("max_bom_cost_usd") or (spec_data.get("cost_and_sourcing") or {}).get("target_single_board_bom_usd")
    locked_nets = lock_data.get("locked_nets") or []

    gates: dict[str, dict] = {}
    all_ok = True
    queried_bom_cost: float | None = None
    queried_before_bom_cost: float | None = None

    # 1. JLC SMT Stock & BOM Cost
    if args.bom and not args.skip_online_stock:
        j_args = ["--bom", str(args.bom), "--boards", str(args.boards)]
        if args.before_bom:
            j_args.extend(["--compare-before", str(args.before_bom)])
        if max_bom_cost is not None:
            j_args.extend(["--max-cost", str(max_bom_cost)])
        if args.strict_stock:
            j_args.append("--strict-stock")
        rc, rep = _run_py("jlc_stock_check.py", j_args)
        gates["jlc_stock_check"] = rep
        if rc != 0:
            all_ok = False
        if "singleBoardBomUsd" in rep:
            queried_bom_cost = float(rep["singleBoardBomUsd"])
        if "ecoBomDelta" in rep:
            queried_before_bom_cost = float(rep["ecoBomDelta"]["beforeBomUsd"])

    # 2. Gerber / BOM / PnP Geometric DFM
    part_count: int | None = None
    if args.gerber and args.bom and args.pnp:
        g_args = ["--gerber", str(args.gerber), "--bom", str(args.bom), "--pnp", str(args.pnp), "--layers", str(layers)]
        if width_mm is not None and height_mm is not None:
            g_args.extend(["--width-mm", str(width_mm), "--height-mm", str(height_mm)])
        if args.emit_jlc_dir:
            g_args.extend(["--emit-jlc-dir", str(args.emit_jlc_dir)])
        rc, rep = _run_py("gerber_dfm_audit.py", g_args)
        gates["gerber_dfm_audit"] = rep
        if rc != 0:
            all_ok = False
        part_count = (rep.get("bom") or {}).get("totalQty")

        gl_args = ["--gerber", str(args.gerber), "--layers", str(layers), "--pnp", str(args.pnp)]
        rc_gl, rep_gl = _run_py("gerber_layer_audit.py", gl_args)
        gates["gerber_layer_audit"] = rep_gl
        if rc_gl != 0:
            all_ok = False

    # 3. Netlist Audit, ECO Diff & Real Circuit-Topology ERC
    if args.net:
        n_args = ["--after" if args.before_net else "--net", str(args.net)]
        if args.before_net:
            n_args.extend(["--before", str(args.before_net)])
            if locked_nets:
                n_args.extend(["--locked-net", *locked_nets])
        if args.require_net:
            n_args.extend(["--require-net", *args.require_net])
        rc, rep = _run_py("netlist_audit.py", n_args)
        gates["netlist_audit"] = rep
        if rc != 0:
            all_ok = False

        rc_erc, rep_erc = _run_py("erc_topology_audit.py", ["--net", str(args.net)])
        gates["erc_topology_audit"] = rep_erc
        if rc_erc != 0:
            all_ok = False

        dft_args = ["--net", str(args.net), "--title", args.title]
        if args.spec:
            dft_args.extend(["--spec", str(args.spec)])
        if args.write_bringup:
            dft_args.extend(["--write-checklist", str(args.write_bringup)])
        rc_dft, rep_dft = _run_py("dft_bringup_audit.py", dft_args)
        gates["dft_bringup_audit"] = rep_dft
        if rc_dft != 0:
            all_ok = False

    # 3b. Physical PCB Layout & SI/PI/DFA Proximity Audit
    if args.pnp:
        l_args = ["--pnp", str(args.pnp)]
        if args.net:
            l_args.extend(["--net", str(args.net)])
        if args.gerber:
            l_args.extend(["--gerber", str(args.gerber)])
        rc_ly, rep_ly = _run_py("pcb_layout_audit.py", l_args)
        gates["pcb_layout_audit"] = rep_ly
        if rc_ly != 0:
            all_ok = False

    # 3c. Rendered Visual PNG Integrity & Non-Blank Audit
    if args.images:
        rc_img, rep_img = _run_py("visual_png_audit.py", ["--images", *[str(p) for p in args.images]])
        gates["visual_png_audit"] = rep_img
        if rc_img != 0:
            all_ok = False

    # 4. Locked Constraint Guard
    if args.lock and args.snapshot:
        rc, rep = _run_py("lock_diff_guard.py", ["--lock", str(args.lock), "--snapshot", str(args.snapshot)])
        gates["lock_diff_guard"] = rep
        if rc != 0:
            all_ok = False

    # 4b. Routed Copper SI/PI Audit (runs automatically when snapshot contains netTrackStats)
    if args.snapshot and args.snapshot.exists():
        try:
            snap_preview = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
            if not isinstance(snap_preview, dict):
                raise ValueError("expected a snapshot JSON object")
        except (OSError, ValueError) as error:
            gates["pcb_route_audit"] = {"ok": False, "failures": [f"{args.snapshot}: {error}"]}
            all_ok = False
            snap_preview = {}
        if snap_preview.get("netTrackStats"):
            rt_args = ["--snapshot", str(args.snapshot)]
            if args.spec:
                rt_args.extend(["--spec", str(args.spec)])
            rc_rt, rep_rt = _run_py("pcb_route_audit.py", rt_args)
            gates["pcb_route_audit"] = rep_rt
            if rc_rt != 0:
                all_ok = False

    # 5. Schematic Unique ID Preservation Guard (ECO)
    if args.before_manifest and args.after_manifest:
        u_args = ["check-uids", "--before", str(args.before_manifest), "--after", str(args.after_manifest)]
        if args.allow_removed:
            u_args.extend(["--allow-removed", *args.allow_removed])
        if args.allow_replaced:
            u_args.extend(["--allow-replaced", *args.allow_replaced])
        rc, rep = _run_py("eco_planner.py", u_args)
        gates["unique_id_guard"] = rep
        if rc != 0:
            all_ok = False

    # 6. Electrical / Thermal / Crystal / Budget Spec Audit & Pin-Mux Audit
    if args.spec:
        s_args = ["--spec", str(args.spec)]
        if args.before_spec:
            s_args.extend(["--before", str(args.before_spec)])
        if queried_bom_cost is not None:
            s_args.extend(["--bom-cost", str(queried_bom_cost)])
        if queried_before_bom_cost is not None:
            s_args.extend(["--before-bom-cost", str(queried_before_bom_cost)])
        if part_count is not None:
            s_args.extend(["--part-count", str(part_count)])
        rc, rep = _run_py("spec_budget_audit.py", s_args)
        gates["spec_budget_audit"] = rep
        if rc != 0:
            all_ok = False

        if spec_data.get("pin_allocation"):
            rc_pm, rep_pm = _run_py("pinmux_audit.py", ["--spec", str(args.spec)])
            gates["pinmux_audit"] = rep_pm
            if rc_pm != 0:
                all_ok = False

        if spec_data.get("power_budget"):
            rc_sq, rep_sq = _run_py("power_seq_audit.py", ["--spec", str(args.spec)])
            rep_sq["ok"] = bool(rep_sq.get("passed", rc_sq == 0))
            gates["power_seq_audit"] = rep_sq
            if rc_sq != 0:
                all_ok = False

    # 7. Cross-Artifact Synchronization Guard (Netlist <-> BOM <-> PnP)
    counts_seen: dict[str, int] = {}
    if "netlist_audit" in gates and gates["netlist_audit"].get("componentCount") is not None:
        counts_seen["netlist"] = int(gates["netlist_audit"]["componentCount"])
    if "gerber_dfm_audit" in gates:
        bom_u = (gates["gerber_dfm_audit"].get("bom") or {}).get("uniqueDesignators")
        pnp_c = (gates["gerber_dfm_audit"].get("pnp") or {}).get("pnpCount")
        if bom_u is not None:
            counts_seen["bom"] = int(bom_u)
        if pnp_c is not None:
            counts_seen["pnp"] = int(pnp_c)
    if len(counts_seen) >= 2:
        sync_fails = []
        if len(set(counts_seen.values())) > 1:
            sync_fails.append(f"Stale/mismatched component counts across exported artifacts: {counts_seen}")
        gates["cross_artifact_sync"] = {"ok": len(sync_fails) == 0, "counts": counts_seen, "failures": sync_fails, "warnings": []}
        if sync_fails:
            all_ok = False

    if not gates:
        ap.error("Provide at least one audit input (--spec, --lock/--snapshot, --net, --gerber/--bom/--pnp)")

    if args.strict_warnings:
        total_warns = sum(len(g.get("warnings") or []) for g in gates.values() if isinstance(g, dict))
        if total_warns > 0:
            all_ok = False

    sys.path.insert(0, str(SCRIPTS_DIR))
    from design_review_score import score_gate_report  # noqa: E402
    from remediation_advisor import advise as build_remediations  # noqa: E402

    summary_report = {
        "ok": all_ok,
        "mode": args.mode,
        "gatesExecuted": list(gates.keys()),
        "gates": gates,
    }
    summary_report["remediationActions"] = build_remediations(summary_report)
    summary_report["readinessScore"] = score_gate_report(summary_report)

    if args.write_report:
        md = render_report_markdown(summary_report, args.title)
        args.write_report.parent.mkdir(parents=True, exist_ok=True)
        args.write_report.write_text(md, encoding="utf-8")

    if args.write_html:
        sys.path.insert(0, str(SCRIPTS_DIR))
        from render_dashboard import render_html  # noqa: E402
        html_doc = render_html(summary_report, args.title, args.pnp, args.lock)
        args.write_html.parent.mkdir(parents=True, exist_ok=True)
        args.write_html.write_text(html_doc, encoding="utf-8")

    if args.json:
        print(json.dumps(summary_report, ensure_ascii=False, indent=2))
    else:
        print(f"=== Unified Closed-Loop Gate ({args.mode.upper()}) ===")
        for gname, gdata in gates.items():
            st = "PASS" if gdata.get("ok") else "FAIL"
            fails = gdata.get("failures") or gdata.get("violations") or []
            warns = gdata.get("warnings") or []
            print(f"  [{st}] {gname:<20} (failures={len(fails)}, warnings={len(warns)})")
            for f in fails:
                print(f"         [FAIL] {f}")
            for w in warns:
                print(f"         [WARN] {w}")
        if summary_report["remediationActions"]:
            print("Recommended Remediation Actions:")
            for a in summary_report["remediationActions"]:
                print(f"  -> [{a['severity']}/{a['gate']}] {a['action']}")
        if args.write_report:
            print(f"Report written: {args.write_report}")
        if args.write_html:
            print(f"Dashboard written: {args.write_html}")
        sc = summary_report.get("readinessScore") or {}
        if sc:
            print(f"Hardware Readiness Score: {sc['totalScore']}/{sc['maxScore']} (Grade {sc['grade']}) — {sc['verdict']}")
        print(f"OVERALL RESULT: {'PASS' if all_ok else 'FAIL'}")

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
