"""Trial verified endpoint additions in a copy of a Protel netlist."""

import argparse
import codecs
import hashlib
import json
import re
import tempfile
from pathlib import Path

from dft_bringup_audit import audit_dft
from erc_topology_audit import run_erc
from netlist_audit import audit_single, diff_netlists, parse_protel2


def unique_connections(pairs):
    plan = {}
    for net, pins in pairs:
        if net in plan:
            raise ValueError(f"Duplicate connection plan entry for {net!r}")
        plan[net] = pins
    return plan


def audit(data, args):
    report = audit_single(data, args.require_net)
    report["erc"] = run_erc(data)
    report["dft"] = audit_dft(data)
    blocked = []
    if not report["ok"]:
        blocked.append("netlist")
    for name in ("erc", "dft"):
        gate = report[name]
        if not gate["ok"] or (args.strict_warnings and gate["warnings"]):
            blocked.append(name)
    report["blockedBy"] = blocked
    report["allPassed"] = not blocked
    return report


def apply_connections(text, baseline, plan):
    # The shared parser indexes blocks by name. Repeated blocks could hide pins.
    for key, opening, closing in (("components", "[", "]"), ("nets", "(", ")")):
        for marker in (opening, closing):
            count = len(re.findall(rf"(?m)^{re.escape(marker)}[ \t]*\r?$", text))
            if count != len(baseline[key]) or not count:
                raise ValueError(f"Missing, duplicate or malformed {key} blocks")

    if not isinstance(plan, dict) or not plan:
        raise ValueError("Expected a nonempty JSON mapping of net names to endpoint lists")
    components = baseline["components"]
    if len({name.casefold() for name in components}) != len(components):
        raise ValueError("Ambiguous component designators differing only by case")
    assigned = {}

    def claim_pin(pin, net):
        if not isinstance(pin, str) or not re.fullmatch(r"[^\s()\[\]\x00]+-[^\s()\[\]\x00]+", pin):
            raise ValueError(f"Invalid endpoint: {pin}")
        if pin.split("-", 1)[0] not in components:
            raise ValueError(f"Unknown component in endpoint {pin}")
        if pin.casefold() in assigned:
            raise ValueError(f"Endpoint {pin} already assigned to {assigned[pin.casefold()]}")
        assigned[pin.casefold()] = net

    for net, pins in baseline["nets"].items():
        for pin in pins:
            claim_pin(pin, net)
    for net, pins in plan.items():
        if net not in baseline["nets"] or not isinstance(pins, list) or not pins:
            raise ValueError(f"Invalid target or endpoint list: {net}")
        for pin in pins:
            claim_pin(pin, net)

    def append_pins(match):
        pins = plan.get(match["net"].strip())
        if not pins:
            return match[0]
        newline = match["newline"]
        return match["block"] + newline.join(pins) + newline + ")"

    return re.sub(
        r"(?ms)(?P<block>^\(\r?\n(?P<net>[^\r\n]+)(?P<newline>\r?\n).*?)^\)",
        append_pins,
        text,
    )


def run_trial(args, copy, report, *, check_sheet_issue=False):
    original = args.net.read_bytes()
    copy.write_bytes(original)
    report["sourceSha256"] = hashlib.sha256(original).hexdigest()
    baseline = parse_protel2(copy)
    report["before"] = audit(baseline, args)
    if report["before"]["allPassed"] and not check_sheet_issue:
        raise ValueError("Baseline already passes the requested audits")

    plan = json.loads(args.connections.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_connections)
    encoding = "utf-8-sig" if original.startswith(codecs.BOM_UTF8) else "utf-8"
    text = apply_connections(original.decode(encoding), baseline, plan)
    report["connections"] = plan
    copy.write_bytes(text.encode(encoding))
    after = parse_protel2(copy)
    report["after"] = audit(after, args)
    report["diff"] = diff_netlists(baseline, after, list(baseline["nets"]))
    expected = {net: sorted(pins + plan.get(net, [])) for net, pins in baseline["nets"].items()}
    if after["nets"] != expected or baseline["components"] != after["components"]:
        raise ValueError("Parsed changes differ from the proposed connections")
    if not report["after"]["allPassed"]:
        report["reason"] = "Recheck failed: " + ", ".join(report["after"]["blockedBy"])
        return
    if args.net.read_bytes() != original:
        raise ValueError("Source netlist changed during trial. Recheck the new revision.")
    report["candidateSha256"] = hashlib.sha256(copy.read_bytes()).hexdigest()
    report.update(ok=True, decision="keep", reason="All audits passed and only planned endpoints changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--net", type=Path, required=True)
    parser.add_argument("--connections", type=Path, required=True, help="JSON object mapping nets to verified pins")
    parser.add_argument("--out-dir", type=Path, required=True, help="New trial directory")
    parser.add_argument("--require-net", nargs="*", default=[], help="NET[:MIN_PINS] assertions")
    parser.add_argument("--strict-warnings", action="store_true", help="Block on ERC or DFT warnings")
    args = parser.parse_args()
    report = {
        "ok": False,
        "decision": "discard",
        "strictWarnings": args.strict_warnings,
        "requireNet": args.require_net,
    }
    try:
        if args.out_dir.exists() or args.out_dir.is_symlink():
            raise FileExistsError(f"Choose a new trial directory: {args.out_dir}")
        args.out_dir.parent.mkdir(parents=True, exist_ok=True)
        # Publish the evidence and the accepted candidate together, even under concurrent runs.
        with tempfile.TemporaryDirectory(dir=args.out_dir.parent) as temp:
            stage = Path(temp) / "result"
            stage.mkdir()
            copy = Path(temp) / "candidate.net"
            try:
                run_trial(args, copy, report)
            except (ValueError, OSError) as error:
                report.update(reason=str(error), error=str(error))
            if report["ok"]:
                copy.rename(stage / "candidate.net")
            result = json.dumps(report, ensure_ascii=False, indent=2)
            (stage / "trial.json").write_text(result, encoding="utf-8")
            stage.rename(args.out_dir)
    except OSError as error:
        print(json.dumps({"ok": False, "decision": "discard", "error": str(error)}))
        return 2
    print(json.dumps(report, indent=2))
    return int(not report["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
