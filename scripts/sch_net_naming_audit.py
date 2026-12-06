#!/usr/bin/env python3
"""
sch_net_naming_audit.py - Schematic Net-Naming Convention, Case-Collision & Power-Alias Auditor (`eda_skill.py sch-naming`).

Prevents silent multi-page netlist disconnects before launching EasyEDA Pro:
  1. Case-Only Net Collisions (`CASE_COLLISION`): catches `I2C1_SDA` vs `i2c1_sda` across sheets.
  2. Netlist-Breaking Characters (`ILLEGAL_CHAR`): rejects whitespace or non-ASCII/parser-breaking chars
     in net names (allowed: `[A-Za-z0-9_+-./]`).
  3. Ambiguous Power-Rail Aliases (`POWER_ALIAS`): flags conflicting same-voltage aliases coexisting
     on one board without an explicit net-tie (e.g. `3V3` + `VCC_3V3` + `+3.3V`, or `5V` + `+5V`).
  4. Emits `SCH_NAMING_AUDIT.md`.

Usage:
  python scripts/sch_net_naming_audit.py --plans sch_plans/*_plan.json --out-md SCH_NAMING_AUDIT.md
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

VALID_NET_RE = re.compile(r"^[A-Za-z0-9_+\-\.\/]+$")

ALIAS_GROUPS = {
    "3.3V": {"3V3", "+3V3", "3.3V", "+3.3V", "VCC_3V3", "VDD_3V3", "3V3_MAIN"},
    "5.0V": {"5V", "+5V", "5V0", "+5V0", "5.0V", "+5.0V", "VCC_5V", "VDD_5V"},
    "1.8V": {"1V8", "+1V8", "1.8V", "+1.8V", "VCC_1V8", "VDD_1V8"},
}


def _collect_all_nets(plan_paths: list[Path]) -> dict[str, set[str]]:
    """Return net_name -> {sheet_files}."""
    nets: dict[str, set[str]] = defaultdict(set)

    def add(n: str, sheet: str) -> None:
        s = str(n or "").strip()
        if s and s.upper() != "NC":
            nets[s].add(sheet)

    for pp in plan_paths:
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        for c in (plan.get("components") or []):
            for v in (c.get("pins") or {}).values():
                add(str(v), pp.name)
        for conn in (plan.get("connections") or []):
            add(str(conn.get("net") or ""), pp.name)
        for bus in (plan.get("buses") or []):
            add(str(bus.get("net") or ""), pp.name)
        for ss in (plan.get("sideStubs") or []):
            for p in (ss.get("pins") or []):
                add(str(p.get("net") or ""), pp.name)
        for nf in (plan.get("netFlags") or []):
            add(str(nf.get("net") or ""), pp.name)
    return nets


def audit_naming(plan_paths: list[Path]) -> dict:
    net_sheets = _collect_all_nets(plan_paths)
    issues: list[str] = []
    warnings: list[str] = []

    # 1. Case-only collisions
    by_upper: dict[str, list[str]] = defaultdict(list)
    for n in sorted(net_sheets.keys()):
        by_upper[n.upper()].append(n)
        if not VALID_NET_RE.match(n):
            issues.append(f"Illegal net-name characters in '{n}' (sheets={sorted(net_sheets[n])}): use only ASCII [A-Za-z0-9_+-./]")

    for u, variants in sorted(by_upper.items()):
        if len(variants) > 1:
            issues.append(f"Case-only net-name collision: {variants} — normalize to a single canonical uppercase name '{u}'")

    # 2. Ambiguous same-voltage power rail aliases
    upper_set = set(by_upper.keys())
    for rail_label, group in ALIAS_GROUPS.items():
        found = sorted(upper_set & group)
        if len(found) > 1:
            issues.append(
                f"Ambiguous {rail_label} power-rail aliases coexist: {found} — unify to one canonical rail name (e.g. '{found[0]}')"
            )

    return {
        "passed": len(issues) == 0,
        "sheetsAudited": len(plan_paths),
        "uniqueNetCount": len(net_sheets),
        "issues": issues,
        "warnings": warnings,
    }


def render_md(res: dict) -> str:
    verdict = "PASS" if res["passed"] else "FAIL"
    lines = [
        "# Schematic Net-Naming & Power-Alias Hygiene Audit",
        "",
        f"- **Status**: **{verdict}**",
        f"- **Sheets Audited**: `{res['sheetsAudited']}` | **Unique Nets**: `{res['uniqueNetCount']}`",
        "",
    ]
    if res["issues"]:
        lines.extend(["## Blocking Issues", ""])
        for i in res["issues"]:
            lines.append(f"- **[FAIL]** {i}")
    else:
        lines.extend(["## Verdict", "", "- All net names are ASCII-safe, case-consistent, and free of ambiguous power-rail aliases."])
    if res["warnings"]:
        lines.extend(["", "## Warnings", ""])
        for w in res["warnings"]:
            lines.append(f"- **[WARN]** {w}")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Schematic net-naming, case-collision & power-alias auditor")
    ap.add_argument("--plans", nargs="+", required=True, help="One or more sch_page_plan.json files")
    ap.add_argument("--out-md", help="Output Markdown audit report")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_naming([Path(p) for p in args.plans])
    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_md(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        print(f"[sch-naming] {verdict} | sheets={res['sheetsAudited']} | nets={res['uniqueNetCount']} | issues={len(res['issues'])}")
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
