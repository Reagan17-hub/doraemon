#!/usr/bin/env python3
"""
display_if_calc.py - Display Interface Bandwidth, Frame-Rate, SRAM & Backlight Boost Solver (`eda_skill.py disp-calc`).

Audits TFT LCD, OLED, and E-Paper interface feasibility before schematic freeze:
  1. Computes required raw pixel data rate (`W * H * bpp * fps`) vs effective bus throughput
     (`i2c`, `spi`, `qspi`, `rgb565`) with protocol framing overhead.
  2. Computes full framebuffer SRAM footprint (KB) and checks against available MCU SRAM (`--sram-kb`).
  3. Checks backlight LED string voltage (`N_series * 3.1V`) against system rail (`--vsys`), flagging
     when a dedicated boost backlight IC (MT9284/TPS61165) is mandatory.

Usage:
  python scripts/display_if_calc.py --width 320 --height 240 --bpp 16 --fps 30 --interface spi --bus-mhz 40 --sram-kb 512 --bl-series 4 --vsys 3.3 --has-bl-boost
"""
from __future__ import annotations

import argparse
import json

BUS_EFFICIENCY = {
    "i2c": 0.72,     # 8-bit + ACK + address overhead
    "spi": 0.85,     # 1-lane SPI + command/CS overhead
    "qspi": 3.40,    # 4-lane QSPI effective bits per clock
    "rgb565": 13.5,  # 16-bit parallel RGB minus H/V blanking (~15%)
}


def solve_display(args: argparse.Namespace) -> dict:
    req_mbps = (args.width * args.height * args.bpp * args.fps) / 1e6
    eff_mbps = args.bus_mhz * BUS_EFFICIENCY[args.interface]
    max_fps = (eff_mbps * 1e6) / max(1, args.width * args.height * args.bpp)
    fb_kb = (args.width * args.height * args.bpp) / (8.0 * 1024.0)

    bl_v_req = round(args.bl_series * 3.1, 2)
    needs_boost = args.bl_series > 0 and bl_v_req > (args.vsys - 0.4)

    issues: list[str] = []
    warnings: list[str] = []

    if req_mbps > eff_mbps:
        issues.append(
            f"Display bandwidth overflow: {args.width}x{args.height}@{args.bpp}bpp {args.fps}fps requires {req_mbps:.2f} Mbps "
            f"but {args.interface.upper()} @ {args.bus_mhz}MHz delivers {eff_mbps:.2f} Mbps (max {max_fps:.1f} fps)"
        )
    if args.sram_kb is not None and fb_kb > args.sram_kb * 0.75:
        warnings.append(
            f"Full framebuffer ({fb_kb:.1f} KB) exceeds 75%% of MCU SRAM ({args.sram_kb} KB): use partial strip buffer (LVGL 1/10 screen) or external PSRAM"
        )
    if needs_boost and not args.has_bl_boost:
        issues.append(
            f"Backlight string ({args.bl_series}x series LEDs = {bl_v_req:.1f}V) exceeds V_sys ({args.vsys:.1f}V): MUST add boost LED driver (MT9284/TPS61165) or pass --has-bl-boost"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "required_mbps": round(req_mbps, 2),
            "effective_bus_mbps": round(eff_mbps, 2),
            "max_achievable_fps": round(max_fps, 1),
            "framebuffer_kb": round(fb_kb, 1),
            "backlight_v_req": bl_v_req,
            "needs_backlight_boost": needs_boost,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Display interface bandwidth, FPS, SRAM & backlight boost solver")
    ap.add_argument("--width", type=int, required=True, help="Horizontal pixels")
    ap.add_argument("--height", type=int, required=True, help="Vertical pixels")
    ap.add_argument("--bpp", type=int, default=16, help="Bits per pixel (1, 8, 16, 24)")
    ap.add_argument("--fps", type=float, default=30.0, help="Target refresh rate (FPS)")
    ap.add_argument("--interface", choices=sorted(BUS_EFFICIENCY.keys()), default="spi")
    ap.add_argument("--bus-mhz", type=float, default=40.0, help="Interface clock in MHz (e.g. 0.4 for 400kHz I2C, 40 for SPI)")
    ap.add_argument("--sram-kb", type=float, default=None, help="Optional MCU internal SRAM in KB")
    ap.add_argument("--bl-series", type=int, default=0, help="Number of white backlight LEDs in series")
    ap.add_argument("--vsys", type=float, default=3.3, help="System supply rail voltage (V)")
    ap.add_argument("--has-bl-boost", action="store_true", help="Confirm dedicated boost backlight driver is populated")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = solve_display(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[disp-calc] {verdict} | {args.width}x{args.height}@{args.bpp}bpp {args.fps}fps ({args.interface.upper()} {args.bus_mhz}MHz) | "
            f"{r['required_mbps']}/{r['effective_bus_mbps']} Mbps (max {r['max_achievable_fps']} fps) | FB={r['framebuffer_kb']}KB"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
