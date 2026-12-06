#!/usr/bin/env python3
"""
usb_pd_sink_calc.py - USB-C PD 3.0 Sink PDO, E-Marker 5A Guard, VBUS Cap Derating & Inrush Auditor (`eda_skill.py usb-pd`).

Catches common USB-C Power Delivery (CH224K / FUSB302 / TPS25750) hardware design bugs:
  1. Requesting > 3.0A without accounting for 5A E-Marker cable requirement (source caps at 3A on standard cables).
  2. Undersized VBUS MLCC voltage rating (e.g. 16V/25V cap on 20V PD rail -> DC-bias collapse or dielectric breakdown).
  3. Direct VBUS bulk capacitance > 10 uF without a soft-start load switch (violates USB-IF vSafe5V inrush limit).
  4. Undersized TVS standoff voltage V_rwm < 1.05 * V_pd (TVS conducts continuously during PD negotiation!).

Usage:
  python scripts/usb_pd_sink_calc.py --vpd 20 --ipd-a 3.0 --vcap-v 35 --vbus-cap-uf 10 --tvs-vrwm 22
"""
from __future__ import annotations

import argparse
import json


STANDARD_PD_VOLTS = (5.0, 9.0, 12.0, 15.0, 20.0)


def audit_usb_pd(args: argparse.Namespace) -> dict:
    power_w = args.vpd * args.ipd_a
    min_cap_v_hard = args.vpd * 1.25
    min_cap_v_rec = args.vpd * 1.50
    min_tvs_vrwm = args.vpd * 1.05

    issues: list[str] = []
    warnings: list[str] = []

    if args.vpd > 20.0:
        issues.append(f"Requested PD voltage ({args.vpd}V) exceeds USB PD 3.0 SPR 20V ceiling (requires EPR 28V-48V)")
    if args.ipd_a > 5.0:
        issues.append(f"Requested PD current ({args.ipd_a}A) exceeds USB-C connector 5.0A maximum rating")
    elif args.ipd_a > 3.0 and not args.emarker_cable:
        issues.append(
            f"Requested current ({args.ipd_a}A > 3.0A) requires a 5A E-Marker cable (standard USB-C cables cap at 3.0A; pass --emarker-cable if guaranteed)"
        )
    elif args.ipd_a > 3.0:
        warnings.append(f"5A PD profile ({power_w:.1f}W) depends on E-Marker cable; ensure graceful fallback to 3A")

    if args.vpd not in STANDARD_PD_VOLTS:
        warnings.append(f"Non-standard fixed PDO voltage ({args.vpd}V); requires PPS support or nearest fixed PDO {STANDARD_PD_VOLTS}")

    if args.vcap_v < min_cap_v_hard - 1e-6:
        issues.append(
            f"VBUS capacitor voltage rating ({args.vcap_v}V) < 1.25x V_pd ({min_cap_v_hard:.1f}V): breakdown risk -- use >= {min_cap_v_rec:.0f}V rated MLCC"
        )
    elif args.vcap_v < min_cap_v_rec - 1e-6:
        warnings.append(f"Tight VBUS MLCC derating ({args.vcap_v}V on {args.vpd}V rail; >= {min_cap_v_rec:.0f}V recommended)")

    if args.vbus_cap_uf > 10.0 and not args.soft_start:
        issues.append(
            f"Direct VBUS bulk capacitance ({args.vbus_cap_uf} uF > 10 uF USB-IF ceiling) without soft-start switch: "
            f"hot-plug inrush trips source OCP -- keep VBUS cap <= 10 uF or add load switch (--soft-start)"
        )

    if args.tvs_vrwm < min_tvs_vrwm - 1e-6:
        issues.append(
            f"VBUS TVS standoff V_rwm ({args.tvs_vrwm}V) < 1.05x V_pd ({min_tvs_vrwm:.1f}V): TVS will clamp & overheat at {args.vpd}V PD!"
        )

    return {
        "passed": len(issues) == 0,
        "results": {
            "vpd_v": args.vpd,
            "ipd_a": args.ipd_a,
            "power_w": round(power_w, 1),
            "requires_emarker": args.ipd_a > 3.0,
            "recommended_cap_v": round(min_cap_v_rec, 1),
            "min_tvs_vrwm_v": round(min_tvs_vrwm, 1),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="USB-C PD 3.0 sink PDO, E-Marker 5A guard, VBUS cap & TVS auditor")
    ap.add_argument("--vpd", type=float, default=20.0, help="Requested PD voltage in V (5/9/12/15/20, default: 20)")
    ap.add_argument("--ipd-a", type=float, default=3.0, help="Requested PD current in A (default: 3.0)")
    ap.add_argument("--vcap-v", type=float, default=35.0, help="VBUS capacitor rated voltage in V (default: 35)")
    ap.add_argument("--vbus-cap-uf", type=float, default=10.0, help="Direct VBUS input capacitance in uF (default: 10)")
    ap.add_argument("--tvs-vrwm", type=float, default=22.0, help="VBUS TVS reverse standoff voltage V_rwm in V (default: 22)")
    ap.add_argument("--soft-start", action="store_true", help="Board includes an active soft-start / ideal-diode load switch")
    ap.add_argument("--emarker-cable", action="store_true", help="System guarantees a 5A E-Marker USB-C cable")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_usb_pd(args)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[usb-pd] {verdict} | {r['vpd_v']}V @ {r['ipd_a']}A ({r['power_w']}W) | "
            f"E-Marker={'REQ' if r['requires_emarker'] else 'NO'} | Rec Cap>={r['recommended_cap_v']}V | TVS>={r['min_tvs_vrwm_v']}V"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
