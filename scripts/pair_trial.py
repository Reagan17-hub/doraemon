#!/usr/bin/env python3
"""Examine both sides of a JLCEDA differential pair and try a common fan-in on copies."""

from __future__ import annotations

import argparse
import json
import zipfile
import zlib
from pathlib import Path

import plane_trial as copper
from layout_compare import Layout, decode, digest, read_pin_map, require, write
from layout_support import pair_plan as pair
from layout_support.editor import sessions
from layout_support.plane_review import TEMPLATE, fill_template
from trace_trial import assert_scope, encoded


def edit_pair(editor, layout, plan, edit):
    editor.owned(sessions(editor.binary))
    config = dict(
        **editor.scope,
        copyName=editor.index.stem,
        pair=plan["pair"],
        nets=plan["nets"],
        remove=edit["remove"],
        add=edit["add"],
    )
    receipt = editor.invoke("route_pair_trial", "__PAIR_TRIAL__", config)
    if receipt.get("ok") is True:
        require(all(receipt.get(k) == v for k, v in editor.scope.items()), "Wrong PCB after pair routing")
    return receipt


def render(layout, plane, rules, plan, record):
    """Embed only geometry, limits and text in the standalone comparison."""
    data = {
        "rules": rules,
        "base": plan["baseline"],
        "positions": plan["positions"],
        "shortlist": [item["name"] for item in plan["shortlist"]],
        "attempts": [
            {
                "name": row["name"],
                "status": row["status"],
                "after": row["checks"]["after"],
                "project": row.get("project"),
                "snapshotSha256": row.get("snapshotSha256"),
                "gerberSha256": row.get("registration", {}).get("gerberSha256"),
            }
            for row in (record or {}).get("attempts", [])
        ],
        "decision": record["decision"] if record else "preview",
        "selection": (record or {}).get("selectedFile"),
        "comparison": (record or {}).get("comparison"),
        "selected": (record or {}).get("selectedProject"),
        "stop": plan["stop"],
        "snapshot": layout.sha,
        "artwork": layout.data["planeExport"]["gerberSha256"],
        "rings": plane.rings,
        "holes": plane.holes,
        "bounds": layout.data["board_outline"],
        "pads": list(layout.pads.values()),
        "other": [
            [t["x1_mm"], t["y1_mm"], t["x2_mm"], t["y2_mm"], t["width_mm"], t["net"]]
            for t in layout.data["tracks"]
            if t["layer"] == 1 and t["net"] not in plan["nets"]
        ],
    }
    return fill_template(TEMPLATE.with_name("pair-trial.template.html"), data)


METHOD = copper.TrialMethod("pair-", pair.policy, pair.audit, render, edit_pair, False)


def inventory(view, raw):
    expected = read_pin_map(raw)
    require(
        view.pinmap == {name: set(pins) for name, pins in expected.items()},
        "Pin connections differ from the independent schematic netlist",
    )
    return {
        "ok": True,
        "decision": "list",
        "pairs": pair.listing(view),
        "snapshotSha256": view.sha,
        "netSha256": digest(raw),
        "drc": view.data.get("drc"),
        "ratlines": view.data.get("ratlines"),
    }


def compare(args):
    """A different input artifact is not a different PCB. Keep the immutable board context."""
    raw = args.net.read_bytes()
    nets = read_pin_map(raw)
    limits = args.policy.read_bytes()
    rules = pair.policy(decode(limits))

    def load(snapshot, gerber):
        view = Layout.load(snapshot)
        art = copper.read_archive(gerber)
        return copper.assess(view, art, rules, nets)

    require(1 <= len(args.candidate) <= 16, "Compare one to sixteen candidates at a time")
    reference = load(args.snapshot, args.gerber)
    plan = pair.audit(reference.layout, reference.plane, rules, explore=False)
    names = [args.snapshot.stem] + [file.stem for file, _ in args.candidate]
    require(len({n.casefold() for n in names}) == len(names), "Use distinct snapshot names for comparison")

    def identify(evidence, name):
        return {
            "name": name,
            "snapshotSha256": evidence.layout.sha,
            "gerberSha256": evidence.registration["gerberSha256"],
        }

    def selected(view):
        return [t for t in view.data["tracks"] if t["net"] in plan["nets"]]

    plan["baseline"].update(identify(reference, names[0]))
    for name, (snapshot, archive) in zip(names[1:], args.candidate):
        item = load(snapshot, archive)
        assert_scope(reference.layout, item.layout, nets)
        copper.check_change(
            reference.layout,
            item.layout,
            {"remove": selected(reference.layout), "add": selected(item.layout)},
        )
        require(
            item.registration["referenceSha256"] == reference.registration["referenceSha256"],
            "Bottom artwork, holes or reference copper changed",
        )
        row = pair.audit(item.layout, item.plane, rules, explore=False)["baseline"]
        plan["positions"].append(dict(**identify(item, name), **row))

    def rank(row):
        return (
            row["localSkewMm"],
            row["skewMm"],
            max(row[k]["outsideMm"] for k in pair.LANES),
            max(row[k]["lengthMm"] for k in pair.LANES),
        )

    rows = [plan["baseline"], *plan["positions"]]
    # Use the same display precision for ranking as for the report. Hard limits were
    # applied earlier, before reporting. Exact ties keep input order (baseline first).
    ranking = sorted((r for r in rows if r["eligible"]), key=lambda r: tuple(round(n, 6) for n in rank(r)))
    selected_file = ranking[0]["name"] if ranking else None
    decision = "reject" if not ranking else "unchanged" if selected_file == names[0] else "recommend"
    result = dict(
        ok=bool(ranking),
        decision=decision,
        selectedFile=selected_file,
        comparison={
            "ranking": [r["name"] for r in ranking],
            "priorities": ["localSkewMm", "skewMm", "worstOutsideMm", "worstLengthMm"],
        },
        netSha256=digest(raw),
        policySha256=digest(limits),
        **plan,
    )
    if args.out_html:
        write(args.out_html, render(reference.layout, reference.plane, rules, plan, result))
    if args.out_json:
        write(args.out_json, encoded(result))
    return result


def run(args):
    if args.action == "compare":
        return compare(args)
    if args.action == "list":
        result = inventory(Layout.load(args.snapshot), args.net.read_bytes())
        if args.out_json:
            write(args.out_json, encoded(result))
        return result
    if args.action == "capture":
        args.signal = None
        args.margin_mm = args.terminal_mm = 0.0
        result = copper.run(args, METHOD)
        result["pairs"] = pair.listing(Layout.load(args.out_dir / "baseline.json"))
        return result
    return copper.run(args, METHOD)


def show(result):
    decision = result["decision"]
    if decision == "stop":
        print("stop", result["error"])
        return
    if decision in ("list", "capture"):
        print(decision, len(result["pairs"]), "组原生差分对。仅清点，不判定电气性能。")
        for row in result["pairs"]:
            print(
                row["pair"],
                *[f"{s['net']} {' / '.join(s['pads'])}" for s in (row["positive"], row["negative"])],
            )
        return
    print(decision, result["pair"], result.get("selectedProject") or result.get("selectedFile") or "")

    def print_row(title, row):
        p, n = row["positive"], row["negative"]
        local = "未判定" if row["localSkewMm"] is None else f"{row['localSkewMm']:.5f} mm"
        print(
            f"{title}  P {p['lengthMm']:.5f} mm  N {n['lengthMm']:.5f} mm  "
            f"终点差 {row['skewMm']:.5f} mm  沿途最大差 {local}"
        )
        print(
            f"对内最近边距 {row['minGapMm']:.5f} mm  窗外累计 P / N "
            f"{p['outsideMm']:.5f} / {n['outsideMm']:.5f} mm",
            *row["blocked"],
        )
        for lane in (p, n):
            if "parallel" not in lane:
                continue
            nearest = (
                f"{lane['otherNet']}  {lane['otherGapMm']:.5f} mm"
                if lane["otherGapMm"] is not None
                else "无其他顶层走线"
            )
            neighbours = lane["parallel"]["neighbours"]
            suffix = "" if neighbours else "  观察范围内无并行段"
            print(f"{lane['net']}  最近邻线 {nearest}{suffix}")
            for other in neighbours:
                print(
                    f"并行 {lane['net']} / {other['net']}  最长 {other['longestMm']:.5f} mm"
                    f"  累计 {other['totalMm']:.5f} mm"
                )

    print_row(result["baseline"].get("name", "原版"), result["baseline"])
    if result.get("comparison"):
        for row in result["positions"]:
            print_row(row["name"], row)
        print(
            "只读比较。依次查看沿途差、终点差、最差单根窗外累计和最长线。"
            if result["selectedFile"]
            else "所有方案都未满足条件，未修改工程。"
        )
        print("仅核对几何，阻抗、时延、串扰和实物信号质量待验证。")
        return
    if result.get("stop"):
        print(result["stop"])
    if result.get("positions"):
        print(
            "预筛", len(result["positions"]), "个位置，优先试修", *[x["name"] for x in result["shortlist"]]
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
        if item.get("measured"):
            print_row("重开", item["measured"])
    print("仅核对指定差分对的走线几何与参考地投影。阻抗、传播时延和实物信号质量待验证。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(required=True, dest="action")
    docs = {
        "list": "Read declared pair names, polarity, pads, widths and locks from a snapshot",
        "capture": "Collect paired evidence from a closed project copy with no edits",
        "check": "Check a pair against explicit limits and bottom Gerber geometry",
        "compare": "Compare real exports without editing, keeping everything outside the pair fixed",
        "plan": "Screen symmetric 45-degree fan-ins offline",
        "run": "Trial up to two candidates in temporary JLCEDA copies, then reopen and verify",
        "verify": "Recompute the result and check saved copies without EDA",
        "report": "Verify the trial and reproduce the interactive HTML",
    }
    for action, title in docs.items():
        p = subs.add_parser(action, help=title, description=title)
        replay = action in ("verify", "report")
        p.add_argument("--json", action="store_true")
        p.add_argument(
            "--net", type=Path, required=not replay, help="Independent schematic Protel2 netlist"
        )
        if action == "capture":
            p.add_argument("--reference", required=True, help="Verified L2 ground net")
        elif action != "list":
            p.add_argument(
                "--policy", type=Path, required=not replay, help="Pair endpoints and limits in mm"
            )
        if action in ("list", "check", "plan", "compare"):
            p.add_argument("--snapshot", type=Path, required=True)
            p.add_argument("--out-json", type=Path)
            if action != "list":
                p.add_argument("--gerber", type=Path, required=True)
                p.add_argument("--out-html", type=Path)
            if action == "compare":
                p.add_argument(
                    "--candidate",
                    type=Path,
                    action="append",
                    required=True,
                    nargs=2,
                    metavar=("SNAPSHOT", "GERBER"),
                    help="Repeat for each paired export",
                )
        else:
            p.add_argument("--project", type=Path, required=not replay, help="Original local .eprj3 index")
            if replay:
                p.add_argument("--dir", required=True, type=Path)
                if action == "report":
                    p.add_argument("--out-html", required=True, type=Path)
            else:
                p.add_argument("--out-dir", required=True, type=Path)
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
        result = {"ok": False, "decision": "stop", "error": str(exc)}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    else:
        show(result)
    return 2 if result["decision"] == "stop" else 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
