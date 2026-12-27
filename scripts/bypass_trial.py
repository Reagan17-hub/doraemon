#!/usr/bin/env python3
"""Compare a bypass capacitor and both local leads. Trial approved translations on isolated JLCEDA copies."""

from __future__ import annotations

import argparse
import json
import zipfile
import zlib
from pathlib import Path

import plane_trial as copper
from layout_compare import Layout, decode, digest, read_pin_map, require, write
from layout_support import bypass_plan as bypass
from layout_support.editor import sessions
from layout_support.plane_review import TEMPLATE, fill_template
from trace_trial import encoded


def edit_cap(editor, layout, plan, edit):
    editor.owned(sessions(editor.binary))
    pins = [layout.pads[k] for k in plan["pair"].split("/")]
    config = dict(
        **editor.scope,
        copyName=editor.index.stem,
        pins=pins,
        nets=plan["nets"],
        cap=layout.parts[edit["ref"]],
        ic=layout.parts[pins[0]["ref"]],
        **edit,
    )
    receipt = editor.invoke("route_bypass_trial", "__BYPASS_TRIAL__", config)
    if receipt.get("ok") is True:
        require(all(receipt.get(k) == v for k, v in editor.scope.items()), "Wrong PCB after bypass trial")
    return receipt


def inspect_export(layout, archive, rules):
    from layout_support.bypass_legend import inspect

    result = inspect(archive, rules["minTextGapMm"])
    require(result["maskOpenings"] == len(layout.pads), "Top mask and pad count differ")
    if "printProfile" in rules:
        from layout_support.bypass_print import lettering

        check = lettering(archive, rules["printProfile"])
        # Translating an existing label cannot enlarge its font. Do not publish
        # a "repair" for undersized text or a different count of connected marks.
        require(check["clear"], "Review mark count, height and stroke with legend --print-profile first")
        result["lettering"] = {k: v for k, v in check.items() if k != "marks"}
    return dict(legend=result, exportPassed=result["clear"])


def render(layout, plane, rules, plan, record):
    names = plan["pair"].split("/")
    _, _, _, fixed = bypass.geo.leads(layout, names)
    record = record or {}
    data = dict(
        rules=rules,
        board=layout.data["board_outline"],
        snapshot=layout.sha,
        baseline=plan["baseline"],
        positions=plan["positions"],
        shortlisted=[i["name"] for i in plan["shortlist"]],
        priorities=plan["priorities"],
        screened=plan["screened"],
        stop=plan["stop"],
        tracks=[
            [t[k] for k in ("x1_mm", "y1_mm", "x2_mm", "y2_mm", "width_mm", "net")]
            for t in fixed
            if t["layer"] == 1
        ],
        pads={k: v for k, v in plane.top_lands.items() if k not in names},
        holes=plane.holes,
        rings=plane.rings,
        decision=record.get("decision", "preview"),
        selected=record.get("selectedProject"),
        selectedFile=record.get("selectedFile"),
        comparison=record.get("comparison"),
        coverage=record.get("coverage"),
        registration=record.get("registration") or record.get("baseline", {}).get("registration"),
        attempts=[
            {k: r.get(k) for k in ("name", "status", "checks", "project", "registration", "snapshotSha256")}
            for r in record.get("attempts", [])
        ],
    )
    return fill_template(TEMPLATE.with_name("bypass-trial.template.html"), data)


METHOD = copper.TrialMethod(
    "cap-",
    bypass.policy,
    bypass.audit,
    render,
    edit_cap,
    False,
    bypass.mobile,
    bypass.check_translation,
    inspect_export,
)


def inventory(layout, raw, rail, reference):
    require(
        layout.pinmap == {k: set(v) for k, v in read_pin_map(raw).items()},
        "Pin map differs from the independent schematic netlist",
    )
    require(
        rail != reference and all(n in layout.pinmap for n in [rail, reference]),
        "Name two distinct verified power and reference nets",
    )
    pins = {ref: [] for ref in layout.parts}
    for name, p in sorted(layout.pads.items()):
        pins[p["ref"]].append((name, p["net"]))
    caps, drivers = [], []
    for ref, part in sorted(layout.parts.items()):
        pos = [k for k, n in pins[ref] if n == rail]
        gnd = [k for k, n in pins[ref] if n == reference]
        if pos and gnd:
            item = dict(
                ref=ref,
                power=pos,
                ground=gnd,
                stock=part.get("supplierPart"),
                locked=part["primitiveLock"],
                layer=part["layer"],
            )
            if ref.upper().startswith("C") and len(pins[ref]) == 2:
                caps.append(item)
            elif ref.upper().startswith("U"):
                drivers.append(item)
    count = sum(len(r["power"]) * len(r["ground"]) for r in drivers)
    return dict(
        ok=True,
        decision="list",
        rail=rail,
        reference=reference,
        capacitors=caps,
        devices=drivers,
        icPinPairs=count,
        ambiguous=count != 1 or len(caps) != 1,
        snapshotSha256=layout.sha,
        netSha256=digest(raw),
    )


def compare(args):
    raw, limits = args.net.read_bytes(), args.policy.read_bytes()
    nets, rules = read_pin_map(raw), bypass.policy(decode(limits))
    files = [(args.snapshot, args.gerber), *args.candidate]
    require(2 <= len(files) <= 17, "Compare one to sixteen paired exports")
    require(len({f.stem.casefold() for f, _ in files}) == len(files), "Use distinct snapshot names")

    def load(snap, gerber):
        return copper.assess(Layout.load(snap), copper.read_archive(gerber), rules, nets, method=METHOD)

    first = load(*files[0])
    plan = bypass.audit(first.layout, first.plane, rules, explore=False)
    for i, (snap, archive) in enumerate(files):
        if i:
            ev = load(snap, archive)
            bypass.check_translation(first, ev, rules, nets)
            row = bypass.audit(ev.layout, ev.plane, rules, explore=False)["baseline"]
            plan["positions"].append(row)
        else:
            ev = first
            row = plan["baseline"]
        row.update(
            name=snap.stem,
            snapshotSha256=ev.layout.sha,
            gerberSha256=ev.registration["gerberSha256"],
            legend=ev.registration["legend"],
        )
        if not ev.accepted():
            row["eligible"] = False
            row["failures"].append("minTextGapMm")
    rows = [plan["baseline"], *plan["positions"]]
    ranking = sorted((row for row in rows if row["eligible"]), key=lambda row: bypass.rank(row, rules))
    winner = ranking[0]["name"] if ranking else None
    decision = "reject" if not ranking else "unchanged" if winner == files[0][0].stem else "recommend"
    result = dict(
        **plan,
        ok=bool(ranking),
        decision=decision,
        selectedFile=winner,
        registration=first.registration,
        comparison={"ranking": [r["name"] for r in ranking], "priorities": plan["priorities"]},
        netSha256=digest(raw),
        policySha256=digest(limits),
    )
    if args.out_html:
        write(args.out_html, render(first.layout, first.plane, rules, plan, result))
    return result


def run(args):
    if args.action == "demo":
        from layout_support.looplab import demo

        return demo(args, METHOD)
    if args.action == "compare":
        result = compare(args)
    elif args.action == "list":
        result = inventory(Layout.load(args.snapshot), args.net.read_bytes(), args.rail, args.reference)
    elif args.action == "legend":
        from layout_support.bypass_legend import inspect

        archive = copper.read_archive(args.gerber)
        legend = inspect(archive, args.min_text_gap_mm)
        result = dict(
            ok=legend["clear"],
            decision="clear" if legend["clear"] else "review",
            gerberSha256=digest(archive),
            legend=legend,
        )
        require(not args.out_html or args.print_profile, "Use --print-profile for the lettering report")
        if args.print_profile:
            from layout_support.bypass_print import lettering

            raw = args.print_profile.read_bytes()
            marks = lettering(archive, decode(raw), drawing=bool(args.out_html))
            result.update(lettering=marks, printProfileSha256=digest(raw))
            if not marks["clear"]:
                result.update(ok=False, decision="review")
            if args.out_html:
                write(
                    args.out_html, fill_template(TEMPLATE.with_name("bypass-print.template.html"), result)
                )
                for mark in marks["marks"]:
                    mark.pop("segments")
    else:
        if args.action == "capture":
            args.signal = None
            args.margin_mm = args.terminal_mm = 0.0
        return copper.run(args, METHOD)
    if args.out_json:
        write(args.out_json, encoded(result))
    return result


def show(result):
    print(result["decision"], result.get("error", ""))
    if result["decision"] == "stop":
        return
    if result["decision"] == "demo":
        print("已生成教学副本", result["project"], "，重开后 23 段走线完整。打开 review.html 查看预筛。")
        return
    if result["decision"] == "list":
        for row in result["capacitors"] + result["devices"]:
            print(row["ref"], row["stock"], "供电", *row["power"], "参考地", *row["ground"])
        print("可能的芯片引脚对", result["icPinPairs"], "请按原理图指定四个引脚。")
        return
    if result["decision"] == "capture":
        print("已从工程副本导出快照、制造层和网表。请核对电容与引脚的对应关系。")
        return
    legend = result.get("legend") or result.get("registration", {}).get("legend")
    if legend:
        print(
            "原板文字间距下界",
            "阻焊开窗",
            legend["textToMask"]["lowerBoundMm"],
            "封装图形",
            legend["textToGraphics"]["lowerBoundMm"],
            "mm",
            "通过" if legend["clear"] else "需复核",
        )
    marks = result.get("lettering") or (legend or {}).get("lettering")
    if marks:
        print(
            "相连字形",
            marks["measuredMarks"],
            "预期",
            marks["limits"]["expectedMarks"],
            "最小高度",
            marks["minHeightMm"],
            "最细笔画",
            marks["minStrokeMm"],
            "mm",
            "通过" if marks["clear"] else "需复核",
        )
    if "baseline" not in result:
        return

    def show_row(row):
        print(
            row.get("name", "原板"),
            "供电",
            row["powerMm"],
            "回流",
            row["returnMm"],
            "合计",
            row["totalMm"],
            "mm",
            "几何达标" if row["eligible"] else "复核",
            " ".join(row["failures"]),
        )

    show_row(result["baseline"])
    for row in result.get("positions", []):
        show_row(row)
    if result.get("shortlist"):
        print("拟在副本试修", *[r["name"] for r in result["shortlist"]])
    for attempt in result.get("attempts", []):
        print(attempt["name"], attempt["status"])
        if attempt["status"] == "review":
            print("重开后文字间距下界不足，仅保留复核证据。")
        if "measured" in attempt:
            show_row(dict(attempt["measured"], name="重开"))
    if result.get("selectedProject") or result.get("selectedFile"):
        print("入选", result.get("selectedProject") or result.get("selectedFile"))
    if result.get("stop"):
        print(result["stop"])
    print("两段显式铜线与焊盘几何。电源完整性、寄生电感和实测噪声仍需验证。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(required=True, dest="action")
    commands = {
        "demo": "Build a real LoopLab control on a copy of a closed, empty LoopLab.eprj3",
        "capture": "Read a closed project through a new copy and export its paired snapshot and Gerber",
        "list": "List possible capacitor and IC pins across two nets, without guessing ownership",
        "legend": "Screen top Gerber text against mask openings and graphics",
        "check": "Check both explicit leads, pad spacing, L2 coverage and top legend",
        "plan": "Screen approved capacitor offsets and routing options without editing",
        "compare": "Rank one to sixteen additional paired exports with the same IC and neighbours",
        "run": "Try up to two placements on separate copies, then save, reopen and compare",
        "verify": "Recompute the saved decision and confirm original inputs without an editor",
        "report": "Verify and export a new copy of the interactive report",
    }
    for action, doc in commands.items():
        p = actions.add_parser(action, help=doc, description=doc)
        replay = action in ("verify", "report")
        p.add_argument("--json", action="store_true")
        if action == "demo":
            p.add_argument("--project", required=True, type=Path)
            p.add_argument("--out-dir", required=True, type=Path)
            p.add_argument("--cli-bin")
            variants = p.add_mutually_exclusive_group()
            variants.add_argument("--value-mark", action="store_true", help="Add the 100N legend control")
            variants.add_argument(
                "--large-type", action="store_true", help="Enlarge lettering and check printed marks"
            )
            continue
        if action == "legend":
            p.add_argument("--gerber", type=Path, required=True)
            p.add_argument("--min-text-gap-mm", type=float, required=True)
            p.add_argument(
                "--print-profile", type=Path, help="Horizontal lettering height, stroke and expected count"
            )
            p.add_argument("--out-html", type=Path, help="Mark-by-mark review, requires --print-profile")
            p.add_argument("--out-json", type=Path)
            continue
        p.add_argument(
            "--net", type=Path, required=not replay, help="Independent schematic Protel2 netlist"
        )
        if action in ("capture", "list"):
            p.add_argument("--reference", required=True)
            if action == "list":
                p.add_argument("--rail", required=True)
        else:
            p.add_argument("--policy", type=Path, required=not replay)
        if action in ("check", "compare", "plan", "list"):
            p.add_argument("--snapshot", type=Path, required=True)
            p.add_argument("--out-json", type=Path)
            if action != "list":
                p.add_argument("--gerber", type=Path, required=True)
                p.add_argument("--out-html", type=Path)
            if action == "compare":
                p.add_argument(
                    "--candidate",
                    nargs=2,
                    action="append",
                    type=Path,
                    required=True,
                    metavar=("SNAPSHOT", "GERBER"),
                )
        else:
            p.add_argument("--project", type=Path, required=not replay)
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
        ValueError,
        KeyError,
        AttributeError,
        TypeError,
        IndexError,
        ArithmeticError,
        RuntimeError,
        zipfile.BadZipFile,
        zlib.error,
    ) as exc:
        result = dict(ok=False, decision="stop", error=str(exc))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    else:
        show(result)
    return 2 if result["decision"] == "stop" else 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
