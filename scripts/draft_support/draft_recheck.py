"""Independently rebuild a received draft or replay a kept repair against its original files."""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import tempfile

import draft_inventory as inventory
import draft_trial
from draft_support import fit
from netlist_audit import parse_protel2


def _settings(draft, out, manifest):
    return argparse.Namespace(draft=draft, out_dir=out, expected_sha256=manifest, lock=None, parts_geom=None,
                              connections=None, reference=None, no_move=True, only=None, max_move_mm=10,
                              use_sheets=False, restore_pins=[], restore_pages=[], require_net=[],
                              strict_warnings=False, require_handoff=False)


def _replay_settings(original, received, receipt, work, reference=None):
    """Use only known flags and fixed local paths. Do not run any command from the receipt."""
    if draft_trial.inputs(original) != (receipt["sourceFiles"], receipt["userFiles"]):
        raise ValueError("原稿或手工文件与试修前记录不一致，请核对 --original")
    settings = _settings(original, work / "replay", receipt["inventory"]["manifestSha256"])
    controls = receipt["policy"]
    for key, attr in (("noMove", "no_move"), ("useSheets", "use_sheets"), ("strictWarnings", "strict_warnings"),
                      ("requireHandoff", "require_handoff")):
        if type(controls[key]) is not bool:
            raise ValueError("试修开关无效 · " + key)
        setattr(settings, attr, controls[key])
    for key, attr in (("restorePins", "restore_pins"), ("restorePages", "restore_pages"), ("only", "only")):
        values = controls.get(key, [])
        if key == "only" and values is None:
            continue
        if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
            raise ValueError("试修范围无效 · " + key)
        setattr(settings, attr, values)
    limit = controls["maxMoveMm"]
    if (type(limit) not in (int, float) or not math.isfinite(limit) or not 0.5 <= limit <= 50
            or (settings.no_move and settings.only)):
        raise ValueError("布局移动范围无效")
    settings.max_move_mm = limit
    settings.require_net = inventory.net_rules(controls["requireNet"])
    inputs = receipt["externalInputs"]
    if not isinstance(inputs, dict) or set(inputs) - {"design_lock.json", "parts_geom.json", "connections.json", "fit.json"}:
        raise ValueError("未知的外部试修输入")
    if "fit.json" in inputs:
        settings.fit = received.parent / "fit.json"
        settings.move_port = controls["movePorts"]
        if (not isinstance(settings.move_port, list) or not all(isinstance(v, str) and v for v in settings.move_port)
                or not (settings.only or settings.no_move) or not inventory.regular(settings.fit)
                or inventory.sha(settings.fit) != inputs["fit.json"]):
            raise ValueError("无法核实机械目标或接口移动范围")
    for name, attr in (("design_lock.json", "lock"), ("parts_geom.json", "parts_geom")):
        if name in inputs:
            path = received / name
            if not inventory.regular(path) or inventory.sha(path) != inputs[name]:
                raise ValueError("外部约束与收件不一致 · " + name)
            setattr(settings, attr, path)
    if "connections.json" in inputs:
        if settings.restore_pins or settings.restore_pages:
            raise ValueError("恢复记录混用了手工接线方案")
        # The original mapping's whitespace is not in the receipt. Replay its exact ordered additions.
        additions = {}
        for item in receipt["schematic"]["changes"]:
            additions.setdefault(item["net"], []).append(item["endpoint"])
        settings.connections = work / "additions.json"
        draft_trial.save(settings.connections, additions)
    recovery = receipt.get("recovery") or {}
    if any(p["source"] == "reference" for p in recovery.get("pages", [])):
        # A restored page is usable as a backup only if the ORIGINAL independently pins its bytes.
        if not reference and recovery.get("method") != "exact":
            raise ValueError("图页保留了后续编辑，重放需要用 --reference 指定试修时的同版备份")
        settings.reference = reference or received
    elif reference:
        raise ValueError("该试修没有使用外部备份，请去掉 --reference")
    return settings


def _compare_files(received, fresh, *, kept_trial):
    """Require matching editable sources, exports, previews and generated handoff, across LF/CRLF hosts."""
    def keys(root):
        return {name for name in inventory.snapshot(root)
                if inventory.is_source(name) or name in inventory.EXPORTS or name in inventory.HANDOFF_FILES
                or name.endswith("_preview.svg")}

    names = keys(received)
    if names != keys(fresh):
        raise ValueError("收件与重建后的设计文件集合不同")
    if kept_trial:
        # A kept candidate must contain the generated blank worksheet. Measurements belong in preserved/.
        names.add("bench_test_log.csv")
    mismatch = [name for name in sorted(names)
                if (received / name).read_bytes() not in inventory.variants((fresh / name).read_bytes())]
    if mismatch:
        raise ValueError("收件文件与独立重建结果不一致 · " + ", ".join(mismatch))
    return len(names)


def _recovery_evidence(record):
    """Compare actual edits and independent proofs, excluding translated notes and optional display labels."""
    if not record:
        return None
    evidence = {key: record[key] for key in ("method", "restorePins", "restorePages", "netlistSha256", "basis", "pages")}
    evidence["pins"] = [{k: item[k] for k in ("endpoint", "sheet", "lcsc", "kind", "net", "actual")}
                        for item in record["pins"]]
    return evidence


def _claims(received, receipt, trial, replayed):
    policy = inventory.policy(received)
    for key in ("strictWarnings", "requireHandoff", "requireNet", "boards"):
        value = receipt["policy"][key]
        if not (key == "boards" and value is None) and value != policy[key]:
            raise ValueError("试修记录与候选验收条件不一致 · " + key)
    rebuild = inventory.read_record(received / "rebuild.json")
    moves = receipt["placement"].get("moves", [])
    changes = receipt.get("schematic", {}).get("changes", [])
    if moves != rebuild.get("moves", []) or changes != rebuild.get("connections", []):
        raise ValueError("报告中的移动或补线与候选重建记录不一致")
    recovery = receipt.get("recovery")
    repair = rebuild.get("repair")
    if (repair or {}).get("fit") != receipt.get("fit"):
        raise ValueError("机械改版记录与候选重建摘要不一致")
    if receipt.get("fit"):
        record = receipt["fit"]
        verified = fit.confirm(received, received.parent / "fit.json", record, receipt["sourceFiles"], moves)
        if (verified != record.get("verifiedDxf") or sorted(receipt["policy"]["movePorts"])
                != sorted(p["designator"] for p in record["movedPorts"])):
            raise ValueError("机械文件回读结果或接口范围与试修记录不符")
        if replayed and record != trial.get("fit"):
            raise ValueError("无法从原稿重现机械差异")
    if repair is not None:
        restored = [{k: v[k] for k in ("endpoint", "net", "sheet")} for v in (recovery or {}).get("pins", [])]
        if (repair.get("restored") != restored or repair.get("files") != receipt["correctedFiles"]
                or repair.get("pages") != (recovery or {}).get("restorePages", [])
                or repair.get("method") != (recovery or {}).get("method")):
            raise ValueError("候选工程摘要与试修报告不一致")
    if recovery:
        method = recovery["method"]
        if method not in ("exact", "geometry") or recovery["status"] != ("ready" if method == "exact" else "review"):
            raise ValueError("图页恢复方式或状态不一致")
        endpoint_ids = [v["endpoint"] for v in recovery["pins"]]
        requested = [v["endpoint"] for v in recovery["pins"] if v["kind"] == "missing"]
        pages = [v["sheet"] for v in recovery["pages"] if v["missing"]]
        if (len(set(endpoint_ids)) != len(endpoint_ids) or not (requested or pages)
                or sorted(requested) != sorted(recovery["restorePins"]) or sorted(pages) != sorted(recovery["restorePages"])
                or sorted(requested) != sorted(receipt["policy"]["restorePins"])
                or sorted(pages) != sorted(receipt["policy"]["restorePages"])):
            raise ValueError("报告中的恢复范围与端点或图页不一致")
        totals = {"restoredEndpoints": len(endpoint_ids), "restoredPins": len(requested), "restoredPages": len(pages),
                  "exactSheets": len(recovery["pages"]) if method == "exact" else 0}
        if receipt["verified"].get("originalNetlistMatched") is not True:
            raise ValueError("缺少原网表比对结果")
        for key, count in totals.items():
            value = receipt["verified"][key]
            if type(value) is not int or value != count:
                raise ValueError("试修统计与恢复明细不一致 · " + key)
        net = received / "pre_eda.net"
        if inventory.recorded_bytes(net.read_bytes(), recovery["netlistSha256"]) is None:
            raise ValueError("网表未重现故障前摘要")
        current = parse_protel2(net)["nets"]
        for item in recovery["pins"]:
            expected_kind = "page" if item["sheet"] in pages else "missing"
            if item["kind"] != expected_kind or item["actual"] is not None or item["endpoint"] not in current.get(item["net"], []):
                raise ValueError("候选缺少报告所列的端点 · " + item["endpoint"])
        if recovery["method"] == "exact":
            recorded = inventory.recorded(received)[1]
            for item in recovery["pages"]:
                if recorded.get("sch_plans/" + item["sheet"]) != item["sha256"]:
                    raise ValueError("还原页与报告摘要不同 · " + item["sheet"])
    if replayed:
        for key in ("policy", "manualReview", "correctedFiles"):
            if trial.get(key) != receipt.get(key):
                raise ValueError("原稿重放与试修记录不一致 · " + key)
        if "pendingManualIds" in receipt and trial.get("pendingManualIds") != receipt["pendingManualIds"]:
            raise ValueError("重放后的手工文件与记录不一致")
        if _recovery_evidence(trial.get("recovery")) != _recovery_evidence(recovery):
            raise ValueError("原稿重放与报告中的还原范围或端点不同")
        if (trial["placement"].get("moves", []) != moves
                or trial.get("schematic", {}).get("changes", []) != changes):
            raise ValueError("无法从原稿重现记录的移动或补线")
    expected_review = dict(receipt["recheck"])
    if replayed and "pendingManualFiles" not in receipt and receipt["manualReview"]:
        # v10.34 kept manual work in the parent receipt only. New replays carry it into the candidate too.
        expected_review["reviewItems"] = expected_review["reviewItems"] + [inventory.manual_notice(len(receipt["manualReview"]))]
        expected_review["handoffPassed"] = False
    if "pendingManualFiles" in receipt and expected_review.get("pendingManualFiles") != receipt["pendingManualFiles"]:
        raise ValueError("复验记录与手工文件数量不符")
    for key in ("ok", "rebuilt", "coveragePassed", "connectivityPassed", "handoffPassed", "boards", "reviewItems",
                "connectivityWarnings", "netChecks", "assumptions", "blockingChecks", "failures",
                "artifactIssues", "missingFunctions", "unverifiedFunctions"):
        if expected_review[key] != trial["recheck"][key]:
            raise ValueError("试修结论与本次复验不一致 · " + key)
    for key in ("schematicPages", "independentExports", "matchedDeliverables", "connectivityChecks", "requiredNets",
                "remainingConflicts", "layoutWarnings", "lockedNets"):
        if receipt["verified"][key] != trial["verified"][key]:
            raise ValueError("试修数据与本次复验不一致 · " + key)
    if receipt["verified"]["files"] != len(inventory.recorded(received)[1]):
        raise ValueError("候选的受检文件数量与报告不一致")
    if receipt["handoffPassed"] is not (trial["recheck"]["handoffPassed"] and not receipt["manualReview"]):
        raise ValueError("交接结论与实测记录、手工文件或检查结果不一致")


def _handoff_claims(args, received, receipt, trial, work):
    """Prove the handoff's candidate independently and optionally repeat the exact original repair."""
    import handoff_trial

    controls = inventory.policy(received)
    for key in ("strictWarnings", "requireHandoff", "requireNet"):
        if receipt[key] != controls[key] or type(receipt[key]) is not type(controls[key]):
            raise ValueError("交付试修的验收条件与候选不一致 · " + key)
    after = handoff_trial.audit(received)
    if (handoff_trial.outcome(after) != receipt["after"] or after["reviewedFiles"] != receipt["candidateFiles"]
            or not receipt["correctedFiles"] or receipt["before"]["mismatchedDeliverables"] != receipt["correctedFiles"]):
        raise ValueError("交付试修的文件或修复范围与候选不一致")
    review = receipt["recheck"]
    for key in ("coveragePassed", "connectivityPassed", "handoffPassed", "reviewItems", "connectivityWarnings",
                "blockingChecks", "artifactIssues", "pendingManualFiles"):
        if review[key] != trial["recheck"][key]:
            raise ValueError("交付试修结论与本次复验不一致 · " + key)
    if (receipt["handoffPassed"] is not trial["handoffPassed"]
            or sorted(receipt["manualReview"]) != review["localManualFiles"]):
        raise ValueError("交付试修的手工文件记录与复验结果不一致")
    if args.original:
        if args.reference:
            raise ValueError("交付文件试修未使用图页备份，请去掉 --reference")
        replay = work / "handoff"
        stage = replay / "result"
        stage.mkdir(parents=True)
        settings = argparse.Namespace(draft=args.original, out_dir=replay / "verified",
                                      strict_warnings=controls["strictWarnings"], require_handoff=controls["requireHandoff"])
        fresh = {}
        handoff_trial.trial(settings, fresh, replay, stage)
        if fresh["decision"] != "keep" or fresh["sourceInventorySha256"] != receipt["sourceInventorySha256"]:
            raise ValueError("原稿或手工文件与交付试修前记录不一致，请核对 --original")
        for key in ("sourceFiles", "before", "manualReview", "correctedFiles", "recheck"):
            if fresh[key] != receipt[key]:
                raise ValueError("原稿重放无法重现交付试修记录 · " + key)
        _compare_files(received, stage / "candidate", kept_trial=True)


def _run(args, result, proof, work):
    replayed = args.original is not None
    received = args.trial / "candidate" if args.trial else args.draft
    receipt = inventory.read_record(args.trial / "trial.json") if args.trial else None
    handoff = receipt and receipt["kind"] == "handoff"
    settings = (_replay_settings(args.original, received, receipt, work, args.reference) if replayed and not handoff
                else _settings(received, work / "check", result["manifestSha256"]))
    publish = work / "result"
    publish.mkdir()
    trial = {"stage": "检查输入"}
    try:
        draft_trial.trial(settings, work, publish, trial)
        draft_trial.verify_sources(settings, trial)
    finally:
        proof["stage"] = trial["stage"]
        if "pendingManualFiles" in trial:
            proof.update(pendingManualFiles=trial["pendingManualFiles"], manualReview=sorted(trial["manualReview"]))
        for key in ("boards", "reviewItems", "assumptions", "netChecks", "connectivityWarnings", "blockingChecks",
                    "failures", "artifactIssues", "coveragePassed", "connectivityPassed"):
            if key in trial.get("recheck", {}):
                proof[key] = trial["recheck"][key]
    proof["stage"] = "比对收件与独立重建结果"
    expected = "keep" if (replayed and not handoff) or trial.get("manualOnly") else "unchanged"
    if trial["decision"] != expected:
        proof["wouldChange"] = trial.get("correctedFiles", [])
        raise ValueError("原稿无法重现此次试修" if replayed else "当前收件仍需修复，请检查导出和交付文件")
    compared = _compare_files(received, publish / "candidate", kept_trial=receipt is not None)
    if receipt:
        if handoff:
            _handoff_claims(args, received, receipt, trial, work)
        else:
            _claims(received, receipt, trial, replayed)
        again = inventory.inspect_trial(args.trial, result["manifestSha256"], result["trialSha256"])
    else:
        again = inventory.inspect_draft(received, result["manifestSha256"])
    if not again["ok"]:
        raise ValueError("收件在复验期间发生变化")
    manual = sorted(receipt["manualReview"] if receipt else trial["manualReview"])
    count = max(trial["pendingManualFiles"], len(manual))
    proof.update(verified=trial["verified"], comparedFiles=compared, originalCompared=replayed,
                 manualReview=manual, pendingManualFiles=count, handoffPassed=bool(trial["handoffPassed"] and not count))
    if receipt and receipt.get("fit"):
        proof["fit"] = receipt["fit"]
    if args.require_handoff and not proof["handoffPassed"]:
        raise ValueError("离线交接仍有待确认项或需单独合并的手工文件")
    proof.update(ok=True, stage="完成")


def recheck(args, result):
    result["integrityPassed"] = result["ok"]
    proof = result["recheck"] = {"ok": False, "stage": "核对清单", "handoffPassed": False, "originalCompared": False}
    if not result["ok"]:
        return
    result["scope"] = "original trial replay" if args.original else "offline candidate rebuild"
    try:
        if not result["fullInventory"]:
            raise ValueError("重建复验需要完整清单，请核实旧稿后先执行 trial-draft")
        with tempfile.TemporaryDirectory(prefix="eda-recheck-") as directory:
            work = Path(directory)
            try:
                _run(args, result, proof, work)
            except draft_trial.ERRORS as exc:
                raise ValueError(draft_trial.diagnostic(exc, work)) from exc
    except draft_trial.ERRORS as exc:
        result["ok"] = False
        result["failures"].append(f"{proof['stage']} · {exc}")
