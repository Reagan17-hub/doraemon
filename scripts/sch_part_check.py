#!/usr/bin/env python3
"""
sch_part_check.py - Golden JLCPCB IC Pinout, Power/GND Polarity & Pin-Range Auditor (`eda_skill.py sch-parts`).

Prevents the #1 catastrophic schematic bug in embedded boards — swapped VIN/GND/VOUT pins or
hallucinated pin numbers on common JLCPCB SMT ICs (e.g. confusing AMS1117 pinout `1=GND, 2=VOUT, 3=VIN`
with ME6211 `1=VIN, 2=GND, 3=EN, 5=VOUT`, or wiring Pin 9 on an 8-pin SOIC!):
  - Maintains a verified Golden Pinout Knowledge Base of 18 high-frequency JLCPCB SMT active ICs
  - Audits `sch_plans/*_plan.json`:
      1. Checks that every recognized IC's declared GND pin(s) connect ONLY to a GND net (not a positive rail!)
      2. Checks that every recognized IC's declared positive supply pin(s) connect to a positive power net (not GND!)
      3. Rejects out-of-range numeric pin indices exceeding the package pin count
      4. Optionally emits `SCH_PINOUT_AUDIT.md` + machine-readable JSON

Usage:
  python scripts/sch_part_check.py --plans sch_plans/*_plan.json --out-md SCH_PINOUT_AUDIT.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from draft_support.catalogue import catalogue, resolve

GND_NETS = {"GND", "AGND", "DGND", "PGND", "VSS"}

# Golden JLCPCB SMT IC Pinout Knowledge Base (verified against datasheets & sch_subcircuit_gen.py)
# Format: LCSC -> {name, pins, gnd_pins, pwr_pins}
GOLDEN_PINOUTS: dict[str, dict] = {
    "C8734": {"name": "STM32F103C8T6 (LQFP-48)", "pins": 48,
              "gnd": {"8", "23", "35", "47"}, "pwr": {"1", "9", "24", "36", "48"}},
    "C2909890": {"name": "SHT40-AD1B-R2", "pins": 5, "gnd": {"4"}, "pwr": {"3"}},  # original library includes EP5
    "C6186":    {"name": "AMS1117-3.3 (SOT-223)",    "pins": 4,  "gnd": {"1"},      "pwr": {"2", "3", "4"}},
    "C82942":   {"name": "ME6211C33M5G (SOT-23-5)",  "pins": 5,  "gnd": {"2"},      "pwr": {"1", "5"}},
    "C16581":   {"name": "TP4056-42 (ESOP-8)",       "pins": 9,  "gnd": {"3"},      "pwr": {"4", "5"}},
    "C78988":   {"name": "SY8089AAAC (SOT-23-5)",    "pins": 5,  "gnd": {"2"},      "pwr": {"4"}},
    "C2827654": {"name": "USBLC6-2SC6 (SOT-23-6)",   "pins": 6,  "gnd": {"2"},      "pwr": {"5"}},
    "C84681":   {"name": "CH340C (SOP-16)",          "pins": 16, "gnd": {"1"},      "pwr": {"16"}},
    "C179171":  {"name": "W25Q64JVSSIQ (SOIC-8)",     "pins": 8,  "gnd": {"4"},      "pwr": {"8"}},
    "C20917":   {"name": "AO3400A NMOS (SOT-23)",    "pins": 3,  "gnd": set(),      "pwr": set()},
    "C15127":   {"name": "AO3401A PMOS (SOT-23)",    "pins": 3,  "gnd": set(),      "pwr": set()},
    "C52895":   {"name": "BSS138 NMOS (SOT-23)",     "pins": 3,  "gnd": set(),      "pwr": set()},
    "C2146":    {"name": "S8050 NPN (SOT-23)",       "pins": 3,  "gnd": set(),      "pwr": set()},
    "C8963":    {"name": "SP3485EN (SOIC-8)",        "pins": 8,  "gnd": {"5"},      "pwr": {"8"}},
    "C38695":   {"name": "TJA1051T/3 (SOIC-8)",      "pins": 8,  "gnd": {"2"},      "pwr": {"3"}},
    "C50506":   {"name": "DRV8833 (HTSSOP-16)",      "pins": 17, "gnd": {"13", "17"},     "pwr": {"12"}},
    "C910544":  {"name": "MAX98357A (QFN-16)",       "pins": 17, "gnd": {"3", "11", "15", "17"}, "pwr": {"7", "8"}},
    "C63813":   {"name": "LMV358 (SOIC-8)",          "pins": 8,  "gnd": {"4"},      "pwr": {"8"}},
    "C2913202": {"name": "ESP32-S3-WROOM-1 (41-pin)","pins": 41, "gnd": {"1", "40", "41"}, "pwr": {"2"}},
    "C165948":  {"name": "TYPE-C-31-M-12 (16-pin)",  "pins": 16, "gnd": {"A1B12", "GND", "SHIELD"}, "pwr": {"A4B9", "VBUS"}},
}


def _is_gnd_net(net: str) -> bool:
    return (net or "").strip().upper() in GND_NETS


def _is_pwr_net(net: str) -> bool:
    u = (net or "").strip().upper()
    return bool(re.match(r"^(\+?3V3|\+?3\.3V|\+?5V|\+?1V8|\+?12V|\+?24V|VBUS|VBAT|VIN|VDD|VCC|VSYS|VM|BAT\+)$", u))


def audit_part_pinouts(plan_paths: list[Path]) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    checked_parts: list[dict] = []

    comp_meta: dict[str, dict] = {}
    comp_pins: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))

    for pp in plan_paths:
        if not pp.is_file():
            errors.append(f"Missing schematic sheet: {pp}")
            continue
        try:
            plan = json.loads(pp.read_text(encoding="utf-8-sig"))
            if not isinstance(plan, dict) or not isinstance(plan.get("components"), list) or not plan["components"]:
                raise ValueError("Expected nonempty components")
        except (ValueError, OSError) as error:
            errors.append(f"{pp}: {error}")
            continue
        sheet = str(plan.get("pageName") or pp.stem)
        for c in plan.get("components") or []:
            des = str(c.get("designator") or "").strip()
            if des:
                if des in comp_meta:
                    errors.append(f"{sheet}: duplicate designator {des}")
                try:
                    identity = resolve(c)
                except ValueError as exc:
                    errors.append(f"{sheet}: {exc}")
                    continue
                comp_meta[des] = {"lcsc": identity["lcsc"], "sheet": sheet}
        for conn in plan.get("connections") or []:
            net = str(conn.get("net") or "").strip()
            for ek in ("from", "to"):
                ep = str(conn.get(ek) or "")
                if "." in ep:
                    d, pn = ep.split(".", 1)
                    comp_pins[d.strip()][pn.strip().upper()].add(net)
        for bus in plan.get("buses") or []:
            net = str(bus.get("net") or "").strip()
            for tap in bus.get("taps") or []:
                if "." in str(tap):
                    d, pn = str(tap).split(".", 1)
                    comp_pins[d.strip()][pn.strip().upper()].add(net)
        for gk in ("sideStubs", "staircases"):
            for grp in plan.get(gk) or []:
                des = str(grp.get("comp") or grp.get("ref") or "").strip()
                for p in grp.get("pins") or []:
                    pn = str(p.get("pin") or "").strip().upper()
                    nt = str(p.get("net") or "").strip()
                    if des and pn and nt:
                        comp_pins[des][pn].add(nt)

    for des, meta in sorted(comp_meta.items()):
        lcsc = meta["lcsc"]
        pmap = comp_pins.get(des, {})
        part_warnings = []
        if lcsc in catalogue():
            pads = set(catalogue()[lcsc]["padNumbers"])
            for pin in sorted(pmap):
                if pin.isdecimal() and pin not in pads:
                    errors.append(f"{des} ({lcsc}): pin {pin} has no physical pad on the selected footprint")
        is_ic = bool(re.fullmatch(r"(?:U|IC)\d+[A-Z]?", des, re.I))
        if is_ic:
            nets = {n for connected in pmap.values() for n in connected}
            if not any(_is_pwr_net(n) for n in nets):
                part_warnings.append(f"{des} ({lcsc}): no recognized supply net. Check the actual supply pins.")
            if not any(_is_gnd_net(n) for n in nets):
                part_warnings.append(f"{des} ({lcsc}): no recognized ground net. Check the actual ground pins.")
            if len(pmap) < 2:
                part_warnings.append(f"{des} ({lcsc}): only {len(pmap)} wired pin(s). Verify the intended circuit.")
        if lcsc not in GOLDEN_PINOUTS:
            warnings.extend(part_warnings)
            if is_ic:
                checked_parts.append({"designator": des, "lcsc": lcsc, "name": "No built-in pin map",
                                      "sheet": meta["sheet"], "wiredPinCount": len(pmap),
                                      "status": "REVIEW" if part_warnings else "UNVERIFIED", "issues": part_warnings})
            continue
        kb = GOLDEN_PINOUTS[lcsc]
        if is_ic:
            absent = sorted((kb["gnd"] | kb["pwr"]) - pmap.keys())
            if absent:
                part_warnings.append(f"{des} ({lcsc}): verify unaccounted supply/ground pin numbers {absent}")
        warnings.extend(part_warnings)
        part_issues: list[str] = []

        # 1. Check numeric pin indices within package pin count
        for pn in sorted(pmap.keys()):
            if pn.isdigit():
                pnum = int(pn)
                if pnum < 1 or pnum > kb["pins"]:
                    msg = f"{des} ({kb['name']}, {lcsc}): Pin '{pn}' exceeds package max pin count ({kb['pins']})!"
                    errors.append(msg)
                    part_issues.append(msg)

        # 2. Check GND pins are never tied to a positive rail
        for gp in kb["gnd"]:
            if gp in pmap:
                nets = pmap[gp]
                if not all(_is_gnd_net(n) for n in nets):
                    msg = f"{des} ({kb['name']}, {lcsc}): GND pin '{gp}' wired to non-GND net {sorted(nets)} (polarity reversal risk)!"
                    errors.append(msg)
                    part_issues.append(msg)

        # 3. Check Power supply pins are never shorted directly to GND
        for ppin in kb["pwr"]:
            if ppin in pmap:
                nets = pmap[ppin]
                if any(_is_gnd_net(n) for n in nets):
                    msg = f"{des} ({kb['name']}, {lcsc}): Power pin '{ppin}' shorted directly to GND ({sorted(nets)})!"
                    errors.append(msg)
                    part_issues.append(msg)

        checked_parts.append({
            "designator": des,
            "lcsc": lcsc,
            "name": kb["name"],
            "sheet": meta["sheet"],
            "wiredPinCount": len(pmap),
            "status": "ERROR" if part_issues else "REVIEW" if part_warnings else "PASS",
            "issues": part_issues + part_warnings,
        })

    return {
        "ok": len(errors) == 0,
        "knowledgeBaseSize": len(GOLDEN_PINOUTS),
        "goldenPartsVerified": sum(p["status"] == "PASS" for p in checked_parts),
        "failures": errors,
        "errorCount": len(errors),
        "warningCount": len(warnings),
        "parts": checked_parts,
        "errors": errors,
        "warnings": warnings,
    }


def render_markdown(res: dict) -> str:
    lines = [
        "# Schematic Golden IC Pinout & Polarity Verification Report",
        "",
        f"Golden Pinout KB · {res['knowledgeBaseSize']} built-in part records.",
        "",
        f"- **Pin checks** — **{'FAIL' if not res['ok'] else 'REVIEW' if res['warnings'] else 'PASS'}** · "
        f"{res['goldenPartsVerified']} parts passed the available rules. Confirm unverified parts against the actual symbols.",
        "",
        "| Designator | LCSC | Device | Sheet | Wired Pins | Status |",
        "| --- | --- | --- | --- | ---: | --- |",
    ]
    for p in res["parts"]:
        lines.append(f"| `{p['designator']}` | `{p['lcsc']}` | {p['name']} | {p['sheet']} | {p['wiredPinCount']} | **{p['status']}** |")
    if res["errors"]:
        lines.extend(["", "## Pinout / Polarity Errors", ""])
        lines.extend(f"- **[ERROR]** {e}" for e in res["errors"])
    if res["warnings"]:
        lines.extend(["", "## Missing or unverified connections", ""])
        lines.extend(f"- {w}" for w in res["warnings"])
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify schematic IC pin numbers & VIN/GND polarity against Golden JLCPCB pinouts.")
    ap.add_argument("--plans", type=Path, nargs="+", required=True, help="Schematic plan JSON files")
    ap.add_argument("--out-md", type=Path, help="Optional Markdown report path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_part_pinouts(args.plans)
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_markdown(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[SCH-PARTS] {'PASS' if res['ok'] else 'FAIL'} | Verified {res['goldenPartsVerified']} Golden ICs "
            f"| Errors={res['errorCount']} Warnings={res['warningCount']}"
        )
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
