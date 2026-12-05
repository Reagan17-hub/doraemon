#!/usr/bin/env python3
"""
bringup_fw_gen.py - Hardware bring-up smoke-test firmware generator (`eda_skill.py fw-smoke`).

Reads `design_spec.json` (`pin_allocation`, `power_budget`, `project`) and generates ready-to-flash
first-power-on board bring-up smoke tests exercising every declared peripheral:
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


def _gpio_num(pin_str: str) -> str:
    m = re.search(r"(\d+)", str(pin_str))
    return m.group(1) if m else f'"{pin_str}"'


def _ident(net: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", net.strip()).upper()


def _extract_buses(spec: dict) -> dict:
    pins = (spec.get("pin_allocation") or {}).get("pins") or []
    i2c_buses: dict[str, dict[str, str]] = {}
    spi_buses: dict[str, dict[str, str]] = {}
    buzzer_pin: tuple[str, str] | None = None
    led_pin: tuple[str, str] | None = None

    for p in pins:
        mp = str(p.get("mcu_pin") or "").strip()
        net = str(p.get("net") or "").strip()
        bus = str(p.get("bus") or "").upper()
        role = str(p.get("role") or "").upper()
        if not mp or not net:
            continue
        if bus.startswith("I2C"):
            i2c_buses.setdefault(bus, {})[role] = mp
        elif bus.startswith("SPI"):
            spi_buses.setdefault(bus, {})[role] = mp
        if "BUZZ" in net.upper() or "BEEP" in net.upper():
            buzzer_pin = (net, mp)
        if ("LED" in net.upper() or "STAT" in net.upper()) and not led_pin:
            led_pin = (net, mp)

    return {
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

    lines = [
        f'"""Auto-generated MicroPython Bring-Up Smoke Test for {proj} ({mcu})."""',
        "import time",
        "from machine import Pin, SoftI2C, PWM",
        "",
        f'BOARD_NAME = "{proj}"',
        f'MCU_NAME = "{mcu}"',
        f'EXPECTED_RAILS = "{rails}"',
        "",
        "def run_bringup():",
        '    print("=" * 56)',
        '    print(f"BRING-UP SMOKE TEST: {BOARD_NAME} ({MCU_NAME})")',
        '    print(f"Verify rails with DMM before test: {EXPECTED_RAILS}")',
        '    print("=" * 56)',
    ]

    if b["i2c"]:
        for idx, (bus_name, rmap) in enumerate(sorted(b["i2c"].items())):
            scl = _gpio_num(rmap.get("SCL", "9"))
            sda = _gpio_num(rmap.get("SDA", "8"))
            lines.extend([
                f"    # Scan {bus_name} (SCL={rmap.get('SCL')}, SDA={rmap.get('SDA')})",
                f"    i2c_{idx} = SoftI2C(scl=Pin({scl}), sda=Pin({sda}), freq=100000)",
                f"    found_{idx} = [hex(a) for a in i2c_{idx}.scan()]",
                f'    print("[{bus_name}] Devices found:", found_{idx} if found_{idx} else "NONE (check pull-ups & power)")',
            ])

    if b["spi"]:
        for bus_name, rmap in sorted(b["spi"].items()):
            cs = rmap.get("CS") or rmap.get("NSS")
            if cs:
                lines.extend([
                    f"    # Verify {bus_name} CS idle HIGH ({cs})",
                    f"    cs_{bus_name.lower()} = Pin({_gpio_num(cs)}, Pin.OUT, value=1)",
                    f'    print("[{bus_name}] CS pin ({cs}) driven HIGH (deselected)")',
                ])

    if b["buzzer"]:
        bnet, bpin = b["buzzer"]
        lines.extend([
            f"    # Buzzer PWM chime ({bnet} on {bpin})",
            f"    bz = PWM(Pin({_gpio_num(bpin)}), freq=2000, duty_u16=32768)",
            "    time.sleep_ms(120)",
            "    bz.duty_u16(0)",
            "    bz.deinit()",
            f'    print("[BUZZER] Played 2kHz chime on {bpin}")',
        ])

    lines.extend([
        '    print("[OK] Bring-up checks complete. Entering 1s heartbeat loop...")',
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
    proj = (spec.get("project") or {}).get("friendly_name") or "Hardware Board"
    mcu = (spec.get("pin_allocation") or {}).get("mcu") or "MCU"
    rails = ", ".join(f"{r.get('net')}={r.get('voltage_v')}V" for r in ((spec.get("power_budget") or {}).get("rails") or []))
    b = _extract_buses(spec)

    defs = []
    for p in b["pins"]:
        mp = str(p.get("mcu_pin") or "").strip()
        net = str(p.get("net") or "").strip()
        if mp and net:
            defs.append(f"#define PIN_{_ident(net):<20} {_gpio_num(mp)}  // {mp} ({p.get('bus','')})")

    lines = [
        f"// Auto-generated Arduino/C++ Bring-Up Smoke Test for {proj} ({mcu})",
        "#include <Arduino.h>",
        "#include <Wire.h>",
        "",
        *defs,
        "",
        "void scanI2C(TwoWire &wire, const char *busName) {",
        '  Serial.printf("[%s] Scanning I2C 0x08..0x77...\\n", busName);',
        "  int found = 0;",
        "  for (uint8_t addr = 0x08; addr <= 0x77; addr++) {",
        "    wire.beginTransmission(addr);",
        "    if (wire.endTransmission() == 0) {",
        '      Serial.printf("  -> Found device at 0x%02X\\n", addr);',
        "      found++;",
        "    }",
        "  }",
        '  if (found == 0) Serial.println("  -> NONE (verify pull-ups & rail power)");',
        "}",
        "",
        "void setup() {",
        "  Serial.begin(115200);",
        "  delay(500);",
        f'  Serial.println("=== BRING-UP SMOKE TEST: {proj} ({mcu}) ===");',
        f'  Serial.println("Expected rails: {rails}");',
    ]

    for bus_name, rmap in sorted(b["i2c"].items()):
        scl = _gpio_num(rmap.get("SCL", "9"))
        sda = _gpio_num(rmap.get("SDA", "8"))
        lines.extend([
            f"  Wire.begin({sda}, {scl});",
            f'  scanI2C(Wire, "{bus_name}");',
        ])

    for bus_name, rmap in sorted(b["spi"].items()):
        cs = rmap.get("CS") or rmap.get("NSS")
        if cs:
            lines.extend([
                f"  pinMode({_gpio_num(cs)}, OUTPUT);",
                f"  digitalWrite({_gpio_num(cs)}, HIGH); // {bus_name} CS idle high",
            ])

    if b["buzzer"]:
        bnet, bpin = b["buzzer"]
        lines.extend([
            f"  // Buzzer quick chime ({bnet} on {bpin})",
            f"  tone({_gpio_num(bpin)}, 2000, 120);",
        ])

    lines.extend([
        '  Serial.println("[OK] Bring-up setup complete.");',
        "}",
        "",
        "void loop() {",
        "  static uint32_t tick = 0;",
        '  Serial.printf("[HEARTBEAT] tick=%lu\\n", (unsigned long)(tick++));',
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
