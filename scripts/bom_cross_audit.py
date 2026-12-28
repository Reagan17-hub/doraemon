#!/usr/bin/env python3
"""
bom_cross_audit.py - 4-Way Schematic <-> BOM <-> Pick-and-Place <-> Netlist Self-Check Gate (`eda_skill.py cross-check`).

Eliminates stale/mixed-revision manufacturing packages before submitting Gerbers/BOM/CPL to JLCPCB:
  1. Expands comma/space-separated Designator lists in `BOM.csv` and verifies `Quantity` column matches
     the exact count of designators on every row + detects duplicate designators.
  2. Cross-checks exact designator sets across any provided combination of:
     - Declarative Schematic plans (`--plans sch_plans/*_plan.json`)
     - BOM CSV (`--bom BOM.csv`)
     - Pick-and-Place / CPL CSV (`--pnp PnP.csv`)
     - Protel 2.0 Netlist (`--net pre_eda.net`)
  3. Detects LCSC part-number mismatches between schematic plans and `BOM.csv` (e.g. schematic says
     `C25744`, stale BOM says `C21190`).
  4. Emits `CROSS_ARTIFACT_AUDIT.md` + JSON summary; returns exit code `1` on ANY drift.

Usage:
  python scripts/bom_cross_audit.py --plans sch_plans/*_plan.json --bom pre_eda_bom.csv --out-md CROSS_ARTIFACT_AUDIT.md
  python scripts/bom_cross_audit.py --bom JLC_BOM.csv --pnp JLC_CPL.csv --net V1_NET.net --json
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
from pathlib import Path

from gerber_dfm_audit import read_text_auto, supplier_part
from draft_support.catalogue import BOM_FIELDS, catalogue, resolve
from netlist_audit import parse_protel2

DNP_SKIP_RE = re.compile(r"^(TP\d+|FID\d+|MH\d+|H\d+)$", re.IGNORECASE)


def _split_des(raw: str) -> list[str]:
    return [tok.strip().upper() for tok in re.split(r"[,;\s]+", raw or "") if tok.strip()]


def _pick_col(headers: list[str], candidates: tuple[str, ...]) -> str | None:
    low = {h.strip().lower(): h for h in headers}
    for c in candidates:
        if c in low:
            return low[c]
    for h in headers:
        hl = h.strip().lower()
        for c in candidates:
            if c in hl:
                return h
    return None


def _parse_plans(plan_paths: list[Path], footprints=None) -> tuple[dict[str, str], list[str]]:
    des_lcsc: dict[str, str] = {}
    issues: list[str] = []
    for pp in plan_paths:
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        if not isinstance(plan, dict) or not isinstance(plan.get("components"), list):
            raise ValueError(f"{pp}: expected a schematic plan with a components array")
        for index, c in enumerate(plan["components"]):
            if not isinstance(c, dict):
                raise ValueError(f"{pp}: components[{index}] must be an object")
            if c.get("dnp"):
                continue
            des = str(c.get("designator") or "").strip().upper()
            if not des or DNP_SKIP_RE.match(des):
                continue
            lcsc = str(c.get("lcsc") or "").strip().upper()
            if des in des_lcsc:
                issues.append(f"Duplicate designator '{des}' across schematic plans")
            des_lcsc[des] = lcsc
            if footprints is not None:
                try:
                    footprints[des] = resolve(c).get("footprint")
                except ValueError as exc:
                    issues.append(str(exc))
    return des_lcsc, issues


def _reader(path):
    text = read_text_auto(path)
    try:
        dialect = csv.Sniffer().sniff(text[:2048], delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in text.partition("\n")[0] else csv.excel
    return csv.DictReader(io.StringIO(text), dialect=dialect)


def _parse_bom(bom_path: Path, footprints=None) -> tuple[dict[str, str], list[str]]:
    des_lcsc: dict[str, str] = {}
    issues: list[str] = []
    reader = _reader(bom_path)
    if reader.fieldnames:
        headers = reader.fieldnames or []
        c_des = _pick_col(headers, ("designator", "designators", "refdes", "reference", "ref", "位号"))
        normalized = [h.strip().casefold() for h in headers if h.strip()]
        if len(normalized) != len(set(normalized)):
            return des_lcsc, [f"{bom_path}:1: duplicate BOM column"]
        c_qty = _pick_col(headers, ("quantity", "qty", "数量"))
        c_fp = next((h for h in headers if h.strip().casefold() in ("footprint", "封装")), None)
        if not c_des:
            issues.append(f"BOM '{bom_path.name}' missing Designator column")
            return des_lcsc, issues
        for row in reader:
            row_idx = reader.line_num
            refs = _split_des(row.get(c_des, ""))
            if not refs or None in row:
                issues.append(f"BOM row {row_idx}: missing designator or extra fields")
            des_list = [d for d in refs if not DNP_SKIP_RE.match(d)]
            try:
                lcsc = supplier_part(row, f"{bom_path}:{row_idx}: {','.join(refs)}")
            except ValueError as exc:
                issues.append(str(exc))
                lcsc = ""
            quantity = (row.get(c_qty) or "").strip()
            if lcsc in catalogue() and "LCSC URL" in headers:
                expected = resolve({"lcsc": lcsc})
                for label, key in {"Footprint": "footprint", **BOM_FIELDS}.items():
                    if row.get(label) != expected[key]:
                        issues.append(f"BOM row {row_idx} {','.join(refs)} {lcsc}: {label} expected {expected[key]}")
            if quantity and (not quantity.isdecimal() or int(quantity) != len(refs)):
                issues.append(f"BOM row {row_idx}: Quantity={quantity} does not match {len(refs)} designators ({','.join(refs)})")
            for d in des_list:
                if d in des_lcsc:
                    issues.append(f"Duplicate designator '{d}' in BOM '{bom_path.name}'")
                des_lcsc[d] = lcsc
                # Older supplier-only BOMs include an empty Footprint column.
                # Their missing values provide no evidence either way. The
                # catalogue export above requires every field, including blanks.
                if footprints is not None and c_fp and (row.get(c_fp) or "").strip():
                    footprints[d] = row[c_fp].strip()
    return des_lcsc, issues


def _parse_pnp(pnp_path: Path) -> tuple[set[str], list[str]]:
    seen: set[str] = set()
    issues: list[str] = []
    reader = _reader(pnp_path)
    if reader.fieldnames:
        headers = reader.fieldnames or []
        c_des = _pick_col(headers, ("designator", "refdes", "reference", "ref", "位号"))
        if not c_des:
            issues.append(f"PnP '{pnp_path.name}' missing Designator column")
            return seen, issues
        for row in reader:
            if not (row.get(c_des) or "").strip() or None in row:
                issues.append(f"PnP row {reader.line_num}: missing designator or extra fields")
            for d in _split_des(row.get(c_des, "")):
                if DNP_SKIP_RE.match(d):
                    continue
                if d in seen:
                    issues.append(f"Duplicate designator '{d}' in PnP '{pnp_path.name}'")
                seen.add(d)
    return seen, issues


def run_cross_audit(
    plan_paths: list[Path],
    bom_path: Path | None,
    pnp_path: Path | None,
    net_path: Path | None,
) -> dict:
    issues: list[str] = []
    sets: dict[str, set[str]] = {}
    sch_map: dict[str, str] = {}
    bom_map: dict[str, str] = {}
    net_map: dict[str, str] = {}
    sch_fp, bom_fp = {}, {}

    if plan_paths:
        sch_map, p_iss = _parse_plans(plan_paths, sch_fp)
        issues.extend(p_iss)
        sets["schematic"] = set(sch_map.keys())
    if bom_path and bom_path.exists():
        bom_map, b_iss = _parse_bom(bom_path, bom_fp)
        issues.extend(b_iss)
        sets["bom"] = set(bom_map.keys())
    if pnp_path and pnp_path.exists():
        pnp_set, c_iss = _parse_pnp(pnp_path)
        issues.extend(c_iss)
        sets["pnp"] = pnp_set
    if net_path and net_path.exists():
        components = parse_protel2(net_path)["components"]
        net_map = {ref.upper(): str(c.get("lcsc") or "").strip().upper()
                   for ref, c in components.items() if not DNP_SKIP_RE.match(ref)}
        sets["netlist"] = set(net_map)
        net_fp = {ref.upper(): c["footprint"] for ref, c in components.items() if c["footprint"]}
    else:
        net_fp = {}
    for ref in sorted(sch_fp.keys() | bom_fp.keys() | net_fp.keys()):
        names = [(source, values[ref]) for source, values in
                 (("schematic", sch_fp), ("BOM", bom_fp), ("netlist", net_fp)) if values.get(ref)]
        if len({fp for _, fp in names}) > 1:
            issues.append(f"Footprint mismatch on {ref}: " + " vs ".join(f"{k}={v!r}" for k, v in names))
    for path in (bom_path, pnp_path, net_path):
        if path and not path.exists():
            issues.append(f"Missing input: {path}")
    for name, refs in sets.items():
        if not refs:
            issues.append(f"No comparable designators in {name}")

    if len(sets) < 2:
        issues.append("Provide at least 2 artifact sources (--plans, --bom, --pnp, --net) for cross-artifact verification")

    # Pairwise designator set consistency
    names = list(sets.keys())
    diffs: list[dict] = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            only_a = sorted(sets[a] - sets[b])
            only_b = sorted(sets[b] - sets[a])
            if only_a:
                issues.append(f"Designators in {a} but missing from {b}: {only_a[:10]}")
            if only_b:
                issues.append(f"Designators in {b} but missing from {a}: {only_b[:10]}")
            if only_a or only_b:
                diffs.append({"pair": f"{a} vs {b}", "onlyInA": only_a, "onlyInB": only_b})

    # Missing supplier IDs are unknown. Compare only explicit IDs, including Protel exports.
    lcsc_mismatches: list[dict] = []
    compared_ids = set()
    maps = [("schematic", sch_map), ("bom", bom_map), ("netlist", net_map)]
    for i, (left, a) in enumerate(maps):
        for right, b in maps[i + 1:]:
            for des in sorted(a.keys() & b.keys()):
                if not a[des] or not b[des]:
                    continue
                if left == "bom" or right == "bom":
                    compared_ids.add(des)
                if a[des] != b[des]:
                    lcsc_mismatches.append({"designator": des, f"{left}Lcsc": a[des], f"{right}Lcsc": b[des]})
                    issues.append(f"LCSC mismatch on {des}: {left}='{a[des]}' vs {right}='{b[des]}'")

    return {
        "passed": len(issues) == 0,
        "sources": {k: len(v) for k, v in sets.items()},
        "diffs": diffs,
        "lcscMismatches": lcsc_mismatches,
        "bomIdsCompared": len(compared_ids),
        "bomIdsUnconfirmed": sorted(bom_map.keys() - compared_ids),
        "issues": issues,
    }


def render_md(res: dict) -> str:
    verdict = "PASS" if res["passed"] else "FAIL"
    lines = [
        "# 4-Way Cross-Artifact Synchronization Self-Check Report",
        "",
        f"- **Status**: **{verdict}**",
        "",
        "| Artifact Source | Unique Designators |",
        "| :--- | ---: |",
    ]
    for src, cnt in res["sources"].items():
        lines.append(f"| `{src}` | {cnt} |")
    if res["issues"]:
        lines.extend(["", "## Synchronization Failures", ""])
        for i in res["issues"]:
            lines.append(f"- **[FAIL]** {i}")
    else:
        lines.extend(["", "## Verdict", "", "- The compared fields agree across the supplied files."])
    if "bom" in res["sources"]:
        lines.append(f"- Checked {res['bomIdsCompared']} BOM supplier IDs against independent records.")
        if res["bomIdsUnconfirmed"]:
            lines.append(f"- No independent supplier ID available for {', '.join(res['bomIdsUnconfirmed'])}.")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="4-way Schematic <-> BOM <-> PnP <-> Netlist consistency self-check")
    ap.add_argument("--plans", nargs="*", default=[], help="Optional sch_plans/*_plan.json files")
    ap.add_argument("--bom", type=Path, help="Optional BOM CSV file")
    ap.add_argument("--pnp", type=Path, help="Optional Pick-and-Place / CPL CSV file")
    ap.add_argument("--net", type=Path, help="Optional Protel 2.0 .net file")
    ap.add_argument("--out-md", type=Path, help="Optional Markdown report output path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        res = run_cross_audit([Path(p) for p in args.plans], args.bom, args.pnp, args.net)
    except (OSError, ValueError, csv.Error) as exc:
        res = {"passed": False, "issues": [str(exc)], "sources": {}, "diffs": [], "lcscMismatches": []}
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_md(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        src_str = ", ".join(f"{k}={v}" for k, v in res["sources"].items())
        print(f"[cross-check] {verdict} | {src_str} | issues={len(res['issues'])}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
