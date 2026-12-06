#!/usr/bin/env python3
"""
sch_pin_fanout_audit.py - Schematic Net Fanout, Single-Pin Dangling & Floating Control-Pin Auditor (`eda_skill.py sch-fanout`).

Scans multi-page `sch_plans/*_plan.json` blueprints before EDA build:
  1. Single-Pin Dangling Signal Net (`DANGLING_NET`): flags any signal net (excluding global power/GND,
     `NC`, and explicit test points) that touches only 1 component pin across the entire schematic.
  2. Floating Critical Control Pin (`FLOATING_CTRL`): verifies `NRST`, `BOOT0`, and `SPI*_CS` signals
     have at least one pull-up/pull-down resistor (`R*` tied to a power rail or `GND`).
  3. High-Fanout Clock/Signal Advisory (`HIGH_FANOUT`): warns when a clock/bus net (`CLK`/`SCK`/`MCLK`)
     drives > 8 pins without buffering.
  4. Emits `SCH_FANOUT_AUDIT.md`.

Usage:
  python scripts/sch_pin_fanout_audit.py --plans sch_plans/*_plan.json --out-md SCH_FANOUT_AUDIT.md
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

GLOBAL_PWR_RE = re.compile(
    r"^(GND|AGND|DGND|PGND|VSS|VBUS|VIN|VBAT|VCC|VDD|VM|3V3|5V|12V|24V|1V8|2V8|\+?\d+V\d*)$",
    re.IGNORECASE,
)
CTRL_PULL_RE = re.compile(r"^(NRST|RESET|BOOT0|SPI\d*_CS\d*)$", re.IGNORECASE)
CLK_RE = re.compile(r"(CLK|SCK|MCLK|BCLK|XTAL)", re.IGNORECASE)


def _extract_pin_graph(plan_paths: list[Path]) -> tuple[dict[str, set[tuple[str, str]]], dict[str, set[str]]]:
    """Return (net -> {(des, pin)}, comp -> {nets})."""
    net_pins: dict[str, set[tuple[str, str]]] = defaultdict(set)
    comp_nets: dict[str, set[str]] = defaultdict(set)

    def add_pin(des: str, pin: str, net: str) -> None:
        n = str(net or "").strip()
        if not des or not n or n.upper() == "NC":
            return
        net_pins[n].add((des, str(pin)))
        comp_nets[des].add(n)

    for pp in plan_paths:
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        for c in (plan.get("components") or []):
            des = str(c.get("designator") or "")
            for pno, net in (c.get("pins") or {}).items():
                add_pin(des, str(pno), str(net))
        for conn in (plan.get("connections") or []):
            net = str(conn.get("net") or "")
            for k in ("from", "to"):
                ep = str(conn.get(k) or "")
                if "." in ep:
                    d, p = ep.split(".", 1)
                    add_pin(d, p, net)
        for bus in (plan.get("buses") or []):
            net = str(bus.get("net") or "")
            for tap in (bus.get("taps") or []):
                t = str(tap or "")
                if "." in t:
                    d, p = t.split(".", 1)
                    add_pin(d, p, net)
        for ss in (plan.get("sideStubs") or []):
            des = str(ss.get("comp") or "")
            for p in (ss.get("pins") or []):
                add_pin(des, str(p.get("pin") or "?"), str(p.get("net") or ""))
    return net_pins, comp_nets


def audit_fanout(plan_paths: list[Path], allow_single_pin: bool = False) -> dict:
    net_pins, comp_nets = _extract_pin_graph(plan_paths)
    issues: list[str] = []
    warnings: list[str] = []
    top_fanout: list[dict] = []

    for net, pins in sorted(net_pins.items()):
        if GLOBAL_PWR_RE.match(net):
            continue
        pin_cnt = len(pins)
        top_fanout.append({"net": net, "pins": pin_cnt})

        if pin_cnt == 1:
            des, pno = next(iter(pins))
            msg = f"Single-pin dangling signal net '{net}' only connects to {des}.{pno}"
            if allow_single_pin:
                warnings.append(msg)
            else:
                issues.append(msg)

        if CLK_RE.search(net) and pin_cnt > 8:
            warnings.append(f"High-fanout clock net '{net}' drives {pin_cnt} pins (> 8): consider clock buffer or series damping")

        if CTRL_PULL_RE.match(net) and pin_cnt >= 2:
            has_pull = False
            for des, _ in pins:
                if des.upper().startswith("R") and any(GLOBAL_PWR_RE.match(x) for x in comp_nets[des]):
                    has_pull = True
                    break
            if not has_pull:
                issues.append(f"Floating control net '{net}' has NO pull-up/pull-down resistor (R* to VDD/GND)")

    top_fanout.sort(key=lambda x: (-x["pins"], x["net"]))
    return {
        "passed": len(issues) == 0,
        "sheetsAudited": len(plan_paths),
        "signalNetCount": len(top_fanout),
        "topFanout": top_fanout[:10],
        "issues": issues,
        "warnings": warnings,
    }


def render_md(res: dict) -> str:
    verdict = "PASS" if res["passed"] else "FAIL"
    lines = [
        "# Schematic Pin-Fanout, Dangling-Net & Control-Pull Audit",
        "",
        f"- **Status**: **{verdict}**",
        f"- **Sheets Audited**: `{res['sheetsAudited']}` | **Signal Nets**: `{res['signalNetCount']}`",
        "",
        "## Highest-Fanout Signal Nets",
        "",
        "| Signal Net | Connected Pins |",
        "| :--- | ---: |",
    ]
    for item in res["topFanout"]:
        lines.append(f"| `{item['net']}` | {item['pins']} |")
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
    ap = argparse.ArgumentParser(description="Schematic net fanout, dangling-pin & floating control-pin auditor")
    ap.add_argument("--plans", nargs="+", required=True, help="One or more sch_page_plan.json files")
    ap.add_argument("--allow-single-pin", action="store_true", help="Downgrade single-pin signal nets from FAIL to WARN (for standalone sub-block plans)")
    ap.add_argument("--out-md", help="Output Markdown audit report")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_fanout([Path(p) for p in args.plans], allow_single_pin=args.allow_single_pin)
    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_md(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[sch-fanout] {verdict} | sheets={res['sheetsAudited']} | "
            f"signalNets={res['signalNetCount']} | issues={len(res['issues'])} | warnings={len(res['warnings'])}"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
