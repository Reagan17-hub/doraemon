"""Apply design, checklist, roster and same-board retest policies without borrowing approvals."""
from __future__ import annotations

import bench_trial
import draft_inventory as inventory
import review_checklist_gen as reviews
from draft_support import bench_batch, bench_records as bench, handoff_data as bundle


def combine(sent, requested, report):
    """Recipients may add requirements. Never silently override the sender's checks."""
    bundle.check_policy(requested)
    rules = {k: sent[k] or requested[k] for k in bundle.REQUIREMENTS}
    roster = sent["expectedSerials"]
    if roster and requested["expectedSerials"] and set(roster) != set(requested["expectedSerials"]):
        report["failures"].append("收件人指定的板号清单与包内要求不一致 · 原清单 " + "、".join(roster))
    rules["expectedSerials"] = requested["expectedSerials"] or roster
    rules["only"] = sent["only"] or requested["only"]
    if sent["only"] and requested["only"]:
        rules["only"] = sorted(set(sent["only"]) & set(requested["only"]))
        if not rules["only"]:
            report["failures"].append("双方允许的复测范围没有交集")
    return rules


def review(root, text, out, report):
    config = reviews.draft_checklist(root)
    state = report["review"] = {"supplied": text is not None, "complete": False, "documented": False,
                                "scopeSha256": config["scopeSha256"]}
    if text is None:
        return
    path = bundle.materialize(out, "review.json", text)
    record = inventory.read_record(path)
    result = reviews.inspect_record(config, record)
    if (set(record) - {"format", "scopeSha256", "project", "revision", "reviewer", "items", "exportedAt"}
            or not reviews.valid_text(record.get("exportedAt", ""), 80)
            or any(set(item) != {"status", "note"} for item in record["items"].values())):
        raise ValueError("评审记录包含清单外字段，请从对应评审页重新导出")
    items = {item["id"]: item["zh"] for section in config["sections"] for item in section["items"]}
    missing = result["missingNotes"]
    state.update(recordSha256=inventory.sha(path), reviewerProvided=bool(result["reviewer"].strip()),
                 counts=result["counts"], complete=result["complete"], missingNotes=missing,
                 documented=result["documented"],
                 remaining=[{k: item[k] for k in ("id", "status", "text")} for item in result["remaining"]]
                 + [{"id": k, "status": "NOTE", "text": items[k]} for k in missing])
    if flagged := [item["id"] for item in result["remaining"] if item["status"] == "FLAG"]:
        report["failures"].append("评审仍有标记问题 · " + "、".join(flagged))


def retests(config, baseline, current, report):
    """Match by exact board ID, never by file name, file order or the most favorable result."""
    rules = report["policy"]
    if rules["only"] and not baseline:
        raise ValueError("指定复测范围时需要初测 JSON 和同板的当前记录")
    if not baseline:
        return
    by_serial = {b["serial"]: b for b in report["bench"]["boards"]}
    seen = set()
    for path in baseline:
        old, digest, bound = bench.load_record(config, path)
        serial = old["serial"].strip()
        if not bound or not serial or serial in seen or serial not in by_serial:
            raise ValueError(f"{path.name} 缺少唯一对应的板号或当前记录 · {serial}")
        seen.add(serial)
        board = by_serial[serial]
        new, _, _ = bench.load_record(config, current[board["recordFile"]], board["recordSha256"])
        # A reproduced improvement can still be simulated. Check the source declarations
        # separately below so a stricter receiving policy never erases the comparison.
        comparison = bench_trial.compare(config, old, new, only=rules["only"], require_complete=False)
        changes = [{"id": c["id"], "test": c["label"],
                    **{side: {key: c[side][key] for key in ("status", "value", "reason")}
                       for side in ("before", "after")}} for c in comparison["changes"]]
        failures = list(comparison["failures"])
        if not changes:
            failures.append("没有测试项变化，无法证明复测改善")
        report["retests"].append({"serial": serial, "initialFile": path.name, "baselineSha256": digest,
                                   "initialOrigin": comparison["beforeOrigin"], "origin": comparison["afterOrigin"],
                                   "operatorChanged": old["operator"] != new["operator"],
                                   "resolved": comparison["resolved"], "changes": changes, "ok": not failures})
        report["failures"].extend(f"{serial} · {message}" for message in failures)


def measurements(root, data, out, report, requested):
    config = bench.configuration(root)
    known = {s["step_id"] for s in config["steps"]}
    if (set(data["policy"]["only"]) | set(requested["only"])) - known:
        raise ValueError("指定了本版测试计划之外的复测编号")
    paths = {group: [bundle.materialize(out / group, f"{i:04d}.json", text)
                     for i, text in enumerate(data[group], 1)] for group in ("records", "baseline")}
    batch, _ = bench_batch.audit(config, paths["records"], report["policy"]["expectedSerials"])
    batch.update(scopeSha256=config["scopeSha256"], supplied=bool(paths["records"]))
    report["bench"] = batch
    report["failures"].extend(bench_batch.notices(batch))
    for board in batch["boards"]:
        errors = [r["id"] for r in board["issues"] if r["status"] in ("FAIL", "INVALID")]
        if errors:
            report["failures"].append(f'{board["serial"]} · 异常读数或判定 · ' + "、".join(errors))
    if batch["submitted"] and not batch["ok"] and not report["failures"]:
        report["failures"].append("板号或实测记录未通过")
    retests(config, paths["baseline"], {p.name: p for p in paths["records"]}, report)


def evaluate(data, root, out, report, requested):
    spec = inventory.read_record(root / "design_spec.json")
    report.update(project=reviews.project_name(spec), revision=inventory.revision(spec), retests=[])
    rules = report["policy"] = combine(data["policy"], requested, report)
    try:
        review(root, data["review"], out, report)
    except bench.ERRORS as exc:
        report["failures"].append(f"设计评审 · {exc}")
    try:
        measurements(root, data, out, report, requested)
    except bench.ERRORS as exc:
        report["failures"].append(f"逐板记录与复测 · {exc}")
    design = report["design"]
    checklist = report.get("review", {})
    batch = report.get("bench", {})
    measured = (batch.get("complete") and batch.get("origin") == "measured"
                and all(r["initialOrigin"] == "measured" for r in report["retests"]))
    targets = {
        "requireHandoff": (design["handoffPassed"], "离线设计交接仍有警告、待核对项或手工文件"),
        "requireReview": (checklist.get("documented"), "需要同版评审记录、评审人和每个通过或不适用项的依据"),
        "requireMeasured": (measured, "需要逐板完整通过，且全部记录（含初测和复测）均由记录人声明为实物测量"),
    }
    report["outstanding"] = []
    report["strictFailures"] = list(report["failures"])
    for flag, (passed, message) in targets.items():
        if not passed:
            report["outstanding"].append(flag)
            report["strictFailures"].append(message)
            if rules[flag]:
                report["failures"].append(message)
    report["strictPassed"] = not report["strictFailures"]
