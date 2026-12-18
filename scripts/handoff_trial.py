"""Rebuild inconsistent generated files from unchanged editable sources in a fresh copy."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import html
import json
from itertools import islice
import subprocess
import sys
import tempfile
from pathlib import Path

from draft_coverage import audit
from draft_inventory import history, manual_state, relocate_summary, save_trial_receipt
from draft_support import manual_files
from project_audit import HANDOFF_FILES, draft_files, draft_status


def outcome(review):
    return {key: review[key] for key in (
        "ok", "artifactIssues", "missingFunctions", "unverifiedFunctions", "pinIssues",
        "mismatchedDeliverables", "matchedDeliverables", "reviewItems",
    )}


def check_inputs(source, generated, original, candidate):
    """Require identical design records. Only exported text may change line endings."""
    design = set(original) - set(HANDOFF_FILES)
    if design != set(candidate) - set(HANDOFF_FILES):
        raise ValueError("The rebuilt design has a different input file set")
    for name in sorted(design):
        if original[name] == candidate[name]:
            continue
        if name in ("pre_eda.net", "pre_eda_bom.csv"):
            if (source / name).read_text(encoding="utf-8-sig") == (generated / name).read_text(encoding="utf-8-sig"):
                continue
        raise ValueError(f"Unexpected design change in {name}")


def change_page(source, candidate, before, after, recheck):
    """Bound previews and escape all source content, including SVG fragments."""
    cards = []
    for name in before["mismatchedDeliverables"]:
        old_hash = before["reviewedFiles"].get(name, "")
        new_hash = after["reviewedFiles"].get(name, "")
        detail = ""
        if name.endswith(".svg"):
            detail = '<p>图纸已重新生成。请在候选工程的 Visual Blueprints 页核对。</p>'
        elif old_hash and new_hash:
            def lines(root):
                return (root / name).read_text(encoding="utf-8-sig", errors="replace").splitlines()
            changes = difflib.unified_diff(lines(source), lines(candidate), n=2, lineterm="")
            rows = []
            for line in islice(changes, 2, 163):
                if len(rows) == 160:
                    rows.append("… 仅预览前 160 行，请查看完整文件。")
                    break
                style = {"+": "add", "-": "del", "@": "range"}.get(line[:1], "")
                raw = line if len(line) <= 320 else line[:320] + "…"
                rows.append(f'<span class="{style}">{html.escape(raw)}</span>')
            detail = "<pre>" + "\n".join(rows) + "</pre>"
        else:
            detail = "<p>已补齐缺失文件。</p>" if new_hash else "<p>新草案未采用这个文件。</p>"
        fingerprint = f"{old_hash[:12] or '缺失'} → {new_hash[:12] or '未生成'}"
        opened = " open" if not cards else ""
        cards.append(f'<details{opened}><summary>{html.escape(name)} <small>{fingerprint}</small></summary>{detail}</details>')
    notes = recheck["reviewItems"] + recheck.get("connectivityWarnings", [])
    if recheck.get("localManualFiles"):
        notes.append("本次另存于 preserved/ · " + "、".join(recheck["localManualFiles"]))
    pending = "".join(f"<li>{html.escape(str(note))}</li>" for note in notes)
    status = "离线交接检查通过" if recheck["handoffPassed"] else "交接前仍需确认"
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>交付文件试修 · 复验记录</title>
<style>
*{{box-sizing:border-box}}body{{margin:auto;padding:clamp(16px,4vw,50px);max-width:1060px;background:#f5f7f9;color:#172d40;font:16px/1.65 system-ui,sans-serif}}
h1{{font-size:clamp(23px,4vw,34px);margin:10px 0}}h2{{font-size:19px;margin-bottom:4px}}
strong,a{{color:#006957}}a{{margin-right:1.4em;font-weight:600}}p{{margin:6px 0 16px}}
section,details{{background:white;border:1px solid #d3dfe7;border-radius:12px;padding:15px 20px;margin:12px 0}}
section{{border-left:5px solid #097e73}}section h2{{margin-top:0}}ul:empty{{display:none}}
summary{{font-weight:600;cursor:pointer;overflow-wrap:anywhere}}small{{font:13px monospace;display:inline-block;color:#586776}}
pre{{overflow:auto;font:13px/1.55 ui-monospace,monospace;margin-bottom:0;max-height:420px}}
.add{{background:#dbf6e9;color:#005537}}.del{{background:#ffe2df;color:#8e3030}}.range{{color:#365fab}}
</style><main><strong>已保留副本 · 原稿未改动</strong>
<h1>修复 {len(cards)} 份交付文件，复验通过</h1>
<p>规格、原理图页、网表、物料与布局一致。重新打开候选草案，已比对 {len(after['matchedDeliverables'])} 份生成文件。</p>
<a href="candidate/hardware_portal.html">打开候选工程</a><a href="trial.json">查看完整记录</a>
<section><h2>{status}</h2><ul>{pending}</ul>
请保留原目录的自定义代码和实测记录，按需合并。此检查不包含编译、烧录、实物测试或投板签核。</section>
<h2>文件差异</h2><p>展开查看删减与新增内容。文件名后显示新旧文件 SHA-256 的前 12 位。</p>
{''.join(cards)}</main></html>"""


def trial(args, report, work, stage):
    source = args.draft.resolve()
    source_inputs = manual_files.inputs(source)
    report["sourceInventorySha256"] = hashlib.sha256(json.dumps(source_inputs, sort_keys=True,
                                                               separators=(",", ":")).encode()).hexdigest()
    _, prior, rules = history(source)
    args.require_handoff |= rules.get("requireHandoff", False)
    args.strict_warnings |= args.require_handoff or rules.get("strictWarnings", False)
    report.update(strictWarnings=args.strict_warnings, requireHandoff=args.require_handoff,
                  requireNet=rules.get("requireNet", []))
    baseline = audit(source)
    original = report["sourceFiles"] = baseline["reviewedFiles"]
    report["before"] = outcome(baseline)
    if not baseline["mismatchedDeliverables"] and not baseline["ok"]:
        raise ValueError("No generated-file repair can resolve these design issues. "
                         "Try trial-draft --no-move to recover and recheck a complete draft.")
    if not baseline["mismatchedDeliverables"] and not (args.strict_warnings or report["requireNet"]):
        local = manual_files.pending(source, source_inputs, prior)
        state = manual_state(source)
        manual_files.include(state, local)
        report.update(manualReview=local, pendingManualFiles=state.get("pendingManualFiles", 0))
        report.update(ok=True, decision="unchanged", reason="Generated files already match the design")
        return

    candidate = work / "candidate"
    proc = subprocess.run([
        sys.executable, "-X", "utf8", str(Path(__file__).with_name("concept_pipeline.py")),
        "--from-draft", str(source), "--out-dir", str(candidate), "--require-coverage", "--json",
        *(["--strict-warnings"] if args.strict_warnings else []),
        *(["--require-handoff"] if args.require_handoff else []),
    ], capture_output=True, encoding="utf-8", errors="replace")
    result = json.loads(proc.stdout)
    report["recheck"] = {k: result[k] for k in (
        "connectivityPassed", "coveragePassed", "handoffPassed", "reviewItems", "connectivityWarnings",
        "blockingChecks", "artifactIssues", "failedStage", "error", "pendingManualFiles", "localManualFiles",
    ) if k in result}
    report["pendingManualFiles"] = result.get("pendingManualFiles", 0)
    report["handoffPassed"] = bool(result.get("handoffPassed"))
    if proc.returncode or not (result.get("ok") and result.get("rebuilt") and
                               result.get("connectivityPassed") and result.get("coveragePassed")):
        raise ValueError(result.get("error") or "Independent pipeline recheck failed")
    after = audit(candidate)
    report["after"] = outcome(after)
    status = draft_status(candidate)
    if not after["ok"] or status.get("coverage") != after or status["state"] not in ("passed", "review"):
        raise ValueError("Reopened files do not match the verified candidate")
    if after["mismatchedDeliverables"] or set(after["reviewItems"]) - set(baseline["reviewItems"]):
        raise ValueError("The rebuild left inconsistent files or introduced new findings")
    check_inputs(source, candidate, original, after["reviewedFiles"])
    local = manual_files.pending(source, source_inputs, prior, candidate)
    if sorted(local) != result["localManualFiles"] or manual_files.inputs(source) != source_inputs:
        raise ValueError("Draft changed while the copy was being checked")
    report["manualReview"] = local
    if not baseline["mismatchedDeliverables"]:
        report.update(ok=True, decision="unchanged", reason="Generated files already match the design")
        return

    # Only the usage example refers to the staging path. Repoint it before publication.
    final = args.out_dir.resolve() / "candidate"
    report["manifestSha256"] = relocate_summary(candidate, final)
    report.update(manual_state(candidate))
    preview = change_page(source, candidate, baseline, after, report["recheck"])
    for name, digest in local.items():
        manual_files.copy_checked(source / name, stage / "preserved" / name, digest)
    if after["reviewedFiles"] != draft_files(candidate) or manual_files.inputs(source) != source_inputs:
        raise ValueError("Inputs or candidate changed after verification")
    (stage / "changes.html").write_text(preview, encoding="utf-8")
    candidate.rename(stage / "candidate")
    report.update(ok=True, decision="keep", candidate="candidate",
                  reason="Rebuilt files match the unchanged design and passed rechecks",
                  correctedFiles=baseline["mismatchedDeliverables"], candidateFiles=after["reviewedFiles"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--json", action="store_true", help="Print full evidence, also saved to trial.json")
    parser.add_argument("--out-dir", type=Path, required=True, help="Fresh directory outside the source")
    parser.add_argument("--strict-warnings", action="store_true", help="Reject connectivity warnings")
    parser.add_argument("--require-handoff", action="store_true", help="Also reject unresolved offline reviews")
    args = parser.parse_args()
    target = args.out_dir.resolve()
    report = {"ok": False, "decision": "discard", "kind": "handoff",
              "strictWarnings": args.strict_warnings or args.require_handoff, "requireHandoff": args.require_handoff,
              "scope": "Generated draft. Review preserved firmware and bench records separately."}
    try:
        if target.is_relative_to(args.draft.resolve()) or target.exists() or args.out_dir.is_symlink():
            raise ValueError("Choose a new trial directory outside the source")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            work = Path(tmp)
            stage = work / "result"
            stage.mkdir()
            try:
                trial(args, report, work, stage)
                save_trial_receipt(stage, report)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError) as error:
                stage = work / "diagnostics"
                stage.mkdir()
                for key in ("manifestSha256", "supportFiles", "candidate", "candidateFiles"):
                    report.pop(key, None)
                report.update(ok=False, decision="discard", reason=str(error), handoffPassed=False)
                save_trial_receipt(stage, report)
            stage.rename(target)
    except (OSError, ValueError) as error:
        print(json.dumps({"ok": False, "decision": "discard", "error": str(error)}, ensure_ascii=False))
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"[{report['decision']}] {report['reason']} -> {target / 'trial.json'}")
        for name in report.get("correctedFiles", []):
            print(f"  [REBUILT] {name}")
        if report.get("pendingManualFiles"):
            print(f"  [REVIEW] 手工文件待核对 · {report['pendingManualFiles']} 份")
        review = report.get("recheck", report.get("before", {}))
        for item in review.get("reviewItems", []) + review.get("connectivityWarnings", []):
            print(f"  [REVIEW] {item}")
    return int(not report["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
