#!/usr/bin/env python3
"""
compliance_audit.py - Regulatory, Environmental & Shipping Compliance Pre-Checker (`eda_skill.py compliance`).

Screens `design_spec.json` early for commercial regulatory & logistics blockers:
  1. RoHS 3 / Lead-Free Finish : Flags leaded HASL (`HASL (with lead)`) as non-compliant for EU/US sales
  2. FCC Part 15 / CE RED RF   : Identifies pre-certified wireless modules (`ESP32-WROOM`, `nRF52840`, etc.)
                                 vs custom chip-down RF requiring full intentional-radiator lab testing
  3. UN38.3 / IEC 62133 LiPo   : Flags lithium-ion/LiPo battery designs needing MSDS, UN38.3 air-shipping
                                 test summary, PCM protection, and JEITA thermal charging safeguards
  4. LVD / SELV Safety Boundary: Flags operating voltages > 60V DC / 42.4V peak requiring UL/IEC-62368
                                 reinforced isolation, creepage slots, and HV silkscreen warnings
  5. WEEE & USB-IF Markings    : Emits silkscreen/label checklist (RoHS, WEEE bin, FCC ID, Revision)

Usage:
  python scripts/compliance_audit.py --spec design_spec.json --out-md COMPLIANCE_PRECHECK.md [--strict-rohs]
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def audit_compliance(spec: dict, strict_rohs: bool = False) -> dict:
    proj = spec.get("project") or {}
    name = proj.get("friendly_name") or proj.get("project_name") or "Hardware Board"
    mech = spec.get("mechanical_and_stackup") or {}
    finish = str(mech.get("surface_finish") or "Lead-Free HASL")
    pb = spec.get("power_budget") or {}
    rails = pb.get("rails") or []
    max_v = max([float(r.get("voltage_v", 0.0)) for r in rails] + [5.0])
    corpus = json.dumps(spec, ensure_ascii=False).upper()

    checks: list[dict] = []
    errors: list[str] = []
    warnings: list[str] = []

    def add(cid: str, domain: str, status: str, detail: str, action: str) -> None:
        checks.append({"id": cid, "domain": domain, "status": status, "detail": detail, "action": action})
        if status == "ERROR":
            errors.append(f"[{cid}] {detail}")
        elif status == "WARN":
            warnings.append(f"[{cid}] {detail}")

    # 1. RoHS 3 / Lead-Free Surface Finish
    is_leaded = bool(re.search(r"WITH LEAD|LEADED|SNPB|63/37", finish, re.I)) and not re.search(r"LEAD.?FREE|ENIG|OSP|IMMERSION", finish, re.I)
    if is_leaded:
        add(
            "ROHS-FINISH",
            "RoHS 3 (EU 2015/863)",
            "ERROR" if strict_rohs else "WARN",
            f"Leaded PCB surface finish '{finish}' violates RoHS 3 Pb < 1000 ppm limit.",
            "Switch to Lead-Free HASL or ENIG and specify RoHS lead-free solder paste (SAC305) at SMT assembly.",
        )
    else:
        add(
            "ROHS-FINISH",
            "RoHS 3 (EU 2015/863)",
            "PASS",
            f"Surface finish '{finish}' is RoHS 3 / Lead-Free compatible.",
            "Confirm SAC305 lead-free reflow profile and RoHS-compliant BOM parts at order.",
        )

    # 2. FCC / CE RED Wireless Modular Certification
    has_precert_mod = bool(re.search(r"WROOM|WROVER|ESP32-S3-MINI|ESP32-C3-MINI|MDBT50Q|RAK3172", corpus))
    has_wireless = has_precert_mod or bool(re.search(r"WIFI|WI-FI|BLE|BLUETOOTH|LORA|ZIGBEE|2\.4GHZ|SX126|NRF52", corpus))
    if has_precert_mod:
        add(
            "RF-MODULAR",
            "FCC Part 15C / CE RED",
            "PASS",
            "Pre-certified wireless module detected — eligible for modular approval shortcut (unintentional radiator Class B scan).",
            "Print 'Contains FCC ID: ...' on enclosure label, preserve full antenna keepout, and keep firmware within certified TX power.",
        )
    elif has_wireless:
        add(
            "RF-CUSTOM",
            "FCC Part 15C / CE RED",
            "WARN",
            "Chip-down / non-modular wireless RF detected — requires full intentional-radiator accredited RF lab certification.",
            "Budget $8k-$15k for FCC/CE RED RF testing or swap to a pre-certified shielded module (e.g. ESP32-S3-WROOM-1).",
        )
    else:
        add(
            "EMC-CLASSB",
            "FCC Part 15B / CE EMC",
            "PASS",
            "Non-wireless digital hardware — subject only to unintentional-radiator conducted/radiated emissions (Class B).",
            "Maintain unbroken 4L GND plane and USB/IO ESD protection.",
        )

    # 3. UN38.3 & IEC 62133 Lithium Battery Safety
    has_lipo = bool(re.search(r"LIPO|LI-PO|LI-ION|18650|TP4056|BQ25|BATTERY|锂电", corpus))
    if has_lipo:
        add(
            "BATT-UN383",
            "UN38.3 / IEC 62133",
            "WARN",
            "Lithium battery subsystem detected — air transport requires UN38.3 test summary & pack-level PCM/NTC safety.",
            "Source UL1642/IEC62133-certified cells with built-in protection circuit (PCM), keep charge <= 0.5C, and obtain vendor UN38.3 MSDS.",
        )

    # 4. LVD / SELV Voltage Safety Boundary
    if max_v > 60.0:
        add(
            "SAFE-LVD",
            "IEC 62368-1 / UL / LVD",
            "ERROR" if strict_rohs else "WARN",
            f"Declared rail {max_v:.1f} V exceeds 60 V DC SELV safe touch boundary!",
            "Enforce reinforced insulation creepage/clearance (`eda_skill.py emc-audit clearance`), air slots, and certified enclosure interlock.",
        )
    else:
        add(
            "SAFE-SELV",
            "IEC 62368-1 / SELV",
            "PASS",
            f"Max declared voltage ({max_v:.1f} V) stays strictly within <= 60 V DC SELV safe low-voltage domain.",
            "Power via UL/CE-certified external USB-C / DC adapter.",
        )

    return {
        "ok": len(errors) == 0,
        "project": name,
        "maxVoltageV": max_v,
        "surfaceFinish": finish,
        "hasWireless": has_wireless,
        "hasLithiumBattery": has_lipo,
        "summary": {
            "totalChecks": len(checks),
            "passed": sum(1 for c in checks if c["status"] == "PASS"),
            "warnings": len(warnings),
            "errors": len(errors),
        },
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }


def render_markdown(res: dict) -> str:
    s = res["summary"]
    lines = [
        f"# Regulatory, Environmental & Shipping Compliance Pre-Check — {res['project']}",
        "",
        f"- **Pre-Check Status**: **{'PASS' if res['ok'] else 'FAIL'}** (Passed: {s['passed']}/{s['totalChecks']}, Advisories/Warnings: {s['warnings']}, Blockers: {s['errors']})",
        f"- **Surface Finish**: `{res['surfaceFinish']}` | **Max Voltage**: `{res['maxVoltageV']} V` | **Wireless**: `{res['hasWireless']}` | **Lithium Battery**: `{res['hasLithiumBattery']}`",
        "",
        "## Compliance Matrix",
        "",
        "| ID | Standard / Domain | Status | Assessment | Required Action |",
        "| --- | --- | :---: | --- | --- |",
    ]
    for c in res["checks"]:
        lines.append(f"| `{c['id']}` | {c['domain']} | **{c['status']}** | {c['detail']} | {c['action']} |")
    lines.extend([
        "",
        "## Silkscreen & Enclosure Labeling Checklist",
        "",
        "- [ ] Board Name, Hardware Revision (`Rev X.Y`), and Manufacturing Date Code on PCB silkscreen",
        "- [ ] Lead-Free / `RoHS` symbol & WEEE crossed-out wheeled bin on product label (EU market)",
        "- [ ] `Contains FCC ID` / CE mark on outer enclosure (if wireless module populated)",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Pre-check hardware design for RoHS 3, FCC/CE RED, UN38.3 LiPo & SELV/LVD compliance.")
    ap.add_argument("--spec", type=Path, required=True, help="Path to design_spec.json")
    ap.add_argument("--strict-rohs", action="store_true", help="Fail with exit 1 on leaded HASL or >60V HV without isolation")
    ap.add_argument("--out-md", type=Path, help="Output COMPLIANCE_PRECHECK.md path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    res = audit_compliance(spec, strict_rohs=args.strict_rohs)

    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_markdown(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        s = res["summary"]
        print(
            f"[COMPLIANCE] {'PASS' if res['ok'] else 'FAIL'} | {res['project']} "
            f"| Passed={s['passed']}/{s['totalChecks']} | Warnings={s['warnings']} | Errors={s['errors']}"
        )
        for c in res["checks"]:
            print(f"  [{c['status']:5s}] {c['id']:11s} {c['detail']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
