#!/usr/bin/env python3
"""
run_gate.py - Unified closed-loop verification gate for both Mode A (Concept-to-Fab)
and Mode B (Incremental ECO) in `eda-concept-to-fab`.

Runs the audits supported by the supplied files and reports the remaining coverage
alongside the results. Partial runs are useful for focused artifact reviews.

Also provides `--unpack-bundle <fab_bundle.json> --out-dir <dir>` to decode the JSON
returned by `scripts/eda/export_fab_bundle.js` directly to disk.
"""
from __future__ import annotations

import argparse
from eda_invoke import drc_check, ratline_check, unpack_files_map
import csv
import datetime
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from release_pack import fingerprint, read_object

SCRIPTS_DIR = Path(__file__).resolve().parent


def skipped_gates(args: argparse.Namespace, gates: dict) -> dict[str, str]:
    """Explain gaps without counting an absent check as a successful one."""
    reasons = {
        "export_drc": "Requires the DRC result embedded in --fab-bundle",
        "export_ratlines": "Requires a ratline count embedded in --fab-bundle",
        "snapshot_drc": "Requires --snapshot with a recorded DRC result",
        "snapshot_ratlines": "Requires --snapshot with a recorded ratline count",
        "snapshot_placement": "Requires --pnp and --snapshot with component placements",
        "jlc_stock_check": "Disabled by --skip-online-stock" if args.skip_online_stock else "Requires --bom",
        "gerber_dfm_audit": "Requires --gerber, --bom and --pnp",
        "gerber_layer_audit": "Requires --gerber",
        "netlist_audit": "Requires --net",
        "sch_part_check": "Requires --plans",
        "erc_topology_audit": "Requires --net",
        "dft_bringup_audit": "Requires --net",
        "pcb_layout_audit": "Requires --pnp",
        "visual_png_audit": "Requires --images",
        "lock_diff_guard": "Requires --lock and --snapshot",
        "pcb_route_audit": "Requires --snapshot with netTrackStats",
        "spec_budget_audit": "Requires --spec",
        "pinmux_audit": "Requires pin_allocation.pins in --spec",
        "power_seq_audit": "Requires power_budget.rails in --spec",
        "cross_artifact_sync": "Requires component data from two or more exports",
    }
    if args.mode == "eco":
        reasons["unique_id_guard"] = "Requires --before-manifest and --after-manifest"
    return {name: reason for name, reason in reasons.items() if name not in gates}


def read_config(path: Path, sections: tuple[str, ...]) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or not data:
        raise ValueError("expected a nonempty JSON object")
    for name in sections:
        if data.get(name) is not None and not isinstance(data[name], dict):
            raise ValueError(f"{name} must be an object")
    return data


def validate_inputs(args: argparse.Namespace) -> tuple[dict, dict, dict, list[str]]:
    """Keep independent checks runnable when one supplied input is unusable."""
    from render_dashboard import load_pnp_points

    failures = []
    configs = {}
    for name in ("spec", "before_spec", "lock", "snapshot", "net", "before_net", "before_manifest",
                 "after_manifest", "gerber", "bom", "before_bom", "pnp"):
        path = getattr(args, name)
        if path is None:
            continue
        try:
            if not path.is_file() or not path.stat().st_size:
                raise ValueError("expected a nonempty file")
            if name == "lock":
                lock = read_config(path, ("stackup", "board_outline", "budgets"))
                nets = lock.get("locked_nets", [])
                if not isinstance(nets, list) or not all(isinstance(n, str) and n.strip() for n in nets):
                    raise ValueError("locked_nets must be a list of net names")
                components = lock.get("locked_components", [])
                if not isinstance(components, list) or not all(isinstance(c, dict) for c in components):
                    raise ValueError("locked_components must be a list of objects")
                configs[name] = lock
            elif name in ("spec", "before_spec"):
                configs[name] = read_config(path, ("mechanical_and_stackup", "cost_and_sourcing",
                                                   "pin_allocation", "power_budget"))
            elif name == "snapshot":
                configs[name] = read_config(path, ("stackup",))
            elif name == "pnp":
                load_pnp_points(path, validate_positions=True)
        except (OSError, ValueError, csv.Error) as error:
            failures.append(f"--{name.replace('_', '-')} {path}: {error}")
            setattr(args, name, None)
    return configs.get("lock", {}), configs.get("spec", {}), configs.get("snapshot", {}), failures


def _run_py(script_name: str, extra_args: list[str]) -> dict:
    cmd = [sys.executable, str(SCRIPTS_DIR / script_name), *extra_args, "--json"]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        data = None
    # The power sequence tool exposes its own public report schema.
    if script_name == "power_seq_audit.py" and isinstance(data, dict) and "ok" not in data:
        data["ok"] = data.get("passed")
        data["failures"] = data.get("issues") or []
    if not isinstance(data, dict) or not isinstance(data.get("ok"), bool):
        detail = proc.stderr.strip().splitlines()
        reason = detail[-1] if detail else "expected a JSON report with a boolean ok field"
        data = {"ok": False, "failures": [f"{script_name}: {reason}"]}
    if proc.returncode or not data["ok"]:
        data["ok"] = False
        if not (data.get("failures") or data.get("violations")):
            data["failures"] = [data.get("error") or f"{script_name} reported failure (exit {proc.returncode})"]
    return data


def read_bundle(path: Path) -> dict:
    raw = read_object(path.read_bytes())
    payload = raw.get("value", raw)
    if not isinstance(payload, dict) or raw.get("ok", True) is not True or payload.get("ok", True) is not True:
        detail = (payload.get("failures") or payload.get("error")) if isinstance(payload, dict) else None
        raise ValueError(f"Export failed: {detail or 'invalid result'}")
    if not isinstance(payload.get("files"), dict) or not payload["files"]:
        raise ValueError("Expected a nonempty export files map")
    return payload


def decode_assembly(path: Path, out_dir: Path) -> tuple[dict, dict]:
    payload = read_bundle(path)
    unpack_files_map(payload["files"], out_dir)
    sources = {}
    prefixes = set()
    for role, suffix in (("gerber", "_Gerber.zip"), ("bom", "_BOM.csv"), ("pnp", "_PickAndPlace.csv")):
        matches = [p for p in out_dir.iterdir() if p.name.casefold().endswith(suffix.casefold())]
        if len(matches) != 1:
            raise ValueError(f"Expected exactly one *{suffix} in {path.name}")
        sources[role] = matches[0]
        prefixes.add(matches[0].name[:-len(suffix)])
    if len(prefixes) != 1 or (payload.get("prefix") and payload["prefix"] not in prefixes):
        raise ValueError("Bundle contains mixed project prefixes")
    checks = {"export_drc": drc_check(payload)}
    if "ratlines" in payload:
        checks["export_ratlines"] = ratline_check(payload["ratlines"])
    return sources, checks


def unpack_bundle(bundle_path: Path, out_dir: Path, as_json: bool = False) -> int:
    try:
        payload = read_bundle(bundle_path)
        drc = drc_check(payload) if "drc" in payload else None
        if drc and not drc["ok"]:
            raise ValueError(drc["failures"][0])
        if "ratlines" in payload and not ratline_check(payload["ratlines"])["ok"]:
            raise ValueError(ratline_check(payload["ratlines"])["failures"][0])
        if out_dir.exists() and any(out_dir.iterdir()):
            raise ValueError(f"Choose a new or empty directory: {out_dir}")
        written = unpack_files_map(payload["files"], out_dir)
    except (OSError, ValueError) as exc:
        msg = f"{bundle_path}: {exc}"
        print(json.dumps({"ok": False, "failures": [msg]}, ensure_ascii=False) if as_json else f"[FAIL] {msg}")
        return 1
    if as_json:
        print(json.dumps({"ok": True, "written": written, "drc": drc}, ensure_ascii=False))
    else:
        print("Export DRC: " + ("passed" if drc else "unavailable (files only)"))
        for item in written:
            print(f"Wrote {item}")
        if payload.get("orderUrl"):
            print(f"Order URL: {payload['orderUrl']}")
    return 0


def _separate_outputs(args: argparse.Namespace) -> None:
    inputs = [getattr(args, key) for key in (
        "spec", "before_spec", "lock", "snapshot", "net", "before_net", "before_manifest",
        "after_manifest", "gerber", "bom", "before_bom", "pnp", "fab_bundle",
    )]
    inputs.extend(args.images + (args.plans or []))
    for path in (args.write_json, args.write_report, args.write_html, args.write_bringup):
        if path is None:
            continue
        if any(p and (p.resolve() == path.resolve() or (p.exists() and path.exists() and p.samefile(path))) for p in inputs):
            raise ValueError(f"Gate report would overwrite another input or output: {path}")
        if args.emit_jlc_dir and path.resolve().is_relative_to(args.emit_jlc_dir.resolve()):
            raise ValueError(f"Keep gate reports outside --emit-jlc-dir: {path}")
        inputs.append(path)


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        candidate = Path(tmp) / "report"
        candidate.write_text(content, encoding="utf-8", newline="\n")
        candidate.replace(path)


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
        note = note.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{gname}` | **{status}** | {note} |")
    for gname, reason in gate_report.get("gatesSkipped", {}).items():
        lines.append(f"| `{gname}` | SKIPPED | {reason} |")
    pin_warnings = gates.get("sch_part_check", {}).get("warnings", [])
    if pin_warnings:
        lines.extend(["", "### IC pins requiring review", ""])
        lines.extend(f"- {warning}" for warning in pin_warnings)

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
    elif "componentCount" in net_g:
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
    elif "singleBoardBomUsd" in jlc_g:
        lines.extend([
            "",
            "## 4. BOM Cost & JLC SMT Sourcing",
            "",
            f"- **Single-Board BOM**: `${jlc_g.get('singleBoardBomUsd', 0):.2f}` USD | **Basic**: `{jlc_g.get('basicPartTypes')}` | **Extended**: `{jlc_g.get('extendedPartTypes')}` (est. feeder fee `${jlc_g.get('estimatedExtendedFeeUsd', 0):.0f}`)",
        ])

    # Gerber DFM + JLC SMT Package
    gerb_g = gates.get("gerber_dfm_audit") or {}
    if "gerber" in gerb_g:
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
    ap.add_argument("--plans", type=Path, nargs="+", help="Editable schematic sheets to check IC connections")
    ap.add_argument("--spec", type=Path)
    ap.add_argument("--before-spec", type=Path)
    ap.add_argument("--lock", type=Path)
    ap.add_argument("--snapshot", type=Path)
    ap.add_argument("--same-placement-frame", action="store_true",
                    help="Require snapshot and PnP to agree within 0.05 mm and 0.5 degrees in the same frame")
    ap.add_argument("--net", type=Path)
    ap.add_argument("--before-net", type=Path)
    ap.add_argument("--before-manifest", type=Path, help="Pre-ECO sch_manifest.json for Unique ID guard")
    ap.add_argument("--after-manifest", type=Path, help="Post-ECO sch_manifest.json for Unique ID guard")
    ap.add_argument("--allow-removed", nargs="*", default=[])
    ap.add_argument("--allow-replaced", nargs="*", default=[])
    ap.add_argument("--require-net", nargs="*", default=[])
    ap.add_argument("--fab-bundle", type=Path, help="Read Gerber, BOM, PnP and DRC from export_fab_bundle.js JSON")
    ap.add_argument("--gerber", type=Path)
    ap.add_argument("--bom", type=Path)
    ap.add_argument("--before-bom", type=Path)
    ap.add_argument("--pnp", type=Path)
    ap.add_argument("--images", nargs="+", type=Path, default=[], help="Rendered schematic/PCB PNGs for visual_png_audit.py")
    ap.add_argument("--layers", type=int, choices=(2, 4, 6), default=None)
    ap.add_argument("--boards", type=int, default=1)
    ap.add_argument("--strict-stock", action="store_true")
    ap.add_argument("--strict-warnings", action="store_true", help="Treat any gate warning as a blocking failure (production sign-off mode)")
    ap.add_argument("--skip-online-stock", action="store_true", help="Skip live JLC HTTP query (offline test mode)")
    ap.add_argument("--emit-jlc-dir", type=Path, help="Emit JLCPCB-ready JLC_BOM.csv, JLC_CPL.csv & SMT_POLARITY_CHECKLIST.md")
    ap.add_argument("--write-report", "--write-eco-report", dest="write_report", type=Path, help="Write pre-filled Markdown Fab/ECO report to this path")
    ap.add_argument("--write-html", type=Path, help="Write single-file interactive HTML5 review dashboard with SVG board map")
    ap.add_argument("--write-bringup", type=Path, help="Write tailored hardware lab bringup_checklist.md")
    ap.add_argument("--write-json", type=Path, help="Write a UTF-8 gate report with manufacturing file fingerprints")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.unpack_bundle:
        if not args.out_dir:
            ap.error("--unpack-bundle requires --out-dir")
        return unpack_bundle(args.unpack_bundle, args.out_dir, args.json)

    try:
        _separate_outputs(args)
        with tempfile.TemporaryDirectory(prefix="gate-") as tmp:
            export_checks = {}
            if args.fab_bundle:
                if args.gerber or args.bom or args.pnp:
                    ap.error("--fab-bundle replaces --gerber, --bom and --pnp")
                files, export_checks = decode_assembly(args.fab_bundle, Path(tmp) / "bundle")
                for key, path in files.items():
                    setattr(args, key, path)
            return audit(args, ap, export_checks)
    except (OSError, ValueError, csv.Error) as exc:
        data = {"ok": False, "mode": args.mode, "failures": [str(exc)]}
        print(json.dumps(data, ensure_ascii=False, indent=2) if args.json else f"[FAIL] {exc}")
        return 1


def audit(args: argparse.Namespace, ap: argparse.ArgumentParser, export_checks: dict) -> int:

    if args.write_bringup and not args.net:
        ap.error("--write-bringup requires --net")
    if args.emit_jlc_dir:
        missing = [f"--{name}" for name in ("gerber", "bom", "pnp") if getattr(args, name) is None]
        if missing:
            ap.error("--emit-jlc-dir requires " + ", ".join(missing))

    for name in ("net", "spec", "bom"):
        if getattr(args, "before_" + name) and not getattr(args, name):
            ap.error(f"--before-{name} requires --{name}")
    if bool(args.before_manifest) != bool(args.after_manifest):
        ap.error("Provide --before-manifest and --after-manifest together")
    if args.require_net and not args.net:
        ap.error("--require-net requires --net")
    if args.strict_stock and args.skip_online_stock:
        ap.error("--strict-stock conflicts with --skip-online-stock")
    lock_data, spec_data, snapshot, input_failures = validate_inputs(args)
    sources = {role: getattr(args, role) for role in ("gerber", "bom", "pnp")}
    baseline = {role: fingerprint(p) for role, p in sources.items()} if all(sources.values()) else None

    declared = {"--layers": args.layers, "--lock": (lock_data.get("stackup") or {}).get("copper_layers"),
                "--spec": (spec_data.get("mechanical_and_stackup") or {}).get("copper_layers"),
                "--snapshot": (snapshot.get("stackup") or {}).get("copper_layers")}
    known = {k: v for k, v in declared.items() if v is not None}
    layers = next(iter(known.values()), 4)
    if args.gerber and any(type(v) is not int or v not in (2, 4, 6) or v != layers for v in known.values()):
        input_failures.append(f"Inconsistent or unsupported copper layer count: {known}")
    board_outline = lock_data.get("board_outline") or spec_data.get("mechanical_and_stackup") or {}
    width_mm = board_outline.get("width_mm")
    height_mm = board_outline.get("height_mm")
    max_bom_cost = (lock_data.get("budgets") or {}).get("max_bom_cost_usd")
    if max_bom_cost is None:
        max_bom_cost = (spec_data.get("cost_and_sourcing") or {}).get("target_single_board_bom_usd")
    locked_nets = lock_data.get("locked_nets") or []

    gates: dict[str, dict] = dict(export_checks)
    if "drc" in snapshot:
        gates["snapshot_drc"] = drc_check(snapshot, snapshot=True)
    if "ratlines" in snapshot:
        gates["snapshot_ratlines"] = ratline_check(snapshot["ratlines"])
    if args.same_placement_frame and (not args.pnp or "components" not in snapshot):
        input_failures.append("--same-placement-frame requires --pnp and a --snapshot with components")
    if args.pnp and "components" in snapshot:
        from eco_visual_diff import compare_assembly_snapshot
        try:
            gates["snapshot_placement"] = compare_assembly_snapshot(args.snapshot, args.pnp, args.same_placement_frame)
        except (OSError, ValueError, TypeError, csv.Error) as exc:
            gates["snapshot_placement"] = {"ok": False, "failures": [str(exc)]}
    if input_failures:
        gates["input_validation"] = {"ok": False, "failures": input_failures}
    if args.plans:
        gates["sch_part_check"] = _run_py("sch_part_check.py", ["--plans", *map(str, args.plans)])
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
        rep = _run_py("jlc_stock_check.py", j_args)
        gates["jlc_stock_check"] = rep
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
        rep = _run_py("gerber_dfm_audit.py", g_args)
        gates["gerber_dfm_audit"] = rep
        part_count = (rep.get("bom") or {}).get("totalQty")

    if args.gerber:
        gl_args = ["--gerber", str(args.gerber), "--layers", str(layers)]
        if args.pnp:
            gl_args.extend(["--pnp", str(args.pnp)])
        gates["gerber_layer_audit"] = _run_py("gerber_layer_audit.py", gl_args)

    # 3. Netlist Audit, ECO Diff & Real Circuit-Topology ERC
    if args.net:
        n_args = ["--after" if args.before_net else "--net", str(args.net)]
        if args.before_net:
            n_args.extend(["--before", str(args.before_net)])
            if locked_nets:
                n_args.extend(["--locked-net", *locked_nets])
        if args.require_net:
            n_args.extend(["--require-net", *args.require_net])
        gates["netlist_audit"] = _run_py("netlist_audit.py", n_args)

        gates["erc_topology_audit"] = _run_py("erc_topology_audit.py", ["--net", str(args.net)])

        dft_args = ["--net", str(args.net), "--title", args.title]
        if args.spec:
            dft_args.extend(["--spec", str(args.spec)])
        if args.write_bringup:
            dft_args.extend(["--write-checklist", str(args.write_bringup)])
        gates["dft_bringup_audit"] = _run_py("dft_bringup_audit.py", dft_args)

    # 3b. Physical PCB Layout & SI/PI/DFA Proximity Audit
    if args.pnp:
        l_args = ["--pnp", str(args.pnp)]
        if args.net:
            l_args.extend(["--net", str(args.net)])
        if args.gerber:
            l_args.extend(["--gerber", str(args.gerber)])
        gates["pcb_layout_audit"] = _run_py("pcb_layout_audit.py", l_args)

    # 3c. Rendered Visual PNG Integrity & Non-Blank Audit
    if args.images:
        gates["visual_png_audit"] = _run_py("visual_png_audit.py", ["--images", *[str(p) for p in args.images]])

    # 4. Locked Constraint Guard
    if args.lock and args.snapshot:
        gates["lock_diff_guard"] = _run_py("lock_diff_guard.py", ["--lock", str(args.lock), "--snapshot", str(args.snapshot)])

    # 4b. Routed Copper SI/PI Audit (runs automatically when snapshot contains netTrackStats)
    if snapshot.get("netTrackStats"):
        rt_args = ["--snapshot", str(args.snapshot)]
        if args.spec:
            rt_args.extend(["--spec", str(args.spec)])
        gates["pcb_route_audit"] = _run_py("pcb_route_audit.py", rt_args)

    # 5. Schematic Unique ID Preservation Guard (ECO)
    if args.before_manifest and args.after_manifest:
        u_args = ["check-uids", "--before", str(args.before_manifest), "--after", str(args.after_manifest)]
        if args.allow_removed:
            u_args.extend(["--allow-removed", *args.allow_removed])
        if args.allow_replaced:
            u_args.extend(["--allow-replaced", *args.allow_replaced])
        gates["unique_id_guard"] = _run_py("eco_planner.py", u_args)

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
        gates["spec_budget_audit"] = _run_py("spec_budget_audit.py", s_args)

        if (spec_data.get("pin_allocation") or {}).get("pins"):
            gates["pinmux_audit"] = _run_py("pinmux_audit.py", ["--spec", str(args.spec)])

        if (spec_data.get("power_budget") or {}).get("rails"):
            gates["power_seq_audit"] = _run_py("power_seq_audit.py", ["--spec", str(args.spec)])

    # 7. Cross-Artifact Synchronization Guard (Netlist <-> BOM <-> PnP)
    if sum(path is not None for path in (args.plans, args.bom, args.pnp, args.net)) >= 2:
        from bom_cross_audit import run_cross_audit
        try:
            sync = run_cross_audit(args.plans or [], args.bom, args.pnp, args.net)
            gates["cross_artifact_sync"] = {
                "ok": sync["passed"], "counts": sync["sources"], "diffs": sync["diffs"],
                "failures": sync["issues"], "warnings": [], "lcscMismatches": sync["lcscMismatches"],
                "bomIdsCompared": sync["bomIdsCompared"], "bomIdsUnconfirmed": sync["bomIdsUnconfirmed"],
            }
        except (OSError, ValueError, csv.Error) as error:
            gates["cross_artifact_sync"] = {"ok": False, "failures": [str(error)]}

    if not gates:
        ap.error("Provide at least one audit input (--spec, --lock/--snapshot, --net, --gerber/--bom/--pnp)")

    if args.strict_warnings:
        total_warns = sum(len(g.get("warnings") or []) for g in gates.values() if isinstance(g, dict))
        if total_warns > 0:
            gates["warning_policy"] = {
                "ok": False,
                "failures": [f"--strict-warnings blocks this run due to {total_warns} warning(s)"],
            }

    evidence = None
    if baseline and all(g["ok"] for g in gates.values()):
        try:
            if any(fingerprint(path) != baseline[role] for role, path in sources.items()):
                raise ValueError("Assembly inputs changed during review. Repeat gate on a stable export")
            evidence = {
                "version": 1, "layers": layers, "source": baseline,
                "policy": {
                    "strictWarnings": args.strict_warnings,
                    "samePlacementFrame": args.same_placement_frame,
                    "requiredNetHashes": sorted({hashlib.sha256(n.encode("utf-8")).hexdigest() for n in args.require_net}),
                },
            }
            if args.emit_jlc_dir:
                from gerber_dfm_audit import emit_jlc_smt_package
                package = emit_jlc_smt_package(args.bom, args.pnp, args.emit_jlc_dir)
                gates["gerber_dfm_audit"]["jlcSmtPackage"] = package
                evidence["jlc"] = {
                    role: fingerprint(Path(package[key]))
                    for role, key in (("bom", "jlcBomCsv"), ("pnp", "jlcCplCsv"), ("checklist", "polarityChecklistMd"))
                }
                if any(fingerprint(path) != baseline[role] for role, path in sources.items()):
                    raise ValueError("Assembly inputs changed during conversion. Discard the output and rerun gate")
        except (OSError, ValueError, csv.Error) as exc:
            evidence = None
            gates["assembly_export"] = {"ok": False, "failures": [str(exc)]}

    sys.path.insert(0, str(SCRIPTS_DIR))
    from design_review_score import score_gate_report  # noqa: E402
    from remediation_advisor import advise as build_remediations  # noqa: E402

    all_ok = all(gate["ok"] for gate in gates.values())
    summary_report = {
        "ok": all_ok,
        "mode": args.mode,
        "gatesExecuted": list(gates.keys()),
        "gatesSkipped": skipped_gates(args, gates),
        "gates": gates,
        "assemblyEvidence": evidence,
    }
    summary_report["remediationActions"] = build_remediations(summary_report)
    summary_report["readinessScore"] = score_gate_report(summary_report)

    if args.write_report:
        md = render_report_markdown(summary_report, args.title)
        _write_text(args.write_report, md)

    if args.write_html:
        sys.path.insert(0, str(SCRIPTS_DIR))
        from render_dashboard import render_html  # noqa: E402
        html_doc = render_html(summary_report, args.title, args.pnp, args.lock)
        _write_text(args.write_html, html_doc)

    if args.write_json:
        _write_text(args.write_json, json.dumps(summary_report, ensure_ascii=False, indent=2) + "\n")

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
        if summary_report["gatesSkipped"]:
            print("  [SKIPPED] " + ", ".join(summary_report["gatesSkipped"]))
        if summary_report["remediationActions"]:
            print("Recommended Remediation Actions:")
            for a in summary_report["remediationActions"]:
                print(f"  -> [{a['severity']}/{a['gate']}] {a['action']}")
        if args.write_json:
            print(f"Gate JSON written: {args.write_json}")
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
