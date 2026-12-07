#!/usr/bin/env python3
"""
sch_module_wire_router.py - Intra-Module Real-Wire Connectivity Auditor & Auto-Router (`eda_skill.py sch-wire`).

Enforces and automates the Golden Schematic Rule:
  "Every net shared by >= 2 pins inside the SAME functional block MUST be connected by REAL
   orthogonal copper wires (`connections` or T-junction-split `buses`), NEVER by disconnected
   floating `sideStubs` / `staircases` net-label islands!"

Subcommands:
  - `audit`: Audits one or more `sch_page_plan.json` files, computes Intra-Module Real-Wire Coverage %,
             and fails (exit 1) if any intra-module net relies solely on disconnected floating stubs.
  - `route`: Upgrades a `sch_page_plan.json` in-place or to `--out`:
             * 2-pin intra-module stub-only nets -> promoted to real orthogonal `connections[]` (`HV`/`VH`/`HVH`).
             * 3+ pin intra-module stub-only nets -> promoted to unified 10-grid T-junction-split `buses[]`.
             * Cross-block / cross-page net stubs are preserved cleanly!

Usage:
  python scripts/sch_module_wire_router.py audit --plans sch_plans/P1_plan.json [--out-md SCH_MODULE_WIRING_AUDIT.md]
  python scripts/sch_module_wire_router.py route --plan P1_raw.json --out P1_wired.json
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import defaultdict
from pathlib import Path


def _snap10(v: float) -> int:
    return int(round(v / 10.0) * 10)


def _norm_pin(ref: str) -> tuple[str, str]:
    if "." not in ref:
        return ref.strip(), ""
    d, p = ref.split(".", 1)
    return d.strip(), p.strip().upper()


def _assign_blocks(plan: dict) -> dict[str, str]:
    """Map each component designator to its enclosing block ID (or '__UNBLOCKED__')."""
    blocks = plan.get("blocks") or []
    comp_block: dict[str, str] = {}
    for c in plan.get("components") or []:
        des = str(c.get("designator") or "").strip()
        if not des:
            continue
        x = float(c.get("x", 0))
        y = float(c.get("y", 0))
        assigned = "__SHEET__"
        for idx, b in enumerate(blocks):
            bx, by = float(b.get("x", 0)), float(b.get("y", 0))
            bw, bh = float(b.get("width", 0)), float(b.get("height", 0))
            if bx <= x <= bx + bw and by <= y <= by + bh:
                assigned = str(b.get("id") or b.get("title") or f"BLK_{idx + 1}")
                break
        comp_block[des] = assigned
    return comp_block


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        if x not in self.parent:
            self.parent[x] = x
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb


def analyze_plan(plan: dict) -> dict:
    """Analyze intra-module real-wire vs floating-stub connectivity on a single page plan."""
    comp_block = _assign_blocks(plan)
    comp_pos: dict[str, tuple[float, float]] = {
        str(c.get("designator") or "").strip(): (float(c.get("x", 0)), float(c.get("y", 0)))
        for c in (plan.get("components") or [])
        if c.get("designator")
    }

    # Collect all pin memberships per (block, net) and track real physical wire connectivity via UnionFind
    block_net_pins: dict[tuple[str, str], set[str]] = defaultdict(set)
    net_all_blocks: dict[str, set[str]] = defaultdict(set)
    wire_uf: dict[str, _UnionFind] = defaultdict(_UnionFind)
    stub_pins_by_net: dict[str, set[str]] = defaultdict(set)

    def _record(net: str, ref: str, is_stub: bool = False) -> str | None:
        net = str(net or "").strip()
        if not net:
            return None
        des, pin = _norm_pin(ref)
        if not des or not pin or des not in comp_block:
            return None
        norm = f"{des}.{pin}"
        blk = comp_block[des]
        block_net_pins[(blk, net)].add(norm)
        net_all_blocks[net].add(blk)
        if is_stub:
            stub_pins_by_net[net].add(norm)
        return norm

    # 1. Explicit pin-to-pin connections (REAL physical wires)
    for conn in plan.get("connections") or []:
        net = str(conn.get("net") or "").strip() or f"__ANON_{conn.get('from')}_{conn.get('to')}"
        p1 = _record(net, str(conn.get("from") or ""))
        p2 = _record(net, str(conn.get("to") or ""))
        if p1 and p2:
            wire_uf[net].union(p1, p2)

    # 2. Unified T-junction-split buses (REAL physical wires)
    for bus in plan.get("buses") or []:
        net = str(bus.get("net") or "").strip()
        taps = []
        for t in bus.get("taps") or []:
            pt = _record(net, str(t))
            if pt:
                taps.append(pt)
        for i in range(len(taps) - 1):
            wire_uf[net].union(taps[i], taps[i + 1])

    # 3. SideStubs & Staircases (FLOATING net-label stubs, NOT physical inter-pin wires)
    for ss in plan.get("sideStubs") or []:
        des = str(ss.get("comp") or "").strip()
        for item in ss.get("pins") or []:
            net = str(item.get("net") or "").strip()
            pin = str(item.get("pin") or "").strip()
            if des and pin and net:
                _record(net, f"{des}.{pin}", is_stub=True)

    for sc in plan.get("staircases") or []:
        des = str(sc.get("comp") or "").strip()
        for item in sc.get("pins") or []:
            net = str(item.get("net") or "").strip()
            pin = str(item.get("pin") or "").strip()
            if des and pin and net:
                _record(net, f"{des}.{pin}", is_stub=True)

    # Evaluate every (block, net) that has >= 2 pins inside the same module
    total_intra_nets = 0
    fully_wired_nets = 0
    unwired_intra: list[dict] = []

    for (blk, net), pins in sorted(block_net_pins.items()):
        if len(pins) < 2:
            continue
        total_intra_nets += 1
        uf = wire_uf[net]
        clusters: dict[str, list[str]] = defaultdict(list)
        for p in sorted(pins):
            clusters[uf.find(p)].append(p)

        if len(clusters) == 1:
            fully_wired_nets += 1
        else:
            unwired_intra.append({
                "block": blk,
                "net": net,
                "pins": sorted(pins),
                "disconnected_islands": [sorted(v) for v in clusters.values()],
                "crosses_other_blocks": len(net_all_blocks[net]) > 1,
                "stub_pins": sorted(p for p in pins if p in stub_pins_by_net[net]),
            })

    coverage_pct = 100.0 if total_intra_nets == 0 else round((fully_wired_nets / total_intra_nets) * 100.0, 1)
    return {
        "pageName": plan.get("pageName") or "P1",
        "passed": len(unwired_intra) == 0,
        "total_intra_module_nets": total_intra_nets,
        "fully_wired_intra_nets": fully_wired_nets,
        "coverage_pct": coverage_pct,
        "unwired_intra_nets": unwired_intra,
        "comp_pos": comp_pos,
        "comp_block": comp_block,
    }


def route_intra_module_wires(plan: dict) -> tuple[dict, dict]:
    """Promote all disconnected intra-module stub islands to real orthogonal wires/buses."""
    upgraded = copy.deepcopy(plan)
    before = analyze_plan(upgraded)
    if before["passed"]:
        return upgraded, {"promoted_connections": 0, "promoted_buses": 0, "removed_stubs": 0, "before": before, "after": before}

    blocks_by_id: dict[str, dict] = {}
    for idx, b in enumerate(upgraded.get("blocks") or []):
        bid = str(b.get("id") or b.get("title") or f"BLK_{idx + 1}")
        blocks_by_id[bid] = b

    comp_pos = before["comp_pos"]
    connections = upgraded.setdefault("connections", [])
    buses = upgraded.setdefault("buses", [])

    # Track (comp, pin, net) stubs that can be safely removed once real-wired
    stubs_to_remove: set[tuple[str, str, str]] = set()
    promoted_conns = 0
    promoted_buses = 0

    for item in before["unwired_intra_nets"]:
        blk = item["block"]
        net = item["net"]
        islands = item["disconnected_islands"]
        all_pins = item["pins"]
        crosses_out = item["crosses_other_blocks"]

        # Sort pins left-to-right (then bottom-to-top) by component anchor for clean orthogonal flow
        def _pin_xy(ref: str) -> tuple[float, float]:
            des, _ = _norm_pin(ref)
            return comp_pos.get(des, (0.0, 0.0))

        ordered_pins = sorted(all_pins, key=lambda r: (_pin_xy(r)[0], _pin_xy(r)[1], r))

        if len(ordered_pins) == 2:
            p1, p2 = ordered_pins[0], ordered_pins[1]
            x1, y1 = _pin_xy(p1)
            x2, y2 = _pin_xy(p2)
            # Choose HV vs VH vs HVH cleanly based on relative placement
            if abs(x1 - x2) >= abs(y1 - y2):
                route = "HV"
            else:
                route = "VH"
            connections.append({"net": net, "from": p1, "to": p2, "route": route})
            promoted_conns += 1
        else:
            # 3+ pins inside same module -> emit ONE unified T-junction-split horizontal bus
            # Pick a 10-grid trunk Y near the top/bottom of the pin span inside the block
            ys = [_pin_xy(p)[1] for p in ordered_pins]
            avg_y = sum(ys) / len(ys)
            binfo = blocks_by_id.get(blk)
            if binfo:
                by = float(binfo.get("y", 0))
                bh = float(binfo.get("height", 300))
                # Place trunk cleanly inside block bounds, offset by 20 from average component row
                trunk_y = _snap10(min(by + bh - 40, max(by + 40, avg_y + 30)))
            else:
                trunk_y = _snap10(avg_y + 30)

            buses.append({
                "net": net,
                "axis": "H",
                "fixed": trunk_y,
                "taps": ordered_pins,
            })
            promoted_buses += 1

        # Remove redundant intra-module floating stubs.
        # If the net ALSO connects to another block/page, keep at most ONE boundary stub (the rightmost pin)
        # so cross-block connectivity is preserved; otherwise remove all stubs for this net in this block.
        keep_pin = ordered_pins[-1] if crosses_out else ""
        for p in item["stub_pins"]:
            if p == keep_pin:
                continue
            des, pin_k = _norm_pin(p)
            stubs_to_remove.add((des, pin_k, net))

    removed_stubs = 0
    if stubs_to_remove:
        for key in ("sideStubs", "staircases"):
            new_groups = []
            for grp in upgraded.get(key) or []:
                des = str(grp.get("comp") or "").strip()
                kept_pins = []
                for pi in grp.get("pins") or []:
                    pk = str(pi.get("pin") or "").strip().upper()
                    pn = str(pi.get("net") or "").strip()
                    if (des, pk, pn) in stubs_to_remove:
                        removed_stubs += 1
                    else:
                        kept_pins.append(pi)
                if kept_pins:
                    g2 = dict(grp)
                    g2["pins"] = kept_pins
                    new_groups.append(g2)
            upgraded[key] = new_groups

    after = analyze_plan(upgraded)
    return upgraded, {
        "promoted_connections": promoted_conns,
        "promoted_buses": promoted_buses,
        "removed_stubs": removed_stubs,
        "before": before,
        "after": after,
    }


def _write_audit_md(results: list[dict], out_md: Path) -> None:
    lines = [
        "# Intra-Module Real-Wire Connectivity Audit",
        "",
        "| Sheet | Intra-Module Nets | Real-Wired | Coverage | Status |",
        "| --- | ---: | ---: | ---: | :---: |",
    ]
    for r in results:
        lines.append(
            f"| `{r['pageName']}` | {r['total_intra_module_nets']} | {r['fully_wired_intra_nets']} | "
            f"{r['coverage_pct']}% | **{'PASS' if r['passed'] else 'FAIL'}** |"
        )
    any_fail = [r for r in results if not r["passed"]]
    if any_fail:
        lines.extend(["", "## Disconnected Intra-Module Floating-Stub Islands (Action Required)", ""])
        for r in any_fail:
            for u in r["unwired_intra_nets"]:
                islands_s = " / ".join("[" + ", ".join(isl) + "]" for isl in u["disconnected_islands"])
                lines.append(
                    f"- **`{r['pageName']}` / `{u['block']}` / Net `{u['net']}`**: disconnected islands {islands_s} "
                    f"-> run `python scripts/eda_skill.py sch-wire route --plan <plan.json> --out <plan.json>`"
                )
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Intra-module schematic real-wire connectivity auditor & auto-router")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_aud = sub.add_parser("audit", help="Audit intra-module real-wire coverage across schematic plan(s)")
    p_aud.add_argument("--plans", nargs="+", required=True, help="One or more sch_page_plan.json files")
    p_aud.add_argument("--out-md", help="Optional Markdown report path")
    p_aud.add_argument("--json", action="store_true")

    p_rt = sub.add_parser("route", help="Auto-promote intra-module floating stubs into real orthogonal wires/buses")
    p_rt.add_argument("--plan", required=True, help="Input sch_page_plan.json")
    p_rt.add_argument("--out", required=True, help="Output upgraded sch_page_plan.json")
    p_rt.add_argument("--json", action="store_true")

    args = ap.parse_args()

    if args.cmd == "audit":
        results = []
        for p_str in args.plans:
            p = Path(p_str)
            data = json.loads(p.read_text(encoding="utf-8"))
            res = analyze_plan(data)
            res.pop("comp_pos", None)
            res.pop("comp_block", None)
            results.append(res)
        all_ok = all(r["passed"] for r in results)
        if args.out_md:
            _write_audit_md(results, Path(args.out_md))
        if args.json:
            print(json.dumps({"passed": all_ok, "sheets": results}, indent=2, ensure_ascii=False))
        else:
            tot_nets = sum(r["total_intra_module_nets"] for r in results)
            tot_wired = sum(r["fully_wired_intra_nets"] for r in results)
            pct = 100.0 if tot_nets == 0 else round(tot_wired / tot_nets * 100.0, 1)
            print(
                f"[sch-wire:audit] {'PASS' if all_ok else 'FAIL'} | Sheets={len(results)} | "
                f"IntraModuleNets={tot_wired}/{tot_nets} ({pct}% real-wired)"
            )
            for r in results:
                for u in r["unwired_intra_nets"]:
                    print(
                        f"  [FAIL] {r['pageName']} / {u['block']} / {u['net']}: "
                        f"{len(u['disconnected_islands'])} disconnected islands ({', '.join(u['pins'])})"
                    )
        return 0 if all_ok else 1

    # route mode
    in_path = Path(args.plan)
    plan = json.loads(in_path.read_text(encoding="utf-8"))
    upgraded, info = route_intra_module_wires(plan)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(upgraded, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    b = info["before"]
    a = info["after"]
    summary = {
        "passed": a["passed"],
        "before_coverage_pct": b["coverage_pct"],
        "after_coverage_pct": a["coverage_pct"],
        "promoted_connections": info["promoted_connections"],
        "promoted_buses": info["promoted_buses"],
        "removed_stubs": info["removed_stubs"],
        "out": str(out_path),
    }
    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(
            f"[sch-wire:route] {'PASS' if a['passed'] else 'FAIL'} | "
            f"Coverage {b['coverage_pct']}% -> {a['coverage_pct']}% | "
            f"+{info['promoted_connections']} conns, +{info['promoted_buses']} buses, -{info['removed_stubs']} stubs -> {out_path.name}"
        )
    return 0 if a["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
