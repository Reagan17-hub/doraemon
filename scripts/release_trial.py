#!/usr/bin/env python3
"""Build one SMT set from copies and run the recipient's offline audit before keeping it."""
from __future__ import annotations

import argparse
import html
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from release_pack import (ARCHIVE_ERRORS, compare_assemblies, fingerprint, pack_release, read_object,
                          stream_digest, verify_archive)
from run_gate import decode_assembly

SCRIPTS = Path(__file__).resolve().parent


def save(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def summary(report: dict) -> dict:
    result = {
        "ok": report.get("ok") is True,
        "executed": report.get("gatesExecuted", []),
        "skipped": report.get("gatesSkipped", {}),
        "failures": list(report.get("failures", [])),
        "warnings": [],
        "checks": {},
    }
    for name, check in report.get("gates", {}).items():
        result["checks"][name] = {"ok": check.get("ok") is True, "warnings": len(check.get("warnings") or [])}
        for key in ("failures", "warnings"):
            messages = check.get(key) or (check.get("violations") if key == "failures" else [])
            result[key].extend(f"{name} · {message}" for message in messages or [])
    return result


def copy_inputs(args, work: Path, report: dict) -> tuple[dict, list[str]]:
    """Keep repeatable, relative paths in gate.json and original basenames in the local trial."""
    originals = {}
    flags = []
    for role in ("gerber", "bom", "pnp", "fab_bundle", "net", "plans", "spec", "lock", "snapshot", "images", "baseline"):
        inputs = getattr(args, role)
        if not inputs:
            continue
        if role != "baseline":
            flags.append("--" + role.replace("_", "-"))
        for index, path in enumerate(inputs if isinstance(inputs, list) else [inputs]):
            if not path.is_file():
                raise ValueError(f"Missing {role} input: {path}")
            label = f"{role}-{index + 1}" if isinstance(inputs, list) else role
            local = Path("source") / label / path.name
            dest = work / local
            dest.parent.mkdir(parents=True)
            with path.open("rb") as src, dest.open("xb") as target:
                digest = stream_digest(src, target)
            if not digest["bytes"] and role != "baseline":
                raise ValueError(f"Empty {role} input: {path.name}")
            report["inputs"][label] = {"name": path.name, **digest}
            originals[label] = (path, dest, digest)
            if role != "baseline":
                flags.append(str(local))
    return originals, flags


def check_originals(originals: dict) -> None:
    for role, (path, copy, digest) in originals.items():
        if fingerprint(path) != digest or fingerprint(copy) != digest:
            raise ValueError(f"{role} changed while the trial was running: {path.name}")


def trial(args, work: Path, output: Path, report: dict) -> None:
    originals, flags = copy_inputs(args, work, report)
    old = None
    if args.baseline:
        old = verify_archive(originals["baseline"][1], require_gate=True)
        report["baseline"] = {k: old[k] for k in ("ok", "sha256", "failures", "project", "revision", "attachments") if k in old}
        if args.require_same and not old["ok"]:
            raise ValueError("--require-same needs an intact baseline with a bound assembly audit")
        if old["ok"] and (args.name != old["project"] or args.rev != old["revision"]):
            raise ValueError("Baseline project or revision differs. Use the same revision for a repair")
        if old["ok"]:
            # Preserve the previous policy even when a caller omits an optional flag on a repair.
            policy = old["gate"]["policy"]
            args.strict_warnings |= policy["strictWarnings"]
            args.same_placement_frame |= policy["samePlacementFrame"]
            report["strictWarnings"] = args.strict_warnings
    cmd = [sys.executable, str(SCRIPTS / "run_gate.py"), "--skip-online-stock", "--layers", str(args.layers),
           "--emit-jlc-dir", "jlc_smt", "--write-json", "gate.json", "--json", *flags]
    if args.strict_warnings:
        cmd.append("--strict-warnings")
    if args.same_placement_frame:
        cmd.append("--same-placement-frame")
    if args.require_net:
        cmd.extend(["--require-net", *args.require_net])
    proc = subprocess.run(cmd, cwd=work, capture_output=True,
                          env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    if not proc.stdout.strip():
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ValueError(detail[-1] if detail else "No source gate report")
    gate = read_object(proc.stdout)
    report["before"] = summary(gate)
    gate_json = output / "gate.json"
    if (work / "gate.json").is_file():
        (work / "gate.json").rename(gate_json)
    if proc.returncode or not report["before"]["ok"]:
        raise ValueError("Source audit failed. Resolve the reported issues in the source export")
    if not gate_json.is_file() or read_object(gate_json.read_bytes()) != gate:
        raise ValueError("The saved report differs from the source audit")
    dfm = gate["gates"]["gerber_dfm_audit"]
    package = dfm["jlcSmtPackage"]
    report["conversion"] = package["conversion"]
    report["assembly"] = {
        "parts": dfm["bom"]["totalQty"], "sides": dfm["pnp"]["byLayer"],
        "outline": dfm["gerber"]["gkoBbox"], "drill": dfm["gerber"]["drill"],
        "exportDrc": gate["gates"].get("export_drc"),
        "bomIdsCompared": gate["gates"]["cross_artifact_sync"]["bomIdsCompared"],
        "bomIdsUnconfirmed": gate["gates"]["cross_artifact_sync"]["bomIdsUnconfirmed"],
    }
    if args.fab_bundle:
        bundle, _ = decode_assembly(originals["fab_bundle"][1], work / "decoded")
        gerber = bundle["gerber"]
    else:
        gerber = originals["gerber"][1]
    candidate = work / "release.zip"
    packed = pack_release(args.name, args.rev, candidate, files=[gerber], dirs=[work / "jlc_smt"],
                          gate_json=gate_json, require_gate=True)
    verified = verify_archive(candidate, gate_json=gate_json, expected_sha256=packed["sha256"],
                              recheck=True, strict_warnings=args.strict_warnings)
    if "recheck" in verified:
        save(output / "recheck.json", verified["recheck"])
        report["after"] = summary(verified["recheck"])
    if not verified["ok"]:
        raise ValueError(" | ".join(verified["failures"]))
    binding = verified["gate"]
    report["files"] = binding["files"]
    report["gateSha256"] = binding["reportSha256"]
    report["verifiedFiles"] = verified["verifiedFiles"]
    if old and old["ok"]:
        previous = old["gate"]
        changed = [role for role, entry in binding["files"].items() if previous["files"].get(role) != entry]
        report["baseline"]["changedRoles"] = changed
        comparison = compare_assemblies(originals["baseline"][1], candidate, old, verified)
        report["baseline"]["comparison"] = comparison
        dropped = comparison["checksDropped"]
        if dropped:
            raise ValueError(f"Repair would drop earlier checks: {', '.join(dropped)}. Supply the original evidence")
        required = set(previous["policy"]["requiredNetHashes"])
        if not required.issubset(binding["policy"]["requiredNetHashes"]):
            raise ValueError("Repair would drop required nets. Repeat the original --require-net arguments")
        if args.require_same and not comparison["sameManufacturingData"]:
            raise ValueError("--require-same blocked a change to the manufacturing data")
        if not changed and previous == binding and not old["attachments"]:
            check_originals(originals)
            report.update(ok=True, decision="unchanged", sha256=old["sha256"],
                          archiveBytes=report["inputs"]["baseline"]["bytes"],
                          reason="Original package matches the independently verified assembly and audit")
            return
    check_originals(originals)
    if fingerprint(candidate)["sha256"] != verified["sha256"]:
        raise ValueError("Candidate changed after verification")
    (output / "candidate").mkdir()
    candidate.rename(output / "candidate" / "release.zip")
    report.update(ok=True, decision="keep", candidate="candidate/release.zip", sha256=verified["sha256"],
                  archiveBytes=packed["archiveBytes"],
                  reason="Source checks, conversion and independent offline ZIP recheck passed")

GATE_LABELS = {
    "gerber_dfm_audit": "制造文件与贴片数据", "gerber_layer_audit": "铜层和锡膏层",
    "pcb_layout_audit": "布局与间距", "cross_artifact_sync": "位号与料号一致性",
    "netlist_audit": "网表", "erc_topology_audit": "电路拓扑", "dft_bringup_audit": "编程与测试接口",
    "visual_png_audit": "图像完整性", "lock_diff_guard": "设计锁", "pcb_route_audit": "布线统计",
    "spec_budget_audit": "规格与预算", "pinmux_audit": "引脚分配", "power_seq_audit": "电源时序",
    "export_drc": "导出时 DRC", "export_ratlines": "导出时飞线", "snapshot_drc": "快照 DRC",
    "snapshot_placement": "快照与贴片表比对",
    "snapshot_ratlines": "快照飞线", "jlc_stock_check": "在线库存", "sch_part_check": "原理图器件",
    "warning_policy": "严格警告策略", "input_validation": "输入文件", "assembly_export": "贴片转换",
}


def render_comparison(diff: dict) -> str:
    if not diff:
        return ""
    labels = {"part": "料号", "footprint": "封装", "comment": "标注", "side": "板面",
              "positionMm": "坐标 (mm)", "rotationDeg": "角度"}

    def show(key, value):
        if key == "positionMm":
            return ", ".join(str(n) for n in value)
        if key == "rotationDeg":
            return f"{value}°"
        if key == "side":
            return "顶层" if value == "Top" else "底层"
        return str(value) or "—"

    rows = []
    for item in diff["modified"][:25]:
        for key, pair in item["changes"].items():
            rows.append((item["designator"], labels[key], show(key, pair["before"]), show(key, pair["after"])))
    for group, title in (("added", "新增"), ("removed", "移除")):
        for item in diff[group][:25]:
            part = item["part"]
            rows.append((item["designator"], title, part if group == "removed" else "—",
                         part if group == "added" else "—"))
    count = diff["changedDesignators"]
    gerber = "Gerber 压缩包字节有变化，请用 gerber-diff 核对图形。" if diff["gerberBytesChanged"] else "Gerber 压缩包内容一致。"
    layers = f'{diff["beforeLayers"]} 层 → {diff["afterLayers"]} 层'
    text = f'新增 {len(diff["added"])} · 移除 {len(diff["removed"])} · 修改 {len(diff["modified"])}'
    body = (f'<h2>与原包比对</h2><p>{text}　/　{layers}　/　'
            f'源文件警告 {diff["beforeWarnings"]} → {diff["afterWarnings"]}。{gerber}</p>')
    if diff["checksDropped"] or diff["checksAdded"] or diff["policyChanged"]:
        body += '<p>两次的检查范围或执行条件不同，请对照完整记录核实警告变化。</p>'
    if count:
        body += ('<p><strong>请对照变更记录逐项核实，确认两次导出的装配变体、坐标原点和角度约定一致。</strong></p>'
                 '<table class="delta"><thead><tr><th>位号</th><th>变更</th><th>原包</th><th>本次</th></tr></thead><tbody>')
        for row in rows[:25]:
            body += "<tr>" + "".join(f"<td>{html.escape(v)}</td>" for v in row) + "</tr>"
        body += "</tbody></table>"
        if len(rows) > 25 or count > 25:
            body += '<p>此处显示前 25 项，全部差异见完整记录中的 baseline.comparison。</p>'
    return body


def render(report: dict, output: Path) -> str:
    def esc(value):
        return html.escape(str(value))

    def status(check, name):
        if not check:
            return "—"
        if name in check["skipped"]:
            return f'<span class="skip" title="{esc(check["skipped"][name])}">跳过</span>'
        result = check["checks"].get(name)
        if result is None:
            return "—"
        if not result["ok"]:
            return '<b class="bad">未通过</b>'
        if result["warnings"]:
            return f'<b class="warn">{result["warnings"]} 条警告</b>'
        return '<span class="ok">通过</span>'

    decision = report["decision"]
    label = {"keep": "已保留候选包", "discard": "未生成候选包", "unchanged": "原包与复验结果一致"}[decision]
    links = []
    for name, text in (("candidate/release.zip", "下载候选 ZIP"), ("gate.json", "源文件审核"),
                       ("recheck.json", "收件复验"), ("trial.json", "完整记录")):
        if name == "trial.json" or (output / name).is_file():
            links.append(f'<a href="{name}">{text} ↗</a>')
    phases = []
    for key, title in (("before", "源文件审核"), ("conversion", "转换前后核对"), ("after", "包内文件复验")):
        check = report.get(key, {})
        tag = "通过" if check.get("ok") else "未通过" if check else "未执行"
        count = "尚无结果"
        if key == "conversion" and check:
            count = f'{check["verifiedDesignators"]} 个位号逐一比对'
        elif check:
            count = f'{len(check["executed"])} 项检查 · {len(check["warnings"])} 条警告'
        phases.append(f'<section><small>{title}</small><h2>{tag}</h2><span>{count}</span></section>')

    before, after = report.get("before", {}), report.get("after", {})
    scope = []
    for name in dict.fromkeys(before.get("executed", []) + list(before.get("skipped", {})) + after.get("executed", [])):
        scope.append(f'<tr><td>{esc(GATE_LABELS.get(name, name))}</td><td>{status(before, name)}</td>'
                     f'<td>{status(after, name)}</td></tr>')
    issues = []
    for key, check in (("源文件", before), ("包内文件", after)):
        for group, title in (("failures", "阻断"), ("warnings", "警告")):
            for msg in check.get(group, []):
                name, _, text = msg.partition(" · ")
                issues.append(f'<li><b>{title} · {key} · {esc(GATE_LABELS.get(name, name))}</b> {esc(text)}</li>')
    baseline = report.get("baseline")
    if baseline:
        if baseline["ok"] and baseline["attachments"]:
            issues.append(f'<li>原包另有 {len(baseline["attachments"])} 份附件，仍保留在原位置。请单独核对。</li>')
        elif not baseline["ok"]:
            issues.extend(f"<li>原包复核失败，已保留原件，无法逐位号比对。{esc(msg)}</li>" for msg in baseline["failures"])
    if decision == "discard":
        reason = report["reason"]
        if reason.startswith("--require-same"):
            reason = ("原包缺失有效的审核绑定，无法证明制造数据未改变。请提供完整的同版原包。"
                      if not (baseline or {}).get("ok") else
                      "本次限定为原样重打包，制造数据发生变化。请按上表核实原版导出文件。")
        elif not before.get("ok") and before.get("failures"):
            reason = "源文件审核未通过。先核对下列阻断项，修正导出文件后换一个新目录复跑。"
        issues.insert(0, f'<li class="bad">{esc(reason)}</li>')
    files = "".join(f'<li><span>{esc(item["path"])}</span><small>{item["bytes"]:,} B</small>'
                    f'<code>{item["sha256"]}</code></li>' for item in report.get("files", {}).values())
    assembly = report.get("assembly") or {}
    unconfirmed = assembly.get("bomIdsUnconfirmed", [])
    if unconfirmed:
        examples = ", ".join(unconfirmed[:8])
        issues.append(f"<li>有 {len(unconfirmed)} 个位号缺少可对照的网表或原理图料号，例如 {esc(examples)}。请核实装配版本。</li>")
    spec = f'{report["layers"]} 层'
    if assembly:
        spec += f'　/　{assembly["parts"]} 个器件　/　顶层 {assembly["sides"].get("Top", 0)} · 底层 {assembly["sides"].get("Bottom", 0)}'
    digest = report.get("sha256", "")
    review = []
    checks = before.get("checks", {})
    for key, title in (("drc", "DRC"), ("ratlines", "飞线")):
        known = [checks[name] for name in ("export_" + key, "snapshot_" + key) if name in checks]
        if not known:
            review.append(f"{title} 未提供")
        elif all(item["ok"] for item in known):
            review.append(f"{title} 记录为零")
        else:
            review.append(f"{title} 需复查")

    from string import Template
    template = Template((SCRIPTS.parent / "resources" / "release_review.template.html").read_text(encoding="utf-8"))
    return template.substitute(
        project=esc(report["project"]), revision=esc(report["revision"]), label=label, spec=spec,
        state="ok" if report["ok"] else "bad", links="".join(links), phases="".join(phases),
        review=" · ".join(review), issues="".join(issues), digest=digest, file_list=files,
        comparison=render_comparison((baseline or {}).get("comparison")),
        review_title="本次阻断与待核实事项" if decision == "discard" else "投板前仍需确认",
        receipt="" if digest else "hidden", size=report.get("archiveBytes", 0), scope="".join(scope),
        scope_state="" if scope else "hidden", file_state="" if files and report["ok"] else "hidden",
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Rebuild an SMT handoff from copies, then recheck the real ZIP offline")
    ap.add_argument("--name", required=True)
    ap.add_argument("--rev", required=True)
    ap.add_argument("--layers", type=int, required=True, choices=(2, 4, 6), help="Confirmed copper layer count")
    ap.add_argument("--out-dir", required=True, type=Path, help="New trial directory")
    ap.add_argument("--baseline", type=Path, help="Existing ZIP of the same revision to compare and preserve")
    ap.add_argument("--require-same", action="store_true",
                    help="Allow repackaging only. Require a bound baseline and unchanged manufacturing data")
    ap.add_argument("--fab-bundle", type=Path, help="JSON from export_fab_bundle.js, including the DRC result")
    for role in ("gerber", "bom", "pnp", "net", "spec", "lock", "snapshot"):
        ap.add_argument("--" + role, type=Path)
    ap.add_argument("--plans", type=Path, nargs="+")
    ap.add_argument("--images", type=Path, nargs="+")
    ap.add_argument("--require-net", nargs="+")
    ap.add_argument("--strict-warnings", action="store_true")
    ap.add_argument("--same-placement-frame", action="store_true",
                    help="Require matching snapshot and PnP coordinates and rotations")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    trio = (args.gerber, args.bom, args.pnp)
    if (args.fab_bundle and any(trio)) or (not args.fab_bundle and not all(trio)):
        ap.error("Supply --gerber, --bom and --pnp together, or use --fab-bundle")
    if args.require_net and not args.net:
        ap.error("--require-net requires --net")
    if args.require_same and not args.baseline:
        ap.error("--require-same requires --baseline")
    if args.lock and not args.snapshot:
        ap.error("--lock requires --snapshot for comparison")

    report = {"ok": False, "decision": "discard", "project": args.name, "revision": args.rev, "layers": args.layers,
              "strictWarnings": args.strict_warnings, "requireSame": args.require_same, "inputs": {}}
    out = args.out_dir
    try:
        if out.is_symlink() or out.exists():
            raise ValueError(f"Choose a new --out-dir to preserve existing files: {out}")
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            stage = Path(tmp) / "trial"
            stage.mkdir()
            try:
                trial(args, Path(tmp), stage, report)
            except ARCHIVE_ERRORS as exc:
                report.update(ok=False, decision="discard", reason=str(exc) or type(exc).__name__)
            save(stage / "trial.json", report)
            (stage / "changes.html").write_text(render(report, stage), encoding="utf-8")
            if out.exists() or out.is_symlink():
                raise ValueError(f"Output appeared during the trial: {out}")
            stage.rename(out)
    except ARCHIVE_ERRORS as exc:
        report = {"ok": False, "decision": "discard", "reason": str(exc) or type(exc).__name__}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"{report['decision']}: {report['reason']}")
        for phase in ("before", "after"):
            for message in report.get(phase, {}).get("failures", []):
                print(f"  [FAIL] {message}")
            for message in report.get(phase, {}).get("warnings", []):
                print(f"  [WARN] {message}")
        if "inputs" in report:
            print(f"Offline review: {out / 'changes.html'}")
        if report.get("candidate"):
            print(f"Candidate: {out / report['candidate']}")
        if report.get("sha256"):
            print(f"Archive SHA-256: {report['sha256']}")
    return int(not report["ok"])


if __name__ == "__main__":
    sys.exit(main())
