#!/usr/bin/env python3
"""
eprj3_inspector.py - JLCEDA Pro file project and archive inspector, Workspace Bootstrapper & Diff Tool (`eda_skill.py eprj3`).

Provides a first-class deterministic entrypoint starting directly from an existing JLCEDA Pro `.eprj3` / `.epro`
project file and `lceda-pro` CLI:
  - `inspect`:   Checks the native JSON index with its companion documents, or validates ZIP archive integrity, parses `project.json`, enumerates schematic sheets (`SHEET/*.esch`),
                 PCB docs (`PCB/*.epcb`), symbols/footprints, and extracts Designator + LCSC `C*` part inventory.
  - `bootstrap`: Initializes a ready-to-run `eda-concept-to-fab` workspace directly from an `.eprj3` file
                 (emits `eprj3_manifest.json`, `eprj3_bom.csv`, `design_spec.json` skeleton & `START_CLI_WORKFLOW.md`).
  - `diff`:      Compares two `.eprj3` archives (before vs after ECO) for sheet/PCB/symbol/component deltas.

Usage:
  python scripts/eprj3_inspector.py inspect --file board.eprj3 [--placements] [--netlist board.net] [--out-md EPRJ3_INSPECT.md]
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


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key {key!r}")
        result[key] = value
    return result


def _folder_files(root: Path):
    """Only walk known, local project folders. Never interpret paths from metadata."""
    def checked(path):
        if path.is_symlink() or path.resolve() != path:
            raise ValueError(f"Check redirected project path {path.name}")
        return path

    for sub, types in (("sch", {".esch2": "SCH_PAGE", ".ecfg": "SCH"}),
                       ("pcb", {".epcb2": "PCB"}), ("panel", {".epan2": "PANEL"})):
        folder = checked(root / sub)
        if not folder.is_dir():
            continue
        dirs = [folder]
        if sub == "sch":
            dirs.extend(checked(d) for d in folder.iterdir() if d.is_dir())
        for directory in dirs:
            for path in sorted(directory.iterdir()):
                if path.suffix.lower() in types and checked(path).is_file():
                    yield path, types[path.suffix.lower()]


def _read_document(path: Path, kind: str, library, *, observe=None):
    """Read v4 document records, separating embedded libraries from placed objects."""
    doc = current = None
    meta, records = {}, {}
    with path.open(encoding="utf-8-sig") as source:
        for number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                # The last ecfg META may lack a trailing bar. Empty records are tombstones.
                h, raw = line.rstrip("\r\n").split("||", 1)
                head = json.loads(h, object_pairs_hook=_object)
                typ = head["type"]
                body = raw.removesuffix("|")
                value = json.loads(body, object_pairs_hook=_object) if body else None
                if typ == "DOCHEAD":
                    current, uid = value["docType"], value["uuid"]
                    if not isinstance(uid, str) or not uid:
                        raise ValueError("No document UUID")
                    if current == kind:
                        if doc is not None:
                            raise ValueError("Multiple primary documents")
                        doc = uid
                    elif current in ("SYMBOL", "FOOTPRINT"):
                        library[current].add(uid)
                elif current == "DEVICE" and typ == "META" and value:
                    library["DEVICE"][uid] = value.get("attributes", {})
                elif current == kind:
                    if typ == "META":
                        meta = value
                    elif typ in ("COMPONENT", "ATTR", "LAYER"):
                        key = typ, head["id"]
                        if value is None:
                            records.pop(key, None)
                        elif not isinstance(value, dict):
                            raise ValueError("Invalid record")
                        else:
                            records[key] = value
                if observe is not None:
                    if current is None:
                        raise ValueError("Record precedes the document header")
                    observe(current, uid, head, value)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise ValueError(f"{path.name} line {number}, check native record ({exc})") from exc
    if not doc or not isinstance(meta, dict) or not meta:
        raise ValueError(f"{path.name} is missing a {kind} header or META")
    return doc, meta, records


def _sheet_parts(records, library, page, board, warnings, *, placements=False):
    components = {key: dict(row.get("attrs") or {}) for (t, key), row in records.items() if t == "COMPONENT"}
    for (typ, _), row in records.items():
        if typ == "ATTR" and row.get("parentId") in components:
            components[row["parentId"]][row["key"]] = row.get("value")
    for attrs in components.values():
        ref = str(attrs.get("Designator") or "").strip()
        if not ref:
            continue  # sheet borders and net flags
        dev = attrs.get("Device")
        if placements and dev is None:
            from layout_support.placement_check import attached_device
            dev = attached_device(attrs)
        defaults = library["DEVICE"].get(dev, {})
        # Only null/missing fields inherit from the embedded device. Never search arbitrary labels.
        def read(key):
            raw = attrs.get(key)
            return str((defaults.get(key) if raw is None else raw) or "").strip()
        code = read("Supplier Part").upper()
        if not re.fullmatch(r"C[0-9]+", code):
            code = ""
        identity = read("Unique ID")
        footprint = read("Footprint")
        if not dev or not defaults or not identity or not footprint:
            warnings.append(f"{page} {ref} needs live device, footprint and UID verification")
        if not code:
            warnings.append(f"{page} {ref} has no LCSC part number")
        yield {"designator": ref, "lcsc": code, "unique_id": identity,
               "footprint": footprint, "page": page, "board": board}


def inspect_folder(file_path: Path, *, placements=False, netlist=None, catalogue_path=None, require_catalogue=False):
    placements = placements or netlist is not None or require_catalogue or catalogue_path is not None
    audit = None
    if placements:
        from layout_support.placement_check import PlacementCheck
        audit = PlacementCheck()
    root = file_path.parent.resolve()
    if file_path.is_symlink():
        raise ValueError("Use the original project index in its project directory")
    index = json.loads(file_path.read_text(encoding="utf-8-sig"), object_pairs_hook=_object)
    profile = index.get("profile")
    if not isinstance(profile, dict) or not profile.get("sheets"):
        raise ValueError("No indexed sheets. Open the full .eprj3 project and save its companion folders")
    warnings, issues = [], []
    types = {"SCH_PAGE": "sheets", "PCB": "pcbs", "SCH": "schematics", "PANEL": "panels"}
    for key in [*types.values(), "boards"]:
        entries = profile.get(key, {})
        if not isinstance(entries, dict) or any(not uid or row.get("uuid", uid) != uid for uid, row in entries.items()):
            raise ValueError(f"Invalid profile.{key}")
    seen = {kind: {} for kind in types}
    inventory, layer_counts = [], {}
    symbols, footprints = set(), set()
    for path, kind in _folder_files(root):
        file = path.relative_to(root).as_posix()
        library = {"SYMBOL": set(), "FOOTPRINT": set(), "DEVICE": {}}
        observer = audit.begin(file) if audit and kind in ("SCH_PAGE", "PCB") else None
        uid, meta, records = _read_document(path, kind, library, observe=observer)
        symbols.update(library["SYMBOL"])
        footprints.update(library["FOOTPRINT"])
        if uid in seen[kind]:
            issues.append(f"Duplicate {kind} UUID in {file}")
            continue
        seen[kind][uid] = file
        row = profile.get(types[kind], {}).get(uid)
        if row is None:
            issues.append(f"Unindexed {kind} document {file}. Check companion folders")
            continue
        if kind in ("SCH", "PCB"):
            board = row.get("board") or ""
            if (meta.get("board") or "") != board or (board and board not in profile.get("boards", {})):
                issues.append(f"Board association mismatch in {file}")
        if kind == "SCH_PAGE":
            parent = row["schematic_uuid"]
            schematic = profile.get("schematics", {}).get(parent)
            if not schematic or meta.get("schematic") != parent:
                issues.append(f"Schematic association mismatch in {file}")
                continue
            inventory.extend(_sheet_parts(records, library, file, schematic.get("board") or parent, warnings, placements=placements))
            if audit:
                audit.add(schematic.get("board") or parent, records)
        elif kind == "PCB":
            if audit:
                audit.add(board, records, pcb=True)
            layers = {v["layerId"] for (t, _), v in records.items()
                      if t == "LAYER" and v.get("use") is True and
                      v.get("layerType") in ("TOP", "BOTTOM", "SIGNAL", "PLANE")}
            if {1, 2} <= layers:
                layer_counts[file] = len(layers)
            else:
                warnings.append(f"Verify copper stack for {file} in the editor")
    for kind, field in types.items():
        for uid in sorted(profile.get(field, {}).keys() - seen[kind].keys()):
            issues.append(f"Missing {kind} {uid}. Copy the entire project with sch/, pcb/ and panel/ folders")
    if not seen["PCB"]:
        warnings.append("No PCB documents found")
    counts, refs, by_ref = {}, set(), {}
    for row in inventory:
        ref, code = row["designator"], row["lcsc"]
        refs.add(ref)
        key = row["board"], ref
        if key in by_ref:
            warnings.append(f"Review multipart or duplicate {ref} on {row['page']}")
            continue
        by_ref[key] = code
        if code:
            counts[code] = counts.get(code, 0) + 1
    extra = {}
    if audit:
        from draft_support.catalogue import catalogue, load_catalogue
        records = load_catalogue(catalogue_path) if catalogue_path else catalogue()
        extra["placements"] = audit.finish(netlist, records, issues, warnings, require_catalogue or bool(catalogue_path))
        issues.extend(audit.issues)
    return {**extra, "passed": not issues, "file": file_path.name, "format": "file-project",
            "project_name": index.get("friendlyName") or index.get("name") or file_path.stem,
            "total_archive_entries": 1 + sum(map(len, seen.values())),
            "sheets": sorted(seen["SCH_PAGE"].values()), "pcbs": sorted(seen["PCB"].values()),
            "copper_layers": layer_counts, "symbol_count": len(symbols), "footprint_count": len(footprints),
            "designators": sorted(refs), "unique_lcsc_codes": sorted(counts),
            "lcsc_hits": counts, "components": inventory, "issues": issues, "warnings": warnings}


def inspect_eprj3(file_path: Path, *, placements=False, netlist=None, catalogue_path=None, require_catalogue=False) -> dict:
    placements = placements or netlist is not None or require_catalogue or catalogue_path is not None
    issues: list[str] = []
    warnings: list[str] = []

    if not file_path.is_file():
        return {"passed": False, "file": str(file_path), "issues": [f"File not found: {file_path}"], "warnings": []}
    if placements and zipfile.is_zipfile(file_path):
        return {"passed": False, "file": file_path.name, "issues": ["--placements needs a v4 file project and companion folders"], "warnings": []}
    if not zipfile.is_zipfile(file_path):
        try:
            return inspect_folder(file_path, placements=placements, netlist=netlist,
                                  catalogue_path=catalogue_path, require_catalogue=require_catalogue)
        except (ValueError, OSError, AttributeError, KeyError, TypeError, OverflowError, RecursionError) as exc:
            return {"passed": False, "file": file_path.name, "issues": [f"Check .eprj3 and companions ({exc})"],
                    "warnings": []}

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
        "format": "zip-archive",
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

    # Unknown voltage, dimensions, material and process are not engineering defaults.
    counts = info.get("copper_layers", {})
    layers = next(iter(counts.values())) if len(info["pcbs"]) == len(counts) == 1 else None
    spec = {
        "project_name": info["project_name"],
        "source_eprj3": file_path.name,
        "mechanical_and_stackup": {"layers": layers} if layers else {},
        "power_budget": {"rails": []},
        "extracted_lcsc_parts": info["unique_lcsc_codes"],
        "extracted_designators": info["designators"],
    }
    (out_dir / "design_spec.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 4. Tailored JLCEDA Pro CLI start guide
    guide = f"""# JLCEDA Pro CLI & `.eprj3` Workflow Entry (`{info['project_name']}`)

Keep all companion folders beside the index. Open a working copy. Fill in missing board dimensions, stackup,
supply rails and process requirements from verified records before using the generated specification.

1. **Open `{file_path.name}` and verify the CLI session**
   ```powershell
   python scripts/eda_skill.py invoke preflight
   ```
2. **Check the project and select the expected schematic or PCB tab before its respective command**
   ```powershell
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/eprj3_project_bootstrap.js --save-value eprj3_live_status.json
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/sch_intra_module_wire_audit.js --save-value sch_wire_live.json
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/snapshot_pcb.js --save-value pcb_snapshot.json
   ```
3. **Lock the verified baseline before an ECO**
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


def write_placement_csv(path: Path, report: dict) -> None:
    """One line per physical placement, including diagnostics for unverified boards."""
    labels = {"matched": "原库匹配", "reviewed-local": "工程改盘已核对", "drawing-only": "仅有封装图",
              "unknown": "目录未收录", "mismatch": "不匹配"}
    fields = {
        "位号": "designator", "立创料号": "lcsc", "制造商": "manufacturer", "实放型号": "mpn",
        "商城型号": "catalogue_mpn", "商城封装": "catalogue_package", "库内封装规格": "supplier_footprint",
        "实放封装": "footprint_name", "原库封装": "catalogue_footprint", "物理焊盘数": "pads",
        "逻辑脚数": "pins", "立创商品页": "catalogue_url", "资料采集时间": "catalogue_retrieved",
        "原理图页": "page", "PCB": "pcb", "实放器件来源 UUID": "device_source",
        "实放封装来源 UUID": "footprint_source", "原库封装 UUID": "catalogue_footprint_uuid",
        "工程封装 ID": "footprint", "焊盘 SHA-256": "land_sha256",
    }

    def cell(value):
        text = str(value) if value is not None else ""
        return "'" + text if len(text) > 1 and text.lstrip().startswith(("=", "+", "-", "@")) else text

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as output:
        writer = csv.writer(output)
        writer.writerow(["工程检查", "目录核对", *fields, "物理焊盘编号", "改盘依据", "改盘说明"])
        for row in report.get("placements", {}).get("rows", []):
            review = row.get("land_review", {})
            writer.writerow(["通过" if report["passed"] else "失败", labels[row["catalogue_status"]],
                             *(cell(row.get(k)) for k in fields.values()), cell(" ".join(row["pad_numbers"])),
                             cell(review.get("drawing")), cell(review.get("reason"))])


def main() -> int:
    ap = argparse.ArgumentParser(description="JLCEDA Pro .eprj3 index and archive inspector, workspace bootstrapper & diff tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_i = sub.add_parser("inspect", help="Inspect a .eprj3 project or .epro archive")
    p_i.add_argument("--file", type=Path, required=True)
    p_i.add_argument("--out-md", type=Path, default=None)
    p_i.add_argument("--out-csv", type=Path, help="Write a UTF-8 placement comparison (implies --placements)")
    p_i.add_argument("--json", action="store_true")
    p_i.add_argument("--placements", action="store_true",
                     help="Strict v4 check of placed LCSC identities, footprint lands and PAD_NET membership against sheets")

    p_i.add_argument("--netlist", type=Path, help="Compare connected endpoints with an independent Protel2 export (implies --placements)")
    p_i.add_argument("--require-catalogue", action="store_true",
                     help="Require a reviewed LCSC product and Pro footprint for every placement")
    p_i.add_argument("--catalogue", type=Path, help="Use a reviewed v1 LCSC JSON snapshot (implies --require-catalogue)")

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
        if args.out_csv and args.out_csv.suffix.lower() != ".csv":
            ap.error("--out-csv requires a .csv destination")
        args.placements = bool(args.placements or args.netlist or args.require_catalogue or args.catalogue or args.out_csv)
        res = inspect_eprj3(args.file, placements=args.placements, netlist=args.netlist,
                            catalogue_path=args.catalogue, require_catalogue=args.require_catalogue)
        if args.out_csv:
            write_placement_csv(args.out_csv, res)
        if args.out_md and args.placements and not res["passed"]:
            # An explicit destination must not keep an older PASS after a failed comparison.
            import html
            args.out_md.parent.mkdir(parents=True, exist_ok=True)
            errors = "\n".join("    " + html.escape(str(x)).replace("\n", " ") for x in res["issues"])
            args.out_md.write_text("# Placement comparison failed\n\n" + errors + "\n", encoding="utf-8")
        if args.out_md and res["passed"]:
            md = [
                f"# `.eprj3` Project Inspection — {res['project_name']}",
                "",
                f"- **Project** `{res['file']}` ({res['total_archive_entries']} entries)",
                f"- **Schematics**: `{len(res['sheets'])}` | **PCBs**: `{len(res['pcbs'])}` | **Symbols**: `{res['symbol_count']}` | **Footprints**: `{res['footprint_count']}`",
                f"- **Extracted Designators**: `{len(res['designators'])}` | **Unique LCSC IDs**: `{len(res['unique_lcsc_codes'])}`",
                "",
            ]
            if "placements" in res:
                import html
                p = res["placements"]
                md.extend([f"- PCB placements {p['components']} · LCSC {p['lcsc']} · footprint IDs {p['footprint_ids']}",
                           f"- Physical pads {p['physical_pads']} · logical pins {p['logical_pins']}",
                           f"- Compared embedded symbol maps {p['compared_symbol_maps']} · inherited footprints {p['inherited_footprints']}",
                           f"- Offline LCSC catalogue · matched {p['catalogue_matched']}/{p['components']} · "
                           f"reviewed local land patterns {p['catalogue_counts'].get('reviewed-local', 0)}",
                           "- Stock, physical fit and actual copper connectivity require separate checks.",
                           "- Independent netlist " + (p["netlist_sha256"] or "not supplied"), "",
                           "| PCB | Sheet | Ref | LCSC | Manufacturer | MPN | Library package | Store package | Embedded footprint | Pads / pins | Match |",
                           "|---|---|---|---|---|---|---|---|---|---|---|"])
                def cell(value):
                    return html.escape(" ".join(str(value).split())).replace("|", "&#124;").replace("[", "&#91;")
                for part in p["rows"]:
                    fields = ("pcb", "page", "designator", "lcsc", "manufacturer", "mpn", "supplier_footprint",
                              "catalogue_package", "footprint_name")
                    values = [cell(part.get(k, "—")) for k in fields]
                    if part.get("catalogue_url"):
                        values[3] = f"[{values[3]}](<{cell(part['catalogue_url'])}>)"
                    md.append("| " + " | ".join(values) + f" | {part['pads']} / {part['pins']} | {part['catalogue_status']} |")
                for part in p["rows"]:
                    if review := part.get("land_review"):
                        md.append(f"\n- {cell(part['designator'])} · {cell(review['drawing'])} · {cell(review['reason'])}")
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
        if "placements" in res:
            p = res["placements"]
            print(f"  PCB={p['components']} | packages={p['footprint_ids']} | pads={p['physical_pads']} | "
                  f"pins={p['logical_pins']} | offline LCSC={p['catalogue_matched']}/{p['components']} "
                  f"{p['catalogue_counts']}")
            if p["netlist_sha256"]:
                print(f"  External pin nets match: {p['pin_nets_match']}")
            missing = [r["designator"] for r in p["rows"]
                       if not r["footprint_source"] and r["catalogue_status"] != "reviewed-local"]
            if missing:
                print("  Review missing footprint origins: " + ", ".join(missing))
        for warning in res.get("warnings", []):
            print(f"  [WARN] {warning}")
        for i in res.get("issues", []):
            print(f"  [FAIL] {i}")
    return 0 if res.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
