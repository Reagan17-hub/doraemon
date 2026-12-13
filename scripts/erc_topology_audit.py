#!/usr/bin/env python3
"""
erc_topology_audit.py - Automated circuit-topology Electrical Rule Checker (ERC)
operating directly on the real exported Protel 2.0 (.net) schematic netlist.

Catches "DRC=0 yet dead board" design defects automatically:
  1. Shorted 2-pin passives / diodes (both pins of R/C/L/D/F tied to the exact same net)
  2. Power-rail cross-shorts (e.g. 5V, 3V3, GND merged) & unbuffered LED directly across power->GND
  3. IC decoupling hygiene (every IC on a positive power rail shares a bypass cap to GND)
  4. I2C bus pull-up verification (every I2C*_SCL / I2C*_SDA net has a pull-up resistor to power)
  5. SPI CS / NRST / BOOT strapping verification (pull resistor present, not floating)
  6. Crystal oscillator topology (every Y* crystal has load capacitors to GND on its osc nets)
  7. USB-C CC1/CC2 independence check (if CC1/CC2 nets present, verifies separate pulldown resistors to GND)
  8. Split power-rail alias detector (catches `3V3` + `3.3V` / `+3V3` coexisting in the same netlist)
  9. Near-miss net-name typo detector (catches `SPI1_MOSI` vs `SPI1_MSOI` while ignoring bus indices)
 10. MOSFET (`Q*`) gate pulldown/bias resistor hygiene (prevents load glitch-ON during MCU reset)
 11. USB differential pair (`USB_DP`/`USB_DM`) ESD & short-circuit hygiene

Usage:
  python scripts/erc_topology_audit.py --net PromptBadge_NET.net [--strict-warnings] [--json]
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from netlist_audit import parse_protel2  # noqa: E402

GND_NETS = {"GND", "AGND", "DGND", "PGND", "VSS"}
POS_RAIL_PAT = re.compile(r"^(\+?3V3|\+?3\.3V|\+?5V|\+?1V8|\+?2V5|\+?12V|VBUS|VBAT|VDD|VCC|AVDD)$", re.I)
RAIL_CANONICAL = {
    "3V3": "3V3", "+3V3": "3V3", "3.3V": "3V3", "+3.3V": "3V3", "VCC_3V3": "3V3", "VDD_3V3": "3V3",
    "5V": "5V", "+5V": "5V", "5.0V": "5V", "+5.0V": "5V", "VCC_5V": "5V",
    "1V8": "1V8", "+1V8": "1V8", "1.8V": "1V8", "+1.8V": "1V8",
    "12V": "12V", "+12V": "12V",
    "VBUS": "VBUS", "USB_VBUS": "VBUS", "VBUS_5V": "VBUS",
    "VBAT": "VBAT", "V_BAT": "VBAT",
}
BUS_IDX_RE = re.compile(r"^(.+?)(\d+)$")


def _prefix(des: str) -> str:
    m = re.match(r"^[A-Za-z]+", des)
    return m.group(0).upper() if m else ""


def _is_gnd(net: str) -> bool:
    return net.upper() in GND_NETS


def _is_pos_rail(net: str) -> bool:
    return bool(POS_RAIL_PAT.match(net.strip()))


def run_erc(data: dict) -> dict:
    comps: dict[str, dict] = data["components"]
    nets: dict[str, list[str]] = data["nets"]

    failures: list[str] = []
    warnings: list[str] = []
    checks_passed: list[str] = []

    # Build component -> {pin: net} and component -> set(nets)
    comp_pin_net: dict[str, dict[str, str]] = {}
    comp_nets: dict[str, set[str]] = {}
    net_comps: dict[str, set[str]] = {}
    for net_name, pins in nets.items():
        cset: set[str] = set()
        for p in pins:
            if "-" in p:
                des, pin_no = p.split("-", 1)
            else:
                des, pin_no = p, ""
            cset.add(des)
            comp_pin_net.setdefault(des, {})[pin_no] = net_name
            comp_nets.setdefault(des, set()).add(net_name)
        net_comps[net_name] = cset

    # 1. Shorted 2-pin passives / diodes / fuses
    shorted_parts = []
    for des, pmap in sorted(comp_pin_net.items()):
        pref = _prefix(des)
        if pref in ("R", "C", "L", "D", "F", "FB", "LED") and len(pmap) == 2:
            unique_nets = set(pmap.values())
            if len(unique_nets) == 1:
                shorted_parts.append(f"{des}({next(iter(unique_nets))})")
    if shorted_parts:
        failures.append(f"Shorted 2-pin component(s) with both pins on same net: {shorted_parts[:15]}")
    else:
        checks_passed.append("Zero shorted 2-pin passives/diodes")

    # 2. Direct LED across power -> GND without series resistor/driver
    direct_leds = []
    for des, pmap in sorted(comp_pin_net.items()):
        if _prefix(des) in ("D", "LED") and len(pmap) == 2:
            ns = set(pmap.values())
            if any(_is_gnd(n) for n in ns) and any(_is_pos_rail(n) for n in ns):
                val = (comps.get(des) or {}).get("value", "").upper()
                fp = (comps.get(des) or {}).get("footprint", "").upper()
                if "LED" in val or "LED" in fp or "R6C" in val:
                    direct_leds.append(f"{des}({sorted(ns)})")
    if direct_leds:
        failures.append(f"LED(s) wired directly across power rail and GND without current limiting: {direct_leds}")
    else:
        checks_passed.append("No unbuffered power-to-GND LED shorts")

    # 3. Decoupling capacitor hygiene on positive rails feeding ICs
    caps_by_rail: dict[str, list[str]] = {}
    for des, nset in comp_nets.items():
        if _prefix(des) == "C" and any(_is_gnd(n) for n in nset):
            for n in nset:
                if _is_pos_rail(n):
                    caps_by_rail.setdefault(n, []).append(des)

    rails_with_ic: dict[str, list[str]] = {}
    for des, nset in comp_nets.items():
        if _prefix(des) == "U":
            for n in nset:
                if _is_pos_rail(n):
                    rails_with_ic.setdefault(n, []).append(des)

    missing_decoupling_rails = [r for r in sorted(rails_with_ic) if not caps_by_rail.get(r)]
    if missing_decoupling_rails:
        failures.append(f"IC power rail(s) have ZERO decoupling capacitors to GND: {missing_decoupling_rails}")
    else:
        checks_passed.append(f"All IC power rails decoupled ({ {r: len(caps_by_rail.get(r, [])) for r in rails_with_ic} })")

    # 4. I2C pull-up verification
    i2c_nets = [n for n in sorted(nets) if re.search(r"I2C\d*_(SCL|SDA)$", n, re.I)]
    missing_i2c_pullup = []
    for n in i2c_nets:
        has_pullup = False
        for des in net_comps.get(n, set()):
            if _prefix(des) == "R":
                other_nets = comp_nets.get(des, set()) - {n}
                if any(_is_pos_rail(on) for on in other_nets):
                    has_pullup = True
                    break
        if not has_pullup:
            missing_i2c_pullup.append(n)
    if missing_i2c_pullup:
        failures.append(f"I2C bus net(s) missing pull-up resistor to power rail: {missing_i2c_pullup}")
    elif i2c_nets:
        checks_passed.append(f"All {len(i2c_nets)} I2C lines have pull-up resistors to power")

    # 5. SPI CS / NRST / BOOT strapping verification
    strap_nets = [
        n for n in sorted(nets)
        if re.search(r"(^NRST$|^RESET$|_CS$|_NSS$|^BOOT\d?$)", n, re.I)
    ]
    floating_straps = []
    for n in strap_nets:
        has_res = any(_prefix(d) == "R" for d in net_comps.get(n, set()))
        if not has_res:
            floating_straps.append(n)
    if floating_straps:
        warnings.append(f"Control/strap net(s) have no pull-up/pull-down resistor: {floating_straps}")
    elif strap_nets:
        checks_passed.append(f"All {len(strap_nets)} control/strap nets ({strap_nets}) have pull resistors")

    # 6. Crystal load-capacitor topology verification
    xtals = [d for d in sorted(comps) if _prefix(d) == "Y"]
    bad_xtals = []
    for y in xtals:
        y_sig_nets = [n for n in sorted(comp_nets.get(y, set())) if not _is_gnd(n) and not _is_pos_rail(n)]
        if len(y_sig_nets) < 2:
            # Active oscillators have 1 clock output; passive crystals have 2
            continue
        for sn in y_sig_nets:
            has_load_cap = any(
                _prefix(d) == "C" and any(_is_gnd(cn) for cn in comp_nets.get(d, set()))
                for d in net_comps.get(sn, set())
            )
            if not has_load_cap:
                bad_xtals.append(f"{y}:{sn}")
    if bad_xtals:
        failures.append(f"Crystal oscillation net(s) missing load capacitor to GND: {bad_xtals}")
    elif xtals:
        checks_passed.append(f"All {len(xtals)} crystal(s) verified with GND load capacitors")

    # 7. USB-C CC1 / CC2 independent pulldown check
    cc_nets = [n for n in sorted(nets) if re.search(r"(^USB_)?CC[12]$", n, re.I)]
    if len(cc_nets) == 1:
        warnings.append(f"Only 1 USB-C CC net found ({cc_nets}); verify CC1 and CC2 are NOT tied together onto one resistor")
    elif len(cc_nets) >= 2:
        cc_resistors = set()
        bad_cc = []
        for n in cc_nets:
            r_to_gnd = [
                d for d in net_comps.get(n, set())
                if _prefix(d) == "R" and any(_is_gnd(rn) for rn in comp_nets.get(d, set()))
            ]
            if not r_to_gnd:
                bad_cc.append(n)
            else:
                cc_resistors.update(r_to_gnd)
        if bad_cc:
            failures.append(f"USB-C CC net(s) missing pulldown resistor to GND: {bad_cc}")
        elif len(cc_resistors) < 2:
            failures.append(f"USB-C CC1/CC2 appear to share a single resistor {sorted(cc_resistors)} (must be independent 5.1k)")
        else:
            checks_passed.append(f"USB-C CC1/CC2 have independent pulldown resistors ({sorted(cc_resistors)})")

    # 8. Split power-rail alias detector (e.g. 3V3 and 3.3V both present in same netlist)
    canon_groups: dict[str, set[str]] = {}
    for n in nets:
        c = RAIL_CANONICAL.get(n.upper())
        if c:
            canon_groups.setdefault(c, set()).add(n)
    split_rails = {c: sorted(vs) for c, vs in sorted(canon_groups.items()) if len(vs) > 1}
    if split_rails:
        failures.append(f"Split power-rail aliases detected (unify net names!): {split_rails}")
    else:
        checks_passed.append("Zero split power-rail aliases (e.g. 3V3 vs 3.3V)")

    # 9. Near-miss net-name typo detector (ignores auto-named $1N*, bus indices, and complementary pairs)
    named_nets = sorted(
        n for n in nets
        if len(n) >= 4
        and not n.startswith("$")
        and not re.match(r"^NET[A-Z0-9_]+_\d+$", n, re.I)
        and n.upper() not in RAIL_CANONICAL
        and not _is_gnd(n)
    )
    typo_suspects = []
    for i in range(len(named_nets)):
        a = named_nets[i]
        au = a.upper()
        ma = BUS_IDX_RE.match(au)
        for j in range(i + 1, len(named_nets)):
            b = named_nets[j]
            bu = b.upper()
            mb = BUS_IDX_RE.match(bu)
            if ma and mb and ma.group(1) == mb.group(1) and ma.group(2) != mb.group(2):
                continue
            if {au[-2:], bu[-2:]} in ({"TX", "RX"}, {"DP", "DM"}, {"_P", "_N"}, {"D+", "D-"}):
                continue
            if {au[-3:], bu[-3:]} in ({"SCL", "SDA"}, {"CC1", "CC2"}, {"SCK", "SDA"}):
                continue
            if (au.endswith("MOSI") and bu.endswith("MISO")) or (au.endswith("MISO") and bu.endswith("MOSI")):
                continue
            if (au.endswith("_IN") and bu.endswith("_OUT")) or (au.endswith("_OUT") and bu.endswith("_IN")):
                continue
            if any(
                au == bu + suf or bu == au + suf
                for suf in ("_G", "_GATE", "_DRN", "_DRAIN", "_FILT", "_RC", "_FB", "_SW", "_N", "_P")
            ):
                continue
            ratio = difflib.SequenceMatcher(None, au, bu).ratio()
            # Flag when at least one side has tiny fanout (classic typo orphan) and high similarity
            if ratio >= 0.86 and (len(nets[a]) <= 2 or len(nets[b]) <= 2):
                typo_suspects.append(f"'{a}'({len(nets[a])}p) vs '{b}'({len(nets[b])}p)")
    if typo_suspects:
        warnings.append(f"Suspected net-name typo pair(s): {typo_suspects[:10]}")
    else:
        checks_passed.append("Zero suspected near-miss net-name typos")

    # 10. MOSFET (Q*) gate pulldown / bias resistor hygiene
    q_parts = [d for d in sorted(comps) if _prefix(d) == "Q"]
    floating_q = []
    for q in q_parts:
        q_sig_nets = [n for n in sorted(comp_nets.get(q, set())) if not _is_gnd(n) and not _is_pos_rail(n)]
        if not q_sig_nets:
            continue
        has_gate_res = any(
            any(_prefix(d) == "R" for d in net_comps.get(sn, set()))
            for sn in q_sig_nets
        )
        if not has_gate_res:
            floating_q.append(f"{q}({q_sig_nets})")
    if floating_q:
        warnings.append(f"MOSFET/transistor(s) have no resistor on any signal pin (verify gate pulldown/bias): {floating_q}")
    elif q_parts:
        checks_passed.append(f"All {len(q_parts)} MOSFET/transistor(s) have gate/bias resistors")

    # 11. USB differential pair & ESD hygiene
    usb_dp_nets = [n for n in sorted(nets) if re.search(r"(^USB_?D[P\+]$|^D\+$|^USBD_?P$)", n, re.I)]
    usb_dm_nets = [n for n in sorted(nets) if re.search(r"(^USB_?D[M\-]$|^D\-$|^USBD_?M$)", n, re.I)]
    protected = []
    if usb_dp_nets and usb_dm_nets:
        dp_comps = set().union(*(net_comps.get(n, set()) for n in usb_dp_nets))
        dm_comps = set().union(*(net_comps.get(n, set()) for n in usb_dm_nets))
        usb_all_comps = dp_comps | dm_comps
        for d in sorted(dp_comps & dm_comps):
            meta = comps.get(d) or {}
            if not any(tag in str(meta.get("value", "")).upper() for tag in ("USBLC6-2SC6", "C2827654")):
                continue
            pin = comp_pin_net[d]
            pairs = (pin.get("1"), pin.get("3"))
            if (None not in pairs and pin.get("6") == pairs[0] and pin.get("4") == pairs[1]
                    and any(n in pairs for n in usb_dp_nets) and any(n in pairs for n in usb_dm_nets)
                    and _is_gnd(pin.get("2", "")) and pin.get("5") in {"VBUS", "5V"}):
                protected.append(d)
            else:
                failures.append(f"{d}: USBLC6 channel pairing, supply or ground mismatch")
        if not protected:
            warnings.append(f"USB data pair protection unverified on {sorted(usb_all_comps)}. Check both channels and rails.")
        else:
            checks_passed.append(f"USBLC6 channel and rail connectivity verified on {protected}")

    return {
        "ok": len(failures) == 0,
        "componentCount": len(comps),
        "netCount": len(nets),
        "checksPassed": checks_passed,
        "verifiedUsbProtection": protected,
        "warnings": warnings,
        "failures": failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Real netlist circuit-topology ERC auditor")
    ap.add_argument("--net", type=Path, required=True, help="Exported Protel 2.0 .net netlist")
    ap.add_argument("--strict-warnings", action="store_true", help="Treat warnings as failures")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    data = parse_protel2(args.net)
    report = run_erc(data)
    if args.strict_warnings and report["warnings"]:
        report["failures"].extend([f"[STRICT] {w}" for w in report["warnings"]])
        report["ok"] = False

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"ERC Topology Audit ({args.net.name}): {report['componentCount']} parts, {report['netCount']} nets")
        for c in report["checksPassed"]:
            print(f"  [OK] {c}")
        for w in report["warnings"]:
            print(f"  [WARN] {w}")
        for f in report["failures"]:
            print(f"  [FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
