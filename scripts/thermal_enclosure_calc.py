#!/usr/bin/env python3
"""
thermal_enclosure_calc.py - System Enclosure Temperature Rise & Heatsink Sizing Solver (`eda_skill.py thermal`).

Two practical thermal-engineering calculators:
  1. `enclosure`: Estimates steady-state internal air temperature inside a plastic or aluminum
                  electronics enclosure (sealed or vented) from total board heat dissipation (W)
                  and outer dimensions (W x D x H mm). Flags LiPo charging (>45C) & reliability limits.
  2. `heatsink` : Computes maximum allowable heatsink-to-ambient thermal resistance R_th_sa_max
                  from power dissipation, T_amb, T_j_max, R_th_jc & R_th_cs, recommending standard
                  heatsink classes or flagging impossible thermal budgets.

Usage:
  python scripts/thermal_enclosure_calc.py enclosure --power-w 1.5 --w-mm 76 --d-mm 56 --h-mm 18 --material plastic
  python scripts/thermal_enclosure_calc.py heatsink --power-w 4.0 --t-amb 40 --tj-max 125 --r-jc 3.0 --r-cs 0.5
"""
from __future__ import annotations

import argparse
import json
import sys


def calc_enclosure(
    power_w: float,
    w_mm: float,
    d_mm: float,
    h_mm: float,
    t_amb_c: float = 25.0,
    material: str = "plastic",
    vented: bool = False,
    max_inside_c: float = 55.0,
) -> dict:
    if power_w < 0 or min(w_mm, d_mm, h_mm) <= 0:
        return {"ok": False, "errors": ["Power must be >= 0 and enclosure dimensions > 0."]}

    # Effective external heat-dissipating area (m^2): top + 4 walls + 35% of desk-resting bottom
    w_m, d_m, h_m = w_mm / 1000.0, d_mm / 1000.0, h_mm / 1000.0
    area_total_m2 = 2.0 * (w_m * d_m + w_m * h_m + d_m * h_m)
    area_eff_m2 = (w_m * d_m) * 1.35 + 2.0 * h_m * (w_m + d_m)

    # Combined natural convection + radiation h_eff (W / m^2*K)
    mat = material.lower()
    if mat == "aluminum":
        h_eff = 17.5 if vented else 13.0
        r_wall_extra = 0.2
    else:
        h_eff = 12.0 if vented else 8.2
        r_wall_extra = 1.6  # low thermal conductivity of ABS/PLA wall

    r_th_enc = (1.0 / (h_eff * area_eff_m2)) + r_wall_extra
    delta_t_c = power_w * r_th_enc
    t_inside_c = t_amb_c + delta_t_c

    errors: list[str] = []
    warnings: list[str] = []
    if t_inside_c > max_inside_c:
        errors.append(
            f"Predicted internal air temperature {t_inside_c:.1f} C exceeds max target {max_inside_c:.1f} C "
            f"(dT=+{delta_t_c:.1f} C). Add ventilation slots, switch to aluminum housing, or cut LDO loss via Buck."
        )
    elif t_inside_c > 45.0:
        warnings.append(
            f"Internal air temperature {t_inside_c:.1f} C exceeds 45 C JEITA LiPo safe-charge ceiling — add vent slots or thermal isolation if battery-powered."
        )

    return {
        "ok": len(errors) == 0,
        "mode": "enclosure",
        "powerW": power_w,
        "dimensionsMm": {"w": w_mm, "d": d_mm, "h": h_mm},
        "material": mat,
        "vented": vented,
        "surfaceAreaTotalCm2": round(area_total_m2 * 1e4, 1),
        "surfaceAreaEffCm2": round(area_eff_m2 * 1e4, 1),
        "rThEnclosureCPerW": round(r_th_enc, 2),
        "tAmbC": t_amb_c,
        "deltaTC": round(delta_t_c, 1),
        "tInsideC": round(t_inside_c, 1),
        "maxInsideC": max_inside_c,
        "errors": errors,
        "warnings": warnings,
    }


def calc_heatsink(
    power_w: float,
    t_amb_c: float = 40.0,
    tj_max_c: float = 125.0,
    r_jc: float = 3.0,
    r_cs: float = 0.5,
    margin_c: float = 15.0,
) -> dict:
    if power_w <= 0:
        return {"ok": False, "errors": ["Power dissipation must be > 0 W."]}
    tj_target = tj_max_c - margin_c
    r_ja_max = (tj_target - t_amb_c) / power_w
    r_sa_max = r_ja_max - r_jc - r_cs

    errors: list[str] = []
    warnings: list[str] = []
    if r_sa_max <= 0:
        errors.append(
            f"Impossible thermal budget: required R_th_sa = {r_sa_max:.2f} C/W <= 0 "
            f"(P={power_w}W, R_jc+R_cs={r_jc+r_cs:.2f} C/W -> dT_pkg={(r_jc+r_cs)*power_w:.1f}C). "
            "Reduce power loss (use synchronous Buck/MOSFET) or switch to a lower-R_jc package."
        )
        rec = "None — redesign power stage or add active liquid/forced-air cooling."
    elif r_sa_max >= 35.0:
        rec = "PCB copper pour + 2x2 thermal via array (no discrete heatsink required)."
    elif r_sa_max >= 15.0:
        rec = f"Small stamped clip-on / SMD stick-on aluminum heatsink (R_sa <= {r_sa_max:.1f} C/W, ~15x15x10 mm)."
    elif r_sa_max >= 5.0:
        rec = f"Medium extruded finned aluminum heatsink (R_sa <= {r_sa_max:.1f} C/W, ~35x35x20 mm) with thermal paste."
    else:
        rec = f"Large extruded heatsink (R_sa <= {r_sa_max:.1f} C/W) + forced-air fan or chassis thermal bonding."
        warnings.append("Very tight heatsink requirement (< 5 C/W) — verify airflow orientation and TIM thickness.")

    return {
        "ok": len(errors) == 0,
        "mode": "heatsink",
        "powerW": power_w,
        "tAmbC": t_amb_c,
        "tjTargetC": tj_target,
        "rJaMaxCPerW": round(r_ja_max, 2),
        "rSaMaxCPerW": round(r_sa_max, 2),
        "recommendation": rec,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Enclosure steady-state thermal rise & heatsink R_th_sa solver.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pe = sub.add_parser("enclosure", help="Calculate internal air temperature rise inside an enclosure.")
    pe.add_argument("--power-w", type=float, required=True, help="Total steady-state heat dissipated inside enclosure (W)")
    pe.add_argument("--w-mm", type=float, required=True, help="Outer width (mm)")
    pe.add_argument("--d-mm", type=float, required=True, help="Outer depth (mm)")
    pe.add_argument("--h-mm", type=float, required=True, help="Outer height (mm)")
    pe.add_argument("--t-amb", type=float, default=25.0, help="Outside ambient temperature C (default: 25)")
    pe.add_argument("--material", choices=["plastic", "aluminum"], default="plastic")
    pe.add_argument("--vented", action="store_true", help="Enclosure includes natural convection vent slots")
    pe.add_argument("--max-inside-c", type=float, default=55.0, help="Maximum allowable internal air temperature C")
    pe.add_argument("--json", action="store_true")

    ph = sub.add_parser("heatsink", help="Calculate maximum allowable heatsink R_th_sa.")
    ph.add_argument("--power-w", type=float, required=True, help="Device power dissipation (W)")
    ph.add_argument("--t-amb", type=float, default=40.0, help="Local ambient temperature inside enclosure C (default: 40)")
    ph.add_argument("--tj-max", type=float, default=125.0, help="Max rated junction temperature C (default: 125)")
    ph.add_argument("--r-jc", type=float, default=3.0, help="Junction-to-case R_th_jc C/W (default: 3.0)")
    ph.add_argument("--r-cs", type=float, default=0.5, help="Case-to-sink TIM R_th_cs C/W (default: 0.5)")
    ph.add_argument("--margin-c", type=float, default=15.0, help="Safety margin below Tj_max C (default: 15)")
    ph.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "enclosure":
        res = calc_enclosure(args.power_w, args.w_mm, args.d_mm, args.h_mm, args.t_amb, args.material, args.vented, args.max_inside_c)
    else:
        res = calc_heatsink(args.power_w, args.t_amb, args.tj_max, args.r_jc, args.r_cs, args.margin_c)

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        st = "PASS" if res["ok"] else "FAIL"
        if args.cmd == "enclosure":
            print(
                f"[THERMAL-ENC] {st} | {res['powerW']}W in {res['material']} ({'vented' if res['vented'] else 'sealed'}) | "
                f"R_enc={res['rThEnclosureCPerW']} C/W | dT=+{res['deltaTC']}C -> T_inside={res['tInsideC']}C (limit {res['maxInsideC']}C)"
            )
        else:
            print(
                f"[THERMAL-HS] {st} | {res['powerW']}W @ {res['tAmbC']}C -> R_sa_max={res['rSaMaxCPerW']} C/W | {res['recommendation']}"
            )
        for w in res.get("warnings") or []:
            print(f"  [WARN]  {w}")
        for e in res.get("errors") or []:
            print(f"  [ERROR] {e}")
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
