#!/usr/bin/env python3
"""Plan a 45-degree shortcut, trial each geometry in a separate file project, then replay the choice."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import sys
import tempfile

from eda_invoke import resolve_cli_bin
from eprj3_inspector import inspect_folder, _folder_files
from layout_compare import (Layout, canonical, compare, decode, digest, parse_policy, read_pin_map,
                            render, require, validate_policy_for, write)
from layout_support.editor import CopySession, unopened
from layout_support.native import check_native
from layout_support.paths import Unmeasurable, measure
from layout_support.review import render_review, visual
from layout_support.scan import scan
from layout_support.shorten import check_change, propose, track_key


def encoded(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False, sort_keys=True) + "\n").encode("utf-8")


def source_files(index):
    require(index.suffix.lower() == ".eprj3" and index.is_file() and not index.is_symlink(),
            "Use a local .eprj3 index with its companion folders")
    root = index.parent.resolve()
    require(index.resolve().parent == root, "Check project index location")
    files = [index, *(p for p, _ in _folder_files(root))]
    known = set(files)
    for name in ("sch", "pcb", "panel"):
        folder = root/name
        if not folder.exists():
            continue
        require(folder.is_dir(), "Expected a companion folder")
        pending = [folder]
        while pending:
            for child in pending.pop().iterdir():
                require(not child.is_symlink() and child.resolve() == child, "Redirected companion file")
                if child.is_dir() and name == "sch" and child.parent == folder:
                    pending.append(child)
                else:
                    require(child in known, f"Unsupported file in project folders ({child.name})")
    return {p.name if p == index else p.relative_to(root).as_posix(): p.read_bytes() for p in files}


def fingerprint(files):
    return {name: digest(data) for name, data in files.items()}


def identity(index, files):
    info = inspect_folder(index)
    require(info["passed"] and len(info["pcbs"]) == 1 and info["components"],
            "Check project links. A trial requires one populated, associated PCB.")
    profile = decode(files[index.name])["profile"]
    require(len(profile["boards"]) == len(profile["pcbs"]) == 1, "Use one linked board per trial")
    pcb, = profile["pcbs"]
    board, = profile["boards"]
    require(profile["pcbs"][pcb].get("board") == board and
            all(row.get("board") == board for row in profile["schematics"].values()),
            "The schematic and PCB must belong to the same board")
    require(not any(profile.get(key) for key in ("blockSymbols", "simSchematics", "simulations")),
            "Unsupported project extensions. Use a simple board project.")
    return pcb, info


def copy_project(folder, name, files):
    folder.mkdir(parents=True, exist_ok=False)
    for rel, data in files.items():
        write(folder/rel, data)
    index = folder/name
    require(fingerprint(source_files(index)) == fingerprint(files), "Copy differs from source")
    return index


def remove_stage(workspace, index, raw):
    """Remove only known trial files from a private directory, never an arbitrary tree."""
    files = source_files(index)
    require(set(files) == set(raw) and index.resolve() == index and index.is_relative_to(workspace),
            "Unexpected temporary project inventory")
    owned = [index.parent/path for path in files]
    require(all(p.resolve() == p and p.is_relative_to(workspace) for p in owned),
            "Redirected temporary project")
    dirs = {d for p in owned for d in p.parents if d.is_relative_to(workspace)}
    for path in owned:
        path.unlink()
    for directory in sorted(dirs, key=lambda p: -len(p.parts)):
        directory.rmdir()


@contextmanager
def stage(binary, key, source, raw):
    """Isolate client autosaves. Only reviewed bytes are published to the result folder."""
    workspace = Path(tempfile.mkdtemp(prefix="eda_trial_")).resolve()
    original_error = None
    index = None
    try:
        index = copy_project(workspace/key/source.stem, source.name, raw)
        yield index
    except Exception as exc:
        original_error = exc
        raise
    finally:
        # A renderer may persist a failed edit even without an explicit save.
        # If we cannot confirm closure, leave the private folder for inspection.
        try:
            require(index is not None, "Incomplete temporary copy")
            unopened(binary, index)
            remove_stage(workspace, index, raw)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            message = f"{original_error}. " if original_error else ""
            raise ValueError(f"{message}Check temporary folder {workspace}. Cleanup failed. {exc}") from exc


def verify_bindings(layout, info):
    actual = {ref: (c["uniqueId"], c["footprint"]) for ref, c in layout.parts.items()}
    schematic = {row["designator"]: (row["unique_id"], row["footprint"]) for row in info["components"]}
    require(len(schematic) == len(info["components"]) and schematic == actual,
            "Check unique designators, UID or footprint against the schematic")
    for row in info["components"]:
        code = layout.parts[row["designator"]].get("supplierPart")
        if row["lcsc"] and code:
            require(row["lcsc"] == code, "Schematic and PCB supplier parts differ at " + row["designator"])


def check_source(layout, netlist):
    checks = layout.evaluate(layout, {"minimize": ["total"]}, netlist)
    require(checks["eligible"], "Baseline check failed. " + " | ".join(checks["failures"]))


def explain(layout, pair, netlist=None):
    check_source(layout, netlist)
    result = dict(pair=pair, snapshotSha256=layout.sha, netlistCompared=netlist is not None)
    try:
        result["measured"] = measure(layout, pair, {})
    except Unmeasurable as exc:
        return {**result, "ok": False, "decision": "unknown", "reason": str(exc)}
    try:
        proposal = propose(layout, pair)
    except Unmeasurable as exc:
        return {**result, "ok": False, "decision": "no-trial", "reason": str(exc)}
    return {**result, "ok": True, "decision": "plan", "plan": proposal}


def assert_scope(base, after, netlist):
    # No movement is allowed, even if the supplied comparison policy permits placement changes.
    row = after.evaluate(base, {"minimize": ["total"]}, netlist)
    require(row["eligible"], "Readback rejected. " + " | ".join(row["failures"]))
    require(sorted(map(canonical, base.data["vias"])) == sorted(map(canonical, after.data["vias"])),
            "Trial changed vias")


def validate_proposal(base, after, plan, candidate, netlist):
    assert_scope(base, after, netlist)
    check_change(base, after, candidate)
    length = measure(after, plan["pair"], {})["lengthMm"]
    require(abs(length - candidate["expectedPathMm"]) < .00001 and plan["pathMm"] - length >= .00099,
            "Reopened route does not match the planned shorter path")
    saving = sum(base.length.values()) - sum(after.length.values())
    require(abs(saving - candidate["expectedTotalSavingMm"]) < .00001 and saving >= .00099,
            "Reopened copper saving does not match the edit")
    return dict(pathMm=round(length, 6), savedPathMm=round(plan["pathMm"] - length, 6),
                savedTotalMm=round(saving, 6))


def checked_files(index, original):
    files = source_files(index)
    unchanged = lambda docs: {p: data for p, data in docs.items() if p.startswith(("sch/", "panel/"))}
    require(set(files) == set(original) and unchanged(files) == unchanged(original),
            "Unexpected document set or modified schematic/panel")
    return fingerprint(files)


def snapshot(path, payload):
    data = (canonical(payload) + "\n").encode("utf-8")
    write(path, data)
    return Layout.load(path)


def policy_for(pair, data):
    if not data:
        raise ValueError("Empty trial policy")
    policy = parse_policy(decode(data))
    key = "path:" + pair
    require(key in policy["minimize"] or key in policy.get("max", {}),
            f"Include {key} in minimize or max to identify the intended path")
    return policy


def report_for(layouts, policy, nets):
    result = compare(layouts, parse_policy(decode(policy)), read_pin_map(nets))
    result.update(policySha256=digest(policy), netSha256=digest(nets))
    return result


def checked_proposal(index, base, after, plan, proposal, nets, protected):
    _, info = identity(index, source_files(index))
    verify_bindings(after, info)
    require(check_native(index, after, info) == protected, "Unplanned change to protected native records")
    return validate_proposal(base, after, plan, proposal, nets)


def clean_gate(row):
    return (row.get("ok") is True and row.get("state") == "passed" and not row.get("violations")
            and all(type(row.get(k)) is int and row[k] == 0 for k in ("failedItems", "ratlines", "totalCount")))


def clean_checks(checks):
    return all(clean_gate(checks.get(gate, {})) for gate in ("before", "after"))


def rejected_after_edit(checks):
    return clean_gate(checks.get("before", {})) and checks.get("after", {}).get("ok") is False


def attempt(binary, index, pcb, base, plan, proposal, nets, path, protected):
    with CopySession(binary, index, pcb).open() as editor:
        current = Layout(path, editor.capture(), "")
        assert_scope(base, current, nets)
        require(sorted(map(track_key, current.data["tracks"])) == sorted(map(track_key, base.data["tracks"])),
                "Fresh copy copper differs from the baseline")
        edit = editor.edit(current, plan, proposal)
    checks = {k: edit[k] for k in ("before", "after") if k in edit}
    require(clean_gate(checks.get("before", {})), "Trial baseline lost its clean DRC or ratline check")
    if edit.get("ok") is not True or edit.get("saved") is not True:
        require(edit.get("ok") is False and edit.get("saved") is False and rejected_after_edit(checks),
                "Unclear editor outcome. Inspect the trial copy.")
        return None, dict(status="rejected", reason=edit.get("error", "No saved candidate"), checks=checks)
    require(clean_checks(checks) and edit.get("added") == len(proposal["add"])
            and edit.get("removed") == len(proposal["remove"]), "Incomplete edit receipt")
    with CopySession(binary, index, pcb).open() as editor:
        after = snapshot(path, editor.capture())
    # A changed protected record or unexpected readback is a broken invariant.
    # Stop the entire trial rather than ranking other results from the same session.
    savings = checked_proposal(index, base, after, plan, proposal, nets, protected)
    return after, dict(status="verified", snapshot=path.name, sha256=after.sha, checks=checks, **savings)


def run(args):
    require(not args.project.is_symlink(), "Select the native .eprj3 index")
    source = args.project.resolve(strict=True)
    root = args.out_dir.resolve()
    require(not root.is_relative_to(source.parent) and not root.exists()
            and not any(p.exists() and p.samefile(source.parent) for p in root.parents),
            "Choose a new output directory outside the source project")
    nets = args.net.read_bytes()
    pins = read_pin_map(nets)
    policy = args.policy.read_bytes() if args.policy else encoded({"minimize": ["path:" + args.pair, "total"]})
    rules = policy_for(args.pair, policy)
    binary = resolve_cli_bin(args.cli_bin)
    unopened(binary, source)
    raw = source_files(source)
    pcb, info = identity(source, raw)
    source_hashes = fingerprint(raw)
    require(source_hashes == fingerprint(source_files(source)), "Project changed while reading")
    root.mkdir(parents=True, exist_ok=False)
    write(root/"verified.net", nets)
    write(root/"policy.json", policy)
    index = copy_project(root/"baseline"/source.stem, source.name, raw)
    with CopySession(binary, index, pcb).open() as editor:
        baseline = snapshot(root/"baseline.json", editor.capture())
    verify_bindings(baseline, info)
    base_files = checked_files(index, raw)
    require(base_files == source_hashes, "Baseline copy changed during capture")
    protected = check_native(index, baseline, info)
    result = explain(baseline, args.pair, pins)
    # The baseline may legitimately miss a length goal. Check all referenced
    # names and metric definitions before making any edits.
    validate_policy_for(baseline, rules)
    baseline.evaluate(baseline, rules, pins)
    write(root/"plan.json", encoded(result))
    plan = result.get("plan")
    layouts, trials, accepted = [baseline], [], []
    for proposal in plan["candidates"] if plan else []:
        key = proposal["name"]
        with stage(binary, key, source, raw) as project:
            after, audit = attempt(binary, project, pcb, baseline, plan, proposal, pins, root/(key+".json"), protected)
            hashes = checked_files(project, raw)
            audit.update(name=key, project=None, temporaryFilesChanged=hashes != source_hashes)
            if after is not None:
                row = after.evaluate(baseline, rules, pins)
                if row["eligible"]:
                    files = source_files(project)
                    require(fingerprint(files) == hashes, "Trial changed before promotion")
                    ready = copy_project(root/key/source.stem, source.name, files)
                    audit.update(project=ready.relative_to(root).as_posix(), files=hashes)
                else:
                    audit.update(status="ineligible", failures=row["failures"])
                layouts.append(after)
                accepted.append(audit)
        trials.append(audit)
        write(root/(key+"-audit.json"), encoded(audit))
    require(source_hashes == fingerprint(source_files(source)), "Source project changed. Do not use this run.")
    record = dict(version=1, pair=args.pair, index=source.name, sourceFiles=source_hashes,
                  policySha256=digest(policy), netSha256=digest(nets), planSha256=digest(encoded(result)),
                  baselineFiles=base_files, attempts=trials)
    if len(layouts) > 1:
        report = report_for(layouts, policy, nets)
        write(root/"compare.html", render(report, layouts).encode("utf-8"))
        write(root/"compare.json", encoded(report))
        selected = report["selected"]
        record.update(decision=report["decision"], selectedProject=accepted[selected-1]["project"] if selected else None)
    else:
        record.update(decision="reject" if plan else result["decision"], selectedProject=None)
    record["ok"] = record["decision"] == "keep"
    write(root/"trial.json", encoded(record))
    return verify(root, source, args.net, args.policy)


def verify(root, source=None, net=None, expected_policy=None):
    """Recompute the decision. A local receipt is a consistency check, not a signature."""
    root = root.resolve(strict=True)
    def local(rel):
        path = root/rel
        require(path.resolve() == path and path.is_relative_to(root) and path.is_file(), f"Missing or redirected {rel}")
        return path

    record = decode(local("trial.json").read_bytes())
    ind = record["index"]
    require(isinstance(ind, str) and Path(ind).name == ind and ind.lower().endswith(".eprj3")
            and record["version"] == 1, "Invalid trial project")
    folder = Path(ind).stem
    policy = local("policy.json").read_bytes()
    nets = local("verified.net").read_bytes()
    pins = read_pin_map(nets)
    require(record["policySha256"] == digest(policy) and record["netSha256"] == digest(nets),
            "Trial inputs changed")
    if source:
        require(fingerprint(source_files(source)) == record["sourceFiles"], "Original project differs")
    if net:
        require(net.read_bytes() == nets, "External netlist differs")
    if expected_policy:
        require(expected_policy.read_bytes() == policy, "External policy differs")
    def project(branch, hashes):
        native = local(f"{branch}/{folder}/{ind}")
        files = source_files(native)
        require(fingerprint(files) == hashes, f"{branch} project files changed")
        require(set(hashes) == set(record["sourceFiles"]) and
                all(hashes[k] == record["sourceFiles"][k] for k in hashes if k.startswith(("sch/","panel/"))),
                "Project inventory or schematic changed")
        return native

    require(record["baselineFiles"] == record["sourceFiles"], "Baseline copy differs from the original inventory")
    baseline = project("baseline", record["baselineFiles"])
    _, info = identity(baseline, source_files(baseline))
    base = Layout.load(local("baseline.json"))
    verify_bindings(base, info)
    protected = check_native(baseline, base, info)
    layouts = [base]
    pair = record["pair"]
    rules = policy_for(pair, policy)
    validate_policy_for(base, rules)
    base.evaluate(base, rules, pins)
    result = explain(base, pair, pins)
    saved = local("plan.json").read_bytes()
    require(digest(saved) == record["planSha256"] and saved == encoded(result), "Plan differs")
    plan, trials, accepted = result.get("plan"), record["attempts"], []
    specs = plan["candidates"] if plan else []
    require(isinstance(trials, list) and len(specs) == len(trials), "Missing trial")
    for spec, attempt_row in zip(specs, trials):
        name = spec["name"]
        require(attempt_row["name"] == name and type(attempt_row["temporaryFilesChanged"]) is bool
                and local(name+"-audit.json").read_bytes() == encoded(attempt_row), f"Wrong attempt {name}")
        if attempt_row["status"] != "verified":
            require(attempt_row["project"] is None and "files" not in attempt_row and not (root/name).exists(),
                    "Unapproved project in result folder")
        checks = attempt_row["checks"]
        rejected = attempt_row["status"] == "rejected" and attempt_row.get("reason")
        if "snapshot" not in attempt_row:
            require(rejected and rejected_after_edit(checks), "Missing candidate readback")
            continue
        require(clean_checks(checks), "Unconfirmed edit checks")
        require(attempt_row["snapshot"] == name+".json"
                and attempt_row["sha256"] == digest(local(name+".json").read_bytes()), "Snapshot changed")
        after = Layout.load(local(name+".json"))
        policy_row = after.evaluate(base, rules, pins)
        if policy_row["eligible"]:
            require(attempt_row["status"] == "verified" and attempt_row["project"] == f"{name}/{folder}/{ind}"
                    and attempt_row["temporaryFilesChanged"], "Incorrect candidate state")
            native = project(name, attempt_row["files"])
            savings = checked_proposal(native, base, after, plan, spec, pins, protected)
        else:
            require(attempt_row["status"] == "ineligible" and attempt_row["failures"] == policy_row["failures"],
                    "Incorrect policy rejection")
            savings = validate_proposal(base, after, plan, spec, pins)
        require(all(attempt_row[k] == v for k,v in savings.items()), f"Savings differ on {name}")
        layouts.append(after)
        accepted.append(attempt_row)
    decision, winner = ("reject" if plan else result["decision"]), None
    if len(layouts) > 1:
        report = report_for(layouts, policy, nets)
        require(local("compare.json").read_bytes() == encoded(report)
                and local("compare.html").read_bytes() == render(report, layouts).encode("utf-8"),
                "Comparison changed. Recheck this trial using the same skill version.")
        decision = report["decision"]
        if decision == "keep":
            winner = accepted[report["selected"] - 1]["project"]
    require(record["decision"] == decision and record["selectedProject"] == winner
            and record["ok"] is (decision == "keep"), "Incorrect trial recommendation")
    return dict(ok=record["ok"], decision=decision, selectedProject=winner, pair=pair, replayed=True,
                **({"reason": result["reason"]} if not plan else {}),
                checkedOriginal=bool(source), checkedNetlist=bool(net), checkedPolicy=bool(expected_policy),
                attempts=[{k:v for k,v in row.items() if k != "files"} for row in trials])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name, hint in (("scan", "Find detours and predict crossings offline"),
                       ("measure", "Offline path check"), ("plan", "Offline shortcut plan")):
        cmd = actions.add_parser(name, help=hint)
        cmd.add_argument("--snapshot", type=Path, required=True)
        if name == "scan":
            cmd.add_argument("--signal", help="Limit the scan to one named net")
        else:
            cmd.add_argument("--pair", required=True, help="U1.8/C3.1 or a series chain for measure")
        cmd.add_argument("--net", type=Path)
        cmd.add_argument("--out-json", type=Path)
        cmd.add_argument("--json", action="store_true")
    live = actions.add_parser("run", help="Try local edits in new headless copies of a closed .eprj3 project")
    live.add_argument("--project", type=Path, required=True)
    live.add_argument("--net", type=Path, required=True, help="Protel 2.0 schematic netlist")
    live.add_argument("--pair", required=True)
    live.add_argument("--policy", type=Path)
    live.add_argument("--out-dir", type=Path, required=True)
    live.add_argument("--cli-bin")
    live.add_argument("--json", action="store_true")
    view = actions.add_parser("report", help="Replay one or more trial folders and draw the checked changes")
    view.add_argument("--dir", type=Path, nargs="+", required=True, help="Completed trial folders")
    view.add_argument("--out-html", required=True, type=Path)
    view.add_argument("--json", action="store_true")
    replay = actions.add_parser("verify", help="Offline readback of project files, snapshots, plan and recommendation")
    replay.add_argument("--dir", type=Path, required=True)
    replay.add_argument("--project", type=Path, help="Independently compare with the closed original project")
    replay.add_argument("--net", type=Path)
    replay.add_argument("--policy", type=Path)
    replay.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action in ("measure", "plan", "scan"):
            layout = Layout.load(args.snapshot)
            net = args.net.read_bytes() if args.net else None
            pins = read_pin_map(net) if net is not None else None
            if args.action == "scan":
                check_source(layout, pins)
                result = dict(ok=True, decision="scan", snapshotSha256=layout.sha,
                              netlistCompared=pins is not None, **scan(layout, args.signal))
            elif args.action == "plan":
                result = explain(layout, args.pair, pins)
            else:
                check_source(layout, pins)
                result = dict(ok=True, decision="measure", pair=args.pair, snapshotSha256=layout.sha,
                              measured=measure(layout, args.pair, {}), netlistCompared=pins is not None)
            if net is not None:
                result["netSha256"] = digest(net)
            if args.out_json:
                write(args.out_json, encoded(result))
        elif args.action == "run":
            result = run(args)
        elif args.action == "report":
            folders = [d.resolve(strict=True) for d in args.dir]
            require(len(set(folders)) == len(folders), "Specify each trial folder once")
            cases = [visual(root, verify(root)) for root in folders]
            write(args.out_html, render_review(cases).encode("utf-8"))
            result = dict(ok=True, decision="report", reviewed=len(cases),
                          decisions=[case["decision"] for case in cases], file=str(args.out_html))
        else:
            result = verify(args.dir, args.project, args.net, args.policy)
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, OSError, OverflowError, RecursionError) as exc:
        result = dict(ok=False, decision="stop", error=str(exc))
        if isinstance(exc, Unmeasurable):
            result["decision"] = "unknown"
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(result["decision"], result.get("pair", ""), result.get("selectedProject") or "")
        if result.get("decision") == "report":
            print(result["file"], " / ".join(result["decisions"]))
        if result.get("reason") or result.get("error"):
            print(result.get("reason") or result.get("error"))
        if "netlistCompared" in result:
            print("已核对独立网表" if result["netlistCompared"] else "未独立核对原理图网表")
        if result["decision"] == "scan":
            print("同网焊盘对", result["checkedPairs"], "组，进入路径筛查", result["screenedPairs"],
                  "组。未见异网中心线相交仍需检查焊盘、间距、铺铜和回流。")
            for row in result["candidates"]:
                names = "、".join(row["directionsWithoutCrossing"])
                risk = "　存在方向与 " + "、".join(row["crossingNets"]) + " 相交" if row["crossingNets"] else ""
                print(row["pair"], row["net"], f'预计可缩短 {row["savedPathMm"]:.3f} mm',
                      "未见交叉 " + names if names else "全部方向相交", risk)
            if not result["candidates"]:
                print("没有可缩短的候选。用 --json 查看跳过原因。")
        if "measured" in result:
            route = result["measured"]
            for leg in route["legs"]:
                print(leg["net"], leg["from"], "→", leg["to"], f'{leg["lengthMm"]:.3f} mm',
                      "有同网铺铜，另查平面" if leg["sameNetPour"] else "")
            print(f'显式走线 {route["lengthMm"]:.3f} mm，换层 {route["switches"]} 次。未计铜面、孔深和器件内部。')
        for proposed in (result.get("plan") or {}).get("candidates", []):
            print(proposed["name"], f'预计路径 {proposed["expectedPathMm"]:.3f} mm，待在副本复验')
            for hit in proposed["crossings"]:
                print(f'  预计与 {hit["net"]} 在 L{hit["layer"]} 相交，坐标 {hit["pointMm"]} mm')
        for attempt_row in result.get("attempts", []):
            message = attempt_row.get("reason") or " | ".join(attempt_row.get("failures", []))
            print(attempt_row["name"], attempt_row["status"], message)
            if attempt_row["status"] == "rejected":
                gate = attempt_row["checks"].get("after") or attempt_row["checks"].get("before") or {}
                print("临时副本已丢弃。DRC", gate.get("state"), "问题数", gate.get("totalCount"), "飞线", gate.get("ratlines"))
    return 0 if result["ok"] else (2 if result["decision"] == "stop" else 1)


if __name__ == "__main__":
    sys.exit(main())
