#!/usr/bin/env python3
"""Search the supplied Lanqiao embedded papers and rehearse their boundary cases."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
import zlib
from collections import Counter
from pathlib import Path

from lanqiao_support.sources import sources, verify
from lanqiao_support.techniques import matches, normalize, read_guide, select_tips
from lanqiao_support.trace import replay

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "resources" / "lanqiao"
COVERAGE = (
    "本资料覆盖第6～17届，按实作版本计数，分组与分场分开，主题可重叠。"
    "未见第8届省赛、第11届省赛第一场、第16届省赛 P2 客观卷及第16、17届国赛。"
    "第14届国赛另附的扩展板原理图不计试卷。页码按 PDF 顺序。练习与预期由题意推导，非官方答案。"
)
EDITIONS = ("六", "七", "八", "九", "十", "十一", "十二", "十三", "十四", "十五", "十六", "十七")
STAGES = {"p": "省赛", "省": "省赛", "省赛": "省赛", "f": "国赛", "国": "国赛", "国赛": "国赛", "决赛": "国赛"}
GROUPS = {"u": "大学组", "大学": "大学组", "大学组": "大学组", "g": "研究生组", "研究生": "研究生组", "研究生组": "研究生组"}
ALIASES = {"uart": "串口", "usart": "串口", "e2prom": "eeprom", "模数转换": "adc", "输入捕获": "测频"}


def _edition(value: str) -> int:
    token = value.strip().removeprefix("第").removesuffix("届")
    if token in EDITIONS:
        return EDITIONS.index(token) + 6
    if token.isascii() and token.isdecimal() and 6 <= int(token) <= 17:
        return int(token)
    raise ValueError("届次范围为 6～17，例如 --year 16 或 --year 第十六届")


def _token(value: str) -> str:
    return "".join(value.casefold().split())


def labels(paper: dict) -> list[str]:
    edition = paper["edition"]
    return [f"第{n}届{paper['stage']}" for n in (edition, EDITIONS[edition - 6])]


def _pick(choices: dict, raw: str) -> str:
    if _token(raw) not in choices:
        raise ValueError(f"无法识别 {raw!r}，可选 {' / '.join(sorted(set(choices.values())))}")
    return choices[_token(raw)]


def select(papers: list[dict], args: argparse.Namespace) -> list[dict]:
    edition = _edition(args.year) if args.year is not None else None
    stage = _pick(STAGES, args.stage) if args.stage is not None else None
    group = _pick(GROUPS, args.group) if args.group is not None else None
    topics = {t.lower(): t for p in papers for t in p["topics"]}
    wanted = {_pick(topics, ALIASES.get(_token(t), t)) for t in args.topic}
    term = normalize(args.search or "")
    code = args.paper.strip().upper() if args.paper is not None else None
    if (args.search is not None and not term) or code == "":
        raise ValueError("检索词和卷号不能为空")
    results = []
    for p in papers:
        if code is not None and code not in (p["id"], p["id"].split("-")[0], p["id"][:3]):
            continue
        if edition is not None and p["edition"] != edition:
            continue
        if (stage and p["stage"] != stage) or (group and p["group"] != group):
            continue
        if args.session and args.session != p["session"]:
            continue
        if not wanted.issubset(p["topics"]):
            continue
        if term:
            obj = p["objective"]
            values = [p["id"], *labels(p), p["source"]["file"], *p["topics"], *p["rules"], p["caution"], p["wiring"]]
            if obj:
                values.extend([obj["source"]["file"], *obj["focus"]])
            if not any(matches(v, term) for v in values):
                continue
        results.append(p)
    if not results:
        raise ValueError("未找到匹配的试卷，请用 lanqiao 查看卷号和收录范围。" + COVERAGE)
    return results


def summary(papers: list[dict]) -> dict:
    files = sources(papers)
    return {
        "editions": sorted({p["edition"] for p in papers}), "papers": len(papers),
        "combined": sum(p["kind"] == "综合卷" for p in papers),
        "objective": len(files) - len(papers), "files": len(files),
        "pages": sum(f["pages"] for f in files),
        "practice": sum(len(p["practice"]) for p in papers) + len(files) - len(papers),
        "topics": dict(Counter(t for p in papers for t in p["topics"]).most_common()),
    }


def board_notes(papers: list[dict]) -> str:
    boards = {b for p in papers for b in p["boards"]}
    lines = (ROOT / "references/19-ct117e.md").read_text(encoding="utf-8").splitlines()
    output, show = [], True
    for line in lines:
        if line.startswith("<!-- board "):
            name = line.removeprefix("<!-- board ").removesuffix(" -->")
            show = name == "all" or name in boards
        elif show:
            output.append(line)
    return "\n".join(output)


def write_html(path: Path, papers: list[dict], *, complete: bool = False,
               techniques: list[dict] | None = None, open_tips: bool = False) -> None:
    if path.suffix.lower() != ".html":
        raise ValueError("--out-html 需要一个新的 .html 文件名")
    if techniques is None:
        techniques = select_tips(read_guide(json.loads((ASSETS / "papers.json").read_bytes())), papers)
    # Progress depends on the paper bank, not which teaching notes are visible.
    bank = hashlib.sha256(json.dumps(papers, sort_keys=True).encode()).hexdigest()
    coverage = (f"本页收录 {len(sources(papers))} 份试卷。按实作版本计数，主题可重叠。"
                "页码按 PDF 顺序。练习与预期由题意推导，非官方答案。")
    if complete:
        coverage = COVERAGE
    payload = {"papers": papers, "coverage": coverage, "bank": bank, "board": board_notes(papers),
               "techniques": techniques, "openTips": open_tips,
               "labels": {p["id"]: labels(p) for p in papers}}
    page = (ASSETS / "study.template.html").read_text(encoding="utf-8")
    if page.count("__STUDY_DATA__") != 1:
        raise ValueError("练习页模板缺少数据位置")
    data = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as dest:
        dest.write(page.replace("__STUDY_DATA__", data))


def _unique(pairs: list) -> dict:
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError(f"轨迹字段重复 · {k}")
        result[k] = v
    return result


def run(args: argparse.Namespace) -> dict:
    all_papers = json.loads((ASSETS / "papers.json").read_bytes())
    if args.replay:
        if args.out_html:
            raise ValueError("--replay 和 --out-html 请分开执行")
        if args.paper is None:
            args.paper = "17P"
    papers = select(all_papers, args)
    techniques = None
    if args.tips is not None or args.out_html:
        techniques = select_tips(read_guide(all_papers), papers, args.tips or "")
        if args.tips is not None:
            matched = {e["paper"] for tip in techniques for e in tip["examples"]}
            papers = [p for p in papers if p["id"] in matched]
    detailed = args.detail or (len(papers) == 1 and args.tips is None)
    result = {"coverage": COVERAGE, "summary": summary(papers),
              "papers": papers if detailed else [
                  {k: v for k, v in p.items() if k not in ("rules", "caution", "practice", "objective", "wiring")}
                  | {"objective": {"source": p["objective"]["source"]} if p["objective"] else None}
                  for p in papers]}
    if args.tips is not None:
        result["techniques"] = techniques
        result["summary"]["techniques"] = len(techniques)
        result["summary"]["examples"] = sum(len(t["examples"]) for t in techniques)
    if args.source:
        result["verification"] = verify(args.source, papers)
    if args.replay:
        if [p["id"] for p in papers] != ["17P"]:
            raise ValueError("当前仅支持 17P 的时序复验")
        with args.replay.open("rb") as stream:
            raw = stream.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError("轨迹文件不能超过 1 MiB")
        result["trace"] = replay(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique))
    if args.out_html and not result.get("verification", {}).get("issues"):
        write_html(args.out_html, papers, complete=len(papers) == len(all_papers),
                   techniques=techniques, open_tips=args.tips is not None)
        result["html"] = str(args.out_html)
    return result


def display(result: dict, *, index: bool = False) -> None:
    s = result["summary"]
    print(f"{s['papers']} 个实作版本 · {s['objective']} 份客观卷 · {s['files']} 份试卷 · {s['pages']} 页 · {s['practice']} 道自测")
    print(result["coverage"])
    if "techniques" in result:
        print(f"{s['techniques']} 条关键技巧 · {s['examples']} 个例子 · 以下算例为教学推导")
        if index:
            print("用 --tips 两位编号或关键词查看做法、复验及原卷页码。")
        for t in result["techniques"]:
            print(f"\n{t['id']}  {t['group']} · {t['title']}")
            if index:
                continue
            print(f"  题眼 · {t['cue']}\n  方法 · {t['method']}\n  复验 · {t['check']}")
            for e in t["examples"]:
                print(f"  {e['paper']} {e['part']}第{e['pages']}页 · {e['text']}")
    else:
        print("  ".join(f"{k} {v}" for k, v in s["topics"].items()))
    for p in result["papers"] if "techniques" not in result else ():
        label = f"第{p['edition']}届{p['stage']}" + (p["group"] or "")
        print(f"{p['id']:<8} {label} · {p['title']} · {' / '.join(p['topics'])}")
        if "rules" not in p:
            continue
        print(p["source"]["file"])
        print(f"  板卡参考 · {p['wiring']}")
        for rule in p["rules"]:
            print("  " + rule)
        print(f"  注意 · {p['caution']}")
        questions = list(p["practice"])
        obj = p["objective"]
        if obj:
            print(obj["source"]["file"])
            for page, text in enumerate(obj["focus"], 1):
                print(f"  第{page}页 · {text}")
            print(f"  最后一题为客观卷第{obj['practice']['page']}页考点变式。")
            questions.append(obj["practice"])
        for i, item in enumerate(questions, 1):
            print(f"  自测 {i} · {item['prompt']}\n  预期 · {item['answer']}")
    if "verification" in result:
        v = result["verification"]
        print(f"试卷文件名与 SHA-256 一致 {v['matched']}/{v['files']}")
        for issue in v["issues"]:
            print("  " + issue["reason"] + " · " + issue["file"])
    if "trace" in result:
        trace = result["trace"]
        for line in trace["assumptions"]:
            print(line)
        for row in trace["rows"]:
            print(f"#{row['step']} {row['ms']} ms", json.dumps(row["state"], ensure_ascii=False))
            for diff in row.get("differences", []):
                print(f"  {diff['field']} · 预期 {diff['expected']}，输入记录 {diff['observed']}")
        print(f"比对 {trace['compared']} 项，差异 {trace['mismatches']} 项" if trace["compared"] else "仅推演，未提供观测值")
    if "html" in result:
        print(f"离线练习页 · {result['html']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="蓝桥杯嵌入式 · 查题、核对原卷、生成离线练习页、复验 17P 轨迹", allow_abbrev=False)
    parser.add_argument("--paper", help="卷号，例如 10P-G、11P2-U、15P1、17P。省略分组或场次列出候选")
    parser.add_argument("--year", "--edition", help="届次 6～17，可用中文届次")
    parser.add_argument("--stage", help="省赛 P 或国赛 F")
    parser.add_argument("--session", type=int, choices=(1, 2), help="仅选明确标注场次的卷")
    parser.add_argument("--group", help="大学组 U 或研究生组 G")
    parser.add_argument("--topic", action="append", default=[], help="实作主题，重复参数取交集")
    parser.add_argument("--search", help="按卷名、规则、提示、客观考点查找文字")
    parser.add_argument("--tips", nargs="?", action="append", const="", metavar="关键词或编号",
                        help="单独使用列目录。可用 --tips 长按、--paper 17P --tips 或 --tips 10 --tips 12 合并选择")
    parser.add_argument("--detail", action="store_true", help="展开所有命中的卡片，单套默认展开")
    parser.add_argument("--source", type=Path, help="只读比对所选卷的文件夹或 ZIP，按文件名和 SHA-256")
    parser.add_argument("--out-html", type=Path, help="生成所选题目的独立练习页，不覆盖已有文件")
    parser.add_argument("--replay", type=Path, help="重放 17P 采样轨迹，例如 examples/lanqiao/17P.json")
    parser.add_argument("--json", action="store_true", help="输出机器可读结果")
    args = parser.parse_args(argv)
    try:
        result = run(args)
    except (OSError, ValueError, OverflowError, RecursionError, zipfile.BadZipFile, zlib.error) as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        else:
            print(f"无法完成 · {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        index = args.tips == [""] and not any((args.detail, args.paper, args.year, args.stage, args.group,
                                             args.session, args.topic, args.search))
        display(result, index=index)
    return int(bool(result.get("verification", {}).get("issues") or result.get("trace", {}).get("mismatches")))


if __name__ == "__main__":
    raise SystemExit(main())
