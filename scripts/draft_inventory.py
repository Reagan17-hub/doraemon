#!/usr/bin/env python3
"""Check draft files offline. Optionally diagnose lost wiring, rebuild locally or replay a repair."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

MANIFEST = "draft_manifest.json"
REVIEW = "connectivity_review.json"
DESIGN = {"design_spec.json", "pcb_placement_plan.json"}
CONSTRAINTS = {"design_lock.json", "parts_geom.json"}
EXPORTS = {"pre_eda.net", "pre_eda_bom.csv", "pre_eda.cir"}
HANDOFF_FILES = (
    "board_mech.dxf", "pcb_plan_preview.svg",
    "HARNESS_SPEC.md", "harness_pinout.svg", "BUS_ADDRESS_MAP.md", "BRINGUP_TEST_PLAN.md", "EMC_ESD_AUDIT.md",
    "firmware/board_pins.h", "firmware/board_pins.py", "firmware/bringup_smoke.py", "firmware/bringup_smoke.ino",
    "firmware/platformio.ini", "firmware/pins_map.json", "firmware/src/main.cpp",
)
# The pipeline owns these names only. User notes, build caches and bench readings are independent.
REPORTS = {
    REVIEW, "CONNECTIVITY_REVIEW.md", "REQUIREMENTS_REVIEW.md", "PROJECT_AUDIT_CERTIFICATE.md",
    "PIPELINE_SUMMARY.md", "hardware_portal.html", "HW_RELEASE_NOTES.md", "design_review_checklist.html",
    "COMPLIANCE_PRECHECK.md", "FAB_SPEC_NOTES.md", "hw_calculators.html", "ibom.html", "enclosure.scad",
    "pcb_3d_preview.html", "PCB_STACKUP_SPEC.md", "pcb_stackup.svg", "pcba_cost_curve.svg", "PCBA_QUOTE_ESTIMATE.md",
    "POGO_JIG_SPEC.md", "pogo_jig.scad", "POWER_SEQ_AUDIT.md", "power_seq_timing.svg", "POWER_TREE_REPORT.md",
    "power_tree.svg", "RELIABILITY_REPORT.md", "SCH_ERC_MATRIX_REPORT.md", "sch_explorer.html",
    "sch_net_classes.json", "SCH_NET_CLASSES.md", "sch_net_index.md", "SCH_PINOUT_AUDIT.md",
    "sch_review_pack.md", "sch_viewer.html",
}
OPTIONAL = CONSTRAINTS | {"rebuild.json", "firmware/src/main.cpp", "bench_workbench.html", "mechanical_fit.html"}
REQUIRED = (DESIGN | EXPORTS | REPORTS | set(HANDOFF_FILES)) - OPTIONAL


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def variants(data):
    """A generated text file may have been written on another operating system."""
    lf = data.replace(b"\r\n", b"\n")
    return {lf, lf.replace(b"\n", b"\r\n")}


def recorded_bytes(data, expected):
    return next((v for v in variants(data) if hashlib.sha256(v).hexdigest() == expected), None)


def regular(path: Path, *, directory=False) -> bool:
    """False for a missing entry. Refuse links, junctions, devices and unexpected directories."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            or not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)):
        raise ValueError(f"Expected an ordinary {'directory' if directory else 'file'}: {path}")
    return True


def is_sheet(key):
    return bool(re.fullmatch(r"sch_plans/[^/\\:]+_plan\.json", key))


def is_source(key):
    return key in DESIGN | CONSTRAINTS or is_sheet(key)


def preview_name(name):
    return "sch_plans/" + Path(name).stem.replace("_plan", "") + "_preview.svg"


def previews(names):
    return {preview_name(name) for name in names if is_sheet(name)}


def snapshot(root: Path) -> dict[str, str]:
    """Enumerate fixed names and actual sheet files, never arbitrary paths supplied by a manifest."""
    if not regular(root, directory=True):
        raise ValueError(f"Missing draft directory: {root}")
    if regular(root / "firmware", directory=True):
        regular(root / "firmware/src", directory=True)
    paths = set(REQUIRED | OPTIONAL)
    if regular(root / "sch_plans", directory=True):
        for entry in (root / "sch_plans").iterdir():
            if entry.name.endswith(("_plan.json", "_preview.svg")):
                paths.add("sch_plans/" + entry.name)
    if len({k.casefold() for k in paths}) != len(paths):
        raise ValueError("Ambiguous draft file names")
    return {name: sha(root / name) for name in sorted(paths) if regular(root / name)}


def validate_inventory(files: dict, *, full: bool) -> None:
    if not isinstance(files, dict) or not files or not all(
            isinstance(v, str) and re.fullmatch("[a-f0-9]{64}", v) for v in files.values()):
        raise ValueError("Invalid draft fingerprints")
    names = set(files)
    sheets = {name for name in names if is_sheet(name)}
    if not sheets or len({item.casefold() for item in sheets}) != len(sheets):
        raise ValueError("Missing or ambiguous schematic sheet inventory")
    if len(previews(sheets)) != len(sheets):
        raise ValueError("Schematic sheets have duplicate preview names")
    needed = (REQUIRED | previews(sheets)) if full else (DESIGN | {"pre_eda.net", "pre_eda_bom.csv"})
    if missing := sorted(needed - names):
        raise ValueError("Incomplete draft inventory: " + ", ".join(missing))
    if extra := sorted(names - REQUIRED - OPTIONAL - sheets - previews(sheets)):
        raise ValueError("Unexpected managed file: " + ", ".join(extra))


def unique(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"Duplicate draft key: {key}")
        data[key] = value
    return data


def read_record(path):
    record = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(record, dict):
        raise ValueError(f"Expected a JSON object in {path.name}")
    return record


def net_rules(*groups):
    """Preserve the strongest requirement for each network across rebuilds."""
    limits = {}
    for group in groups:
        if not isinstance(group, list):
            raise ValueError("Invalid required network list")
        for entry in group:
            if not isinstance(entry, str):
                raise ValueError("Expected NET[:MIN_PINS]")
            name, sep, raw = entry.partition(":")
            if not name.strip() or name.startswith("-") or (sep and (not raw.isdecimal() or int(raw) < 1)):
                raise ValueError(f"Invalid required network {entry!r}. Expected NET[:MIN_PINS]")
            limits[name] = max(limits.get(name, 0), int(raw) if sep else 2)
    return [f"{name}:{count}" for name, count in sorted(limits.items())]


def check_policy(rules):
    keys = {"strictWarnings", "requireCoverage", "requireHandoff"}
    if (not isinstance(rules, dict) or set(rules) != keys | {"requireNet", "boards"}
            or not all(type(rules.get(k)) is bool for k in keys)
            or type(rules["boards"]) is not int or rules["boards"] < 1
            or (rules["requireHandoff"] and not (rules["requireCoverage"] and rules["strictWarnings"]))
            or net_rules(rules["requireNet"]) != rules["requireNet"]):
        raise ValueError("Invalid draft policy. Recover the original draft_manifest.json")
    return rules


def history(root: Path) -> tuple[str, dict, dict]:
    if regular(root / MANIFEST):
        record = read_record(root / MANIFEST)
        if record.get("format") != "eda-concept-to-fab/draft/1":
            raise ValueError("Unknown draft manifest format")
        files = record.get("files")
        validate_inventory(files, full=True)
        rules = check_policy(record.get("policy"))
        pending = _manual_state(record)
        if pending and "rebuild.json" not in files:
            raise ValueError("Missing manual review record")
        rebuild = root / "rebuild.json"
        if "rebuild.json" in files and regular(rebuild) and sha(rebuild) == files["rebuild.json"]:
            if _manual_state(read_record(rebuild)) != pending:
                raise ValueError("Manual review differs from the recorded rebuild")
        # Compare the two records when the review itself is intact. If it is damaged,
        # retain the manifest evidence so the trial can rebuild the review from scratch.
        if regular(root / REVIEW) and sha(root / REVIEW) == files[REVIEW]:
            review = read_record(root / REVIEW)
            if review.get("draftPolicy", rules) != rules:
                raise ValueError("Draft policy differs from the recorded connectivity review")
            evidence = review.get("reviewedFiles")
            if not isinstance(evidence, dict) or any(files.get(k) != v for k, v in evidence.items()):
                raise ValueError("Draft manifest differs from the recorded design fingerprints")
        return "manifest", files, rules
    if regular(root / REVIEW):
        record = read_record(root / REVIEW)
        files = record.get("reviewedFiles")
        if files is not None or "draftPolicy" in record:
            validate_inventory(files, full=False)
            rules = check_policy(record["draftPolicy"]) if "draftPolicy" in record else {}
            return "legacy", files, rules
    return "none", {}, {}


def policy(root):
    return history(root)[2]


def recorded(root: Path) -> tuple[str, dict]:
    return history(root)[:2]


def completed(root: Path) -> bool:
    """Check builds that recorded evidence, including a new build that lost its manifest."""
    if regular(root / MANIFEST):
        return True
    summary = root / "PIPELINE_SUMMARY.md"
    if not regular(summary):
        return False  # The pipeline also audits the in-progress build before writing its summary.
    return (MANIFEST in summary.read_text(encoding="utf-8-sig", errors="replace")
            or (regular(root / REVIEW) and "reviewedFiles" in read_record(root / REVIEW)))


def compare_files(files: dict, current: dict) -> dict:
    return {
        "missing": sorted(files.keys() - current.keys()),
        "changed": sorted(name for name in files.keys() & current.keys() if files[name] != current[name]),
        "added": sorted(current.keys() - files.keys()),
    }


def inspect_draft(root: Path, expected_sha256=None, *, current=None) -> dict:
    current = snapshot(root) if current is None else current
    kind, files, rules = history(root)
    digest = sha(root / MANIFEST) if kind == "manifest" else None
    compared = current if kind == "manifest" else {k: v for k, v in current.items() if k in files or is_source(k)}
    delta = compare_files(files, compared)
    failures = []
    if expected_sha256 is not None and expected_sha256.lower() != digest:
        failures.append("Draft manifest differs from the expected SHA-256")
    if kind == "none":
        failures.append("No file inventory. Rebuild from verified design inputs")
    if kind == "legacy" and rules:
        delta["missing"].append(MANIFEST)
    for key, label in (("missing", "Missing"), ("changed", "Changed"), ("added", "Added")):
        if delta[key]:
            failures.append(f"{label}: {', '.join(delta[key])}")
    return {"ok": not failures, "inventory": kind, "manifestSha256": digest, "recordedCount": len(files),
            "scope": "file integrity only", "policy": rules,
            "pendingManualFiles": pending_manual(root) if kind == "manifest" else None,
            "fullInventory": kind == "manifest", "failures": failures, **delta}


def _manual_count(record):
    count = record.get("pendingManualFiles", 0)
    if type(count) is not int or count < 0:
        raise ValueError("Invalid pending manual file count")
    return count


def _manual_state(record):
    count = _manual_count(record)
    ids = record.get("pendingManualIds", [])
    if (not isinstance(ids, list) or len(ids) > count
            or not all(isinstance(key, str) and re.fullmatch("[a-f0-9]{64}", key) for key in ids)
            or ids != sorted(set(ids))):
        raise ValueError("Invalid pending manual file identifiers")
    state = {"pendingManualFiles": count} if count else {}
    if ids:
        state["pendingManualIds"] = ids
    return state


def manual_state(root):
    """A candidate can travel without its parent trial. Never copy private names to that candidate."""
    if regular(root / MANIFEST):
        return _manual_state(read_record(root / MANIFEST))
    return _manual_state(read_record(root / "rebuild.json")) if regular(root / "rebuild.json") else {}


def pending_manual(root):
    return manual_state(root).get("pendingManualFiles", 0)


def manual_notice(count):
    return f"仍有 {count} 份另存的手工文件待核对。请联系原工程持有人，复核固件和实测记录。"


def review_message(message):
    """Keep original audit codes and device names when localizing a finding."""
    return (message.replace("[ESD-USB] USB power input protection requires review.", "[ESD-USB] 需核实 USB 电源输入保护。")
            .replace("Confirm module, address and strapping", "核实模块型号、地址和配置引脚接法"))


def revision(spec, override=None):
    project = spec.get("project") or {}
    value = override if override is not None else project.get("revision") or project.get("rev")
    if value is None:
        return ""
    if (not isinstance(value, str) or not value.strip() or len(value) > 80
            or not value.isprintable() or any(ch in value for ch in "<>`|")):
        raise ValueError("Use a single-line hardware revision, e.g. Rev B")
    return value.strip()


def seal(root: Path, *, reviewed=None, rules=None, updates=None) -> str:
    """Publish only for a finished pipeline build, or after relocating that build's summary example."""
    files = snapshot(root)
    validate_inventory(files, full=True)
    if reviewed is not None and any(files.get(k) != v for k, v in reviewed.items()):
        raise ValueError("Reviewed files changed before the inventory was written")
    path = root / MANIFEST
    if updates is not None:
        kind, previous, rules = history(root)
        if (kind != "manifest" or not set(updates) <= {"PIPELINE_SUMMARY.md", "rebuild.json", "hardware_portal.html",
                                                        "design_review_checklist.html", "HW_RELEASE_NOTES.md"}
                or {**previous, **updates} != files):
            raise ValueError("Candidate changed during relocation")
    elif regular(path):
        raise ValueError(f"Refusing to replace an existing {MANIFEST}")
    check_policy(rules)
    document = {"format": "eda-concept-to-fab/draft/1", "files": files, "policy": rules}
    if "rebuild.json" in files:
        document.update(_manual_state(read_record(root / "rebuild.json")))
    content = json.dumps(document, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    with tempfile.TemporaryDirectory(dir=root) as work:
        tmp = Path(work) / MANIFEST
        tmp.write_text(content, encoding="utf-8", newline="\n")
        digest = sha(tmp)
        os.replace(tmp, path)
    return digest


def draft_assignment(path: Path, *, portable=False) -> str:
    """Format the example for PowerShell. Keep shared drafts independent of local user names."""
    if not portable:
        return "$draft = '" + str(path.resolve()).replace("'", "''") + "'"
    relative = path.as_posix()
    if path.is_absolute() or ".." in path.parts or "\r" in relative or "\n" in relative:
        raise ValueError("Provide a relative draft name for the portable summary")
    return ("# From the skill directory, adjust this relative path if you moved the draft.\n"
            "$draft = './" + relative.replace("'", "''") + "'")


def relocate_summary(candidate: Path, final: Path, *, portable=False, trial=None, expected=None) -> str:
    """Update only known generated reports, binding the exact new bytes before publication."""
    from project_audit import draft_status
    from project_portal import build_portal

    if not inspect_draft(candidate, expected)["ok"]:
        raise ValueError("Candidate changed before report publication")
    updates = {}

    def replace_report(name, content):
        data = content.encode("utf-8")
        updates[name] = hashlib.sha256(data).hexdigest()
        (candidate / name).write_bytes(data)

    summary = candidate / "PIPELINE_SUMMARY.md"
    text = summary.read_text(encoding="utf-8")
    original = draft_assignment(candidate)
    if original not in text:
        raise ValueError("Cannot identify the draft path in the generated summary")
    target = Path(final.parent.name) / final.name if portable else final
    text = text.replace(original, draft_assignment(target, portable=portable))
    review = draft_status(candidate)
    if review["state"] not in ("passed", "review"):
        raise ValueError("Missing candidate connectivity evidence")
    if trial is not None:
        from review_checklist_gen import draft_checklist, render_html

        rebuild = read_record(candidate / "rebuild.json")
        recovery = trial.get("recovery", {})
        restored = [{k: row[k] for k in ("endpoint", "net", "sheet")} for row in recovery.get("pins", [])]
        rebuild["repair"] = {"files": trial["correctedFiles"], "restored": restored,
                             "pages": recovery.get("restorePages", []), "method": recovery.get("method")}
        if trial.get("fit"):
            rebuild["repair"]["fit"] = trial["fit"]
        count = trial["pendingManualFiles"]
        if count:
            from hw_release_notes import build_release_notes

            rebuild.update(_manual_state(trial), handoffPassed=False)
            rebuild["reviewItems"] = trial["recheck"]["reviewItems"]
            replace_report("HW_RELEASE_NOTES.md", build_release_notes(candidate, manual_count=count)[0])
        replace_report("rebuild.json", json.dumps(rebuild, ensure_ascii=False, indent=2) + "\n")

        def total(items, label):
            return f"{len(items)} {label}" + ("" if len(items) == 1 else "s")

        change = (total(restored, "restored endpoint") if restored else
                  total(rebuild.get("connections", []), "added endpoint"))
        ports = (trial.get("fit") or {}).get("movedPorts", [])
        movements = rebuild.get("moves", []) + ports
        port_note = " (including " + ", ".join(p["designator"] for p in ports) + ")" if ports else ""
        line = (f"- **Verified repair** — {total(trial['correctedFiles'], 'corrected file')}, {change}, "
                f"{total(movements, 'moved part')}{port_note}. [Evidence](rebuild.json)")
        text, matched = re.subn(r"(?m)^- \*\*Rebuilt from editable plans\*\*.*$", lambda _: line, text, count=1)
        if not matched:
            raise ValueError("Could not identify the generated rebuild summary")
        if count and manual_notice(count) not in text:
            text = text.replace("Passed offline checks. Hardware verification still required.", "Review required.")
            text = text.replace(line, line + "\n- " + manual_notice(count), 1)
    replace_report("PIPELINE_SUMMARY.md", text)
    if trial is not None:
        replace_report("design_review_checklist.html", render_html(draft_checklist(candidate, review)))
    replace_report("hardware_portal.html", build_portal(candidate, review=review)[0])
    return seal(candidate, updates=updates)


def trial_files(root):
    """Walk the actual published tree. Never open paths supplied by a trial receipt."""
    def visit(folder):
        for p in sorted(folder.iterdir()):
            if p.is_dir():
                if regular(p, directory=True):
                    yield from visit(p)
            elif regular(p):
                yield p.relative_to(root).as_posix(), sha(p)

    return dict(visit(root))


def save_trial_receipt(root, report):
    """Both draft repair paths publish the same independently checkable file inventory."""
    if report["decision"] == "keep":
        report["supportFiles"] = {
            name: sha(root / name) for name in
            ("changes.html", "placement.html", "candidate/bench_test_log.csv", "fit.json") if regular(root / name)
        }
    (root / "trial.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                                     encoding="utf-8", newline="\n")
    if report["decision"] == "keep":
        checked = inspect_trial(root)
        if not checked["ok"]:
            raise ValueError("发布前复核失败 · " + " / ".join(checked["failures"]))


def inspect_trial(root, expected=None, expected_trial=None):
    if not regular(root, directory=True) or not regular(root / "trial.json"):
        raise ValueError("Missing trial.json")
    receipt = sha(root / "trial.json")
    if expected_trial is not None and expected_trial.lower() != receipt:
        raise ValueError("trial.json differs from the expected SHA-256")
    report = read_record(root / "trial.json")
    if (report.get("kind") not in ("draft", "handoff") or report.get("ok") is not True or report.get("decision") != "keep"
            or report.get("candidate") != "candidate"):
        raise ValueError("Expected a kept trial-draft or trial-handoff with a complete receipt")
    digest = report.get("manifestSha256")
    manual = report.get("manualReview")
    support = report.get("supportFiles")
    required = {"changes.html", "candidate/bench_test_log.csv"}
    if report["kind"] == "draft" and (report.get("placement") or {}).get("decision") == "keep":
        required.add("placement.html")
    external = report.get("externalInputs", {})
    if not isinstance(external, dict):
        raise ValueError("Invalid trial input record")
    if report.get("fit") is not None or "fit.json" in external:
        if (report["kind"] != "draft" or not isinstance(report.get("fit"), dict) or not report["fit"]
                or not isinstance(support, dict) or not isinstance(external.get("fit.json"), str)
                or support.get("fit.json") != external["fit.json"]):
            raise ValueError("Missing or inconsistent mechanical target")
        required.add("fit.json")
    if (not isinstance(digest, str) or not isinstance(manual, dict) or not isinstance(support, dict)
            or set(support) != required):
        raise ValueError("Incomplete trial receipt")
    candidate = root / "candidate"
    if not regular(candidate, directory=True) or not regular(candidate / MANIFEST):
        raise ValueError("Missing candidate or draft_manifest.json")
    _, files = recorded(candidate)
    if report["kind"] == "handoff" and ("pendingManualFiles" not in report
                                        or (manual and not report.get("pendingManualIds"))):
        raise ValueError("Missing handoff manual file review")
    if "pendingManualFiles" in report:
        from draft_support.manual_files import identities

        if manual_state(candidate) != _manual_state(report) or _manual_count(report) < len(manual):
            raise ValueError("Manual file count or identities differ from the candidate")
        if "pendingManualIds" in report and not identities(manual).issubset(report["pendingManualIds"]):
            raise ValueError("Preserved files differ from the manual review bound to the candidate")
    wanted = {"candidate/" + name: value for name, value in files.items()}
    wanted.update({"preserved/" + name: value for name, value in manual.items()})
    wanted.update(support)
    wanted["candidate/" + MANIFEST] = digest
    wanted["trial.json"] = receipt
    delta = compare_files(wanted, trial_files(root))
    failures = []
    if expected is not None and expected.lower() != digest:
        failures.append("Candidate manifest differs from the expected SHA-256")
    for key, label in (("missing", "Missing"), ("changed", "Changed"), ("added", "Added")):
        if delta[key]:
            failures.append(f"{label}: {', '.join(delta[key])}")
    return {"ok": not failures, "inventory": "trial", "trialKind": report["kind"],
            "scope": "trial file integrity only", "fullInventory": True,
            "trialSha256": receipt, "manifestSha256": digest, "recordedCount": len(wanted),
            "candidateFiles": len(files), "preservedFiles": len(manual),
            "pendingManualFiles": max(len(manual), pending_manual(candidate)), "failures": failures, **delta}


def diagnose(root, result, expected, reference, current):
    from draft_support.schematic_recovery import plan, verify_reference

    if expected is not None and result.get("manifestSha256") != expected.lower():
        return  # Never suggest edits from a version the caller rejected.
    prior = recorded(root)[1]
    report, _ = plan(root, prior, current, reference)
    if reference and report["status"] in ("ready", "review"):
        verify_reference(reference, report)
    after = snapshot(root)
    if current != after or inspect_draft(root, expected, current=after) != result:
        raise ValueError("诊断期间草案发生变化，请重新运行")
    result["recovery"] = report
    result["scope"] = "file integrity and schematic recovery diagnosis"
    if report["status"] != "intact":
        result["ok"] = False
        result["failures"].extend(report["blockers"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--draft", type=Path, help="Check the pipeline draft")
    group.add_argument("--trial", type=Path, help="Verify a kept trial-draft or trial-handoff including preserved files and HTML")
    parser.add_argument("--diagnose", action="store_true", help="Compare editable sheets and pins with recorded evidence, without writing")
    parser.add_argument("--reference", type=Path, help="Same-revision backup for --diagnose or --original, checked against the source digests")
    parser.add_argument("--recheck", action="store_true", help="Independently rebuild the received draft in a temporary workspace")
    parser.add_argument("--original", type=Path, help="With --trial, replay against this pre-repair draft (implies --recheck)")
    parser.add_argument("--require-handoff", action="store_true", help="Require a clean offline handoff (implies --recheck)")
    parser.add_argument("--expected-trial-sha256", help="Independent SHA-256 of trial.json for --trial")
    parser.add_argument("--expected-sha256", help="Expected SHA-256 of draft_manifest.json from an independent record")
    parser.add_argument("--require-manifest", action="store_true", help="Do not accept partial, older review records")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        args.recheck = bool(args.recheck or args.original or args.require_handoff)
        if args.original and not args.trial:
            raise ValueError("--original requires --trial")
        if (args.diagnose and not args.draft) or (args.reference and not (args.diagnose or args.original)):
            raise ValueError("Use --draft DIR --diagnose or --trial DIR --original DRAFT with --reference BACKUP")
        if args.trial:
            result = inspect_trial(args.trial, args.expected_sha256, args.expected_trial_sha256)
        elif args.expected_trial_sha256 is not None:
            raise ValueError("--expected-trial-sha256 requires --trial")
        else:
            current = snapshot(args.draft)
            result = inspect_draft(args.draft, args.expected_sha256, current=current)
            if args.diagnose:
                diagnose(args.draft, result, args.expected_sha256, args.reference, current)
            if result["fullInventory"]:
                from draft_support import manual_files

                local = manual_files.pending(args.draft, (current, manual_files.user_files(args.draft)),
                                             recorded(args.draft)[1])
                if local:
                    state = manual_state(args.draft)
                    manual_files.include(state, local)
                    result.update(localManualFiles=sorted(local), pendingManualFiles=state["pendingManualFiles"])
        if args.require_manifest and not result["fullInventory"]:
            result["ok"] = False
            result["failures"].append("A full pipeline manifest is required")
        if args.recheck:
            from draft_support.draft_recheck import recheck
            recheck(args, result)
    except (ValueError, OSError, TypeError, AttributeError, RecursionError) as exc:
        result = {"ok": False, "failures": [str(exc)]}
        if args.recheck:
            result.update(integrityPassed=False, recheck={"ok": False, "stage": "核对清单",
                                                         "handoffPassed": False, "originalCompared": False})
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        label = "PASS" if result["ok"] else "FAIL"
        print(f"[{label}] {result.get('inventory', 'invalid')} · {result.get('recordedCount', 0)} recorded files")
        if result.get("manifestSha256"):
            print(f"{MANIFEST} SHA-256 · {result['manifestSha256']}")
        if result.get("trialSha256"):
            print(f"trial.json SHA-256 · {result['trialSha256']}")
        for msg in result["failures"]:
            print(f"  [FAIL] {msg}")
        if result.get("pendingManualFiles"):
            print(f"手工文件待核对 · {result['pendingManualFiles']} 份")
            for name in result.get("localManualFiles", []):
                print(f"  [LOCAL] {name}")
        if recovery := result.get("recovery"):
            print(f"图页诊断 · {recovery['status']} · {recovery['method']}")
            for pin in recovery["pins"]:
                print(f"  {pin['sheet']} · {pin['endpoint']} · 当前 {pin['actual'] or '未接'} · 原记录 {pin['net'] or '无'}")
            for message in recovery["notes"]:
                print(f"  [REVIEW] {message}")
            if recovery["status"] in {"ready", "review"}:
                for key, option in (("restorePins", "--restore-pins"), ("restorePages", "--restore-pages")):
                    if recovery[key]:
                        print(f"  核对试修范围 · {option} " + " ".join(recovery[key]))
        if result.get("inventory") == "legacy":
            print("  [REVIEW] Only previously recorded design files were compared.")
        if proof := result.get("recheck"):
            print(f"独立复验 · {proof['stage']} · 比对 {proof.get('comparedFiles', 0)} 份设计文件")
            if proof["originalCompared"]:
                print("已按故障原稿重放试修并核对候选。")
            for item in proof.get("reviewItems", []) + proof.get("connectivityWarnings", []) + proof.get("manualReview", []):
                print(f"  [REVIEW] {item}")
            print("离线交接 · " + ("通过" if proof["ok"] and proof["handoffPassed"] else "未通过或仍需核实"))
        elif not args.recheck:
            print("Use --recheck for an independent offline rebuild before handoff.")
    return int(not result["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
