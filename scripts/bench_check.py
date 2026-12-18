#!/usr/bin/env python3
"""Check a bench JSON or testplan CSV against a draft and optionally open it in a new offline worksheet."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import draft_inventory as inventory
from draft_support import bench_batch, bench_records as bench
from draft_support.manual_files import BENCH_LOG

TEMPLATE = Path(__file__).resolve().parents[1] / "resources/bench_workbench.template.html"
ERRORS = bench.ERRORS


def render_html(config, record=None, *, bound=True, require_measured=False):
    data = {"config": config, "record": record, "bound": bound, "requireMeasured": require_measured}
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    payload = payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    return TEMPLATE.read_text(encoding="utf-8").replace("__BENCH_DATA__", payload)


def draft_worksheet(root, review):
    return render_html(bench.configuration(root, review))


def load_draft(root, expected=None):
    verified = inventory.inspect_draft(root, expected)
    if not verified["ok"] or not verified["fullInventory"]:
        details = " / ".join(verified["failures"]) or "需要完整的 draft_manifest.json"
        raise ValueError("请先核对草案 · " + details)
    return bench.configuration(root), verified["manifestSha256"]


def check(args):
    received = None
    if args.trial:
        received = inventory.inspect_trial(args.trial, args.expected_sha256, args.expected_trial_sha256)
        if not received["ok"]:
            raise ValueError("试修目录核对失败 · " + " / ".join(received["failures"]))
        root = args.trial / "candidate"
        path = args.record or args.trial / "preserved" / BENCH_LOG
        if not args.record and not args.records and not path.is_file():
            raise ValueError("该试修没有另存测试表，请用 --record 指定要复核的实测记录")
    else:
        if args.expected_trial_sha256 is not None:
            raise ValueError("--expected-trial-sha256 requires --trial")
        root = args.draft
        path = args.record or root / BENCH_LOG
    config, manifest = load_draft(root, args.expected_sha256)
    if args.records:
        if args.expected_record_sha256 is not None:
            raise ValueError("--expected-record-sha256 只用于单份实测记录")
        paths = bench_batch.expand(args.records)
        result, digests = bench_batch.audit(config, paths, args.expected_serials)
    else:
        record, digest, bound = bench.load_record(config, path, args.expected_record_sha256)
        if args.expected_serials and (len(args.expected_serials) != 1 or not record["serial"].strip()
                                      or record["serial"].strip() != args.expected_serials[0].strip()):
            raise ValueError("实测记录与预期板号不符，多板核对请用 --records")
        result = bench.audit(config, record, bound=bound)
        result.update(recordSha256=digest, recordFile=path.name)
        digests = [(path, digest)]
    result.update(project=config["project"], revision=config["revision"], scopeSha256=config["scopeSha256"],
                  manifestSha256=manifest)
    result["policyFailures"] = []
    if args.require_measured and result["origin"] != "measured":
        result["policyFailures"].append("要求记录人声明实物测量，模拟或未声明来源的记录不能通过")
    if (args.require_complete or args.require_measured) and not result["complete"]:
        result["policyFailures"].append("要求每块板的记录完整并逐项通过")
    if result["policyFailures"]:
        result["ok"] = False
    if received:
        result["trialSha256"] = received["trialSha256"]
        intact = inventory.inspect_trial(args.trial, manifest, received["trialSha256"])["ok"]
    else:
        intact = inventory.inspect_draft(root, manifest)["ok"]
    if (not intact or (args.records and paths != bench_batch.expand(args.records))
            or any(not inventory.regular(p) or inventory.sha(p) != value for p, value in digests)):
        raise ValueError("核对时记录或草案发生变化，请重新读取")
    if args.out_html:
        target = args.out_html
        if target.resolve().is_relative_to((args.trial or root).resolve()):
            raise ValueError("请在草案或试修目录外保存新的实测工作台")
        if target.exists() or target.is_symlink():
            raise ValueError("输出已存在，请选择新的 HTML 文件名")
        if args.records:
            page = bench_batch.render_html(result)
        else:
            blank = not bound and record == bench.blank_record(config)
            page = render_html(config, None if blank else record, bound=bound or blank,
                               require_measured=args.require_measured)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(page)
        result["outHtml"] = str(target)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--draft", type=Path, help="Complete pipeline draft. Reads bench_test_log.csv by default")
    source.add_argument("--trial", type=Path, help="Kept trial-draft or trial-handoff. Reads preserved bench_test_log.csv")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--record", type=Path, help="Bench JSON or nine-column UTF-8 testplan CSV")
    inputs.add_argument("--records", nargs="+", type=Path, help="Batch of board JSON files or dedicated directories (one level)")
    parser.add_argument("--expected-serials", nargs="+", help="Exact board ID or batch roster. Duplicate boards cannot count twice")
    parser.add_argument("--expected-sha256", help="Expected SHA-256 of the selected draft manifest")
    parser.add_argument("--expected-trial-sha256", help="Expected SHA-256 of trial.json for --trial")
    parser.add_argument("--expected-record-sha256", help="Expected SHA-256 of the measurements")
    parser.add_argument("--out-html", type=Path, help="New offline worksheet or batch report")
    parser.add_argument("--require-complete", action="store_true", help="Require a bound, identified board with every row passed")
    parser.add_argument("--require-measured", action="store_true",
                        help="Also require an explicit real-measurement declaration. Implies --require-complete")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result = check(args)
    except ERRORS as exc:
        result = {"ok": False, "complete": False, "error": str(exc) or type(exc).__name__}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif "error" in result:
        print(f"[FAIL] {result['error']}")
    elif result.get("batch"):
        print(bench_batch.summary(result))
        for origin, count in sorted(result["originCounts"].items()):
            print(f"{bench.ORIGINS[origin]} · {count} 块")
        if not result["expectedSerials"]:
            print("按收到的记录统计，未核对应交板号清单。")
        for note in bench_batch.notices(result):
            print(f"[FAIL] {note}")
        for row in result["hotspots"]:
            for group, label in (("problems", "FAIL"), ("pending", "REVIEW")):
                if row[group]:
                    print(f"[{label}] {row['id']} · {row['item']} · {', '.join(row[group])}")
        for board in result["boards"]:
            for issue in board["reviewItems"]:
                print(f"[REVIEW] {board['serial']} · {issue}")
        print("本批记录核对完成" if result["complete"] and result["ok"] else "本批记录待处理")
        if result.get("outHtml"):
            print("逐板核对报告 · " + result["outHtml"])
    else:
        print(f"{result['project']} · {result['revision'] or '修订未指定'} · {result['serial'] or '板号未填'}")
        print(bench.ORIGINS[result["origin"]])
        print("  ".join(f"{status} {count}" for status, count in result["counts"].items()))
        for row in result["rows"]:
            if row["status"] != "PASS":
                print(f"[{row['status']}] {row['id']} · {row['item']} · {row['value'] or '—'} · {row['reason']}")
        for note in result["reviewItems"]:
            print(f"[REVIEW] {note}")
        print("记录核对完成" if result["complete"] and result["ok"] else "记录仍有待处理项")
        if result.get("outHtml"):
            print("实测工作台 · " + result["outHtml"])
    if not args.json:
        for failure in result.get("policyFailures", []):
            print(f"[FAIL] {failure}")
    return 2 if "error" in result else int(not result["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
