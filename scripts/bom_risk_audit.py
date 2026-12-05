#!/usr/bin/env python3
"""
bom_risk_audit.py - Supply-chain concentration, assembly package DFA & THT-surcharge risk auditor.

Analyzes a BOM CSV (`--bom`, optionally paired with live `jlc_stock_check.py --json` output via
`--stock-json`) to surface real production & assembly risks BEFORE committing to a batch run:
  1. Assembly Package Risk Classifier:
     - `BGA` / `LGA` / `WLCSP` / `0201` -> Factory SMT + X-Ray / fine-stencil mandatory
     - `QFN` / `DFN` / `LQFP` / `0402`  -> Reflow oven / stencil recommended
     - `THT` / `HDR` / `DIP` / `2.54mm` -> Mixed THT+SMT manual wave/hand-solder surcharge alert
  2. Supply-Chain Stock & Concentration Risk (when `--stock-json` provided):
     - Low stock-margin ratio (`stock < boards * qty * 5`) -> HIGH risk
     - Cost dominance (single SKU > 45% of single-board BOM) -> concentration advisory
     - Extended-part feeder-fee burden (`extended_count * $3` vs batch size)
  3. Computes a 0-100 Supply-Chain & Assembly Readiness Score + optional Markdown report (`--write-md`)

Usage:
  python scripts/bom_risk_audit.py --bom pre_eda_bom.csv [--stock-json stock.json] --boards 50 [--write-md BOM_RISK.md] [--json]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jlc_stock_check import read_text_auto  # noqa: E402

HARD_SMT_RE = re.compile(r"\b(BGA|WLCSP|CSP|LGA|0201|01005)\b", re.I)
REFLOW_RE = re.compile(r"\b(QFN|DFN|LQFP|TQFP|ESOP|WROOM|0402|TYPE-?C|USB-?C|SMD3225)\b", re.I)
THT_RE = re.compile(r"\b(THT|DIP|TH\b|2\.54|HDR|PINHEADER|SCREW|JST-?PH|PLUG-?IN)\b", re.I)


def _col(row: dict, *keys: str) -> str:
    for k in keys:
        if k in row and row[k] is not None:
            return str(row[k]).strip()
    lmap = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
    for k in keys:
        if k.lower() in lmap and lmap[k.lower()] is not None:
            return str(lmap[k.lower()]).strip()
    return ""


def load_bom_rows(bom_path: Path) -> list[dict]:
    text = read_text_auto(bom_path)
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in sample.splitlines()[0] else csv.excel
    rows = []
    for row in csv.DictReader(io.StringIO(text), dialect=dialect):
        lcsc = _col(row, "LCSC Part #", "Supplier Part", "LCSC", "LCSC Part", "供应商编号").upper()
        des = _col(row, "Designator", "Ref", "位号")
        fp = _col(row, "Footprint", "Package", "封装")
        comment = _col(row, "Comment", "Value", "Name", "名称")
        qty_s = _col(row, "Quantity", "Qty", "数量") or "1"
        if not lcsc and not des:
            continue
        try:
            qty = max(1, int(float(qty_s)))
        except ValueError:
            qty = 1
        rows.append({"lcsc": lcsc, "designator": des, "footprint": fp, "comment": comment, "qty": qty})
    return rows


def audit_bom_risk(bom_rows: list[dict], stock_data: dict | None = None, boards: int = 50) -> dict:
    stock_map: dict[str, dict] = {}
    if stock_data:
        for p in (stock_data.get("parts") or []):
            code = str(p.get("code") or p.get("lcsc") or "").upper()
            if code:
                stock_map[code] = p

    score = 100
    failures: list[str] = []
    warnings: list[str] = []
    hard_smt: list[str] = []
    reflow_parts: list[str] = []
    tht_parts: list[str] = []
    low_stock: list[str] = []
    missing_lcsc: list[str] = []

    extended_skus = 0
    total_bom_usd = 0.0
    sku_costs: list[tuple[str, float]] = []

    for r in bom_rows:
        lcsc = r["lcsc"]
        des = r["designator"]
        s_info = stock_map.get(lcsc, {})
        pkg_blob = " ".join([r["footprint"], r["comment"], str(s_info.get("package", "")), str(s_info.get("model", ""))])

        if not lcsc or not lcsc.startswith("C") or lcsc.startswith("C99"):
            missing_lcsc.append(f"{des}({lcsc or 'MISSING'})")
            score -= 12

        if HARD_SMT_RE.search(pkg_blob):
            hard_smt.append(f"{des}({lcsc})")
        elif REFLOW_RE.search(pkg_blob):
            reflow_parts.append(f"{des}({lcsc})")
        if THT_RE.search(pkg_blob):
            tht_parts.append(f"{des}({lcsc})")

        if s_info:
            stk = int(s_info.get("stock") or 0)
            req = r["qty"] * boards
            ltype = str(s_info.get("libraryType") or "").lower()
            unit_p = float(s_info.get("unitPriceUsd") or 0.0)
            line_usd = unit_p * r["qty"]
            total_bom_usd += line_usd
            sku_costs.append((lcsc, line_usd))
            if ltype != "base":
                extended_skus += 1
            if stk < req:
                failures.append(f"Insufficient stock for {boards} boards: {lcsc} ({des}) has {stk} < needed {req}")
                score -= 20
            elif stk < req * 5:
                low_stock.append(f"{lcsc}({stk} vs {req*5} 5x buffer)")
                score -= 5

    if missing_lcsc:
        failures.append(f"Missing or pseudo LCSC part ID(s): {missing_lcsc[:10]}")
    if hard_smt:
        warnings.append(f"Fine-pitch/blind-joint package(s) require factory SMT + X-ray/precision stencil: {hard_smt[:8]}")
        score -= 5
    if tht_parts and (reflow_parts or hard_smt):
        warnings.append(
            f"Mixed THT + SMD assembly detected ({len(tht_parts)} THT line(s): {tht_parts[:6]}) — adds manual/wave solder cost"
        )
        score -= 5
    if low_stock:
        warnings.append(f"Low 5x production buffer stock for {boards}-board batch: {low_stock[:8]}")
    if total_bom_usd > 0:
        for code, lcost in sku_costs:
            share = lcost / total_bom_usd * 100.0
            if share > 55.0:
                warnings.append(f"Cost concentration: single SKU {code} accounts for {share:.1f}% of BOM cost (qualify 2nd source)")
                score -= 4
    if extended_skus > 8:
        warnings.append(f"{extended_skus} Extended JLCPCB SKUs (~${extended_skus*3} feeder setup fees) — consolidate passives to Basic")
        score -= 4

    score = max(0, min(100, score))
    grade = "A" if score >= 90 else ("B" if score >= 80 else ("C" if score >= 70 else ("D" if score >= 55 else "F")))

    return {
        "ok": len(failures) == 0,
        "boards": boards,
        "uniqueSkus": len(bom_rows),
        "riskScore": score,
        "grade": grade,
        "hardSmtCount": len(hard_smt),
        "reflowCount": len(reflow_parts),
        "thtCount": len(tht_parts),
        "extendedSkus": extended_skus,
        "singleBoardBomUsd": round(total_bom_usd, 3) if total_bom_usd > 0 else None,
        "warnings": warnings,
        "failures": failures,
    }


def render_md(rep: dict, bom_name: str) -> str:
    lines = [
        f"# BOM Supply-Chain & Assembly Risk Audit — {bom_name}",
        "",
        f"- **Readiness Score**: **{rep['riskScore']}/100 (Grade {rep['grade']})**",
        f"- **Batch Target**: {rep['boards']} boards | **Unique SKUs**: {rep['uniqueSkus']}",
        f"- **Assembly Mix**: Hard-SMT/BGA/LGA={rep['hardSmtCount']}, Reflow/QFN/0402={rep['reflowCount']}, THT={rep['thtCount']}",
        f"- **Result**: {'PASS' if rep['ok'] else 'FAIL'}",
        "",
    ]
    if rep["failures"]:
        lines.extend(["## Critical Blockers", "", *[f"- [FAIL] {f}" for f in rep["failures"]], ""])
    if rep["warnings"]:
        lines.extend(["## Risk Advisories & Mitigations", "", *[f"- [WARN] {w}" for w in rep["warnings"]], ""])
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="BOM supply-chain, package-DFA & THT-surcharge risk auditor")
    ap.add_argument("--bom", type=Path, required=True, help="BOM CSV file")
    ap.add_argument("--stock-json", type=Path, help="Optional JSON output from jlc_stock_check.py --json")
    ap.add_argument("--boards", type=int, default=50, help="Target production batch quantity (default 50)")
    ap.add_argument("--write-md", type=Path, help="Optional Markdown risk report output path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    bom_rows = load_bom_rows(args.bom)
    stock_data = json.loads(args.stock_json.read_text(encoding="utf-8-sig")) if args.stock_json else None
    rep = audit_bom_risk(bom_rows, stock_data=stock_data, boards=args.boards)

    if args.write_md:
        args.write_md.parent.mkdir(parents=True, exist_ok=True)
        args.write_text = args.write_md.write_text(render_md(rep, args.bom.name), encoding="utf-8")

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(
            f"BOM Supply-Chain & Assembly Risk ({args.bom.name}, {args.boards} pcs): "
            f"Score={rep['riskScore']}/100 ({rep['grade']}) | SKUs={rep['uniqueSkus']} | THT={rep['thtCount']}"
        )
        for w in rep["warnings"]:
            print(f"  [WARN] {w}")
        for f in rep["failures"]:
            print(f"  [FAIL] {f}")
        print(f"RESULT: {'PASS' if rep['ok'] else 'FAIL'}")

    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
