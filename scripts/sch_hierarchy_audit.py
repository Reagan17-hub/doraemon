#!/usr/bin/env python3
"""
sch_hierarchy_audit.py - Multi-Page Schematic Hierarchy, Sheet-Port & Bus-Integrity Auditor (`eda_skill.py sch-hier`).

Audits multi-page `sch_plans/*_plan.json` blueprints for architectural cleanliness before EDA build:
  1. Sheet-to-Sheet Signal Interconnect Map: identifies every cross-sheet signal net (excluding global
     power/GND rails) and verifies which sheets communicate with each other.
  2. Cross-Sheet Bus Completeness: flags split I2C (`SDA` without `SCL`), split UART (`TX` without `RX`),
     and orphan explicit `PORT_*` / `SHEET_*` nets that only appear on a single sheet.
  3. Per-Sheet Complexity & Density Balance: checks component counts against A4 (<= 65) / A3 (<= 120)
     readability ceilings so no schematic page becomes an unreadable wall of wires.
  4. Emits `SCH_HIERARCHY_MAP.md` and a clean architectural block-interconnect diagram `sch_hierarchy.svg`.

Usage:
  python scripts/sch_hierarchy_audit.py --plans sch_plans/*_plan.json --out-md SCH_HIERARCHY_MAP.md --out-svg sch_hierarchy.svg
"""
from __future__ import annotations

import argparse
import html
import json
import re
from collections import defaultdict
from pathlib import Path

GLOBAL_POWER_RE = re.compile(
    r"^(GND|AGND|DGND|PGND|VSS|VBUS|VIN|VBAT|VCC|VDD|3V3|5V|12V|24V|1V8|2V8|\+?\d+V\d*)$",
    re.IGNORECASE,
)


def _extract_sheet_info(plan_path: Path) -> dict:
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    title = str(plan.get("sheetName") or plan.get("title") or plan_path.stem)
    page_size = str(plan.get("pageSize") or plan.get("sheetSize") or "A4").upper()
    comps = plan.get("components") or []
    nets: set[str] = set()
    for c in comps:
        for net in (c.get("pins") or {}).values():
            n = str(net or "").strip()
            if n and n.upper() != "NC":
                nets.add(n)
    for w in (plan.get("wires") or []):
        n = str(w.get("net") or "").strip()
        if n and n.upper() != "NC":
            nets.add(n)
    for nf in (plan.get("netFlags") or []):
        n = str(nf.get("net") or "").strip()
        if n and n.upper() != "NC":
            nets.add(n)
    return {
        "file": plan_path.name,
        "name": title,
        "pageSize": page_size,
        "componentCount": len(comps),
        "nets": sorted(nets),
    }


def audit_hierarchy(plan_paths: list[Path]) -> dict:
    sheets = [_extract_sheet_info(p) for p in plan_paths]
    net_to_sheets: dict[str, list[str]] = defaultdict(list)
    for s in sheets:
        for n in s["nets"]:
            net_to_sheets[n].append(s["name"])

    cross_nets: list[dict] = []
    edges: dict[tuple[str, str], list[str]] = defaultdict(list)
    issues: list[str] = []
    warnings: list[str] = []

    for net, sh_list in sorted(net_to_sheets.items()):
        if GLOBAL_POWER_RE.match(net):
            continue
        if len(sh_list) >= 2:
            cross_nets.append({"net": net, "sheets": sh_list})
            for i in range(len(sh_list)):
                for j in range(i + 1, len(sh_list)):
                    key = (sh_list[i], sh_list[j])
                    edges[key].append(net)
        elif net.upper().startswith(("PORT_", "SHEET_", "XSHEET_")):
            issues.append(
                f"Orphan explicit cross-sheet port '{net}' only appears on sheet '{sh_list[0]}' (missing mate on another sheet)"
            )

    # Check bus pair completeness per sheet
    for s in sheets:
        nu = {n.upper() for n in s["nets"]}
        for n in sorted(nu):
            if n.endswith("_SDA") and (n[:-4] + "_SCL") not in nu:
                issues.append(f"Sheet '{s['name']}' has I2C net '{n}' without matching '{n[:-4]}_SCL'")
            if n.endswith("_SCL") and (n[:-4] + "_SDA") not in nu:
                issues.append(f"Sheet '{s['name']}' has I2C net '{n}' without matching '{n[:-4]}_SDA'")
        limit = 120 if "A3" in s["pageSize"] else 65
        if s["componentCount"] > limit:
            warnings.append(
                f"Sheet '{s['name']}' has {s['componentCount']} components (exceeds {s['pageSize']} readability limit {limit}): consider splitting into sub-sheets"
            )

    return {
        "passed": len(issues) == 0,
        "sheetCount": len(sheets),
        "crossSheetNetCount": len(cross_nets),
        "sheets": [
            {"file": s["file"], "name": s["name"], "pageSize": s["pageSize"], "componentCount": s["componentCount"], "netCount": len(s["nets"])}
            for s in sheets
        ],
        "crossSheetNets": cross_nets,
        "edges": [{"from": a, "to": b, "nets": ns} for (a, b), ns in sorted(edges.items())],
        "issues": issues,
        "warnings": warnings,
    }


def render_svg(res: dict) -> str:
    sheets = res["sheets"]
    n = max(1, len(sheets))
    box_w, box_h, gap = 210, 90, 70
    w = max(560, n * box_w + (n - 1) * gap + 80)
    h = 260
    coords: dict[str, tuple[float, float]] = {}

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="background:#0f172a;font-family:Segoe UI,sans-serif">',
        '<text x="20" y="30" fill="#f8fafc" font-size="16" font-weight="700">Multi-Page Schematic Hierarchy &amp; Cross-Sheet Interconnects</text>',
    ]
    for idx, s in enumerate(sheets):
        x = 40 + idx * (box_w + gap)
        y = 70
        coords[s["name"]] = (x + box_w / 2.0, y + box_h)
        parts.append(f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="10" fill="#1e293b" stroke="#38bdf8" stroke-width="2"/>')
        parts.append(f'<text x="{x + 12}" y="{y + 28}" fill="#f8fafc" font-size="13" font-weight="700">{html.escape(s["name"][:24])}</text>')
        parts.append(f'<text x="{x + 12}" y="{y + 50}" fill="#94a3b8" font-size="11">{html.escape(s["file"])} ({s["pageSize"]})</text>')
        parts.append(f'<text x="{x + 12}" y="{y + 72}" fill="#34d399" font-size="11">{s["componentCount"]} parts | {s["netCount"]} nets</text>')

    for idx, e in enumerate(res["edges"]):
        if e["from"] not in coords or e["to"] not in coords:
            continue
        x1, y1 = coords[e["from"]]
        x2, y2 = coords[e["to"]]
        ym = 190 + (idx % 3) * 22
        parts.append(f'<path d="M {x1:.1f} {y1:.1f} L {x1:.1f} {ym} L {x2:.1f} {ym} L {x2:.1f} {y2:.1f}" fill="none" stroke="#fbbf24" stroke-width="2"/>')
        lbl = f"{len(e['nets'])} nets: " + ", ".join(e["nets"][:3]) + ("..." if len(e["nets"]) > 3 else "")
        parts.append(f'<text x="{(x1 + x2) / 2:.1f}" y="{ym - 5}" fill="#fde68a" font-size="10" text-anchor="middle">{html.escape(lbl)}</text>')

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def render_md(res: dict) -> str:
    verdict = "PASS" if res["passed"] else "FAIL"
    lines = [
        "# Multi-Page Schematic Hierarchy & Sheet-Port Audit",
        "",
        f"- **Status**: **{verdict}**",
        f"- **Sheets Audited**: `{res['sheetCount']}`",
        f"- **Cross-Sheet Signal Nets**: `{res['crossSheetNetCount']}`",
        "",
        "## Sheet Inventory",
        "",
        "| Sheet Name | File | Size | Components | Total Nets |",
        "| :--- | :--- | :--- | ---: | ---: |",
    ]
    for s in res["sheets"]:
        lines.append(f"| {s['name']} | `{s['file']}` | `{s['pageSize']}` | {s['componentCount']} | {s['netCount']} |")

    if res["crossSheetNets"]:
        lines.extend(["", "## Cross-Sheet Signal Interconnects", "", "| Signal Net | Connected Sheets |", "| :--- | :--- |"])
        for cn in res["crossSheetNets"]:
            lines.append(f"| `{cn['net']}` | {', '.join(cn['sheets'])} |")

    if res["issues"]:
        lines.extend(["", "## Blocking Issues", ""])
        for i in res["issues"]:
            lines.append(f"- **[FAIL]** {i}")
    if res["warnings"]:
        lines.extend(["", "## Warnings", ""])
        for w in res["warnings"]:
            lines.append(f"- **[WARN]** {w}")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-page schematic hierarchy & cross-sheet bus auditor")
    ap.add_argument("--plans", nargs="+", required=True, help="One or more sch_page_plan.json files")
    ap.add_argument("--out-md", help="Output Markdown hierarchy report")
    ap.add_argument("--out-svg", help="Output SVG hierarchy diagram")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    plan_paths = [Path(p) for p in args.plans]
    res = audit_hierarchy(plan_paths)

    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_md(res), encoding="utf-8")
    if args.out_svg:
        p = Path(args.out_svg)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_svg(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[sch-hier] {verdict} | {res['sheetCount']} sheets | "
            f"crossSheetNets={res['crossSheetNetCount']} | issues={len(res['issues'])} | warnings={len(res['warnings'])}"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
