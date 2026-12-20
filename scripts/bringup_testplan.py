#!/usr/bin/env python3
"""
bringup_testplan.py - First-Power-On Lab Bench & Factory QC Test Plan Generator (`eda_skill.py testplan`).

Generates a draft bench checklist from `design_spec.json`. Review thresholds, supply limits
and actual load profiles before applying power.
  - Phase 0: Pre-Power Visual, Polarity & Mechanical Inspection
  - Phase 1: Cold-Board Rail-to-GND Short-Circuit Gate (Power OFF)
  - Phase 2: Estimated input demand and nominal rail windows to review before use
  - Phase 3: Reset, USB/Serial, I2C Expected 7-Bit Address Scan & SPI CS Idle-High Verification
  - Phase 4: Peripheral Functional & 10-Minute Thermal Soak Acceptance
  - Optional CSV (`bench_test_log.csv`) ready for production batch QC logging.

Usage:
  python scripts/bringup_testplan.py --spec design_spec.json --out-md BRINGUP_TEST_PLAN.md --out-csv bench_test_log.csv
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
from pathlib import Path

from bus_addr_audit import audit_buses


def _round_up_50(val: float) -> int:
    return int(math.ceil(max(50.0, val) / 50.0) * 50)


def generate_testplan(spec: dict) -> dict:
    proj = spec.get("project") or {}
    proj_name = proj.get("friendly_name") or proj.get("project_name") or "Hardware Board"
    mech = spec.get("mechanical_and_stackup") or {}
    pb = spec.get("power_budget") or {}
    rails = pb.get("rails") or []
    pins = (spec.get("pin_allocation") or {}).get("pins") or []
    mcu = (spec.get("pin_allocation") or {}).get("mcu") or "MCU"
    mcu_vdd = float((spec.get("pin_allocation") or {}).get("mcu_vdd_v", 3.3))
    blocks = spec.get("functional_blocks") or []

    # Planning estimates, not approved bench limits.
    input_v = 5.0
    if rails:
        root_rails = [r for r in rails if str(r.get("source_rail", "INPUT")).upper() == "INPUT"]
        if root_rails:
            input_v = float(root_rails[0].get("vin_v") or root_rails[0].get("voltage_v") or 5.0)
    sum_typ_ma = sum(float(r.get("typical_ma", 0.0)) for r in rails)
    sum_peak_ma = sum(float(r.get("peak_ma", r.get("typical_ma", 0.0))) for r in rails)
    psu_limit_ma = _round_up_50(max(100.0, sum_typ_ma * 1.5))
    psu_peak_limit_ma = _round_up_50(max(psu_limit_ma, sum_peak_ma * 1.25))

    rows: list[dict] = []
    step_num = 1

    def add_row(phase: str, item: str, tmin: str, tmax: str, unit: str, notes: str, *, zh: str) -> None:
        nonlocal step_num
        rows.append({
            "step_id": f"T{step_num:02d}",
            "phase": phase,
            "item": item,
            "zh": zh,
            "target_min": tmin,
            "target_max": tmax,
            "unit": unit,
            "notes": notes,
        })
        step_num += 1

    # Phase 0: Visual & Mechanical
    add_row(
        "0-Visual",
        f"Board Outline & Polarity Check ({mech.get('width_mm', '?')}x{mech.get('height_mm', '?')} mm, {mech.get('copper_layers', '?')}L)",
        "0",
        "0",
        "defects",
        "Verify IC pin-1 dots, diode cathodes, electrolytic polarity, and no solder bridges on fine-pitch pins.",
        zh=f"板框与极性 · {mech.get('width_mm', '?')} × {mech.get('height_mm', '?')} mm，{mech.get('copper_layers', '?')} 层",
    )

    # Phase 1: Cold-Board Short-Circuit Gate
    for r in rails:
        net = str(r.get("net", "RAIL"))
        add_row(
            "1-ColdCheck",
            f"Resistance-to-GND on rail {net} (Power OFF)",
            "REVIEW",
            "REVIEW",
            "Ohm",
            f"Compare {net} with the verified unpowered load and reference board. Resolve unexpected readings before power.",
            zh=f"{net} 对地电阻（断电）",
        )

    # Phase 2: Current-Limited Power-On
    add_row(
        "2-PowerOn",
        f"Idle Input Current @ {input_v:.1f}V (PSU I_lim = {psu_limit_ma} mA)",
        "1",
        str(int(round(max(20.0, sum_typ_ma * 1.35)))),
        "mA",
        "Confirm input voltage, allowable current and startup requirements from the actual design first.",
        zh=f"静态输入电流 · 输入 {input_v:.1f} V",
    )
    for r in rails:
        net = str(r.get("net", "RAIL"))
        v = float(r.get("voltage_v", 0.0))
        rtype = str(r.get("regulator_type", "DIRECT")).upper()
        tol = 0.05 if rtype == "DIRECT" else 0.03
        vmin = round(v * (1.0 - tol), 2)
        vmax = round(v * (1.0 + tol), 2)
        add_row(
            "2-PowerOn",
            f"Rail Voltage {net} ({r.get('regulator', rtype)})",
            f"{vmin:.2f}",
            f"{vmax:.2f}",
            "V",
            f"Tolerance +/-{int(tol * 100)}% around {v:.2f}V nominal.",
            zh=f"{net} 电压 · {r.get('regulator', rtype)}",
        )

    # Phase 3: Reset, Clocks & Digital Buses
    nrst_pins = [p for p in pins if str(p.get("role", "")).upper() in ("NRST", "RESET", "EN")]
    if nrst_pins:
        p0 = nrst_pins[0]
        add_row(
            "3-Digital",
            f"MCU Reset Pin {p0.get('net', 'NRST')} ({p0.get('mcu_pin', '')}) Idle High",
            f"{mcu_vdd * 0.85:.2f}",
            f"{mcu_vdd * 1.05:.2f}",
            "V",
            ("Check the reset network against the schematic. No reset button is fitted."
             if "buttons" in spec.get("project", {}).get("excluded_features", [])
             else "Verify reset button pulls low to < 0.2V and cleanly rebounds on release."),
            zh=f"复位脚空闲电平 · {p0.get('net', 'NRST')}（{p0.get('mcu_pin', '')}）",
        )

    usb_pins = [p for p in pins if "USB" in str(p.get("bus", "")).upper()]
    if usb_pins and proj.get("usb_mode") != "power_only":
        add_row(
            "3-Digital",
            f"USB Enumeration ({mcu} CDC/JTAG or Bootloader)",
            "1",
            "1",
            "device",
            "Connect USB-C to host PC; verify COM/CDC port enumerates without VBUS droop.",
            zh=f"USB 设备枚举 · {mcu}",
        )

    i2c_buses = sorted({str(p.get("bus")) for p in pins if "I2C" in str(p.get("bus", "")).upper()})
    bus_map = audit_buses(spec)
    detected_i2c = [
        {"bus": d["bus"], "part": d["part"], "address7Bit": d["addr7Hex"], "function": d["model"],
         "source": d["source"], "alternatives": d["altAddrs"]} for d in bus_map["i2cDevices"]
    ] + [
        {"bus": d["bus"], "part": d["part"], "address7Bit": "REVIEW", "function": d["reason"],
         "source": "unverified", "alternatives": []} for d in bus_map["unverifiedDevices"]
    ]
    for bus in i2c_buses:
        bus_pins = [p for p in pins if str(p.get("bus")) == bus]
        pin_desc = ", ".join(f"{p.get('role')}={p.get('mcu_pin')}" for p in bus_pins)
        exp_addrs = ", ".join(f"{d['part']} ({d['address7Bit']})" for d in detected_i2c
                              if d["bus"] == bus.upper()) or "confirm attached devices"
        add_row(
            "3-Digital",
            f"{bus} Idle Pull-Up & Device Scan ({pin_desc})",
            f"{mcu_vdd * 0.85:.2f}",
            f"{mcu_vdd * 1.05:.2f}",
            "V / ACK",
            f"Compare scan with {exp_addrs}. Verify module strapping and all REVIEW entries first.",
            zh=f"{bus} 空闲电压与地址扫描 · {pin_desc}",
        )
        rows[-1]["bus"] = bus.upper()

    spi_cs_pins = [p for p in pins if "SPI" in str(p.get("bus", "")).upper() and "CS" in str(p.get("role", "")).upper()]
    for p in spi_cs_pins:
        add_row(
            "3-Digital",
            f"SPI Chip-Select {p.get('net')} ({p.get('mcu_pin')}) Idle High",
            f"{mcu_vdd * 0.85:.2f}",
            f"{mcu_vdd * 1.05:.2f}",
            "V",
            "Confirm external pull-up holds CS deselected during MCU reset/boot.",
            zh=f"片选空闲电平 · {p.get('net')}（{p.get('mcu_pin')}）",
        )

    # Phase 4: Functional Blocks & Thermal Soak
    for b in blocks:
        bname = str(b.get("name") or "Subsystem")
        if "MCU" in bname.upper():
            continue
        add_row(
            "4-Functional",
            f"Subsystem Smoke Test: {bname} ({b.get('part_model', '')})",
            "PASS",
            "PASS",
            "bool",
            str(b.get("notes", "Verify normal operation under firmware/bringup_smoke."))[:110],
            zh=f"功能检查 · {b.get('part_model') or bname}",
        )

    add_row(
        "4-Thermal",
        f"10-Min Peak Load Thermal Soak (PSU I_lim = {psu_peak_limit_ma} mA)",
        "REVIEW",
        "REVIEW",
        "degC",
        "Use component-specific limits, ambient temperature and thermal design to set acceptance criteria.",
        zh="峰值负载下的温度 · 10 分钟",
    )

    return {
        "ok": bus_map["ok"],
        "project": proj_name,
        "mcu": mcu,
        "benchPsu": {
            "voltageV": input_v,
            "initialCurrentLimitMa": psu_limit_ma,
            "peakTestCurrentLimitMa": psu_peak_limit_ma,
        },
        "detectedI2cDevices": detected_i2c,
        "busFindings": bus_map["errors"] + bus_map["warnings"],
        "totalSteps": len(rows),
        "steps": rows,
    }


def render_markdown(plan: dict) -> str:
    psu = plan["benchPsu"]
    lines = [
        f"# First-Power-On Bring-Up & Factory QC Test Plan — {plan['project']}",
        "",
        f"- **Target MCU**: `{plan['mcu']}`",
        "Draft checklist. Review all limits against actual parts and the load profile before applying power.",
        f"- **Estimated supply settings for review** · `{psu['voltageV']:.1f} V` · initial `{psu['initialCurrentLimitMa']} mA` · peak `{psu['peakTestCurrentLimitMa']} mA`",
        f"- **Total Verification Gates**: `{plan['totalSteps']}` (Complete Phase 1 Cold Check BEFORE applying power!)",
        "",
    ]

    if plan["detectedI2cDevices"]:
        lines.extend([
            "## Expected I2C 7-Bit Device Map",
            "",
            "| Bus | Device | 7-Bit Address | Source | Alternatives | Function |",
            "| --- | --- | --- | --- | --- | --- |",
        ])
        for d in plan["detectedI2cDevices"]:
            lines.append(f"| {d['bus']} | `{d['part']}` | `{d['address7Bit']}` | {d['source']} | "
                         f"{', '.join(d['alternatives']) or '—'} | {d['function']} |")
        lines.append("")
    if plan["busFindings"]:
        lines.extend(["## Review before testing", ""] + [f"- {s}" for s in plan["busFindings"]] + [""])

    lines.extend([
        "## Sequential Lab Bench Verification Checklist",
        "",
        "| ID | Phase | Test Item | Target Min | Target Max | Unit | Measured | Pass/Fail | Procedure / Notes |",
        "| --- | --- | --- | ---: | ---: | --- | --- | --- | --- |",
    ])
    for s in plan["steps"]:
        lines.append(
            f"| `{s['step_id']}` | {s['phase']} | {s['item']} | {s['target_min']} | {s['target_max']} | {s['unit']} | _____ | [ ] | {s['notes']} |"
        )
    lines.append("")
    return "\n".join(lines)


CSV_COLUMNS = ("Step_ID", "Phase", "Test_Item", "Target_Min", "Target_Max", "Unit",
               "Measured_Value", "Pass_Fail", "Technician_Notes")


def render_csv(plan: dict) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(CSV_COLUMNS)
    for s in plan["steps"]:
        writer.writerow([s["step_id"], s["phase"], s["item"], s["target_min"], s["target_max"], s["unit"],
                         "", "", s["notes"]])
    return stream.getvalue().encode("utf-8")


def write_csv(plan: dict, out_csv: Path) -> None:
    contents = render_csv(plan)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("xb") as stream:
        stream.write(contents)


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate a tailored Day-1 lab bench bring-up & factory QC test plan.")
    ap.add_argument("--spec", required=True, help="Path to design_spec.json")
    ap.add_argument("--out-md", help="Output Markdown test plan path (e.g. BRINGUP_TEST_PLAN.md)")
    ap.add_argument("--out-csv", help="Output factory QC CSV sheet path (e.g. bench_test_log.csv)")
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    plan = generate_testplan(spec)

    try:
        paths = [Path(p).resolve() for p in (args.spec, args.out_md, args.out_csv) if p]
        if len(set(paths)) != len(paths):
            raise ValueError("Choose separate files for the specification, test plan and readings")
        if args.out_csv:
            csv_path = Path(args.out_csv)
            if csv_path.exists() or csv_path.is_symlink():
                if csv_path.is_symlink() or csv_path.read_bytes() != render_csv(plan):
                    raise ValueError("Existing worksheet differs. Use a new --out-csv to preserve measurements")
            else:
                write_csv(plan, csv_path)
        if args.out_md:
            p = Path(args.out_md)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(render_markdown(plan), encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) if args.json else f"[FAIL] {exc}")
        return 1

    if args.json:
        print(json.dumps(plan, indent=2, ensure_ascii=False))
    else:
        for finding in plan["busFindings"]:
            print(f"[REVIEW] {finding}")
        psu = plan["benchPsu"]
        print(
            f"[TESTPLAN] Generated {plan['totalSteps']} verification steps for '{plan['project']}' "
            f"(PSU: {psu['voltageV']:.1f}V / {psu['initialCurrentLimitMa']}mA init limit)"
        )
        if args.out_md:
            print(f"  -> Markdown: {args.out_md}")
        if args.out_csv:
            print(f"  -> QC CSV  : {args.out_csv}")
    return 0 if plan["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
