#!/usr/bin/env python3
"""Check one exported 2/4/6-layer folder, its BOM, placements and optional release inventory."""
from __future__ import annotations

import argparse
import csv
import json
import re
import zipfile
from pathlib import Path

from bom_cross_audit import run_cross_audit
from gerber_dfm_audit import audit_bom, audit_pnp
from release_pack import (ARCHIVE_ERRORS, MANIFEST, check_names, collect_files, fingerprint,
                          inspect_manifest, read_object)

REQUIRED_2L = {".GTL", ".GBL", ".GTS", ".GBS", ".GTO", ".GKO", ".DRL"}
REQUIRED_4L = REQUIRED_2L | {".G1", ".G2"}
REQUIRED_6L = REQUIRED_4L | {".G3", ".G4"}
GERBER_EXTS = REQUIRED_6L | {".GBO", ".GTP", ".GBP"}


def _check_gerber_exts(files: list[Path], layers: int) -> tuple[set[str], list[str]]:
    """Check each export independently. A missing layer cannot be borrowed from another revision."""
    groups: dict[Path, list[str]] = {}
    issues: list[str] = []
    required = {2: REQUIRED_2L, 4: REQUIRED_4L, 6: REQUIRED_6L}[layers]
    for path in files:
        suffix = path.suffix.upper()
        if suffix == ".ZIP":
            try:
                with zipfile.ZipFile(path) as zf:
                    members = [info for info in zf.infolist() if not info.is_dir()]
                    check_names([info.filename for info in members])
                    damaged = zf.testzip()
                    if damaged:
                        issues.append(f"CRC mismatch in {path.name}: {damaged}")
                    groups[path] = [Path(i.filename).suffix.upper() for i in members]
                    for info in members:
                        if not info.file_size:
                            issues.append(f"Zero-byte file inside {path.name}: {info.filename}")
            except ARCHIVE_ERRORS as exc:
                issues.append(f"Invalid Gerber ZIP {path.name}: {exc}")
        elif suffix in GERBER_EXTS or re.fullmatch(r"\.G[0-9]+", suffix):
            groups.setdefault(path.parent, []).append(suffix)
    if len(groups) != 1:
        issues.append(f"Expected one Gerber set, found {len(groups)}. Separate revisions before review")
    found = set()
    for group, exts in groups.items():
        found.update(exts)
        missing = sorted(required.difference(exts))
        if missing:
            issues.append(f"{group.name} missing required {layers}-layer Gerber/Drill files: {missing}")
        for ext in sorted(set(exts)):
            if ext in GERBER_EXTS and ext != ".DRL" and exts.count(ext) > 1:
                issues.append(f"{group.name} contains multiple {ext} layers")
            if re.fullmatch(r"\.G[0-9]+", ext) and ext not in required:
                issues.append(f"{group.name} unexpected inner layer {ext} for {layers}L")
    return found, issues


def audit_fab_package(pkg_dir: Path, layers: int = 4, require_smt: bool = True, *,
                      require_gate: bool = False, gate_json: Path | None = None, net: Path | None = None) -> dict:
    issues: list[str] = []
    warnings: list[str] = []
    res = {"passed": False, "dir": str(pkg_dir), "layers": layers, "issues": issues, "warnings": warnings,
           "gateBound": False, "manifestFilesVerified": 0, "smtChecked": False}
    try:
        all_files = collect_files(pkg_dir)
        if not all_files:
            raise ValueError("Release directory is empty")
        by_name = {p.relative_to(pkg_dir).as_posix(): p for p in all_files}
        check_names(by_name)
    except ARCHIVE_ERRORS as exc:
        issues.append(str(exc))
        return res
    res["fileCount"] = len(all_files)
    for rel, path in by_name.items():
        if not path.stat().st_size:
            issues.append(f"Zero-byte file in release package: {rel}")
        if path.suffix.lower() in (".tmp", ".bak", ".swp"):
            issues.append(f"Stray temporary file in release package: {rel}")
    found, layer_issues = _check_gerber_exts(all_files, layers)
    res["gerberExtsFound"] = sorted(found & GERBER_EXTS)
    issues.extend(layer_issues)

    bound = None
    if MANIFEST in by_name:
        try:
            manifest = read_object(by_name[MANIFEST].read_bytes())
            inventory = inspect_manifest(manifest, by_name, require_gate=require_gate, gate_json=gate_json)
            for rel, entry in inventory.items():
                digest = fingerprint(by_name[rel])
                if any(digest[key] != entry[key] for key in digest):
                    issues.append(f"Size or SHA-256 mismatch for {rel}")
                else:
                    res["manifestFilesVerified"] += 1
            if manifest["schema_version"] == "1.1" and manifest.get("gate"):
                bound = manifest["gate"]
                if bound["layers"] != layers:
                    issues.append("Requested layer count differs from the gate report")
                res["gateBound"] = res["manifestFilesVerified"] == len(inventory)
        except ARCHIVE_ERRORS as exc:
            issues.append(f"Invalid {MANIFEST}: {exc}")
    elif require_gate or gate_json:
        issues.append(f"Missing {MANIFEST} for the requested gate verification")
    if not res["gateBound"]:
        warnings.append("No matching assembly gate binding. This check covers the folder only")

    csvs = [p for p in all_files if p.suffix.lower() == ".csv"]
    if bound:
        bom_files = [by_name[bound["files"]["bom"]["path"]]]
        cpl_files = [by_name[bound["files"]["pnp"]["path"]]]
    else:
        bom_files = [f for f in csvs if "bom" in f.name.lower()]
        cpl_files = [f for f in csvs if re.search(r"cpl|pnp|pick.?and.?place|pos", f.name, re.I)]
    res.update(bomFiles=[p.name for p in bom_files], cplFiles=[p.name for p in cpl_files])
    if require_smt:
        if len(bom_files) != 1 or len(cpl_files) != 1 or bom_files == cpl_files:
            issues.append(f"Expected one BOM and one CPL/PnP CSV. Found {len(bom_files)} BOM and {len(cpl_files)} CPL")
        else:
            res["smtChecked"] = True
            bom, refs, bom_errors = audit_bom(bom_files[0])
            pnp, pnp_errors, pnp_warnings = audit_pnp(cpl_files[0], refs, None)
            res.update(bom=bom, pnp=pnp)
            issues.extend(bom_errors + pnp_errors)
            warnings.extend(pnp_warnings)
            nets = [net] if net else [path for path in all_files if path.suffix.lower() == ".net"]
            if len(nets) > 1:
                issues.append("Multiple netlists found. Use --net to identify the matching Protel export")
            elif nets and not bom_errors and not pnp_errors:
                try:
                    sync = run_cross_audit([], bom_files[0], cpl_files[0], nets[0])
                    res["crossArtifact"] = sync
                    issues.extend(sync["issues"])
                    unconfirmed = sync["bomIdsUnconfirmed"]
                    if unconfirmed:
                        warnings.append(f"No matching netlist supplier ID for: {unconfirmed[:15]}")
                except (ValueError, OSError, csv.Error) as exc:
                    issues.append(f"Invalid netlist comparison: {exc}")
    res["passed"] = not issues
    return res


def render_md(res: dict) -> str:
    verdict = "PASS — FOLDER CHECKS ONLY" if res["passed"] else "FAIL — DO NOT UPLOAD"
    lines = [
        "# Factory Release Package Pre-Upload Self-Check",
        "",
        f"- **Status**: **{verdict}**",
        f"- **Stackup**: `{res.get('layers', 4)}-Layer` | **Files Scanned**: `{res.get('fileCount', 0)}`",
        f"- **BOM Files**: `{', '.join(res.get('bomFiles') or ['None'])}`",
        f"- **CPL Files**: `{', '.join(res.get('cplFiles') or ['None'])}`",
        f"- **Gerber/Drill Layers Verified**: `{', '.join(res.get('gerberExtsFound') or ['None'])}`",
        "",
    ]
    if res["issues"]:
        lines.extend(["## Blocking Failures", ""])
        for i in res["issues"]:
            lines.append(f"- **[FAIL]** {i}")
    if res.get("warnings"):
        lines.extend(["", "## Warnings", ""])
        for w in res["warnings"]:
            lines.append(f"- **[WARN]** {w}")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Final factory release folder pre-upload self-check gate")
    ap.add_argument("--dir", type=Path, required=True, help="Release directory containing Gerber ZIP, BOM & CPL")
    ap.add_argument("--layers", type=int, default=4, choices=(2, 4, 6), help="Copper layer count (default: 4)")
    ap.add_argument("--no-smt", action="store_true", help="Bare-PCB order only (skip BOM/CPL requirement)")
    ap.add_argument("--net", type=Path, help="Trusted Protel netlist, otherwise use the folder's single .net file")
    ap.add_argument("--require-gate-pass", action="store_true", help="Require a verified assembly binding")
    ap.add_argument("--gate-json", type=Path, help="Verify against a separately supplied original gate report")
    ap.add_argument("--out-md", type=Path, help="Optional Markdown report path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.no_smt and args.net:
        ap.error("--net requires SMT checks. Remove --no-smt")
    res = audit_fab_package(args.dir, layers=args.layers, require_smt=not args.no_smt,
                            require_gate=args.require_gate_pass, gate_json=args.gate_json, net=args.net)
    if args.out_md and (args.out_md.suffix.lower() != ".md"
                        or ((args.dir / MANIFEST).exists() and args.out_md.resolve().is_relative_to(args.dir.resolve()))):
        res["passed"] = False
        res["issues"].append("Write the .md report outside the manifested release directory")
    elif args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_md(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        print(f"[fab-audit] {verdict} | {args.layers}L | files={res.get('fileCount', 0)} | issues={len(res['issues'])}")
        for w in res.get("warnings") or []:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
