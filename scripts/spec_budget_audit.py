#!/usr/bin/env python3
"""
spec_budget_audit.py - Automated electrical, thermal, crystal, logic-level, and
cost/mechanical key-metric verifier for design_spec.json (supports ECO before/after delta).

Checks:
  1. Power tree & protection headroom: total input peak current vs fuse hold_ma; per-rail peak vs regulator max_current_ma.
  2. LDO thermal dissipation & junction temperature: P_d = (Vin - Vout) * I_peak, T_j = T_amb + P_d * R_thJA <= T_j_max.
  3. Logic-level compatibility: any bus pulled up above MCU VDD + 0.3V must declare mcu_pins_5v_tolerant=true (or level shifter).
  4. Crystal load capacitance: C_L_eff = (C1*C2)/(C1+C2) + C_stray within tolerance of rated_cl_pf.
  5. Mechanical area/density & BOM cost vs target_single_board_bom_usd.
  6. Optional ECO delta (--before old_spec.json --spec new_spec.json) emitting key-metric regression table.

Usage:
  python spec_budget_audit.py --spec design_spec.json [--bom-cost 13.0] [--json]
  python spec_budget_audit.py --before spec_v1.json --spec spec_v2.json --markdown
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def audit_spec(spec: dict, bom_cost_override: float | None = None, part_count: int | None = None) -> dict:
    failures: list[str] = []
    warnings: list[str] = []

    # 1. Power tree & LDO thermal
    pb = spec.get("power_budget") or {}
    prot = pb.get("protection") or {}
    rails = pb.get("rails") or []

    rail_peak_by_net: dict[str, float] = {}
    rail_reports = []
    total_input_peak_ma = 0.0
    max_ldo_tj_c = None

    for r in rails:
        net = r.get("net", "UNKNOWN")
        vout = float(r.get("voltage_v", 0.0))
        peak_ma = float(r.get("peak_ma", 0.0))
        typ_ma = float(r.get("typical_ma", 0.0))
        max_ma = r.get("max_current_ma")
        src = (r.get("source_rail") or "INPUT").strip()
        reg_type = (r.get("regulator_type") or "").upper()

        # Sum direct loads onto INPUT (LDO passes current 1:1; buck scales by Vout/(Vin*eff))
        if src.upper() == "INPUT" or not r.get("included_in_source_rail", False):
            if reg_type == "BUCK" and r.get("vin_v"):
                eff = float(r.get("efficiency", 0.85))
                vin = float(r["vin_v"])
                total_input_peak_ma += peak_ma * (vout / max(vin * eff, 0.1))
            else:
                total_input_peak_ma += peak_ma

        rail_peak_by_net[net] = peak_ma
        entry: dict = {
            "net": net,
            "voltage_v": vout,
            "typical_ma": typ_ma,
            "peak_ma": peak_ma,
            "max_current_ma": max_ma,
        }

        if max_ma is not None:
            max_ma_f = float(max_ma)
            util = peak_ma / max(max_ma_f, 1e-6)
            entry["utilizationPct"] = round(util * 100.0, 1)
            if peak_ma > max_ma_f:
                failures.append(f"Rail '{net}' peak {peak_ma:.1f}mA exceeds regulator max {max_ma_f:.1f}mA")
            elif util > 0.80:
                warnings.append(f"Rail '{net}' utilization {util*100:.1f}% > 80% derating guideline")

        # LDO thermal check
        if reg_type == "LDO" and r.get("vin_v") is not None:
            vin = float(r["vin_v"])
            r_th = float(r.get("r_th_ja_c_per_w", 200.0))
            t_amb = float(r.get("t_amb_c", 25.0))
            t_j_max = float(r.get("t_j_max_c", 125.0))
            pd_w = max(vin - vout, 0.0) * (peak_ma / 1000.0)
            tj_c = t_amb + pd_w * r_th
            entry["ldoPd_w"] = round(pd_w, 4)
            entry["ldoTj_c"] = round(tj_c, 1)
            if max_ldo_tj_c is None or tj_c > max_ldo_tj_c:
                max_ldo_tj_c = round(tj_c, 1)
            if tj_c > t_j_max:
                failures.append(
                    f"LDO on '{net}' thermal violation: Pd={pd_w:.3f}W -> Tj={tj_c:.1f}C > max {t_j_max:.1f}C"
                )
            elif tj_c > min(100.0, 0.80 * t_j_max):
                warnings.append(
                    f"LDO on '{net}' hot at peak load: Pd={pd_w:.3f}W -> Tj={tj_c:.1f}C (ambient {t_amb}C, RthJA={r_th}C/W)"
                )
        rail_reports.append(entry)

    total_input_peak_ma = round(total_input_peak_ma, 1)
    hold_ma = prot.get("hold_ma")
    fuse_margin_pct = None
    if hold_ma is not None:
        hold_f = float(hold_ma)
        fuse_margin_pct = round((1.0 - total_input_peak_ma / max(hold_f, 1e-6)) * 100.0, 1)
        if total_input_peak_ma > hold_f:
            failures.append(
                f"Total input peak current {total_input_peak_ma:.1f}mA exceeds protection hold rating {hold_f:.1f}mA"
            )
        elif total_input_peak_ma > 0.85 * hold_f:
            warnings.append(
                f"Total input peak current {total_input_peak_ma:.1f}mA uses >85% of {hold_f:.1f}mA protection hold rating"
            )

    # 2. Logic-level & 5V tolerance checks
    bus_reports = []
    for b in (spec.get("bus_checks") or []):
        bus_name = b.get("bus", "BUS")
        pullup_v = float(b.get("pullup_v", 3.3))
        mcu_vdd_v = float(b.get("mcu_vdd_v", 3.3))
        ft = bool(b.get("mcu_pins_5v_tolerant", False))
        shifter = bool(b.get("has_level_shifter", False))
        ok = (pullup_v <= mcu_vdd_v + 0.3) or ft or shifter
        bus_reports.append({"bus": bus_name, "pullup_v": pullup_v, "mcu_vdd_v": mcu_vdd_v, "ok": ok})
        if not ok:
            failures.append(
                f"Bus '{bus_name}' pulled up to {pullup_v}V on {mcu_vdd_v}V MCU without 5V-tolerant pins or level shifter"
            )

    # 3. Crystal load capacitance checks
    xtal_reports = []
    for x in (spec.get("crystals") or []):
        name = x.get("name", "Y1")
        rated_cl = float(x.get("rated_cl_pf", 18.0))
        c1 = float(x.get("c1_pf", 0.0))
        c2 = float(x.get("c2_pf", 0.0))
        c_stray = float(x.get("c_stray_pf", 4.0))
        tol_pf = float(x.get("tolerance_pf", 2.5))
        cl_eff = ((c1 * c2) / (c1 + c2) + c_stray) if (c1 > 0 and c2 > 0) else c_stray
        delta = round(cl_eff - rated_cl, 2)
        ok = abs(delta) <= tol_pf
        xtal_reports.append({"name": name, "rated_cl_pf": rated_cl, "cl_eff_pf": round(cl_eff, 2), "delta_pf": delta, "ok": ok})
        if not ok:
            failures.append(
                f"Crystal '{name}' load cap mismatch: C_L_eff={cl_eff:.2f}pF vs rated {rated_cl:.1f}pF (tol +/-{tol_pf}pF)"
            )

    # 4. Mechanical & cost checks
    mech = spec.get("mechanical_and_stackup") or {}
    w_mm = float(mech.get("width_mm", 0.0))
    h_mm = float(mech.get("height_mm", 0.0))
    area_cm2 = round((w_mm * h_mm) / 100.0, 2) if (w_mm > 0 and h_mm > 0) else None
    density = round(part_count / area_cm2, 2) if (part_count and area_cm2) else None
    if density is not None and density > 15.0:
        warnings.append(f"High component density: {density:.2f} parts/cm^2 ({part_count} parts in {area_cm2}cm^2)")

    cs = spec.get("cost_and_sourcing") or {}
    target_bom = cs.get("target_single_board_bom_usd")
    actual_bom = bom_cost_override if bom_cost_override is not None else cs.get("actual_single_board_bom_usd")
    if target_bom is not None and actual_bom is not None:
        if float(actual_bom) > float(target_bom):
            failures.append(f"Single-board BOM ${float(actual_bom):.2f} exceeds target ${float(target_bom):.2f}")

    return {
        "ok": len(failures) == 0,
        "summary": {
            "totalInputPeak_ma": total_input_peak_ma,
            "protectionHold_ma": hold_ma,
            "fuseHeadroomPct": fuse_margin_pct,
            "maxLdoTj_c": max_ldo_tj_c,
            "boardArea_cm2": area_cm2,
            "copperLayers": mech.get("copper_layers"),
            "componentDensity_per_cm2": density,
            "targetBomUsd": target_bom,
            "actualBomUsd": actual_bom,
        },
        "rails": rail_reports,
        "busChecks": bus_reports,
        "crystals": xtal_reports,
        "warnings": warnings,
        "failures": failures,
    }


def compute_delta(before_rep: dict, after_rep: dict) -> list[dict]:
    bs, as_ = before_rep["summary"], after_rep["summary"]
    rows = []
    metrics = [
        ("Total Input Peak Current (mA)", "totalInputPeak_ma"),
        ("Fuse Headroom (%)", "fuseHeadroomPct"),
        ("Max LDO Junction Temp (C)", "maxLdoTj_c"),
        ("Board Area (cm^2)", "boardArea_cm2"),
        ("Copper Layers", "copperLayers"),
        ("Single-Board BOM Cost (USD)", "actualBomUsd"),
    ]
    for label, key in metrics:
        bv, av = bs.get(key), as_.get(key)
        if bv is None and av is None:
            continue
        delta = round(float(av) - float(bv), 3) if (bv is not None and av is not None) else None
        rows.append({"metric": label, "before": bv, "after": av, "delta": delta})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit electrical, thermal, crystal, bus, and cost budgets from design_spec.json")
    ap.add_argument("--spec", type=Path, required=True, help="Path to design_spec.json")
    ap.add_argument("--before", type=Path, help="Optional pre-ECO design_spec.json for metric delta")
    ap.add_argument("--bom-cost", type=float, default=None, help="Actual queried single-board BOM cost (USD)")
    ap.add_argument("--before-bom-cost", type=float, default=None, help="Pre-ECO BOM cost (USD)")
    ap.add_argument("--part-count", type=int, default=None, help="Total PCB component count for density check")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--markdown", action="store_true", help="Print Markdown key-metric delta table")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    report = audit_spec(spec, bom_cost_override=args.bom_cost, part_count=args.part_count)

    if args.before:
        b_spec = json.loads(args.before.read_text(encoding="utf-8-sig"))
        b_rep = audit_spec(b_spec, bom_cost_override=args.before_bom_cost)
        report["ecoMetricDelta"] = compute_delta(b_rep, report)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.markdown and "ecoMetricDelta" in report:
        print("| Metric | Before | After | Delta |")
        print("| --- | ---: | ---: | ---: |")
        for r in report["ecoMetricDelta"]:
            d_s = f"{r['delta']:+.3g}" if isinstance(r["delta"], (int, float)) else "-"
            print(f"| {r['metric']} | {r['before']} | {r['after']} | {d_s} |")
    else:
        s = report["summary"]
        print(
            f"Power: total_in_peak={s['totalInputPeak_ma']}mA (hold={s['protectionHold_ma']}mA, headroom={s['fuseHeadroomPct']}%) | "
            f"Max LDO Tj={s['maxLdoTj_c']}C | Area={s['boardArea_cm2']}cm2 ({s['copperLayers']}L)"
        )
        for x in report["crystals"]:
            print(f"Crystal {x['name']}: C_L_eff={x['cl_eff_pf']}pF vs rated {x['rated_cl_pf']}pF (delta {x['delta_pf']:+.2f}pF)")
        if "ecoMetricDelta" in report:
            print("ECO Key-Metric Delta:")
            for r in report["ecoMetricDelta"]:
                print(f"  - {r['metric']}: {r['before']} -> {r['after']} (delta={r['delta']})")
        for w in report["warnings"]:
            print(f"[WARN] {w}")
        for f in report["failures"]:
            print(f"[FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
