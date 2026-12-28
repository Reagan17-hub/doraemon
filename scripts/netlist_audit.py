#!/usr/bin/env python3
"""
netlist_audit.py - Protel2 (.net) schematic netlist auditor & ECO before/after diff checker.

Checks:
  - Total component count & net count
  - Zero single-pin (dangling) nets
  - Optional required nets and minimum pin counts (--require-net I2C1_SCL:3 GND:10)
  - Optional ECO regression diff (--before old.net --after new.net)

Usage:
  python netlist_audit.py --net PromptBadge_NET.net --require-net 5V:10 3V3:10 GND:20 I2C1_SCL:3
  python netlist_audit.py --before before.net --after after.net --json
"""
import argparse
import json
import re
import sys
from pathlib import Path


def parse_protel2(path: Path) -> dict:
    return parse_protel2_text(path.read_text(encoding="utf-8-sig", errors="replace"))


def parse_protel2_text(text: str, *, unique_refs=False) -> dict:
    # Components: blocks between [ and ]
    # Supports both EasyEDA Pro Protel 2.0 key-value format (DESIGNATOR\nJ1\nFOOTPRINT\n...)
    # and classic Protel positional format (J1\nFP\nVAL).
    comp_blocks = re.findall(r"(?ms)^\[\r?\n(.*?)^\]", text)
    comps: dict[str, dict] = {}
    for blk in comp_blocks:
        raw_lines = [ln.strip() for ln in blk.splitlines()]
        non_empty = [ln for ln in raw_lines if ln]
        if not non_empty:
            continue
        if non_empty[0].upper() == "DESIGNATOR":
            kv: dict[str, str] = {}
            i = 0
            while i < len(raw_lines) - 1:
                k = raw_lines[i]
                if not k or k == "*":
                    i += 1
                    continue
                kv[k] = raw_lines[i + 1]
                i += 2
            des = kv.get("DESIGNATOR") or kv.get("Designator") or ""
            fp = kv.get("FOOTPRINT", "")
            val = kv.get("PARTTYPE") or kv.get("Name") or ""
            lcsc = kv.get("Supplier Part", "")
            uid = kv.get("Unique ID", "")
        else:
            des = non_empty[0]
            fp = non_empty[1] if len(non_empty) > 1 else ""
            val = non_empty[2] if len(non_empty) > 2 else ""
            # Our positional Protel export writes the supplier ID on the fourth
            # line. Never infer an ID from the value, footprint or free text.
            lcsc = raw_lines[3].upper() if len(raw_lines) > 3 and re.fullmatch(r"C[0-9]+", raw_lines[3], re.I) else ""
            uid = ""
        if des:
            if unique_refs and des in comps:
                raise ValueError(f"Duplicate Protel designator {des}")
            comps[des] = {"footprint": fp, "value": val, "lcsc": lcsc, "uniqueId": uid}

    # Nets: blocks between ( and )
    net_blocks = re.findall(r"(?ms)^\(\r?\n([^\r\n]+)\r?\n(.*?)^\)", text)
    nets: dict[str, list[str]] = {}
    for name, body in net_blocks:
        net_name = name.strip()
        pins = []
        for ln in body.strip().splitlines():
            toks = ln.strip().split()
            if toks:
                pins.append(toks[0])
        nets[net_name] = sorted(set(pins))

    return {"components": comps, "nets": nets}


def audit_single(data: dict, required_nets: list[str]) -> dict:
    comps = data["components"]
    nets = data["nets"]
    single_pin = [{"net": k, "pins": v} for k, v in nets.items() if len(v) < 2]
    failures = []
    if not comps or not nets:
        failures.append("Incomplete Protel netlist: expected both component blocks and net blocks")
    if single_pin:
        failures.append(f"Found {len(single_pin)} single-pin net(s): {[x['net'] for x in single_pin[:10]]}")

    req_checks = {}
    for spec in required_nets:
        if ":" in spec:
            n, min_c = spec.split(":", 1)
            min_pins = int(min_c)
        else:
            n, min_pins = spec, 2
        pins = nets.get(n)
        ok = pins is not None and len(pins) >= min_pins
        req_checks[n] = {"present": pins is not None, "pinCount": len(pins) if pins else 0, "minRequired": min_pins, "ok": ok}
        if not ok:
            failures.append(f"Required net '{n}' failed: got {len(pins) if pins else 0} pins (need >= {min_pins})")

    return {
        "ok": len(failures) == 0,
        "componentCount": len(comps),
        "netCount": len(nets),
        "singlePinNetCount": len(single_pin),
        "singlePinNets": single_pin,
        "requiredNetChecks": req_checks,
        "failures": failures,
    }


def diff_netlists(before: dict, after: dict, locked_nets: list[str]) -> dict:
    b_comps, a_comps = before["components"], after["components"]
    b_nets, a_nets = before["nets"], after["nets"]

    added_comps = sorted(set(a_comps) - set(b_comps))
    removed_comps = sorted(set(b_comps) - set(a_comps))
    changed_comps = sorted(
        k for k in set(a_comps) & set(b_comps) if a_comps[k] != b_comps[k]
    )

    added_nets = sorted(set(a_nets) - set(b_nets))
    removed_nets = sorted(set(b_nets) - set(a_nets))
    modified_nets = {}
    for n in sorted(set(a_nets) & set(b_nets)):
        bs, as_ = set(b_nets[n]), set(a_nets[n])
        if bs != as_:
            modified_nets[n] = {"addedPins": sorted(as_ - bs), "removedPins": sorted(bs - as_)}

    lock_violations = []
    for ln in locked_nets:
        if ln not in b_nets:
            lock_violations.append(f"Locked net '{ln}' missing from baseline; cannot verify original pins")
        elif ln in removed_nets:
            lock_violations.append(f"Locked net '{ln}' was REMOVED")
        elif ln in modified_nets and modified_nets[ln]["removedPins"]:
            lock_violations.append(f"Locked net '{ln}' lost pins: {modified_nets[ln]['removedPins']}")

    return {
        "addedComponents": added_comps,
        "removedComponents": removed_comps,
        "changedComponents": changed_comps,
        "addedNets": added_nets,
        "removedNets": removed_nets,
        "modifiedNets": modified_nets,
        "lockedNetViolations": lock_violations,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit Protel2 netlist and optionally diff before/after ECO")
    ap.add_argument("--net", type=Path, help="Single netlist to audit")
    ap.add_argument("--before", type=Path, help="Pre-ECO netlist")
    ap.add_argument("--after", type=Path, help="Post-ECO netlist")
    ap.add_argument("--require-net", nargs="*", default=[], help="NET[:MIN_PINS] assertions")
    ap.add_argument("--locked-net", nargs="*", default=[], help="Nets that must not lose pins during ECO")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.locked_net and not args.before:
        ap.error("--locked-net requires --before to verify the original pins")
    target = args.after or args.net
    if not target:
        ap.error("Provide --net or --before/--after")

    after_data = parse_protel2(target)
    report = audit_single(after_data, args.require_net)

    if args.before:
        before_data = parse_protel2(args.before)
        if not before_data["components"] or not before_data["nets"]:
            report["failures"].append("Before revision lacks component or net blocks; verify the baseline export")
            report["ok"] = False
        d = diff_netlists(before_data, after_data, args.locked_net)
        report["ecoDiff"] = d
        if d["lockedNetViolations"]:
            report["failures"].extend(d["lockedNetViolations"])
            report["ok"] = False

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Components: {report['componentCount']} | Nets: {report['netCount']} | Single-pin nets: {report['singlePinNetCount']}")
        if "ecoDiff" in report:
            d = report["ecoDiff"]
            print(f"ECO Diff -> +Comps: {d['addedComponents']} | -Comps: {d['removedComponents']} | ~Comps: {d['changedComponents']}")
            print(f"ECO Diff -> +Nets: {d['addedNets']} | -Nets: {d['removedNets']} | ~Nets: {list(d['modifiedNets'].keys())}")
        for f in report["failures"]:
            print(f"[FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
