#!/usr/bin/env python3
"""
bringup_fw_gen.py - Hardware bring-up smoke-test firmware generator (`eda_skill.py fw-smoke`).

Generates reviewable smoke-test sources from `design_spec.json`. Confirm the MCU target,
pin map, signal levels, serial path and port support before compiling or running.
  - `--out-py  bringup_smoke.py`  : MicroPython self-test (I2C scanner, SPI CS probe, buzzer PWM tone, heartbeat)
  - `--out-ino bringup_smoke.ino` : Arduino/C++ self-test (Serial banner, Wire I2C scanner, SPI/GPIO probe, buzzer beep)

Usage:
  python scripts/bringup_fw_gen.py --spec design_spec.json --out-py bringup_smoke.py --out-ino bringup_smoke.ino
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def _pin(value: str, *, python: bool) -> str:
    """Preserve GPIO port letters. Never derive a GPIO index from aliases such as TXD0."""
    pin = str(value).strip().upper()
    numeric = re.fullmatch(r"(?:GPIO|IO|GP)?(\d+)", pin)
    if numeric:
        return str(int(numeric.group(1)))
    if re.fullmatch(r"P[A-K]\d+", pin):
        return f"Pin.cpu.{pin[1:]}" if python else pin
    raise ValueError(f"Need an explicit GPIO mapping for {value!r}")


def _smoke_pins(spec: dict) -> list[str]:
    """Explain incomplete mappings before generating any active I/O test."""
    buses = _extract_buses(spec)
    issues = list(buses["issues"])
    mcu = str((spec.get("pin_allocation") or {}).get("mcu") or "").strip().upper()
    required = []
    for bus, pins in buses["i2c"].items():
        if not {"SDA", "SCL"} <= set(pins):
            issues.append(f"{bus} needs both SDA and SCL")
        else:
            required.extend([pins["SDA"], pins["SCL"]])
    for pins in buses["spi"].values():
        if pins.get("CS") or pins.get("NSS"):
            required.append(pins.get("CS") or pins["NSS"])
    if buses["buzzer"]:
        required.append(buses["buzzer"][1])
    used = set()
    for pin in required:
        try:
            name = _pin(pin, python=False)
        except ValueError as exc:
            issues.append(str(exc))
            continue
        if name in used:
            issues.append(f"Conflicting roles for pin {name}")
        used.add(name)
        if mcu.startswith("STM32"):
            if not re.fullmatch(r"P[A-K](?:[0-9]|1[0-5])", name):
                issues.append(f"Specify an STM32 port and pin for {pin!r}")
        elif mcu.startswith(("ESP32", "RP2040")):
            if not name.isdigit():
                issues.append(f"Specify a GPIO number for {pin!r}")
        else:
            issues.append("Confirm the MCU port and GPIO names")
    return list(dict.fromkeys(issues))


def _extract_buses(spec: dict) -> dict:
    pins = (spec.get("pin_allocation") or {}).get("pins") or []
    i2c_buses: dict[str, dict[str, str]] = {}
    spi_buses: dict[str, dict[str, str]] = {}
    issues = []
    buzzer_pin: tuple[str, str] | None = None
    led_pin: tuple[str, str] | None = None

    for p in pins:
        mp = str(p.get("mcu_pin") or "").strip()
        net = str(p.get("net") or "").strip()
        bus = str(p.get("bus") or "").strip().upper()
        role = str(p.get("role") or "").strip().upper()
        if bus.startswith(("I2C", "SPI")):
            if not re.fullmatch(r"[A-Z0-9_. -]+", bus):
                issues.append(f"Invalid bus name {bus!r}")
                continue
            signals = (i2c_buses if bus.startswith("I2C") else spi_buses).setdefault(bus, {})
            if not mp or not net or not role:
                issues.append(f"Incomplete mapping for {bus} {role!r}")
                continue
            if role in signals and role in ("SDA", "SCL", "CS", "NSS"):
                issues.append(f"Multiple assignments for {bus} {role}")
            label = re.fullmatch(r"(I2C\d+)_?(SDA|SCL)", net.upper())
            if label and (label[1], label[2]) != (bus, role):
                issues.append(f"{net!r} conflicts with {bus} {role!r}")
            signals[role] = mp
        if not mp or not net:
            continue
        if "BUZZ" in net.upper() or "BEEP" in net.upper():
            buzzer_pin = (net, mp)
        if ("LED" in net.upper() or "STAT" in net.upper()) and not led_pin:
            led_pin = (net, mp)

    return {
        "issues": issues,
        "pins": pins,
        "i2c": i2c_buses,
        "spi": spi_buses,
        "buzzer": buzzer_pin,
        "led": led_pin,
    }


def generate_micropython(spec: dict) -> str:
    proj = (spec.get("project") or {}).get("friendly_name") or "Hardware Board"
    mcu = (spec.get("pin_allocation") or {}).get("mcu") or "MCU"
    rails = ", ".join(f"{r.get('net')}={r.get('voltage_v')}V" for r in ((spec.get("power_budget") or {}).get("rails") or []))
    b = _extract_buses(spec)

    issues = _smoke_pins(spec)
    if issues:
        return f"# REVIEW · Missing GPIO mapping\nraise RuntimeError({'; '.join(issues)!r})\n"
    lines = [
        '"""Generated smoke test. Verify the MicroPython port, pin names and power before running."""',
        "import time",
        "from machine import Pin",
        *(["from machine import SoftI2C"] if b["i2c"] else []),
        *(["from machine import PWM"] if b["buzzer"] else []),
        "",
        f"BOARD_NAME = {proj!r}",
        f"MCU_NAME = {mcu!r}",
        f"EXPECTED_RAILS = {rails!r}",
        "",
        "def run_bringup():",
        '    print("=" * 56)',
        '    print(f"BRING-UP SMOKE TEST: {BOARD_NAME} ({MCU_NAME})")',
        '    print(f"Verify rails with DMM before test: {EXPECTED_RAILS}")',
        '    print("=" * 56)',
    ]

    if b["i2c"]:
        for idx, (bus_name, rmap) in enumerate(sorted(b["i2c"].items())):
            scl = _pin(rmap["SCL"], python=True)
            sda = _pin(rmap["SDA"], python=True)
            lines.extend([
                f"    # Scan {bus_name} (SCL={rmap.get('SCL')}, SDA={rmap.get('SDA')})",
                f"    i2c_{idx} = SoftI2C(scl=Pin({scl}), sda=Pin({sda}), freq=100000)",
                f"    found_{idx} = [hex(a) for a in i2c_{idx}.scan()]",
                f'    print("[{bus_name}] Devices found:", found_{idx} if found_{idx} else "NONE (check pull-ups & power)")',
            ])

    if b["spi"]:
        for idx, (bus_name, rmap) in enumerate(sorted(b["spi"].items())):
            cs = rmap.get("CS") or rmap.get("NSS")
            if cs:
                lines.extend([
                    f"    # Verify {bus_name} CS idle HIGH ({cs})",
                    f"    cs_{idx} = Pin({_pin(cs, python=True)}, Pin.OUT, value=1)",
                    f'    print("[{bus_name}] CS pin ({cs}) driven HIGH (deselected)")',
                ])

    if b["buzzer"]:
        bnet, bpin = b["buzzer"]
        lines.extend([
            f"    # Buzzer PWM chime ({bnet!r} on {bpin})",
            f"    bz = PWM(Pin({_pin(bpin, python=True)}), freq=2000, duty_u16=32768)",
            "    time.sleep_ms(120)",
            "    bz.duty_u16(0)",
            "    bz.deinit()",
            f'    print("[BUZZER] Played 2kHz chime on {bpin}")',
        ])

    lines.extend([
        '    print("[DONE] Compare results with the test plan. Starting heartbeat...")',
        "    tick = 0",
        "    while True:",
        '        print(f"[HEARTBEAT] tick={tick}")',
        "        tick += 1",
        "        time.sleep(1)",
        "",
        'if __name__ == "__main__":',
        "    run_bringup()",
        "",
    ])
    return "\n".join(lines)


def generate_arduino(spec: dict) -> str:
    proj = str((spec.get("project") or {}).get("friendly_name") or "Hardware Board")
    mcu = str((spec.get("pin_allocation") or {}).get("mcu") or "MCU").upper()
    rails = ", ".join(f"{r.get('net')}={r.get('voltage_v')}V" for r in ((spec.get("power_budget") or {}).get("rails") or []))
    b = _extract_buses(spec)
    issues = _smoke_pins(spec)
    if len(b["i2c"]) > 1:
        issues.append("Select a separate hardware Wire instance for each I2C bus")
    if b["i2c"] and not mcu.startswith(("STM32", "ESP32", "RP2040")):
        issues.append("Choose a compatible Arduino Wire implementation for this MCU")
    if issues:
        return '#error ' + json.dumps("REVIEW · " + "; ".join(issues), ensure_ascii=False) + '\n'

    lines = [
        "// Generated smoke test. Verify target and serial routing before upload.",
        "#include <Arduino.h>",
        "#include <Wire.h>",
        "",
        "void scanI2C(TwoWire &wire, const char *busName) {",
        '  Serial.print(busName); Serial.println(" scan");',
        "  int found = 0;",
        "  for (uint8_t addr = 0x08; addr <= 0x77; addr++) {",
        "    wire.beginTransmission(addr);",
        "    if (wire.endTransmission() == 0) {",
        '      Serial.print("  -> ACK 0x");',
        "      if (addr < 16) Serial.print('0');",
        "      Serial.println(addr, HEX);",
        "      found++;",
        "    }",
        "  }",
        '  if (found == 0) Serial.println("  -> NONE (verify pull-ups and rail power)");',
        "}",
        "",
        "void setup() {",
        "  Serial.begin(115200);",
        "  delay(500);",
        f'  Serial.println({json.dumps(proj + " (" + mcu + ")", ensure_ascii=False)});',
        f'  Serial.println({json.dumps("Expected rails: " + rails, ensure_ascii=False)});',
    ]
    for bus, pins in sorted(b["i2c"].items()):
        scl = _pin(pins["SCL"], python=False)
        sda = _pin(pins["SDA"], python=False)
        if mcu.startswith("STM32"):
            lines.extend([f"  Wire.setSDA({sda});", f"  Wire.setSCL({scl});", "  Wire.begin();"])
        elif mcu.startswith("RP2040"):
            lines.extend([f'  static_assert(PIN_WIRE_SDA == {sda} && PIN_WIRE_SCL == {scl}, "Check Pico Wire pins");',
                          "  Wire.begin();"])
        else:
            lines.append(f"  Wire.begin({sda}, {scl});")
        lines.append(f'  scanI2C(Wire, {json.dumps(bus)});')

    for pins in b["spi"].values():
        cs = pins.get("CS") or pins.get("NSS")
        if cs:
            pin = _pin(cs, python=False)
            lines.extend([f"  pinMode({pin}, OUTPUT);", f"  digitalWrite({pin}, HIGH);"])
    if b["buzzer"]:
        pin = _pin(b["buzzer"][1], python=False)
        lines.append(f"  tone({pin}, 2000, 120);")
    lines.extend([
        '  Serial.println("[DONE] Compare results with the test plan.");',
        "}",
        "",
        "void loop() {",
        "  static uint32_t tick = 0;",
        '  Serial.print("[HEARTBEAT] tick="); Serial.println(tick++);',
        "  delay(1000);",
        "}",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate MicroPython & Arduino board bring-up smoke-test firmware")
    ap.add_argument("--spec", type=Path, required=True, help="Input design_spec.json")
    ap.add_argument("--out-py", type=Path, help="Output MicroPython bringup_smoke.py")
    ap.add_argument("--out-ino", type=Path, help="Output Arduino/C++ bringup_smoke.ino")
    args = ap.parse_args()

    if not args.out_py and not args.out_ino:
        print("Error: specify --out-py and/or --out-ino", file=sys.stderr)
        return 2

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    if args.out_py:
        args.out_py.parent.mkdir(parents=True, exist_ok=True)
        args.out_py.write_text(generate_micropython(spec), encoding="utf-8")
        print(f"Generated MicroPython smoke test -> {args.out_py}")
    if args.out_ino:
        args.out_ino.parent.mkdir(parents=True, exist_ok=True)
        args.out_ino.write_text(generate_arduino(spec), encoding="utf-8")
        print(f"Generated Arduino/C++ smoke test -> {args.out_ino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
