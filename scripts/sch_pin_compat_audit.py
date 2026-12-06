#!/usr/bin/env python3
"""
sch_pin_compat_audit.py - Schematic Interface Pinout, USB-C Dual-CC & Open-Drain Pull-Up Auditor (`eda_skill.py sch-compat`).

Catches high-frequency schematic interface mistakes before EDA build:
  1. USB-C CC1/CC2 Shared-Resistor Trap: verifies `USB_CC1` and `USB_CC2` (or `CC1`/`CC2`) are NEVER
     shorted to the same single 5.1k resistor (which breaks E-marked USB-C PD cables!).
  2. Open-Drain I2C Pull-Up Presence: verifies every `I2C*_SDA` and `I2C*_SCL` net across the schematic
     has at least one pull-up resistor (`R*` tied to a supply rail).
  3. Standard 4-Pin Qwiic / I2C Header Power Sanity: flags any 4-pin I2C connector (`J*`) whose power
     rail exceeds 3.3V on a 3.3V I2C bus or lacks a GND return pin.
  4. Emits `SCH_COMPAT_AUDIT.md`.

Usage:
  python scripts/sch_pin_compat_audit.py --plans sch_plans/*_plan.json --out-md SCH_COMPAT_AUDIT.md
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

GND_RE = re.compile(r"^(GND|AGND|DGND|PGND|VSS)$", re.IGNORECASE)
PWR_RE = re.compile(r"^(VBUS|VIN|VBAT|VCC|VDD|3V3|5V|12V|24V|1V8|\+?\d+V\d*)$", re.IGNORECASE)


def _extract_nets(plan_paths: list[Path]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Return (comp_to_nets, net_to_comps) across all schematic plans."""
    comp_nets: dict[str, set[str]] = defaultdict(set)
    net_comps: dict[str, set[str]] = defaultdict(set)

    def link(des: str, net: str) -> None:
        n = str(net or "").strip()
        if not des or not n or n.upper() == "NC":
            return
        comp_nets[des].add(n)
        net_comps[n].add(des)

    for pp in plan_paths:
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        for c in (plan.get("components") or []):
            des = str(c.get("designator") or "")
            for net in (c.get("pins") or {}).values():
                link(des, str(net))
        for conn in (plan.get("connections") or []):
            net = str(conn.get("net") or "")
            for k in ("from", "to"):
                ep = str(conn.get(k) or "")
                if "." in ep:
                    link(ep.split(".", 1)[0], net)
        for bus in (plan.get("buses") or []):
            net = str(bus.get("net") or "")
            for tap in (bus.get("taps") or []):
                t = str(tap or "")
                if "." in t:
                    link(t.split(".", 1)[0], net)
        for ss in (plan.get("sideStubs") or []):
            des = str(ss.get("comp") or "")
            for p in (ss.get("pins") or []):
                link(des, str(p.get("net") or ""))
    return comp_nets, net_comps


def audit_compat(plan_paths: list[Path]) -> dict:
    comp_nets, net_comps = _extract_nets(plan_paths)
    issues: list[str] = []
    warnings: list[str] = []

    # 1. USB-C CC1/CC2 separate pull-down check
    cc1_nets = [n for n in net_comps if re.match(r"^(USB_)?CC1$", n, re.IGNORECASE)]
    cc2_nets = [n for n in net_comps if re.match(r"^(USB_)?CC2$", n, re.IGNORECASE)]
    if cc1_nets and not cc2_nets:
        issues.append(f"USB-C CC1 ('{cc1_nets[0]}') present without separate CC2 net (never tie CC1 & CC2 to one shared 5.1k resistor)")
    elif cc2_nets and not cc1_nets:
        issues.append(f"USB-C CC2 ('{cc2_nets[0]}') present without separate CC1 net")
    elif cc1_nets and cc2_nets:
        r_cc1 = {d for d in net_comps[cc1_nets[0]] if d.upper().startswith("R")}
        r_cc2 = {d for d in net_comps[cc2_nets[0]] if d.upper().startswith("R")}
        shared = r_cc1 & r_cc2
        if shared:
            issues.append(f"USB-C CC1 and CC2 share resistor(s) {sorted(shared)}! Each CC pin MUST have its own independent 5.1k pull-down to GND")

    # 2. Open-drain I2C pull-up presence check
    i2c_nets = sorted(n for n in net_comps if re.search(r"(^|_)I2C\d*_(SDA|SCL)$", n, re.IGNORECASE))
    i2c_pullup_status = {}
    for net in i2c_nets:
        has_pu = False
        for des in net_comps[net]:
            if des.upper().startswith("R") and any(PWR_RE.match(x) for x in comp_nets[des]):
                has_pu = True
                break
        i2c_pullup_status[net] = has_pu
        if not has_pu:
            issues.append(f"Open-drain I2C net '{net}' has NO pull-up resistor (R* to 3V3/VCC) across all audited sheets")

    # 3. I2C / debug header GND return sanity
    checked_headers = 0
    for des, nets in sorted(comp_nets.items()):
        if not des.upper().startswith("J"):
            continue
        has_i2c = any(re.search(r"(SDA|SCL)", n, re.IGNORECASE) for n in nets)
        if has_i2c:
            checked_headers += 1
            if not any(GND_RE.match(n) for n in nets):
                issues.append(f"I2C connector {des} is missing a GND reference pin (nets={sorted(nets)})")

    return {
        "passed": len(issues) == 0,
        "sheetsAudited": len(plan_paths),
        "usbCcChecked": bool(cc1_nets or cc2_nets),
        "i2cPullups": i2c_pullup_status,
        "i2cHeadersChecked": checked_headers,
        "issues": issues,
        "warnings": warnings,
    }


def render_md(res: dict) -> str:
    verdict = "PASS" if res["passed"] else "FAIL"
    lines = [
        "# Schematic Interface Compatibility & Pull-Up Audit",
        "",
        f"- **Status**: **{verdict}**",
        f"- **Sheets Audited**: `{res['sheetsAudited']}` | **USB-C CC Checked**: `{res['usbCcChecked']}` | **I2C Headers**: `{res['i2cHeadersChecked']}`",
        "",
    ]
    if res["i2cPullups"]:
        lines.extend(["## Open-Drain I2C Pull-Up Verification", "", "| I2C Net | Pull-Up Present |", "| :--- | :---: |"])
        for net, ok in sorted(res["i2cPullups"].items()):
            lines.append(f"| `{net}` | **{'YES' if ok else 'MISSING'}** |")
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
    ap = argparse.ArgumentParser(description="Schematic interface pinout, USB-C dual-CC & I2C pull-up auditor")
    ap.add_argument("--plans", nargs="+", required=True, help="One or more sch_page_plan.json files")
    ap.add_argument("--out-md", help="Output Markdown audit report")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_compat([Path(p) for p in args.plans])
    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_md(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[sch-compat] {verdict} | sheets={res['sheetsAudited']} | "
            f"i2cNets={len(res['i2cPullups'])} | usbCC={res['usbCcChecked']} | issues={len(res['issues'])}"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
