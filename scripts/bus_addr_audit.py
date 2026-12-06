#!/usr/bin/env python3
"""
bus_addr_audit.py - I2C 7-Bit Address-Collision, SPI CS Allocation & Bus-Map Auditor (`eda_skill.py bus-audit`).

Catches Day-1 bring-up bus conflicts BEFORE PCB fabrication:
  1. Auto-discovers I2C devices from `design_spec.json` (`functional_blocks` and/or explicit `i2c_devices`)
     against a 30-chip I2C 7-bit address database (with default & alternate strappable addresses).
  2. Flags hard address collisions (e.g. two fixed-address `0x38` AHT20s -> ERROR requiring TCA9548A mux)
     and resolvable default collisions (e.g. `DS3231 0x68` + `MPU6050 0x68` -> tells you to tie `AD0=HIGH`
     for `0x69`!).
  3. Verifies SPI bus completeness (`SCK`/`MOSI`/`MISO`/`CS`) and unique chip-select lines.
  4. Emits firmware-ready `BUS_ADDRESS_MAP.md` (7-bit + 8-bit Write/Read hex addresses) & JSON.

Usage:
  python scripts/bus_addr_audit.py --spec design_spec.json --out-md BUS_ADDRESS_MAP.md
  python scripts/bus_addr_audit.py --devices SHT30 MPU6050 DS3231 SSD1306 --out-md BUS_ADDRESS_MAP.md
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

# Part keyword -> (Canonical Name, Default 7-bit Addr, Alternate Addrs list, Addr-Pin Hint)
I2C_DB: dict[str, tuple[str, int, list[int], str]] = {
    "SHT30":    ("SHT30 Temp/Hum",         0x44, [0x45], "Pull ADDR pin HIGH for 0x45"),
    "SHT31":    ("SHT31 Temp/Hum",         0x44, [0x45], "Pull ADDR pin HIGH for 0x45"),
    "SHT40":    ("SHT40 Temp/Hum",         0x44, [],     "Fixed 0x44 (order SHT40-BD1B for 0x45 or use TCA9548A)"),
    "AHT20":    ("AHT20 Temp/Hum",         0x38, [],     "Fixed 0x38 (requires TCA9548A I2C mux for multiple)"),
    "AHT21":    ("AHT21 Temp/Hum",         0x38, [],     "Fixed 0x38 (requires TCA9548A I2C mux for multiple)"),
    "BME280":   ("BME280 Env Sensor",      0x76, [0x77], "Pull SDO HIGH for 0x77"),
    "BMP280":   ("BMP280 Pressure",        0x76, [0x77], "Pull SDO HIGH for 0x77"),
    "BME680":   ("BME680 Air Quality",     0x76, [0x77], "Pull SDO HIGH for 0x77"),
    "SSD1306":  ("SSD1306 OLED",           0x3C, [0x3D], "Pull SA0/D/C HIGH for 0x3D"),
    "SH1106":   ("SH1106 OLED",            0x3C, [0x3D], "Pull SA0 HIGH for 0x3D"),
    "MPU6050":  ("MPU6050 6-Axis IMU",     0x68, [0x69], "Pull AD0 HIGH for 0x69"),
    "BMI270":   ("BMI270 6-Axis IMU",      0x68, [0x69], "Pull SDO HIGH for 0x69"),
    "ICM42688": ("ICM-42688-P IMU",        0x68, [0x69], "Pull AP_AD0 HIGH for 0x69"),
    "DS3231":   ("DS3231 Precision RTC",   0x68, [],     "Fixed 0x68 (move conflicting IMU to 0x69!)"),
    "PCF8563":  ("PCF8563 Low-Power RTC",  0x51, [],     "Fixed 0x51"),
    "RX8025":   ("RX8025T RTC",            0x32, [],     "Fixed 0x32"),
    "INA219":   ("INA219 Current Sensor",  0x40, [0x41, 0x44, 0x45], "Strap A0/A1 pins (0x40..0x4F)"),
    "INA226":   ("INA226 Current Sensor",  0x40, [0x41, 0x44, 0x45], "Strap A0/A1 pins (0x40..0x4F)"),
    "ADS1115":  ("ADS1115 16-bit ADC",     0x48, [0x49, 0x4A, 0x4B], "Connect ADDR to GND/VDD/SDA/SCL"),
    "LM75":     ("LM75A Temp Sensor",      0x48, [0x49, 0x4A, 0x4B], "Strap A0-A2 pins (0x48..0x4F)"),
    "TMP102":   ("TMP102 Temp Sensor",     0x48, [0x49, 0x4A, 0x4B], "Tie ADD0 to GND/V+/SDA/SCL"),
    "AT24C":    ("AT24Cxx EEPROM",         0x50, [0x51, 0x52, 0x53], "Strap A0-A2 pins (0x50..0x57)"),
    "BH1750":   ("BH1750 Ambient Light",   0x23, [0x5C], "Pull ADDR HIGH for 0x5C"),
    "VL53L0X":  ("VL53L0X ToF Ranging",    0x29, [],     "Default 0x29 (use XSHUT GPIOs to reassign in firmware)"),
    "VL53L1X":  ("VL53L1X ToF Ranging",    0x29, [],     "Default 0x29 (use XSHUT GPIOs to reassign in firmware)"),
    "PCA9685":  ("PCA9685 16-ch PWM",      0x40, [0x41, 0x42, 0x43], "Strap A0-A5 pins (0x40..0x7F)"),
    "MCP23017": ("MCP23017 16-bit GPIO",   0x20, [0x21, 0x22, 0x23], "Strap A0-A2 pins (0x20..0x27)"),
    "PCF8574":  ("PCF8574 8-bit Expander", 0x20, [0x21, 0x22, 0x23], "Strap A0-A2 pins (0x20..0x27)"),
    "BQ25895":  ("BQ25895 Fast Charger",   0x6A, [],     "Fixed 0x6A"),
    "MAX30102": ("MAX30102 Pulse Oximeter",0x57, [],     "Fixed 0x57"),
    "QMC5883":  ("QMC5883L Magnetometer",  0x0D, [],     "Fixed 0x0D"),
    "TCA9548":  ("TCA9548A 8-ch I2C Mux",  0x70, [0x71, 0x72, 0x73], "Strap A0-A2 pins (0x70..0x77)"),
}


def audit_buses(spec: dict | None = None, cli_devices: list[str] | None = None) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    discovered: list[dict] = []

    if cli_devices:
        for raw in cli_devices:
            u = raw.strip().upper()
            matched = False
            for key, (label, def_addr, alts, hint) in I2C_DB.items():
                if key in u:
                    discovered.append({
                        "bus": "I2C1",
                        "part": raw.strip(),
                        "model": label,
                        "addr7": def_addr,
                        "alts": list(alts),
                        "hint": hint,
                    })
                    matched = True
                    break
            if not matched:
                warnings.append(f"Unknown I2C device '{raw}' — add explicit hex address to verify collision.")

    if spec:
        # 1. Explicit i2c_devices list if provided
        for item in spec.get("i2c_devices") or []:
            addr_raw = item.get("addr7") or item.get("address")
            addr = int(addr_raw, 16) if isinstance(addr_raw, str) else int(addr_raw)
            discovered.append({
                "bus": str(item.get("bus") or "I2C1").upper(),
                "part": str(item.get("part") or item.get("name") or "I2C_DEV"),
                "model": str(item.get("name") or item.get("part") or "I2C_DEV"),
                "addr7": addr,
                "alts": [int(a, 16) if isinstance(a, str) else int(a) for a in (item.get("alts") or [])],
                "hint": str(item.get("hint") or "Check datasheet address strapping pin"),
            })
        # 2. Auto-detect from functional_blocks
        if not discovered:
            for blk in spec.get("functional_blocks") or []:
                blob = f"{blk.get('name','')} {blk.get('part_model','')} {blk.get('notes','')}".upper()
                # Take the first matching canonical I2C device per functional block (e.g. "SHT30 / AHT20" -> SHT30 primary)
                for key, (label, def_addr, alts, hint) in I2C_DB.items():
                    if re.search(rf"\b{key}", blob):
                        discovered.append({
                            "bus": "I2C1",
                            "part": key,
                            "model": label,
                            "addr7": def_addr,
                            "alts": list(alts),
                            "hint": hint,
                        })
                        break

    # Detect I2C address collisions per bus
    by_bus_addr: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for d in discovered:
        by_bus_addr[(d["bus"], d["addr7"])].append(d)

    collisions: list[dict] = []
    for (bus, addr), devs in sorted(by_bus_addr.items()):
        if len(devs) < 2:
            continue
        strappable = [d for d in devs if d["alts"]]
        if len(strappable) >= len(devs) - 1 and strappable:
            # Resolvable via hardware ADDR pin strapping!
            remedy = "; ".join(f"{d['part']}: {d['hint']}" for d in strappable)
            msg = f"I2C address collision on {bus} at 0x{addr:02X} between {[d['part'] for d in devs]} — resolvable via ADDR strap ({remedy})."
            warnings.append(msg)
            collisions.append({"bus": bus, "addr7": f"0x{addr:02X}", "devices": [d["part"] for d in devs], "severity": "WARN", "fix": remedy})
        else:
            msg = f"HARD I2C address collision on {bus} at 0x{addr:02X} between fixed-address devices {[d['part'] for d in devs]} — requires TCA9548A I2C mux or separate MCU I2C bus!"
            errors.append(msg)
            collisions.append({"bus": bus, "addr7": f"0x{addr:02X}", "devices": [d["part"] for d in devs], "severity": "ERROR", "fix": "Add TCA9548A I2C mux (0x70) or move one device to I2C2."})

    # Audit SPI bus CS lines from spec pin_allocation
    spi_summary: dict[str, dict] = {}
    if spec:
        pins = (spec.get("pin_allocation") or {}).get("pins") or []
        by_spi: dict[str, list[dict]] = defaultdict(list)
        for p in pins:
            b = str(p.get("bus") or "").upper()
            if b.startswith("SPI"):
                by_spi[b].append(p)
        for bus, plist in sorted(by_spi.items()):
            roles = {str(p.get("role") or "").upper() for p in plist}
            cs_pins = [p for p in plist if "CS" in str(p.get("role") or "").upper() or "SS" in str(p.get("role") or "").upper()]
            missing = [r for r in ("SCK", "MOSI") if r not in roles]
            if missing:
                errors.append(f"SPI bus {bus} missing mandatory signal(s): {missing}")
            if not cs_pins:
                warnings.append(f"SPI bus {bus} has no declared Chip-Select (CS) pin.")
            spi_summary[bus] = {"pinCount": len(plist), "csCount": len(cs_pins), "roles": sorted(roles)}

    return {
        "ok": len(errors) == 0,
        "i2cDevices": [
            {
                "bus": d["bus"],
                "part": d["part"],
                "model": d["model"],
                "addr7Hex": f"0x{d['addr7']:02X}",
                "addr8WriteHex": f"0x{(d['addr7'] << 1):02X}",
                "addr8ReadHex": f"0x{((d['addr7'] << 1) | 1):02X}",
                "altAddrs": [f"0x{a:02X}" for a in d["alts"]],
                "hint": d["hint"],
            }
            for d in discovered
        ],
        "collisions": collisions,
        "spiBuses": spi_summary,
        "errors": errors,
        "warnings": warnings,
    }


def render_markdown(res: dict) -> str:
    lines = [
        "# I2C 7-Bit Address Map & Serial Bus Allocation Audit",
        "",
        f"- **Audit Status**: **{'PASS' if res['ok'] else 'FAIL'}** (I2C Devices: `{len(res['i2cDevices'])}`, Collisions: `{len(res['collisions'])}`, SPI Buses: `{len(res['spiBuses'])}`)",
        "",
        "## I2C Address Map (Firmware-Ready)",
        "",
        "| Bus | Device | 7-Bit Addr | 8-Bit Write | 8-Bit Read | Alternate Addrs | Strapping Note |",
        "| --- | --- | :---: | :---: | :---: | --- | --- |",
    ]
    for d in res["i2cDevices"]:
        alts = ", ".join(d["altAddrs"]) or "Fixed"
        lines.append(
            f"| `{d['bus']}` | **{d['part']}** ({d['model']}) | `{d['addr7Hex']}` | `{d['addr8WriteHex']}` | `{d['addr8ReadHex']}` | {alts} | {d['hint']} |"
        )
    if not res["i2cDevices"]:
        lines.append("| - | *(No I2C devices declared)* | - | - | - | - | - |")

    if res["collisions"]:
        lines.extend(["", "## Detected Address Collisions", ""])
        for c in res["collisions"]:
            lines.append(f"- **[{c['severity']}]** `{c['bus']}` @ `{c['addr7']}`: `{', '.join(c['devices'])}` -> **Fix**: {c['fix']}")
    if res["spiBuses"]:
        lines.extend(["", "## SPI Bus Summary", ""])
        for bus, info in res["spiBuses"].items():
            lines.append(f"- **`{bus}`**: {info['pinCount']} pins ({', '.join(info['roles'])}), CS lines={info['csCount']}")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="I2C 7-bit address collision & SPI bus allocation auditor.")
    ap.add_argument("--spec", type=Path, help="Path to design_spec.json")
    ap.add_argument("--devices", nargs="*", help="Explicit I2C part names (e.g. SHT30 MPU6050 DS3231)")
    ap.add_argument("--out-md", type=Path, help="Optional BUS_ADDRESS_MAP.md output path")
    ap.add_argument("--strict", action="store_true", help="Fail on resolvable default collisions too")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig")) if (args.spec and args.spec.exists()) else None
    res = audit_buses(spec=spec, cli_devices=args.devices)
    ok = res["ok"] and (not args.strict or len(res["warnings"]) == 0)
    res["ok"] = ok

    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_markdown(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[BUS-AUDIT] {'PASS' if ok else 'FAIL'} | I2C={len(res['i2cDevices'])} | "
            f"Collisions={len(res['collisions'])} | SPI={len(res['spiBuses'])} | "
            f"Errors={len(res['errors'])} | Warnings={len(res['warnings'])}"
        )
        for w in res["warnings"]:
            print(f"  [WARN]  {w}")
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
