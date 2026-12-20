#!/usr/bin/env python3
"""Recover an offline draft on a private copy, replay permitted edits and verify the rebuilt project."""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import math
import os
from pathlib import Path
import shutil
from string import Template
import subprocess
import sys
import tempfile
import time

import draft_inventory as inventory
from draft_inventory import variants
import placement_trial
from draft_support import fit, manual_files, schematic_recovery
from draft_support.manual_files import copy_checked, inputs
import schematic_trial
from draft_coverage import audit, pages, read_json
from handoff_trial import outcome
from netlist_audit import audit_single, parse_protel2
from project_audit import draft_status
from sch_bom_extract import extract_and_audit, render_bom
from sch_netlist_gen import compile_plans_to_netlist, render_protel2, render_spice
from sch_plan_lint import render_preview_svg

SCRIPT_DIR = Path(__file__).resolve().parent
ERRORS = (ValueError, OSError, TypeError, AttributeError, IndexError, KeyError, OverflowError, csv.Error, RecursionError)


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")


def diagnostic(error, root, alias="."):
    """Keep a usable relative location, even when an OS error quotes a Windows path."""
    if isinstance(error, FileNotFoundError) and error.filename:
        path = Path(error.filename)
        return "缺少文件 · " + (path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name)
    text = str(error) or type(error).__name__
    for prefix in (repr(str(root))[1:-1], str(root), root.as_posix()):
        text = text.replace(prefix, alias)
    return text


def exports(root):
    paths = pages(root)
    loaded = [(p.name, read_json(p)) for p in paths]
    bom, rows = extract_and_audit(loaded)
    if not bom["ok"]:
        raise ValueError("原理图物料检查未通过 · " + " / ".join(bom["failures"]))
    model = compile_plans_to_netlist(paths)
    return {"pre_eda.net": render_protel2(model).encode(), "pre_eda_bom.csv": render_bom(rows),
            "pre_eda.cir": render_spice(model).encode()}


def recover(root, prior, current, allow_sheets, report):
    previous_sheets = {k for k in prior if inventory.is_sheet(k)}
    actual_sheets = {k for k in current if inventory.is_sheet(k)}
    missing = sorted(((inventory.DESIGN | previous_sheets) - current.keys()))
    if missing:
        raise ValueError("缺少可编辑源文件，不能从模板猜测 · " + ", ".join(missing))
    if not actual_sheets:
        raise ValueError("请提供 sch_plans/*_plan.json 可编辑页")
    changed_sources = [name for name in sorted(actual_sheets | {"design_spec.json"})
                       if prior and prior.get(name) != current.get(name)]
    if changed_sources and not allow_sheets:
        raise ValueError("规格或原理图页与原记录不同，请核实修订。确认以当前页为准后可加 --use-sheets · "
                         + ", ".join(changed_sources))
    expected = exports(root)
    lock = root / "design_lock.json"
    locked = read_json(lock).get("locked_nets", []) if lock.exists() else []
    if not isinstance(locked, list) or not all(isinstance(net, str) and net for net in locked):
        raise ValueError("设计锁中的 locked_nets 必须是网络名列表")
    if locked and prior:
        hashes = {hashlib.sha256(raw).hexdigest() for raw in variants(expected["pre_eda.net"])}
        if prior["pre_eda.net"] not in hashes:
            if current.get("pre_eda.net") != prior["pre_eda.net"]:
                raise ValueError("无法重现已记录的锁定网络。请先恢复原版 pre_eda.net")
            baseline = parse_protel2(root / "pre_eda.net")["nets"]
            compiled = compile_plans_to_netlist(pages(root))["nets"]
            for net in locked:
                if not baseline.get(net) or set(baseline[net]) != set(compiled.get(net, [])):
                    raise ValueError(f"原理图变动会改变锁定网络的端点 · {net}")
    restored = report["restoredExports"] = []
    for name, data in expected.items():
        target = root / name
        content = target.read_bytes() if target.is_file() else None
        versions = variants(data)
        if content in versions:
            continue
        original = inventory.recorded_bytes(data, prior.get(name))
        if name in ("pre_eda.net", "pre_eda_bom.csv") and not original and not allow_sheets:
            raise ValueError(f"{name} 无法用旧记录确认。请核实规格和可编辑页，同意按原理图重编时加 --use-sheets")
        basis = "recorded" if original else "sheets"
        target.write_bytes(original or data)
        restored.append({"name": name, "basis": basis, "previous": current.get(name), "sha256": inventory.sha(target)})
    return expected


def record_step(path, result):
    path.mkdir(exist_ok=True)
    save(path / "trial.json", result)


def edit_proposals(args, work, copy, evidence, rules, prior):
    lock = copy / "design_lock.json"
    geom = copy / "parts_geom.json"
    lock = lock if lock.is_file() else None
    approved = {}
    if args.connections or evidence.get("recovery", {}).get("method") == "geometry":
        evidence["stage"] = "原理图补线"
        if not geom.is_file():
            raise ValueError("补线必须提供已核实的 --parts-geom 或草案内 parts_geom.json")
        sch = work / "schematic"
        sch.mkdir()
        result = {"ok": False, "kind": "schematic", "decision": "discard",
                  "strictWarnings": rules["strictWarnings"], "requireNet": rules["requireNet"]}
        proposal = argparse.Namespace(draft=copy, connections=work / "connections.json", parts_geom=geom, lock=lock,
                                      require_net=rules["requireNet"], strict_warnings=rules["strictWarnings"],
                                      restore_net_sha256=evidence.get("recovery", {}).get("netlistSha256"))
        try:
            schematic_trial.trial(proposal, result, sch)
        finally:
            evidence["schematic"] = {k: result[k] for k in (
                "decision", "changes", "beforeSheets", "afterSheets", "newSheetWarnings", "resolvedSheetFindings", "restoredFunctions",
                "before", "proposedAudit", "after", "candidatePages", "candidateSha256") if k in result}
        if not result["ok"] or result["decision"] != "keep":
            raise ValueError("原理图试修未通过")
        record_step(sch, result)
        approved["schematic"] = sch

    evidence["stage"] = "布局与机械锁"
    place = work / "placement"
    place.mkdir()
    result = {"ok": False, "decision": "discard", "maxMoveMm": args.max_move_mm}
    proposal = argparse.Namespace(plan=copy / "pcb_placement_plan.json", net=copy / "pre_eda.net", lock=lock,
                                  only=args.only, max_move_mm=args.max_move_mm, clearance_mm=0.6)
    if args.no_move:
        layout = placement_trial.audit(read_json(proposal.plan), read_json(lock) if lock else {},
                                       parse_protel2(proposal.net), 0.6 - 1e-9)
        evidence["placement"] = {"before": layout, "decision": "unchanged" if layout["ok"] else "discard",
                                 "moves": [], "disabled": True}
        if not layout["ok"]:
            if evidence.get("fit"):
                raise ValueError("目标与布局有冲突。机械试修默认固定其他器件，请先核对孔位和设计锁，"
                                 "获准避让时再用 --only 列明可移动位号")
            raise ValueError("布局未通过，--no-move 禁止移动器件。请核对冲突和锁定位置")
    else:
        try:
            placement_trial.trial(proposal, result, place, history=prior)
        finally:
            evidence["placement"] = result
        if not result["ok"]:
            raise ValueError("布局试修未通过 · " + result["reason"])
        if result["decision"] == "keep":
            record_step(place, result)
            approved["placement"] = place
    return approved


def rebuild(copy, candidate, approved, rules, evidence):
    cmd = [sys.executable, "-X", "utf8", str(SCRIPT_DIR / "concept_pipeline.py"),
           "--from-draft", str(copy), "--out-dir", str(candidate), "--json", "--require-coverage"]
    for kind, directory in approved.items():
        cmd.extend([f"--{kind}-trial", str(directory)])
    if rules["strictWarnings"]:
        cmd.append("--strict-warnings")
    if rules["requireHandoff"]:
        cmd.append("--require-handoff")
    if rules["requireNet"]:
        cmd.extend(["--require-net", *rules["requireNet"]])
    if rules.get("boards"):
        cmd.extend(["--boards", str(rules["boards"])])
    proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    if not proc.stdout.strip():
        raise ValueError(proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "重建未返回结果")
    result = json.loads(proc.stdout)
    evidence["recheck"] = {key: result[key] for key in (
        "ok", "rebuilt", "coveragePassed", "connectivityPassed", "handoffPassed", "boards", "reviewItems",
        "artifactIssues", "blockingChecks", "connectivityWarnings", "missingFunctions", "unverifiedFunctions",
        "assumptions", "failedStage", "error", "pendingManualFiles") if key in result}
    if result.get("error"):
        evidence["recheck"]["error"] = diagnostic(result["error"], copy.parent)
    if (candidate / inventory.REVIEW).is_file():
        gates = read_json(candidate / inventory.REVIEW)["gates"]
        evidence["recheck"]["failures"] = [
            f"{name} · {issue}" for name, check in gates.items() for issue in check.get("failures") or []]
        evidence["recheck"]["netChecks"] = gates["netlist_audit"]["requiredNetChecks"]
    if proc.returncode or not all(result.get(k) is True for k in ("ok", "rebuilt", "coveragePassed", "connectivityPassed")):
        raise ValueError(result.get("error") or "重建或连通性检查未通过")
    if rules["requireHandoff"] and result["handoffPassed"] is not True:
        raise ValueError("交接仍有待核实事项")
    return result


def check_rebuilt(copy, candidate, approved, result, report):
    """Read the saved candidate again. Do not accept the pipeline exit code as sufficient evidence."""
    checked = inventory.inspect_draft(candidate, result["manifestSha256"])
    if not checked["ok"] or not checked["fullInventory"]:
        raise ValueError("重建后的文件与清单不一致")
    status = draft_status(candidate)
    fresh = audit(candidate)
    report["after"] = outcome(fresh)
    if not fresh["ok"] or fresh["mismatchedDeliverables"] or status.get("coverage") != fresh:
        raise ValueError("重新读取候选草案时，需求、文件或交接复验不一致")
    if status["state"] not in ("passed", "review"):
        raise ValueError("连通性复验未通过或记录不完整")
    if set(fresh["reviewItems"]) - set(report["normalized"]["reviewItems"]):
        raise ValueError("重建后新增未核实事项")
    # The only source changes allowed are the exact proposals that passed independent replay.
    expected = {k: v for k, v in inventory.snapshot(copy).items() if inventory.is_source(k)}
    if "placement" in approved:
        expected["pcb_placement_plan.json"] = report["placement"]["candidateSha256"]
    if "schematic" in approved:
        for sheet, digest in report["schematic"]["candidatePages"].items():
            expected["sch_plans/" + sheet] = digest
    actual = {k: v for k, v in fresh["reviewedFiles"].items() if inventory.is_source(k)}
    if expected != actual:
        raise ValueError("候选中的规格、图页、布局或设计约束与已核实的改动不一致")
    for name, content in exports(candidate).items():
        if (candidate / name).read_bytes() not in variants(content):
            raise ValueError(f"按候选原理图重新导出的内容不一致 · {name}")
    recovery = report.get("recovery")
    if recovery:
        # Matching a proposed edit is not enough. Recheck the actual published netlist against the pre-loss record.
        if inventory.recorded_bytes((candidate / "pre_eda.net").read_bytes(), recovery["netlistSha256"]) is None:
            raise ValueError("候选网表与故障前记录不一致")
        if recovery["method"] == "exact":
            for page in recovery["pages"]:
                if actual.get("sch_plans/" + page["sheet"]) != page["sha256"]:
                    raise ValueError("复验未重现原始图页 · " + page["sheet"])
    for path in pages(candidate):
        svg = candidate / inventory.preview_name(path.name)
        if svg.read_text(encoding="utf-8") != render_preview_svg(read_json(path)):
            raise ValueError(f"原理图预览与编辑页不一致 · {path.name}")
    nets = parse_protel2(candidate / "pre_eda.net")
    required = audit_single(nets, report["policy"]["requireNet"])
    if not required["ok"]:
        raise ValueError(" / ".join(required["failures"]))
    lock = candidate / "design_lock.json"
    guard = read_json(lock) if lock.is_file() else {}
    original = parse_protel2(copy / "pre_eda.net")
    for net in guard.get("locked_nets", []):
        if not nets["nets"].get(net) or set(original["nets"].get(net, [])) != set(nets["nets"][net]):
            raise ValueError(f"锁定网络缺失或端点改变 · {net}")
    layout = placement_trial.audit(read_json(candidate / "pcb_placement_plan.json"), guard, nets, 0.6 - 1e-9)
    prior = placement_trial.audit(read_json(copy / "pcb_placement_plan.json"), guard, nets, 0.6 - 1e-9)
    if not layout["ok"] or placement_trial.regressions(prior["layout"], layout["layout"]):
        raise ValueError("新网表与布局联合复验未通过")
    report["verified"] = {
        "files": checked["recordedCount"], "schematicPages": len(pages(candidate)), "independentExports": 3,
        "matchedDeliverables": len(fresh["matchedDeliverables"]), "connectivityChecks": status["checks"],
        "requiredNets": required["requiredNetChecks"], "remainingConflicts": layout["conflicts"],
        "layoutWarnings": layout["layout"]["warnings"], "lockedNets": guard.get("locked_nets", []),
    }
    if recovery:
        report["verified"].update(originalNetlistMatched=True, restoredEndpoints=len(recovery["pins"]),
                                  restoredPins=len(recovery["restorePins"]),
                                  restoredPages=len(recovery["restorePages"]),
                                  exactSheets=len(recovery["pages"]) if recovery["method"] == "exact" else 0)


def trial(args, work, publish, report):
    source = args.draft
    fit_path = getattr(args, "fit", None)
    ports = getattr(args, "move_port", [])
    if ports and not fit_path:
        raise ValueError("--move-port 仅用于 --fit 明确指定的板边接口")
    if fit_path:
        if args.use_sheets or args.connections or args.restore_pages or args.restore_pins or args.reference:
            raise ValueError("机械改版必须单独试修，请先完成原理图或导出恢复")
        if not args.only:
            args.no_move = True
    original, manual = inputs(source)
    report["sourceFiles"] = original
    report["userFiles"] = manual
    copy = work / "source"
    for key, digest in original.items():
        copy_checked(source / key, copy / key, digest)
    if not original:
        raise ValueError("未找到草案，请选择包含 design_spec.json 和 sch_plans 的目录")
    current = inventory.snapshot(copy)
    history, prior, previous = inventory.history(copy)
    info = report["inventory"] = inventory.inspect_draft(copy, args.expected_sha256, current=current)
    if args.expected_sha256 is not None and info["manifestSha256"] != args.expected_sha256.lower():
        raise ValueError("与独立记录的清单摘要不符，请检查草案版本")
    try:
        report["before"] = outcome(audit(copy))
    except ERRORS as exc:
        report["before"] = {"ok": False, "artifactIssues": [diagnostic(exc, copy, "draft")]}

    report["stage"] = "设计依据与约束"
    attachments = {}
    for path, name in ((args.lock, "design_lock.json"), (args.parts_geom, "parts_geom.json"),
                       (args.connections, "connections.json"), (fit_path, "fit.json")):
        if not path:
            continue
        if not inventory.regular(path):
            raise ValueError(f"缺少指定的输入文件 · {path.name}")
        digest = inventory.sha(path)
        attachments[name] = digest
        if name in current:
            if current[name] != digest:
                raise ValueError(f"外部输入与草案中的同名约束不同 · {name}")
        else:
            target = work if name in {"connections.json", "fit.json"} else copy
            copy_checked(path, target / name, digest)
    report["externalInputs"] = attachments
    normalized = inventory.snapshot(copy)
    for name in inventory.CONSTRAINTS:
        if name in prior and normalized.get(name) != prior[name]:
            raise ValueError(f"原有设计约束缺失或改变，请提供原记录对应的文件 · {name}")
    rules = report["policy"] = {
        "strictWarnings": args.strict_warnings or args.require_handoff or previous.get("strictWarnings", False),
        "requireHandoff": args.require_handoff or previous.get("requireHandoff", False),
        "requireNet": inventory.net_rules(previous.get("requireNet", []), args.require_net),
        "boards": previous.get("boards"), "useSheets": args.use_sheets, "noMove": args.no_move,
        "only": args.only, "maxMoveMm": args.max_move_mm,
    }
    if args.restore_pins or args.restore_pages:
        report["stage"] = "核对原始图页与断线范围"
        recovery, data = schematic_recovery.plan(copy, prior, normalized, args.reference)
        report["recovery"] = recovery
        rules.update(restorePins=args.restore_pins, restorePages=args.restore_pages)
        additions = schematic_recovery.apply(copy, recovery, data, args.restore_pins, args.restore_pages, args.use_sheets)
        if additions:
            save(work / "connections.json", additions)
        else:
            normalized = inventory.snapshot(copy)
            if any(normalized.get(key) != digest for key, digest in prior.items() if inventory.is_sheet(key)):
                raise ValueError("恢复后图页与原记录不一致")
    report["stage"] = "按可编辑页恢复导出文件"
    recover(copy, prior, normalized, args.use_sheets, report)
    # The original manifest describes the source, not the temporarily reconstructed exports.
    # Inspect the actual design without allowing a stale cached review to decide its status.
    report["normalized"] = outcome(audit(copy, check_inventory=False))
    if fit_path:
        report["stage"] = "比对机械目标与原稿"
        if history != "manifest" or report["restoredExports"]:
            raise ValueError("机械改版需要原始清单和可从原理图重现的导出文件，请先独立恢复草案")
        rules["movePorts"] = ports
        report["fit"] = {}
        fit.apply(copy, work / "fit.json", prior, normalized, ports, report["fit"], save)
    approved = edit_proposals(args, work, copy, report, rules, prior)
    report["stage"] = "独立重建并回放改动"
    candidate = publish / "candidate"
    # Firmware was inspected above. Rebuild from design sources alone, then compare the
    # generated firmware with the original and account for operator edits exactly once.
    if (copy / "firmware").is_dir():
        (copy / "firmware").rename(work / "inspected-firmware")
    result = rebuild(copy, candidate, approved, rules, report)
    report["stage"] = "从磁盘复验候选"
    check_rebuilt(copy, candidate, approved, result, report)
    revised = inventory.snapshot(candidate)
    modified = set(info["missing"] + info["changed"] + info["added"])
    modified.update(item["name"] for item in report["restoredExports"])
    modified.update(report["before"].get("mismatchedDeliverables", []))
    modified.update(k for k in inventory.CONSTRAINTS if current.get(k) != normalized.get(k))
    if fit_path:
        report["stage"] = "从候选回读板框、孔位与接口"
        moves = report["placement"].get("moves", [])
        if moves:
            report["fit"]["portSpans"] = fit.spans(candidate, read_json(candidate / fit.PLAN), report["fit"], moves)
        report["fit"]["verifiedDxf"] = fit.confirm(candidate, work / "fit.json", report["fit"], original, moves)
        if report["fit"]["changes"]:
            modified.update((fit.SPEC, fit.PLAN))
            layout = placement_trial.audit(read_json(candidate / fit.PLAN), {}, parse_protel2(candidate / "pre_eda.net"), 0.6 - 1e-9)
            before = placement_trial.audit(read_json(source / fit.PLAN), {}, parse_protel2(source / "pre_eda.net"), 0.6 - 1e-9)
            if risks := placement_trial.regressions(before["layout"], layout["layout"]):
                raise ValueError("机械变更新增布局风险 · " + "、".join(risks))
    for path in pages(copy):
        name = inventory.preview_name(path.name)
        if name not in current or (copy / name).read_bytes() not in variants(render_preview_svg(read_json(path)).encode()):
            modified.add(name)
    if "placement" in approved:
        modified.add("pcb_placement_plan.json")
    if "schematic" in approved:
        modified.update("sch_plans/" + item["sheet"] for item in report["schematic"]["changes"])
    report["correctedFiles"] = sorted(k for k in modified if k in revised and revised[k] != current.get(k))
    report["inventoryUpgraded"] = history != "manifest"

    # Keep edited firmware and populated test logs out of the generated build and its executable entry points.
    preserve = manual_files.pending(source, (original, manual), prior, candidate)
    if fit_path:
        # Generated pin headers include the specification digest. Compare the old version to
        # its own generator before classifying them as user edits against a revised spec.
        for key in ("firmware/board_pins.h", "firmware/board_pins.py"):
            if key in report["normalized"]["matchedDeliverables"]:
                preserve.pop(key, None)
        # The first visual inspection in the worksheet embeds the OLD outline.
        if manual_files.BENCH_LOG in preserve and manual_files.BENCH_LOG not in manual_files.pending(
                source, (original, manual), prior):
            preserve.pop(manual_files.BENCH_LOG)
    report["manualReview"] = preserve
    inherited = result.get("pendingManualFiles", 0)
    report.update(inventory.manual_state(candidate))
    manual_files.include(report, preserve)
    count = report.setdefault("pendingManualFiles", 0)
    report["handoffPassed"] = bool(result["handoffPassed"] and not count)
    if preserve and not rules["requireHandoff"]:
        pending = report["recheck"]["reviewItems"]
        report["recheck"].update(handoffPassed=False, pendingManualFiles=count,
                                 reviewItems=[v for v in pending if v != inventory.manual_notice(inherited)]
                                 + [inventory.manual_notice(count)])
    if preserve and rules["requireHandoff"]:
        raise ValueError("存在手工固件或实测记录，严格交接前需单独合并、复核")
    changed = bool(approved or modified or history != "manifest")
    if preserve and not changed:
        report["manualOnly"] = True
        changed = True
    report["stage"] = "核对原件并发布"
    if changed:
        if fit_path:
            copy_checked(work / "fit.json", publish / "fit.json", attachments["fit.json"])
        for key, digest in preserve.items():
            copy_checked(source / key, publish / "preserved" / key, digest)
        final = args.out_dir / "candidate"
        digest = inventory.relocate_summary(candidate, final, portable=True, trial=report, expected=result["manifestSha256"])
        if not inventory.inspect_draft(candidate, digest)["ok"]:
            raise ValueError("候选发布前发生变化，请重新试修")
        report["manifestSha256"] = digest
        report["outputChanges"] = inventory.compare_files(original, inputs(candidate)[0])
    else:
        report["manifestSha256"] = info["manifestSha256"]
        report["verified"]["rebuiltFiles"] = report["verified"]["files"]
        report["verified"]["files"] = info["recordedCount"]
    if not changed:
        report.update(ok=True, decision="unchanged", stage="完成", reason="原草案与清单一致，重建和联合复验通过。")
        return
    if "placement" in approved:
        shutil.copyfile(approved["placement"] / "changes.html", publish / "placement.html")
    report.update(ok=True, decision="keep", stage="完成", candidate="candidate",
                  reason=("已另存手工文件并独立重建，设计文件无需修改。" if report.get("manualOnly")
                          else "已在独立目录重建并复验。原工程保持不变。"))


def review_page(report):
    """Use only escaped evidence and fixed local paths. Never embed copies of user firmware or bench logs."""
    def esc(value):
        return html.escape(str(value))

    def items(entries):
        return "".join(f"<li>{esc(name)}</li>" for name in entries)

    kind = report["decision"]
    label = {"keep": "已保留复验副本", "discard": "未保留候选", "unchanged": "原草案无需修改"}[kind]
    ok = report["ok"]
    kept = kind == "keep"
    placement = report.get("placement", {})
    recovery = report.get("recovery", {})
    moved = placement.get("moves") or []
    connections = report.get("schematic", {}).get("changes") or []
    verified = report.get("verified") or {}
    manual = report.get("manualReview", {})
    result = report.get("recheck", {})
    inventory_status = report.get("inventory", {})
    fixes = report.get("correctedFiles", [])
    links = []
    if kept:
        links.append(("candidate/hardware_portal.html", "打开候选工程"))
        if report.get("fit"):
            links.append(("candidate/mechanical_fit.html", "查看机械图"))
        if moved:
            links.append(("placement.html", "查看布局对比"))
        links.append(("candidate/draft_manifest.json", "文件清单"))
    links.append(("trial.json", "完整证据"))
    moves = []
    for row in moved[:40]:
        old, new = row["before"], row["after"]
        moves.append(f'<tr><td>{esc(row["des"])}</td><td>{old["x"]:g}, {old["y"]:g}</td>'
                     f'<td>{new["x"]:g}, {new["y"]:g}</td><td>{row["dist_mm"]:.2f}</td></tr>')
    wires = [] if recovery else [f"{v['sheet']} · {v['endpoint']} → {v['net']}" for v in connections]
    pins = recovery.get("pins", [])
    recovered = kept and verified.get("originalNetlistMatched")
    rows = []
    for pin in pins[:60]:
        before = pin["actual"] or ("图页缺失" if pin["kind"] == "page" else "未接")
        after = pin["net"] if recovered else "未采用"
        symbol = f' · {pin["symbolPin"]}' if pin.get("symbolPin") else ""
        rows.append(f'<tr><td><strong>{esc(pin["endpoint"])}</strong>{esc(symbol)}'
                    f'<small>{esc(pin["sheet"] or "未知图页")} · {esc(pin["lcsc"] or "未知料号")}</small></td>'
                    f'<td>{esc(before)}</td><td>{esc(pin["net"] or "无")}</td><td>{esc(after)}</td></tr>')
    proof = list(recovery.get("notes", [])) if not recovered else []
    if recovered:
        if recovery["method"] == "exact":
            source = "同版备份" if any(page["source"] == "reference" for page in recovery["pages"]) else "原规格"
            names = "、".join(item["sheet"] for item in recovery["pages"])
            proof.append(f"已按{source}还原 {names}。每张恢复页的 SHA-256 均与原记录一致。")
        else:
            proof.append("保留当前图页的其他改动，按原始网络记录和符号几何补线，并在独立重建中重放。")
        proof.append("已复读候选网表，按原换行格式核对 SHA-256，与故障前记录一致。")
    if len(pins) > 60:
        proof.append("下表显示前 60 个端点，完整清单见 trial.json。")
    before_layout = placement.get("before", {})
    conflicts = before_layout.get("conflicts")
    unresolved = verified.get("remainingConflicts")
    pending = result.get("reviewItems", []) + result.get("connectivityWarnings", []) + verified.get("layoutWarnings", [])
    failed_nets = {name for name, check in result.get("netChecks", {}).items() if not check["ok"]}
    pending = [msg for msg in result.get("failures", [])
               if not any(f"Required net '{name}' failed" in msg for name in failed_nets)] + pending
    if not ok:
        pending.extend("需求缺失 · " + name for name in result.get("missingFunctions", []))
        pending.extend("依据不足 · " + name for name in result.get("unverifiedFunctions", []))
        pending.extend(result.get("artifactIssues", [])[:6])
        if not result and before_layout:
            pending.extend(before_layout.get("mechanicalLocks", {}).get("violations", []))
            labels = {"outside": "板框越界", "mounting-hole": "安装孔禁布区", "clearance": "器件间距不足"}
            pending.extend(f"{labels.get(issue[0], issue[0])} · {', '.join(issue[1:])}" for issue in (conflicts or [])[:8])
    for net, check in result.get("netChecks", {}).items():
        if not check["ok"]:
            pending.insert(0, f'网络 {net} · 实际 {check["pinCount"]} 个引脚，要求至少 {check["minRequired"]} 个。')
    if not result.get("failures"):
        pending.extend("检查未通过 · " + key for key in result.get("blockingChecks", []))
    if manual:
        pending.append("手工文件已单独保存，合并后须另行验证。" if kept else "手工文件仍在原目录，需单独合并和验证。")
    if report.get("inventoryUpgraded") and kept:
        pending.append("原草案没有完整清单。已生成新清单，旧版未记录的文件无法逐份追溯。")
    pending = list(dict.fromkeys(inventory.review_message(message) for message in pending))
    prior = list(inventory_status.get("failures", []))
    prior.extend(report.get("before", {}).get("artifactIssues", []))
    prior.extend(f"{issue[0]} · {', '.join(issue[1:])}" for issue in (conflicts or []))
    prior = list(dict.fromkeys(prior))
    reason = report.get("reason") or report["stage"]
    if result.get("failedStage") in ("Pre-EDA connectivity", "Draft handoff", "Draft coverage"):
        reason = "重建复验未通过。请核对以下阻断项和未确认事项，修正后在新目录复跑。"
    delta = report.get("outputChanges", {})
    files = [f"{label} · {name}" for key, label in (("added", "新增"), ("changed", "更新"), ("missing", "未带入"))
             for name in delta.get(key, [])]
    fields = [
        ("恢复的导出" if ok else "尝试恢复的导出", len(report["restoredExports"]) if "restoredExports" in report else "—"),
        ("布局冲突", f'{len(conflicts)} → {len(unresolved) if unresolved is not None else "—"}'
         if conflicts is not None else "—"),
        ("复验文件", verified.get("files", "—")),
        ("连通性检查", verified.get("connectivityChecks", "—")),
    ]
    if recovery and pins:
        fields[0] = ("已还原端点" if recovered else "端点差异", len(pins))
    if report.get("fit", {}).get("after"):
        fields[0] = ("实际移动器件" if kept else "计划移动器件", len(moved) + len(report["fit"]["movedPorts"]))
    checks = []
    if verified:
        if placement.get("restoredFromPreview"):
            checks.append("已按历史预览恢复冲突器件的位置，整份布局文件的 SHA-256 与原始记录一致。")
        checks.extend("补线后已恢复 · " + name for name in report.get("schematic", {}).get("restoredFunctions", []))
        checks.append(f'重读了 {verified["schematicPages"]} 张原理图页，独立比对网表、BOM、SPICE 和 '
                      f'{verified["matchedDeliverables"]} 份交付文件。')
        checks.extend(f'{net} · {r["pinCount"]} 个引脚，要求至少 {r["minRequired"]} 个。'
                      for net, r in verified["requiredNets"].items())
    title = "离线交接检查已通过" if ok and report.get("handoffPassed") else "仍需核实" if ok else "本次阻断"
    policy = report.get("policy", {})
    controls = []
    if policy:
        if policy.get("restorePins"):
            controls.append("补回 " + "、".join(policy["restorePins"]))
        if policy.get("restorePages"):
            controls.append("找回 " + "、".join(policy["restorePages"]))
        if policy["noMove"]:
            controls.append("禁止移动其他器件" if policy.get("movePorts") else "禁止移动器件")
        else:
            allowed = "仅限 " + "、".join(policy["only"]) if policy["only"] else "未锁定器件"
            controls.append(f"同面移动 · {allowed} · 半径上限 {policy['maxMoveMm']:g} mm")
        if policy["requireHandoff"]:
            controls.append("严格交接")
        elif policy["strictWarnings"]:
            controls.append("阻断连通性警告")
        if policy["useSheets"]:
            controls.append("按指定的当前规格和图页重编")
    fit_details = []
    if report.get("fit", {}).get("after"):
        mech = report["fit"]
        controls.append(f"机械改版 · {mech['previousRevision'] or '未标版'} → {mech['newRevision'] or '不变'}")
        fit_details = fit.describe(mech)
        if kept:
            checks.append("已按目标回读 DXF，原理图、网表、BOM 和 SPICE 未改变。新修订需重新评审和实测。")
    if kept:
        checks.append("再次收件时可用 draft-check --trial 核对整个试修目录，包括报告和另存文件。")
    template = Template((SCRIPT_DIR.parent / "resources/draft_review.template.html").read_text(encoding="utf-8"))
    return template.substitute(
        state=kind, label=label, stage=esc(report["stage"]), reason=esc(reason),
        fit_state="" if fit_details else "hidden", fit_details=items(fit_details),
        controls=esc("　/　".join(controls)), attempted="" if kept else "（未采用）",
        status="passed" if ok and report.get("handoffPassed") else "review" if ok else "failed",
        links="".join(f'<a href="{href}">{text} ↗</a>' for href, text in links),
        numbers="".join(f'<div><b>{value}</b><small>{name}</small></div>' for name, value in fields),
        review=title, pending=items(pending), verified=items(checks), prior=items(prior[:30]),
        details="" if prior else "hidden", total=len(prior), clipped="（显示前 30 项）" if len(prior) > 30 else "",
        move_rows="".join(moves), move_state="" if moved else "hidden", move_count=len(moved),
        wire_state="" if wires else "hidden", wires=items(wires),
        recovery_state="" if recovery and (pins or proof) else "hidden",
        recovery_title="已核对原始接线" if recovered else "原始接线差异",
        pin_count=len(pins), pin_rows="".join(rows), pin_state="" if rows else "hidden",
        proof=items(proof),
        file_state="" if kept and fixes else "hidden", files=items(fixes), file_count=len(fixes),
        changes_state="" if kept and files else "hidden", output_files=items(files),
        manual_state="" if manual else "hidden", manual=items(sorted(manual)),
        manual_location="副本外的 preserved/ 目录" if kept else "原工程目录",
        digest=esc(report.get("manifestSha256", "")), hash_state="" if report.get("manifestSha256") else "hidden",
        check_folder="candidate" if kept else "原草案目录",
    )


def write_receipt(publish, report):
    (publish / "changes.html").write_text(review_page(report), encoding="utf-8")
    inventory.save_trial_receipt(publish, report)


def verify_sources(args, report):
    if inputs(args.draft) != (report["sourceFiles"], report["userFiles"]):
        raise ValueError("复验期间原草案已改变，未发布候选")
    for path, name in ((args.lock, "design_lock.json"), (args.parts_geom, "parts_geom.json"),
                       (args.connections, "connections.json"), (getattr(args, "fit", None), "fit.json")):
        if path and (not inventory.regular(path) or inventory.sha(path) != report["externalInputs"][name]):
            raise ValueError(f"复验期间外部输入已改变 · {name}")
    if args.reference:
        schematic_recovery.verify_reference(args.reference, report["recovery"])


def publish_once(stage, target):
    """A Windows indexer can briefly hold a newly written file open without delete sharing."""
    for attempt in range(5):
        if target.exists() or target.is_symlink():
            raise ValueError("输出目录在试修期间出现，请选择新目录")
        try:
            stage.rename(target)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in {5, 32} or attempt == 4:
                raise
            time.sleep(0.04 * (2 ** attempt))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", required=True, type=Path, help="Existing pipeline draft")
    parser.add_argument("--out-dir", required=True, type=Path, help="New directory outside the draft")
    parser.add_argument("--expected-sha256", help="Independent SHA-256 of the original draft_manifest.json")
    parser.add_argument("--use-sheets", action="store_true", help="Use the verified current specification and sheets as authoritative")
    parser.add_argument("--connections", type=Path, help="Verified net to physical pin additions for trial-schematic")
    parser.add_argument("--fit", type=Path, help="Apply a mechanical workbench target on a private copy. No other movement by default")
    parser.add_argument("--move-port", nargs="+", default=[], metavar="REF", help="Allow these specific board-edge anchors to follow --fit. Design and primitive locks stay protected")
    parser.add_argument("--restore-pins", nargs="+", default=[], metavar="REF-PIN",
                        help="Recover precisely these missing endpoints against the original evidence, e.g. U3-1 U3-2")
    parser.add_argument("--restore-pages", nargs="+", default=[], metavar="PAGE",
                        help="Restore only absent pages that match their recorded SHA-256, e.g. P2_plan.json")
    parser.add_argument("--reference", type=Path, help="Optional original draft backup for restoring pins or missing sheets")
    parser.add_argument("--parts-geom", type=Path, help="Verified symbol geometry for additions")
    parser.add_argument("--lock", type=Path, help="Additional design lock matching any prior lock")
    movement = parser.add_mutually_exclusive_group()
    movement.add_argument("--only", nargs="+", help="Only allow these unlocked parts to move")
    movement.add_argument("--no-move", action="store_true", help="Reject any placement that needs movement")
    parser.add_argument("--max-move-mm", type=float, default=10, help="Maximum same-side search radius, 0.5 to 50 mm")
    parser.add_argument("--require-net", nargs="+", default=[], help="NET[:MIN_PINS] requirements")
    parser.add_argument("--strict-warnings", action="store_true", help="Block connectivity warnings")
    parser.add_argument("--require-handoff", action="store_true", help="Also require a clean offline handoff")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    target = args.out_dir.resolve()
    report = {"ok": False, "decision": "discard", "kind": "draft", "stage": "检查输入"}
    try:
        if args.no_move and args.move_port:
            raise ValueError("--no-move 和 --move-port 不能同时使用")
        if args.restore_pins or args.restore_pages:
            if args.connections:
                raise ValueError("按历史记录还原时不能同时指定 --connections")
            if not args.only:
                args.no_move = True
        elif args.reference:
            raise ValueError("--reference 需要 --restore-pins 或 --restore-pages")
        if args.out_dir.is_symlink() or target.exists() or target.is_relative_to(args.draft.resolve()):
            raise ValueError("请选择原草案之外未使用的新输出目录")
        if args.reference and target.is_relative_to(args.reference.resolve()):
            raise ValueError("请选择备份目录之外的新输出目录")
        if not math.isfinite(args.max_move_mm) or not 0.5 <= args.max_move_mm <= 50:
            raise ValueError("--max-move-mm 必须在 0.5 与 50 之间")
        if not inventory.regular(args.draft, directory=True):
            raise ValueError("未找到草案目录")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            work = Path(tmp)
            publish = work / "publish"
            publish.mkdir()
            try:
                trial(args, work, publish, report)
                if report["decision"] == "unchanged":
                    publish = work / "unchanged"
                    publish.mkdir()
                write_receipt(publish, report)
                verify_sources(args, report)
            except ERRORS as error:
                # Never publish a half-built tree, including on a late failure while preserving a file.
                publish = work / "diagnostics"
                publish.mkdir()
                reason = diagnostic(error, work)
                if report["stage"] == "完成":
                    report["stage"] = "发布前复核"
                report.update(ok=False, decision="discard", handoffPassed=False,
                              reason=diagnostic(reason, args.draft.resolve(), "draft"))
                report.pop("manifestSha256", None)
                report.pop("candidate", None)
                report.pop("supportFiles", None)
                report.pop("outputChanges", None)
                write_receipt(publish, report)
            publish_once(publish, target)
    except ERRORS as exc:
        message = str(exc) or type(exc).__name__
        print(json.dumps({"ok": False, "decision": "discard", "error": message}, ensure_ascii=False)
              if args.json else f"[FAIL] {message}")
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"[{report['decision']}] {report['reason']}")
        print(f"复验记录 · {target / 'changes.html'}")
        if report.get("fit", {}).get("after"):
            print("机械目标 · " + ("已复验" if report["decision"] == "keep" else "未采用"))
            for item in fit.describe(report["fit"]):
                print("  " + item)
        if recovery := report.get("recovery"):
            for row in recovery["pins"]:
                print(f"  {row['sheet']} · {row['endpoint']} · 当前 {row['actual'] or '未接'} · 原记录 {row['net'] or '无'}")
            for message in recovery["notes"]:
                print(f"[REVIEW] {message}")
        if report.get("candidate"):
            print(f"候选草案 · {target / 'candidate'}")
            print(f"trial.json SHA-256 · {inventory.sha(target / 'trial.json')}")
        if report.get("verified"):
            print(f"复验文件 · {report['verified']['files']}   连通性检查 · {report['verified']['connectivityChecks']}")
        recheck = report.get("recheck", {})
        if report["ok"]:
            print("离线交接 · " + ("通过" if report["handoffPassed"] else "仍需核实"))
        for msg in recheck.get("failures", []) + recheck.get("artifactIssues", []):
            print(f"[FAIL] {msg}")
        for msg in recheck.get("reviewItems", []) + recheck.get("connectivityWarnings", []):
            print(f"[REVIEW] {msg}")
        if report.get("manualReview"):
            print("[REVIEW] 手工文件需另行核实、合并。")
    return int(not report["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
