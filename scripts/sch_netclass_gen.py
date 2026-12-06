#!/usr/bin/env python3
"""
sch_netclass_gen.py - Schematic-to-PCB Net-Class & Routing Constraint Directive Generator (`eda_skill.py sch-netclass`).

Classifies every net declared across `sch_plans/*_plan.json` (enriched with `design_spec.json`
rail peak currents) into explicit PCB routing Net Classes:
  - `GND`             : Solid inner/bottom plane + >= 0.40 mm branches
  - `POWER_HIGH`      : High-current rails (VBUS/5V/VBAT/12V or >= 500 mA peak) with IPC-2221 width
  - `POWER_LOGIC`     : Logic supply rails (3V3/1V8/VDD) >= 0.30 mm
  - `DIFF_90R_USB`    : USB 2.0 90 Ohm differential pair (skew <= 1.0 mm)
  - `DIFF_120R_FIELD` : CAN / RS-485 120 Ohm differential field bus
  - `RF_50R`          : 50 Ohm RF feedline (CPWG, keepout enforced)
  - `CLK_XTAL`        : Crystal / fast clock traces (short length, GND guard)
  - `ANALOG_SENSITIVE`: ADC / FB / Op-Amp analog nodes (isolate from buck SW)
  - `I2C_OD`          : Open-drain I2C bus (pull-up & bus capacitance budget)
  - `SIGNAL_STD`      : Standard GPIO / digital signals (0.15 mm / 6 mil)

Emits `sch_net_classes.json` (ready for PCB DRC/routing rules) and `SCH_NET_CLASSES.md`.

Usage:
  python scripts/sch_netclass_gen.py --plans sch_plans/*_plan.json --spec design_spec.json --out-json sch_net_classes.json --out-md SCH_NET_CLASSES.md
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path


def _ipc2221_ext_width_mm(amps: float, temp_rise_c: float = 10.0, oz: float = 1.0) -> float:
    if amps <= 0:
        return 0.25
    # IPC-2221 external layer: I = 0.048 * dT^0.44 * A^0.725 (A in mil^2)
    area_mil2 = (amps / (0.048 * (temp_rise_c ** 0.44))) ** (1.0 / 0.725)
    thick_mil = 1.378 * oz
    w_mil = area_mil2 / thick_mil
    return max(0.25, round(w_mil * 0.0254, 2))


def _collect_all_nets(plan_paths: list[Path]) -> list[str]:
    nets: set[str] = set()
    for pp in plan_paths:
        if not pp.exists():
            continue
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        for conn in plan.get("connections") or []:
            n = str(conn.get("net") or "").strip()
            if n:
                nets.add(n)
        for bus in plan.get("buses") or []:
            n = str(bus.get("net") or "").strip()
            if n:
                nets.add(n)
        for gk in ("sideStubs", "staircases"):
            for grp in plan.get(gk) or []:
                for p in grp.get("pins") or []:
                    n = str(p.get("net") or "").strip()
                    if n:
                        nets.add(n)
    return sorted(nets)


def build_net_classes(plan_paths: list[Path], spec: dict | None = None) -> dict:
    all_nets = _collect_all_nets(plan_paths)

    rail_peak_ma: dict[str, float] = {}
    if spec:
        for r in (spec.get("power_budget") or {}).get("rails") or []:
            rn = str(r.get("net") or "").strip().upper()
            if rn:
                rail_peak_ma[rn] = float(r.get("peak_ma", r.get("typical_ma", 0.0)))

    class_rules = {
        "GND":             {"minWidthMm": 0.40, "clearanceMm": 0.18, "impedanceOhm": None,  "maxSkewMm": None, "priority": 1, "notes": "Use unbroken In1/Bottom GND plane + >=2 stitching vias per island"},
        "POWER_HIGH":      {"minWidthMm": 0.50, "clearanceMm": 0.20, "impedanceOhm": None,  "maxSkewMm": None, "priority": 1, "notes": "Size per IPC-2221 (>=20 mil) + multi-via transitions"},
        "POWER_LOGIC":     {"minWidthMm": 0.30, "clearanceMm": 0.15, "impedanceOhm": None,  "maxSkewMm": None, "priority": 2, "notes": "Star/plane feed with 100nF bypass <= 3mm from IC VDD pins"},
        "DIFF_90R_USB":    {"minWidthMm": 0.20, "clearanceMm": 0.15, "impedanceOhm": "90D", "maxSkewMm": 1.0,  "priority": 1, "notes": "Matched 90 Ohm differential pair over unbroken GND; <=2 vias"},
        "DIFF_120R_FIELD": {"minWidthMm": 0.20, "clearanceMm": 0.20, "impedanceOhm": "120D","maxSkewMm": 2.5,  "priority": 2, "notes": "Coupled 120 Ohm CAN/RS485 pair; place TVS & termination at connector"},
        "RF_50R":          {"minWidthMm": 0.35, "clearanceMm": 0.25, "impedanceOhm": "50S", "maxSkewMm": None, "priority": 1, "notes": "50 Ohm coplanar waveguide; zero stubs, full antenna keepout"},
        "CLK_XTAL":        {"minWidthMm": 0.18, "clearanceMm": 0.20, "impedanceOhm": "50S", "maxSkewMm": None, "priority": 2, "notes": "Keep crystal <= 12mm, zero vias; add 33R damping on fast SPI_SCK"},
        "ANALOG_SENSITIVE":{"minWidthMm": 0.20, "clearanceMm": 0.20, "impedanceOhm": None,  "maxSkewMm": None, "priority": 2, "notes": "Route away from buck SW/inductor & PWM traces; shield with GND"},
        "I2C_OD":          {"minWidthMm": 0.15, "clearanceMm": 0.15, "impedanceOhm": None,  "maxSkewMm": None, "priority": 3, "notes": "Open-drain bus; keep total bus capacitance <= 400 pF"},
        "SIGNAL_STD":      {"minWidthMm": 0.15, "clearanceMm": 0.15, "impedanceOhm": None,  "maxSkewMm": None, "priority": 4, "notes": "Standard JLCPCB 6/6 mil signal routing"},
    }

    grouped: dict[str, list[dict]] = defaultdict(list)

    for net in all_nets:
        u = net.upper()
        if u in ("GND", "AGND", "DGND", "PGND", "VSS"):
            cls = "GND"
            w_mm = class_rules[cls]["minWidthMm"]
        elif any(k in u for k in ("USB_DP", "USB_DM", "USB_D+", "USB_D-")):
            cls = "DIFF_90R_USB"
            w_mm = class_rules[cls]["minWidthMm"]
        elif any(k in u for k in ("CAN_H", "CAN_L", "RS485_A", "RS485_B")):
            cls = "DIFF_120R_FIELD"
            w_mm = class_rules[cls]["minWidthMm"]
        elif re.search(r"\b(RF|ANT|ANTENNA)\b", u):
            cls = "RF_50R"
            w_mm = class_rules[cls]["minWidthMm"]
        elif re.search(r"XTAL|OSC|SCK|BCLK|MCLK|SWCLK", u):
            cls = "CLK_XTAL"
            w_mm = class_rules[cls]["minWidthMm"]
        elif re.search(r"ADC|SENSE|ANA_|_FB$|MIC|SPK_", u):
            cls = "ANALOG_SENSITIVE"
            w_mm = class_rules[cls]["minWidthMm"]
        elif re.search(r"SDA|SCL", u):
            cls = "I2C_OD"
            w_mm = class_rules[cls]["minWidthMm"]
        elif u in ("VBUS", "5V", "VBAT", "VIN", "12V", "24V", "SW") or rail_peak_ma.get(u, 0.0) >= 500.0:
            cls = "POWER_HIGH"
            amps = max(0.5, rail_peak_ma.get(u, 500.0) / 1000.0)
            w_mm = max(0.50, _ipc2221_ext_width_mm(amps))
        elif u in ("3V3", "3.3V", "1V8", "2V5", "VDD", "VCC") or u in rail_peak_ma:
            cls = "POWER_LOGIC"
            amps = max(0.3, rail_peak_ma.get(u, 300.0) / 1000.0)
            w_mm = max(0.30, _ipc2221_ext_width_mm(amps))
        else:
            cls = "SIGNAL_STD"
            w_mm = class_rules[cls]["minWidthMm"]

        grouped[cls].append({"net": net, "minWidthMm": w_mm, "minWidthMil": round(w_mm / 0.0254, 1)})

    classes_out = []
    for cname, rule in sorted(class_rules.items(), key=lambda kv: (kv[1]["priority"], kv[0])):
        members = grouped.get(cname, [])
        if not members:
            continue
        max_w = max(m["minWidthMm"] for m in members)
        classes_out.append({
            "name": cname,
            "priority": rule["priority"],
            "minWidthMm": max_w,
            "minWidthMil": round(max_w / 0.0254, 1),
            "clearanceMm": rule["clearanceMm"],
            "impedanceOhm": rule["impedanceOhm"],
            "maxSkewMm": rule["maxSkewMm"],
            "notes": rule["notes"],
            "netCount": len(members),
            "nets": [m["net"] for m in members],
        })

    return {
        "ok": True,
        "totalNets": len(all_nets),
        "classCount": len(classes_out),
        "classes": classes_out,
    }


def render_markdown(res: dict) -> str:
    lines = [
        "# Schematic Net-Class & PCB Routing Constraint Specification",
        "",
        f"- **Classified Nets**: `{res['totalNets']}` across `{res['classCount']}` Net Classes",
        "",
        "| Priority | Net Class | Min Width | Clearance | Impedance | Max Skew | Nets | Layout Guidance |",
        "| :---: | --- | ---: | ---: | :---: | ---: | --- | --- |",
    ]
    for c in res["classes"]:
        imp = c["impedanceOhm"] or "-"
        skew = f"<= {c['maxSkewMm']} mm" if c["maxSkewMm"] else "-"
        net_s = ", ".join(f"`{n}`" for n in c["nets"][:8]) + (f" (+{len(c['nets'])-8})" if len(c["nets"]) > 8 else "")
        lines.append(
            f"| P{c['priority']} | **{c['name']}** | {c['minWidthMm']} mm ({c['minWidthMil']} mil) "
            f"| {c['clearanceMm']} mm | {imp} | {skew} | {net_s} | {c['notes']} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate Schematic-to-PCB Net Classes & routing constraint specs.")
    ap.add_argument("--plans", type=Path, nargs="+", required=True, help="Schematic plan JSON files")
    ap.add_argument("--spec", type=Path, help="Optional design_spec.json for rail peak currents")
    ap.add_argument("--out-json", type=Path, help="Output sch_net_classes.json path")
    ap.add_argument("--out-md", type=Path, help="Output SCH_NET_CLASSES.md path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig")) if (args.spec and args.spec.exists()) else None
    res = build_net_classes(args.plans, spec=spec)

    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_markdown(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"[SCH-NETCLASS] Classified {res['totalNets']} nets into {res['classCount']} PCB Net Classes")
        for c in res["classes"]:
            print(f"  - P{c['priority']} {c['name']:16s}: {c['netCount']:2d} nets | W>={c['minWidthMm']}mm | Imp={c['impedanceOhm'] or '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
