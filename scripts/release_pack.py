#!/usr/bin/env python3
"""
release_pack.py - Immutable factory release archiver & SHA-256 integrity verifier.

Subcommands:
  pack    Bundles Gerber ZIP, BOM/PnP, JLCPCB SMT package, netlist, spec/lock JSONs,
          reports, dashboard, and PNGs into a versioned release ZIP with a root
          `RELEASE_MANIFEST.json` recording SHA-256 checksums for every file.
  verify  Cryptographically verifies every file inside a release ZIP against its
          `RELEASE_MANIFEST.json` (detects tampering, truncation, missing or unmanifested files).

Usage:
  python scripts/release_pack.py pack --name prompt-badge --rev 2.0.0 --out PromptBadge_v2.0.0_release.zip --files Gerber.zip BOM.csv PnP.csv design_lock.json fab_report.md --dirs jlc_smt/
  python scripts/release_pack.py verify --archive PromptBadge_v2.0.0_release.zip
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import sys
import zipfile
from pathlib import Path


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _bucket_for(path: Path) -> str:
    name = path.name.lower()
    ext = path.suffix.lower()
    if name.startswith("jlc_") or "polarity" in name:
        return "jlc_smt"
    if ext in (".zip", ".csv", ".xlsx", ".net"):
        return "fab"
    if ext in (".json",):
        return "design"
    if ext in (".md", ".html", ".png", ".pdf"):
        return "docs"
    return "misc"


def cmd_pack(args: argparse.Namespace) -> int:
    gate_summary = None
    if args.require_gate_pass and args.gate_json is None:
        print("[FAIL] --require-gate-pass requires --gate-json")
        return 1
    if args.gate_json:
        try:
            gd = json.loads(args.gate_json.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            print(f"[FAIL] Cannot read gate report: {exc}")
            return 1
        if not isinstance(gd, dict) or not isinstance(gd.get("ok"), bool):
            print("[FAIL] Gate report must contain a boolean 'ok' field")
            return 1
        gate_summary = {
            "ok": gd["ok"],
            "mode": gd.get("mode"),
            "gatesExecuted": gd.get("gatesExecuted") or list((gd.get("gates") or {}).keys()),
        }
        if args.require_gate_pass and not gate_summary["ok"]:
            print("[FAIL] Gate report did not PASS; refusing to pack release (--require-gate-pass)")
            return 1

    inputs: list[tuple[str, Path]] = []
    seen_arc: set[str] = set()

    for f in (args.files or []):
        if not f.exists() or not f.is_file():
            print(f"[FAIL] Release input file missing: {f}")
            return 1
        arc = f"{_bucket_for(f)}/{f.name}"
        if arc not in seen_arc:
            seen_arc.add(arc)
            inputs.append((arc, f))

    for d in (args.dirs or []):
        if not d.exists() or not d.is_dir():
            print(f"[FAIL] Release input dir missing: {d}")
            return 1
        for child in sorted(d.rglob("*")):
            if child.is_file():
                rel = child.relative_to(d).as_posix()
                arc = f"{d.name}/{rel}"
                if arc not in seen_arc:
                    seen_arc.add(arc)
                    inputs.append((arc, child))

    if not inputs:
        print("[FAIL] No files provided to pack (--files / --dirs)")
        return 1

    manifest_files = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc, src in sorted(inputs, key=lambda x: x[0]):
            raw = src.read_bytes()
            zf.writestr(arc, raw)
            manifest_files.append({
                "path": arc,
                "bytes": len(raw),
                "sha256": _sha256_bytes(raw),
            })

        manifest = {
            "schema_version": "1.0",
            "project": args.name,
            "revision": args.rev,
            "created_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "gate": gate_summary,
            "fileCount": len(manifest_files),
            "files": manifest_files,
        }
        zf.writestr("RELEASE_MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    print(f"Packed release archive: {args.out} ({args.out.stat().st_size} B, {len(manifest_files)} files + RELEASE_MANIFEST.json)")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    if not args.archive.exists():
        print(f"[FAIL] Archive not found: {args.archive}")
        return 1

    failures: list[str] = []
    with zipfile.ZipFile(args.archive, "r") as zf:
        names = set(zf.namelist())
        if "RELEASE_MANIFEST.json" not in names:
            print("[FAIL] Missing RELEASE_MANIFEST.json in archive")
            return 1
        manifest = json.loads(zf.read("RELEASE_MANIFEST.json").decode("utf-8"))
        manifest_paths: set[str] = set()

        for entry in (manifest.get("files") or []):
            p = entry["path"]
            manifest_paths.add(p)
            if p not in names:
                failures.append(f"Missing manifested file: {p}")
                continue
            raw = zf.read(p)
            if len(raw) != int(entry["bytes"]):
                failures.append(f"Size mismatch for {p}: expected {entry['bytes']} B, got {len(raw)} B")
            digest = _sha256_bytes(raw)
            if digest != entry["sha256"]:
                failures.append(f"SHA-256 mismatch for {p}")

        extra = sorted(names - manifest_paths - {"RELEASE_MANIFEST.json"})
        if extra:
            failures.append(f"Unmanifested extra file(s) in archive: {extra}")

    report = {
        "ok": len(failures) == 0,
        "project": manifest.get("project"),
        "revision": manifest.get("revision"),
        "verifiedFiles": len(manifest.get("files") or []),
        "failures": failures,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Release Verify ({report['project']} v{report['revision']}): {report['verifiedFiles']} files checked")
        for f in failures:
            print(f"[FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Create and verify SHA-256 signed factory release archives")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_pack = sub.add_parser("pack", help="Pack a verified release ZIP with SHA-256 RELEASE_MANIFEST.json")
    p_pack.add_argument("--name", required=True, help="Project slug")
    p_pack.add_argument("--rev", required=True, help="Release version, e.g. 1.0.0")
    p_pack.add_argument("--out", type=Path, required=True, help="Output release ZIP path")
    p_pack.add_argument("--files", nargs="*", type=Path, default=[], help="Individual files to include")
    p_pack.add_argument("--dirs", nargs="*", type=Path, default=[], help="Directories (e.g. jlc_smt/) to include")
    p_pack.add_argument("--gate-json", type=Path, default=None, help="Optional run_gate.py --json output")
    p_pack.add_argument("--require-gate-pass", action="store_true", help="Abort if gate report did not PASS")
    p_pack.set_defaults(func=cmd_pack)

    p_ver = sub.add_parser("verify", help="Verify SHA-256 integrity of a release ZIP")
    p_ver.add_argument("--archive", type=Path, required=True)
    p_ver.add_argument("--json", action="store_true")
    p_ver.set_defaults(func=cmd_verify)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
