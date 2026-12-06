#!/usr/bin/env python3
"""
sch_power_integrity.py - Pre-EDA Schematic Power-Rail, Decoupling & Pull-Up Voltage Auditor (`eda_skill.py sch-pwr`).

Scans declarative `sch_plans/*_plan.json` (plus optional `design_spec.json`) to catch schematic power bugs
before launching EasyEDA Pro:
  1. Active IC Decoupling Check: verifies every active IC (`U*`) powered by a supply rail has at least
     one decoupling capacitor (`C*`) on that rail on the same sheet.
  2. Voltage Regulator Input/Output Cap Check: detects regulator ICs bridging two supply rails (e.g. `5V` -> `3V3`)
     and ensures both input and output rails have capacitors present.
  3. Over-Voltage Pull-Up Trap: flags pull-up resistors tying `I2C`/`SPI`/`NRST`/`BOOT` signals to a rail
     higher than `mcu_vdd_v + 0.3V` (e.g. pulling 3.3V I2C up to 5V!).
  4. Same-Rail Passive Short: flags any 2-pin capacitor/resistor whose both pins connect to the exact same net.
  5. Emits `SCH_POWER_INTEGRITY.md`.

Usage:
  python scripts/sch_power_integrity.py --plans sch_plans/*_plan.json --spec design_spec.json --out-md SCH_POWER_INTEGRITY.md
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

GND_RE = re.compile(r"^(GND|AGND|DGND|PGND|VSS)$", re.IGNORECASE)
PWR_RAIL_RE = re.compile(r"^(VBUS|VIN|VBAT|VCC|VDD|VM|3V3|5V|12V|24V|1V8|2V8|\+?\d+V\d*)$", re.IGNORECASE)


def _rail_voltage(net: str) -> float | None:
    u = net.upper().lstrip("+")
    m = re.match(r"^(\d+)V(\d*)$", u)
    if m:
        return float(f"{m.group(1)}.{m.group(2) or '0'}")
    if u in ("VBUS", "VCC_5V"):
        return 5.0
    if u in ("VBAT", "VBAT_RTC"):
        return 3.7
    return None


def _collect_sheet_power_nets(plan: dict) -> tuple[dict[str, set[str]], list[dict]]:
    """Map designator -> connected nets (from components.pins, connections, buses, sideStubs)."""
    comp_nets: dict[str, set[str]] = defaultdict(set)
    comps = plan.get("components") or []
    for c in comps:
        des = str(c.get("designator") or "")
        for net in (c.get("pins") or {}).values():
            n = str(net or "").strip()
            if n and n.upper() != "NC":
                comp_nets[des].add(n)
    for conn in (plan.get("connections") or []):
        net = str(conn.get("net") or "").strip()
        if not net or net.upper() == "NC":
            continue
        for ep_key in ("from", "to"):
            ep = str(conn.get(ep_key) or "")
            if "." in ep:
                comp_nets[ep.split(".", 1)[0]].add(net)
    for bus in (plan.get("buses") or []):
        net = str(bus.get("net") or "").strip()
        if not net or net.upper() == "NC":
            continue
        for tap in (bus.get("taps") or []):
            t = str(tap or "")
            if "." in t:
                comp_nets[t.split(".", 1)[0]].add(net)
    for ss in (plan.get("sideStubs") or []):
        des = str(ss.get("comp") or "")
        for p in (ss.get("pins") or []):
            n = str(p.get("net") or "").strip()
            if n and n.upper() != "NC":
                comp_nets[des].add(n)
    return comp_nets, comps


def audit_power_integrity(plan_paths: list[Path], spec: dict | None = None) -> dict:
    mcu_vdd = float(((spec or {}).get("pin_allocation") or {}).get("mcu_vdd_v", 3.3))
    issues: list[str] = []
    warnings: list[str] = []
    rails_summary: dict[str, dict] = {}
    checked_ics = 0

    for pp in plan_paths:
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        comp_nets, comps = _collect_sheet_power_nets(plan)

        # Find all decoupling caps per rail on this sheet
        caps_per_rail: dict[str, list[str]] = defaultdict(list)
        for c in comps:
            des = str(c.get("designator") or "")
            nets = comp_nets.get(des, set())
            if des.upper().startswith(("C", "R")):
                # Check explicit pins dict for same-net short
                pin_vals = [str(v).strip() for v in (c.get("pins") or {}).values() if str(v).strip() and str(v).strip().upper() != "NC"]
                if len(pin_vals) == 2 and pin_vals[0].upper() == pin_vals[1].upper():
                    issues.append(f"[{pp.name}] Shorted passive {des}: both pins tied to '{pin_vals[0]}'")
            if des.upper().startswith("C"):
                has_gnd = any(GND_RE.match(n) for n in nets)
                for n in nets:
                    if PWR_RAIL_RE.match(n) and has_gnd:
                        caps_per_rail[n.upper()].append(des)
                        rails_summary.setdefault(n.upper(), {"caps": 0, "ics": 0})["caps"] += 1

        # Audit active ICs & pull-up resistors
        for c in comps:
            des = str(c.get("designator") or "")
            nets = comp_nets.get(des, set())
            if des.upper().startswith("U"):
                pwr_nets = [n for n in nets if PWR_RAIL_RE.match(n)]
                if pwr_nets:
                    checked_ics += 1
                for pn in pwr_nets:
                    pnu = pn.upper()
                    rails_summary.setdefault(pnu, {"caps": 0, "ics": 0})["ics"] += 1
                    if not caps_per_rail.get(pnu):
                        issues.append(
                            f"[{pp.name}] Active IC {des} powered by '{pn}' has 0 decoupling capacitors (C* to GND) on this sheet"
                        )
            elif des.upper().startswith("R"):
                pwr_nets = [n for n in nets if PWR_RAIL_RE.match(n)]
                sig_nets = [n for n in nets if not PWR_RAIL_RE.match(n) and not GND_RE.match(n)]
                if len(pwr_nets) == 1 and len(sig_nets) == 1:
                    rv = _rail_voltage(pwr_nets[0])
                    sig_u = sig_nets[0].upper()
                    if rv is not None and rv > mcu_vdd + 0.3 and any(k in sig_u for k in ("I2C", "SDA", "SCL", "NRST", "BOOT", "SPI", "SWD")):
                        issues.append(
                            f"[{pp.name}] Over-voltage pull-up {des}: pulls '{sig_nets[0]}' to '{pwr_nets[0]}' ({rv}V) > MCU VDD ({mcu_vdd}V)"
                        )

    return {
        "passed": len(issues) == 0,
        "sheetsAudited": len(plan_paths),
        "icsAudited": checked_ics,
        "railsSummary": rails_summary,
        "issues": issues,
        "warnings": warnings,
    }


def render_md(res: dict) -> str:
    verdict = "PASS" if res["passed"] else "FAIL"
    lines = [
        "# Schematic Power-Integrity & Decoupling Audit",
        "",
        f"- **Status**: **{verdict}**",
        f"- **Sheets Audited**: `{res['sheetsAudited']}` | **Active ICs Checked**: `{res['icsAudited']}`",
        "",
        "## Power Rail Decoupling Summary",
        "",
        "| Power Rail | Connected Active ICs | Bypass Caps to GND |",
        "| :--- | ---: | ---: |",
    ]
    for rail, st in sorted(res["railsSummary"].items()):
        lines.append(f"| `{rail}` | {st['ics']} | {st['caps']} |")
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
    ap = argparse.ArgumentParser(description="Pre-EDA schematic power-rail decoupling & pull-up voltage auditor")
    ap.add_argument("--plans", nargs="+", required=True, help="One or more sch_page_plan.json files")
    ap.add_argument("--spec", help="Optional design_spec.json (for mcu_vdd_v over-voltage pull-up check)")
    ap.add_argument("--out-md", help="Output Markdown audit report")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig")) if (args.spec and Path(args.spec).exists()) else None
    res = audit_power_integrity([Path(p) for p in args.plans], spec)
    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_md(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[sch-pwr] {verdict} | {res['sheetsAudited']} sheets | ICs={res['icsAudited']} | "
            f"rails={len(res['railsSummary'])} | issues={len(res['issues'])}"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
