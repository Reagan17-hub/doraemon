#!/usr/bin/env python3
"""Compare ground coverage and try equal-length bends in isolated JLCEDA file projects."""

from __future__ import annotations

import argparse
import json
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import trace_trial as trial
from eda_invoke import resolve_cli_bin
from layout_compare import (
    Layout,
    canonical,
    decode,
    digest,
    read_pin_map,
    require,
    write,
)
from layout_support import plane_binding as binding
from layout_support.editor import CopySession, unopened
from layout_support.native import check_native
from layout_support.plane_gerber import MAX_ZIP
from layout_support.plane_plan import LENGTH_EPS, audit, policy, scan
from layout_support.plane_review import render, render_scan
from layout_support.shorten import check_change, exact_key, track_key


@dataclass(frozen=True)
class TrialMethod:
    """Geometry-specific parts of a copy, re-open and replay trial."""

    prefix: str
    policy: Callable
    audit: Callable
    render: Callable
    edit: Callable
    preserve_length: bool
    translation: Callable | None = None
    check_translation: Callable | None = None
    inspect_export: Callable | None = None
    resolve_change: Callable | None = None
    strict_lines: bool = False

    @property
    def line_key(self):
        return exact_key if self.strict_lines else track_key

    def delta(self, before, after, edit):
        """Choose a predeclared physical edit. All methods still check the entire copper inventory."""
        return self.resolve_change(before, after, edit) if self.resolve_change else edit


BENDS = TrialMethod(
    "bend-", policy, audit, render, lambda editor, now, plan, edit: editor.edit(now, plan, edit), True
)


@dataclass
class Evidence:
    layout: Layout
    archive: bytes
    plane: object
    registration: dict
    protected: tuple | None = None
    hashes: dict | None = None

    def describe(self):
        return dict(snapshotSha256=self.layout.sha, files=self.hashes, registration=self.registration)

    def accepted(self):
        """A clean editor check may still fail a method's post-export screen."""
        return self.registration.get("exportPassed", True) is True


def read_archive(path):
    require(path.is_file() and path.stat().st_size <= MAX_ZIP, "Use a paired ZIP up to 32 MiB")
    return path.read_bytes()


def assess(layout, archive, rules, nets, index=None, source=None, *, method=BENDS):
    trial.check_source(layout, nets)
    plane, meta = binding.load_plane(layout, archive, rules["reference"])
    if method.inspect_export:
        meta.update(method.inspect_export(layout, archive, rules))
        require(type(meta.get("exportPassed")) is bool, "Missing export verdict")
    evidence = Evidence(layout, archive, plane, meta)
    if index is not None:
        files = trial.source_files(index)
        _, info = trial.identity(index, files)
        trial.verify_bindings(layout, info)
        movable = method.translation(rules) if method.translation else None
        require(not movable or method.check_translation, "Missing placement checks")
        evidence.protected = (
            check_native(index, layout, info, translate=movable, strict_lines=method.strict_lines),
            binding.native_plane(index, info, layout, plane),
        )
        evidence.hashes = trial.checked_files(index, source)
        require(evidence.hashes == trial.fingerprint(files), "Project changed while reading")
    return evidence


def read_capture(binary, index, pcb, key, source, rules, nets, method=BENDS):
    with CopySession(binary, index, pcb).open() as editor:
        snap = editor.capture()
        export = editor.invoke(
            "export_plane", "__PLANE_EXPORT__", dict(net=rules["reference"], **editor.scope)
        )
        require(export.get("projectId") == editor.scope["projectId"], "Unexpected export project")
        paired, archive = binding.bind(snap, export)
    data = (canonical(paired) + "\n").encode("utf8")
    layout = Layout(Path(key + ".json"), paired, digest(data))
    return assess(layout, archive, rules, nets, index, source, method=method)


def planning(base, rules, method, *, explore=True):
    # A failing original export must not block a slightly longer, qualifying repair.
    flags = {"export_passed": base.accepted()} if method.inspect_export else {}
    return method.audit(base.layout, base.plane, rules, explore=explore, **flags)


def comparison(base, changed, edit, plan, rules, nets, method=BENDS):
    if method.check_translation:
        method.check_translation(base, changed, rules, nets, edit)
    else:
        trial.assert_scope(base.layout, changed.layout, nets)
    check_change(base.layout, changed.layout, method.delta(base.layout, changed.layout, edit), key=method.line_key)
    # An excluded export has no published project. Replay its paired layers and
    # require the same failing screen. A selectable project always needs both native bindings.
    excluded_archive = (method.inspect_export and not changed.accepted()
                        and changed.protected is None and changed.hashes is None)
    require(excluded_archive or base.protected == changed.protected,
            "Changed protected records or native ground geometry")
    require(
        base.registration["referenceSha256"] == changed.registration["referenceSha256"],
        "Exported ground geometry changed",
    )
    result = method.audit(changed.layout, changed.plane, rules, explore=False)["baseline"]
    expected = next(x for x in plan["positions"] if x["name"] == edit["name"])
    require(
        result["eligible"]
        and (
            not method.preserve_length
            or abs(result["lengthMm"] - plan["baseline"]["lengthMm"]) <= LENGTH_EPS
        )
        and canonical(result)
        == canonical({k: v for k, v in expected.items() if k not in ("name", "original", "launchMm")}),
        "Reopened route differs from the projected position or no longer qualifies",
    )
    return result


def validate_checks(checks):
    require(
        isinstance(checks, dict)
        and set(checks) == {"before", "after"}
        and all(
            isinstance(row, dict)
            and isinstance(row.get("violations"), list)
            and len(row["violations"]) <= 8
            for row in checks.values()
        )
        and trial.clean_gate(checks["before"]),
        "Expected a clean initial native check",
    )
    row = checks["after"]
    if trial.clean_gate(row):
        return True
    require(
        row.get("ok") is False
        and row.get("state") in ("passed", "failed")
        and all(type(row.get(k)) is int and row[k] >= 0 for k in ("totalCount", "failedItems", "ratlines"))
        and (
            row["state"] == "failed"
            or row["totalCount"]
            or row["failedItems"]
            or row["ratlines"]
            or row["violations"]
        ),
        "Incomplete or ambiguous DRC and ratline receipt",
    )
    return False


def attempt(binary, index, pcb, raw, base, plan, edit, rules, nets, method=BENDS):
    with CopySession(binary, index, pcb).open() as editor:
        now = Layout(index, editor.capture(), "")
        trial.assert_scope(base.layout, now, nets)
        require(
            sorted(map(method.line_key, now.data["tracks"]))
            == sorted(map(method.line_key, base.layout.data["tracks"])),
            "Working copy differs from baseline",
        )
        receipt = method.edit(editor, now, plan, edit)
    checks = {k: receipt[k] for k in ("before", "after")}
    passed = validate_checks(checks)
    require(receipt.get("saved") is passed and receipt.get("ok") is passed, "Uncertain edit result")
    if not passed:
        return checks, None
    result = read_capture(binary, index, pcb, edit["name"], raw, rules, nets, method)
    delta = method.delta(base.layout, result.layout, edit)
    require(
        all(type(receipt.get(k)) is int for k in ("removed", "added"))
        and receipt["added"] == len(delta["add"]) and receipt["removed"] == len(delta["remove"]),
        f"Missing or additional edits. Editor removed/added {receipt.get('removed')}/{receipt.get('added')}, "
        f"expected {len(delta['remove'])}/{len(delta['add'])} after reopen",
    )
    return checks, result


def outcome(base, plan, rules, nets, name, checks, candidates, mode, method=BENDS):
    attempts = []
    edits = plan["shortlist"]
    require(len(checks) == len(edits) == len(candidates), "Incomplete trial evidence")
    chosen = None
    for edit, control, changed in zip(edits, checks, candidates):
        key = edit["name"]
        passed = validate_checks(control)
        require(passed == (changed is not None), "Contradictory trial record")
        item = dict(name=key, status="rejected", checks=control)
        if passed:
            measured = comparison(base, changed, edit, plan, rules, nets, method)
            if method.resolve_change:
                delta = method.delta(base.layout, changed.layout, edit)
                item.update(removed=len(delta["remove"]), added=len(delta["add"]))
            path = f"{key}/{Path(name).stem}/{name}"
            if changed.accepted():
                item.update(status="verified", measured=measured, project=path, **changed.describe())
                if chosen is None:
                    chosen = path
            else:
                item.update(status="review", measured=measured, registration=changed.registration,
                            snapshotSha256=changed.layout.sha)
        attempts.append(item)
    unchanged = base.accepted() and plan["baseline"]["eligible"]
    decision = "keep" if chosen else "unchanged" if unchanged else "reject"
    return dict(
        version=1,
        action=mode,
        decision=decision,
        selectedProject=chosen,
        index=name,
        baseline=base.describe(),
        attempts=attempts,
    )


def coverage(evidence, rules):
    result = scan(
        evidence.layout, evidence.plane, rules["reference"], rules["marginMm"], rules["terminalMm"]
    )
    keys = ("totalPairs", "checkedPairs", "unresolvedPairs", "flaggedPairs", "groups")
    return {k: result[k] for k in keys}


def assemble(base, plan, rules, nets, name, controls, candidates, mode, net_data, limits, method=BENDS):
    result = outcome(base, plan, rules, nets, name, controls, candidates, mode, method)
    result["coverage"] = {"before": coverage(base, rules)}
    winner = next((c for c in candidates if c and c.accepted()), None)
    if winner:
        result["coverage"]["after"] = coverage(winner, rules)
    report = method.render(base.layout, base.plane, rules, plan, result)
    result.update(
        planSha256=digest(trial.encoded(plan)),
        reportSha256=digest(report),
        netSha256=digest(net_data),
        policySha256=digest(limits),
    )
    return result, report


def persist(root, key, evidence, files, index):
    require(evidence.hashes == trial.fingerprint(files), "Copy modified before publication")
    if key == "baseline" or evidence.accepted():
        trial.copy_project(root / key / Path(index).stem, index, files)
    write(root / (key + ".json"), (canonical(evidence.layout.data) + "\n").encode("utf8"))
    write(root / (key + ".zip"), evidence.archive)


def live(args, method=BENDS):
    require(not args.project.is_symlink(), "Select an ordinary project index")
    source = args.project.resolve(strict=True)
    root = args.out_dir.resolve()
    require(
        not root.exists()
        and not root.is_relative_to(source.parent)
        and not any(d.exists() and d.samefile(source.parent) for d in root.parents),
        "Choose a fresh output folder outside the project",
    )
    net_data = args.net.read_bytes()
    nets = read_pin_map(net_data)
    if args.action == "capture":
        rules = dict(reference=args.reference)
    else:
        limits = args.policy.read_bytes()
        rules = method.policy(decode(limits))
    binary = resolve_cli_bin(args.cli_bin)
    unopened(binary, source)
    raw = trial.source_files(source)
    pcb, _ = trial.identity(source, raw)
    initial = trial.fingerprint(raw)
    require(initial == trial.fingerprint(trial.source_files(source)), "Source changed while reading")
    with trial.stage(binary, "baseline", source, raw) as copy:
        capture_method = BENDS if args.action == "capture" else method
        base = read_capture(binary, copy, pcb, "baseline", raw, rules, nets, capture_method)
        require(base.hashes == initial, "Baseline changed on open")
    if args.action == "capture":
        result = screen(args, base, net_data)
        unopened(binary, source)
        require(initial == trial.fingerprint(trial.source_files(source)), "Original changed during capture")
        root.mkdir(parents=True, exist_ok=False)
        write(root / "baseline.json", (canonical(base.layout.data) + "\n").encode("utf8"))
        write(root / "baseline.zip", base.archive)
        write(root / "verified.net", net_data)
        write(root / "scan.json", trial.encoded(result))
        return result
    plan = planning(base, rules, method)
    controls, candidates, saved = [], [], []
    for edit in plan["shortlist"]:
        with trial.stage(binary, edit["name"], source, raw) as index:
            checks, changed = attempt(binary, index, pcb, raw, base, plan, edit, rules, nets, method)
            controls.append(checks)
            candidates.append(changed)
            if changed:
                comparison(base, changed, edit, plan, rules, nets, method)
                saved.append((edit["name"], changed, trial.source_files(index)))
    record, report = assemble(
        base, plan, rules, nets, source.name, controls, candidates, args.action, net_data, limits, method
    )
    unopened(binary, source)
    require(initial == trial.fingerprint(trial.source_files(source)), "Original changed during the trial")
    # Do not publish a trial project until all copies have closed and the complete set has been checked.
    root.mkdir(parents=True, exist_ok=False)
    write(root / "policy.json", limits)
    write(root / "verified.net", net_data)
    for key, case, files in [("baseline", base, raw), *saved]:
        persist(root, key, case, files, source.name)
    write(root / "plan.json", trial.encoded(plan))
    write(root / "review.html", report)
    write(root / "trial.json", trial.encoded(record))
    return verify(root, source, args.net, args.policy, method=method)[0]


def verify(directory, project=None, net=None, external_policy=None, *, method=BENDS):
    """Rebuild the decision and report from saved native files, without invoking EDA."""
    root = directory.resolve(strict=True)

    def local(rel):
        path = root / rel
        require(
            path.resolve() == path and path.is_relative_to(root) and path.is_file(),
            f"Missing or redirected {rel}",
        )
        return path

    blob = local("trial.json").read_bytes()
    record = decode(blob)
    name, mode = record["index"], record["action"]
    require(
        isinstance(name, str)
        and Path(name).name == name
        and not any(c in name for c in "\\/:")
        and name.lower().endswith(".eprj3")
        and Path(name).stem not in (".", "..")
        and mode == "run",
        "Invalid plane trial index",
    )
    net_data, limits = local("verified.net").read_bytes(), local("policy.json").read_bytes()
    nets, rules = read_pin_map(net_data), method.policy(decode(limits))
    if net:
        require(net.read_bytes() == net_data, "External netlist differs")
    if external_policy:
        require(external_policy.read_bytes() == limits, "External policy differs")

    def index(key):
        return local(f"{key}/{Path(name).stem}/{name}")

    original = trial.source_files(index("baseline"))
    if project:
        require(
            trial.fingerprint(trial.source_files(project)) == trial.fingerprint(original),
            "External project differs",
        )

    def load(key):
        view = Layout.load(local(key + ".json"))
        return assess(view, read_archive(local(key + ".zip")), rules, nets, index(key), original, method=method)

    base = load("baseline")
    require(trial.fingerprint(original) == base.hashes, "Baseline changed")
    plan = planning(base, rules, method)
    require(local("plan.json").read_bytes() == trial.encoded(plan), "Plan differs from recomputation")
    edits = plan["shortlist"]
    require(len(record["attempts"]) == len(edits), "Missing trial results")
    controls, candidates = [], []
    expected = set()
    for edit, item in zip(edits, record["attempts"]):
        key = edit["name"]
        checks = item["checks"]
        passed = validate_checks(checks)
        controls.append(checks)
        if passed and item.get("status") == "review" and method.inspect_export:
            rejected = assess(Layout.load(local(key + ".json")), read_archive(local(key + ".zip")),
                              rules, nets, method=method)
            require(not rejected.accepted(), "An eligible copy must have native evidence")
            candidates.append(rejected)
            expected.update([key + ".json", key + ".zip"])
        elif passed:
            candidates.append(load(key))
            expected.update([key, key + ".json", key + ".zip"])
        else:
            candidates.append(None)
    require(
        {p.name for p in root.iterdir() if p.name.casefold().startswith(method.prefix)} == expected,
        "Unexpected or missing candidate evidence",
    )
    rebuilt, report = assemble(
        base, plan, rules, nets, name, controls, candidates, mode, net_data, limits, method
    )
    require(local("review.html").read_bytes() == report, "Report differs from recomputation")
    require(trial.encoded(rebuilt) == blob, "Trial receipt or linked evidence differs from recomputation")
    result = dict(
        ok=rebuilt["decision"] in ("keep", "unchanged"),
        decision=rebuilt["decision"],
        pair=rules["pair"],
        baseline=plan["baseline"],
        stop=plan["stop"],
        coverage=rebuilt["coverage"],
        selectedProject=rebuilt["selectedProject"],
        attempts=rebuilt["attempts"],
        replayed=True,
        checkedOriginal=bool(project),
        checkedNetlist=bool(net),
        checkedPolicy=bool(external_policy),
    )
    if method.inspect_export:
        result["registration"] = base.registration
    return result, report


def screen(args, e, net_data):
    return dict(
        ok=True,
        decision=args.action,
        registration=e.registration,
        netSha256=digest(net_data),
        **scan(e.layout, e.plane, args.reference, args.margin_mm, args.terminal_mm, args.signal),
    )


def offline(args, method=BENDS):
    rules = (
        dict(reference=args.reference)
        if args.action == "scan"
        else method.policy(decode(args.policy.read_bytes()))
    )
    net_data = args.net.read_bytes()
    e = assess(Layout.load(args.snapshot), read_archive(args.gerber), rules, read_pin_map(net_data), method=method)
    if args.action == "scan":
        result = screen(args, e, net_data)
        if args.out_html:
            write(args.out_html, render_scan(e.layout, e.plane, result))
        if args.out_json:
            write(args.out_json, trial.encoded(result))
        return result
    plan = planning(e, rules, method, explore=args.action == "plan")
    ok = (plan["baseline"]["eligible"] and e.accepted()) or args.action == "plan"
    result = dict(
        ok=ok,
        decision="plan" if args.action == "plan" else "clear" if ok else "review",
        registration=e.registration,
        netSha256=digest(net_data),
        **plan,
    )
    if args.out_html:
        record = result if method.inspect_export else None
        write(args.out_html, method.render(e.layout, e.plane, rules, plan, record))
    if args.out_json:
        write(args.out_json, trial.encoded(result))
    return result


def run(args, method=BENDS):
    if args.action in ("scan", "check", "plan"):
        return offline(args, method)
    if args.action in ("run", "capture"):
        return live(args, method)
    result, report = verify(args.dir, args.project, args.net, args.policy, method=method)
    if args.action == "report":
        write(args.out_html, report)
        result["ok"] = True  # report creation, independent of the decision
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Inspect L1 routes over L2 ground. Slide equal-length bends on copies."
    )
    subs = parser.add_subparsers(required=True, dest="action")
    docs = dict(
        scan="Find pad pairs with interrupted bottom ground under top traces",
        check="Read paired evidence and check one routed signal",
        plan="Preview equal-length bends without an editor",
        capture="Export a paired snapshot and Gerber from a copy. No edits.",
        run="Trial the two best eligible positions on independent copies",
        verify="Replay the original decision with no EDA calls",
        report="Verify and save the offline HTML at a new path",
    )
    for action, doc in docs.items():
        p = subs.add_parser(action, help=doc, description=doc)
        replay = action in ("verify", "report")
        p.add_argument("--net", type=Path, required=not replay, help="Independent schematic netlist")
        if action in ("scan", "capture"):
            p.add_argument("--reference", required=True, help="Actual ground net on L2")
            p.add_argument("--signal", help="Optional signal to inspect")
            p.add_argument("--margin-mm", type=float, default=0.0)
            p.add_argument("--terminal-mm", type=float, default=0.0)
        else:
            p.add_argument(
                "--policy", type=Path, required=not replay, help="Signal, reference and trial limits"
            )
        p.add_argument("--json", action="store_true")
        if action in ("scan", "check", "plan"):
            p.add_argument("--snapshot", type=Path, required=True)
            p.add_argument("--gerber", type=Path, required=True)
            p.add_argument("--out-json", type=Path)
            p.add_argument("--out-html", type=Path)
        else:
            p.add_argument("--project", type=Path, required=not replay, help="Original .eprj3 index")
            if replay:
                p.add_argument("--dir", type=Path, required=True)
                if action == "report":
                    p.add_argument("--out-html", type=Path, required=True)
            else:
                p.add_argument("--out-dir", type=Path, required=True)
                p.add_argument("--cli-bin")
    args = parser.parse_args(argv)
    try:
        result = run(args)
    except (
        OSError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        AttributeError,
        ArithmeticError,
        RuntimeError,
        zipfile.BadZipFile,
        zlib.error,
    ) as exc:
        result = dict(ok=False, decision="stop", error=str(exc))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    elif result["decision"] == "stop":
        print("stop", result["error"])
    elif result["decision"] in ("capture", "scan"):
        print(
            result["decision"],
            result["reference"],
            "已检查",
            result["checkedPairs"],
            "对，需复查",
            result["flaggedPairs"],
            "对，未判定",
            result["unresolvedPairs"],
            "对",
        )
        print("按同网相同折线区间汇总", len(result["groups"]), "处")
        for region in result["groups"]:
            print(
                region["net"],
                region["pairs"][0],
                "等" if len(region["pairs"]) > 1 else "",
                len(region["pairs"]),
                "对",
                f"缺口合计 {sum(g['lengthMm'] for g in region['gaps']):.4f} mm，"
                f"含边缘不足 {region['lengthMm']:.4f} mm",
                region["points"],
            )
        for item in result["unresolved"][:8]:
            print("未判定", item["net"], item.get("pair", ""), item["reason"])
        print("焊盘对可能共用一段线，长度不能直接相加。请按网络和缺口坐标复查。")
    else:
        print(result["decision"], result["pair"], result.get("selectedProject") or "")
        row = result["baseline"]
        print(
            f"基线走线 {row['lengthMm']:.4f} mm，中心缺口 {row['gapMm']:.4f} mm，含边缘不足区间 {row['riskMm']:.4f} mm"
        )
        for g in row["gaps"]:
            print(
                "端点单列 " + g["terminal"] if g["terminal"] else "需复查", g["points"], g["lengthMm"], "mm"
            )
        if result.get("stop"):
            print(result["stop"])
        if result.get("positions"):
            print(
                "预筛",
                len(result["positions"]),
                "个位置，优先试修",
                *[p["name"] for p in result["shortlist"]],
            )
        for item in result.get("attempts", []):
            print(
                item["name"],
                item["status"],
                "DRC",
                item["checks"]["after"]["totalCount"],
                "飞线",
                item["checks"]["after"]["ratlines"],
            )
        if result.get("coverage", {}).get("after"):
            after = result["coverage"]["after"]
            print("选中版仍提示", len(after["groups"]), "处，未判定", after["unresolvedPairs"], "对。")
        print("几何复核，端点另查。未测量实际回流与电气性能。")
    return 2 if result["decision"] == "stop" else 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
