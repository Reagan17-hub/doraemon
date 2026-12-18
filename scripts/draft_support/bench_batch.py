"""Aggregate one scoped measurement record per physical board. Never pick the most favorable duplicate."""
from __future__ import annotations

from collections import Counter, defaultdict
import html

import draft_inventory as inventory
from draft_support import bench_records as bench


def expand(paths):
    result = []
    for path in paths:
        if path.is_dir() and inventory.regular(path, directory=True):
            found = sorted(p for p in path.iterdir() if p.suffix.lower() in (".json", ".csv"))
            if not found:
                raise ValueError(f"{path.name} 中没有实测记录。请提供文件或专用记录目录")
            result.extend(found)
        else:
            result.append(path)
    return result


def audit(config, paths, expected_serials):
    expected = [s.strip() for s in expected_serials or []]
    wanted = set(expected)
    if "" in wanted or len(wanted) != len(expected):
        raise ValueError("--expected-serials 包含空白或重复板号")
    groups = defaultdict(list)
    excluded, digests = [], []
    for path in paths:
        try:
            data, digest, bound = bench.load_record(config, path)
            digests.append((path, digest))
            if not bound:
                raise ValueError("请先在实测工作台核对 CSV 来源和板号，导出对应 JSON")
            serial = data["serial"].strip()
            if not serial:
                raise ValueError("实测记录未填写板号")
            record = bench.audit(config, data, bound=True)
        except bench.ERRORS as error:
            reason = "无法读取记录文件" if isinstance(error, OSError) or path.is_symlink() else str(error)
            excluded.append({"recordFile": path.name, "reason": reason})
            continue
        issues = [{key: row[key] for key in ("id", "status", "value", "reason")}
                  for row in record["rows"] if row["status"] != "PASS"]
        groups[serial].append({"serial": serial, "recordFile": path.name, "recordSha256": digest,
                               "origin": record["origin"], "complete": record["complete"], "counts": record["counts"],
                               "issues": issues, "reviewItems": record["reviewItems"]})
    missing = sorted(wanted - groups.keys())
    unexpected = sorted(groups.keys() - wanted) if wanted else []
    duplicates = sorted(key for key, group in groups.items() if len(group) > 1)
    boards = []
    for serial, entries in sorted(groups.items()):
        if len(entries) == 1 and (not wanted or serial in wanted):
            boards.extend(entries)
        else:
            reason = "板号重复，未替你选择初测或复测" if len(entries) > 1 else "板号不在预期清单"
            excluded.extend({"recordFile": b["recordFile"], "recordSha256": b["recordSha256"],
                             "serial": serial, "reason": reason} for b in entries)
    findings = {s["step_id"]: {"id": s["step_id"], "item": s["zh"], "problems": [], "pending": []}
                for s in config["steps"]}
    for board in boards:
        for row in board["issues"]:
            group = "problems" if row["status"] in ("FAIL", "INVALID") else "pending"
            findings[row["id"]][group].append(board["serial"])
    hotspots = sorted((v for v in findings.values() if v["problems"] or v["pending"]),
                      key=lambda v: (-len(v["problems"]), -len(v["pending"]), v["id"]))
    completed = sum(b["complete"] for b in boards)
    sources = Counter(board["origin"] for board in boards)
    origin = "mixed" if len(sources) > 1 else next(iter(sources), "unknown")
    ok = bool(boards) and not (origin == "mixed" or excluded or missing or any(item["problems"] for item in hotspots))
    return {"batch": True, "ok": ok, "complete": ok and completed == len(boards),
            "origin": origin, "originCounts": dict(sources),
            "submitted": len(paths), "boardCount": len(boards), "completeCount": completed,
            "expectedSerials": expected, "missingSerials": missing, "unexpectedSerials": unexpected,
            "duplicateSerials": duplicates, "excluded": excluded, "boards": boards, "hotspots": hotspots}, digests


def notices(result):
    if result["origin"] == "mixed":
        yield "记录来源混杂，请将实物、模拟和未声明来源的记录分开核对"
    for key, label in (("missingSerials", "缺少板号"), ("unexpectedSerials", "清单外板号"),
                       ("duplicateSerials", "重复板号")):
        if result[key]:
            yield label + " · " + "、".join(result[key])
    for item in result["excluded"]:
        yield " · ".join(filter(None, (item["recordFile"], item.get("serial"), item["reason"])))


def summary(result):
    return (f"提交 {result['submitted']} 份 · 纳入 {result['boardCount']} 块 · 核对完成 {result['completeCount']} 块"
            f" · 排除 {len(result['excluded'])} 份")


def render_html(result):
    """A shareable, local report. Omit private notes, operator names and absolute file locations."""
    esc = html.escape
    title = " · ".join(esc(v) for v in (result["project"], result["revision"]) if v)
    scope = (f"按清单核对 {len(result['expectedSerials'])} 个板号" if result["expectedSerials"]
             else "只核对收到的记录，未提供应交板号清单")
    state = "本批记录核对完成" if result["complete"] and result["ok"] else "本批记录待处理"
    sources = "　".join(f"{bench.ORIGINS[key]} {n} 块" for key, n in sorted(result["originCounts"].items()))
    alerts = "".join(f"<li>{esc(msg)}</li>" for msg in [*notices(result), *result["policyFailures"]])
    if alerts:
        alerts = f'<section class="warn"><h2>先核对交件</h2><ul>{alerts}</ul></section>'
    anchors = {board["serial"]: f"b{n}" for n, board in enumerate(result["boards"])}
    steps = []
    for item in result["hotspots"]:
        parts = []
        for key, label in (("problems", "异常"), ("pending", "待确认或未录入")):
            serials = item[key]
            if serials:
                links = " ".join(f'<a href="#{anchors[s]}">{esc(s)}</a>' for s in serials)
                parts.append(f'<p>{label} {len(serials)} 块　{links}</p>')
        steps.append(f'<article><b>{esc(item["id"])} · {esc(item["item"])}</b>{"".join(parts)}</article>')
    problems = '<section><h2>按项目定位</h2>' + "".join(steps) + "</section>" if steps else ""
    details = []
    for board in sorted(result["boards"], key=lambda b: b["complete"]):
        key = board["serial"]
        label = ("已完成" if board["complete"] else "待处理") + " · " + bench.ORIGINS[board["origin"]]
        notes = [f'<p>{esc(row["id"])} · <b>{esc(row["status"])}</b> · {esc(row["value"] or "—")} · '
                 f'{esc(row["reason"])}</p>' for row in board["issues"]]
        notes.extend(f'<p>{esc(note)}</p>' for note in board["reviewItems"])
        details.append(f'<article id="{anchors[key]}"><b>{esc(key)} · {label}</b>　{esc(board["recordFile"])}'
                       f'{"".join(notes)}<small>SHA-256　{esc(board["recordSha256"])}</small></article>')
    boards = "<section><h2>逐板核对</h2>" + "".join(details) + "</section>" if details else ""
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
<title>{state} · {title}</title>
<style>
*{{box-sizing:border-box}}body{{margin:auto;max-width:960px;padding:clamp(15px,4vw,44px);background:#f1f6f6;
color:#15323b;overflow-wrap:anywhere;font:15px/1.7 system-ui,"Microsoft YaHei",sans-serif}}
header,section{{border:1px solid #d0e0df;background:white;margin:16px 0;padding:clamp(15px,3vw,28px);border-radius:14px}}
header{{color:#eefbfa;background:#133741}}header p{{color:#b1ecdd;font-size:17px;font-weight:600}}
h1,h2,p{{margin:4px 0}}h1{{font-size:clamp(23px,4vw,32px)}}h2{{font-size:19px}}
article{{padding:12px 0;border-top:1px solid #dde6e9;break-inside:avoid;scroll-margin-top:12px}}
a{{display:inline-block;padding:2px 7px 2px 0;color:#006358;font-weight:600}}article:target{{background:#d9f4ec}}
small{{display:block;color:#526b72}}.warn{{border-left:4px solid #ad4433}}li{{color:#852c19}}
@media print{{header,header p{{color:black;background:white}}}}
</style><header>{title}<h1>{state}</h1><p>{summary(result)}</p>{scope}<div>{sources}</div></header>
{alerts}{problems}{boards}<small>设计摘要　{esc(result["scopeSha256"])}</small>
<p>只统计同版、板号唯一的记录。已提供清单时，清单外记录也会排除。结果仅反映提交的读数和判定。</p></html>"""
