#!/usr/bin/env python3
"""Inspect one routed tree, or trial a declared source resistor on isolated JLCEDA project copies."""

from __future__ import annotations

import argparse
import json
import zipfile
import zlib
from pathlib import Path

import plane_trial as copper
import trace_trial as files
from layout_compare import Layout, decode, digest, read_pin_map, require, write
from layout_support import series_plan as series
from layout_support import series_screen, width_spans, width_trial
from layout_support.editor import sessions
from layout_support.lead_evidence import compare_exports, inspect_export
from layout_support.plane_review import TEMPLATE, fill_template


def edit_resistor(editor, layout, plan, edit):
    editor.owned(sessions(editor.binary))
    pins = [layout.pads[k] for k in plan["pair"].split("/")]
    config = dict(
        **editor.scope,
        copyName=editor.index.stem,
        pins=pins,
        nets=plan["nets"],
        resistor=layout.parts[edit["ref"]],
        driver=layout.parts[pins[0]["ref"]],
        receiver=layout.parts[pins[3]["ref"]],
        **edit,
    )
    receipt = editor.invoke("route_bypass_trial", "__SERIES_TRIAL__", config)
    if receipt.get("ok") is True:
        require(all(receipt.get(k) == v for k, v in editor.scope.items()), "Wrong PCB after series trial")
    return receipt


def render(layout, plane, rules, plan, record):
    record = record or {}
    data = {
        "kind": "trial",
        "board": layout.data["board_outline"],
        "snapshot": layout.sha,
        "rules": rules,
        "tracks": [t for t in layout.data["tracks"] if t["net"] not in plan["nets"] and t["layer"] == 1],
        "pads": {n: v for n, v in plane.top_lands.items() if n not in plan["pair"].split("/")},
        "holes": plane.holes,
        "rings": plane.rings,
        "baseline": plan["baseline"],
        "positions": plan["positions"],
        "shortlist": [row["name"] for row in plan["shortlist"]],
        "priorities": plan["priorities"],
        "screened": plan["screened"],
        "decision": record.get("decision", "plan"),
        "selection": record.get("selectedProject") or record.get("selectedFile"),
        "attempts": [
            {k: row.get(k) for k in ("name", "status", "checks", "project", "registration", "snapshotSha256")}
            for row in record.get("attempts", [])
        ],
        "registration": record.get("registration") or record.get("baseline", {}).get("registration"),
        "coverage": record.get("coverage"),
    }
    return fill_template(TEMPLATE.with_name("series-trial.template.html"), data)


METHOD = copper.TrialMethod(
    "res-",
    series.policy,
    series.audit,
    render,
    edit_resistor,
    False,
    series.mobile,
    series.check_translation,
    inspect_export,
    strict_lines=True,
)

WIDTH = copper.TrialMethod(
    "res-",
    width_trial.policy,
    width_trial.audit,
    width_trial.render,
    width_trial.edit,
    True,
    None,
    width_trial.compare,
    inspect_export,
    width_trial.resolve_change,
    strict_lines=True,
)


def strategy(args):
    if args.action == "capture":
        return METHOD
    if args.action in ("verify", "report"):
        path = args.dir.resolve(strict=True) / "policy.json"
        require(path.is_file() and path.resolve() == path, "Missing or redirected policy")
    else:
        path = args.policy
    data = decode(path.read_bytes())
    return WIDTH if isinstance(data, dict) and data.get("mode") == "widthOnly" else METHOD


def inventory(layout, raw):
    """Do not infer direction or a termination role from a designator."""
    files.check_source(layout, read_pin_map(raw))
    terminals = {k: [] for k in layout.parts}
    for key, pad in sorted(layout.pads.items()):
        terminals[pad["ref"]].append((key, pad["net"]))
    items = []
    for ref, pins in sorted(terminals.items()):
        if not ref.upper().startswith("R") or len(pins) != 2:
            continue
        if not all(net for _, net in pins) or pins[0][1] == pins[1][1]:
            continue
        part = layout.parts[ref]
        contacts = [
            {
                "pad": pin,
                "net": net,
                "others": sorted(n for n, p in layout.pads.items() if p["net"] == net and n != pin),
            }
            for pin, net in pins
        ]
        items.append(
            {
                "ref": ref,
                "stock": part.get("supplierPart"),
                "locked": part["primitiveLock"],
                "contacts": contacts,
                "twoPoint": all(len(side["others"]) == 1 for side in contacts),
            }
        )
    return {
        "ok": True,
        "decision": "list",
        "resistors": items,
        "snapshotSha256": layout.sha,
        "netSha256": digest(raw),
    }


def paired_boards(args, nets):
    """Load each candidate once and bind every requested route to that same evidence."""
    paths = args.snapshot
    require(1 <= len(paths) <= 16, "Provide one to sixteen snapshots")
    require(len({f.stem.casefold() for f in paths}) == len(paths), "Use distinct snapshot names")
    require(
        args.ipc is None or len(args.ipc) == len(paths),
        "Supply one IPC export per snapshot in the same order",
    )
    require(
        not (args.gerber or args.reference)
        or bool(args.reference and args.gerber and len(paths) == len(args.gerber)),
        "Supply one Gerber per snapshot in the same order, and --reference",
    )
    for i, path in enumerate(paths):
        layout = Layout.load(path)
        identity = (
            {
                ref: (p["uniqueId"], p.get("part"), p.get("supplierPart"), p["footprint"], p["layer"])
                for ref, p in layout.parts.items()
            },
            {key: (p["net"], p["layer"], p["shape_mil"], p["hole_mil"]) for key, p in layout.pads.items()},
        )
        if not i:
            first, original = layout, identity
        require(
            identity == original and first.comparison_key() == layout.comparison_key(),
            f"Review board identity, parts, stack, rules and nets on {path.name}",
        )
        reg = None
        if args.gerber:
            evidence = copper.assess(
                layout, copper.read_archive(args.gerber[i]), {"reference": args.reference}, nets
            )
            reg = evidence.registration
        else:
            files.check_source(layout, nets)
        witness = None
        if args.ipc:
            from layout_support.ipc_witness import audit as inspect_ipc

            ipc = args.ipc[i]
            require(ipc.is_file() and ipc.stat().st_size <= 8 * 1024 * 1024, "Use an IPC file up to 8 MiB")
            witness = inspect_ipc(layout, ipc.read_bytes())
        moved = sorted(
            k
            for k, p in layout.parts.items()
            if any(p.get(f) != first.parts[k].get(f) for f in ("x_mm", "y_mm", "rotation"))
        )
        yield (
            layout,
            {
                "name": path.stem,
                "snapshotSha256": layout.sha,
                "gerberSha256": reg["gerberSha256"] if reg else None,
                "registration": reg,
                "moved": moved,
                "ipc": witness,
            },
        )


def screen_review(args):
    require(args.gerber and args.reference, "Screen requires paired archives and a reference net")
    raw = args.net.read_bytes()
    policy = args.requirements.read_bytes()
    paths = series_screen.requirements(decode(policy))
    boards = paired_boards(args, read_pin_map(raw))
    result = series_screen.screen(boards, paths)
    result.update(reference=args.reference, netSha256=digest(raw), requirementsSha256=digest(policy))
    if args.out_html:
        write(args.out_html, fill_template(TEMPLATE.with_name("series-screen.template.html"), result))
    return result


def path_review(args):
    raw = args.net.read_bytes()
    limits = {"maxStubMm": args.max_stub_mm, "maxSourceMm": args.max_source_mm}
    for key, value in limits.items():
        require(value is None or 0 <= value <= 1e6, "Invalid " + key)
    window_data = args.window.read_bytes() if args.window else None
    window = width_spans.validate(decode(window_data)) if window_data is not None else None
    rows = [
        dict(**info, **series_screen.evaluate(layout, args.pair, limits, window))
        for layout, info in paired_boards(args, read_pin_map(raw))
    ]
    ok = all(row["ok"] for row in rows)
    result = {
        "ok": ok,
        "decision": "review" if not ok else "measured",
        "pair": args.pair,
        "items": rows,
        "netSha256": digest(raw),
        "limits": limits,
        "reference": args.reference,
        "window": window,
        "windowSha256": digest(window_data) if window is not None else None,
    }
    if args.out_html:
        write(
            args.out_html,
            fill_template(TEMPLATE.with_name("series-trial.template.html"), {"kind": "path", **result}),
        )
    return result


def run(args):
    if args.action == "demo":
        from layout_support.serieslab import demo

        return demo(args, METHOD)
    if args.action == "path":
        result = path_review(args)
    elif args.action == "screen":
        result = screen_review(args)
    elif args.action == "list":
        result = inventory(Layout.load(args.snapshot), args.net.read_bytes())
    elif args.action == "compare":
        result = compare_exports(args, METHOD, series.rank)
    else:
        if args.action == "capture":
            args.signal = None
            args.margin_mm = args.terminal_mm = 0.0
        return copper.run(args, strategy(args))
    if args.out_json:
        write(args.out_json, files.encoded(result))
    return result


def show(result):
    if "error" in result:
        print("停止。", result["error"])
        return
    print(result["decision"], result.get("pair", ""))
    if "matched" in result and "candidates" in result:
        print("同板满足全部路径限制", "、".join(result["matched"]) or "无")
        for row in result["candidates"]:
            failures = [c["pair"] + " " + "、".join(c["failures"]) for c in row["checks"] if not c["ok"]]
            print(row["name"], " | ".join(failures) or "符合")
        print("仅筛选已有快照。需另查参考地、可改范围与电气性能。")
        return
    if result["decision"] == "list":
        print("逐脚确认驱动方向与用途。仅列出两端异网的电阻。")
        for r in result["resistors"]:
            print(
                r["ref"],
                r["stock"],
                "locked" if r["locked"] else "unlocked",
                " | ".join(f"{p['pad']} · {p['net']} · {', '.join(p['others'])}" for p in r["contacts"]),
            )
    items = [result["path"]] if "pathDecision" in result else result.get("items", [])
    if "pathDecision" in result:
        print("已重建教学板，路径检查结果为", result["pathDecision"])
    for item in items:
        path, width = item["route"], item["width"]
        if item.get("registration"):
            meta = item["registration"]
            print(
                f"  {item['name']} · Gerber 顶层 {meta['topTracks']} 段，底层 {meta['bottomTracks']} 段，"
                f"{meta['pads']} 个焊盘，{meta['drillCount']} 个孔，{meta['groundAnchors']} 个接地连接点。"
            )
        if item.get("ipc"):
            ip = item["ipc"]
            print(
                f"  {item['name']} · IPC 核对 {ip['pads']} 个焊盘，含 {ip['noConnects']} 个未接脚，"
                f"{ip['vias']} 个过孔，{ip['tracks']} 段走线。"
            )
        print(
            item["name"],
            " + ".join(f"{leg['net']} {leg['lengthMm']:.5f}" for leg in path["legs"]),
            f"= {path['lengthMm']:.5f} mm · 主路换层 {path['switches']} 次",
            "、".join(item["failures"]),
        )
        print(
            f"  支线 {path['stubCount']} 条 · 最长 {path['longestStubMm']:.5f} mm · 去重合计 {path['branchMm']:.5f} mm",
            " · 途经 " + ", ".join(path["inlinePads"]) if path["inlinePads"] else "",
        )
        for leg in path["legs"]:
            for stub in leg["stubs"]:
                print(
                    "  ",
                    leg["net"],
                    stub["root"]["at"],
                    "→",
                    stub["tip"]["at"],
                    ", ".join(stub["pads"]) or "无焊盘末端",
                    f"{stub['lengthMm']:.5f} mm",
                )
        if width:
            print(
                f"  主路线宽越界 · 最长 {width['longestRunMm']:.5f} mm · 累计 {width['totalMm']:.5f} mm · {width['percent']:.2f}%"
            )
    if items:
        print("仅量显式铜线。器件内部、过孔孔壁和电气性能另查。")
    if "baseline" in result and "sourceMm" in result["baseline"]:
        for row in [result["baseline"], *result.get("positions", [])]:
            print(
                row.get("name", "基线"),
                f"源端 {row['sourceMm']:.5f} · 负载 {row['loadMm']:.5f} · 合计 {row['totalMm']:.5f} mm",
                "、".join(row["failures"]),
            )
    if "width" in result.get("baseline", {}):
        for row in [result["baseline"], *result.get("positions", [])]:
            print(
                row.get("name", "基线"),
                f"主线 {row['lengthMm']:.5f} mm · 连续越界最长 "
                f"{row['width']['longestRunMm']:.5f} mm · 累计 {row['width']['totalMm']:.5f} mm",
                "、".join(row["failures"]),
            )
        for item in result.get("attempts", []):
            if item["status"] == "verified":
                print(f"重开后累计越界 {item['measured']['width']['totalMm']:.5f} mm")
    if "shortlist" in result and result["decision"] == "plan":
        names = [r["name"] for r in result["shortlist"]]
        print("仅预筛，未写入工程。", "建议在副本中试画 " + "、".join(names) if names else "没有入围候选。")
    for item in result.get("attempts", []):
        detail = item["checks"]["after"]
        print(item["name"], item["status"], f"DRC {detail['totalCount']} 项 · 飞线 {detail['ratlines']} 条")
        if "removed" in item:
            print(f"  复验线段变更 {item['removed']} → {item['added']}")
        if "sourceMm" in item.get("measured", {}):
            row = item["measured"]
            print(
                f"  重开后源端 {row['sourceMm']:.5f} · 负载 {row['loadMm']:.5f} · 合计 {row['totalMm']:.5f} mm"
            )
    for k in ("selectedProject", "selectedFile", "project", "stop"):
        if result.get(k):
            print(result[k])
    for key, title in (("before", "原板"), ("after", "已选副本")):
        screen = result.get("coverage", {}).get(key)
        if screen:
            print(
                f"{title}全板参考地检查 {screen['checkedPairs']} 对，待查 {screen['flaggedPairs']} 对，"
                f"合并为 {len(screen['groups'])} 处，未判定 {screen['unresolvedPairs']} 对。"
            )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    commands = {
        "list": "List two-pin resistors with different nets, without inferring driver direction",
        "path": "Trace explicit pad paths, side branches and optional width limits on paired snapshots",
        "screen": "Find saved boards satisfying all specified path limits simultaneously",
        "capture": "Capture a paired snapshot and Gerber from a closed file-project copy",
        "check": "Check both legs of an existing source resistor",
        "plan": "Screen resistor positions or one widthOnly edit, without running EDA",
        "compare": "Compare paired exports, allowing only the approved link to change",
        "run": "Try up to two sites or one widthOnly edit in copies, reopen and recheck",
        "verify": "Replay a trial offline, optionally binding the original inputs",
        "report": "Rebuild a verified offline review",
        "demo": "Build SeriesLab on a copy of an empty linked SeriesLab.eprj3",
    }
    for action, doc in commands.items():
        p = actions.add_parser(action, help=doc, description=doc)
        p.add_argument("--json", action="store_true")
        replay = action in ("verify", "report")
        if action != "demo":
            p.add_argument(
                "--net", type=Path, required=not replay, help="Independent Protel2 schematic netlist"
            )
        if action not in ("capture", "demo", "path", "screen", "list"):
            p.add_argument("--policy", type=Path, required=not replay)
        if action in ("check", "plan", "compare", "path", "screen", "list"):
            multi = action in ("path", "screen")
            p.add_argument("--snapshot", type=Path, required=True, nargs="+" if multi else None)
            p.add_argument("--out-json", type=Path)
            if action != "list":
                p.add_argument("--gerber", type=Path, nargs="+" if multi else None, required=action != "path")
                p.add_argument("--out-html", type=Path)
            if multi:
                p.add_argument("--reference", required=action == "screen", help="Required with --gerber")
                p.add_argument(
                    "--ipc", type=Path, nargs="+", help="Check one JLCEDA IPC-D-356A export per snapshot"
                )
            if action == "screen":
                p.add_argument("--requirements", type=Path, required=True, help="JSON with per-path limits")
            if action == "path":
                p.add_argument("--pair", required=True, help="Ordered legs, e.g. U1.4/R2.1/R2.2/U2.2")
                p.add_argument("--window", type=Path, help="Main path width and length limits in mm")
                p.add_argument("--max-stub-mm", type=float, help="Longest branch from the main path")
                p.add_argument("--max-source-mm", type=float, help="First leg length limit")
            if action == "compare":
                p.add_argument(
                    "--candidate",
                    type=Path,
                    required=True,
                    action="append",
                    nargs=2,
                    metavar=("SNAPSHOT", "GERBER"),
                )
            continue
        p.add_argument("--project", type=Path, required=not replay)
        if replay:
            p.add_argument("--dir", type=Path, required=True)
            if action == "report":
                p.add_argument("--out-html", type=Path, required=True)
        else:
            p.add_argument("--out-dir", type=Path, required=True)
            p.add_argument("--cli-bin")
            if action == "capture":
                p.add_argument("--reference", required=True)
            if action == "demo":
                p.add_argument(
                    "--variant",
                    choices=("straight", "dogleg", "inline", "neck20", "neck120", "hook"),
                    default="straight",
                )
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
        result = {"ok": False, "decision": "stop", "error": str(exc)}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    else:
        show(result)
    return 2 if result["decision"] == "stop" else 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
