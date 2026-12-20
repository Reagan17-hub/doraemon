#!/usr/bin/env python3
"""
sch_multipg_audit.py - Multi-page declarative schematic consistency & cross-sheet net auditor.

Validates a set of `sch_page_plan.json` files (e.g. P1_main.json, P2_matrix.json, ...)
as a single unified schematic BEFORE invoking `lceda-pro`:
  1. Runs `sch_plan_lint.py` on every individual sheet
  2. Detects cross-page duplicate component designators (e.g. R1 on both P1 and P2 -> FAIL)
  3. Detects split power-rail aliases across pages (e.g. `3V3` on P1 vs `3.3V` or `+3V3` on P2 -> FAIL)
  4. Detects near-miss cross-sheet signal typos (e.g. `L_COM0` vs `L_CMO0`, `SPI1_MOSI` vs `SPI1_MSOI`)
     while ignoring legitimate indexed bus siblings (`ROW0` vs `ROW1`)
  5. Detects incomplete indexed cross-sheet buses (e.g. P2 uses `L_COM0..7`, P1 only drives `L_COM0..6`)
  6. Optionally writes a Markdown cross-sheet net index + Mermaid sheet-interconnect diagram
     (`--write-index sch_net_index.md`)

Usage:
  python scripts/sch_multipg_audit.py --plans P1_plan.json P2_plan.json [--write-index sch_net_index.md] [--json]
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sch_plan_lint import lint_plan  # noqa: E402

RAIL_CANONICAL = {
    "3V3": "3V3", "+3V3": "3V3", "3.3V": "3V3", "+3.3V": "3V3", "VCC_3V3": "3V3", "VDD_3V3": "3V3",
    "5V": "5V", "+5V": "5V", "5.0V": "5V", "+5.0V": "5V", "VCC_5V": "5V",
    "1V8": "1V8", "+1V8": "1V8", "1.8V": "1V8", "+1.8V": "1V8",
    "12V": "12V", "+12V": "12V",
    "GND": "GND", "VSS": "GND", "DGND": "GND",
    "VBUS": "VBUS", "USB_VBUS": "VBUS", "VBUS_5V": "VBUS",
    "VBAT": "VBAT", "BATT": "VBAT", "V_BAT": "VBAT",
}

BUS_IDX_RE = re.compile(r"^(.+?)(\d+)$")


def _extract_page_nets(plan: dict) -> dict[str, list[str]]:
    """Return {net_name: [pin_refs...]} declared in a single sch_page_plan.json."""
    nets: dict[str, list[str]] = {}
    for conn in (plan.get("connections") or []):
        n = str(conn.get("net") or "").strip()
        if n:
            nets.setdefault(n, []).extend([str(conn.get("from", "")), str(conn.get("to", ""))])
    for bus in (plan.get("buses") or []):
        n = str(bus.get("net") or "").strip()
        if n:
            nets.setdefault(n, []).extend([str(t) for t in (bus.get("taps") or [])])
    for ss in (plan.get("sideStubs") or []):
        comp = str(ss.get("comp") or "").strip()
        for p in (ss.get("pins") or []):
            n = str(p.get("net") or "").strip()
            if n:
                nets.setdefault(n, []).append(f"{comp}.{p.get('pin', '')}")
    for sc in (plan.get("staircases") or []):
        comp = str(sc.get("comp") or "").strip()
        for p in (sc.get("pins") or []):
            n = str(p.get("net") or "").strip()
            if n:
                nets.setdefault(n, []).append(f"{comp}.{p.get('pin', '')}")
    return nets


def _is_indexed_sibling(a: str, b: str) -> bool:
    ma = BUS_IDX_RE.match(a)
    mb = BUS_IDX_RE.match(b)
    return bool(ma and mb and ma.group(1).upper() == mb.group(1).upper() and ma.group(2) != mb.group(2))


def audit_multipg(
    plans: list[tuple[str, dict]],
    parts_geom: dict | None = None,
    expect_cross_nets: list[str] | None = None,
) -> dict:
    failures: list[str] = []
    warnings: list[str] = []
    page_summaries: list[dict] = []

    des_pages: dict[str, list[str]] = {}
    net_pages: dict[str, dict[str, int]] = {}  # net -> {pageName: tapCount}

    for src_name, plan in plans:
        pname = str(plan.get("pageName") or Path(src_name).stem)
        res = lint_plan(plan, parts_geom=parts_geom)
        page_summaries.append({
            "pageName": pname,
            "source": src_name,
            "ok": res["ok"],
            "componentCount": res["componentCount"],
            "failureCount": len(res["failures"]),
            "warningCount": len(res["warnings"]),
        })
        for f in res["failures"]:
            failures.append(f"[{pname}] {f}")
        for w in res["warnings"]:
            warnings.append(f"[{pname}] {w}")

        for c in (plan.get("components") or []):
            des = str(c.get("designator") or "").strip()
            if des:
                des_pages.setdefault(des, []).append(pname)

        pnets = _extract_page_nets(plan)
        for n, refs in pnets.items():
            net_pages.setdefault(n, {})[pname] = len(refs)

    # 1. Cross-page duplicate designators
    dup_des = {d: pgs for d, pgs in sorted(des_pages.items()) if len(pgs) > 1}
    for d, pgs in dup_des.items():
        failures.append(f"Duplicate designator '{d}' across pages: {pgs}")

    # 2. Split power-rail aliases (e.g. 3V3 and 3.3V both used across schematic)
    canon_groups: dict[str, set[str]] = {}
    for n in net_pages:
        canon = RAIL_CANONICAL.get(n.upper())
        if canon:
            canon_groups.setdefault(canon, set()).add(n)
    for canon, variants in sorted(canon_groups.items()):
        if len(variants) > 1:
            detail = {v: sorted(net_pages[v].keys()) for v in sorted(variants)}
            failures.append(f"Split power rail alias for '{canon}': {detail} (unify exact rail net name)")

    # 3. Near-miss net-name typos across pages (especially catching cross-sheet typos)
    all_nets = sorted(net_pages.keys())
    reported_pairs: set[tuple[str, str]] = set()
    for i in range(len(all_nets)):
        a = all_nets[i]
        if a.upper() in RAIL_CANONICAL or len(a) < 4:
            continue
        for j in range(i + 1, len(all_nets)):
            b = all_nets[j]
            if b.upper() in RAIL_CANONICAL or len(b) < 4:
                continue
            if _is_indexed_sibling(a, b):
                continue
            # Ignore obvious complementary pairs like SCL/SDA, TX/RX, DP/DM, IN/OUT, P/N, EN/PG
            au, bu = a.upper(), b.upper()
            if {au[-2:], bu[-2:]} in ({"TX", "RX"}, {"DP", "DM"}, {"_P", "_N"}, {"D+", "D-"}):
                continue
            if {au[-3:], bu[-3:]} in ({"SCL", "SDA"}, {"MOS", "MIS"}, {"_IN", "OUT"}, {"CC1", "CC2"}, {"SCK", "SDA"}):
                continue
            if (au.endswith("MOSI") and bu.endswith("MISO")) or (au.endswith("MISO") and bu.endswith("MOSI")):
                continue
            if (au.endswith("_IN") and bu.endswith("_OUT")) or (au.endswith("_OUT") and bu.endswith("_IN")):
                continue
            if (au.endswith("CLK") and bu.endswith("DAT")) or (au.endswith("DAT") and bu.endswith("CLK")):
                continue
            # Ignore intentional derived series-R / filter / drain / gate child nodes (e.g. BUZZER_PWM vs BUZZER_PWM_G)
            if any(
                au == bu + suf or bu == au + suf
                for suf in ("_G", "_GATE", "_DRN", "_DRAIN", "_FILT", "_RC", "_FB", "_SW", "_N", "_P")
            ):
                continue
            ratio = difflib.SequenceMatcher(None, au, bu).ratio()
            # High similarity AND different page sets or one is single-sheet orphan
            if ratio >= 0.85 and (len(net_pages[a]) == 1 or len(net_pages[b]) == 1):
                pair = (a, b)
                if pair not in reported_pairs:
                    reported_pairs.add(pair)
                    pg_a = sorted(net_pages[a].keys())
                    pg_b = sorted(net_pages[b].keys())
                    if pg_a != pg_b:
                        failures.append(
                            f"Suspected cross-sheet net typo: '{a}' ({pg_a}) vs '{b}' ({pg_b}) (similarity={ratio:.2f})"
                        )
                    else:
                        warnings.append(
                            f"Suspected net typo on {pg_a}: '{a}' vs '{b}' (similarity={ratio:.2f})"
                        )

    # 4. Indexed bus cross-sheet completeness check
    # If a bus prefix (e.g. L_COM) has some indices shared across >=2 pages, flag indices missing from one side
    bus_families: dict[str, list[tuple[int, str]]] = {}
    for n in all_nets:
        m = BUS_IDX_RE.match(n)
        if m and len(m.group(1)) >= 2 and n.upper() not in RAIL_CANONICAL:
            bus_families.setdefault(m.group(1), []).append((int(m.group(2)), n))

    for prefix, members in sorted(bus_families.items()):
        if len(members) < 2:
            continue
        shared_pages: dict[tuple[str, ...], list[str]] = {}
        for _, n in members:
            pg_key = tuple(sorted(net_pages[n].keys()))
            shared_pages.setdefault(pg_key, []).append(n)
        # If majority of bus members span >=2 pages, any member stuck on 1 page is likely disconnected
        multi_page_members = [n for pgk, ns in shared_pages.items() if len(pgk) >= 2 for n in ns]
        single_page_members = [(pgk, n) for pgk, ns in shared_pages.items() if len(pgk) == 1 for n in ns]
        if multi_page_members and single_page_members:
            missing_desc = [f"{n}({pgk[0]})" for pgk, n in single_page_members]
            failures.append(
                f"Incomplete cross-sheet bus '{prefix}*': {len(multi_page_members)} lines connect across sheets, "
                f"but {missing_desc} appear on only 1 page"
            )

    # 5. Expected cross-sheet nets verification
    for req_net in (expect_cross_nets or []):
        pgs = sorted(net_pages.get(req_net, {}).keys())
        if len(pgs) < 2:
            failures.append(f"Expected cross-sheet net '{req_net}' found on <2 pages: {pgs}")

    cross_sheet_nets = {
        n: net_pages[n] for n in sorted(net_pages) if len(net_pages[n]) >= 2
    }

    return {
        "ok": len(failures) == 0,
        "pageCount": len(plans),
        "totalComponents": sum(p["componentCount"] for p in page_summaries),
        "totalUniqueNets": len(net_pages),
        "crossSheetNetCount": len(cross_sheet_nets),
        "pages": page_summaries,
        "crossSheetNets": cross_sheet_nets,
        "warnings": warnings,
        "failures": failures,
    }


def render_net_index_md(report: dict) -> str:
    lines = [
        "# Multi-Page Schematic Net Index",
        "",
        f"- **Pages**: {report['pageCount']}",
        f"- **Total Components**: {report['totalComponents']}",
        f"- **Unique Nets**: {report['totalUniqueNets']} ({report['crossSheetNetCount']} cross-sheet)",
        f"- **Audit Result**: {'PASS' if report['ok'] else 'FAIL'}",
        "",
        "## Sheet Summary",
        "",
        "| Page | Source | Components | Lint Status |",
        "| --- | --- | ---: | --- |",
    ]
    for p in report["pages"]:
        st = "PASS" if p["ok"] else f"FAIL ({p['failureCount']})"
        lines.append(f"| `{p['pageName']}` | `{p['source']}` | {p['componentCount']} | {st} |")

    lines.extend([
        "",
        "## Cross-Sheet Signals & Power Rails",
        "",
        "| Net | Pages (Tap Count) | Kind |",
        "| --- | --- | --- |",
    ])
    edge_counts: dict[tuple[str, str], int] = {}
    for net, pmap in report["crossSheetNets"].items():
        kind = "Power/GND" if net.upper() in RAIL_CANONICAL else "Signal/Bus"
        pdesc = ", ".join(f"`{pg}` ({cnt})" for pg, cnt in sorted(pmap.items()))
        lines.append(f"| `{net}` | {pdesc} | {kind} |")
        pgs = sorted(pmap.keys())
        for i in range(len(pgs)):
            for j in range(i + 1, len(pgs)):
                edge_counts[(pgs[i], pgs[j])] = edge_counts.get((pgs[i], pgs[j]), 0) + 1

    if edge_counts:
        lines.extend(["", "## Sheet Interconnect Graph", "", "```mermaid", "flowchart LR"])
        for (a, b), cnt in sorted(edge_counts.items()):
            lines.append(f'  "{a}" <-->|"{cnt} shared nets"| "{b}"')
        lines.append("```")

    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-page schematic cross-sheet consistency & typo auditor")
    ap.add_argument("--plans", nargs="+", type=Path, required=True, help="List of sch_page_plan.json files")
    ap.add_argument("--parts-geom", type=Path, help="Optional parts_geom.json for real symbol pin & parity checking")
    ap.add_argument("--expect-cross-net", action="append", default=[], help="Net name required to span >=2 sheets")
    ap.add_argument("--write-index", type=Path, help="Optional path to write Markdown cross-sheet net index")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    loaded: list[tuple[str, dict]] = []
    for p in args.plans:
        loaded.append((p.name, json.loads(p.read_text(encoding="utf-8-sig"))))

    parts_geom = None
    if args.parts_geom:
        parts_geom = json.loads(args.parts_geom.read_text(encoding="utf-8-sig"))

    report = audit_multipg(loaded, parts_geom=parts_geom, expect_cross_nets=args.expect_cross_net)

    if args.write_index:
        args.write_index.parent.mkdir(parents=True, exist_ok=True)
        args.write_index.write_text(render_net_index_md(report), encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"Multi-Page Schematic Audit: {report['pageCount']} pages, "
            f"{report['totalComponents']} parts, {report['crossSheetNetCount']} cross-sheet nets"
        )
        for p in report["pages"]:
            print(f"  [PAGE] {p['pageName']}: {p['componentCount']} parts ({'PASS' if p['ok'] else 'FAIL'})")
        for w in report["warnings"]:
            print(f"  [WARN] {w}")
        for f in report["failures"]:
            print(f"  [FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
