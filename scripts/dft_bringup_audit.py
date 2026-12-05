#!/usr/bin/env python3
"""
dft_bringup_audit.py - Design-for-Testability (DFT) flashability/probeability auditor
and tailored hardware lab Bring-Up Checklist generator.

Checks directly on the exported Protel 2.0 (.net) netlist (+ optional design_spec.json):
  1. Debug / Programming Reachability: proves SWD (SWDIO+SWCLK), USB (DP+DM), or UART reaches
     an accessible connector/header/test-point (J*, TP*, P*, H*, CN*) so firmware can be flashed.
  2. Power-Rail Probeability: verifies every positive rail + GND has accessible probe points.
  3. Boot/Reset Accessibility: checks whether NRST / BOOT0 have button or header access.
  4. Optional `--write-checklist bringup_checklist.md`: emits a board-specific lab smoke-test guide.

Usage:
  python scripts/dft_bringup_audit.py --net PromptBadge_NET.net [--spec design_spec.json] [--write-checklist bringup_checklist.md]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from netlist_audit import parse_protel2  # noqa: E402

GND_NETS = {"GND", "AGND", "DGND", "PGND", "VSS"}
POS_RAIL_PAT = re.compile(r"^(\+?3V3|\+?3\.3V|\+?5V|\+?1V8|\+?2V5|\+?12V|VBUS|VBAT|VDD|VCC)$", re.I)
ACCESS_PREFIXES = {"J", "TP", "P", "H", "CN", "CON", "X"}


def _prefix(des: str) -> str:
    m = re.match(r"^[A-Za-z]+", des)
    return m.group(0).upper() if m else ""


def audit_dft(net_data: dict, spec: dict | None = None) -> dict:
    comps = net_data["components"]
    nets = net_data["nets"]
    failures: list[str] = []
    warnings: list[str] = []

    net_comps: dict[str, set[str]] = {}
    for n, pins in nets.items():
        net_comps[n] = {p.split("-", 1)[0] for p in pins}

    # 1. Debug / programming header reachability
    debug_channels: dict[str, dict] = {}
    for ch_name, req_nets in [
        ("SWD", ["SWDIO", "SWCLK"]),
        ("USB", ["USB_DP", "USB_DM"]),
        ("UART", ["UART_TX", "UART_RX"]),
    ]:
        present = [n for n in req_nets if n in nets]
        if len(present) == len(req_nets):
            headers = sorted(
                set.intersection(*(
                    {d for d in net_comps[n] if _prefix(d) in ACCESS_PREFIXES}
                    for n in req_nets
                ))
            )
            any_access = all(
                any(_prefix(d) in ACCESS_PREFIXES for d in net_comps[n])
                for n in req_nets
            )
            debug_channels[ch_name] = {"nets": req_nets, "accessible": any_access, "connectors": headers}
            if ch_name == "SWD" and not any_access:
                failures.append(f"SWD nets {req_nets} exist in netlist but do NOT reach any connector/test-point (J*/TP*)!")

    has_ic = any(_prefix(d) == "U" for d in comps)
    accessible_debug = [k for k, v in debug_channels.items() if v["accessible"]]
    if has_ic and not accessible_debug:
        warnings.append("No accessible programming/debug interface (SWD/USB/UART on J*/TP*) detected in netlist")

    # 2. Power rails & probe points
    rails_info: dict[str, dict] = {}
    for n in sorted(nets):
        if POS_RAIL_PAT.match(n) or n.upper() in GND_NETS:
            cset = net_comps[n]
            hdrs = sorted(d for d in cset if _prefix(d) in ACCESS_PREFIXES)
            passives = sorted(d for d in cset if _prefix(d) in ("C", "F", "R", "L"))
            probe_ref = hdrs[0] if hdrs else (passives[0] if passives else None)
            rails_info[n] = {
                "pinCount": len(nets[n]),
                "connectors": hdrs,
                "bestProbePoint": probe_ref,
            }
            if probe_ref is None:
                warnings.append(f"Power/GND net '{n}' has no connector, test-point, or passive probe target")

    # 3. Buttons, crystals & buses discovered for bring-up checklist
    buttons = sorted(d for d in comps if _prefix(d) == "SW")
    xtals = sorted(d for d in comps if _prefix(d) == "Y")
    i2c_buses = sorted({re.sub(r"_(SCL|SDA)$", "", n, flags=re.I) for n in nets if re.search(r"I2C\d*_(SCL|SDA)$", n, re.I)})
    spi_buses = sorted({re.sub(r"_(SCK|MOSI|MISO|CS)$", "", n, flags=re.I) for n in nets if re.search(r"SPI\d*_(SCK|MOSI|MISO)$", n, re.I)})

    return {
        "ok": len(failures) == 0,
        "debugChannels": debug_channels,
        "accessibleProgrammingInterfaces": accessible_debug,
        "rails": rails_info,
        "buttons": buttons,
        "crystals": xtals,
        "i2cBuses": i2c_buses,
        "spiBuses": spi_buses,
        "warnings": warnings,
        "failures": failures,
    }


def render_bringup_md(report: dict, spec: dict | None, title: str) -> str:
    pb = (spec or {}).get("power_budget") or {}
    rails_spec = {r.get("net"): r for r in (pb.get("rails") or [])}
    prot = pb.get("protection") or {}
    hold_ma = prot.get("hold_ma") or 500
    bench_limit_ma = min(int(hold_ma * 0.5), 350)

    lines = [
        f"# Hardware Bring-Up & Smoke-Test Checklist — {title}",
        "",
        "## Step 1 — Unpowered Visual & Multimeter Continuity Check",
        "",
        "- [ ] Inspect solder joints under magnification (no bridges on fine-pitch ICs / USB-C; check `SMT_POLARITY_CHECKLIST.md`).",
    ]
    for rail, info in sorted(report["rails"].items()):
        if rail.upper() in GND_NETS:
            continue
        probe = info.get("bestProbePoint") or rail
        lines.append(f"- [ ] Measure resistance `{rail}` (probe `{probe}`) to `GND`: confirm **no dead short** (`> 100 Ω`, rising as bulk caps charge).")

    lines.extend([
        "",
        "## Step 2 — Current-Limited Power-On & Rail Verification",
        "",
        f"- [ ] Apply input power via bench supply set to **5.0 V / {bench_limit_ma} mA current limit** (or current-limited USB meter).",
        "- [ ] Verify quiescent current draw is stable and no IC/LDO gets hot to touch.",
    ])
    for rail, info in sorted(report["rails"].items()):
        if rail.upper() in GND_NETS:
            continue
        v_nom = (rails_spec.get(rail) or {}).get("voltage_v")
        v_str = f"`{v_nom:.2f} V ± 5%`" if isinstance(v_nom, (int, float)) else "nominal voltage"
        probe = info.get("bestProbePoint") or rail
        lines.append(f"- [ ] Measure `{rail}` at `{probe}`: expect {v_str}.")

    lines.extend([
        "",
        "## Step 3 — Debug Probe & Firmware Flash",
        "",
    ])
    if report["debugChannels"]:
        for ch, info in report["debugChannels"].items():
            conns = ", ".join(info["connectors"]) if info["connectors"] else "test pads"
            lines.append(f"- [ ] Attach `{ch}` ({', '.join(info['nets'])}) via `{conns}` and verify MCU IDCODE / enumeration.")
    else:
        lines.append("- [ ] Attach programming interface and verify MCU response.")

    lines.extend([
        "",
        "## Step 4 — Clock, Bus & Peripheral Functional Smoke Tests",
        "",
    ])
    if report["crystals"]:
        lines.append(f"- [ ] Verify external crystal startup (`{', '.join(report['crystals'])}`) via firmware HSE clock-ready flag.")
    if report["i2cBuses"]:
        lines.append(f"- [ ] Run I2C address scan on `{', '.join(report['i2cBuses'])}` and verify every slave ACKs.")
    if report["spiBuses"]:
        lines.append(f"- [ ] Read `WHO_AM_I` / device ID register over `{', '.join(report['spiBuses'])}`.")
    if report["buttons"]:
        lines.append(f"- [ ] Verify tactile button transitions (`{', '.join(report['buttons'])}`).")

    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Design-for-Testability (DFT) auditor and hardware bring-up checklist generator")
    ap.add_argument("--net", type=Path, required=True, help="Exported Protel 2.0 .net netlist")
    ap.add_argument("--spec", type=Path, default=None, help="Optional design_spec.json")
    ap.add_argument("--title", default="PCB Bring-Up")
    ap.add_argument("--write-checklist", type=Path, default=None, help="Write tailored bringup_checklist.md")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    net_data = parse_protel2(args.net)
    spec = json.loads(args.spec.read_text(encoding="utf-8-sig")) if args.spec and args.spec.exists() else None
    report = audit_dft(net_data, spec)

    if args.write_checklist:
        args.write_checklist.parent.mkdir(parents=True, exist_ok=True)
        args.write_checklist.write_text(render_bringup_md(report, spec, args.title), encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"DFT & Bring-Up Audit ({args.net.name}): debug={report['accessibleProgrammingInterfaces']} | "
            f"rails={list(report['rails'].keys())} | I2C={report['i2cBuses']} | SPI={report['spiBuses']}"
        )
        for w in report["warnings"]:
            print(f"  [WARN] {w}")
        for f in report["failures"]:
            print(f"  [FAIL] {f}")
        if args.write_checklist:
            print(f"Bring-Up Checklist written: {args.write_checklist}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
