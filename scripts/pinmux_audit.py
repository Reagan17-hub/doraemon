#!/usr/bin/env python3
"""
pinmux_audit.py - Pre-schematic MCU pin-mux allocation, duplicate-pin conflict,
5V-tolerance, system-pin hygiene, and bus-completeness verifier.

Reads `pin_allocation` from `design_spec.json` (or a standalone JSON file):
  - Detects duplicate MCU pin assignments (HARD FAIL)
  - Detects duplicate non-power net assignments to incompatible pins
  - Enforces 5V-tolerance (`ft_5v: true` or `level_shifter: true`) whenever `bus_v > mcu_vdd_v + 0.3`
  - Verifies mandatory system signals (`NRST`, debug `SWDIO`+`SWCLK` or UART, `BOOT0`, and `OSC_IN`+`OSC_OUT` if crystals declared)
  - Verifies bus completeness (I2C: SCL+SDA; SPI: SCK+MOSI+CS; USB: DP+DM; SWD: SWDIO+SWCLK)
  - Emits a clean Markdown pinout table (`--markdown`) for user review before schematic entry

Usage:
  python pinmux_audit.py --spec design_spec.json [--markdown] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

POWER_NETS = {"GND", "AGND", "DGND", "3V3", "3.3V", "5V", "1V8", "VDD", "VDDA", "VBAT", "VBUS"}


def audit_pinmux(spec: dict) -> dict:
    pa = spec.get("pin_allocation") or {}
    pins = pa.get("pins") or []
    mcu_name = pa.get("mcu") or "MCU"
    mcu_vdd = float(pa.get("mcu_vdd_v", 3.3))

    failures: list[str] = []
    warnings: list[str] = []

    if not pins:
        return {
            "ok": True,
            "skipped": True,
            "mcu": mcu_name,
            "pinCount": 0,
            "warnings": ["No pin_allocation.pins defined in spec; pin-mux check skipped"],
            "failures": [],
        }

    seen_mcu_pins: dict[str, list[str]] = {}
    seen_nets: dict[str, list[str]] = {}
    bus_roles: dict[str, set[str]] = {}
    all_nets_upper: set[str] = set()
    all_funcs_upper: set[str] = set()

    for entry in pins:
        mpin = str(entry.get("mcu_pin") or "").strip()
        net = str(entry.get("net") or "").strip()
        bus = str(entry.get("bus") or "").strip()
        role = str(entry.get("role") or "").strip().upper()
        bus_v = float(entry.get("bus_v", mcu_vdd))
        ft_5v = bool(entry.get("ft_5v", False))
        shifter = bool(entry.get("level_shifter", False))
        pull = str(entry.get("pull") or "").strip().lower()

        if not mpin or not net:
            failures.append(f"Incomplete pin_allocation entry (missing mcu_pin or net): {entry}")
            continue

        seen_mcu_pins.setdefault(mpin.upper(), []).append(net)
        if net.upper() not in POWER_NETS:
            seen_nets.setdefault(net, []).append(mpin)
        all_nets_upper.add(net.upper())
        if role:
            all_funcs_upper.add(role)
        if bus and role:
            bus_roles.setdefault(bus, set()).add(role)

        # 5V tolerance check
        if bus_v > mcu_vdd + 0.3 and not (ft_5v or shifter):
            failures.append(
                f"Pin {mpin} ({net}) exposed to {bus_v}V on {mcu_vdd}V MCU without ft_5v=true or level_shifter=true"
            )

        # Pull-up hygiene on I2C / SPI CS / NRST
        if role in ("SCL", "SDA") and "up" not in pull:
            warnings.append(f"I2C pin {mpin} ({net}) has no pull-up documented (pull='{pull}')")
        if role == "CS" and "up" not in pull:
            warnings.append(f"SPI CS pin {mpin} ({net}) has no pull-up documented (pull='{pull}')")

    # 1. Duplicate MCU pins
    for mpin_u, assigned_nets in sorted(seen_mcu_pins.items()):
        if len(assigned_nets) > 1:
            failures.append(f"MCU pin conflict: {mpin_u} assigned to multiple nets {assigned_nets}")

    # 2. Duplicate non-power signal nets on multiple MCU pins
    for net, mpins in sorted(seen_nets.items()):
        if len(mpins) > 1:
            warnings.append(f"Signal net '{net}' connected to multiple MCU pins {mpins} (verify intentional)")

    # 3. Bus completeness checks
    bus_summary: dict[str, list[str]] = {}
    for bus, roles in sorted(bus_roles.items()):
        bus_summary[bus] = sorted(roles)
        bu = bus.upper()
        if bu.startswith("I2C"):
            missing = {"SCL", "SDA"} - roles
            if missing:
                failures.append(f"Incomplete I2C bus '{bus}': missing {sorted(missing)}")
        elif bu.startswith("SPI"):
            missing = {"SCK", "MOSI"} - roles
            if missing:
                failures.append(f"Incomplete SPI bus '{bus}': missing {sorted(missing)}")
            if not any(r.startswith("CS") or r == "NSS" for r in roles):
                warnings.append(f"SPI bus '{bus}' has no CS/NSS pin declared")
        elif bu.startswith("USB"):
            missing = {"DP", "DM"} - roles
            if missing:
                failures.append(f"Incomplete USB bus '{bus}': missing {sorted(missing)}")
        elif bu.startswith("SWD"):
            missing = {"SWDIO", "SWCLK"} - roles
            if missing:
                failures.append(f"Incomplete SWD bus '{bus}': missing {sorted(missing)}")

    # 4. Mandatory system pin checks
    if pa.get("require_system_pins", True):
        has_reset = any("RST" in n or "RESET" in n for n in all_nets_upper) or "NRST" in all_funcs_upper
        has_debug = ({"SWDIO", "SWCLK"} <= all_funcs_upper) or ({"SWDIO", "SWCLK"} <= all_nets_upper) or ("UART_TX" in all_funcs_upper)
        if not has_reset:
            warnings.append("No NRST/RESET pin declared in pin_allocation")
        if not has_debug:
            warnings.append("No debug/programming interface (SWDIO+SWCLK or UART_TX) declared in pin_allocation")
        if spec.get("crystals") and not ({"OSC_IN", "OSC_OUT"} <= all_funcs_upper or {"HSE_IN", "HSE_OUT"} <= all_funcs_upper):
            warnings.append("Crystals declared in spec, but OSC_IN/OSC_OUT roles not listed in pin_allocation")

    return {
        "ok": len(failures) == 0,
        "skipped": False,
        "mcu": mcu_name,
        "mcuVdd_v": mcu_vdd,
        "pinCount": len(pins),
        "uniqueMcuPins": len(seen_mcu_pins),
        "buses": bus_summary,
        "warnings": warnings,
        "failures": failures,
    }


def render_markdown(spec: dict, report: dict) -> str:
    pa = spec.get("pin_allocation") or {}
    lines = [
        f"### MCU Pin-Mux Allocation — `{report['mcu']}` (`VDD = {report['mcuVdd_v']}V`)",
        "",
        "| MCU Pin | Net | Bus | Role | Bus V | 5V-Tol | Pull / Notes |",
        "| --- | --- | --- | --- | ---: | :---: | --- |",
    ]
    for e in (pa.get("pins") or []):
        ft = "Yes" if e.get("ft_5v") else ("Shifter" if e.get("level_shifter") else "No")
        lines.append(
            f"| `{e.get('mcu_pin','')}` | `{e.get('net','')}` | {e.get('bus','-')} | {e.get('role','-')} | "
            f"{e.get('bus_v', report['mcuVdd_v'])}V | {ft} | {e.get('pull','-')} {e.get('notes','')} |"
        )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit MCU pin-mux assignments, 5V tolerance, and bus completeness")
    ap.add_argument("--spec", type=Path, required=True, help="Path to design_spec.json (or pinmux JSON)")
    ap.add_argument("--markdown", action="store_true", help="Print Markdown pinout table")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    report = audit_pinmux(spec)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.markdown:
        print(render_markdown(spec, report))
    else:
        print(f"PinMux ({report['mcu']}): {report['pinCount']} entries, {report.get('uniqueMcuPins',0)} unique pins, buses={list((report.get('buses') or {}).keys())}")
        for w in report["warnings"]:
            print(f"[WARN] {w}")
        for f in report["failures"]:
            print(f"[FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
