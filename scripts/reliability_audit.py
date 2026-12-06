#!/usr/bin/env python3
"""
reliability_audit.py - Component Voltage/Thermal Derating & Parts-Count FIT/MTBF Auditor (`eda_skill.py reliability`).

Performs engineering-grade reliability & stress screening on `design_spec.json` + BOM CSV:
  1. MLCC / Capacitor Voltage Derating (IPC-9592): catches under-rated caps (`V_rated < V_rail` -> ERROR)
     and tight DC-bias margins (`V_rated < 1.5x V_rail` -> WARN, recommending >= 2x voltage headroom).
  2. Regulator Thermal Stress Check: evaluates worst-case LDO/Buck junction temperature `T_j` against
     100 C long-life target and `T_j_max` hard limit.
  3. Parts-Count FIT / MTBF Estimation (Telcordia SR-332 baseline): calculates total board FITs
     (failures per 10^9 hrs) at T_amb=25 C and T_env=50 C, estimated MTBF (hours & years),
     1-year / 3-year survival probability R(t), and Top Reliability Drivers.

Usage:
  python scripts/reliability_audit.py --spec design_spec.json --bom pre_eda_bom.csv --out-md RELIABILITY_REPORT.md
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jlc_stock_check import read_text_auto  # noqa: E402

# Base FIT (failures per 1e9 device-hours) at 25C (Telcordia SR-332 / industry engineering baseline)
BASE_FIT = {
    "MCU_RF":       15.0,
    "POWER_IC":     12.0,
    "IC_OTHER":      8.0,
    "CONNECTOR":     8.0,
    "ELECTROLYTIC": 15.0,
    "MECH_SW_BZ":   10.0,
    "CRYSTAL":       5.0,
    "DIODE_FET":     3.0,
    "INDUCTOR":      2.0,
    "MLCC":          0.5,
    "RESISTOR":      0.3,
}


def _classify_part(des_list: list[str], text: str) -> str:
    u = text.upper()
    prefix = re.sub(r"\d+.*", "", des_list[0].upper()) if des_list else ""
    if any(k in u for k in ("ESP32", "STM32", "RP2040", "NRF52", "CH32", "MCU", "WROOM")):
        return "MCU_RF"
    if any(k in u for k in ("AMS1117", "TP4056", "SY8089", "MP1584", "TPS56", "ME6211", "LDO", "BUCK", "CHARGER")):
        return "POWER_IC"
    if prefix in ("J", "CON", "CN", "USB", "H"):
        return "CONNECTOR"
    if prefix in ("SW", "KEY", "BTN", "BZ", "LS") or "BUZZER" in u or "SWITCH" in u:
        return "MECH_SW_BZ"
    if prefix in ("Y", "X", "XTAL") or "XTAL" in u or "MHZ" in u:
        return "CRYSTAL"
    if prefix in ("D", "LED", "Q", "TVS") or "DIODE" in u or "MOSFET" in u or "USBLC6" in u:
        return "DIODE_FET"
    if prefix in ("L", "FB"):
        return "INDUCTOR"
    if prefix == "C":
        if "ELEC" in u or "TANT" in u or "ALUM" in u:
            return "ELECTROLYTIC"
        return "MLCC"
    if prefix == "R":
        return "RESISTOR"
    if prefix in ("U", "IC"):
        return "IC_OTHER"
    return "RESISTOR"


def _parse_bom(bom_path: Path | None) -> list[dict]:
    if not bom_path or not bom_path.exists():
        return []
    text = read_text_auto(bom_path)
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel
    rows = []
    for r in csv.DictReader(io.StringIO(text), dialect=dialect):
        norm = {str(k).strip().lower(): str(v).strip() for k, v in r.items() if k}
        des_s = norm.get("designator") or norm.get("designators") or norm.get("ref") or ""
        des_list = [d.strip() for d in re.split(r"[,\s;]+", des_s) if d.strip()]
        qty_s = norm.get("quantity") or norm.get("qty") or ""
        qty = int(qty_s) if qty_s.isdigit() else max(1, len(des_list))
        comment = norm.get("comment") or norm.get("value") or norm.get("name") or ""
        fp = norm.get("footprint") or norm.get("package") or ""
        lcsc = norm.get("lcsc") or norm.get("lcsc part") or norm.get("supplier part") or ""
        if des_list or comment:
            rows.append({"des": des_list, "qty": qty, "comment": comment, "fp": fp, "lcsc": lcsc})
    return rows


def _arrhenius_factor(t_from_c: float, t_to_c: float, ea_ev: float = 0.7) -> float:
    k_b = 8.617333e-5
    return math.exp((ea_ev / k_b) * (1.0 / (t_from_c + 273.15) - 1.0 / (t_to_c + 273.15)))


def audit_reliability(
    spec: dict,
    bom_path: Path | None = None,
    t_amb_c: float = 25.0,
    t_hot_c: float = 50.0,
    strict: bool = False,
) -> dict:
    pb = spec.get("power_budget") or {}
    rails = pb.get("rails") or []
    max_rail_v = max([float(r.get("voltage_v", 0.0)) for r in rails] + [3.3])

    errors: list[str] = []
    warnings: list[str] = []
    bom_rows = _parse_bom(bom_path)

    # 1. Capacitor voltage derating & Parts-Count FIT breakdown
    class_counts: dict[str, int] = defaultdict(int)
    class_fits: dict[str, float] = defaultdict(float)
    derating_findings: list[dict] = []

    if bom_rows:
        for row in bom_rows:
            blob = f"{row['comment']} {row['fp']} {row['lcsc']}"
            cls = _classify_part(row["des"], blob)
            qty = row["qty"]
            class_counts[cls] += qty
            class_fits[cls] += qty * BASE_FIT.get(cls, 1.0)

            # Check capacitor voltage rating if explicitly stated (e.g. "10uF 6.3V" or "100nF 16V")
            if cls in ("MLCC", "ELECTROLYTIC"):
                m = re.search(r"\b(\d+(?:\.\d+)?)\s*V\b", blob, re.IGNORECASE)
                if m:
                    v_rated = float(m.group(1))
                    if v_rated < max_rail_v:
                        msg = f"Capacitor {','.join(row['des'])} ({row['comment']}) rated {v_rated}V < max rail {max_rail_v}V!"
                        errors.append(msg)
                        derating_findings.append({"severity": "ERROR", "part": ",".join(row["des"]), "detail": msg})
                    elif v_rated < max_rail_v * 1.5:
                        sev = "ERROR" if strict else "WARN"
                        msg = f"Capacitor {','.join(row['des'])} ({row['comment']}) rated {v_rated}V on {max_rail_v}V rail (< 1.5x derating; recommend >= {max_rail_v*2:.0f}V to minimize MLCC DC-bias loss)."
                        (errors if strict else warnings).append(msg)
                        derating_findings.append({"severity": sev, "part": ",".join(row["des"]), "detail": msg})
    else:
        # Fallback estimate from design_spec functional blocks if BOM not provided
        n_blocks = max(1, len(spec.get("functional_blocks") or []))
        class_counts["MCU_RF"] = 1
        class_counts["POWER_IC"] = max(1, sum(1 for r in rails if str(r.get("regulator_type", "")).upper() != "DIRECT"))
        class_counts["MLCC"] = n_blocks * 4
        class_counts["RESISTOR"] = n_blocks * 5
        for cls, cnt in class_counts.items():
            class_fits[cls] = cnt * BASE_FIT.get(cls, 1.0)

    # 2. Thermal stress screening on power rails
    max_tj_c = t_amb_c
    for r in rails:
        rtype = str(r.get("regulator_type", "DIRECT")).upper()
        if rtype == "DIRECT":
            continue
        vout = float(r.get("voltage_v", 0.0))
        vin = float(r.get("vin_v", vout))
        ipeak_a = float(r.get("peak_ma", r.get("typical_ma", 0.0))) / 1000.0
        rja = float(r.get("r_th_ja_c_per_w", 90.0))
        tj_max = float(r.get("t_j_max_c", 125.0))
        eff = float(r.get("efficiency", 0.88 if rtype == "BUCK" else 0.85))
        p_diss = max(0.0, (vin - vout) * ipeak_a) if rtype == "LDO" else (vout * ipeak_a * (1.0 / max(0.1, eff) - 1.0))
        tj = t_amb_c + p_diss * rja
        max_tj_c = max(max_tj_c, tj)
        if tj > tj_max:
            msg = f"Thermal reliability violation on rail '{r.get('net')}': peak T_j = {tj:.1f}C > T_j_max ({tj_max:.0f}C)."
            errors.append(msg)
            derating_findings.append({"severity": "ERROR", "part": str(r.get("net")), "detail": msg})
        elif tj > 105.0:
            sev = "ERROR" if strict else "WARN"
            msg = f"High operating junction temp on rail '{r.get('net')}' (T_j = {tj:.1f}C > 105C long-life target) accelerates semiconductor aging."
            (errors if strict else warnings).append(msg)
            derating_findings.append({"severity": sev, "part": str(r.get("net")), "detail": msg})

    total_parts = sum(class_counts.values())
    fit_25c = max(1.0, sum(class_fits.values()))
    pi_t_hot = _arrhenius_factor(25.0, t_hot_c, ea_ev=0.55)
    fit_hot = fit_25c * pi_t_hot

    mtbf_25c_h = 1e9 / fit_25c
    mtbf_hot_h = 1e9 / fit_hot
    r_1yr_25c = math.exp(-(fit_25c * 1e-9) * 8760.0) * 100.0
    r_3yr_25c = math.exp(-(fit_25c * 1e-9) * (8760.0 * 3.0)) * 100.0
    r_1yr_hot = math.exp(-(fit_hot * 1e-9) * 8760.0) * 100.0

    # Arrhenius electrolytic / battery reference (105C/2000h cap operating at t_hot_c)
    cap_life_hrs = 2000.0 * (2.0 ** ((105.0 - t_hot_c) / 10.0))

    top_drivers = sorted(
        [{"class": k, "count": class_counts[k], "fit25c": round(v, 2), "sharePct": round(v / fit_25c * 100.0, 1)} for k, v in class_fits.items()],
        key=lambda x: -x["fit25c"],
    )

    return {
        "ok": len(errors) == 0,
        "summary": {
            "totalParts": total_parts,
            "maxRailVoltageV": max_rail_v,
            "worstPeakTjC": round(max_tj_c, 1),
            "fitAt25C": round(fit_25c, 2),
            "fitAt50C": round(fit_hot, 2),
            "mtbfAt25CHours": int(round(mtbf_25c_h)),
            "mtbfAt25CYears": round(mtbf_25c_h / 8760.0, 1),
            "mtbfAt50CHours": int(round(mtbf_hot_h)),
            "mtbfAt50CYears": round(mtbf_hot_h / 8760.0, 1),
            "survival1Yr25CPct": round(r_1yr_25c, 3),
            "survival3Yr25CPct": round(r_3yr_25c, 3),
            "survival1Yr50CPct": round(r_1yr_hot, 3),
            "arrheniusCapLifeYearsAt50C": round(cap_life_hrs / 8760.0, 1),
        },
        "drivers": top_drivers,
        "deratingFindings": derating_findings,
        "errors": errors,
        "warnings": warnings,
    }


def render_markdown(proj_name: str, report: dict) -> str:
    s = report["summary"]
    lines = [
        f"# Hardware Reliability, Derating & MTBF Report — {proj_name}",
        "",
        f"- **Audit Status**: **{'PASS' if report['ok'] else 'FAIL'}** (Errors: {len(report['errors'])}, Warnings: {len(report['warnings'])})",
        f"- **Analyzed Parts**: `{s['totalParts']}` | **Max Rail Voltage**: `{s['maxRailVoltageV']} V` | **Worst Peak `T_j`**: `{s['worstPeakTjC']} °C`",
        f"- **Estimated Failure Rate (Telcordia SR-332 Baseline)**: `{s['fitAt25C']} FIT` @ 25 °C -> **MTBF ≈ {s['mtbfAt25CHours']:,} hrs ({s['mtbfAt25CYears']} yrs)**",
        f"- **Elevated Ambient (50 °C)**: `{s['fitAt50C']} FIT` -> **MTBF ≈ {s['mtbfAt50CHours']:,} hrs ({s['mtbfAt50CYears']} yrs)**",
        f"- **Predicted Field Survival**: `1-Year (25 °C) = {s['survival1Yr25CPct']}%` | `3-Year (25 °C) = {s['survival3Yr25CPct']}%` | `1-Year (50 °C) = {s['survival1Yr50CPct']}%`",
        "",
        "## Failure-Rate Contributors by Component Class (25 °C)",
        "",
        "| Component Class | Qty | Base FIT Contribution | Share (%) |",
        "| --- | ---: | ---: | ---: |",
    ]
    for d in report["drivers"]:
        lines.append(f"| `{d['class']}` | {d['count']} | {d['fit25c']:.2f} | {d['sharePct']:.1f}% |")

    if report["deratingFindings"]:
        lines.extend(["", "## Derating & Thermal Stress Findings", ""])
        for f in report["deratingFindings"]:
            lines.append(f"- **[{f['severity']}]** `{f['part']}`: {f['detail']}")
    else:
        lines.extend(["", "## Derating & Thermal Stress Findings", "", "- All checked component voltage and thermal stress margins are within acceptable limits."])
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Component voltage/thermal derating & parts-count FIT/MTBF reliability auditor.")
    ap.add_argument("--spec", required=True, help="Path to design_spec.json")
    ap.add_argument("--bom", help="Optional BOM CSV path for exact component counts & capacitor voltage ratings")
    ap.add_argument("--t-amb", type=float, default=25.0, help="Nominal ambient temp in C (default: 25)")
    ap.add_argument("--t-hot", type=float, default=50.0, help="Elevated enclosure ambient temp in C (default: 50)")
    ap.add_argument("--out-md", help="Output Markdown report path (e.g. RELIABILITY_REPORT.md)")
    ap.add_argument("--strict", action="store_true", help="Treat derating warnings as blocking errors")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    proj_name = (spec.get("project") or {}).get("friendly_name") or Path(args.spec).parent.name
    report = audit_reliability(spec, Path(args.bom) if args.bom else None, t_amb_c=args.t_amb, t_hot_c=args.t_hot, strict=args.strict)

    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_markdown(proj_name, report), encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        s = report["summary"]
        print(
            f"[RELIABILITY] {'PASS' if report['ok'] else 'FAIL'} | Parts={s['totalParts']} "
            f"| FIT@25C={s['fitAt25C']} (MTBF={s['mtbfAt25CYears']} yrs, 1yr={s['survival1Yr25CPct']}%) "
            f"| FIT@50C={s['fitAt50C']} (MTBF={s['mtbfAt50CYears']} yrs)"
        )
        for w in report["warnings"]:
            print(f"  [WARN]  {w}")
        for e in report["errors"]:
            print(f"  [ERROR] {e}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
