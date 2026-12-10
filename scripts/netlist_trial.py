"""Trial missing net endpoints in a copy of a Protel export."""
import argparse
import json
import re
import tempfile
from pathlib import Path

from netlist_audit import audit_single, diff_netlists, parse_protel2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--net", type=Path, required=True)
    parser.add_argument("--connections", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True, help="New trial directory")
    parser.add_argument("--require-net", nargs="*", default=[])
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=False)
    report = {"decision": "discard"}
    try:
        with tempfile.TemporaryDirectory(dir=args.out_dir) as temp:
            copy = Path(temp) / "candidate.net"
            copy.write_bytes(args.net.read_bytes())
            baseline = parse_protel2(copy)
            report["before"] = audit_single(baseline, args.require_net)
            if report["before"]["ok"]:
                raise ValueError("Baseline already passes the requested audit")
            plan = json.loads(args.connections.read_text(encoding="utf-8-sig"))
            if not isinstance(plan, dict) or not plan:
                raise ValueError("Expected a nonempty mapping of net names to endpoint lists")
            text = copy.read_bytes().decode("utf-8")
            assigned = {pin for pins in baseline["nets"].values() for pin in pins}
            for net, pins in plan.items():
                if net not in baseline["nets"] or not isinstance(pins, list) or not pins:
                    raise ValueError(f"Invalid target or endpoint list: {net}")
                for pin in pins:
                    if not isinstance(pin, str) or not re.fullmatch(r"[^\s()\[\]]+-[^\s()\[\]]+", pin):
                        raise ValueError(f"Invalid endpoint: {pin}")
                    if pin.rsplit("-", 1)[0] not in baseline["components"] or pin in assigned:
                        raise ValueError(f"Unknown component or already assigned endpoint: {pin}")
                    assigned.add(pin)
                pattern = rf"(?ms)(^\(\r?\n{re.escape(net)}(\r?\n).*?)(^\))"
                text, count = re.subn(pattern, lambda m: m[1] + m[2].join(pins) + m[2] + m[3], text)
                if count != 1:
                    raise ValueError(f"Expected one matching block: {net}")
            copy.write_bytes(text.encode("utf-8"))
            after = parse_protel2(copy)
            report["after"] = audit_single(after, args.require_net)
            report["diff"] = diff_netlists(baseline, after, list(baseline["nets"]))
            expected = {n: sorted(pins + plan.get(n, [])) for n, pins in baseline["nets"].items()}
            if after["nets"] != expected or baseline["components"] != after["components"]:
                raise ValueError("Parsed changes differ from the proposed connections")
            if report["after"]["ok"]:
                copy.rename(args.out_dir / "candidate.net")
                report["decision"] = "keep"
    except (ValueError, OSError) as error:
        report["error"] = str(error)
    result = json.dumps(report, ensure_ascii=False, indent=2)
    (args.out_dir / "trial.json").write_text(result, encoding="utf-8")
    print(result)
    return int(report["decision"] != "keep")


if __name__ == "__main__":
    raise SystemExit(main())
