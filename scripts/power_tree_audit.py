#!/usr/bin/env python3
"""
power_tree_audit.py - Hierarchical Power-Rail Tree, Cascaded Current, Thermal & Dropout Auditor (`eda_skill.py power-tree`).

Analyzes `design_spec.json` -> `power_budget.rails` as a directed acyclic graph (DAG):
  1. Validates DAG integrity (no cycles, no missing parent rails).
  2. Propagates child rail currents bottom-up to upstream parents using converter physics:
       - LDO / DIRECT: I_in = I_out + I_q
       - BUCK / BOOST / BUCK_BOOST: I_in = (V_out * I_out) / (V_in * eff)
  3. Checks LDO dropout headroom (V_in_min - V_out >= V_dropout), regulator rated current &
     80% derating margin, PPTC/fuse hold margin, and worst-case junction temperature T_j.
  4. Emits JSON, a Markdown report (`POWER_TREE_REPORT.md`), and an inline-ready vector
     Power-Tree Block Diagram (`power_tree.svg`).

Usage:
  python scripts/power_tree_audit.py --spec design_spec.json --out-md POWER_TREE_REPORT.md --out-svg power_tree.svg
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from collections import defaultdict
from pathlib import Path


def _default_dropout_v(regulator_name: str, reg_type: str) -> float:
    if reg_type != "LDO":
        return 0.0
    name = (regulator_name or "").upper()
    if "1117" in name or "7805" in name or "78M" in name:
        return 1.1
    if "HT7333" in name or "ME6211" in name or "AP2112" in name or "RT9013" in name or "XC6206" in name:
        return 0.25
    return 0.35


def _default_efficiency(reg_type: str) -> float:
    if reg_type == "BUCK":
        return 0.88
    if reg_type in ("BOOST", "BUCK_BOOST"):
        return 0.85
    return 1.0


def audit_power_tree(spec: dict, t_amb_default: float = 25.0, max_derating: float = 0.80) -> dict:
    pb = spec.get("power_budget") or {}
    raw_rails = pb.get("rails") or []
    protection = pb.get("protection") or {}
    input_source = str(pb.get("input_source") or "External Input")

    errors: list[str] = []
    warnings: list[str] = []

    if not raw_rails:
        return {
            "ok": False,
            "inputSource": input_source,
            "errors": ["power_budget.rails is empty — cannot build power tree."],
            "warnings": [],
            "rails": [],
            "summary": {},
        }

    # Normalize rails by net name
    rail_map: dict[str, dict] = {}
    children: dict[str, list[str]] = defaultdict(list)

    for r in raw_rails:
        net = str(r.get("net") or "").strip()
        if not net:
            errors.append("Found a rail entry with empty 'net' name.")
            continue
        if net in rail_map:
            errors.append(f"Duplicate power rail definition for net '{net}'.")
            continue
        parent = str(r.get("source_rail") or "INPUT").strip() or "INPUT"
        reg_type = str(r.get("regulator_type") or "DIRECT").strip().upper()
        rail_map[net] = {
            "net": net,
            "parent": parent,
            "voltage_v": float(r.get("voltage_v", 0.0)),
            "vin_v": float(r["vin_v"]) if r.get("vin_v") is not None else None,
            "vin_min_v": float(r["vin_min_v"]) if r.get("vin_min_v") is not None else None,
            "direct_typ_ma": float(r.get("typical_ma", 0.0)),
            "direct_peak_ma": float(r.get("peak_ma", r.get("typical_ma", 0.0))),
            "max_current_ma": float(r.get("max_current_ma", 0.0)),
            "included_in_source": bool(r.get("included_in_source_rail", False)),
            "regulator_type": reg_type,
            "regulator": str(r.get("regulator") or reg_type),
            "efficiency": float(r["efficiency"]) if r.get("efficiency") is not None else _default_efficiency(reg_type),
            "iq_ma": float(r.get("iq_ma", 0.05 if reg_type == "LDO" else 0.0)),
            "dropout_v": float(r["dropout_v"]) if r.get("dropout_v") is not None else _default_dropout_v(str(r.get("regulator") or ""), reg_type),
            "r_th_ja": float(r.get("r_th_ja_c_per_w", 90.0)),
            "t_amb_c": float(r.get("t_amb_c", t_amb_default)),
            "t_j_max_c": float(r.get("t_j_max_c", 125.0)),
        }
        children[parent].append(net)

    # Check orphan parents
    for net, info in rail_map.items():
        p = info["parent"]
        if p != "INPUT" and p not in rail_map:
            errors.append(f"Rail '{net}' references unknown source_rail '{p}'.")

    # Cycle detection & topological post-order
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    post_order: list[str] = []
    depths: dict[str, int] = {}

    def dfs(node: str, depth: int) -> None:
        st = state.get(node, 0)
        if st == 1:
            errors.append(f"Power-tree cycle detected involving rail '{node}'.")
            return
        if st == 2:
            return
        state[node] = 1
        depths[node] = max(depths.get(node, 0), depth)
        for ch in children.get(node, []):
            dfs(ch, depth + 1)
        state[node] = 2
        if node != "INPUT":
            post_order.append(node)

    dfs("INPUT", 0)
    for net in rail_map:
        if state.get(net, 0) == 0:
            dfs(net, 1)

    # Resolve effective Vin for each rail (top-down order is reversed post_order)
    for net in reversed(post_order):
        info = rail_map[net]
        p = info["parent"]
        if info["vin_v"] is None:
            if p in rail_map:
                info["vin_v"] = rail_map[p]["voltage_v"]
            else:
                info["vin_v"] = info["voltage_v"]
        if info["vin_min_v"] is None:
            info["vin_min_v"] = round(info["vin_v"] * 0.95, 3)

    # Bottom-up cascaded current & power calculation
    computed: dict[str, dict] = {}
    for net in post_order:
        info = rail_map[net]
        reflected_typ_ma = 0.0
        reflected_peak_ma = 0.0
        for ch_net in children.get(net, []):
            if ch_net not in computed:
                continue
            ch_res = computed[ch_net]
            if not rail_map[ch_net]["included_in_source"]:
                reflected_typ_ma += ch_res["input_typ_ma"]
                reflected_peak_ma += ch_res["input_peak_ma"]

        total_typ_ma = info["direct_typ_ma"] + reflected_typ_ma
        total_peak_ma = info["direct_peak_ma"] + reflected_peak_ma
        vout = info["voltage_v"]
        vin = info["vin_v"] or vout
        rtype = info["regulator_type"]
        eff = max(0.1, min(1.0, info["efficiency"]))

        if rtype in ("BUCK", "BOOST", "BUCK_BOOST") and vin > 0:
            in_typ_ma = (vout * total_typ_ma) / (vin * eff) + info["iq_ma"]
            in_peak_ma = (vout * total_peak_ma) / (vin * eff) + info["iq_ma"]
            p_diss_typ_w = (vout * total_typ_ma / 1000.0) * (1.0 / eff - 1.0)
            p_diss_peak_w = (vout * total_peak_ma / 1000.0) * (1.0 / eff - 1.0)
        elif rtype == "LDO":
            in_typ_ma = total_typ_ma + info["iq_ma"]
            in_peak_ma = total_peak_ma + info["iq_ma"]
            vdrop = max(0.0, vin - vout)
            p_diss_typ_w = vdrop * (total_typ_ma / 1000.0)
            p_diss_peak_w = vdrop * (total_peak_ma / 1000.0)
        else:
            # DIRECT / PASS_THROUGH
            in_typ_ma = total_typ_ma
            in_peak_ma = total_peak_ma
            p_diss_typ_w = 0.0
            p_diss_peak_w = 0.0

        t_j_typ_c = info["t_amb_c"] + p_diss_typ_w * info["r_th_ja"]
        t_j_peak_c = info["t_amb_c"] + p_diss_peak_w * info["r_th_ja"]

        max_ma = info["max_current_ma"]
        util_pct = (total_peak_ma / max_ma * 100.0) if max_ma > 0 else 0.0

        rail_status = "PASS"
        rail_notes: list[str] = []

        # 1. Overcurrent & derating
        if max_ma > 0:
            if total_peak_ma > max_ma:
                rail_status = "ERROR"
                msg = f"Rail '{net}' cascaded peak {total_peak_ma:.1f} mA exceeds max_current_ma {max_ma:.1f} mA ({util_pct:.1f}%)."
                errors.append(msg)
                rail_notes.append(msg)
            elif total_peak_ma > max_ma * max_derating:
                if rail_status != "ERROR":
                    rail_status = "WARN"
                msg = f"Rail '{net}' utilization {util_pct:.1f}% exceeds {int(max_derating * 100)}% derating target ({total_peak_ma:.1f}/{max_ma:.1f} mA)."
                warnings.append(msg)
                rail_notes.append(msg)

        # 2. LDO dropout check
        if rtype == "LDO":
            headroom = info["vin_min_v"] - vout
            if headroom < info["dropout_v"]:
                rail_status = "ERROR"
                msg = (
                    f"LDO '{net}' ({info['regulator']}) dropout violation: "
                    f"V_in_min ({info['vin_min_v']:.2f}V) - V_out ({vout:.2f}V) = {headroom:.2f}V < V_dropout ({info['dropout_v']:.2f}V)."
                )
                errors.append(msg)
                rail_notes.append(msg)
            elif p_diss_peak_w >= 0.75:
                if rail_status != "ERROR":
                    rail_status = "WARN"
                msg = f"LDO '{net}' dissipates {p_diss_peak_w:.2f} W at peak — consider replacing with a synchronous Buck converter (e.g. SY8089 / TPS562201)."
                warnings.append(msg)
                rail_notes.append(msg)

        # 3. Junction temperature check
        if rtype != "DIRECT":
            if t_j_peak_c > info["t_j_max_c"]:
                rail_status = "ERROR"
                msg = f"Rail '{net}' ({info['regulator']}) peak T_j = {t_j_peak_c:.1f} C exceeds T_j_max {info['t_j_max_c']:.1f} C (P_diss={p_diss_peak_w:.2f}W, R_ja={info['r_th_ja']} C/W)."
                errors.append(msg)
                rail_notes.append(msg)
            elif t_j_peak_c > info["t_j_max_c"] - 15.0:
                if rail_status != "ERROR":
                    rail_status = "WARN"
                msg = f"Rail '{net}' peak T_j = {t_j_peak_c:.1f} C is within 15 C of T_j_max ({info['t_j_max_c']:.1f} C) — add thermal vias / copper pour."
                warnings.append(msg)
                rail_notes.append(msg)

        computed[net] = {
            "net": net,
            "parent": info["parent"],
            "depth": depths.get(net, 1),
            "voltage_v": vout,
            "vin_v": vin,
            "vin_min_v": info["vin_min_v"],
            "regulator_type": rtype,
            "regulator": info["regulator"],
            "direct_typ_ma": round(info["direct_typ_ma"], 2),
            "direct_peak_ma": round(info["direct_peak_ma"], 2),
            "reflected_typ_ma": round(reflected_typ_ma, 2),
            "reflected_peak_ma": round(reflected_peak_ma, 2),
            "total_typ_ma": round(total_typ_ma, 2),
            "total_peak_ma": round(total_peak_ma, 2),
            "input_typ_ma": round(in_typ_ma, 2),
            "input_peak_ma": round(in_peak_ma, 2),
            "max_current_ma": max_ma,
            "utilization_pct": round(util_pct, 1),
            "p_diss_typ_w": round(p_diss_typ_w, 3),
            "p_diss_peak_w": round(p_diss_peak_w, 3),
            "t_j_typ_c": round(t_j_typ_c, 1),
            "t_j_peak_c": round(t_j_peak_c, 1),
            "t_j_max_c": info["t_j_max_c"],
            "status": rail_status,
            "notes": rail_notes,
        }

    # Aggregate top-level INPUT metrics
    root_children = [computed[c] for c in children.get("INPUT", []) if c in computed]
    total_input_typ_ma = sum(c["input_typ_ma"] for c in root_children)
    total_input_peak_ma = sum(c["input_peak_ma"] for c in root_children)
    total_input_typ_w = sum(c["vin_v"] * c["input_typ_ma"] / 1000.0 for c in root_children)
    total_input_peak_w = sum(c["vin_v"] * c["input_peak_ma"] / 1000.0 for c in root_children)
    useful_load_typ_w = sum(c["voltage_v"] * c["direct_typ_ma"] / 1000.0 for c in computed.values())
    useful_load_peak_w = sum(c["voltage_v"] * c["direct_peak_ma"] / 1000.0 for c in computed.values())
    sys_eff_typ_pct = (useful_load_typ_w / total_input_typ_w * 100.0) if total_input_typ_w > 0 else 100.0
    sys_eff_peak_pct = (useful_load_peak_w / total_input_peak_w * 100.0) if total_input_peak_w > 0 else 100.0
    total_heat_peak_w = sum(c["p_diss_peak_w"] for c in computed.values())

    # Check PPTC / input protection hold current
    hold_ma = float(protection.get("hold_ma", 0.0)) if isinstance(protection, dict) else 0.0
    if hold_ma > 0 and total_input_peak_ma > hold_ma:
        errors.append(
            f"Total cascaded INPUT peak current {total_input_peak_ma:.1f} mA exceeds input protection hold_ma {hold_ma:.1f} mA."
        )
    elif hold_ma > 0 and total_input_peak_ma > hold_ma * max_derating:
        warnings.append(
            f"Total cascaded INPUT peak current {total_input_peak_ma:.1f} mA is >{int(max_derating * 100)}% of protection hold_ma ({hold_ma:.1f} mA)."
        )

    ordered_rails = [computed[n] for n in reversed(post_order) if n in computed]
    return {
        "ok": len(errors) == 0,
        "inputSource": input_source,
        "protection": protection,
        "errors": errors,
        "warnings": warnings,
        "rails": ordered_rails,
        "summary": {
            "railCount": len(ordered_rails),
            "totalInputTypMa": round(total_input_typ_ma, 1),
            "totalInputPeakMa": round(total_input_peak_ma, 1),
            "totalInputTypW": round(total_input_typ_w, 3),
            "totalInputPeakW": round(total_input_peak_w, 3),
            "totalHeatPeakW": round(total_heat_peak_w, 3),
            "systemEffTypPct": round(sys_eff_typ_pct, 1),
            "systemEffPeakPct": round(sys_eff_peak_pct, 1),
        },
    }


def render_svg(report: dict) -> str:
    rails = report.get("rails") or []
    summary = report.get("summary") or {}

    # Group by depth
    by_depth: dict[int, list[dict]] = defaultdict(list)
    by_depth[0] = [{
        "net": "INPUT",
        "parent": None,
        "voltage_v": rails[0]["vin_v"] if rails else 5.0,
        "regulator": report.get("inputSource", "INPUT")[:36],
        "regulator_type": "SOURCE",
        "total_typ_ma": summary.get("totalInputTypMa", 0.0),
        "total_peak_ma": summary.get("totalInputPeakMa", 0.0),
        "p_diss_peak_w": 0.0,
        "t_j_peak_c": 25.0,
        "status": "PASS" if report.get("ok") else "ERROR",
    }]
    for r in rails:
        by_depth[r["depth"]].append(r)

    max_depth = max(by_depth.keys()) if by_depth else 0
    max_rows = max(len(v) for v in by_depth.values()) if by_depth else 1

    box_w, box_h = 230, 96
    col_gap, row_gap = 70, 32
    pad_x, pad_y = 32, 66
    svg_w = pad_x * 2 + (max_depth + 1) * box_w + max_depth * col_gap
    svg_h = pad_y + max_rows * box_h + max(0, max_rows - 1) * row_gap + 44

    coords: dict[str, tuple[float, float]] = {}
    for d in range(max_depth + 1):
        col = by_depth.get(d, [])
        col_h = len(col) * box_h + max(0, len(col) - 1) * row_gap
        y0 = pad_y + (svg_h - pad_y - 36 - col_h) / 2.0
        x = pad_x + d * (box_w + col_gap)
        for idx, item in enumerate(col):
            coords[item["net"]] = (x, y0 + idx * (box_h + row_gap))

    status_colors = {
        "PASS": ("#10b981", "#064e3b"),
        "WARN": ("#f59e0b", "#78350f"),
        "ERROR": ("#ef4444", "#7f1d1d"),
    }

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {svg_w:.0f} {svg_h:.0f}" width="{svg_w:.0f}" height="{svg_h:.0f}" style="background:#0f172a;font-family:Segoe UI,Arial,sans-serif;border-radius:10px">',
        f'<text x="{pad_x}" y="30" fill="#f8fafc" font-size="16" font-weight="700">Power Distribution Tree &amp; Thermal Cascade</text>',
        f'<text x="{pad_x}" y="49" fill="#94a3b8" font-size="11">Input: {summary.get("totalInputTypMa",0)}/{summary.get("totalInputPeakMa",0)} mA ({summary.get("totalInputPeakW",0)} W peak) | System Eff: {summary.get("systemEffPeakPct",0)}% | Peak Heat: {summary.get("totalHeatPeakW",0)} W</text>',
    ]

    # Arrows
    for r in rails:
        p = r["parent"]
        if p in coords and r["net"] in coords:
            px, py = coords[p]
            cx, cy = coords[r["net"]]
            x1, y1 = px + box_w, py + box_h / 2.0
            x2, y2 = cx, cy + box_h / 2.0
            mx = (x1 + x2) / 2.0
            parts.append(
                f'<path d="M {x1:.1f} {y1:.1f} C {mx:.1f} {y1:.1f}, {mx:.1f} {y2:.1f}, {x2:.1f} {y2:.1f}" '
                f'fill="none" stroke="#38bdf8" stroke-width="2" />'
            )
            parts.append(f'<circle cx="{x2:.1f}" cy="{y2:.1f}" r="3.5" fill="#38bdf8" />')
            parts.append(
                f'<text x="{mx:.1f}" y="{(y1+y2)/2 - 6:.1f}" text-anchor="middle" fill="#7dd3fc" font-size="10">'
                f'{r["input_peak_ma"]:.0f}mA in</text>'
            )

    # Nodes
    for d in range(max_depth + 1):
        for item in by_depth.get(d, []):
            x, y = coords[item["net"]]
            stroke, badge_bg = status_colors.get(item["status"], ("#64748b", "#334155"))
            reg_lbl = html.escape(str(item["regulator"])[:32])
            net_lbl = html.escape(str(item["net"]))
            parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{box_w}" height="{box_h}" rx="8" fill="#1e293b" stroke="{stroke}" stroke-width="2" />'
            )
            parts.append(
                f'<rect x="{x + box_w - 54:.1f}" y="{y + 8:.1f}" width="46" height="18" rx="4" fill="{badge_bg}" />'
            )
            parts.append(
                f'<text x="{x + box_w - 31:.1f}" y="{y + 20:.1f}" text-anchor="middle" fill="{stroke}" font-size="10" font-weight="700">{item["status"]}</text>'
            )
            parts.append(
                f'<text x="{x + 12:.1f}" y="{y + 23:.1f}" fill="#f8fafc" font-size="14" font-weight="700">{net_lbl} ({item["voltage_v"]:.2g}V)</text>'
            )
            parts.append(
                f'<text x="{x + 12:.1f}" y="{y + 42:.1f}" fill="#94a3b8" font-size="10.5">{reg_lbl}</text>'
            )
            parts.append(
                f'<text x="{x + 12:.1f}" y="{y + 62:.1f}" fill="#cbd5e1" font-size="11">Load: {item["total_typ_ma"]:.0f} typ / {item["total_peak_ma"]:.0f} mA pk</text>'
            )
            if item["regulator_type"] not in ("SOURCE", "DIRECT"):
                parts.append(
                    f'<text x="{x + 12:.1f}" y="{y + 80:.1f}" fill="#fbbf24" font-size="10.5">Heat: {item["p_diss_peak_w"]:.2f} W | Tj: {item["t_j_peak_c"]:.1f} C</text>'
                )
            else:
                parts.append(
                    f'<text x="{x + 12:.1f}" y="{y + 80:.1f}" fill="#38bdf8" font-size="10.5">Type: {item["regulator_type"]}</text>'
                )

    parts.append("</svg>")
    return "\n".join(parts)


def render_markdown(report: dict) -> str:
    s = report.get("summary") or {}
    lines = [
        "# Power Distribution Tree & Thermal Cascade Report",
        "",
        f"- **Input Source**: `{report.get('inputSource', 'N/A')}`",
        f"- **Cascaded Input Current**: `{s.get('totalInputTypMa', 0)} mA` typ / `{s.get('totalInputPeakMa', 0)} mA` peak (`{s.get('totalInputPeakW', 0)} W` peak)",
        f"- **System Conversion Efficiency**: `{s.get('systemEffTypPct', 0)}%` typ / `{s.get('systemEffPeakPct', 0)}%` peak",
        f"- **Total Regulator Heat (Peak)**: `{s.get('totalHeatPeakW', 0)} W`",
        f"- **Overall Audit Status**: **{'PASS' if report.get('ok') else 'FAIL'}** (Errors: {len(report['errors'])}, Warnings: {len(report['warnings'])})",
        "",
        "## Rail-by-Rail Cascaded Budget & Thermal Margin",
        "",
        "| Rail | Parent | V_out | Type | Direct (Typ/Pk) | Cascaded Total (Typ/Pk) | Rated / Util% | Peak Heat | Peak T_j | Status |",
        "| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in report.get("rails") or []:
        rated = f"{r['max_current_ma']:.0f}mA ({r['utilization_pct']:.0f}%)" if r["max_current_ma"] > 0 else "-"
        lines.append(
            f"| `{r['net']}` | `{r['parent']}` | {r['voltage_v']:.2f} V | {r['regulator_type']} "
            f"| {r['direct_typ_ma']:.0f}/{r['direct_peak_ma']:.0f} mA "
            f"| {r['total_typ_ma']:.0f}/{r['total_peak_ma']:.0f} mA "
            f"| {rated} | {r['p_diss_peak_w']:.2f} W | {r['t_j_peak_c']:.1f} C | **{r['status']}** |"
        )

    lines.extend(["", "## Power Tree Topology (Mermaid)", "", "```mermaid", "flowchart LR"])
    lines.append(f'  INPUT["INPUT ({s.get("totalInputPeakMa", 0):.0f} mA pk)"]')
    for r in report.get("rails") or []:
        nid = r["net"].replace("-", "_").replace(".", "_")
        pid = r["parent"].replace("-", "_").replace(".", "_")
        lines.append(
            f'  {pid} -->|"{r["input_peak_ma"]:.0f} mA"| {nid}["{r["net"]} {r["voltage_v"]:.2g}V ({r["regulator_type"]})<br/>{r["total_peak_ma"]:.0f} mA pk | Tj {r["t_j_peak_c"]:.0f}C"]'
        )
    lines.append("```")

    if report["errors"]:
        lines.extend(["", "## Blocking Errors", ""])
        lines.extend(f"- **[ERROR]** {e}" for e in report["errors"])
    if report["warnings"]:
        lines.extend(["", "## Engineering Warnings & Optimization Hints", ""])
        lines.extend(f"- **[WARN]** {w}" for w in report["warnings"])
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Hierarchical power-rail DAG, cascaded current, dropout & thermal auditor.")
    ap.add_argument("--spec", required=True, help="Path to design_spec.json")
    ap.add_argument("--t-amb", type=float, default=25.0, help="Default ambient temperature in C (default: 25)")
    ap.add_argument("--max-derating", type=float, default=0.80, help="Warn above this utilization ratio (default: 0.80)")
    ap.add_argument("--out-md", help="Write Markdown report to this path")
    ap.add_argument("--out-svg", help="Write vector SVG power-tree diagram to this path")
    ap.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    report = audit_power_tree(spec, t_amb_default=args.t_amb, max_derating=args.max_derating)

    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_markdown(report), encoding="utf-8")
    if args.out_svg:
        p = Path(args.out_svg)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_svg(report), encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        s = report.get("summary") or {}
        print(
            f"[POWER-TREE] {'PASS' if report['ok'] else 'FAIL'} | Rails={s.get('railCount', 0)} "
            f"| Input={s.get('totalInputTypMa', 0)}/{s.get('totalInputPeakMa', 0)} mA "
            f"| Eff={s.get('systemEffPeakPct', 0)}% | Heat={s.get('totalHeatPeakW', 0)} W"
        )
        for r in report.get("rails") or []:
            print(
                f"  - {r['net']:8s} <- {r['parent']:6s} ({r['regulator_type']:6s}): "
                f"{r['total_typ_ma']:6.1f}/{r['total_peak_ma']:6.1f} mA | Util={r['utilization_pct']:5.1f}% "
                f"| P={r['p_diss_peak_w']:.2f}W | Tj={r['t_j_peak_c']:5.1f}C [{r['status']}]"
            )
        for w in report["warnings"]:
            print(f"  [WARN]  {w}")
        for e in report["errors"]:
            print(f"  [ERROR] {e}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
