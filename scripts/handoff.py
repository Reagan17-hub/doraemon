#!/usr/bin/env python3
"""Prepare or independently reopen an offline engineering handoff. No live EDA or manufacturing actions."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile

import draft_inventory as inventory
import draft_trial
from draft_support import handoff_checks, handoff_data as bundle, handoff_report


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--draft", type=Path, help="Sealed pipeline draft or a kept trial's candidate directory")
    source.add_argument("--verify", type=Path, metavar="HANDOFF.JSON", help="Replay a received handoff on a private copy")
    parser.add_argument("--review", type=Path, help="Include the original review JSON, with reviewer and notes")
    parser.add_argument("--records", type=Path, nargs="+", help="Latest bench JSONs or dedicated directories (one per board)")
    parser.add_argument("--baseline", type=Path, nargs="+", help="Initial JSONs for boards that were retested")
    parser.add_argument("--only", nargs="+", metavar="ID", help="Allow only these retest changes, e.g. T06 T09")
    parser.add_argument("--expected-serials", nargs="+", metavar="SN", help="Exact physical board roster")
    parser.add_argument("--expected-sha256", help="Independent SHA-256 of the received handoff.json")
    parser.add_argument("--expected-manifest-sha256", help="Independent SHA-256 of the original draft_manifest.json")
    parser.add_argument("--expected-revision", help="Check the exact hardware revision, e.g. 'Rev C'")
    parser.add_argument("--require-handoff", action="store_true", help="Require a clean offline design recheck")
    parser.add_argument("--require-review", action="store_true", help="Require a named review with notes for every PASS/NA")
    parser.add_argument("--require-measured", action="store_true", help="Require complete operator-declared real readings")
    parser.add_argument("--strict", action="store_true", help="Require all three checks above, for the evaluated boards")
    parser.add_argument("--out-dir", type=Path, help="New directory for report and accepted files. Omit to check only")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def validate(args):
    if args.verify and (args.review or args.records or args.baseline):
        raise ValueError("收件复验仅读取包内原件。另有记录时，请在核对后用 --draft 重新生成交接文件")
    if args.draft and args.expected_sha256 is not None:
        raise ValueError("--expected-sha256 用于 --verify，绑定原稿请用 --expected-manifest-sha256")
    if args.expected_revision is not None and not args.expected_revision.strip():
        raise ValueError("预期修订版不能为空")
    bundle.check_policy(bundle.policy(args))
    target = args.out_dir
    if not target:
        return
    if target.exists() or target.is_symlink():
        raise ValueError("输出已存在，请选择新目录")
    for path in (args.draft, args.review, args.verify, *(args.records or []), *(args.baseline or [])):
        if path and target.resolve().is_relative_to(path.resolve()):
            raise ValueError("请在输入目录之外另选输出目录")
    target.parent.mkdir(parents=True, exist_ok=True)


def run(args, work, stage, report):
    report["stage"] = "核对交接文件"
    document = work / bundle.DOCUMENT
    if args.verify:
        raw = bundle.read(args.verify)

        def unchanged():
            return inventory.regular(args.verify) and inventory.sha(args.verify) == report["handoffSha256"]
    else:
        raw, unchanged = bundle.collect(args, report)
    document.write_bytes(raw)
    report["handoffSha256"] = bundle.digest(raw)
    saved = bundle.read(document)
    if saved != raw:
        raise ValueError("交接副本与输入不符")
    data = bundle.open_document(saved, args.expected_sha256)
    report["digestCompared"] = args.expected_sha256 is not None
    report["stage"] = "按清单还原设计输入"
    source = work / "source"
    prior, rules = bundle.restore(data, source, args.expected_manifest_sha256)
    report["manifestSha256"] = inventory.sha(source / inventory.MANIFEST)
    report["manifestCompared"] = args.expected_manifest_sha256 is not None
    report["stage"] = "独立重建并复验"
    candidate = work / "candidate"
    proof = bundle.rebuild(source, candidate, prior, rules, report)
    report["stage"] = "核对同版评审和逐板记录"
    evidence = work / "evidence"
    revision = inventory.revision(inventory.read_record(candidate / "design_spec.json"))
    if args.expected_revision is not None and revision != args.expected_revision:
        report["failures"].append(f"修订版不符 · 预期 {args.expected_revision} · 收到 {revision or '未标注'}")
    handoff_checks.evaluate(data, candidate, evidence, report, bundle.policy(args))
    if report["failures"]:
        return
    report["stage"] = "复读最终副本和输入"
    if args.verify and args.out_dir:
        proof = inventory.relocate_summary(candidate, args.out_dir / "candidate", portable=True, expected=proof)
    if not inventory.inspect_draft(candidate, proof)["ok"]:
        raise ValueError("重建草案在核对期间发生变化")
    for group in ("records", "baseline"):
        for index, original in enumerate(data[group], 1):
            if bundle.read(evidence / group / f"{index:04d}.json") != original.encode():
                raise ValueError("实测记录在核对期间发生变化")
    if data["review"] is not None and bundle.read(evidence / "review.json") != data["review"].encode():
        raise ValueError("评审记录在核对期间发生变化")
    if inventory.sha(document) != report["handoffSha256"] or not unchanged():
        raise ValueError("交接文件、草案或所选记录发生变化，请重新读取")
    if args.out_dir and args.verify:
        draft_trial.publish_once(candidate, stage / "candidate")
        if evidence.exists():
            draft_trial.publish_once(evidence, stage / "evidence")
        report["candidateSha256"] = proof
    elif args.out_dir:
        document.rename(stage / bundle.DOCUMENT)
    report.update(ok=True, stage="完成", decision="keep" if args.out_dir else "checked")


def execute(args):
    report = {"ok": False, "mode": "verify" if args.verify else "prepare", "stage": "检查参数",
              "decision": "discard" if args.out_dir else "blocked", "failures": [], "strictPassed": False}
    validate(args)
    parent = args.out_dir.parent if args.out_dir else None
    with tempfile.TemporaryDirectory(prefix="eda-handoff-", dir=parent) as tmp:
        work = Path(tmp).resolve()
        stage = work / "result"
        stage.mkdir()
        try:
            run(args, work, stage, report)
        except draft_trial.ERRORS as error:
            report["failures"].append(draft_trial.diagnostic(error, work))
        if not report["ok"]:
            report["strictPassed"] = False
            report["strictFailures"] = list(dict.fromkeys([*report.get("strictFailures", []), *report["failures"]]))
            # Never publish a partial candidate, even if a move was interrupted.
            stage = work / "diagnostics"
            stage.mkdir()
        if args.out_dir:
            draft_trial.save(stage / "report.json", report)
            (stage / "index.html").write_text(handoff_report.render(report), encoding="utf-8", newline="\n")
            draft_trial.publish_once(stage, args.out_dir)
    return report


def main():
    args = parse_args()
    try:
        result = execute(args)
        code = 0 if result["ok"] else 1
    except draft_trial.ERRORS as error:
        result = {"ok": False, "stage": "输入或输出", "decision": "blocked", "failures": [str(error)]}
        code = 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    else:
        print(handoff_report.summary(result))
        if args.out_dir and code != 2:
            print("查看核对结果 ·", args.out_dir / "index.html")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
