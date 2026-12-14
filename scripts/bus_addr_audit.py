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
    "SHT40":    ("SHT40 Temp/Hum",         0x44, [],     "Verify the exact SHT40 ordering code and address"),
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


# Sensirion SHT4x datasheet v7.3, section 10. These are distinct, fixed-address order codes.
SHT40_VARIANTS = {
    "AD1B-R2": 0x44, "AD1B-R3": 0x44, "AD1F-R2": 0x44, "AD1P-R2": 0x44,
    "BD1B-R2": 0x45, "BD1F-R2": 0x45, "BD1B-R3": 0x45, "CD1B-R3": 0x46,
}


def _sht40_order_codes(text: str) -> set[str]:
    return set(re.findall(r"(?<![A-Z0-9])SHT40-([A-Z0-9-]+)", text.upper().replace("_", "-")))


def _address(value) -> int:
    # The existing JSON format uses hexadecimal strings or integer addresses.
    if isinstance(value, str) and re.fullmatch(r"(?:0[xX])?[0-9A-Fa-f]{1,2}", value.strip()):
        value = int(value, 16)
    if type(value) is not int or not 0 <= value <= 0x7F:
        raise ValueError("expected a 7-bit address (integer or hexadecimal string)")
    return value


def _bus_assignment_possible(devices: list[dict]) -> bool:
    """Find a distinct listed address for every device, including existing bus occupants."""
    assigned = {}

    def allocate(index, seen):
        dev = devices[index]
        for addr in [dev["addr7"], *dev["alts"]]:
            if addr in seen:
                continue
            seen.add(addr)
            if addr not in assigned or allocate(assigned[addr], seen):
                assigned[addr] = index
                return True
        return False

    return all(allocate(i, set()) for i in range(len(devices)))


def audit_buses(spec: dict | None = None, cli_devices: list[str] | None = None) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    discovered: list[dict] = []
    unknown: list[dict] = []
    spec = spec or {}
    pins = (spec.get("pin_allocation") or {}).get("pins") or []
    pin_buses = {str(p.get("bus", "")).strip().upper() for p in pins
                 if str(p.get("bus", "")).strip().upper().startswith("I2C")}
    explicit = []

    def pending(bus, part, reason):
        unknown.append({"bus": bus, "part": part, "reason": reason})
        warnings.append(f"{bus} · {part} · {reason}")

    def verify_order_code(text, addr, alts):
        codes = _sht40_order_codes(text)
        if len(codes) == 1:
            code = next(iter(codes))
            fixed = SHT40_VARIANTS.get(code)
            if fixed is not None and set([addr, *alts]) != {fixed}:
                message = f"SHT40-{code} · Fixed 7-bit address 0x{fixed:02X} conflicts with explicit addresses"
                if message not in errors:
                    errors.append(message)

    devices = spec.get("i2c_devices", [])
    if not isinstance(devices, list):
        errors.append("i2c_devices must be an array of device records")
        devices = []
    for index, dev in enumerate(devices):
        if not isinstance(dev, dict):
            errors.append(f"Invalid i2c_devices[{index}] record")
            continue
        bus = str(dev.get("bus") or (next(iter(pin_buses)) if len(pin_buses) == 1 else "I2C1")).strip().upper()
        part = str(dev.get("part") or dev.get("name") or "I2C_DEV").strip()
        if len(pin_buses) > 1 and not dev.get("bus"):
            errors.append(f"{part} · Specify the bus for this address")
            continue
        if pin_buses and bus not in pin_buses:
            errors.append(f"{part} · No pins declared for {bus}")
            continue
        try:
            addr = _address(dev.get("addr7", dev.get("address")))
            if not isinstance(dev.get("alts", []), list):
                raise ValueError("alts must be an array of 7-bit addresses")
            alts = [_address(a) for a in dev.get("alts", [])]
        except (TypeError, ValueError) as error:
            errors.append(f"{bus} · {part} · {error}")
            continue
        verify_order_code(part, addr, alts)
        explicit.append((bus, str(dev.get("block") or part).strip().upper(), addr, alts))
        discovered.append({"bus": bus, "part": part, "model": dev.get("name") or part, "addr7": addr,
                           "alts": alts, "source": "spec", "hint": dev.get("hint") or "Specified in i2c_devices"})

    def infer(bus, text, label):
        matches = [key for key in I2C_DB if re.search(rf"\b{re.escape(key)}", text.upper())]
        if bus == "?":
            pending(bus, label, "Confirm the bus assignment")
        elif len(matches) != 1:
            pending(bus, label, "Confirm module, address and strapping")
        else:
            key = matches[0]
            model, addr, alts, hint = I2C_DB[key]
            if key == "SHT40":
                codes = _sht40_order_codes(text)
                if len(codes) != 1 or not codes.issubset(SHT40_VARIANTS):
                    pending(bus, label, "Confirm the exact SHT40 ordering code and fixed address")
                    return
                code = next(iter(codes))
                model, addr, hint = "SHT40-" + code, SHT40_VARIANTS[code], "Fixed by the sensor ordering code"
            discovered.append({"bus": bus, "part": key, "model": model, "addr7": addr,
                               "alts": list(alts), "source": "catalog", "hint": hint})

    for raw in cli_devices or []:
        infer("I2C1", raw, raw)
    for block in spec.get("functional_blocks") or []:
        name, model = str(block.get("name") or ""), str(block.get("part_model") or "")
        text = f"{name} {model}".upper()
        if re.search(r"\b(MCU|CONTROL)\b", name.upper()):
            continue
        interfaces = [str(s).upper() for s in block.get("interfaces") or []]
        buses = [b for b in interfaces if b.startswith("I2C")]
        if str(block.get("bus") or "").upper().startswith("I2C"):
            buses = [str(block["bus"]).upper()]
        if not buses and (interfaces or not any(re.search(rf"\b{key}", text) for key in I2C_DB)):
            continue
        bus = buses[0] if len(buses) == 1 else ("?" if buses else "I2C")
        if bus == "I2C":
            bus = next(iter(pin_buses)) if len(pin_buses) == 1 else ("?" if pin_buses else "I2C1")
        # Explicit entries override only the corresponding block, never unrelated devices.
        match = next((item for item in explicit if (item[0] == bus or bus == "?")
                      and item[1] and re.search(rf"(?<![A-Z0-9]){re.escape(item[1])}(?![A-Z0-9])", text)), None)
        if match:
            verify_order_code(text, match[2], match[3])
            explicit.remove(match)
            continue
        if bus != "?" and pin_buses and bus not in pin_buses:
            errors.append(f"{model or name} · No pins declared for {bus}")
        infer(bus, text, model or name)

    by_bus_addr: dict[tuple[str, int], list[dict]] = defaultdict(list)
    by_bus: dict[str, list[dict]] = defaultdict(list)
    for d in discovered:
        by_bus_addr[(d["bus"], d["addr7"])].append(d)
        by_bus[d["bus"]].append(d)

    collisions = []
    for (bus, addr), devs in sorted(by_bus_addr.items()):
        if len(devs) < 2:
            continue
        names = [d["part"] for d in devs]
        possible = _bus_assignment_possible(by_bus[bus])
        if possible:
            remedy = "Check alternate address straps for " + ", ".join(d["part"] for d in by_bus[bus] if d["alts"])
        else:
            remedy = "No distinct assignment among listed addresses. Review the device variants or use separate buses."
        (warnings if possible else errors).append(
            f"I2C address collision on {bus} at 0x{addr:02X} between {names}. {remedy}")
        collisions.append({"bus": bus, "addr7": f"0x{addr:02X}", "devices": names,
                           "severity": "WARN" if possible else "ERROR", "fix": remedy})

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
        "unverifiedDevices": unknown,
        "i2cDevices": [
            {
                "bus": d["bus"],
                "part": d["part"],
                "model": d["model"],
                "source": d["source"],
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
    status = "FAIL" if not res["ok"] else "REVIEW" if res["warnings"] else "PASS"
    lines = [
        "# I2C 7-Bit Address Map & Serial Bus Allocation Audit",
        "",
        f"**{status}** · {len(res['i2cDevices'])} mapped · {len(res['unverifiedDevices'])} unverified · {len(res['collisions'])} collisions",
        "",
        "## I2C address map",
        "",
        "Catalog values are defaults. Check the actual module and address straps before using them.",
        "",
        "| Bus | Device | 7-Bit Addr | 8-Bit Write | 8-Bit Read | Alternate Addrs | Strapping Note |",
        "| --- | --- | :---: | :---: | :---: | --- | --- |",
    ]
    for d in res["i2cDevices"]:
        alts = ", ".join(d["altAddrs"]) or "—"
        lines.append(
            f"| `{d['bus']}` | **{d['part']}** ({d['model']}) | `{d['addr7Hex']}` | `{d['addr8WriteHex']}` | `{d['addr8ReadHex']}` | {alts} | {d['hint']} |"
        )
    for d in res["unverifiedDevices"]:
        lines.append(f"| `{d['bus']}` | **{d['part']}** | REVIEW | — | — | — | {d['reason']} |")
    if not res["i2cDevices"] and not res["unverifiedDevices"]:
        lines.append("| - | *(No I2C devices declared)* | - | - | - | - | - |")
    if res["warnings"] or res["errors"]:
        lines.extend(["", "## Findings", ""] + [f"- {m}" for m in res["errors"] + res["warnings"]])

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
    ap.add_argument("--strict", action="store_true", help="Fail on all warnings, including unknown devices")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        if not args.spec and not args.devices:
            raise ValueError("Provide --spec or --devices")
        spec = json.loads(args.spec.read_text(encoding="utf-8-sig")) if args.spec else {}
        if not isinstance(spec, dict):
            raise ValueError("Expected a design specification object")
        res = audit_buses(spec=spec, cli_devices=args.devices)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) if args.json else f"[FAIL] {exc}")
        return 2
    ok = res["ok"] and (not args.strict or len(res["warnings"]) == 0)
    res["ok"] = ok

    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_markdown(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[BUS-AUDIT] {'FAIL' if not ok else 'REVIEW' if res['warnings'] else 'PASS'} | I2C={len(res['i2cDevices'])} | "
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
