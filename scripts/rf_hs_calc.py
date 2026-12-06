#!/usr/bin/env python3
"""
rf_hs_calc.py - RF Antenna, High-Speed Transmission-Line Timing & Friis Link-Budget Calculator (`eda_skill.py rf-calc`).

Three everyday wireless & high-speed PCB engineering calculators:
  1. `antenna`    : Free-space & FR-4 guided wavelength (lambda_0, lambda_g), quarter-wave monopole length,
                    PCB antenna keepout radius & maximum EMI GND stitching via pitch (lambda_g / 20).
  2. `timing`     : Microstrip propagation speed, trace flight time (ps), transmission-line critical length
                    (L_crit = v_p * t_r / 6 -> flags when series damping / controlled impedance is required),
                    and skew-budget-to-mm conversion.
  3. `link-budget`: Friis Free-Space Path Loss (FSPL) line-of-sight range + practical indoor range (n=3.0)
                    with optional `--target-range-m` PASS/FAIL validation.

Usage:
  python scripts/rf_hs_calc.py antenna --freq-mhz 2450
  python scripts/rf_hs_calc.py timing --tr-ns 1.0 --len-mm 65 --max-skew-ps 50
  python scripts/rf_hs_calc.py link-budget --tx-dbm 20 --rx-sens-dbm -98 --freq-mhz 2450 --target-range-m 100
"""
from __future__ import annotations

import argparse
import json
import math
import sys

C_MM_PER_NS = 299.792458


def calc_antenna(freq_mhz: float, er: float = 4.4) -> dict:
    if freq_mhz <= 0 or er < 1.0:
        return {"ok": False, "errors": ["Frequency must be > 0 and Er >= 1.0."]}
    er_eff = (er + 1.0) / 2.0 + (er - 1.0) / 2.0 * 0.45  # typical microstrip FR-4 effective Er
    lambda0_mm = (C_MM_PER_NS * 1000.0) / freq_mhz
    lambdag_mm = lambda0_mm / math.sqrt(er_eff)
    qw_free_mm = lambda0_mm / 4.0
    qw_pcb_mm = lambdag_mm / 4.0
    via_pitch_max_mm = lambdag_mm / 20.0
    keepout_mm = max(8.0, min(25.0, lambda0_mm / 8.0))
    return {
        "ok": True,
        "mode": "antenna",
        "freqMhz": freq_mhz,
        "erSubstrate": er,
        "erEffective": round(er_eff, 2),
        "lambdaFreeMm": round(lambda0_mm, 2),
        "lambdaGuidedMm": round(lambdag_mm, 2),
        "quarterWaveFreeMm": round(qw_free_mm, 2),
        "quarterWavePcbMm": round(qw_pcb_mm, 2),
        "emiViaPitchMaxMm": round(via_pitch_max_mm, 2),
        "recommendedKeepoutMm": round(keepout_mm, 1),
    }


def calc_timing(tr_ns: float, len_mm: float, er: float = 4.4, max_skew_ps: float = 50.0) -> dict:
    if tr_ns <= 0 or len_mm < 0 or er < 1.0:
        return {"ok": False, "errors": ["Rise time must be > 0, trace length >= 0, Er >= 1.0."]}
    er_eff = (er + 1.0) / 2.0 + (er - 1.0) / 2.0 * 0.45
    vp_mm_per_ns = C_MM_PER_NS / math.sqrt(er_eff)
    flight_ps = (len_mm / vp_mm_per_ns) * 1000.0
    l_crit_mm = (vp_mm_per_ns * tr_ns) / 6.0
    knee_freq_mhz = 500.0 / tr_ns
    needs_termination = len_mm > l_crit_mm
    max_skew_mm = (max_skew_ps / 1000.0) * vp_mm_per_ns
    advice = (
        f"Trace ({len_mm:.1f}mm) exceeds critical length ({l_crit_mm:.1f}mm): route as controlled-impedance transmission line and add 22-33 Ohm series source damping."
        if needs_termination
        else f"Trace ({len_mm:.1f}mm) is electrically short (<= {l_crit_mm:.1f}mm); lumped model holds."
    )
    return {
        "ok": True,
        "mode": "timing",
        "riseTimeNs": tr_ns,
        "traceLengthMm": len_mm,
        "kneeFreqMhz": round(knee_freq_mhz, 1),
        "propagationMmPerNs": round(vp_mm_per_ns, 2),
        "flightTimePs": round(flight_ps, 1),
        "criticalLengthMm": round(l_crit_mm, 2),
        "requiresTermination": needs_termination,
        "maxSkewPs": max_skew_ps,
        "maxSkewMm": round(max_skew_mm, 2),
        "advice": advice,
    }


def calc_link_budget(
    tx_dbm: float,
    rx_sens_dbm: float,
    freq_mhz: float,
    tx_gain_dbi: float = 2.0,
    rx_gain_dbi: float = 2.0,
    cable_loss_db: float = 1.0,
    fade_margin_db: float = 15.0,
    target_range_m: float | None = None,
) -> dict:
    if freq_mhz <= 0:
        return {"ok": False, "errors": ["Frequency must be > 0."]}
    max_path_loss_db = tx_dbm + tx_gain_dbi + rx_gain_dbi - cable_loss_db - fade_margin_db - rx_sens_dbm
    # FSPL(dB) = 20*log10(d_km) + 20*log10(f_MHz) + 32.44
    los_km = 10.0 ** ((max_path_loss_db - 20.0 * math.log10(freq_mhz) - 32.44) / 20.0)
    los_m = los_km * 1000.0
    # Practical indoor/obstructed model (1m ref FSPL + 10*n*log10(d_m) with n=3.0)
    fspl_1m = 20.0 * math.log10(0.001) + 20.0 * math.log10(freq_mhz) + 32.44
    indoor_m = 10.0 ** ((max_path_loss_db - fspl_1m) / 30.0)

    errors: list[str] = []
    if target_range_m is not None and indoor_m < target_range_m:
        errors.append(
            f"Estimated indoor range ({indoor_m:.1f} m) is below target {target_range_m:.1f} m "
            f"(LOS={los_m:.0f} m, allowable path loss={max_path_loss_db:.1f} dB)."
        )

    return {
        "ok": len(errors) == 0,
        "mode": "link-budget",
        "freqMhz": freq_mhz,
        "allowablePathLossDb": round(max_path_loss_db, 2),
        "losRangeM": round(los_m, 1),
        "losRangeKm": round(los_km, 3),
        "indoorRangeM": round(indoor_m, 1),
        "targetRangeM": target_range_m,
        "errors": errors,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="RF antenna, high-speed timing & Friis link-budget calculator.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pa = sub.add_parser("antenna", help="Compute wavelength, quarter-wave monopole, keepout & EMI via pitch.")
    pa.add_argument("--freq-mhz", type=float, required=True, help="Operating frequency in MHz (e.g. 2450, 915, 433)")
    pa.add_argument("--er", type=float, default=4.4, help="Substrate Er (default: 4.4 FR-4)")
    pa.add_argument("--json", action="store_true")

    pt = sub.add_parser("timing", help="Compute flight time, critical trace length & skew budget in mm.")
    pt.add_argument("--tr-ns", type=float, required=True, help="Signal 10-90% rise time in ns (e.g. 1.0)")
    pt.add_argument("--len-mm", type=float, required=True, help="Routed trace length in mm")
    pt.add_argument("--er", type=float, default=4.4, help="Substrate Er (default: 4.4)")
    pt.add_argument("--max-skew-ps", type=float, default=50.0, help="Allowed bus/pair skew in ps (default: 50)")
    pt.add_argument("--json", action="store_true")

    pl = sub.add_parser("link-budget", help="Compute Friis LOS & indoor wireless range.")
    pl.add_argument("--tx-dbm", type=float, required=True, help="TX output power in dBm (e.g. 20)")
    pl.add_argument("--rx-sens-dbm", type=float, required=True, help="RX sensitivity in dBm (e.g. -98)")
    pl.add_argument("--freq-mhz", type=float, required=True, help="Carrier frequency in MHz (e.g. 2450)")
    pl.add_argument("--tx-gain-dbi", type=float, default=2.0)
    pl.add_argument("--rx-gain-dbi", type=float, default=2.0)
    pl.add_argument("--cable-loss-db", type=float, default=1.0)
    pl.add_argument("--fade-margin-db", type=float, default=15.0)
    pl.add_argument("--target-range-m", type=float, default=None, help="Fail if estimated indoor range < target (m)")
    pl.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "antenna":
        res = calc_antenna(args.freq_mhz, args.er)
    elif args.cmd == "timing":
        res = calc_timing(args.tr_ns, args.len_mm, args.er, args.max_skew_ps)
    else:
        res = calc_link_budget(
            args.tx_dbm, args.rx_sens_dbm, args.freq_mhz,
            args.tx_gain_dbi, args.rx_gain_dbi, args.cable_loss_db, args.fade_margin_db, args.target_range_m,
        )

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        if args.cmd == "antenna":
            print(
                f"[RF-ANTENNA] {res['freqMhz']} MHz | lambda0={res['lambdaFreeMm']}mm | lambda_g={res['lambdaGuidedMm']}mm "
                f"| QW_PCB={res['quarterWavePcbMm']}mm | EMI via pitch<={res['emiViaPitchMaxMm']}mm | Keepout>={res['recommendedKeepoutMm']}mm"
            )
        elif args.cmd == "timing":
            print(
                f"[HS-TIMING] tr={res['riseTimeNs']}ns (f_knee={res['kneeFreqMhz']}MHz) | L={res['traceLengthMm']}mm "
                f"| Flight={res['flightTimePs']}ps | L_crit={res['criticalLengthMm']}mm | MaxSkew={res['maxSkewMm']}mm"
            )
            print(f"  -> {res['advice']}")
        else:
            st = "PASS" if res["ok"] else "FAIL"
            print(
                f"[RF-LINK] {st} | {res['freqMhz']} MHz | PathLoss={res['allowablePathLossDb']}dB "
                f"| LOS={res['losRangeM']}m ({res['losRangeKm']}km) | Indoor(n=3)={res['indoorRangeM']}m"
            )
            for e in res.get("errors") or []:
                print(f"  [ERROR] {e}")
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
