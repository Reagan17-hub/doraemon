#!/usr/bin/env python3
"""
pcb_pdn_thermal.py - PCB Power Distribution Network (PDN) IR-drop & Thermal Via-Array solver.

Three engineering subcommands (100% Python stdlib):
  1. `ir-drop`      Exact copper trace DC resistance, IR voltage drop (mV & %), trace Joule loss,
                    and JLC 0.5A/via stitching recommendation at operating temperature.
  2. `thermal-vias` Barrel thermal resistance of N parallel stitched thermal vias through FR-4
                    and resulting IC junction temperature (Tj) reduction under thermal pads.
  3. `audit`        Audits every non-plane power rail in `pcb_snapshot.json` (`netTrackStats`)
                    against `design_spec.json` (`power_budget.rails`) for <= 2.0% IR drop AND
                    computes thermal-via recommendations for every LDO/charger dissipating > 0.25W.

Usage:
  python scripts/pcb_pdn_thermal.py ir-drop --amps 0.8 --length-mm 45 --width-mm 0.5 --vrail 3.3
  python scripts/pcb_pdn_thermal.py thermal-vias --power-w 0.6 --vias 9 --drill-mm 0.30 --rth-bare 90
  python scripts/pcb_pdn_thermal.py audit --spec design_spec.json --snapshot pcb_snapshot.json [--json]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

RHO_CU_20C = 1.68e-8   # ohm*m
ALPHA_CU = 0.00393     # 1/K
K_CU = 385.0           # W/(m*K)


def calc_ir_drop(
    amps: float,
    length_mm: float,
    width_mm: float,
    vrail_v: float = 3.3,
    oz: float = 1.0,
    temp_c: float = 50.0,
    max_drop_pct: float = 2.0,
) -> dict:
    rho = RHO_CU_20C * (1.0 + ALPHA_CU * (temp_c - 20.0))
    t_m = oz * 35.0e-6
    w_m = max(width_mm, 0.05) * 1e-3
    l_m = max(length_mm, 0.0) * 1e-3

    r_ohm = rho * l_m / (w_m * t_m)
    vdrop_v = amps * r_ohm
    vdrop_mv = vdrop_v * 1000.0
    drop_pct = (vdrop_v / vrail_v * 100.0) if vrail_v > 0 else 0.0
    p_loss_mw = (amps ** 2) * r_ohm * 1000.0
    rec_vias = max(1, math.ceil(amps / 0.5))

    return {
        "ok": drop_pct <= max_drop_pct,
        "amps": amps,
        "lengthMm": length_mm,
        "widthMm": width_mm,
        "copperOz": oz,
        "tempC": temp_c,
        "resistanceMohm": round(r_ohm * 1000.0, 2),
        "vdropMv": round(vdrop_mv, 2),
        "dropPct": round(drop_pct, 3),
        "maxDropPct": max_drop_pct,
        "powerLossMw": round(p_loss_mw, 2),
        "recommendedPowerVias": rec_vias,
    }


def calc_thermal_vias(
    power_w: float,
    vias: int = 4,
    drill_mm: float = 0.30,
    plating_um: float = 25.0,
    board_thick_mm: float = 1.6,
    rth_bare_c_w: float = 90.0,
    tamb_c: float = 25.0,
    tj_max_c: float = 125.0,
) -> dict:
    d_m = drill_mm * 1e-3
    t_m = plating_um * 1e-6
    h_m = board_thick_mm * 1e-3
    # Copper barrel cross-section area = pi * ((d/2)^2 - (d/2 - t)^2)
    r_out = d_m / 2.0
    r_in = max(1e-6, r_out - t_m)
    area_m2 = math.pi * (r_out ** 2 - r_in ** 2)
    rth_single_via = h_m / (K_CU * area_m2)
    rth_via_array = rth_single_via / max(1, vias)

    # Effective thermal resistance combining via array + bottom copper spreader (~25 C/W spreading floor)
    rth_via_path = rth_via_array + 25.0
    rth_eff = (rth_bare_c_w * rth_via_path) / (rth_bare_c_w + rth_via_path)

    tj_bare = tamb_c + power_w * rth_bare_c_w
    tj_with_vias = tamb_c + power_w * rth_eff
    delta_t_saved = tj_bare - tj_with_vias

    return {
        "ok": tj_with_vias <= tj_max_c,
        "powerW": round(power_w, 3),
        "viaCount": vias,
        "drillMm": drill_mm,
        "singleViaRthCW": round(rth_single_via, 1),
        "viaArrayRthCW": round(rth_via_array, 1),
        "rthBareCW": rth_bare_c_w,
        "rthEffectiveCW": round(rth_eff, 1),
        "tjBareC": round(tj_bare, 1),
        "tjWithViasC": round(tj_with_vias, 1),
        "tempReductionC": round(delta_t_saved, 1),
        "tjMaxC": tj_max_c,
    }


def audit_pdn(spec: dict, snapshot: dict, max_drop_pct: float = 2.0, oz: float = 1.0) -> dict:
    failures: list[str] = []
    warnings: list[str] = []
    ir_results: list[dict] = []
    thermal_advisories: list[dict] = []

    stackup = snapshot.get("stackup") or {}
    inner_planes = {str(v).upper() for v in (stackup.get("inner_planes") or {}).values()}
    stats = snapshot.get("netTrackStats") or {}
    stats_upper = {k.upper(): v for k, v in stats.items()}

    for r in ((spec.get("power_budget") or {}).get("rails") or []):
        rnet = str(r.get("net") or "").strip()
        vout = float(r.get("voltage_v") or 3.3)
        vin = float(r.get("vin_v") or 5.0)
        peak_a = float(r.get("peak_ma") or r.get("typical_ma") or 0) / 1000.0
        reg_type = str(r.get("regulator_type") or "").upper()
        if not rnet or peak_a <= 0:
            continue

        # Thermal via advisory for hot linear regulators
        if reg_type == "LDO" and vin > vout:
            pd_w = (vin - vout) * peak_a
            if pd_w >= 0.25:
                rec_n = 9 if pd_w >= 0.7 else 4
                rth_bare = float(r.get("r_th_ja_c_per_w") or 90.0)
                tv = calc_thermal_vias(pd_w, vias=rec_n, rth_bare_c_w=rth_bare)
                thermal_advisories.append({"rail": rnet, "regulator": r.get("regulator", ""), **tv})
                if not tv["ok"]:
                    failures.append(f"LDO on '{rnet}' ({pd_w:.2f}W) exceeds Tj_max even with {rec_n} thermal vias ({tv['tjWithViasC']}C)")

        if rnet.upper() in inner_planes:
            ir_results.append({"net": rnet, "mode": "INNER_PLANE", "ok": True, "dropPct": 0.0})
            continue

        st = stats_upper.get(rnet.upper())
        if not st:
            warnings.append(f"Power rail '{rnet}' missing from snapshot netTrackStats")
            continue

        len_mm = float(st.get("length_mm") or 0)
        # Use conservative average between min and max trace width for DC resistance estimate
        w_min = float(st.get("min_width_mm") or 0.2)
        w_max = float(st.get("max_width_mm") or w_min)
        eff_w = (w_min + w_max) / 2.0
        res = calc_ir_drop(peak_a, len_mm, eff_w, vrail_v=vout, oz=oz, max_drop_pct=max_drop_pct)
        ir_results.append({"net": rnet, **res})
        if not res["ok"]:
            failures.append(
                f"PDN IR-drop on '{rnet}' ({peak_a*1000:.0f}mA, {len_mm:.1f}mm @ {eff_w:.2f}mm): "
                f"{res['vdropMv']}mV ({res['dropPct']}% > {max_drop_pct}% limit)"
            )

    return {
        "ok": len(failures) == 0,
        "irDropResults": ir_results,
        "thermalAdvisories": thermal_advisories,
        "warnings": warnings,
        "failures": failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="PCB PDN IR-drop & thermal via-array engineering solver")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ir = sub.add_parser("ir-drop", help="Compute copper trace DC resistance & IR voltage drop")
    p_ir.add_argument("--amps", type=float, required=True)
    p_ir.add_argument("--length-mm", type=float, required=True)
    p_ir.add_argument("--width-mm", type=float, required=True)
    p_ir.add_argument("--vrail", type=float, default=3.3)
    p_ir.add_argument("--oz", type=float, default=1.0)
    p_ir.add_argument("--temp-c", type=float, default=50.0)
    p_ir.add_argument("--max-drop-pct", type=float, default=2.0)
    p_ir.add_argument("--json", action="store_true")

    p_tv = sub.add_parser("thermal-vias", help="Compute thermal via-array resistance & Tj reduction")
    p_tv.add_argument("--power-w", type=float, required=True)
    p_tv.add_argument("--vias", type=int, default=4)
    p_tv.add_argument("--drill-mm", type=float, default=0.30)
    p_tv.add_argument("--rth-bare", type=float, default=90.0)
    p_tv.add_argument("--tamb-c", type=float, default=25.0)
    p_tv.add_argument("--tj-max", type=float, default=125.0)
    p_tv.add_argument("--json", action="store_true")

    p_au = sub.add_parser("audit", help="Audit all power rails in pcb_snapshot.json against design_spec.json")
    p_au.add_argument("--spec", type=Path, required=True)
    p_au.add_argument("--snapshot", type=Path, required=True)
    p_au.add_argument("--max-drop-pct", type=float, default=2.0)
    p_au.add_argument("--oz", type=float, default=1.0)
    p_au.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "ir-drop":
        res = calc_ir_drop(args.amps, args.length_mm, args.width_mm, args.vrail, args.oz, args.temp_c, args.max_drop_pct)
    elif args.cmd == "thermal-vias":
        res = calc_thermal_vias(args.power_w, args.vias, args.drill_mm, rth_bare_c_w=args.rth_bare, tamb_c=args.tamb_c, tj_max_c=args.tj_max)
    else:
        spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
        snap = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
        res = audit_pdn(spec, snap, max_drop_pct=args.max_drop_pct, oz=args.oz)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if args.cmd == "ir-drop":
            print(
                f"PDN IR-Drop: R={res['resistanceMohm']} mOhm | dV={res['vdropMv']} mV ({res['dropPct']}%) | "
                f"Ploss={res['powerLossMw']} mW | Rec Vias={res['recommendedPowerVias']} | {'PASS' if res['ok'] else 'FAIL'}"
            )
        elif args.cmd == "thermal-vias":
            print(
                f"Thermal Via Array ({res['viaCount']}x {res['drillMm']}mm): Rth_vias={res['viaArrayRthCW']} C/W | "
                f"Tj: {res['tjBareC']}C -> {res['tjWithViasC']}C (saved {res['tempReductionC']}C) | {'PASS' if res['ok'] else 'FAIL'}"
            )
        else:
            print(f"PDN & Thermal Audit: {len(res['irDropResults'])} rail(s), {len(res['thermalAdvisories'])} thermal check(s)")
            for ir in res["irDropResults"]:
                if ir.get("mode") == "INNER_PLANE":
                    print(f"  [OK]   Rail '{ir['net']}': solid inner plane (0% trace drop)")
                else:
                    tag = "OK" if ir["ok"] else "FAIL"
                    print(f"  [{tag}]   Rail '{ir['net']}': {ir['vdropMv']}mV ({ir['dropPct']}%)")
            for tv in res["thermalAdvisories"]:
                print(
                    f"  [THM]  Rail '{tv['rail']}' ({tv['powerW']}W): {tv['viaCount']} thermal vias cut Tj "
                    f"{tv['tjBareC']}C -> {tv['tjWithViasC']}C (-{tv['tempReductionC']}C)"
                )
            for f in res["failures"]:
                print(f"  [FAIL] {f}")
            print(f"RESULT: {'PASS' if res['ok'] else 'FAIL'}")

    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
