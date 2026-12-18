#!/usr/bin/env python3
"""Compare two actual bench records on a copy. Keep only evidenced improvements on the same board."""
from __future__ import annotations

import argparse
from decimal import Decimal
import html
import json
from pathlib import Path
import tempfile

from bench_check import ERRORS, load_draft
import draft_inventory as inventory
from draft_support import bench_records as bench
from draft_support.manual_files import copy_checked
from draft_trial import diagnostic, publish_once, save


def same_observation(old, new):
    if "normalized" in old and "normalized" in new:
        return (Decimal(old["normalized"]) == Decimal(new["normalized"])
                and old.get("addresses") == new.get("addresses"))
    first = old["value"].strip().upper()
    second = new["value"].strip().upper()
    return bench.VERDICTS.get(first, first) == bench.VERDICTS.get(second, second)


def compare(config, baseline, updated, *, only, require_complete, require_measured=False, expected_serial=None):
    if not baseline["serial"].strip() or baseline["serial"] != updated["serial"]:
        raise ValueError("初测和复测必须填写相同的实物板号")
    if not baseline["operator"].strip() or not updated["operator"].strip():
        raise ValueError("请填写初测和复测记录人")
    if only and (len(set(only)) != len(only) or set(only) - baseline["items"].keys()):
        raise ValueError("--only 包含重复或未知的测试编号")
    before = bench.audit(config, baseline, bound=True)
    after = bench.audit(config, updated, bound=True)
    changes, resolved, failures = [], [], []
    if expected_serial is not None and baseline["serial"].strip() != expected_serial.strip():
        failures.append("初测和复测与指定的实物板号不符")
    if before["origin"] != after["origin"]:
        failures.append("初测和复测记录的来源声明不同，不能在不同来源间沿用测试项")
    if require_measured and (before["origin"] != "measured" or after["origin"] != "measured"):
        failures.append("要求初测和复测均由记录人声明为实物测量")
    for step, old, new in zip(config["steps"], before["rows"], after["rows"]):
        key = old["id"]
        if baseline["items"][key] == updated["items"][key]:
            continue
        changes.append({"id": key, "test": old["item"], "label": step["zh"], "before": old, "after": new})
        if only and key not in only:
            failures.append(f"{key} 超出 --only 指定的复测范围")
        if new["status"] != "PASS":
            failures.append(f"{key} 复测未通过 · {new['reason']}")
        elif old["status"] != "PASS":
            new_note = new["note"].strip()
            if (old["status"] == "FAIL" and same_observation(old, new)
                    and (not new_note or new_note == old["note"].strip())):
                failures.append(f"{key} 仅修改了失败判定，请记录复测读数或补充实际复测依据")
            else:
                resolved.append(key)
    if changes and not resolved:
        failures.append("没有待处理项在复测后通过")
    if (require_complete or require_measured) and not after["complete"]:
        failures.append("整份记录仍有待处理项")
    return {"serial": updated["serial"], "beforeOperator": before["operator"], "afterOperator": after["operator"],
            "beforeOrigin": before["origin"], "afterOrigin": after["origin"],
            "before": before["counts"], "after": after["counts"], "changes": changes, "resolved": resolved,
            "complete": after["complete"], "remaining": after["remaining"], "reviewItems": after["reviewItems"],
            "failures": failures}


def trial(args, work, report):
    config, manifest = load_draft(args.draft, args.expected_sha256)
    report.update(project=config["project"], revision=config["revision"], manifestSha256=manifest,
                  scopeSha256=config["scopeSha256"])
    baseline, first_hash, first_bound = bench.load_record(config, args.baseline, args.expected_baseline_sha256)
    updated, next_hash, next_bound = bench.load_record(config, args.record, args.expected_record_sha256)
    report.update(baselineSha256=first_hash, recordSha256=next_hash, baselineSerial=baseline["serial"],
                  recordSerial=updated["serial"], beforeOrigin=baseline.get("origin", "unknown"),
                  afterOrigin=updated.get("origin", "unknown"))
    if not first_bound or not next_bound:
        raise ValueError("复测需使用绑定本版设计和实物板号的 JSON。请在工作台核对 CSV 后再导出。")
    options = {"only": args.only, "require_complete": args.require_complete, "require_measured": args.require_measured,
               "expected_serial": args.expected_serial}
    comparison = compare(config, baseline, updated, **options)
    report.update(comparison)
    if comparison["failures"]:
        report["reason"] = " / ".join(comparison["failures"])
        return
    if comparison["changes"]:
        candidate = work / "candidate.json"
        copy_checked(args.record, candidate, next_hash)
        fresh, digest, bound = bench.load_record(config, candidate, next_hash)
        if not bound or compare(config, baseline, fresh, **options) != comparison:
            raise ValueError("复读副本未能重现初测与复测的差异")
        report["candidateSha256"] = digest
    if (not inventory.inspect_draft(args.draft, manifest)["ok"]
            or inventory.sha(args.baseline) != first_hash or inventory.sha(args.record) != next_hash):
        raise ValueError("复验期间草案或实测记录已改变，请重新运行")
    if comparison["changes"]:
        report.update(ok=True, decision="keep", candidate="candidate.json", reason="复测改善已复核，保留新版记录副本。")
    else:
        report.update(ok=True, decision="unchanged", reason="测试项没有变化，沿用原记录。")
    return config, baseline, updated


def new_receipt(args):
    return {"ok": False, "decision": "discard", "kind": "retest", "only": args.only,
            "requireComplete": args.require_complete or args.require_measured, "requireMeasured": args.require_measured,
            "expectedSerial": args.expected_serial}


def verify(args):
    """Replay the recorded decision from fixed local inputs, then enforce the recipient's own requirements."""
    root = args.verify
    files = {"trial.json", "changes.html", "candidate.json"}

    def snapshot():
        if (not inventory.regular(root, directory=True) or {p.name for p in root.iterdir()} != files
                or not all(inventory.regular(root / name) for name in files)):
            raise ValueError("需要完整的复测目录，内含 trial.json、changes.html 和 candidate.json")
        return {name: inventory.sha(root / name) for name in files}

    initial = snapshot()
    if args.expected_trial_sha256 is not None and initial["trial.json"] != args.expected_trial_sha256.lower():
        raise ValueError("trial.json 与独立保存的 SHA-256 不符")
    saved = inventory.read_record(root / "trial.json")
    only = saved.get("only")
    if (saved.get("decision") != "keep" or saved.get("kind") != "retest"
            or saved.get("candidate") != "candidate.json" or saved.get("ok") is not True
            or any(type(saved.get(key)) is not bool for key in ("requireComplete", "requireMeasured"))
            or (saved.get("expectedSerial") is not None and not isinstance(saved["expectedSerial"], str))
            or (only is not None and (not isinstance(only, list) or not only or not all(isinstance(s, str) for s in only)))):
        raise ValueError("该目录没有完整的复测保留记录")
    if args.record and (not inventory.regular(args.record) or inventory.sha(args.record) != initial["candidate.json"]):
        raise ValueError("复测副本与另行提供的复测原件不一致")
    replay = argparse.Namespace(**vars(args))
    replay.record = root / "candidate.json"
    replay.only = only
    replay.expected_serial = saved.get("expectedSerial")
    replay.require_complete = saved["requireComplete"]
    replay.require_measured = saved["requireMeasured"]
    computed = new_receipt(replay)
    with tempfile.TemporaryDirectory(prefix="eda-retest-") as directory:
        inputs = trial(replay, Path(directory), computed)
    if not inputs or computed["decision"] != "keep":
        raise ValueError("复测记录无法重现保留决定 · " + computed["reason"])
    if json.dumps(saved, sort_keys=True, allow_nan=False) != json.dumps(computed, sort_keys=True, allow_nan=False):
        raise ValueError("trial.json 与重新计算的读数、摘要或复测结论不一致")
    if (root / "changes.html").read_bytes() != change_page(computed).encode("utf-8"):
        raise ValueError("changes.html 与本次复验结果不一致")
    required = compare(*inputs, only=args.only, require_complete=args.require_complete,
                       require_measured=args.require_measured, expected_serial=args.expected_serial)
    if initial != snapshot() or (args.record and inventory.sha(args.record) != initial["candidate.json"]):
        raise ValueError("收件或原件在复验期间发生变化")
    return {"ok": not required["failures"], "verified": True, "recordedDecision": "keep",
            "decision": "discard" if required["failures"] else "keep", "trialSha256": initial["trial.json"],
            "candidateSha256": initial["candidate.json"], "baselineSha256": computed["baselineSha256"],
            "manifestSha256": computed["manifestSha256"],
            "recordCompared": bool(args.record and not args.record.samefile(replay.record)),
            "recordedOnly": only, "requestedOnly": args.only, **required}


def change_page(report):
    def esc(value):
        return html.escape(str(value))

    def finding(row, title):
        status = row["status"]
        verdict = {"": "未判定", "PASS": "通过", "FAIL": "失败", "REVIEW": "待确认"}[row["verdict"]]
        return (f'<div class="{status}"><div class="head">{title} · 人工{verdict} <b>{status}</b></div>'
                f'<strong>{esc(row["value"] or "—")}</strong>'
                f'<div>{esc(row["reason"])}</div><small>{esc(row["note"])}</small></div>')

    cards = []
    for row in report.get("changes", []):
        cards.append(f'<section><h2>{esc(row["id"])} · {esc(row["label"])}</h2><div class="pair">'
                     f'{finding(row["before"], "初测")}{finding(row["after"], "复测")}</div></section>')
    decision = {"keep": "已保留复测副本", "discard": "未保留复测副本", "unchanged": "沿用初测记录"}[report["decision"]]
    candidate = '<a href="candidate.json">查看复测 JSON</a>' if report.get("candidate") else ""
    title = " · ".join(esc(report[k]) for k in ("project", "revision", "serial") if report.get(k))
    sources, score = "", ""
    if "beforeOrigin" in report:
        if report["baselineSerial"] == report["recordSerial"] and report["beforeOrigin"] == report["afterOrigin"]:
            sources = bench.ORIGINS[report["beforeOrigin"]]
            if not report.get("serial"):
                sources += " · " + esc(report["baselineSerial"] or "未填板号")
        else:
            sources = (f'初测 · {esc(report["baselineSerial"])} · {bench.ORIGINS[report["beforeOrigin"]]}<br>'
                       f'复测 · {esc(report["recordSerial"])} · {bench.ORIGINS[report["afterOrigin"]]}')
    if "after" in report:
        count = sum(report["after"].values())
        score = f'通过项　{report["before"]["PASS"]} / {count} → {report["after"]["PASS"]} / {count}'
    limits = []
    if report.get("expectedSerial"):
        limits.append("指定板号 " + esc(report["expectedSerial"]))
    if report["only"]:
        limits.append("只允许 " + esc("、".join(report["only"])))
    if report["requireComplete"]:
        limits.append("要求全部通过")
    if report["requireMeasured"]:
        limits.append("要求声明实物测量")
    pending = report.get("remaining", []) + report.get("reviewItems", [])
    note = "复测表待处理 · " + "、".join(pending) if pending else ""
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
<title>复测对比 · {title}</title>
<style>
*{{box-sizing:border-box}}body{{margin:auto;max-width:1000px;padding:clamp(16px,4vw,46px);background:#f3f7f7;
font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif;color:#15333c;overflow-wrap:anywhere}}
h1{{margin:8px 0;font-size:clamp(23px,4vw,32px)}}h2{{font-size:17px;margin:0 0 12px}}
section,header{{background:white;border:1px solid #d4e1df;border-radius:12px;margin:16px 0;padding:clamp(14px,3vw,22px);break-inside:avoid}}
header{{background:#12343f;color:white;margin-top:0}}header strong{{color:#abeddb}}header p{{margin:4px 0}}
.head{{display:flex;align-items:center;gap:6px;justify-content:space-between;flex-wrap:wrap;font-size:14px}}
a{{color:#006451;margin-right:18px}}.pair{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:14px}}
.pair>div{{background:#f1f5f7;border-radius:8px;padding:14px}}small{{white-space:pre-wrap;color:#48606b}}
b{{color:#7d4800}}.pair .PASS{{background:#eaf7f2}}.PASS b{{color:#006451}}
.pair .FAIL,.pair .INVALID{{background:#fff1ec}}.FAIL b,.INVALID b,.discard{{color:#982e20}}
strong{{display:block;font-size:20px}}p:empty{{display:none}}@media print{{header,header strong{{background:white;color:black}}}}
</style><header><div class="head"><span>{title}</span><span>{sources}</span></div><h1>{decision}</h1>
<strong>{score}</strong><p>{" · ".join(limits)}</p></header>
<p class="{report["decision"]}">{esc(report["reason"])}</p><p>{esc(note)}</p>{candidate}<a href="trial.json">查看完整复验记录</a>
{''.join(cards)}<p>按本版计划核对读数和人工判定，实物性能仍需依照实际测试条件确认。</p></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True, help="Initial bench JSON")
    parser.add_argument("--record", type=Path, help="Retest JSON for the same board. Optional original with --verify")
    parser.add_argument("--only", nargs="+", help="Allow changes only to the listed step IDs, e.g. T06 T09")
    parser.add_argument("--require-complete", action="store_true", help="Require all steps to be cleared")
    parser.add_argument("--require-measured", action="store_true",
                        help="Require two real-measurement declarations and a complete retest")
    parser.add_argument("--expected-sha256", help="Expected draft manifest SHA-256")
    parser.add_argument("--expected-serial", help="Physical board ID expected in both records")
    parser.add_argument("--expected-baseline-sha256", help="Expected baseline JSON SHA-256")
    parser.add_argument("--expected-record-sha256", help="Expected retest JSON SHA-256")
    parser.add_argument("--expected-trial-sha256", help="Independent SHA-256 of trial.json for --verify")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--out-dir", type=Path, help="New directory outside the draft")
    action.add_argument("--verify", type=Path, help="Replay a received retest directory against --baseline without editing it")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.verify:
        try:
            report = verify(args)
        except ERRORS as exc:
            report = {"ok": False, "verified": False, "decision": "discard", "failures": [str(exc) or type(exc).__name__]}
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            print("复测结果已重现" if report["verified"] else "无法重现复测结果")
            if report["verified"]:
                print(f"{report['serial']} · {bench.ORIGINS[report['afterOrigin']]} · 改善 {'、'.join(report['resolved'])}")
                print("trial.json SHA-256 · " + report["trialSha256"])
            for reason in report["failures"]:
                print("[FAIL] " + reason)
            for item in report.get("remaining", []) + report.get("reviewItems", []):
                print("[REVIEW] " + item)
        return int(not report["ok"])
    report = new_receipt(args)
    try:
        if not args.record or args.expected_trial_sha256 is not None:
            raise ValueError("新建复测需要 --record。核对已有 trial.json 时用 --verify 替换 --out-dir")
        target = args.out_dir.resolve()
        if (args.out_dir.is_symlink() or target.exists() or target.is_relative_to(args.draft.resolve())
                or any(path.resolve().is_relative_to(target) for path in (args.baseline, args.record))):
            raise ValueError("请选择草案之外的新目录")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            work = Path(temp)
            output = work / "result"
            output.mkdir()
            try:
                trial(args, work, report)
                if "candidate" in report:
                    path = output / report["candidate"]
                    (work / report["candidate"]).rename(path)
                    if inventory.sha(path) != report["candidateSha256"]:
                        raise ValueError("发布前复测副本已改变")
            except ERRORS as error:
                output = work / "diagnostics"
                output.mkdir()
                report.pop("candidate", None)
                report.pop("candidateSha256", None)
                report.update(ok=False, decision="discard", reason=diagnostic(error, work))
            (output / "changes.html").write_text(change_page(report), encoding="utf-8", newline="\n")
            save(output / "trial.json", report)
            publish_once(output, target)
    except ERRORS as exc:
        report = {"ok": False, "decision": "discard", "error": str(exc)}
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"[{report['decision']}] {report.get('error') or report['reason']}")
        if "error" not in report:
            print("复测对比 · " + str(args.out_dir / "changes.html"))
            if "beforeOrigin" in report:
                print(f"初测 · {report['baselineSerial']} · {bench.ORIGINS[report['beforeOrigin']]}")
                print(f"复测 · {report['recordSerial']} · {bench.ORIGINS[report['afterOrigin']]}")
            if report.get("resolved"):
                print("复测通过项 · " + "、".join(report["resolved"]))
            for item in report.get("remaining", []) + report.get("reviewItems", []):
                print(f"[REVIEW] {item}")
    return 2 if "error" in report else int(not report["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
