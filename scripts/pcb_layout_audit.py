#!/usr/bin/env python3
"""
pcb_layout_audit.py - Automated physical PCB layout, SI/PI proximity, and DFA self-checker.

Analyzes real exported Pick-and-Place CSV + Protel 2.0 (.net) + Gerber ZIP (.GKO outline):
  1. Decoupling cap-to-IC proximity (flags bypass caps placed far from any IC on the same rail)
  2. Crystal-to-MCU & load-cap-to-crystal physical proximity
  3. Board-edge clearance for brittle MLCC capacitors & ICs (V-cut / depaneling crack protection)
  4. Same-layer tight courtyard collision check (< 0.55mm center-to-center)
  5. Double-sided SMT reflow balance & IC distribution advisory

Usage:
  python scripts/pcb_layout_audit.py --pnp Board_PnP.csv --net Board_NET.net --gerber Board_Gerber.zip [--json]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gerber_dfm_audit import nearby_pairs, parse_gko_bbox_mm  # noqa: E402
from netlist_audit import parse_protel2  # noqa: E402
from render_dashboard import load_pnp_points  # noqa: E402

GND_NETS = {"GND", "AGND", "DGND", "PGND", "VSS"}
POS_RAIL_PAT = re.compile(r"^(\+?3V3|\+?3\.3V|\+?5V|\+?1V8|\+?2V5|\+?12V|VBUS|VBAT|VDD|VCC)$", re.I)


def _prefix(des: str) -> str:
    m = re.match(r"^[A-Za-z]+", des)
    return m.group(0).upper() if m else ""


def _dist(a: dict, b: dict) -> float:
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def _load_gko_bbox(gerber_zip: Path | None) -> dict | None:
    if not gerber_zip or not gerber_zip.exists():
        return None
    with zipfile.ZipFile(gerber_zip, "r") as zf:
        for name in zf.namelist():
            if name.upper().endswith(".GKO"):
                return parse_gko_bbox_mm(zf.read(name).decode("utf-8", errors="replace"))
    return None


def audit_layout(
    pts: list[dict],
    net_data: dict | None,
    gko_bbox: dict | None,
    max_decoupling_mm: float,
    max_xtal_mcu_mm: float,
    max_xtal_cap_mm: float,
    min_edge_mm: float,
    min_courtyard_mm: float,
) -> dict:
    failures: list[str] = []
    warnings: list[str] = []
    metrics: dict = {}
    # Positive excesses let placement trials compare risk per part, even if
    # multiple findings are grouped into a single human-readable warning.
    excess = {}

    pos_map = {p["des"]: p for p in pts}

    # 1. Courtyard tight-clearance check (same layer)
    total_pairs, sample = nearby_pairs(pts, min_courtyard_mm)
    if total_pairs:
        pairs = [f"{a['des']}&{b['des']}({a['layer']}, {d:.2f}mm)" for a, b, d in sample]
        failures.append(f"Same-layer courtyard collision risk (< {min_courtyard_mm}mm): {pairs}")
    metrics["tightCourtyardPairs"] = total_pairs

    # 2. Board edge clearance for brittle MLCCs (C*) and ICs (U*, Y*)
    edge_violations = []
    if gko_bbox:
        min_x, max_x = gko_bbox["minX_mm"], gko_bbox["maxX_mm"]
        min_y, max_y = gko_bbox["minY_mm"], gko_bbox["maxY_mm"]
        for p in pts:
            pref = _prefix(p["des"])
            if pref not in ("C", "U", "Y"):
                continue
            d_edge = min(p["x"] - min_x, max_x - p["x"], p["y"] - min_y, max_y - p["y"])
            if d_edge < min_edge_mm:
                excess[f"edge:{p['des']}"] = min_edge_mm - d_edge
                edge_violations.append(f"{p['des']}(d={d_edge:.2f}mm)")
        if edge_violations:
            warnings.append(
                f"Brittle MLCC/IC center within {min_edge_mm}mm of board edge (depaneling crack risk): {edge_violations[:12]}"
            )
    metrics["edgeClearanceWarnings"] = len(edge_violations)

    # 3. Double-sided SMT IC distribution advisory
    ic_by_layer: dict[str, list[str]] = {"Top": [], "Bottom": []}
    for p in pts:
        if _prefix(p["des"]) == "U":
            ic_by_layer.setdefault(p["layer"], []).append(p["des"])
    metrics["icsByLayer"] = {k: len(v) for k, v in ic_by_layer.items()}
    if ic_by_layer.get("Top") and ic_by_layer.get("Bottom"):
        warnings.append(
            f"Active ICs placed on BOTH sides (Top={ic_by_layer['Top']}, Bottom={ic_by_layer['Bottom']}); double-sided IC reflow increases assembly cost"
        )

    # 4. Netlist-coupled physical checks (decoupling proximity & crystal proximity)
    if net_data:
        comp_nets: dict[str, set[str]] = {}
        net_comps: dict[str, set[str]] = {}
        for n, pins in net_data["nets"].items():
            for pin in pins:
                des = pin.split("-", 1)[0]
                comp_nets.setdefault(des, set()).add(n)
                net_comps.setdefault(n, set()).add(des)

        # 4a. Decoupling cap proximity to nearest IC on the same positive rail
        decoupling_dists = []
        far_caps = []
        for des, nset in sorted(comp_nets.items()):
            if _prefix(des) != "C" or des not in pos_map:
                continue
            if not any(n.upper() in GND_NETS for n in nset):
                continue
            pos_rails = [n for n in nset if POS_RAIL_PAT.match(n)]
            if not pos_rails:
                continue
            # Find nearest IC (U*) sharing at least one of those rails
            cand_ics = [
                u for r in pos_rails for u in net_comps.get(r, set())
                if _prefix(u) == "U" and u in pos_map
            ]
            if not cand_ics:
                continue
            best_u = min(cand_ics, key=lambda u: (_dist(pos_map[des], pos_map[u]), u))
            d_mm = round(_dist(pos_map[des], pos_map[best_u]), 2)
            decoupling_dists.append(d_mm)
            if d_mm > max_decoupling_mm:
                excess[f"decoupling:{des}"] = d_mm - max_decoupling_mm
                far_caps.append(f"{des}->{best_u}({d_mm}mm)")
        if decoupling_dists:
            metrics["decouplingCapCount"] = len(decoupling_dists)
            metrics["decouplingMax_mm"] = max(decoupling_dists)
            metrics["decouplingAvg_mm"] = round(sum(decoupling_dists) / len(decoupling_dists), 2)
        if far_caps:
            warnings.append(f"Decoupling cap(s) > {max_decoupling_mm}mm from nearest IC on same rail: {far_caps}")

        # 4b. Crystal-to-MCU and load-cap-to-crystal proximity
        xtal_metrics = []
        for y in sorted(comp_nets):
            if _prefix(y) != "Y" or y not in pos_map:
                continue
            sig_nets = [n for n in comp_nets[y] if n.upper() not in GND_NETS and not POS_RAIL_PAT.match(n)]
            ics = sorted({u for n in sig_nets for u in net_comps.get(n, set()) if _prefix(u) == "U" and u in pos_map})
            caps = sorted({c for n in sig_nets for c in net_comps.get(n, set()) if _prefix(c) == "C" and c in pos_map})
            entry: dict = {"crystal": y}
            if ics:
                best_ic = min(ics, key=lambda u: _dist(pos_map[y], pos_map[u]))
                d_ic = round(_dist(pos_map[y], pos_map[best_ic]), 2)
                entry["nearestMcu"] = best_ic
                entry["distToMcu_mm"] = d_ic
                if d_ic > max_xtal_mcu_mm:
                    excess[f"crystal:{y}"] = d_ic - max_xtal_mcu_mm
                    warnings.append(f"Crystal {y} is {d_ic}mm from MCU {best_ic} (recommend <= {max_xtal_mcu_mm}mm)")
            if caps:
                max_c = max(round(_dist(pos_map[y], pos_map[c]), 2) for c in caps)
                entry["loadCaps"] = caps
                entry["maxCapDist_mm"] = max_c
                if max_c > max_xtal_cap_mm:
                    excess[f"loadCaps:{y}"] = max_c - max_xtal_cap_mm
                    warnings.append(f"Crystal {y} load cap distance {max_c}mm > {max_xtal_cap_mm}mm ({caps})")
            xtal_metrics.append(entry)
        if xtal_metrics:
            metrics["crystals"] = xtal_metrics

    return {
        "ok": len(failures) == 0,
        "placementCount": len(pts),
        "warningExcessMm": excess,
        "metrics": metrics,
        "warnings": warnings,
        "failures": failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Physical PCB layout, SI/PI proximity, and DFA auditor")
    ap.add_argument("--pnp", type=Path, required=True, help="Exported Pick-and-Place CSV")
    ap.add_argument("--net", type=Path, default=None, help="Exported Protel 2.0 .net netlist")
    ap.add_argument("--gerber", type=Path, default=None, help="Exported Gerber ZIP (for GKO edge clearance)")
    ap.add_argument("--max-decoupling-mm", type=float, default=22.0)
    ap.add_argument("--max-xtal-mcu-mm", type=float, default=18.0)
    ap.add_argument("--max-xtal-cap-mm", type=float, default=12.0)
    ap.add_argument("--min-edge-mm", type=float, default=0.5)
    ap.add_argument("--min-courtyard-mm", type=float, default=0.55)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        for path in (args.pnp, args.net, args.gerber):
            if path and not path.is_file():
                raise ValueError(f"Missing layout input: {path}")
        for name, value in vars(args).items():
            if name.endswith("_mm") and (not math.isfinite(value) or value < 0):
                raise ValueError(f"Expected a nonnegative finite --{name.replace('_', '-')}")
        pts = load_pnp_points(args.pnp, validate_positions=True)
        report = audit_layout(
            pts, parse_protel2(args.net) if args.net else None, _load_gko_bbox(args.gerber),
            max_decoupling_mm=args.max_decoupling_mm,
            max_xtal_mcu_mm=args.max_xtal_mcu_mm,
            max_xtal_cap_mm=args.max_xtal_cap_mm,
            min_edge_mm=args.min_edge_mm,
            min_courtyard_mm=args.min_courtyard_mm,
        )
    except (OSError, ValueError, csv.Error, zipfile.BadZipFile, RuntimeError) as error:
        if args.json:
            print(json.dumps({"ok": False, "failures": [str(error)]}))
        else:
            print(f"[FAIL] {error}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        m = report["metrics"]
        print(
            f"PCB Layout Audit ({args.pnp.name}): {report['placementCount']} parts | "
            f"ICs={m.get('icsByLayer')} | Decoupling avg/max={m.get('decouplingAvg_mm')}/{m.get('decouplingMax_mm')}mm | "
            f"Courtyard collisions={m.get('tightCourtyardPairs')}"
        )
        for c in (m.get("crystals") or []):
            print(f"  Crystal {c['crystal']}: MCU={c.get('nearestMcu')} ({c.get('distToMcu_mm')}mm), caps max={c.get('maxCapDist_mm')}mm")
        for w in report["warnings"]:
            print(f"  [WARN] {w}")
        for f in report["failures"]:
            print(f"  [FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
