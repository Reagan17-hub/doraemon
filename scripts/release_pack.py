#!/usr/bin/env python3
"""Pack, inspect and independently recheck manufacturing archives offline.

The manifest detects changes relative to its own inventory. Use an independently
received archive digest or the original gate report to compare with a baseline.
"""
from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
import zlib
from pathlib import Path

MANIFEST = "RELEASE_MANIFEST.json"
ASSEMBLY_CHECKS = {"gerber_dfm_audit", "gerber_layer_audit", "pcb_layout_audit", "cross_artifact_sync"}
ASSEMBLY_ROLES = {"gerber", "bom", "pnp"}
ARCHIVE_ERRORS = (OSError, ValueError, EOFError, RuntimeError, csv.Error, zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error)


def _check(condition, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        _check(key not in obj, f"Duplicate JSON field: {key}")
        obj[key] = value
    return obj


def read_object(raw: bytes) -> dict:
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_object)
    _check(isinstance(data, dict), "Expected a JSON object")
    return data


def stream_digest(src, dest=None) -> dict:
    h = hashlib.sha256()
    length = 0
    for chunk in iter(lambda: src.read(1024 * 1024), b""):
        if dest is not None:
            dest.write(chunk)
        h.update(chunk)
        length += len(chunk)
    return {"bytes": length, "sha256": h.hexdigest()}


def fingerprint(path: Path) -> dict:
    with path.open("rb") as src:
        return stream_digest(src)


def _is_sha(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _valid_entry(entry) -> bool:
    return (isinstance(entry, dict) and type(entry.get("bytes")) is int and entry["bytes"] >= 0
            and _is_sha(entry.get("sha256")))


def _portable_key(name: str) -> str:
    _check(isinstance(name, str) and name and not re.search(r'[\\:*?"<>|\x00-\x1f]', name),
           f"Invalid release path: {name!r}")
    for component in name.split("/"):
        _check(component and not component.endswith((" ", ".")) and not re.fullmatch(
            r"(?:CON|NUL|AUX|PRN|LPT[1-9]|COM[1-9])(?:\..*)?", component, re.I
        ), f"Non-portable release path: {name!r}")
    return unicodedata.normalize("NFC", name).casefold()


def check_names(names) -> None:
    seen = set()
    folders = set()
    for name in names:
        key = _portable_key(name)
        _check(key not in seen, f"Duplicate or case-colliding archive path: {name}")
        seen.add(key)
        components = key.split("/")
        folders.update("/".join(components[:i]) for i in range(1, len(components)))
    _check(not folders.intersection(seen), "File and directory paths conflict in archive")


def _list_of_names(value) -> bool:
    return isinstance(value, list) and all(isinstance(k, str) and k for k in value) and len(set(value)) == len(value)


def _check_binding(gate: dict, files: dict) -> None:
    _check(isinstance(gate, dict) and gate.get("ok") is True and gate.get("mode") in ("fab", "eco")
           and _is_sha(gate.get("reportSha256")), "Missing or invalid gate binding")
    done, skipped = gate.get("gatesExecuted"), gate.get("gatesSkipped")
    _check(_list_of_names(done) and _list_of_names(skipped) and not set(done).intersection(skipped)
           and ASSEMBLY_CHECKS <= set(done), "Assembly checks are incomplete or inconsistent")
    _check(type(gate.get("layers")) is int and gate["layers"] in (2, 4, 6)
           and type(gate.get("warningCount")) is int and gate["warningCount"] >= 0
           and gate.get("variant") in ("source", "jlc"), "Invalid assembly audit metadata")
    policy = gate.get("policy")
    _check(isinstance(policy, dict) and type(policy.get("strictWarnings")) is bool
           and type(policy.get("samePlacementFrame")) is bool
           and isinstance(policy.get("requiredNetHashes"), list)
           and all(_is_sha(v) for v in policy["requiredNetHashes"]), "Invalid gate policy")
    _check(not policy["strictWarnings"] or not gate["warningCount"], "Warnings conflict with strict gate policy")
    _check(not policy["samePlacementFrame"] or "snapshot_placement" in done, "Missing placement comparison")
    _check(not policy["requiredNetHashes"] or "netlist_audit" in done, "Missing required network checks")
    bound = gate.get("files")
    _check(isinstance(bound, dict) and ASSEMBLY_ROLES <= set(bound) <= ASSEMBLY_ROLES | {"checklist"},
           "Gate binding needs Gerber, BOM and placement files")
    paths = set()
    for role, item in bound.items():
        path = item.get("path") if isinstance(item, dict) else None
        _check(isinstance(path, str) and path in files and files[path] == item and item["bytes"] > 0
               and path not in paths, f"Gate mismatch for {role}: {path}")
        if gate["variant"] == "jlc" and role != "gerber":
            expected = {"bom": "JLC_BOM.csv", "pnp": "JLC_CPL.csv", "checklist": "SMT_POLARITY_CHECKLIST.md"}
            _check(Path(path).name.casefold() == expected[role].casefold(), f"Expected {expected[role]} for {path}")
        if role == "gerber":
            _check(Path(path).suffix.lower() == ".zip", f"Expected a Gerber ZIP: {path}")
        paths.add(path)
    # Additional reports are attachments. Never silently ship a second set of manufacturing data.
    for path in files.keys() - paths:
        _check(Path(path).suffix.casefold() in (".md", ".png", ".pdf", ".html", ".svg", ".txt", ".json", ".net", ".dxf")
               and Path(path).name.casefold() != "smt_polarity_checklist.md",
               f"Unreviewed or extra factory file: {path}. Include only one complete audited set")


def _bind_report(gate_json: Path, files: dict) -> dict:
    raw = gate_json.read_bytes()
    report = read_object(raw)
    _check(report.get("ok") is True, "Gate did not pass. Resolve failures and rerun gate --write-json")
    done, skipped, gates = report.get("gatesExecuted"), report.get("gatesSkipped"), report.get("gates")
    _check(isinstance(gates, dict) and isinstance(skipped, dict) and _list_of_names(done)
           and set(done) == gates.keys() and ASSEMBLY_CHECKS <= gates.keys(),
           "A focused or incomplete report cannot bind a release. Rerun gate --gerber ... --bom ... --pnp ... --write-json ...")
    for name, result in gates.items():
        _check(isinstance(result, dict) and result.get("ok") is True
               and not result.get("failures") and not result.get("violations")
               and isinstance(result.get("warnings", []), list), f"Failed or inconsistent gate: {name}")
    evidence = report.get("assemblyEvidence")
    _check(isinstance(evidence, dict) and type(evidence.get("version")) is int and evidence["version"] == 1,
           "No assembly fingerprints. Re-audit the files with gate --write-json")
    layers = evidence.get("layers")
    _check(layers == gates["gerber_dfm_audit"].get("expectedLayers") == gates["gerber_layer_audit"].get("layers"),
           "Gate reports inconsistent layer counts")
    source = evidence.get("source")
    _check(isinstance(source, dict) and set(source) == ASSEMBLY_ROLES, "Incomplete source fingerprints")
    variants = {"source": source}
    jlc = evidence.get("jlc")
    if jlc is not None:
        _check(isinstance(jlc, dict) and set(jlc) == {"bom", "pnp", "checklist"}, "Incomplete JLC fingerprints")
        package = gates["gerber_dfm_audit"].get("jlcSmtPackage")
        _check(isinstance(package, dict) and isinstance(package.get("conversion"), dict)
               and package["conversion"].get("ok") is True, "Missing JLC conversion checks")
        variants["jlc"] = {"gerber": source["gerber"], **jlc}
    missing = []
    for variant, expected in variants.items():
        matched = {}
        for role, digest in expected.items():
            _check(_valid_entry(digest), f"Missing fingerprint for {variant} {role}")
            hits = [item for item in files.values() if (item["sha256"], item["bytes"]) == (digest["sha256"], digest["bytes"])]
            if len(hits) == 1:
                matched[role] = hits[0]
            elif role != "checklist":
                missing.append(f"{variant} {role}")
        if ASSEMBLY_ROLES <= matched.keys():
            # The same pair can already be in JLC format. Bind the checklist if provided.
            if variant == "source" and jlc and any(Path(p).name.casefold() == "smt_polarity_checklist.md" for p in files):
                continue
            binding = {
                "ok": True, "mode": report.get("mode"), "layers": layers, "variant": variant,
                "policy": evidence.get("policy"),
                "gatesExecuted": done, "gatesSkipped": list(skipped),
                "warningCount": sum(len(g.get("warnings", [])) for g in gates.values()),
                "reportSha256": hashlib.sha256(raw).hexdigest(), "files": matched,
            }
            _check_binding(binding, files)
            return binding
    raise ValueError("Missing, changed or ambiguous audited files: " + ", ".join(missing)
                     + ". Supply the matching Gerber and one complete BOM/CPL pair or rerun gate")


def inspect_manifest(manifest: dict, names, *, require_gate=False, gate_json=None) -> dict:
    """Shared by the ZIP verifier and the extracted-directory checker."""
    _check(manifest.get("schema_version") in ("1.0", "1.1"), "Unknown or missing release manifest version")
    for key in ("project", "revision"):
        _check(isinstance(manifest.get(key), str) and manifest[key].strip(), f"Missing manifest {key}")
    items = manifest.get("files")
    _check(isinstance(items, list) and items, "Manifest must contain a nonempty files list")
    _check(type(manifest.get("fileCount")) is int and manifest["fileCount"] == len(items),
           "Manifest fileCount does not match the inventory")
    for item in items:
        _check(_valid_entry(item) and isinstance(item.get("path"), str), "Invalid manifest file path, bytes or SHA-256")
    check_names([MANIFEST, *(item["path"] for item in items)])
    files = {item["path"]: item for item in items}
    missing, extra = files.keys() - set(names), set(names) - files.keys() - {MANIFEST}
    _check(not missing, f"Missing manifested files: {sorted(missing)}")
    _check(not extra, f"Unmanifested extra files: {sorted(extra)}")
    gate = manifest.get("gate")
    if gate is not None:
        _check(isinstance(gate, dict) and gate.get("ok") is True, "Stored gate is invalid or failed")
    if manifest["schema_version"] == "1.1" and gate is not None:
        _check_binding(gate, files)
        if gate_json is not None:
            _check(gate == _bind_report(gate_json, files), "Archive does not match the supplied gate report")
    else:
        _check(not require_gate and gate_json is None, "Checksum-only archive. A bound gate report is required")
    return files


def _copy_bound(zf: zipfile.ZipFile, gate: dict, role: str, path: Path) -> None:
    entry = gate["files"][role]
    with zf.open(entry["path"]) as src, path.open("xb") as out:
        copied = stream_digest(src, out)
    _check({"path": entry["path"], **copied} == entry, f"{role} changed while reading the archive")


def _recheck(zf: zipfile.ZipFile, gate: dict, strict_warnings: bool) -> dict:
    """Pass only three verified members to a fresh offline gate. Never extract member names."""
    with tempfile.TemporaryDirectory(prefix="fab-recheck-") as tmp:
        cmd = [sys.executable, str(Path(__file__).with_name("run_gate.py").resolve()),
               "--skip-online-stock", "--layers", str(gate["layers"]), "--json"]
        if strict_warnings:
            cmd.append("--strict-warnings")
        for role, local_name in (("gerber", "Gerber.zip"), ("bom", "BOM.csv"), ("pnp", "CPL.csv")):
            _copy_bound(zf, gate, role, Path(tmp) / local_name)
            cmd.extend(["--" + role, local_name])
        proc = subprocess.run(cmd, cwd=tmp, capture_output=True, env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        report = read_object(proc.stdout)
        _check(report.get("ok") is not True or proc.returncode == 0, "Recheck did not exit cleanly")
        return report


def verify_archive(archive: Path, *, require_gate=False, gate_json=None, expected_sha256=None,
                   recheck=False, strict_warnings=False) -> dict:
    result = {"ok": False, "verifiedFiles": 0, "integrityVerified": False, "gateBound": False,
              "gateReportMatched": False, "externalDigestMatched": False, "failures": []}
    try:
        with archive.open("rb") as handle:
            result["sha256"] = stream_digest(handle)["sha256"]
            if expected_sha256 is not None:
                _check(result["sha256"] == expected_sha256.lower(), "Archive SHA-256 differs from the expected digest")
                result["externalDigestMatched"] = True
            handle.seek(0)
            with zipfile.ZipFile(handle) as zf:
                names = zf.namelist()
                check_names(names)
                for info in zf.infolist():
                    _check(not info.is_dir() and not stat.S_ISLNK(info.external_attr >> 16)
                           and info.orig_filename == info.filename, f"Invalid ZIP member: {info.filename}")
                _check(MANIFEST in names, f"Missing {MANIFEST} in archive")
                manifest = read_object(zf.read(MANIFEST))
                files = inspect_manifest(manifest, names, require_gate=require_gate or recheck, gate_json=gate_json)
                for name, entry in files.items():
                    with zf.open(name) as member:
                        digest = stream_digest(member)
                    _check(digest["bytes"] == entry["bytes"], f"Size mismatch for {name}")
                    _check(digest["sha256"] == entry["sha256"], f"SHA-256 mismatch for {name}")
                    result["verifiedFiles"] += 1
                gate = manifest.get("gate") if manifest["schema_version"] == "1.1" else None
                result.update(project=manifest["project"], revision=manifest["revision"], integrityVerified=True,
                              gateBound=bool(gate), gateReportMatched=gate_json is not None, gate=gate)
                if gate:
                    bound_paths = {item["path"] for item in gate["files"].values()}
                    result["attachments"] = sorted(files.keys() - bound_paths)
                if recheck:
                    report = _recheck(zf, gate, strict_warnings or gate["policy"]["strictWarnings"])
                    result["recheck"] = report
                    _check(report.get("ok") is True and ASSEMBLY_CHECKS <= report["gates"].keys(),
                           "Offline recheck failed. Inspect recheck.gates for details")
        result["ok"] = True
    except ARCHIVE_ERRORS as exc:
        result["failures"].append(str(exc) or type(exc).__name__)
    return result


def compare_assemblies(before: Path, after: Path, old: dict, new: dict) -> dict:
    """Compare actual members of two verified releases. Only read the two bound CSVs per ZIP."""
    from gerber_dfm_audit import changed_fields, read_assembly_records

    def parts(archive, verified):
        _check(verified["ok"] and verified["gateBound"], "Comparison needs two verified, bound releases")
        with tempfile.TemporaryDirectory(prefix="fab-compare-") as tmp, zipfile.ZipFile(archive) as zf:
            bom, pnp = Path(tmp) / "bom.csv", Path(tmp) / "pnp.csv"
            _copy_bound(zf, verified["gate"], "bom", bom)
            _copy_bound(zf, verified["gate"], "pnp", pnp)
            return read_assembly_records(bom, pnp)

    a, b = parts(before, old), parts(after, new)
    added = [{"designator": ref, **b[ref]} for ref in sorted(b.keys() - a.keys())]
    removed = [{"designator": ref, **a[ref]} for ref in sorted(a.keys() - b.keys())]
    modified = []
    for ref in sorted(a.keys() & b.keys()):
        fields = changed_fields(a[ref], b[ref])
        if fields:
            modified.append({"designator": ref, "changes": fields})
    previous, current = old["gate"], new["gate"]
    changed = len(added) + len(removed) + len(modified)
    gerber_changed = previous["files"]["gerber"]["sha256"] != current["files"]["gerber"]["sha256"]
    return {
        "beforeCount": len(a), "afterCount": len(b), "changedDesignators": changed,
        "added": added, "removed": removed, "modified": modified,
        "gerberBytesChanged": gerber_changed,
        "beforeLayers": previous["layers"], "afterLayers": current["layers"],
        "beforeWarnings": previous["warningCount"], "afterWarnings": current["warningCount"],
        "sameManufacturingData": not changed and not gerber_changed and previous["layers"] == current["layers"],
        "checksDropped": sorted(set(previous["gatesExecuted"]) - set(current["gatesExecuted"])),
        "checksAdded": sorted(set(current["gatesExecuted"]) - set(previous["gatesExecuted"])),
        "policyChanged": previous["policy"] != current["policy"],
    }


def compare_releases(before: Path, after: Path, require_same: bool = False) -> dict:
    old = verify_archive(before, require_gate=True)
    _check(old["ok"], "Before ZIP: " + " | ".join(old["failures"]))
    new = verify_archive(after, require_gate=True)
    _check(new["ok"], "After ZIP: " + " | ".join(new["failures"]))
    diff = compare_assemblies(before, after, old, new)
    failures = ["Manufacturing data changed"] if require_same and not diff["sameManufacturingData"] else []
    keys = ("project", "revision", "sha256", "attachments")
    return {"ok": not failures, "failures": failures, "comparison": diff,
            "before": {k: old[k] for k in keys}, "after": {k: new[k] for k in keys}}


def _bucket_for(path: Path) -> str:
    name = path.name.lower()
    ext = path.suffix.lower()
    if name.startswith("jlc_") or "polarity" in name:
        return "jlc_smt"
    if ext in (".zip", ".csv", ".xlsx", ".net"):
        return "fab"
    if ext == ".json":
        return "design"
    if ext in (".md", ".html", ".png", ".pdf"):
        return "docs"
    return "misc"


def collect_files(root: Path) -> list[Path]:
    """Traverse explicitly so unreadable directories and links cannot silently drop files."""
    _check(root.is_dir() and not root.is_symlink(), f"Invalid input directory: {root}")
    files = []
    for item in sorted(root.iterdir()):
        _check(not item.is_symlink() and not (getattr(item.lstat(), "st_file_attributes", 0)
               & stat.FILE_ATTRIBUTE_REPARSE_POINT), f"Linked release input: {item}")
        if item.is_dir():
            files.extend(collect_files(item))
        else:
            _check(item.is_file(), f"Expected a regular file: {item}")
            files.append(item)
    return files


def pack_release(name: str, rev: str, out: Path, *, files=(), dirs=(), gate_json=None,
                 require_gate=False) -> dict:
    """Only publish an archive that passed a full read-back. Leave any old output intact on failure."""
    _check(not require_gate or gate_json is not None, "--require-gate-pass requires --gate-json")
    entries = [(f"{_bucket_for(path)}/{path.name}", path) for path in files]
    for root in dirs:
        _check(not out.resolve().is_relative_to(root.resolve()), f"Output ZIP must be outside input directory: {root}")
        for path in collect_files(root):
            entries.append((f"{root.resolve().name}/{path.relative_to(root).as_posix()}", path))
    _check(entries, "No files provided to pack (--files / --dirs)")
    check_names([MANIFEST, *(arc for arc, _ in entries)])
    _check(not out.is_symlink(), f"Refusing to write through an output link: {out}")
    for path in [p for _, p in entries] + ([gate_json] if gate_json else []):
        _check(path.is_file() and not path.is_symlink(), f"Missing or linked input file: {path}")
        _check(not out.exists() or not out.samefile(path), f"Output would overwrite an input: {path}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        candidate = Path(temp) / "candidate.zip"
        inventory = {}
        with zipfile.ZipFile(candidate, "x", compression=zipfile.ZIP_DEFLATED) as zf:
            for arc, src in sorted(entries):
                with src.open("rb") as incoming, zf.open(arc, "w", force_zip64=True) as member:
                    inventory[arc] = {"path": arc, **stream_digest(incoming, member)}
            manifest = {
                "schema_version": "1.1", "project": name, "revision": rev,
                "created_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "gate": _bind_report(gate_json, inventory) if gate_json else None,
                "fileCount": len(inventory), "files": list(inventory.values()),
            }
            zf.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        result = verify_archive(candidate, require_gate=require_gate, gate_json=gate_json)
        _check(result["ok"], " | ".join(result["failures"]))
        result.update(archive=str(out), archiveBytes=candidate.stat().st_size)
        os.replace(candidate, out)
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="Pack and verify SHA-256 inventories and audited manufacturing files")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pack = sub.add_parser("pack", help="Stage, read back and publish a ZIP")
    pack.add_argument("--name", required=True, help="Project name")
    pack.add_argument("--rev", required=True, help="Release revision")
    pack.add_argument("--out", type=Path, required=True, help="Output ZIP outside the input tree")
    pack.add_argument("--files", nargs="*", type=Path, default=[])
    pack.add_argument("--dirs", nargs="*", type=Path, default=[])
    verify = sub.add_parser("verify", help="Check integrity and optionally rerun offline assembly checks")
    verify.add_argument("--archive", type=Path, required=True)
    verify.add_argument("--expected-sha256", help="Compare the entire ZIP against a separately received SHA-256")
    verify.add_argument("--recheck", action="store_true", help="Rerun gate on the bound ZIP members without stock queries")
    verify.add_argument("--strict-warnings", action="store_true", help="Block warnings during --recheck")
    compare = sub.add_parser("compare", help="Compare the BOM, placements and Gerber bytes in two bound ZIPs")
    compare.add_argument("--before", type=Path, required=True)
    compare.add_argument("--after", type=Path, required=True)
    compare.add_argument("--require-same", action="store_true", help="Fail on a changed part, placement, layer count or Gerber ZIP")
    compare.add_argument("--json", action="store_true")
    for parser in (pack, verify):
        parser.add_argument("--gate-json", type=Path, help="Match the exact report from gate --write-json and its file fingerprints")
        parser.add_argument("--require-gate-pass", action="store_true", help="Require a passing gate bound to one assembly set")
        parser.add_argument("--json", action="store_true")
    args = ap.parse_args()
    try:
        if args.cmd == "pack":
            report = pack_release(args.name, args.rev, args.out, files=args.files, dirs=args.dirs,
                                  gate_json=args.gate_json, require_gate=args.require_gate_pass)
        elif args.cmd == "compare":
            report = compare_releases(args.before, args.after, args.require_same)
        else:
            _check(not args.strict_warnings or args.recheck, "--strict-warnings requires --recheck")
            report = verify_archive(args.archive, require_gate=args.require_gate_pass, gate_json=args.gate_json,
                                    expected_sha256=args.expected_sha256, recheck=args.recheck,
                                    strict_warnings=args.strict_warnings)
    except ARCHIVE_ERRORS as exc:
        report = {"ok": False, "failures": [str(exc) or type(exc).__name__]}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if diff := report.get("comparison"):
            print(f"Changed designators: {diff['changedDesignators']} | Gerber bytes changed: {diff['gerberBytesChanged']}")
            print(f"Layers: {diff['beforeLayers']} -> {diff['afterLayers']} | Same manufacturing data: {diff['sameManufacturingData']}")
            for group in ("added", "removed", "modified"):
                for item in diff[group]:
                    print(f"  {group} {item['designator']}: {item.get('changes', item)}")
            if diff["checksDropped"] or diff["policyChanged"]:
                print(f"Check policy changed: {diff['policyChanged']} | Checks dropped: {diff['checksDropped']}")
        if report.get("integrityVerified"):
            print(f"Verified {report['verifiedFiles']} files for {report['project']} v{report['revision']}")
            print(f"Archive SHA-256: {report['sha256']}")
            if report.get("archive"):
                print(f"Packed release archive: {report['archive']}")
            if report.get("gateBound"):
                gate = report["gate"]
                print(f"Assembly binding: {gate['variant']}, {gate['layers']}L, {gate['warningCount']} warning(s)")
                print("Original checks skipped: " + (", ".join(gate["gatesSkipped"]) or "none"))
                if report["attachments"]:
                    print("Attachments outside assembly checks: " + ", ".join(report["attachments"]))
            else:
                print("Checksum only. No verified assembly binding.")
            if report.get("recheck"):
                for name, res in report["recheck"]["gates"].items():
                    print(f"  {name}: {'PASS' if res['ok'] else 'FAIL'}")
                    for msg in (res.get("failures") or []) + (res.get("warnings") or []):
                        print(f"    {msg}")
                print("Offline recheck skipped: " + ", ".join(report["recheck"]["gatesSkipped"]))
        for msg in report["failures"]:
            print(f"[FAIL] {msg}")
        print("RESULT: " + ("PASS" if report["ok"] else "FAIL"))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
