#!/usr/bin/env python3
"""
remediation_advisor.py - Deterministic failure/warning-to-action remediation engine
for all 13 closed-loop verification gates in `eda-concept-to-fab`.

Converts raw gate failures and warnings from `run_gate.py` into concrete, executable
CLI / `lceda-pro` API remediation steps so an agent can self-heal in a single turn.

Usage:
  python scripts/remediation_advisor.py --gate-json gate_report.json [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

RULES: list[tuple[str, str, str, str]] = [
    # (regex pattern, category, severity, concrete remediation action)
    (
        r"OUT OF STOCK|INSUFFICIENT STOCK|NOT_IN_JLC_SMT|LOW SAFETY BUFFER",
        "Sourcing",
        "HIGH",
        "Run `python scripts/jlc_stock_check.py --search \"<part_family>\"` or `python scripts/bom_optimizer.py --bom <BOM.csv> --find-alternatives` to select an in-stock JLC SMT substitute.",
    ),
    (
        r"pseudo C99|INVALID_LCSC_ID|missing LCSC C-number",
        "Sourcing",
        "HIGH",
        "Replace pseudo/missing parts using `LIB_Device.batchSearchDevices({ uid: 'lcsc', ... })` with verified C-numbers from `references/05-circuit-patterns.md`.",
    ),
    (
        r"exceeds budget|BOM.*exceeds target|BOM cost.*exceeded",
        "Cost",
        "MEDIUM",
        "Run `python scripts/bom_optimizer.py --bom <BOM.csv> --boards 5 --find-alternatives` to swap Extended passives to JLC Basic parts (saving $3/line) or reduce top cost drivers.",
    ),
    (
        r"single-pin net",
        "Schematic / Netlist",
        "HIGH",
        "Fix unconnected wire/label in schematic (ensure multi-segment wires use ONE unified `SCH_SourcePrimitiveWire.add` group and T-junctions are split), then re-run `export_sch_audit.js`.",
    ),
    (
        r"Shorted 2-pin component|unbuffered|wired directly across power rail",
        "Circuit ERC",
        "HIGH",
        "Separate shorted pins in schematic or insert series current-limiting resistor (size via `python scripts/pcb_calc.py led ...`).",
    ),
    (
        r"ZERO decoupling capacitors|I2C bus net.*missing pull-up|Control/strap net.*no pull",
        "Circuit ERC",
        "HIGH",
        "Add missing 100nF (C307331) decoupling cap or 4.7k/10k (C25900/C25744) pull resistor per `references/05-circuit-patterns.md`, then re-export netlist.",
    ),
    (
        r"Crystal.*missing load capacitor|load cap mismatch",
        "Clock / XTAL",
        "HIGH",
        "Compute exact E12 C1/C2 via `python scripts/pcb_calc.py crystal --cl-pf <CL> --stray-pf 4` and wire both caps to GND on OSC_IN/OSC_OUT.",
    ),
    (
        r"5V-tolerant|without ft_5v|MCU pin conflict|Incomplete (I2C|SPI|USB|SWD) bus",
        "Pin-Mux / Voltage Domain",
        "HIGH",
        "Resolve pin conflict or add level shifter in `design_spec.json`, then re-verify via `python scripts/pinmux_audit.py --spec design_spec.json --markdown`.",
    ),
    (
        r"protection hold rating|exceeds regulator max|thermal violation|LDO.*hot",
        "Power / Thermal",
        "HIGH",
        "Upsize PPTC/LDO or switch to a buck converter (calculate divider via `python scripts/pcb_calc.py divider ...` and trace width via `pcb_calc.py trace ...`).",
    ),
    (
        r"mutated Unique ID|unexpectedly removed",
        "ECO Integrity",
        "CRITICAL",
        "STOP before `importChanges`! Revert delete+re-add and swap parts using `SCH_SourcePrimitiveComponent.replace()` (wait ~1-2s + `waitForAllDocsConsistent()`).",
    ),
    (
        r"Locked (component|net)|Board outline drifted|Stackup copper layers changed|Inner plane.*changed",
        "Constraint Lock",
        "CRITICAL",
        "Restore locked geometry/nets, OR if user explicitly authorized this change, log it via `python scripts/lock_manager.py override --lock design_lock.json --rev <X.Y.Z> --summary \"...\"`.",
    ),
    (
        r"Inner plane layer.*0 polygon pours|Inner plane layers contain.*signal tracks|signal track\(s\) cutting inner planes",
        "4-Layer PCB",
        "HIGH",
        "Run `scripts/eda/pcb_autoroute_clean.js` (or `pcb_4layer_finalize.js`) to route strictly on L1/L4 and restore uncut solid In1/In2 pours.",
    ),
    (
        r"max trace width .* < IPC-2221 min",
        "Power Integrity (PI)",
        "HIGH",
        "Widen the flagged power-rail copper traces or route the rail on a dedicated inner plane (`In2`); check `python scripts/eda_skill.py calc trace --amps <I>`.",
    ),
    (
        r"Differential pair .* length skew|Crystal net .* length .* > max|Crystal net .* uses .* vias",
        "Signal Integrity (SI)",
        "HIGH",
        "Length-match the differential pair (add serpentine meander on the shorter leg to <=2.0mm skew) or shorten crystal traces (`<=15mm`, `<=1` via) directly beside MCU pins.",
    ),
    (
        r"Gerber GKO board size mismatch|Missing required Gerber|min feature.*< fab limit|Min drill.*< fab limit",
        "Gerber DFM",
        "HIGH",
        "Verify board outline on layer 11, DRC min trace/via rules (`>=12/24mil` vias, `>=5mil` traces), and re-export via `scripts/eda/export_fab_bundle.js`.",
    ),
    (
        r"Paste Mask.*missing|Paste Mask.*0 pad flashes",
        "SMT Paste DFM",
        "HIGH",
        "Re-export Gerber ZIP ensuring Top/Bottom Paste Mask layers (`.GTP`/`.GBP`) are enabled for every populated SMT side.",
    ),
    (
        r"courtyard collision|Duplicate/stacked PnP|outside Gerber outline|board edge",
        "PCB Layout / DFA",
        "HIGH",
        "Inspect flagged designators in `review_dashboard.html` SVG map and relocate overlapping or edge-adjacent parts in PCB1 (`>=0.5mm` from edge for MLCCs).",
    ),
    (
        r"Blank/solid render detected|Resolution .* below minimum",
        "Visual Audit",
        "HIGH",
        "Re-render schematic pages via `SCH_Document.renderRegion` (`scripts/eda/export_sch_audit.js`) and PCB after `zoomToBoardOutline()`; never accept blank captures.",
    ),
    (
        r"SWD nets.*do NOT reach|No accessible programming",
        "DFT / Bring-Up",
        "HIGH",
        "Connect SWDIO/SWCLK (or USB/UART) to an accessible 1x4 2.54mm header (`C2691448`) or SMD test pads before fabrication.",
    ),
    (
        r"Stale/mismatched component counts|Designators in .* but missing from",
        "Cross-Artifact Sync",
        "CRITICAL",
        "Re-export `.net`, `BOM.csv`, and `PnP.csv` together from the exact same saved revision (`export_sch_audit.js` + `export_fab_bundle.js`) and re-run `run_gate.py`.",
    ),
]


def advise(gate_report: dict) -> list[dict]:
    actions: list[dict] = []
    seen_actions: set[str] = set()
    gates = gate_report.get("gates") or {}

    for gname, gdata in gates.items():
        if not isinstance(gdata, dict):
            continue
        items = [("FAIL", str(x)) for x in (gdata.get("failures") or gdata.get("violations") or [])]
        items += [("WARN", str(x)) for x in (gdata.get("warnings") or [])]
        for level, msg in items:
            matched = False
            for pat, cat, sev, fix in RULES:
                if re.search(pat, msg, re.I):
                    key = f"{cat}:{fix}"
                    if key not in seen_actions:
                        seen_actions.add(key)
                        actions.append({
                            "gate": gname,
                            "level": level,
                            "severity": sev if level == "FAIL" else "ADVISORY",
                            "category": cat,
                            "trigger": msg,
                            "action": fix,
                        })
                    matched = True
                    break
            if not matched and level == "FAIL":
                actions.append({
                    "gate": gname,
                    "level": level,
                    "severity": "HIGH",
                    "category": "General",
                    "trigger": msg,
                    "action": "Inspect the failing gate details and consult `references/06-troubleshooting-and-recovery.md`.",
                })
    return actions


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate deterministic remediation actions from run_gate.py JSON output")
    ap.add_argument("--gate-json", type=Path, required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    gate_report = json.loads(args.gate_json.read_text(encoding="utf-8-sig"))
    actions = advise(gate_report)
    out = {"ok": True, "actionCount": len(actions), "remediationActions": actions}

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"Remediation Advisor: {len(actions)} actionable item(s)")
        for a in actions:
            print(f"  [{a['severity']}/{a['gate']}] ({a['category']}) {a['trigger']}")
            print(f"     -> FIX: {a['action']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
