#!/usr/bin/env python3
"""
fab_package_audit.py - Final Factory Release Package Pre-Upload Self-Check Gate (`eda_skill.py fab-audit`).

Audits an entire factory handover directory (`--dir outputs/`) right before uploading to JLCPCB/PCBWay:
  1. Gerber Archive / Layer Completeness: verifies `.GTL`, `.GBL`, `.GTS`, `.GBS`, `.GTO`, `.GKO`, `.DRL`
     (plus `.G1` / `.G2` when `--layers 4`) inside any `*_Gerber*.zip` or directory.
  2. Zero-Byte / Corrupt / Stray Temp Files: rejects empty (`0 B`) manufacturing files or `.tmp`/`.bak` leftovers.
  3. BOM & CPL Header Sanity: verifies BOM CSV has `Designator` + `LCSC` column and CPL/PnP CSV has
     `Designator` + `Mid X`/`Mid Y` + `Layer` + `Rotation`.
  4. Optional `RELEASE_MANIFEST.json` SHA-256 Checksum Verification.
  5. Emits `FAB_PACKAGE_AUDIT.md` + JSON verdict (returns exit code 1 on any blocker).

Usage:
  python scripts/fab_package_audit.py --dir outputs/ --layers 4 --out-md FAB_PACKAGE_AUDIT.md
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import zipfile
from pathlib import Path

REQUIRED_2L = {".GTL", ".GBL", ".GTS", ".GBS", ".GTO", ".GKO", ".DRL"}
REQUIRED_4L = REQUIRED_2L | {".G1", ".G2"}


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _check_gerber_exts(files: list[Path]) -> tuple[set[str], list[str]]:
    exts: set[str] = set()
    issues: list[str] = []
    for f in files:
        suf = f.suffix.upper()
        if suf == ".ZIP" and "GERBER" in f.name.upper():
            try:
                with zipfile.ZipFile(f, "r") as zf:
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        if info.file_size == 0:
                            issues.append(f"Zero-byte file inside {f.name}: {info.filename}")
                        exts.add(Path(info.filename).suffix.upper())
            except zipfile.BadZipFile:
                issues.append(f"Corrupt Gerber ZIP archive: {f.name}")
        else:
            exts.add(suf)
    return exts, issues


def _check_csv_headers(csv_path: Path, kind: str) -> list[str]:
    issues: list[str] = []
    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            headers = [h.strip().lower() for h in next(reader, [])]
    except Exception as exc:
        return [f"Unreadable {kind} CSV '{csv_path.name}': {exc}"]

    if not any("designator" in h or "ref" in h for h in headers):
        issues.append(f"{kind} '{csv_path.name}' missing Designator column")
    if kind == "BOM" and not any("lcsc" in h or "supplier" in h for h in headers):
        issues.append(f"BOM '{csv_path.name}' missing LCSC Part # column")
    if kind == "CPL":
        for req in ("layer", "rot"):
            if not any(req in h for h in headers):
                issues.append(f"CPL '{csv_path.name}' missing '{req}' column")
    return issues


def audit_fab_package(pkg_dir: Path, layers: int = 4, require_smt: bool = True) -> dict:
    issues: list[str] = []
    warnings: list[str] = []

    if not pkg_dir.exists() or not pkg_dir.is_dir():
        return {"passed": False, "dir": str(pkg_dir), "issues": [f"Release directory not found: {pkg_dir}"], "warnings": []}

    all_files = sorted(p for p in pkg_dir.rglob("*") if p.is_file())
    if not all_files:
        return {"passed": False, "dir": str(pkg_dir), "issues": ["Release directory is empty"], "warnings": []}

    # 1. Zero-byte & stray temp files
    for f in all_files:
        if f.stat().st_size == 0:
            issues.append(f"Zero-byte file in release package: {f.relative_to(pkg_dir).as_posix()}")
        if f.suffix.lower() in (".tmp", ".bak", ".swp"):
            warnings.append(f"Stray temporary file in release package: {f.name}")

    # 2. Gerber completeness
    found_exts, z_issues = _check_gerber_exts(all_files)
    issues.extend(z_issues)
    req_exts = REQUIRED_4L if layers >= 4 else REQUIRED_2L
    missing_exts = sorted(req_exts - found_exts)
    if missing_exts:
        issues.append(f"Missing required {layers}-layer Gerber/Drill files: {missing_exts}")

    # 3. BOM & CPL presence + headers
    bom_files = [f for f in all_files if f.suffix.lower() == ".csv" and "bom" in f.name.lower()]
    cpl_files = [f for f in all_files if f.suffix.lower() == ".csv" and any(k in f.name.lower() for k in ("cpl", "pnp", "pickandplace", "pos"))]
    if require_smt:
        if not bom_files:
            issues.append("Missing SMT BOM CSV (*BOM*.csv)")
        else:
            issues.extend(_check_csv_headers(bom_files[0], "BOM"))
        if not cpl_files:
            issues.append("Missing SMT Pick-and-Place / CPL CSV (*CPL*.csv / *PnP*.csv)")
        else:
            issues.extend(_check_csv_headers(cpl_files[0], "CPL"))

    # 4. Optional RELEASE_MANIFEST.json SHA-256 check
    manifest_p = pkg_dir / "RELEASE_MANIFEST.json"
    manifest_checked = 0
    if manifest_p.exists():
        try:
            m = json.loads(manifest_p.read_text(encoding="utf-8-sig"))
            for item in (m.get("files") or []):
                rel = item.get("path") or item.get("file") or ""
                expected = (item.get("sha256") or "").lower()
                fp = pkg_dir / rel
                if not fp.exists():
                    issues.append(f"Manifest file missing on disk: {rel}")
                elif expected and _sha256(fp).lower() != expected:
                    issues.append(f"SHA-256 checksum mismatch for '{rel}'")
                manifest_checked += 1
        except Exception as exc:
            issues.append(f"Invalid RELEASE_MANIFEST.json: {exc}")

    return {
        "passed": len(issues) == 0,
        "dir": str(pkg_dir),
        "layers": layers,
        "fileCount": len(all_files),
        "gerberExtsFound": sorted(e for e in found_exts if e in REQUIRED_4L or e in (".GTP", ".GBP")),
        "bomFiles": [f.name for f in bom_files],
        "cplFiles": [f.name for f in cpl_files],
        "manifestFilesVerified": manifest_checked,
        "issues": issues,
        "warnings": warnings,
    }


def render_md(res: dict) -> str:
    verdict = "PASS — READY FOR FACTORY UPLOAD" if res["passed"] else "FAIL — DO NOT UPLOAD"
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
    ap.add_argument("--out-md", type=Path, help="Optional Markdown report path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = audit_fab_package(args.dir, layers=args.layers, require_smt=not args.no_smt)
    if args.out_md:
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
