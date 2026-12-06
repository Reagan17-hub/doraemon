#!/usr/bin/env python3
"""
reset_supervisor_calc.py - MCU Power-On Reset (POR) RC Delay & Voltage Supervisor Threshold Auditor (`eda_skill.py rst-calc`).

Prevents flaky cold-boot & brown-out lockups on ESP32 (EN), STM32 (NRST), and RP2040 (RUN):
  1. Computes RC reset release time t_rst = -R * C * ln(1 - V_ih / V_dd) and checks >= t_rst_min_ms & >= 2x rail ramp time.
  2. Audits optional external reset supervisor threshold V_th:
       - V_th >= V_dd_min_mcu + 0.05V (resets MCU before brown-out corruption)
       - V_th <= V_dd * 0.93 (avoids nuisance resets under LDO/Buck tolerance + load droop)
  3. Flags fast-discharge diode recommendation when RC > 5 ms for rapid power-cycle recovery.

Usage:
  python scripts/reset_supervisor_calc.py --vdd 3.3 --r-kohm 10 --c-uf 1.0 --t-rst-min-ms 5 --t-ramp-ms 2 --vth 2.93 --vdd-min-mcu 2.7
"""
from __future__ import annotations

import argparse
import json
import math


def audit_reset(args: argparse.Namespace) -> dict:
    r_ohm = max(100.0, args.r_kohm * 1000.0)
    c_f = max(1e-12, args.c_uf * 1e-6)
    ratio = min(0.95, max(0.10, args.vih_ratio))
    t_rst_ms = -r_ohm * c_f * math.log(1.0 - ratio) * 1000.0

    issues: list[str] = []
    warnings: list[str] = []

    if t_rst_ms < args.t_rst_min_ms:
        issues.append(
            f"RC reset hold time ({t_rst_ms:.2f} ms) < MCU minimum ({args.t_rst_min_ms:.2f} ms): "
            f"cold-boot lockup risk -- increase C_rst or R_rst"
        )
    if t_rst_ms < args.t_ramp_ms * 2.0:
        issues.append(
            f"RC reset hold time ({t_rst_ms:.2f} ms) < 2x power-rail ramp time ({args.t_ramp_ms * 2.0:.2f} ms): "
            f"MCU releases reset before V_dd stabilizes"
        )

    if args.vth > 0:
        if args.vth < args.vdd_min_mcu + 0.05 - 1e-6:
            issues.append(
                f"Supervisor threshold V_th ({args.vth:.2f}V) too close to / below MCU min V_dd ({args.vdd_min_mcu:.2f}V): "
                f"pick V_th >= {args.vdd_min_mcu + 0.10:.2f}V"
            )
        if args.vth > args.vdd * 0.93 + 1e-6:
            issues.append(
                f"Supervisor threshold V_th ({args.vth:.2f}V) > 93% of V_dd ({args.vdd * 0.93:.2f}V): "
                f"false-reset risk under normal regulator tolerance & load transients"
            )

    if t_rst_ms > 5.0:
        warnings.append(f"Large RC reset constant ({t_rst_ms:.1f} ms): add anti-parallel Schottky discharge diode across R_rst for fast brown-out power cycling")

    return {
        "passed": len(issues) == 0,
        "results": {
            "vdd_v": args.vdd,
            "t_rst_ms": round(t_rst_ms, 2),
            "t_rst_min_ms": args.t_rst_min_ms,
            "t_ramp_ms": args.t_ramp_ms,
            "vth_v": args.vth if args.vth > 0 else None,
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="MCU power-on reset RC delay & voltage supervisor threshold auditor")
    ap.add_argument("--vdd", type=float, default=3.3, help="Nominal MCU rail voltage in V (default: 3.3)")
    ap.add_argument("--r-kohm", type=float, default=10.0, help="Reset pull-up resistor in kOhm (default: 10)")
    ap.add_argument("--c-uf", type=float, default=1.0, help="Reset capacitor to GND in uF (default: 1.0)")
    ap.add_argument("--vih-ratio", type=float, default=0.70, help="Reset pin V_ih / V_dd ratio (default: 0.70)")
    ap.add_argument("--t-rst-min-ms", type=float, default=5.0, help="MCU minimum reset hold time in ms (default: 5.0)")
    ap.add_argument("--t-ramp-ms", type=float, default=2.0, help="Power-rail 10-90%% rise time in ms (default: 2.0)")
    ap.add_argument("--vth", type=float, default=0.0, help="Optional external supervisor threshold voltage in V (e.g. 2.93)")
    ap.add_argument("--vdd-min-mcu", type=float, default=2.7, help="MCU minimum operating voltage in V (default: 2.7)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_reset(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        vth_s = f" | V_th={r['vth_v']}V" if r["vth_v"] is not None else ""
        print(
            f"[rst-calc] {verdict} | t_rst={r['t_rst_ms']}ms (min {r['t_rst_min_ms']}ms, ramp {r['t_ramp_ms']}ms){vth_s}"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
