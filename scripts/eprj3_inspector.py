#!/usr/bin/env python3
"""
eprj3_inspector.py - JLCEDA Pro `.eprj3` Project Archive Inspector, Workspace Bootstrapper & Diff Tool (`eda_skill.py eprj3`).

Provides a first-class deterministic entrypoint starting directly from an existing JLCEDA Pro `.eprj3` / `.epro`
project file and `lceda-pro` CLI:
  - `inspect`:   Validates ZIP archive integrity, parses `project.json`, enumerates schematic sheets (`SHEET/*.esch`),
                 PCB docs (`PCB/*.epcb`), symbols/footprints, and extracts Designator + LCSC `C*` part inventory.
  - `bootstrap`: Initializes a ready-to-run `eda-concept-to-fab` workspace directly from an `.eprj3` file
                 (emits `eprj3_manifest.json`, `eprj3_bom.csv`, `design_spec.json` skeleton & `START_CLI_WORKFLOW.md`).
  - `diff`:      Compares two `.eprj3` archives (before vs after ECO) for sheet/PCB/symbol/component deltas.

Usage:
  python scripts/eprj3_inspector.py inspect --file board.eprj3 [--out-md EPRJ3_INSPECT.md]
  python scripts/eprj3_inspector.py bootstrap --file board.eprj3 --out-dir ./workdir
  python scripts/eprj3_inspector.py diff --before v1.eprj3 --after v1_1.eprj3 --out-md EPRJ3_DIFF.md
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import zipfile
from pathlib import Path

LCSC_RE = re.compile(r"\b(C\d{4,8})\b")
DES_RE = re.compile(r'"Designator"\s*[:=,]\s*"?([A-Z]{1,4}\d{1,4})"?', re.IGNORECASE)


def inspect_eprj3(file_path: Path) -> dict:
    issues: list[str] = []
    warnings: list[str] = []

    if not file_path.exists():
        return {"passed": False, "file": str(file_path), "issues": [f"File not found: {file_path}"], "warnings": []}
    if not zipfile.is_zipfile(file_path):
        return {"passed": False, "file": str(file_path), "issues": [f"Not a valid ZIP-based .eprj3/.epro archive: {file_path}"], "warnings": []}

    with zipfile.ZipFile(file_path, "r") as zf:
        bad_member = zf.testzip()
        if bad_member:
            issues.append(f"Corrupted ZIP member in archive: {bad_member}")

        names = zf.namelist()
        sheets = sorted(n for n in names if n.lower().endswith(".esch"))
        pcbs = sorted(n for n in names if n.lower().endswith(".epcb"))
        symbols = sorted(n for n in names if n.lower().endswith(".esym"))
        footprints = sorted(n for n in names if n.lower().endswith(".efoo"))

        proj_meta = {}
        proj_json_name = next((n for n in names if n.lower().endswith("project.json")), None)
        if proj_json_name:
            try:
                proj_meta = json.loads(zf.read(proj_json_name).decode("utf-8", errors="replace"))
            except Exception as exc:
                warnings.append(f"Could not parse {proj_json_name}: {exc}")
        else:
            warnings.append("Archive does not contain project.json (non-standard or partial export)")

        if not sheets:
            issues.append("Archive contains 0 schematic sheets (*.esch)")
        if not pcbs:
            warnings.append("Archive contains 0 PCB documents (*.epcb) — schematic-only project")

        # Extract LCSC codes & component designators from .esch / project.json
        lcsc_counts: dict[str, int] = {}
        designators: set[str] = set()
        for member in [*sheets, *([proj_json_name] if proj_json_name else [])]:
            try:
                raw = zf.read(member).decode("utf-8", errors="replace")
            except Exception:
                continue
            for m in LCSC_RE.findall(raw):
                lcsc_counts[m] = lcsc_counts.get(m, 0) + 1
            for d in DES_RE.findall(raw):
                designators.add(d.upper())

    proj_name = (
        proj_meta.get("friendlyName")
        or proj_meta.get("name")
        or proj_meta.get("title")
        or file_path.stem
    )
    return {
        "passed": len(issues) == 0,
        "file": file_path.name,
        "project_name": str(proj_name),
        "total_archive_entries": len(names),
        "sheets": sheets,
        "pcbs": pcbs,
        "symbol_count": len(symbols),
        "footprint_count": len(footprints),
        "designators": sorted(designators),
        "unique_lcsc_codes": sorted(lcsc_counts.keys()),
        "lcsc_hits": lcsc_counts,
        "issues": issues,
        "warnings": warnings,
    }


def bootstrap_workspace(file_path: Path, out_dir: Path) -> dict:
    info = inspect_eprj3(file_path)
    if not info["passed"]:
        return info

    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Manifest
    (out_dir / "eprj3_manifest.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 2. Extracted BOM CSV skeleton
    bom_path = out_dir / "eprj3_bom.csv"
    with bom_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["LCSC Part #", "Occurrences", "Notes"])
        for code in info["unique_lcsc_codes"]:
            w.writerow([code, info["lcsc_hits"].get(code, 1), "Extracted from .eprj3"])

    # 3. design_spec.json skeleton (ready for spec-audit & ECO lock)
    spec = {
        "project_name": info["project_name"],
        "source_eprj3": file_path.name,
        "mechanical_and_stackup": {
            "layers": 4 if len(info["pcbs"]) > 0 else 2,
            "width_mm": 70.0,
            "height_mm": 50.0,
            "thickness_mm": 1.6,
            "surface_finish": "LeadFree HASL",
        },
        "power_budget": {"rails": [{"net": "5V", "voltage_v": 5.0, "typical_ma": 100, "peak_ma": 250}]},
        "extracted_lcsc_parts": info["unique_lcsc_codes"],
        "extracted_designators": info["designators"],
    }
    (out_dir / "design_spec.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 4. Tailored JLCEDA Pro CLI start guide
    guide = f"""# JLCEDA Pro CLI & `.eprj3` Workflow Entry (`{info['project_name']}`)

1. **Open `{file_path.name}` in JLCEDA Pro** and verify CLI session connectivity:
   ```powershell
   python scripts/eda_skill.py invoke preflight
   ```
2. **Capture live project state, schematic audit & PCB snapshot**:
   ```powershell
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/eprj3_project_bootstrap.js --save-value eprj3_live_status.json
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/sch_intra_module_wire_audit.js --save-value sch_wire_live.json
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/snapshot_pcb.js --save-value pcb_snapshot.json
   ```
3. **Lock baseline before Mode B ECO or run 14-gate Fab Audit**:
   ```powershell
   python scripts/eda_skill.py lock init --snapshot pcb_snapshot.json --spec design_spec.json --out design_lock.json
   python scripts/eda_skill.py pcb-pour --snapshot pcb_snapshot.json --spec design_spec.json
   ```
"""
    (out_dir / "START_CLI_WORKFLOW.md").write_text(guide, encoding="utf-8")
    return {**info, "bootstrapped_dir": str(out_dir)}


def diff_eprj3(before_path: Path, after_path: Path) -> dict:
    a = inspect_eprj3(before_path)
    b = inspect_eprj3(after_path)
    if not a["passed"] or not b["passed"]:
        return {"passed": False, "issues": a["issues"] + b["issues"]}

    lcsc_a, lcsc_b = set(a["unique_lcsc_codes"]), set(b["unique_lcsc_codes"])
    des_a, des_b = set(a["designators"]), set(b["designators"])
    return {
        "passed": True,
        "before": a["file"],
        "after": b["file"],
        "sheets_delta": len(b["sheets"]) - len(a["sheets"]),
        "pcbs_delta": len(b["pcbs"]) - len(a["pcbs"]),
        "lcsc_added": sorted(lcsc_b - lcsc_a),
        "lcsc_removed": sorted(lcsc_a - lcsc_b),
        "designators_added": sorted(des_b - des_a),
        "designators_removed": sorted(des_a - des_b),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="JLCEDA Pro .eprj3 archive inspector, workspace bootstrapper & diff tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_i = sub.add_parser("inspect", help="Inspect a .eprj3/.epro archive")
    p_i.add_argument("--file", type=Path, required=True)
    p_i.add_argument("--out-md", type=Path, default=None)
    p_i.add_argument("--json", action="store_true")

    p_b = sub.add_parser("bootstrap", help="Bootstrap an eda-concept-to-fab workspace directly from .eprj3")
    p_b.add_argument("--file", type=Path, required=True)
    p_b.add_argument("--out-dir", type=Path, required=True)
    p_b.add_argument("--json", action="store_true")

    p_d = sub.add_parser("diff", help="Diff two .eprj3 project archives (before vs after ECO)")
    p_d.add_argument("--before", type=Path, required=True)
    p_d.add_argument("--after", type=Path, required=True)
    p_d.add_argument("--out-md", type=Path, default=None)
    p_d.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "inspect":
        res = inspect_eprj3(args.file)
        if args.out_md and res["passed"]:
            md = [
                f"# `.eprj3` Project Inspection — {res['project_name']}",
                "",
                f"- **Archive**: `{res['file']}` ({res['total_archive_entries']} entries)",
                f"- **Schematics**: `{len(res['sheets'])}` | **PCBs**: `{len(res['pcbs'])}` | **Symbols**: `{res['symbol_count']}` | **Footprints**: `{res['footprint_count']}`",
                f"- **Extracted Designators**: `{len(res['designators'])}` | **Unique LCSC IDs**: `{len(res['unique_lcsc_codes'])}`",
                "",
            ]
            args.out_md.parent.mkdir(parents=True, exist_ok=True)
            args.out_md.write_text("\n".join(md), encoding="utf-8")
    elif args.cmd == "bootstrap":
        res = bootstrap_workspace(args.file, args.out_dir)
    else:
        res = diff_eprj3(args.before, args.after)
        if args.out_md and res["passed"]:
            md = [
                f"# `.eprj3` ECO Revision Diff (`{res['before']}` -> `{res['after']}`)",
                "",
                f"- **Sheets Delta**: `{res['sheets_delta']:+d}` | **PCBs Delta**: `{res['pcbs_delta']:+d}`",
                f"- **LCSC Added**: `{', '.join(res['lcsc_added']) or 'none'}`",
                f"- **LCSC Removed**: `{', '.join(res['lcsc_removed']) or 'none'}`",
                f"- **Designators Added**: `{', '.join(res['designators_added']) or 'none'}`",
                f"- **Designators Removed**: `{', '.join(res['designators_removed']) or 'none'}`",
                "",
            ]
            args.out_md.parent.mkdir(parents=True, exist_ok=True)
            args.out_md.write_text("\n".join(md), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res.get("passed") else "FAIL"
        if args.cmd == "diff":
            print(
                f"[eprj3:diff] {verdict} | LCSC +{len(res.get('lcsc_added', []))} / -{len(res.get('lcsc_removed', []))} | "
                f"Des +{len(res.get('designators_added', []))} / -{len(res.get('designators_removed', []))}"
            )
        else:
            print(
                f"[eprj3:{args.cmd}] {verdict} | {res.get('project_name', res.get('file'))} | "
                f"sheets={len(res.get('sheets', []))} | pcbs={len(res.get('pcbs', []))} | "
                f"lcsc={len(res.get('unique_lcsc_codes', []))} | des={len(res.get('designators', []))}"
            )
        for i in res.get("issues", []):
            print(f"  [FAIL] {i}")
    return 0 if res.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
