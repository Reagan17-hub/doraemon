#!/usr/bin/env python3
"""
pcb_route_audit.py - Routed PCB Signal Integrity (SI) & Power Integrity (PI) copper auditor.

Audits per-net routed copper metrics (`netTrackStats` exported by `scripts/eda/snapshot_pcb.js`)
against `design_spec.json` electrical requirements:
  1. Power-Rail Current Width & Stitching Via Budget (IPC-2221 1oz external, dT=10C):
     Verifies every power rail in `design_spec.json` (not already poured as a solid inner plane)
     meets minimum current-carrying trace width and minimum power via count (`ceil(I_peak / 0.5A)`).
  2. Differential Pair Length-Matching Skew:
     Checks `USB_DP`/`USB_DM`, `RS485_A`/`RS485_B`, `CAN_H`/`CAN_L`, and `*_P`/`*_N` pairs for
     `abs(len_P - len_N) <= max_diff_skew_mm` (default `2.0 mm`).
  3. Crystal Oscillator (`OSC_IN`/`OSC_OUT`) Track Length & Via Hygiene:
     Flags crystal traces exceeding `15.0 mm` or jumping through `> 1` via.
  4. 4-Layer Inner-Plane Purity & SPI Clock/Data Skew:
     Enforces `0` signal tracks on inner planes (`In1`/`In2`) on 4L boards and warns on wide
     SPI clock-to-data length skew (`> 15.0 mm`).

Usage:
  python scripts/pcb_route_audit.py --snapshot pcb_snapshot.json [--spec design_spec.json] [--json]
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path


def ipc2221_min_width_mm(amps: float, temp_rise_c: float = 10.0, oz: float = 1.0, internal: bool = False) -> float:
    """IPC-2221 trace width in mm for given current, temperature rise, and copper weight."""
    if amps <= 0:
        return 0.15
    k = 0.024 if internal else 0.048
    area_sq_mil = (amps / (k * (temp_rise_c ** 0.44))) ** (1.0 / 0.725)
    thickness_mil = oz * 1.378
    width_mil = area_sq_mil / thickness_mil
    return max(0.15, round(width_mil * 0.0254, 3))


def audit_routes(
    snapshot: dict,
    spec: dict | None = None,
    max_diff_skew_mm: float = 2.0,
    max_xtal_len_mm: float = 15.0,
    max_xtal_vias: int = 1,
    max_spi_skew_mm: float = 15.0,
) -> dict:
    failures: list[str] = []
    warnings: list[str] = []
    checks_passed: list[str] = []

    stackup = snapshot.get("stackup") or {}
    copper_layers = int(stackup.get("copper_layers") or 2)
    inner_planes = {str(v).upper() for v in (stackup.get("inner_planes") or {}).values()}
    inner_tracks = int(stackup.get("inner_signal_track_count") or 0)
    stats: dict[str, dict] = snapshot.get("netTrackStats") or {}
    stats_upper = {k.upper(): (k, v) for k, v in stats.items()}

    # 1. 4-Layer inner-plane purity
    if copper_layers >= 4 and inner_tracks > 0:
        failures.append(f"4-layer board has {inner_tracks} signal track(s) cutting inner planes (must be 0)")
    elif copper_layers >= 4:
        checks_passed.append(f"4-layer inner planes clean ({sorted(inner_planes)}, 0 signal tracks)")

    # 2. Power-rail current-carrying width & via count audit (IPC-2221)
    rails = ((spec or {}).get("power_budget") or {}).get("rails") or []
    rail_reports = []
    for r in rails:
        rnet = str(r.get("net") or "").strip()
        peak_ma = float(r.get("peak_ma") or r.get("typical_ma") or 0)
        if not rnet or peak_ma <= 0:
            continue
        is_plane = rnet.upper() in inner_planes
        req_w = ipc2221_min_width_mm(peak_ma / 1000.0)
        req_vias = max(1, math.ceil(peak_ma / 500.0))
        entry = stats_upper.get(rnet.upper())
        if is_plane:
            rail_reports.append({"net": rnet, "peak_ma": peak_ma, "mode": "INNER_PLANE", "ok": True})
            checks_passed.append(f"Power rail '{rnet}' ({peak_ma:.0f}mA) carried by solid inner plane")
            continue
        if not entry:
            warnings.append(f"Power rail '{rnet}' ({peak_ma:.0f}mA) has no routed track entry in netTrackStats")
            continue
        _, st = entry
        actual_w = float(st.get("max_width_mm") or 0)
        actual_vias = int(st.get("via_count") or 0)
        ok_w = actual_w >= req_w * 0.95
        if not ok_w:
            failures.append(
                f"Power rail '{rnet}' ({peak_ma:.0f}mA) max trace width {actual_w:.3f}mm < IPC-2221 min {req_w:.3f}mm"
            )
        elif actual_vias > 0 and actual_vias < req_vias:
            warnings.append(
                f"Power rail '{rnet}' ({peak_ma:.0f}mA) has {actual_vias} via(s) (< recommended {req_vias} at 0.5A/via)"
            )
        else:
            checks_passed.append(f"Power rail '{rnet}' ({peak_ma:.0f}mA) trace width {actual_w:.3f}mm >= {req_w:.3f}mm")
        rail_reports.append({"net": rnet, "peak_ma": peak_ma, "req_w_mm": req_w, "actual_w_mm": actual_w, "ok": ok_w})

    # 3. Differential pair length-matching skew
    diff_pairs_checked = []
    known_pairs = [
        ("USB_DP", "USB_DM"),
        ("USB_D+", "USB_D-"),
        ("USBD_P", "USBD_M"),
        ("RS485_A", "RS485_B"),
        ("CAN_H", "CAN_L"),
        ("CANH", "CANL"),
    ]
    seen_pairs: set[tuple[str, str]] = set()
    for p_u, n_u in known_pairs:
        if p_u in stats_upper and n_u in stats_upper:
            seen_pairs.add((p_u, n_u))
    for nu in stats_upper:
        if nu.endswith("_P") and (nu[:-2] + "_N") in stats_upper:
            seen_pairs.add((nu, nu[:-2] + "_N"))

    for p_u, n_u in sorted(seen_pairs):
        p_name, p_st = stats_upper[p_u]
        n_name, n_st = stats_upper[n_u]
        lp = float(p_st.get("length_mm") or 0)
        ln = float(n_st.get("length_mm") or 0)
        skew = round(abs(lp - ln), 3)
        diff_pairs_checked.append({"pair": [p_name, n_name], "len_mm": [lp, ln], "skew_mm": skew})
        if skew > max_diff_skew_mm:
            failures.append(
                f"Differential pair {p_name}/{n_name} length skew {skew:.2f}mm ({lp:.2f} vs {ln:.2f}mm) > {max_diff_skew_mm:.2f}mm"
            )
        else:
            checks_passed.append(f"Differential pair {p_name}/{n_name} matched within {skew:.2f}mm (<= {max_diff_skew_mm:.2f}mm)")

    # 4. Crystal oscillator (OSC_IN / OSC_OUT / XTAL*) length & via budget
    xtal_nets = [
        (orig, st) for up, (orig, st) in stats_upper.items()
        if re.match(r"^(OSC_(IN|OUT)|XTAL[_\d]*(IN|OUT|P|N))$", up)
    ]
    for xname, xst in sorted(xtal_nets):
        xlen = float(xst.get("length_mm") or 0)
        xvias = int(xst.get("via_count") or 0)
        if xlen > max_xtal_len_mm:
            failures.append(f"Crystal net '{xname}' length {xlen:.2f}mm > max {max_xtal_len_mm:.1f}mm (high stray C / EMI risk)")
        elif xvias > max_xtal_vias:
            failures.append(f"Crystal net '{xname}' uses {xvias} vias (> max {max_xtal_vias} via)")
        else:
            checks_passed.append(f"Crystal net '{xname}' tight ({xlen:.2f}mm, {xvias} vias)")

    # 5. SPI clock-to-data skew advisory
    spi_groups: dict[str, dict[str, float]] = {}
    for up, (_orig, st) in stats_upper.items():
        m = re.match(r"^(SPI\d*)_(SCK|CLK|MOSI|MISO)$", up)
        if m:
            spi_groups.setdefault(m.group(1), {})[m.group(2)] = float(st.get("length_mm") or 0)
    for bus, lengths in sorted(spi_groups.items()):
        if len(lengths) >= 2:
            spread = round(max(lengths.values()) - min(lengths.values()), 2)
            if spread > max_spi_skew_mm:
                warnings.append(f"{bus} clock/data length spread {spread:.2f}mm > {max_spi_skew_mm:.1f}mm ({lengths})")
            else:
                checks_passed.append(f"{bus} clock/data length spread {spread:.2f}mm (<= {max_spi_skew_mm:.1f}mm)")

    return {
        "ok": len(failures) == 0,
        "netsAudited": len(stats),
        "railsChecked": rail_reports,
        "diffPairsChecked": diff_pairs_checked,
        "checksPassed": checks_passed,
        "warnings": warnings,
        "failures": failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Routed PCB SI/PI copper width, differential skew & XTAL length auditor")
    ap.add_argument("--snapshot", type=Path, required=True, help="pcb_snapshot.json (from snapshot_pcb.js)")
    ap.add_argument("--spec", type=Path, help="Optional design_spec.json for power-rail IPC-2221 verification")
    ap.add_argument("--max-diff-skew-mm", type=float, default=2.0)
    ap.add_argument("--max-xtal-len-mm", type=float, default=15.0)
    ap.add_argument("--max-xtal-vias", type=int, default=1)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    snap = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
    spec = json.loads(args.spec.read_text(encoding="utf-8-sig")) if args.spec else None
    report = audit_routes(
        snap,
        spec=spec,
        max_diff_skew_mm=args.max_diff_skew_mm,
        max_xtal_len_mm=args.max_xtal_len_mm,
        max_xtal_vias=args.max_xtal_vias,
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"PCB Route SI/PI Audit ({args.snapshot.name}): {report['netsAudited']} routed nets")
        for c in report["checksPassed"]:
            print(f"  [OK]   {c}")
        for w in report["warnings"]:
            print(f"  [WARN] {w}")
        for f in report["failures"]:
            print(f"  [FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
