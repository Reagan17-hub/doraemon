#!/usr/bin/env python3
"""
adc_vref_noise_calc.py - ADC Effective Bits (ENOB), VREF Noise Floor & Anti-Aliasing Nyquist Auditor (`eda_skill.py adc-noise`).

Prevents noisy power rails from destroying 12-bit / 16-bit / 24-bit ADC accuracy:
  1. Computes ADC LSB size (uV) and ideal quantization RMS noise (LSB / sqrt(12)).
  2. Combines quantization, VREF ripple/noise, and front-end RMS noise to compute SNR (dB) and real ENOB.
  3. Verifies ENOB >= --min-enob and checks optional RC anti-aliasing filter cutoff f_c vs Nyquist (f_s / 2).

Usage:
  python scripts/adc_vref_noise_calc.py --bits 12 --vref 3.3 --vref-noise-uv 150 --vin-noise-uv 100 --min-enob 10.5 --fs-khz 100 --fc-khz 10
"""
from __future__ import annotations

import argparse
import json
import math


def audit_adc_noise(args: argparse.Namespace) -> dict:
    lsb_v = args.vref / (2.0 ** args.bits)
    lsb_uv = lsb_v * 1e6
    v_quant_uv = lsb_uv / math.sqrt(12.0)

    v_tot_noise_uv = math.sqrt(v_quant_uv ** 2 + args.vref_noise_uv ** 2 + args.vin_noise_uv ** 2)
    # Full-scale sine RMS = (V_ref / 2) / sqrt(2) = V_ref / (2 * sqrt(2))
    v_fs_rms_uv = (args.vref * 1e6) / (2.0 * math.sqrt(2.0))
    snr_db = 20.0 * math.log10(max(1e-6, v_fs_rms_uv / max(1e-6, v_tot_noise_uv)))
    enob = max(0.0, (snr_db - 1.76) / 6.02)

    issues: list[str] = []
    warnings: list[str] = []

    if enob < args.min_enob:
        issues.append(
            f"Effective ADC resolution ENOB ({enob:.2f} bits) < target ({args.min_enob:.1f} bits) due to {v_tot_noise_uv:.0f}uVrms noise: "
            f"use dedicated low-noise VREF (e.g. REF3033/TL431 + LC filter) instead of noisy Buck/VDD rail"
        )
    elif enob < args.min_enob + 0.5:
        warnings.append(f"Tight ENOB margin ({enob:.2f} vs {args.min_enob:.1f} bits): average >= 4 samples in firmware")

    if args.fs_khz > 0 and args.fc_khz > 0:
        nyquist_khz = args.fs_khz / 2.0
        if args.fc_khz >= nyquist_khz:
            issues.append(
                f"Anti-aliasing filter cutoff f_c ({args.fc_khz:.1f}kHz) >= Nyquist ({nyquist_khz:.1f}kHz): "
                f"high-frequency noise folds directly into baseband -- set f_c <= {args.fs_khz / 5.0:.1f}kHz"
            )
        elif args.fc_khz > args.fs_khz / 4.0:
            warnings.append(f"Shallow anti-aliasing filter (f_c={args.fc_khz:.1f}kHz > f_s/4): weak attenuation at Nyquist")

    return {
        "passed": len(issues) == 0,
        "results": {
            "bits": args.bits,
            "lsb_uv": round(lsb_uv, 2),
            "v_tot_noise_uv": round(v_tot_noise_uv, 1),
            "snr_db": round(snr_db, 1),
            "enob": round(enob, 2),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="ADC ENOB, VREF noise floor & Nyquist anti-aliasing filter auditor")
    ap.add_argument("--bits", type=int, default=12, help="ADC nominal resolution in bits (default: 12)")
    ap.add_argument("--vref", type=float, default=3.3, help="ADC full-scale reference voltage in V (default: 3.3)")
    ap.add_argument("--vref-noise-uv", type=float, default=150.0, help="Reference rail RMS noise/ripple in uVrms (default: 150)")
    ap.add_argument("--vin-noise-uv", type=float, default=100.0, help="Analog front-end input RMS noise in uVrms (default: 100)")
    ap.add_argument("--min-enob", type=float, default=10.5, help="Minimum required effective bits ENOB (default: 10.5)")
    ap.add_argument("--fs-khz", type=float, default=0.0, help="Optional ADC sample rate f_s in kHz for Nyquist check")
    ap.add_argument("--fc-khz", type=float, default=0.0, help="Optional RC anti-aliasing filter -3dB cutoff f_c in kHz")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_adc_noise(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[adc-noise] {verdict} ({r['bits']}-bit) | LSB={r['lsb_uv']}uV | Noise={r['v_tot_noise_uv']}uVrms | "
            f"SNR={r['snr_db']}dB -> ENOB={r['enob']} bits"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
