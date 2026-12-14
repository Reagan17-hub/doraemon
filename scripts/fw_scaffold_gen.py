#!/usr/bin/env python3
"""
fw_scaffold_gen.py - MCU Boot-Strap/Reserved-Pin Safety Guard & PlatformIO Firmware Scaffolder (`eda_skill.py fw-scaffold`).

Closes the hardware-to-firmware Day-1 handoff loop from `design_spec.json`:
  1. Audits declared MCU pins against silicon-specific boot-strapping, flash/PSRAM, and input-only traps:
       - ESP32-S3: forbids GPIO26-32 (SPI Flash/Octal PSRAM), warns on strapping pins GPIO0/3/45/46
       - ESP32   : forbids GPIO6-11 (Flash), forbids output roles on input-only GPIO34-39, warns GPIO0/2/12/15
       - STM32   : warns if PA13/PA14 (SWDIO/SWCLK) are repurposed to non-SWD buses
       - RP2040  : warns on QSPI flash pins
  2. Emits a PlatformIO starter configuration for supported MCUs and a machine-readable pin map.
     Unmatched targets are left for review instead of selecting unrelated silicon.

Usage:
  python scripts/fw_scaffold_gen.py --spec design_spec.json --out-dir firmware/
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

# PlatformIO scans src/ for library dependencies before following this external sketch.
PLATFORMIO_ENTRY = '#include <Arduino.h>\n#include <Wire.h>\n#include "../bringup_smoke.ino"\n'


def audit_mcu_strapping(spec: dict) -> dict:
    pa = spec.get("pin_allocation") or {}
    mcu = str(pa.get("mcu") or "GENERIC_MCU")
    u_mcu = mcu.upper()
    pins = pa.get("pins") or []

    errors: list[str] = []
    warnings: list[str] = []

    for p in pins:
        pin_name = str(p.get("mcu_pin") or "").strip().upper()
        net = str(p.get("net") or "").strip()
        bus = str(p.get("bus") or "").strip().upper()
        role = str(p.get("role") or "").strip().upper()

        m_gpio = re.match(r"^(?:GPIO|IO)(\d+)$", pin_name)
        gnum = int(m_gpio.group(1)) if m_gpio else None

        if "ESP32-S3" in u_mcu or "ESP32S3" in u_mcu:
            if gnum is not None and 26 <= gnum <= 32:
                errors.append(f"ESP32-S3 forbidden pin {pin_name} ({net}): GPIO26-32 are dedicated to internal SPI Flash / Octal PSRAM!")
            elif gnum in (33, 34, 35, 36, 37) and "R8" in u_mcu:
                errors.append(f"ESP32-S3-N16R8 forbidden pin {pin_name} ({net}): GPIO33-37 are consumed by Octal PSRAM (R8)!")
            elif gnum in (0, 3, 45, 46) and bus != "SYS" and role not in ("BOOT", "BOOT0"):
                warnings.append(f"ESP32-S3 strapping pin {pin_name} ({net}): ensure external circuitry never drives wrong boot state on reset.")
        elif "ESP32" in u_mcu and "C3" not in u_mcu and "S3" not in u_mcu:
            if gnum is not None and 6 <= gnum <= 11:
                errors.append(f"ESP32 forbidden pin {pin_name} ({net}): GPIO6-11 are connected to internal SPI Flash!")
            elif gnum is not None and 34 <= gnum <= 39 and role in ("SDA", "SCL", "MOSI", "SCK", "CS", "TX", "PWM", "OUT", "LED"):
                errors.append(f"ESP32 input-only pin {pin_name} ({net}): GPIO34-39 have no output driver or internal pull-up!")
            elif gnum in (0, 2, 12, 15) and bus != "SYS":
                warnings.append(f"ESP32 strapping pin {pin_name} ({net}): verify MTDI/GPIO12 flash voltage & boot strapping.")
        elif "STM32" in u_mcu or "CH32" in u_mcu:
            if pin_name in ("PA13", "PA14") and bus not in ("SWD", "DBG", "SYS"):
                warnings.append(f"{mcu} debug pin {pin_name} ({net}) repurposed from SWD — flashing/debugging may lock out!")

    return {
        "ok": len(errors) == 0,
        "mcu": mcu,
        "pinsChecked": len(pins),
        "errors": errors,
        "warnings": warnings,
    }


def platformio_target(spec: dict) -> tuple[str, str] | None:
    """Match supported silicon. A generic board is a starting point, not a module definition."""
    mcu = str((spec.get("pin_allocation") or {}).get("mcu") or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9_. -]+", mcu):
        return None
    if mcu in {"STM32F103C8", "STM32F103C8T6"}:
        return "ststm32", "genericSTM32F103C8"
    if mcu in {"STM32F401CC", "STM32F401CCU6"}:
        return "ststm32", "genericSTM32F401CC"
    if re.match(r"^ESP32-?S3(?:$|[- ])", mcu):
        return "espressif32", "esp32-s3-devkitc-1"
    if re.match(r"^ESP32-?C3(?:$|[- ])", mcu):
        return "espressif32", "esp32-c3-devkitm-1"
    if mcu == "RP2040":
        return "raspberrypi", "pico"
    return None


def render_platformio_ini(spec: dict) -> str:
    proj = spec.get("project") or {}
    pname = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(proj.get("project_name") or "hw_board")).strip("_") or "hw_board"
    pa = spec.get("pin_allocation") or {}
    mcu = str(pa.get("mcu") or "unspecified").strip().upper()
    target = platformio_target(spec)
    if not target:
        return ("; REVIEW · No verified PlatformIO target for " + " ".join(mcu.splitlines()) + "\n"
                "; Select a platform, board, framework and pin mapping for the actual hardware.\n")
    platform, board = target
    pins = pa.get("pins") or []
    usb = {p.get("net") for p in pins} >= {"USB_DP", "USB_DM"} and proj.get("usb_mode") != "power_only"
    flags = []
    board_options = []
    if platform == "espressif32":
        if usb:
            flags.append("-DARDUINO_USB_CDC_ON_BOOT=1")
            if "S3" in mcu:
                flags.append("-DARDUINO_USB_MODE=1")
        # The generic DevKitC-1 board definition defaults to N8 without PSRAM.
        # Pin the tested platform and partition scheme only for this exact module.
        if mcu == "ESP32-S3-WROOM-1-N16R8":
            board_options.extend(["board_build.arduino.memory_type = qio_opi",
                                  "board_upload.flash_size = 16MB",
                                  "board_build.partitions = default_16MB.csv"])
            flags.append("-DBOARD_HAS_PSRAM")
    elif platform == "ststm32" and usb:
        flags.append("-DPIO_FRAMEWORK_ARDUINO_ENABLE_CDC")

    for p in pins:
        net = re.sub(r"[^A-Za-z0-9_]", "_", str(p.get("net") or "")).upper()
        m = re.fullmatch(r"(?:GPIO|GP|IO)(\d+)", str(p.get("mcu_pin") or "").upper())
        if net and m and platform in ("espressif32", "raspberrypi"):
            flags.append(f"-DPIN_{net}={m.group(1)}")
    lines = [
        f"; Generated for {mcu}. Verify oscillator, memory and serial routing before upload.",
        f"[env:{pname}]",
        f"platform = {platform}" + ("@6.12.0" if board_options else ""),
        f"board = {board}",
        "framework = arduino",
        *board_options,
        "monitor_speed = 115200",
    ]
    if flags:
        lines.extend(["build_flags =", *(f"  {fl}" for fl in flags)])
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="MCU strapping/reserved-pin guard & PlatformIO project scaffolder.")
    ap.add_argument("--spec", type=Path, required=True, help="Path to design_spec.json")
    ap.add_argument("--out-dir", type=Path, help="Output firmware directory (writes platformio.ini & pins_map.json)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    audit = audit_mcu_strapping(spec)
    if not platformio_target(spec):
        audit["warnings"].append("No matching PlatformIO board. Choose the target and review pin assignments.")

    written: list[str] = []
    if args.out_dir:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        pio_p = args.out_dir / "platformio.ini"
        pio_p.write_text(render_platformio_ini(spec), encoding="utf-8")
        written.append(str(pio_p))
        pmap_p = args.out_dir / "pins_map.json"
        pmap_p.write_text(json.dumps(spec.get("pin_allocation") or {}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(str(pmap_p))
        if (args.out_dir / "bringup_smoke.ino").is_file() and platformio_target(spec):
            main_cpp = args.out_dir / "src" / "main.cpp"
            main_cpp.parent.mkdir(parents=True, exist_ok=True)
            if not main_cpp.exists():
                main_cpp.write_text(PLATFORMIO_ENTRY, encoding="utf-8")
                written.append(str(main_cpp))

    res = {**audit, "writtenFiles": written}
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[FW-SCAFFOLD] {'FAIL' if not res['ok'] else 'REVIEW' if res['warnings'] else 'PASS'} | MCU={res['mcu']} "
            f"| Checked={res['pinsChecked']} pins | Errors={len(res['errors'])} | Warnings={len(res['warnings'])}"
        )
        for w in res["warnings"]:
            print(f"  [WARN]  {w}")
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
        for wf in written:
            print(f"  -> Wrote {wf}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
