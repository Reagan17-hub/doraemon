"""Local handoff summary. Never include names, free-form operator notes or active content from records."""
from __future__ import annotations

from html import escape
from pathlib import Path
from string import Template

from draft_support import bench_batch, bench_records as bench


LABELS = {"requireHandoff": "设计交接", "requireReview": "评审依据", "requireMeasured": "实测证据"}


def title(report):
    if not report["ok"]:
        return "未通过交接核对"
    if report["decision"] == "checked":
        return "只读核对完成"
    return "已重建工程副本" if report["mode"] == "verify" else "已生成工程交接包"


def scope(report):
    if report["ok"] and report.get("strictPassed"):
        return "本次范围内的设计、评审依据与实测声明均满足要求"
    if report["ok"]:
        return "可继续协作，严格交接仍缺" + "、".join(LABELS[key] for key in report["outstanding"])
    return "本次核对未通过"


def summary(report):
    lines = [title(report) + " · " + (scope(report) if report["ok"] else report["stage"])]
    if batch := report.get("bench"):
        if batch["submitted"]:
            lines.append(bench_batch.summary(batch) + " · " + origin(batch["origin"]))
            if not batch["expectedSerials"]:
                lines.append("未指定应交板号，仅核对收到的记录。")
            elif report.get("design", {}).get("boards"):
                lines.append(f'设计数量 {report["design"]["boards"]} 块 · 本次应交 {len(batch["expectedSerials"])} 块')
    for failure in report["failures"]:
        lines.append("  [!] " + failure)
    if report["ok"] and report["decision"] == "keep" and report["mode"] == "prepare":
        lines.append("请另行传递 handoff.json SHA-256 · " + report["handoffSha256"])
    if report.get("mode") == "verify" and not report.get("digestCompared"):
        lines.append("未提供独立的交接包摘要，无法据此确认来源。")
    lines.append("仅限离线工程交接，仍需核实原始证据和实际生产条件。")
    return "\n".join(lines)


def origin(value):
    return bench.ORIGINS.get(value, "来源混杂")


def esc(text):
    return escape(str(text))


def listing(entries):
    return "<ul>" + "".join(f"<li>{esc(v)}</li>" for v in entries) + "</ul>" if entries else ""


def card(key, label, metric, caption, state):
    return (f'<a class="metric {state}" href="#{key}"><span>{label}<i aria-hidden="true">↓</i></span>'
            f'<strong>{esc(metric)}</strong><small>{esc(caption)}</small></a>')


def metrics(report):
    design, review, batch = (report.get(k, {}) for k in ("design", "review", "bench"))
    count = design.get("comparedFiles", 0)
    first = card("design", "设计重建", f"{count} 份一致" if count else "未完成",
                 "离线交接通过" if design.get("handoffPassed") else "待核对设计文件与约束",
                 "ok" if count and design["handoffPassed"] else "pending")
    counts = review.get("counts", {})
    total = sum(counts.values())
    done = total - len(review.get("remaining", []))
    second = card("review", "设计评审", f"{done} / {total} 项" if counts else "未提供" if review.get("supplied") is False else "未核对",
                  f'问题 {counts["FLAG"]} · 待检查 {counts["OPEN"]} · 缺依据 {len(review["missingNotes"])}'
                  if counts else "需同版评审 JSON", "ok" if review.get("documented") else "pending")
    third = card("boards", "逐板记录", f'{batch["completeCount"]} / {batch["submitted"]} 份完整'
                 if batch.get("submitted") else "未提供" if batch else "未核对",
                 origin(batch["origin"]) if batch.get("submitted") else "未验证实物",
                 "ok" if batch.get("complete") and batch.get("origin") == "measured" else "pending")
    return first + second + third


def actions(report):
    receiving = report["mode"] == "verify"
    if not report["ok"]:
        return (listing(report["failures"]) +
                "<p>未发布交接副本。保留原始输入，核对上列问题后改用新目录重试。</p>")
    result = ""
    if report["strictFailures"]:
        result = '<details><summary>查看严格交接要求</summary>' + listing(report["strictFailures"]) + '</details>'
    if receiving:
        if report["digestCompared"]:
            result += "<p>已比对独立提供的交接包 SHA-256。</p>"
        else:
            result += '<p class="warn">未比对独立的包摘要。请向发送者核对文件来源及授权范围。</p>'
        result += ('<div class="actions"><a class="primary" href="candidate/hardware_portal.html">打开重建工程 ↗</a>'
                   '<a href="candidate/design_review_checklist.html">设计评审</a>'
                   '<a href="candidate/bench_workbench.html">实测工作台</a></div>')
        if report["review"]["supplied"] or report["bench"]["submitted"]:
            result += '<p>核对原件后，在对应工作台导入 evidence 目录中的 JSON。空白表不代表已完成评审或实测。</p>'
    else:
        result += ('<p>只需交接同目录的 <a href="handoff.json" target="_blank" rel="noopener">handoff.json ↗</a>。内含设计输入和所选记录原文，分享前核对姓名、备注和授权范围。'
                   '请经独立渠道提供下列摘要，收件人在技能目录调整文件路径后执行。</p>'
                   '<div class="command"><code id="command">python scripts/eda_skill.py handoff --verify "handoff.json" '
                   f'--expected-sha256 {esc(report["handoffSha256"])} --out-dir received --json</code>'
                   '<button type="button" id="copy" hidden>复制命令</button></div>')
    return result


def design_view(data):
    verified = data.get("verified")
    if not verified:
        return "<p>未完成独立重建。请先核对草案清单及规格、图页、约束与导出文件。</p>"
    result = (f'<p>{verified["schematicPages"]} 张图页 · {verified["connectivityChecks"]} 项连通性检查 · '
              f'{verified["independentExports"]} 份独立导出 · {verified["matchedDeliverables"]} 份交付文件</p>')
    for net, rule in verified["requiredNets"].items():
        result += f'<span class="tag">{esc(net)}　{rule["pinCount"]} / 最少 {rule["minRequired"]} 引脚</span>'
    for title, key in (("交接前核对", "reviewItems"), ("连通性警告", "connectivityWarnings"), ("设计假设", "assumptions")):
        if entries := data.get(key):
            result += f"<h3>{title}</h3>" + listing(entries)
    if verified.get("layoutWarnings"):
        result += "<h3>布局提示</h3>" + listing(verified["layoutWarnings"])
    return result


def review_view(data, restored):
    if not data:
        return "<p>未能完成评审记录核对。</p>"
    if not data.get("counts"):
        return "<p>评审记录无法匹配，请核对设计与版本。</p>" if data.get("supplied") else "<p>没有已核对的评审记录。请在本版评审页逐项填写依据并导出 JSON。</p>"
    counts = data["counts"]
    result = f'<p>通过 {counts["PASS"]} · 不适用 {counts["NA"]} · {"已填评审人" if data["reviewerProvided"] else "尚未填写评审人"}'
    if restored:
        result += '　<a href="evidence/review.json" target="_blank" rel="noopener">评审原件 ↗</a>'
    labels = {"FLAG": "问题", "OPEN": "待检查", "NOTE": "缺依据"}
    result += "</p>"
    for item in sorted(data["remaining"], key=lambda i: (i["status"] != "FLAG", i["id"])):
        state = "bad" if item["status"] == "FLAG" else "pending"
        result += (f'<article class="item {state}"><b>{esc(item["id"])} · {labels[item["status"]]}</b>'
                   f'<span>{esc(item["text"])}</span></article>')
    return result


def boards_view(report, restored):
    batch = report.get("bench")
    if not batch:
        return "<p>未完成逐板核对。</p>"
    serials = batch["expectedSerials"]
    scope_text = f"本次应交 {len(serials)} 块" if serials else "未指定应交板号，仅核对收到的记录"
    quantity = report["design"].get("boards")
    if quantity:
        scope_text = f"设计数量 {quantity} 块 · " + scope_text
    result = f"<p>{scope_text} · {esc(bench_batch.summary(batch))}</p>"
    if not batch["submitted"]:
        return result + "<p>未附当前记录。计划数量不作为板号清单。</p>"
    retests = {r["serial"]: r for r in report["retests"]}
    for board in batch["boards"]:
        serial = board["serial"]
        test = retests.get(serial)
        pending = not board["complete"] or (test and not test["ok"])
        state = "pending" if pending or board["origin"] != "measured" else "ok"
        if not pending:
            state += " complete"
        result += (f'<article class="item {state}"><div><b>{esc(serial)}</b>'
                   f'<small>{esc(origin(board["origin"]))} · 通过 {board["counts"]["PASS"]} / {sum(board["counts"].values())}</small>')
        if restored:
            result += f'<a href="evidence/records/{esc(board["recordFile"])}" target="_blank" rel="noopener">当前记录 ↗</a>'
            if test:
                result += f'　<a href="evidence/baseline/{esc(test["initialFile"])}" target="_blank" rel="noopener">初测 ↗</a>'
        result += "</div><div>"
        if board["complete"]:
            result += "本板记录完整"
        result += listing(board["reviewItems"])
        for issue in board["issues"]:
            result += (f'<p><b>{esc(issue["id"])} · {issue["status"]}</b>　{esc(issue["value"])} '
                       f'· {esc(issue["reason"])}</p>')
        if test:
            result += "<h3>" + ("同板复测改善已重现" if test["ok"] else "本次复测未通过") + "</h3>"
            if test["operatorChanged"]:
                result += "<small>初测与复测的记录人字段不同</small>"
            for change in test["changes"]:
                old, new = change["before"], change["after"]
                result += (f'<div class="delta"><b>{esc(change["id"])} · {esc(change["test"])}</b>'
                           f'<div>{esc(old["value"] or "空白")} ({old["status"]}) → {esc(new["value"] or "空白")} '
                           f'({new["status"]})</div><small>{esc(old["reason"])} → {esc(new["reason"])}</small></div>')
        result += "</div></article>"
    return result


def render(report):
    restored = report["ok"] and report["mode"] == "verify"
    body = Template((Path(__file__).resolve().parents[2] / "resources/handoff.template.html").read_text(encoding="utf-8"))
    required = [label for key, label in LABELS.items() if report.get("policy", {}).get(key)]
    mode = "收件复验" if report["mode"] == "verify" else "交接准备"
    state = "bad" if not report["ok"] else "ok" if report["strictPassed"] else "pending"
    hashes = "".join(f'<div><b>{name}</b><code>{esc(report[key])}</code></div>' for key, name in (
        ("handoffSha256", "交接包"), ("manifestSha256", "原草案清单"), ("candidateSha256", "重建清单")) if key in report)
    return body.substitute(mode=mode, heading=title(report), project=esc(report.get("project", "工程交接")),
                           revision=esc(report.get("revision") or "版本未标注"), status=state, scope=esc(scope(report)),
                           cards=metrics(report), actions=actions(report), hashes=hashes, stage=esc(report["stage"]),
                           rules="、".join(required) or "基础核对", design=design_view(report.get("design", {})),
                           review=review_view(report.get("review", {}), restored), boards=boards_view(report, restored))
