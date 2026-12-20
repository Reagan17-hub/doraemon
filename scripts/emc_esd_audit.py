#!/usr/bin/env python3
"""
emc_esd_audit.py - EMC, ESD/TVS Protection & IPC-2221B Voltage Clearance / IEC-60664 Creepage Auditor (`eda_skill.py emc-audit`).

Two engineering modes:
  1. `audit`: Inspects `design_spec.json` (plus optional `sch_plans/*.json` and BOM CSV) for:
       - External port ESD/TVS diode coverage (USB, CAN, RS485, Ethernet, SD, DC-IN)
       - Input overcurrent / surge protection (PPTC / fuse / TVS)
       - Inductive load flyback diode coverage (buzzer, relay, motor, solenoid)
       - RF antenna keepout & 2L/4L high-speed return-path EMI hygiene
     Outputs JSON + `EMC_ESD_AUDIT.md`.
  2. `clearance`: Exact IPC-2221B Table 6-1 minimum conductor clearance (Internal B1, External Uncoated B2,
     External Coated B4, Component Leads A6) + IEC 60664-1 Pollution Degree 1/2/3 creepage guidance.

Usage:
  python scripts/emc_esd_audit.py audit --spec design_spec.json --plans sch_plans/*.json --out-md EMC_ESD_AUDIT.md
  python scripts/emc_esd_audit.py clearance --voltage 24 --pollution 2
  python scripts/emc_esd_audit.py clearance --voltage 325 --coated --pollution 2
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# IPC-2221B Table 6-1 (Voltage Peak DC or AC -> mm): (V_max, B1_internal, B2_ext_uncoated, B4_ext_coated, A6_leads_coated)
IPC2221_TABLE = [
    (15.0,   0.05, 0.10, 0.05, 0.13),
    (30.0,   0.05, 0.10, 0.05, 0.13),
    (50.0,   0.10, 0.60, 0.13, 0.13),
    (100.0,  0.10, 0.60, 0.13, 0.13),
    (150.0,  0.20, 0.60, 0.40, 0.40),
    (170.0,  0.20, 1.25, 0.40, 0.40),
    (250.0,  0.20, 1.25, 0.40, 0.40),
    (300.0,  0.20, 1.25, 0.40, 0.40),
    (500.0,  0.25, 2.50, 0.80, 0.80),
]


def calc_clearance(voltage_v: float, coated: bool = False, internal: bool = False, pollution: int = 2) -> dict:
    v = abs(float(voltage_v))
    if v <= 500.0:
        row = IPC2221_TABLE[-1]
        for cand in IPC2221_TABLE:
            if v <= cand[0]:
                row = cand
                break
        _, b1, b2, b4, a6 = row
    else:
        dv = v - 500.0
        b1 = 0.25 + dv * 0.0025
        b2 = 2.50 + dv * 0.0050
        b4 = 0.80 + dv * 0.00305
        a6 = 0.80 + dv * 0.00305

    selected_mm = b1 if internal else (b4 if coated else b2)

    # Practical IEC 60664-1 basic insulation creepage estimate (Material Group IIIa / FR-4 CTI 175-400)
    # PD1 (sealed/clean), PD2 (office/home PCB), PD3 (industrial/condensation)
    pd_mult = {1: 0.0032, 2: 0.0080, 3: 0.0140}.get(pollution, 0.0080)
    pd_floor = {1: 0.10, 2: 0.20, 3: 0.80}.get(pollution, 0.20)
    creepage_mm = max(selected_mm, round(max(pd_floor, v * pd_mult), 2))
    if v >= 220.0 and pollution >= 2:
        creepage_mm = max(creepage_mm, 2.5 if pollution == 2 else 4.0)

    is_hv = v >= 60.0
    notes: list[str] = []
    if is_hv:
        notes.append("Exceeds 60V DC SELV boundary: enforce keepout zone, silkscreen HV warning, and air-slot routing if creepage is tight.")
    if v >= 220.0:
        notes.append("Mains-class voltage: double/reinforced insulation requires 2x basic creepage (~5.0-6.4 mm) + Y1/Y2 safety capacitors.")
    if not coated and not internal and v > 30.0:
        notes.append("Solder mask (IPC B4 coated) reduces required external clearance significantly vs bare copper (B2).")

    return {
        "ok": True,
        "voltagePeakV": round(v, 2),
        "pollutionDegree": pollution,
        "layerMode": "internal (B1)" if internal else ("external_coated (B4)" if coated else "external_uncoated (B2)"),
        "recommendedClearanceMm": round(selected_mm, 3),
        "recommendedClearanceMil": round(selected_mm / 0.0254, 1),
        "recommendedCreepageMm": round(creepage_mm, 2),
        "recommendedCreepageMil": round(creepage_mm / 0.0254, 1),
        "ipc2221TableMm": {
            "internal_B1": round(b1, 3),
            "external_uncoated_B2": round(b2, 3),
            "external_coated_B4": round(b4, 3),
            "component_leads_A6": round(a6, 3),
        },
        "highVoltageWarning": is_hv,
        "notes": notes,
    }


def _collect_design_corpus(spec: dict, plan_paths: list[Path], bom_path: Path | None) -> tuple[str, list[dict]]:
    # Raw requests may explicitly exclude equipment. Do not treat a mention in a
    # negative clause or a digest as proof of an external port.
    project = dict(spec.get("project") or {})
    for key in ("excluded_features", "mechanical_revision"):
        project.pop(key, None)
    if "concept_summary" in project:
        from draft_support.concept_constraints import requested_features

        summary = project["concept_summary"]
        if isinstance(summary, str) and summary.strip():
            project["concept_summary"] = requested_features(summary)
    chunks = [json.dumps({**spec, "project": project}, ensure_ascii=False)]
    parts: list[dict] = []
    for pp in plan_paths:
        if pp.exists():
            txt = pp.read_text(encoding="utf-8-sig")
            chunks.append(txt)
            try:
                obj = json.loads(txt)
                parts.extend(obj.get("parts") or [])
            except json.JSONDecodeError:
                pass
    if bom_path and bom_path.exists():
        chunks.append(bom_path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(chunks).upper(), parts


def audit_emc_esd(spec: dict, plan_paths: list[Path], bom_path: Path | None, strict: bool = False) -> dict:
    corpus, parts = _collect_design_corpus(spec, plan_paths, bom_path)
    mech = spec.get("mechanical_and_stackup") or {}
    layers = int(mech.get("copper_layers", 2))
    pb = spec.get("power_budget") or {}
    prot = pb.get("protection") or {}
    pins = (spec.get("pin_allocation") or {}).get("pins") or []
    blocks = spec.get("functional_blocks") or []

    checks: list[dict] = []
    errors: list[str] = []
    warnings: list[str] = []

    def add_check(cid: str, category: str, status: str, detail: str, recommendation: str = "") -> None:
        eff_status = "ERROR" if (strict and status == "WARN") else status
        checks.append({
            "id": cid,
            "category": category,
            "status": eff_status,
            "detail": detail,
            "recommendation": recommendation,
        })
        if eff_status == "ERROR":
            errors.append(f"[{cid}] {detail}")
        elif eff_status == "WARN":
            warnings.append(f"[{cid}] {detail}")

    # 1. USB ESD / TVS Protection
    has_usb = any(
        "USB" in str(p.get("bus", "")).upper() or "USB" in str(p.get("net", "")).upper()
        for p in pins
    ) or ("TYPE-C" in corpus or "USB_DP" in corpus or "USB_DM" in corpus)
    data_mode = any(str(p.get("net", "")).upper() in {"USB_DP", "USB_DM"} for p in pins)
    has_usb_esd = False
    if plan_paths and data_mode:
        from sch_netlist_gen import compile_plans_to_netlist
        from erc_topology_audit import run_erc
        design = compile_plans_to_netlist(plan_paths)
        has_usb_esd = bool(run_erc(design)["verifiedUsbProtection"])
    if has_usb:
        if has_usb_esd:
            add_check("ESD-USB", "ESD Protection", "PASS", "Verified USBLC6 data channels and supply nets in the schematic. Check physical placement separately.")
        else:
            add_check(
                "ESD-USB",
                "ESD Protection",
                "WARN",
                "No verified USB data-line protection in supplied plans." if data_mode else "USB power input protection requires review.",
                "Review connector placement, ratings and actual protection paths.",
            )

    # 2. Field Bus (CAN / RS485 / Ethernet) Surge & ESD
    for bus_kw, part_rec in [
        ("RS485", "SM712 (asymmetrical -7V/+12V TVS) + 10 Ohm surge resistors"),
        ("CAN", "PESD1CAN / NUP2105L CAN TVS + 120 Ohm split termination"),
        ("ETH", "SRV05-4 / RClamp0524P low-cap TVS + 1kV isolation magnetics"),
    ]:
        if re.search(rf"\b{bus_kw}\b", corpus):
            has_bus_tvs = bool(re.search(r"SM712|PESD1CAN|NUP2105|SRV05|RCLAMP|SMBJ|TVS", corpus))
            if has_bus_tvs:
                add_check(f"ESD-{bus_kw}", "ESD Protection", "PASS", f"{bus_kw} interface has transient surge/TVS protection.")
            else:
                add_check(f"ESD-{bus_kw}", "ESD Protection", "WARN", f"{bus_kw} external bus detected without dedicated TVS protection.", f"Add {part_rec}.")

    # 3. Input Overcurrent Protection (PPTC / Fuse)
    has_prot = bool(prot and (prot.get("type") or prot.get("hold_ma"))) or bool(re.search(r"PPTC|POLY.?FUSE|EFUSE|FUSE", corpus))
    if has_prot:
        add_check("PROT-OC", "Power Protection", "PASS", f"Input overcurrent protection configured ({prot.get('type', 'Fuse/PPTC')} {prot.get('hold_ma', '')} mA).")
    else:
        add_check(
            "PROT-OC",
            "Power Protection",
            "WARN",
            "No input PPTC resettable fuse or eFuse declared in power_budget.protection.",
            "Add a 500mA-1500mA 1206 PPTC polyfuse (e.g. SMD1206P075TF) in series with VBUS/VIN.",
        )

    # 4. Inductive Load Flyback Diode Check (Buzzer / Relay / Motor / Solenoid)
    inductive_hits = [
        b.get("name", "") for b in blocks
        if re.search(r"BUZZER|RELAY|MOTOR|SOLENOID|VALVE", json.dumps(b, ensure_ascii=False).upper())
    ]
    if inductive_hits:
        has_flyback = bool(re.search(r"1N4148|FLYBACK|SS14|SS34|1N5819|B5819|BAT54|SCHOTTKY", corpus))
        if has_flyback:
            add_check("EMC-FLYBACK", "Inductive Clamp", "PASS", f"Inductive load(s) ({', '.join(inductive_hits)}) protected by freewheeling/flyback diode.")
        else:
            add_check(
                "EMC-FLYBACK",
                "Inductive Clamp",
                "ERROR",
                f"Inductive load(s) ({', '.join(inductive_hits)}) detected without antiparallel flyback diode — inductive kickback can destroy MOSFET/MCU.",
                "Place 1N4148WS (C2128) or SS14 (C2480) antiparallel across the coil/buzzer.",
            )

    # 5. Stackup & High-Speed Return Path Integrity
    has_rf = bool(re.search(r"ESP32|NRF52|WI-?FI|BLUETOOTH|LORA|SX126|ANTENNA|(?<![A-Z])(?:RF|BLE)(?![A-Z])", corpus))
    has_hs = data_mode or has_rf or any("SPI" in str(p.get("bus", "")).upper() for p in pins)
    if has_hs and layers >= 4:
        add_check("EMI-STACKUP", "Return Path", "PASS", f"{layers}-layer stackup provides continuous internal GND reference plane for high-speed/RF signals.")
    elif has_hs and layers < 4:
        add_check(
            "EMI-STACKUP",
            "Return Path",
            "WARN",
            f"High-speed/RF interfaces detected on a {layers}-layer PCB — ground plane splits risk radiated EMI failures.",
            "Upgrade to JLCPCB 4-layer (SIG-GND-PWR-SIG) or enforce unbroken bottom GND pour with dense via stitching.",
        )

    # 6. RF Antenna Keepout Check
    if has_rf:
        has_keepout = bool(re.search(r"KEEPOUT|ANTENNA|EDGE|PROTRUD|CLEARANCE", corpus)) or layers >= 4
        add_check(
            "EMI-RF",
            "RF Hygiene",
            "PASS" if has_keepout else "WARN",
            "RF/Wireless module detected — ensure PCB antenna sits on board edge with full multi-layer copper keepout underneath.",
            "Keep >= 15 mm clearance from metal enclosures and zero copper/traces on all layers beneath the PCB antenna.",
        )

    # 7. Max Rail Voltage Clearance Calculation
    max_v = max([float(r.get("voltage_v", 0.0)) for r in (pb.get("rails") or [])] + [5.0])
    clr = calc_clearance(max_v, coated=True, internal=False, pollution=2)
    add_check(
        "SAFE-CLR",
        "IPC-2221B Clearance",
        "PASS" if not clr["highVoltageWarning"] else "WARN",
        f"Max rail voltage {max_v:.1f} V -> IPC-2221B coated clearance >= {clr['recommendedClearanceMm']} mm ({clr['recommendedClearanceMil']} mil), IEC-60664 PD2 creepage >= {clr['recommendedCreepageMm']} mm.",
        "Enforce clearance rule in PCB DRC via scripts/eda/pcb_set_rules.js.",
    )

    return {
        "ok": len(errors) == 0,
        "strict": strict,
        "summary": {
            "totalChecks": len(checks),
            "passed": sum(1 for c in checks if c["status"] == "PASS"),
            "warnings": len(warnings),
            "errors": len(errors),
            "maxRailVoltageV": max_v,
            "ipcMinClearanceMm": clr["recommendedClearanceMm"],
            "iecMinCreepageMm": clr["recommendedCreepageMm"],
        },
        "clearance": clr,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }


def render_markdown(report: dict) -> str:
    s = report["summary"]
    status = "FAIL" if not report["ok"] else "REVIEW" if report["warnings"] else "PASS"
    lines = [
        "# EMC, ESD Protection & Safety Clearance Audit Report",
        "",
        f"- **Overall Status**: **{status}** (Passed: {s['passed']}/{s['totalChecks']}, Warnings: {s['warnings']}, Errors: {s['errors']})",
        f"- **Max Declared Voltage**: `{s['maxRailVoltageV']} V` -> IPC-2221B Min Clearance: `{s['ipcMinClearanceMm']} mm`, IEC-60664 PD2 Creepage: `{s['iecMinCreepageMm']} mm`",
        "",
        "## Audit Checklist",
        "",
        "| ID | Category | Status | Finding | Recommended Action |",
        "| --- | --- | --- | --- | --- |",
    ]
    for c in report["checks"]:
        rec = c["recommendation"] or "-"
        lines.append(f"| `{c['id']}` | {c['category']} | **{c['status']}** | {c['detail']} | {rec} |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="EMC, ESD/TVS & IPC-2221B/IEC-60664 voltage clearance auditor.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_aud = sub.add_parser("audit", help="Audit a hardware project for ESD/TVS, flyback, overcurrent & EMI hygiene.")
    p_aud.add_argument("--spec", required=True, help="Path to design_spec.json")
    p_aud.add_argument("--plans", nargs="*", default=[], help="Optional schematic plan JSON files")
    p_aud.add_argument("--bom", help="Optional BOM CSV path")
    p_aud.add_argument("--out-md", help="Write Markdown report to this path")
    p_aud.add_argument("--strict", action="store_true", help="Treat warnings as blocking errors")
    p_aud.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    p_clr = sub.add_parser("clearance", help="Compute IPC-2221B clearance & IEC-60664 creepage for a voltage.")
    p_clr.add_argument("--voltage", type=float, required=True, help="Peak DC or AC voltage difference (V)")
    p_clr.add_argument("--coated", action="store_true", help="External traces with solder mask / conformal coating (B4)")
    p_clr.add_argument("--internal", action="store_true", help="Internal copper layer (B1)")
    p_clr.add_argument("--pollution", type=int, choices=[1, 2, 3], default=2, help="IEC 60664-1 Pollution Degree (default: 2)")
    p_clr.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    args = ap.parse_args()
    if args.cmd == "clearance":
        res = calc_clearance(args.voltage, coated=args.coated, internal=args.internal, pollution=args.pollution)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(
                f"[CLEARANCE] {res['voltagePeakV']} V ({res['layerMode']}, PD{res['pollutionDegree']}): "
                f"IPC-2221B >= {res['recommendedClearanceMm']} mm ({res['recommendedClearanceMil']} mil) | "
                f"IEC-60664 Creepage >= {res['recommendedCreepageMm']} mm ({res['recommendedCreepageMil']} mil)"
            )
            for n in res["notes"]:
                print(f"  [NOTE] {n}")
        return 0

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    plan_paths = [Path(p) for p in args.plans]
    bom_path = Path(args.bom) if args.bom else None
    report = audit_emc_esd(spec, plan_paths, bom_path, strict=args.strict)

    if args.out_md:
        out_p = Path(args.out_md)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(render_markdown(report), encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        s = report["summary"]
        print(
            f"[EMC-ESD] {'FAIL' if not report['ok'] else 'REVIEW' if report['warnings'] else 'PASS'} | "
            f"Passed={s['passed']}/{s['totalChecks']} | Warnings={s['warnings']} | Errors={s['errors']}"
        )
        for c in report["checks"]:
            print(f"  [{c['status']:5s}] {c['id']:11s} {c['detail']}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
