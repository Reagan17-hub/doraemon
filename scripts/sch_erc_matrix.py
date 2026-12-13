#!/usr/bin/env python3
"""
sch_erc_matrix.py - Pin-Direction ERC Matrix, Voltage-Domain Crossing & Diff-Pair Symmetry Auditor (`eda_skill.py sch-erc`).

Performs classic Altium/KiCad-grade electrical rule verification directly on declarative schematic plans
(`--plans`) + `design_spec.json` (`--spec`) + optional `parts_geom.json` (`--parts-geom`):
  1. Pin-Direction ERC Matrix:
       - OUTPUT <-> OUTPUT on same net -> ERROR (driver contention!)
       - POWER_OUT <-> POWER_OUT on same net -> ERROR (two regulators fighting on one rail!)
       - INPUT with no OUTPUT/BIDIR/PASSIVE driver -> WARN (undriven input!)
  2. Mixed-Voltage Domain Crossing Audit:
       - Verifies every MCU/peripheral pin in `design_spec.json` (`bus_v` vs `mcu_vdd_v`, `ft_5v`,
         `level_shifter`) and flags unprotected over-voltage crossings (`bus_v > mcu_vdd_v + 0.3V`
         without `ft_5v` or `level_shifter` -> ERROR).
  3. Differential-Pair Symmetry Check:
       - Detects `_DP/_DM`, `_P/_N`, `CAN_H/CAN_L`, `RS485_A/RS485_B` pairs and verifies both legs
         exist in the schematic and share matching endpoint component sets.

Usage:
  python scripts/sch_erc_matrix.py --plans sch_plans/*_plan.json --spec design_spec.json --out-md SCH_ERC_MATRIX_REPORT.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

# Infer electrical pin direction from pin name / role when explicit type is absent
def _infer_pin_dir(comp: str, pin_name: str, net: str, explicit_dir: str = "") -> str:
    if explicit_dir:
        direction = explicit_dir.upper().replace(" ", "_").replace("-", "_")
        if direction in {"INPUT", "OUTPUT", "POWER_IN", "POWER_OUT", "BIDIR", "PASSIVE"}:
            return direction
        if direction in {"BIDIRECTIONAL", "INOUT"}:
            return "BIDIR"
    pref = re.sub(r"\d+.*", "", comp.upper())
    if pref in ("R", "C", "L", "F", "FB", "D", "LED", "Q", "SW", "J", "CON", "CN", "Y", "TP"):
        return "PASSIVE"
    pn = (pin_name or "").upper()
    nt = (net or "").upper()
    if pn == "SW" or any(k in pn for k in ("VOUT", "REG_OUT", "BAT_OUT")):
        return "POWER_OUT"
    if any(k in pn for k in ("VCC", "VDD", "VIN", "VBUS", "GND", "VSS", "AVDD", "DVDD")):
        return "POWER_IN"
    if any(k in pn for k in ("TX", "TXD", "MOSI", "SCK", "CLK_OUT", "PWM")):
        return "OUTPUT"
    if any(k in pn for k in ("RX", "RXD", "MISO", "NRST", "RST", "EN", "CE", "BOOT", "IN")):
        return "INPUT"
    if any(k in pn for k in ("SDA", "SCL", "IO", "GPIO", "DP", "DM", "D+", "D-", "SWDIO")):
        return "BIDIR"
    if nt in ("GND", "3V3", "5V", "VBUS", "VBAT", "1V8", "12V"):
        return "POWER_IN"
    return "BIDIR"


DIFF_PAIR_RULES = [
    (re.compile(r"^(.+)_DP$", re.I), "_DP", "_DM"),
    (re.compile(r"^(.+)_P$", re.I), "_P", "_N"),
    (re.compile(r"^(.+)_H$", re.I), "_H", "_L"),
    (re.compile(r"^(RS485)_A$", re.I), "_A", "_B"),
]


def run_erc_matrix(
    plan_paths: list[Path],
    spec: dict | None = None,
    parts_geom: dict | None = None,
) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    checks: list[dict] = []

    # Build LCSC -> pinNumber -> {name, dir} map from parts_geom if supplied
    geom_pin_lut: dict[str, dict[str, dict]] = {}
    if parts_geom:
        for p in parts_geom.get("parts") or []:
            code = str(p.get("lcsc") or "").upper()
            if not code:
                continue
            geom_pin_lut[code] = {}
            for pin in p.get("pins") or []:
                pno = str(pin.get("pinNumber") or pin.get("number") or "").upper()
                pname = str(pin.get("pinName") or pin.get("name") or "")
                pdir = str(pin.get("electricalType") or pin.get("pinType") or pin.get("dir") or "").upper()
                if pno:
                    geom_pin_lut[code][pno] = {"name": pname, "dir": pdir}

    # Collect component LCSC map and net -> [(comp, pin, pin_name, dir)]
    comp_lcsc: dict[str, str] = {}
    net_endpoints: dict[str, list[dict]] = defaultdict(list)
    seen_ep: set[tuple[str, str, str]] = set()

    def add_ep(net: str, comp: str, pin: str, explicit_dir: str = "", explicit_name: str = "") -> None:
        net, comp, pin = net.strip(), comp.strip(), pin.strip()
        if not net or not comp:
            return
        k = (net, comp, pin)
        if k in seen_ep:
            return
        seen_ep.add(k)
        lcsc = comp_lcsc.get(comp, "")
        ginfo = (geom_pin_lut.get(lcsc) or {}).get(pin.upper(), {})
        pname = explicit_name or ginfo.get("name") or pin
        pdir = _infer_pin_dir(comp, pname, net, explicit_dir or ginfo.get("dir", ""))
        net_endpoints[net].append({"comp": comp, "pin": pin, "pinName": pname, "dir": pdir})

    for pp in plan_paths:
        if not pp.exists():
            continue
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        for c in plan.get("components") or []:
            des = str(c.get("designator") or "").strip()
            if des:
                comp_lcsc[des] = str(c.get("lcsc") or "").upper()
        for conn in plan.get("connections") or []:
            net = str(conn.get("net") or "")
            for ek, dk in (("from", "fromDir"), ("to", "toDir")):
                ep = str(conn.get(ek) or "")
                if "." in ep:
                    d, pn = ep.split(".", 1)
                    add_ep(net, d, pn, str(conn.get(dk) or ""))
        for bus in plan.get("buses") or []:
            net = str(bus.get("net") or "")
            for tap in bus.get("taps") or []:
                if "." in str(tap):
                    d, pn = str(tap).split(".", 1)
                    add_ep(net, d, pn)
        for gk in ("sideStubs", "staircases"):
            for grp in plan.get(gk) or []:
                des = str(grp.get("comp") or grp.get("ref") or "")
                for p in grp.get("pins") or []:
                    add_ep(str(p.get("net") or ""), des, str(p.get("pin") or ""), str(p.get("dir") or ""), str(p.get("pinName") or ""))

    # 1. Pin-Direction Compatibility Matrix across every net
    dir_errors = 0
    dir_warns = 0
    for net, eps in sorted(net_endpoints.items()):
        outs = [e for e in eps if e["dir"] == "OUTPUT"]
        pwr_outs = [e for e in eps if e["dir"] == "POWER_OUT"]
        ins = [e for e in eps if e["dir"] == "INPUT"]
        drivers = [e for e in eps if e["dir"] in ("OUTPUT", "BIDIR", "PASSIVE", "POWER_OUT")]

        if len(outs) >= 2:
            dir_errors += 1
            pins_s = ", ".join(f"{e['comp']}.{e['pin']}" for e in outs)
            errors.append(f"[ERC-CONTENTION] Net '{net}' has {len(outs)} OUTPUT drivers fighting: {pins_s}.")
        if len(pwr_outs) >= 2:
            dir_errors += 1
            pins_s = ", ".join(f"{e['comp']}.{e['pin']}" for e in pwr_outs)
            errors.append(f"[ERC-PWR-FIGHT] Power rail '{net}' has {len(pwr_outs)} POWER_OUT regulators tied together: {pins_s}.")
        if ins and not drivers and len(eps) >= 1:
            dir_warns += 1
            pins_s = ", ".join(f"{e['comp']}.{e['pin']}" for e in ins)
            warnings.append(f"[ERC-UNDRIVEN] Net '{net}' has INPUT pin(s) ({pins_s}) with no driver or pull resistor.")

    checks.append({
        "check": "Pin-Direction ERC Matrix",
        "status": "ERROR" if dir_errors else ("WARN" if dir_warns else "PASS"),
        "detail": f"Audited {len(net_endpoints)} nets: {dir_errors} contention/power-fight error(s), {dir_warns} undriven warning(s).",
    })

    # 2. Mixed-Voltage Domain Crossing Check (from design_spec.json)
    v_errors = 0
    v_checked = 0
    if spec:
        pa = spec.get("pin_allocation") or {}
        mcu_vdd = float(pa.get("mcu_vdd_v", 3.3))
        for p in pa.get("pins") or []:
            v_checked += 1
            bus_v = float(p.get("bus_v", mcu_vdd))
            ft_5v = bool(p.get("ft_5v", False))
            has_ls = bool(p.get("level_shifter", False))
            if bus_v > mcu_vdd + 0.3 and not (ft_5v or has_ls):
                v_errors += 1
                errors.append(
                    f"[ERC-VOLTAGE] Pin {p.get('mcu_pin')} ({p.get('net')}) on {mcu_vdd}V MCU interfaces directly with {bus_v}V bus without 5V tolerance or level_shifter!"
                )
        checks.append({
            "check": "Mixed-Voltage Domain Crossing",
            "status": "ERROR" if v_errors else "PASS",
            "detail": f"Verified {v_checked} MCU pins against {mcu_vdd}V domain: {v_errors} over-voltage crossing error(s).",
        })

    # 3. Differential Pair Completeness & Symmetry Check
    net_upper = {n.upper(): n for n in net_endpoints}
    dp_errors = 0
    dp_found = 0
    checked_bases: set[str] = set()
    for nu, orig_n in sorted(net_upper.items()):
        for pat, pos_suf, neg_suf in DIFF_PAIR_RULES:
            m = pat.match(nu)
            if not m:
                continue
            base = m.group(1)
            if base in checked_bases:
                continue
            checked_bases.add(base)
            dp_found += 1
            mate_u = base + neg_suf.upper()
            if mate_u not in net_upper:
                dp_errors += 1
                errors.append(f"[ERC-DIFFPAIR] Differential net '{orig_n}' is missing its complementary leg '{base}{neg_suf}'.")
            else:
                mate_orig = net_upper[mate_u]
                c_pos = {e["comp"] for e in net_endpoints[orig_n]}
                c_neg = {e["comp"] for e in net_endpoints[mate_orig]}
                if c_pos != c_neg:
                    warnings.append(
                        f"[ERC-DIFFPAIR-ASYM] Diff pair '{orig_n}' ({sorted(c_pos)}) vs '{mate_orig}' ({sorted(c_neg)}) connect to asymmetric component sets."
                    )

    checks.append({
        "check": "Differential-Pair Symmetry",
        "status": "ERROR" if dp_errors else "PASS",
        "detail": f"Checked {dp_found} differential pair(s): {dp_errors} missing-leg error(s).",
    })

    return {
        "ok": len(errors) == 0,
        "summary": {
            "netsAudited": len(net_endpoints),
            "pinsAudited": sum(len(v) for v in net_endpoints.values()),
            "diffPairsChecked": dp_found,
            "errorCount": len(errors),
            "warningCount": len(warnings),
        },
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }


def render_markdown(res: dict) -> str:
    s = res["summary"]
    lines = [
        "# Schematic Pin-Direction ERC & Voltage-Domain Matrix Report",
        "",
        f"- **Overall Status**: **{'PASS' if res['ok'] else 'FAIL'}** (Errors: `{s['errorCount']}`, Warnings: `{s['warningCount']}`)",
        f"- **Coverage**: `{s['netsAudited']}` nets, `{s['pinsAudited']}` pin endpoints, `{s['diffPairsChecked']}` differential pairs",
        "",
        "## Audit Summary",
        "",
        "| Check | Status | Details |",
        "| --- | --- | --- |",
    ]
    for c in res["checks"]:
        lines.append(f"| {c['check']} | **{c['status']}** | {c['detail']} |")
    if res["errors"]:
        lines.extend(["", "## Blocking ERC Errors", ""])
        lines.extend(f"- **[ERROR]** {e}" for e in res["errors"])
    if res["warnings"]:
        lines.extend(["", "## ERC Warnings", ""])
        lines.extend(f"- **[WARN]** {w}" for w in res["warnings"])
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Pin-direction ERC matrix, voltage-domain crossing & diff-pair symmetry auditor.")
    ap.add_argument("--plans", type=Path, nargs="+", required=True, help="Schematic plan JSON files")
    ap.add_argument("--spec", type=Path, help="Optional design_spec.json for voltage-domain crossing checks")
    ap.add_argument("--parts-geom", type=Path, help="Optional parts_geom.json for real symbol pin names & types")
    ap.add_argument("--out-md", type=Path, help="Optional Markdown report output path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig")) if (args.spec and args.spec.exists()) else None
    pgeom = json.loads(args.parts_geom.read_text(encoding="utf-8-sig")) if (args.parts_geom and args.parts_geom.exists()) else None

    res = run_erc_matrix(args.plans, spec=spec, parts_geom=pgeom)
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_markdown(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        s = res["summary"]
        print(
            f"[SCH-ERC] {'PASS' if res['ok'] else 'FAIL'} | Nets={s['netsAudited']} | Pins={s['pinsAudited']} "
            f"| DiffPairs={s['diffPairsChecked']} | Errors={s['errorCount']} | Warnings={s['warningCount']}"
        )
        for w in res["warnings"]:
            print(f"  [WARN]  {w}")
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
