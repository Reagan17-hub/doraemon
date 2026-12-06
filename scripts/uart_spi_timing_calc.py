#!/usr/bin/env python3
"""
uart_spi_timing_calc.py - UART Baud-Rate Error & SPI Round-Trip Timing Budget Auditor (`eda_skill.py serial-calc`).

Catches two silent bring-up failures on MCU boards:
  1. `uart`: Computes integer/fractional BRG divider baud error + TX/RX clock ppm tolerance against
     the strict 2.0% framing error ceiling (catches e.g. 16 MHz MCU @ 115200 bps = 3.55% garbled UART!).
  2. `spi`: Computes SPI MISO round-trip delay (2 * t_prop_pcb + t_co_slave + t_iso_rt + t_su_mcu)
     against half-period `T_sclk / 2`, catching isolator / level-shifter / long-trace MISO setup failures!

Usage:
  python scripts/uart_spi_timing_calc.py uart --pclk-mhz 16 --baud 115200 --oversample 16
  python scripts/uart_spi_timing_calc.py spi --sclk-mhz 20 --trace-mm 120 --tco-ns 12 --tsu-ns 5 --iso-rt-ns 0
"""
from __future__ import annotations

import argparse
import json


def solve_uart(args: argparse.Namespace) -> dict:
    pclk_hz = args.pclk_mhz * 1e6
    ideal_div = pclk_hz / (args.oversample * args.baud)
    if args.fractional:
        # 4-bit fractional divider (STM32/ESP32 style: 1/16 step)
        actual_div = max(1.0, round(ideal_div * 16.0) / 16.0)
    else:
        actual_div = max(1.0, float(round(ideal_div)))

    actual_baud = pclk_hz / (args.oversample * actual_div)
    div_err_pct = abs(actual_baud - args.baud) / args.baud * 100.0
    clk_err_pct = (args.clk_ppm / 1e6) * 100.0
    total_err_pct = div_err_pct + clk_err_pct

    issues: list[str] = []
    warnings: list[str] = []

    if total_err_pct > 2.0:
        issues.append(
            f"UART total baud error ({total_err_pct:.2f}%) exceeds 2.0% framing ceiling "
            f"(actual={actual_baud:.0f} vs target={args.baud:.0f} bps): enable fractional BRG, 8x oversampling, or adjust PCLK"
        )
    elif total_err_pct > 1.5:
        warnings.append(f"UART baud error ({total_err_pct:.2f}%) is close to 2.0% limit (leaves minimal peer tolerance)")

    return {
        "mode": "uart",
        "passed": len(issues) == 0,
        "results": {
            "ideal_divider": round(ideal_div, 3),
            "actual_divider": round(actual_div, 4),
            "actual_baud": round(actual_baud, 1),
            "divider_error_pct": round(div_err_pct, 3),
            "clock_error_pct": round(clk_err_pct, 4),
            "total_error_pct": round(total_err_pct, 3),
        },
        "issues": issues,
        "warnings": warnings,
    }


def solve_spi(args: argparse.Namespace) -> dict:
    t_sclk_ns = 1000.0 / args.sclk_mhz
    t_budget_ns = t_sclk_ns / 2.0  # Standard Mode 0/3 MISO capture on opposite edge
    # FR4 microstrip propagation ~6.5 ps/mm -> round-trip (SCLK out + MISO back) = 2 * trace_mm * 0.0065 ns
    t_pcb_rt_ns = 2.0 * args.trace_mm * 0.0065
    t_total_ns = t_pcb_rt_ns + args.tco_ns + args.tsu_ns + args.iso_rt_ns
    margin_ns = t_budget_ns - t_total_ns
    max_sclk_mhz = 500.0 / max(0.5, t_total_ns)

    issues: list[str] = []
    warnings: list[str] = []

    if margin_ns < 0.0:
        issues.append(
            f"SPI MISO setup violation: round-trip delay ({t_total_ns:.1f} ns) exceeds half-cycle budget ({t_budget_ns:.1f} ns @ {args.sclk_mhz} MHz); "
            f"cap SCLK <= {max_sclk_mhz:.1f} MHz or shorten trace/isolator delay"
        )
    elif margin_ns < 3.0:
        warnings.append(f"Tight SPI setup margin ({margin_ns:.1f} ns < 3.0 ns); verify across PVT corners")

    return {
        "mode": "spi",
        "passed": len(issues) == 0,
        "results": {
            "sclk_period_ns": round(t_sclk_ns, 2),
            "half_cycle_budget_ns": round(t_budget_ns, 2),
            "pcb_roundtrip_ns": round(t_pcb_rt_ns, 2),
            "total_delay_ns": round(t_total_ns, 2),
            "setup_margin_ns": round(margin_ns, 2),
            "max_safe_sclk_mhz": round(max_sclk_mhz, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="UART baud-rate error & SPI round-trip timing budget auditor")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_uart = sub.add_parser("uart", help="Audit UART baud-rate divider + clock ppm error")
    p_uart.add_argument("--pclk-mhz", type=float, required=True, help="UART peripheral clock in MHz")
    p_uart.add_argument("--baud", type=float, required=True, help="Target baud rate (e.g. 115200, 921600)")
    p_uart.add_argument("--oversample", type=int, choices=(8, 16), default=16, help="UART oversampling factor (16 or 8)")
    p_uart.add_argument("--fractional", action="store_true", help="MCU supports 4-bit fractional baud-rate generator")
    p_uart.add_argument("--clk-ppm", type=float, default=50.0, help="Clock source tolerance in ppm (default: 50; internal RC ~10000)")
    p_uart.add_argument("--json", action="store_true")

    p_spi = sub.add_parser("spi", help="Audit SPI MISO round-trip setup timing budget")
    p_spi.add_argument("--sclk-mhz", type=float, required=True, help="SPI clock frequency in MHz")
    p_spi.add_argument("--trace-mm", type=float, default=60.0, help="One-way PCB/cable trace length in mm")
    p_spi.add_argument("--tco-ns", type=float, default=12.0, help="Slave clock-to-MISO valid time t_CO in ns")
    p_spi.add_argument("--tsu-ns", type=float, default=5.0, help="MCU MISO input setup time t_SU in ns")
    p_spi.add_argument("--iso-rt-ns", type=float, default=0.0, help="Optional digital isolator / level-shifter round-trip delay in ns")
    p_spi.add_argument("--json", action="store_true")

    args = ap.parse_args()
    res = solve_uart(args) if args.cmd == "uart" else solve_spi(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        r = res["results"]
        if args.cmd == "uart":
            print(
                f"[serial-calc:uart] {verdict} | {args.pclk_mhz}MHz -> {r['actual_baud']:.0f}/{args.baud:.0f} bps | "
                f"err={r['total_error_pct']}% (req <= 2.0%)"
            )
        else:
            print(
                f"[serial-calc:spi] {verdict} | {args.sclk_mhz}MHz | delay={r['total_delay_ns']}ns vs budget={r['half_cycle_budget_ns']}ns | "
                f"margin={r['setup_margin_ns']}ns (max={r['max_safe_sclk_mhz']}MHz)"
            )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
