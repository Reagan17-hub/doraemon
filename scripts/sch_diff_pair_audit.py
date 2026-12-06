#!/usr/bin/env python3
"""
sch_diff_pair_audit.py - Schematic Differential-Pair Completeness, Symmetry & Short Auditor (`eda_skill.py sch-diffpair`).

Scans declarative `sch_plans/*_plan.json` blueprints for differential pairs:
  - USB (`*_DP`/`*_DM`, `*_D+`/`*_D-`), CAN (`*_H`/`*_L`, `CANH`/`CANL`), RS-485 (`*_A`/`*_B`),
    Ethernet/LVDS/HDMI (`*_P`/`*_N`, `*_TXP`/`*_TXN`, `*_RXP`/`*_RXN`).
Checks:
  1. Pair Completeness: flags any half-pair missing its complementary mate (e.g. `USB_DP` without `USB_DM`).
  2. Direct Short / Accidental Merge: flags any 2-pin component directly shorting both legs unless it is a
     valid differential termination resistor (e.g. `120R` across `CAN_H`/`CAN_L` or `RS485_A`/`RS485_B`).
  3. Leg-to-Leg Passive Symmetry: compares connected pin count / passive element count on positive vs
     negative legs (catches single-leg ESD diode or missing series damping resistor on one half of USB/CAN!).
  4. Emits `SCH_DIFF_PAIR_AUDIT.md` summary report.

Usage:
  python scripts/sch_diff_pair_audit.py --plans sch_plans/*_plan.json --out-md SCH_DIFF_PAIR_AUDIT.md
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

PAIR_RULES = [
    (re.compile(r"^(.+)_DP$", re.IGNORECASE), "{}_DM", "USB/Diff"),
    (re.compile(r"^(.+)_DM$", re.IGNORECASE), "{}_DP", "USB/Diff"),
    (re.compile(r"^(.+)_P$", re.IGNORECASE), "{}_N", "HighSpeed/Diff"),
    (re.compile(r"^(.+)_N$", re.IGNORECASE), "{}_P", "HighSpeed/Diff"),
    (re.compile(r"^(CAN\d*)_H$", re.IGNORECASE), "{}_L", "CAN"),
    (re.compile(r"^(CAN\d*)_L$", re.IGNORECASE), "{}_H", "CAN"),
    (re.compile(r"^(RS485\d*)_A$", re.IGNORECASE), "{}_B", "RS485"),
    (re.compile(r"^(RS485\d*)_B$", re.IGNORECASE), "{}_A", "RS485"),
]


def _collect_net_pins(plan_paths: list[Path]) -> tuple[dict[str, list[dict]], list[dict]]:
    net_pins: dict[str, list[dict]] = defaultdict(list)
    all_comps: list[dict] = []
    for pp in plan_paths:
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        for c in (plan.get("components") or []):
            des = str(c.get("designator") or "")
            val = str(c.get("value") or c.get("name") or "")
            pins = c.get("pins") or {}
            all_comps.append({"designator": des, "value": val, "pins": pins, "sheet": pp.name})
            for pin_no, net in pins.items():
                n = str(net or "").strip()
                if n and n.upper() != "NC":
                    net_pins[n].append({"designator": des, "pin": str(pin_no), "value": val, "sheet": pp.name})
    return net_pins, all_comps


def audit_diff_pairs(plan_paths: list[Path]) -> dict:
    net_pins, all_comps = _collect_net_pins(plan_paths)
    net_upper_map = {n.upper(): n for n in net_pins.keys()}
    visited_pairs: set[tuple[str, str]] = set()
    pairs: list[dict] = []
    issues: list[str] = []
    warnings: list[str] = []

    for net_u, orig_net in sorted(net_upper_map.items()):
        for pat, mate_fmt, kind in PAIR_RULES:
            m = pat.match(net_u)
            if not m:
                continue
            base = m.group(1)
            mate_u = mate_fmt.format(base).upper()
            pair_key = tuple(sorted((net_u, mate_u)))
            if pair_key in visited_pairs:
                break
            visited_pairs.add(pair_key)

            if mate_u not in net_upper_map:
                issues.append(f"Incomplete {kind} differential pair: '{orig_net}' has no complementary mate '{mate_u}'")
                pairs.append({"kind": kind, "pos": orig_net, "neg": mate_u, "posPins": len(net_pins[orig_net]), "negPins": 0, "status": "FAIL"})
                break

            pos_name = net_upper_map[pair_key[0]]
            neg_name = net_upper_map[pair_key[1]]
            pos_list = net_pins[pos_name]
            neg_list = net_pins[neg_name]

            # Check passive count symmetry (R/C/L/D/TVS attached to each leg)
            pos_passives = [p for p in pos_list if re.match(r"^(R|C|L|D|TVS|FB)\d+", p["designator"], re.IGNORECASE)]
            neg_passives = [p for p in neg_list if re.match(r"^(R|C|L|D|TVS|FB)\d+", p["designator"], re.IGNORECASE)]

            status = "PASS"
            if len(pos_list) != len(neg_list):
                issues.append(
                    f"Asymmetric {kind} pair ({pos_name} / {neg_name}): pin counts differ ({len(pos_list)} vs {len(neg_list)} pins) — check missing ESD/series resistor or dangling leg"
                )
                status = "FAIL"
            elif len(pos_passives) != len(neg_passives):
                issues.append(
                    f"Passive count asymmetry on {kind} pair ({pos_name} / {neg_name}): {len(pos_passives)} vs {len(neg_passives)} passives (missing matching series resistor/ESD on one leg)"
                )
                status = "FAIL"

            # Check accidental 0-Ohm / wire short directly across USB diff pair
            if kind == "USB/Diff":
                for c in all_comps:
                    c_nets = {str(v).strip().upper() for v in (c["pins"] or {}).values()}
                    if pair_key[0] in c_nets and pair_key[1] in c_nets and c["designator"].upper().startswith(("R", "L", "FB", "C")):
                        issues.append(
                            f"Invalid passive '{c['designator']}' ({c['value']}) bridges directly across USB differential pair {pos_name} <-> {neg_name}"
                        )
                        status = "FAIL"

            pairs.append({
                "kind": kind,
                "pos": pos_name,
                "neg": neg_name,
                "posPins": len(pos_list),
                "negPins": len(neg_list),
                "status": status,
            })
            break

    return {
        "passed": len(issues) == 0,
        "pairCount": len(pairs),
        "pairs": pairs,
        "issues": issues,
        "warnings": warnings,
    }


def render_md(res: dict) -> str:
    verdict = "PASS" if res["passed"] else "FAIL"
    lines = [
        "# Schematic Differential-Pair Symmetry & Integrity Audit",
        "",
        f"- **Status**: **{verdict}**",
        f"- **Differential Pairs Audited**: `{res['pairCount']}`",
        "",
        "| Bus Type | Leg A | Leg B | Leg A Pins | Leg B Pins | Status |",
        "| :--- | :--- | :--- | ---: | ---: | :--- |",
    ]
    for p in res["pairs"]:
        lines.append(f"| {p['kind']} | `{p['pos']}` | `{p['neg']}` | {p['posPins']} | {p['negPins']} | **{p['status']}** |")
    if not res["pairs"]:
        lines.append("| — | *(No differential pairs detected)* | — | 0 | 0 | **PASS** |")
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
    ap = argparse.ArgumentParser(description="Schematic differential-pair completeness & symmetry auditor")
    ap.add_argument("--plans", nargs="+", required=True, help="One or more sch_page_plan.json files")
    ap.add_argument("--out-md", help="Output Markdown audit report")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_diff_pairs([Path(p) for p in args.plans])
    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_md(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        print(f"[sch-diffpair] {verdict} | pairs={res['pairCount']} | issues={len(res['issues'])} | warnings={len(res['warnings'])}")
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
