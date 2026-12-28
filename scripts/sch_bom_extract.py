#!/usr/bin/env python3
"""
sch_bom_extract.py - Pre-EDA schematic BOM extractor & reference-designator hygiene auditor.

Reads one or more `sch_page_plan.json` blueprints BEFORE invoking `lceda-pro` to:
  1. Audit reference-designator hygiene across all sheets:
     - Duplicate designators across pages (FAIL)
     - Invalid / missing / pseudo (`C99*`) LCSC C-numbers (FAIL)
     - Non-standard IEEE/IEC designator prefixes (WARN)
     - Contiguous numbering gaps per prefix, e.g. R1, R2, R5 missing R3..R4 (WARN)
  2. Emit a grouped, `jlc_stock_check.py`- & `bom_optimizer.py`-ready CSV BOM (`--out-bom pre_bom.csv`)
     so live JLC SMT stock, Basic/Extended feeder fees, and BOM cost can be verified BEFORE
     drawing a single symbol in EasyEDA Pro.

Usage:
  python scripts/sch_bom_extract.py --plans P1_plan.json P2_plan.json --out-bom pre_bom.csv [--json]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

from draft_support.catalogue import BOM_FIELDS, resolve, valid_code

VALID_PREFIXES = {
    "R", "C", "L", "D", "LED", "U", "Q", "J", "F", "FB", "Y", "SW",
    "K", "BZ", "TP", "H", "M", "T", "RV", "TVS", "ESD", "ANT", "BAT", "BT", "CN", "X",
}
REF_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


def _nat_key(des: str) -> tuple[str, int, str]:
    m = REF_RE.match(des)
    if m:
        return (m.group(1).upper(), int(m.group(2)), des)
    return (des.upper(), 0, des)


def extract_and_audit(plans: list[tuple[str, dict]]) -> tuple[dict, list[dict]]:
    failures: list[str] = []
    warnings: list[str] = []

    seen_des: dict[str, list[str]] = {}
    prefix_nums: dict[str, list[int]] = {}
    by_lcsc: dict[str, dict] = {}
    page_counts: dict[str, int] = {}
    total_parts = 0

    for src_name, plan in plans:
        pname = str(plan.get("pageName") or Path(src_name).stem)
        comps = plan.get("components") or []
        page_counts[pname] = len(comps)
        for c in comps:
            total_parts += 1
            des = str(c.get("designator") or "").strip()
            lcsc = str(c.get("lcsc") or "").strip().upper()
            if not des:
                failures.append(f"[{pname}] Component missing designator: {c}")
                continue
            seen_des.setdefault(des, []).append(pname)

            m = REF_RE.match(des)
            if not m:
                warnings.append(f"[{pname}] Non-standard designator format '{des}' (expected PREFIX+NUMBER)")
            else:
                pref, num = m.group(1).upper(), int(m.group(2))
                if pref not in VALID_PREFIXES:
                    warnings.append(f"[{pname}] Non-standard IEEE/IEC prefix '{pref}' on '{des}'")
                prefix_nums.setdefault(pref, []).append(num)

            if not valid_code(lcsc):
                failures.append(f"[{pname}] Component '{des}' has invalid/pseudo LCSC ID '{lcsc}'")
            try:
                identity = resolve(c)
            except ValueError as exc:
                failures.append(f"[{pname}] {exc}")
                continue
            if not identity.get("lcscUrl") or not identity.get("footprint"):
                warnings.append(f"[{pname}] {des} {lcsc}: verify LCSC product and footprint before placement")
            fields = {"Footprint": identity.get("footprint", ""),
                      **{label: identity.get(key, "") for label, key in BOM_FIELDS.items()}}

            grp = by_lcsc.setdefault(lcsc, {
                "lcsc": lcsc,
                "designators": [],
                "sheets": set(),
                "comment": str(c.get("comment") or c.get("value") or identity.get("mpn") or lcsc),
                "fields": fields,
            })
            if grp["fields"] != fields:
                failures.append(f"[{pname}] {des} {lcsc}: different product or footprint for the same LCSC code")
            grp["designators"].append(des)
            grp["sheets"].add(pname)

    # Duplicate designators
    for des, pgs in sorted(seen_des.items()):
        if len(pgs) > 1:
            failures.append(f"Duplicate designator '{des}' across sheets: {pgs}")

    # Numbering gap check per prefix
    for pref, nums in sorted(prefix_nums.items()):
        uniq = sorted(set(nums))
        if not uniq:
            continue
        expected = list(range(1, max(uniq) + 1))
        missing = [n for n in expected if n not in set(uniq)]
        if missing:
            sample = ", ".join(f"{pref}{n}" for n in missing[:6])
            more = f" (+{len(missing) - 6} more)" if len(missing) > 6 else ""
            warnings.append(f"Designator numbering gap in '{pref}*': missing {sample}{more}")

    rows: list[dict] = []
    for lcsc, grp in sorted(by_lcsc.items(), key=lambda kv: (-len(kv[1]["designators"]), kv[0])):
        des_sorted = sorted(grp["designators"], key=_nat_key)
        rows.append({
            "Designator": ",".join(des_sorted),
            "Comment": grp["comment"],
            **grp["fields"],
            "LCSC Part #": lcsc,
            "Quantity": len(des_sorted),
            "Sheets": ",".join(sorted(grp["sheets"])),
        })

    report = {
        "ok": len(failures) == 0,
        "pageCount": len(plans),
        "totalComponents": total_parts,
        "uniqueLcscParts": len(rows),
        "componentsPerPage": page_counts,
        "warnings": warnings,
        "failures": failures,
    }
    return report, rows


def render_bom(rows: list[dict]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=["Designator", "Comment", "Footprint", "LCSC Part #",
                                                "Quantity", "Sheets", *BOM_FIELDS])
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def main() -> int:
    ap = argparse.ArgumentParser(description="Pre-EDA schematic BOM extractor & refdes hygiene auditor")
    ap.add_argument("--plans", nargs="+", type=Path, required=True, help="One or more sch_page_plan.json files")
    ap.add_argument("--out-bom", type=Path, help="Optional output CSV path ready for jlc_stock_check.py / bom_optimizer.py")
    ap.add_argument("--strict-warnings", action="store_true", help="Treat refdes warnings (e.g. numbering gaps) as failures")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    loaded = [(p.name, json.loads(p.read_text(encoding="utf-8-sig"))) for p in args.plans]
    report, rows = extract_and_audit(loaded)
    if args.strict_warnings and report["warnings"]:
        report["failures"].extend([f"[STRICT] {w}" for w in report["warnings"]])
        report["ok"] = False

    if args.out_bom and report["ok"]:
        args.out_bom.parent.mkdir(parents=True, exist_ok=True)
        args.out_bom.write_bytes(render_bom(rows))

    if args.json:
        print(json.dumps({**report, "bomRows": rows}, ensure_ascii=False, indent=2))
    else:
        print(
            f"Pre-EDA Schematic BOM Audit: {report['pageCount']} pages, "
            f"{report['totalComponents']} total parts, {report['uniqueLcscParts']} unique LCSC SKUs"
        )
        for pg, cnt in report["componentsPerPage"].items():
            print(f"  [PAGE] {pg}: {cnt} parts")
        if args.out_bom and report["ok"]:
            print(f"  [BOM]  Wrote {len(rows)} grouped BOM lines -> {args.out_bom}")
        for w in report["warnings"]:
            print(f"  [WARN] {w}")
        for f in report["failures"]:
            print(f"  [FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
