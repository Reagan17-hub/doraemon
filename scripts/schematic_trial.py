"""Trial verified missing endpoints on editable schematic pages, then recompile and audit."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import tempfile
from collections import Counter
from pathlib import Path

import draft_inventory as inventory
from netlist_audit import parse_protel2
from netlist_trial import run_trial
from sch_erc_matrix import run_erc_matrix
from sch_multipg_audit import audit_multipg
from sch_netlist_gen import compile_plans_to_netlist, render_protel2
from draft_coverage import check_requirements, pages, read_json
from sch_part_check import audit_part_pinouts, _is_gnd_net, _is_pwr_net


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inputs(root):
    paths = [root / "design_spec.json", root / "pre_eda.net", *pages(root)]
    return {p.relative_to(root).as_posix(): digest(p.read_bytes()) for p in paths}


def check_pages(paths, spec, geom):
    sheets = audit_multipg([(p.name, read_json(p)) for p in paths], parts_geom=geom)
    matrix = run_erc_matrix(paths, spec=spec, parts_geom=geom)
    pins = audit_part_pinouts(paths)
    return {"ok": sheets["ok"] and matrix["ok"] and pins["ok"],
            "failures": sheets["failures"] + matrix["errors"] + pins["errors"],
            "warnings": sheets["warnings"] + matrix["warnings"] + pins["warnings"], "erc": matrix["checks"]}


def symbols_by_part(geom):
    if geom.get("ok") is False:
        raise ValueError("Symbol inspection failed")
    symbols = {}
    for part in geom["parts"]:
        code = part["lcsc"].upper()
        if code in symbols:
            raise ValueError(f"Duplicate symbol geometry for {code}")
        symbols[code] = part["pins"]
    return symbols


def physical_pin(endpoint, net, code, pins):
    """Check unambiguous symbol evidence. A pin name is never an instruction to create a connection."""
    number = endpoint.split("-", 1)[1].upper()
    matches = [p for p in pins if str(p.get("pinNumber", "")).upper().strip() == number]
    if len(matches) != 1:
        raise ValueError(f"{endpoint}: expected one physical pin number on {code}")
    pin = matches[0]
    alias = str(pin.get("pinName") or "").upper().strip()
    if any(re.sub(r"[\s./_-]", "", str(value).upper()) in {"NC", "NOCONNECT"}
           for value in (alias, pin.get("electricalType", ""))):
        raise ValueError(f"{endpoint}: NoConnect pin")
    if _is_gnd_net(alias) and not _is_gnd_net(net):
        raise ValueError(f"{endpoint}: ground pin contradicts {net}")
    signals = {"D+": "USB_DP", "DP": "USB_DP", "USB_DP": "USB_DP",
               "D-": "USB_DM", "DM": "USB_DM", "USB_DM": "USB_DM"}

    def role(label):
        pair = re.fullmatch(r"(?:I2C\d*[_-]?)?(SCL|SDA)", label.upper())
        return pair[1] if pair else signals.get(label.upper())

    if _is_pwr_net(alias) and (_is_gnd_net(net) or role(net)):
        raise ValueError(f"{endpoint}: supply pin contradicts {net}")
    if role(alias) and (_is_pwr_net(net) or _is_gnd_net(net) or (role(net) and role(net) != role(alias))):
        raise ValueError(f"{endpoint}: {alias} contradicts {net}")
    # The bridge uses pin numbers first and then unique pin names.
    if any(p is not pin and str(p.get("pinName", "")).strip().upper() == number for p in pins):
        raise ValueError(f"{endpoint}: ambiguous pin name/number")
    return pin


def add_endpoints(plans, additions, geom, lock, original):
    symbols = symbols_by_part(geom)
    components = {}
    for name, plan in plans.items():
        for comp in plan["components"]:
            ref = comp["designator"]
            if ref in components:
                raise ValueError(f"Ambiguous component: {ref}")
            components[ref] = (name, comp)
    locked_refs = {c["designator"].upper() for c in lock.get("locked_components", [])}
    locked_nets = {n.casefold() for n in lock.get("locked_nets", [])}
    wired = {ep.upper() for pins in original["nets"].values() for ep in pins}
    changes = []
    for net, endpoints in additions.items():
        if net.casefold() in locked_nets:
            raise ValueError(f"Locked net: {net}")
        for endpoint in endpoints:
            ref, number = endpoint.split("-", 1)
            name, comp = components[ref]
            if ref.upper() in locked_refs or comp.get("lock") or comp.get("primitiveLock"):
                raise ValueError(f"Locked component: {ref}")
            pins = symbols.get(comp["lcsc"].upper(), [])
            pin = physical_pin(endpoint, net, comp["lcsc"], pins)
            alias = str(pin.get("pinName") or "").upper().strip()
            if alias and f"{ref}-{alias}".upper() in wired:
                raise ValueError(f"{endpoint}: alias {alias} already wired")
            side = str(pin.get("side", "")).lower()
            direction = {"left": -1, "right": 1, "l": -1, "r": 1}.get(side)
            if not direction and side in ("", "none"):
                dx = pin.get("dx")
                if type(dx) in (float, int) and math.isfinite(dx) and dx:
                    direction = 1 if dx > 0 else -1
            rotation = float(comp.get("rotation", 0)) % 360
            if not direction or rotation not in (0, 180) or comp.get("mirror"):
                raise ValueError(f"{endpoint}: need an unmirrored horizontal symbol pin with known direction")
            if rotation == 180:
                direction *= -1
            plans[name].setdefault("sideStubs", []).append(
                {"comp": ref, "dirX": direction, "stubLen": 40, "pins": [{"pin": number, "net": net}]})
            changes.append({"sheet": name, "endpoint": endpoint, "net": net, "lcsc": comp["lcsc"]})
    return changes


def trial(args, report, scratch):
    source = args.draft
    report["sourceFiles"] = inputs(source)
    args.net = source / "pre_eda.net"
    original = compile_plans_to_netlist(pages(source))
    if render_protel2(original) != args.net.read_text(encoding="utf-8-sig"):
        raise ValueError("Source sheets do not reproduce pre_eda.net. Check revisions before trial.")
    spec = read_json(source / "design_spec.json")
    geom = read_json(args.parts_geom)
    lock_path = args.lock or source / "design_lock.json"
    lock = read_json(lock_path) if args.lock or lock_path.exists() else {}
    if not isinstance(lock, dict):
        raise ValueError("Invalid design lock")
    report["lockSha256"] = digest(lock_path.read_bytes()) if lock_path.exists() else None
    report["geometrySha256"] = digest(args.parts_geom.read_bytes())
    report["beforeSheets"] = check_pages(pages(source), spec, geom)
    baseline = report["beforeRequirements"] = check_requirements(spec, original)
    target_digest = getattr(args, "restore_net_sha256", None)
    if target_digest is not None:
        if (inventory.recorded(source)[1].get("pre_eda.net") != target_digest
                or inventory.recorded_bytes(args.net.read_bytes(), target_digest) is not None):
            raise ValueError("Expected a recorded netlist that differs from the damaged sheets")
        report["restoreNetSha256"] = target_digest
    # First derive a reference netlist using the independent endpoint-only trial.
    expected = scratch / "expected.net"
    reference = {}
    try:
        before = report["beforeSheets"]
        finding = before["warnings"] or before["failures"] or baseline["missingFunctions"] or target_digest
        run_trial(args, expected, reference, check_sheet_issue=bool(finding))
    finally:
        for key in ("before", "connections", "diff"):
            if key in reference:
                report[key] = reference[key]
    if not reference.get("ok"):
        report["proposedAudit"] = reference.get("after")
        raise ValueError(reference["reason"])

    candidate = scratch / "candidate"
    sheets = candidate / "sch_plans"
    sheets.mkdir(parents=True)
    plans = {p.name: read_json(p) for p in pages(source)}
    changes = report["changes"] = add_endpoints(plans, report["connections"], geom, lock, original)
    edited = {c["sheet"] for c in changes}
    for name, page in plans.items():
        target = sheets / name
        if name in edited:
            target.write_text(json.dumps(page, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        else:
            target.write_bytes((source / "sch_plans" / name).read_bytes())
    generated = compile_plans_to_netlist(pages(candidate))
    net = candidate / "pre_eda.net"
    net.write_text(render_protel2(generated), encoding="utf-8")
    if target_digest and inventory.recorded_bytes(net.read_bytes(), target_digest) is None:
        raise ValueError("Recompiled endpoints do not reproduce the recorded netlist")
    expected_data = parse_protel2(expected)
    if (generated["components"] != original["components"] or
            parse_protel2(net) != expected_data or generated["nets"] != expected_data["nets"]):
        raise ValueError("Recompiled schematic does not match the verified netlist")
    report["after"] = reference["after"]
    revised = check_requirements(spec, generated)
    report["afterRequirements"] = revised

    def checked(requirements):
        return Counter(item["name"] for item in requirements["checks"] if item["status"] == "checked")

    old, new = checked(baseline), checked(revised)
    lost = sorted(old - new)
    report["restoredFunctions"] = sorted(set(baseline["missingFunctions"]) & (new - old).keys())
    conflicts = sorted(set(revised["artifactIssues"]) - set(baseline["artifactIssues"]))
    if lost or conflicts:
        raise ValueError("Schematic requirement regression: " + "; ".join(lost + conflicts))
    after = report["afterSheets"] = check_pages(pages(candidate), spec, geom)
    if not after["ok"] or (args.strict_warnings and after["warnings"]):
        raise ValueError("Schematic recheck failed: " + "; ".join(after["failures"] or after["warnings"]))
    report["resolvedSheetFindings"] = sorted(set(before["warnings"] + before["failures"]) - set(after["warnings"]))
    report["newSheetWarnings"] = sorted(set(after["warnings"]) - set(before["warnings"]))
    if report["newSheetWarnings"]:
        raise ValueError("New schematic warnings: " + "; ".join(report["newSheetWarnings"]))
    if reference["before"]["allPassed"] and not (report["resolvedSheetFindings"] or report["restoredFunctions"] or target_digest):
        raise ValueError("No baseline finding was resolved by the proposed additions")
    if inputs(source) != report["sourceFiles"] or digest(args.parts_geom.read_bytes()) != report["geometrySha256"]:
        raise ValueError("Draft or symbol data changed during trial")
    if (digest(lock_path.read_bytes()) if lock_path.exists() else None) != report["lockSha256"]:
        raise ValueError("Design lock changed during trial")
    report.update(ok=True, decision="keep", reason="Recompiled sheets match verified additions and pass audits",
                  candidateSha256=digest(net.read_bytes()),
                  candidatePages={p.name: digest(p.read_bytes()) for p in pages(candidate)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", type=Path, required=True, help="Pipeline workspace containing editable sheets")
    parser.add_argument("--connections", type=Path, required=True, help="Verified net to DESIGNATOR-PIN list JSON")
    parser.add_argument("--parts-geom", type=Path, required=True, help="Inspected symbol geometry for touched parts")
    parser.add_argument("--lock", type=Path, help="Design lock (default: design_lock.json in draft if present)")
    parser.add_argument("--out-dir", type=Path, required=True, help="New trial directory outside the draft")
    parser.add_argument("--require-net", nargs="*", default=[])
    parser.add_argument("--strict-warnings", action="store_true")
    args = parser.parse_args()
    report = {"ok": False, "decision": "discard", "kind": "schematic",
              "strictWarnings": args.strict_warnings, "requireNet": args.require_net}
    try:
        dest = args.out_dir
        if dest.exists() or dest.is_symlink() or dest.resolve().is_relative_to(args.draft.resolve()):
            raise ValueError("Choose a fresh output directory outside the source draft")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            scratch = Path(tmp)
            stage = scratch / "result"
            stage.mkdir()
            try:
                trial(args, report, scratch)
            except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
                report.update(reason=str(exc), error=str(exc))
            if report["ok"]:
                (scratch / "candidate").rename(stage / "candidate")
            (stage / "trial.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            stage.rename(dest)
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "decision": "discard", "error": str(exc)}))
        return 2
    print(json.dumps(report, indent=2))
    return int(not report["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
