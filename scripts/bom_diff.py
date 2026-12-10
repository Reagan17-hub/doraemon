#!/usr/bin/env python3
"""
bom_diff.py - Hardware BOM Revision Diff & Multi-Board Procurement Order Consolidator (`eda_skill.py bom-diff`).

Two production supply-chain modes:
  1. `diff` : Compares `before.csv` vs `after.csv` BOMs at both SKU (LCSC/Value) and Designator level:
              - Added / Removed / Quantity-Changed SKUs
              - Designator-level LCSC or Value substitutions (critical for Mode B ECO reviews)
              - Emits structured JSON + `BOM_DIFF_REPORT.md`
  2. `merge`: Consolidates multiple board BOMs into one unified LCSC/supplier purchase order with
              configurable `--boards` multiplier and SMT pick-and-place feeder attrition buffer
              (e.g. `+5%` and minimum `+5 pcs` spare tape on passives `R*`/`C*`).

Usage:
  python scripts/bom_diff.py diff --before V1_BOM.csv --after V2_BOM.csv --out-md BOM_DIFF_REPORT.md
  python scripts/bom_diff.py merge --boms main_bom.csv sub_bom.csv --boards 10 --attrition 0.05 --out merged_order.csv
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jlc_stock_check import read_text_auto  # noqa: E402


def _read_bom_rows(path: Path) -> list[dict]:
    text = read_text_auto(path)
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel
    out = []
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    headers = {name.strip().lower() for name in reader.fieldnames or []}
    identity_columns = {"designator", "designators", "ref", "lcsc", "lcsc part", "lcsc part #",
                        "supplier part", "comment", "value", "name", "mpn"}
    if headers.isdisjoint(identity_columns):
        raise ValueError(f"{path}: missing a component column such as Designator, LCSC Part #, or Value")
    for row in reader:
        if None in row:
            raise ValueError(f"{path}:{reader.line_num}: extra CSV fields; check delimiters and quoting")
        norm = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        if not any(norm.values()):
            continue
        des_s = norm.get("designator") or norm.get("designators") or norm.get("ref") or ""
        des_list = sorted(d.strip() for d in re.split(r"[,\s;]+", des_s) if d.strip())
        qty_s = norm.get("quantity") or norm.get("qty") or ""
        if qty_s and not qty_s.isdecimal():
            raise ValueError(f"{path}:{reader.line_num}: invalid quantity {qty_s!r}")
        qty = int(qty_s) if qty_s else max(1, len(des_list))
        lcsc = (norm.get("lcsc") or norm.get("lcsc part") or norm.get("lcsc part #") or norm.get("supplier part") or "").upper()
        comment = norm.get("comment") or norm.get("value") or norm.get("name") or norm.get("mpn") or ""
        fp = norm.get("footprint") or norm.get("package") or ""
        if des_list or lcsc or comment:
            key = lcsc if lcsc else f"{comment}|{fp}".upper()
            out.append({
                "key": key,
                "lcsc": lcsc,
                "comment": comment,
                "footprint": fp,
                "qty": qty,
                "designators": des_list,
            })
        else:
            raise ValueError(f"{path}:{reader.line_num}: missing component identity")
    return out


def diff_boms(before_path: Path, after_path: Path) -> dict:
    b_rows = _read_bom_rows(before_path)
    a_rows = _read_bom_rows(after_path)

    def _agg(rows: list[dict]) -> tuple[dict[str, dict], dict[str, dict]]:
        by_sku: dict[str, dict] = {}
        by_des: dict[str, dict] = {}
        for r in rows:
            k = r["key"]
            if k not in by_sku:
                by_sku[k] = {**r, "designators": list(r["designators"])}
            else:
                by_sku[k]["qty"] += r["qty"]
                by_sku[k]["designators"] = sorted(set(by_sku[k]["designators"] + r["designators"]))
            for d in r["designators"]:
                by_des[d] = {"lcsc": r["lcsc"], "comment": r["comment"], "footprint": r["footprint"], "key": k}
        return by_sku, by_des

    b_sku, b_des = _agg(b_rows)
    a_sku, a_des = _agg(a_rows)

    added_skus = [a_sku[k] for k in sorted(a_sku.keys() - b_sku.keys())]
    removed_skus = [b_sku[k] for k in sorted(b_sku.keys() - a_sku.keys())]
    qty_changed = []
    for k in sorted(a_sku.keys() & b_sku.keys()):
        if a_sku[k]["qty"] != b_sku[k]["qty"]:
            qty_changed.append({
                "key": k,
                "lcsc": a_sku[k]["lcsc"],
                "comment": a_sku[k]["comment"],
                "beforeQty": b_sku[k]["qty"],
                "afterQty": a_sku[k]["qty"],
                "deltaQty": a_sku[k]["qty"] - b_sku[k]["qty"],
            })

    des_substituted = []
    for d in sorted(a_des.keys() & b_des.keys()):
        if a_des[d]["key"] != b_des[d]["key"]:
            des_substituted.append({
                "designator": d,
                "before": f"{b_des[d]['comment']} ({b_des[d]['lcsc'] or '-'})",
                "after": f"{a_des[d]['comment']} ({a_des[d]['lcsc'] or '-'})",
            })

    added_des = sorted(a_des.keys() - b_des.keys())
    removed_des = sorted(b_des.keys() - a_des.keys())

    return {
        "ok": True,
        "beforeFile": before_path.name,
        "afterFile": after_path.name,
        "summary": {
            "beforeSkus": len(b_sku),
            "afterSkus": len(a_sku),
            "beforeTotalQty": sum(r["qty"] for r in b_sku.values()),
            "afterTotalQty": sum(r["qty"] for r in a_sku.values()),
            "addedSkuCount": len(added_skus),
            "removedSkuCount": len(removed_skus),
            "qtyChangedCount": len(qty_changed),
            "designatorSubstitutions": len(des_substituted),
            "addedDesignators": len(added_des),
            "removedDesignators": len(removed_des),
            "identical": not (added_skus or removed_skus or qty_changed or des_substituted or added_des or removed_des),
        },
        "addedSkus": added_skus,
        "removedSkus": removed_skus,
        "qtyChanged": qty_changed,
        "designatorSubstitutions": des_substituted,
        "addedDesignators": added_des,
        "removedDesignators": removed_des,
    }


def render_diff_md(d: dict) -> str:
    s = d["summary"]
    lines = [
        f"# BOM Revision Diff Report — `{d['beforeFile']}` -> `{d['afterFile']}`",
        "",
        f"- **SKU Count**: `{s['beforeSkus']}` -> `{s['afterSkus']}` (`+{s['addedSkuCount']}` added, `-{s['removedSkuCount']}` removed, `{s['qtyChangedCount']}` qty changed)",
        f"- **Total Placements**: `{s['beforeTotalQty']}` -> `{s['afterTotalQty']}`",
        f"- **Designator Substitutions**: `{s['designatorSubstitutions']}` | Added Refs: `{s['addedDesignators']}` | Removed Refs: `{s['removedDesignators']}`",
        "",
    ]
    if d["addedSkus"]:
        lines.extend(["## Added SKUs", "", "| LCSC | Comment | Footprint | Qty | Designators |", "| --- | --- | --- | ---: | --- |"])
        for x in d["addedSkus"]:
            lines.append(f"| `{x['lcsc'] or '-'}` | {x['comment']} | {x['footprint']} | +{x['qty']} | {', '.join(x['designators'])} |")
        lines.append("")
    if d["removedSkus"]:
        lines.extend(["## Removed SKUs", "", "| LCSC | Comment | Footprint | Qty | Designators |", "| --- | --- | --- | ---: | --- |"])
        for x in d["removedSkus"]:
            lines.append(f"| `{x['lcsc'] or '-'}` | {x['comment']} | {x['footprint']} | -{x['qty']} | {', '.join(x['designators'])} |")
        lines.append("")
    if d["qtyChanged"]:
        lines.extend(["## Quantity Changes", "", "| LCSC | Comment | Before | After | Delta |", "| --- | --- | ---: | ---: | ---: |"])
        for x in d["qtyChanged"]:
            lines.append(f"| `{x['lcsc'] or '-'}` | {x['comment']} | {x['beforeQty']} | {x['afterQty']} | {x['deltaQty']:+d} |")
        lines.append("")
    if d["designatorSubstitutions"]:
        lines.extend(["## Designator Part Substitutions", "", "| Designator | Before | After |", "| --- | --- | --- |"])
        for x in d["designatorSubstitutions"]:
            lines.append(f"| `{x['designator']}` | {x['before']} | {x['after']} |")
        lines.append("")
    for label, refs in (("Added designators", d["addedDesignators"]), ("Removed designators", d["removedDesignators"])):
        if refs:
            lines.append(f"- **{label}**: " + ", ".join(f"`{ref}`" for ref in refs))
    if s["identical"]:
        lines.append("> **IDENTICAL**: Zero SKU, quantity, or designator differences detected.\n")
    return "\n".join(lines)


def merge_boms(bom_paths: list[Path], boards: int = 1, attrition: float = 0.05) -> dict:
    merged: dict[str, dict] = {}
    raw_sku_sum = 0
    for bp in bom_paths:
        rows = _read_bom_rows(bp)
        raw_sku_sum += len(rows)
        for r in rows:
            k = r["key"]
            if k not in merged:
                merged[k] = {
                    "key": k,
                    "lcsc": r["lcsc"],
                    "comment": r["comment"],
                    "footprint": r["footprint"],
                    "netQtyPerSet": 0,
                    "sources": defaultdict(int),
                    "isPassive": bool(r["designators"] and re.match(r"^(R|C)\d+", r["designators"][0].upper())),
                }
            merged[k]["netQtyPerSet"] += r["qty"]
            merged[k]["sources"][bp.name] += r["qty"]

    items = []
    for k in sorted(merged.keys()):
        m = merged[k]
        net_total = m["netQtyPerSet"] * boards
        extra = int(math.ceil(net_total * attrition))
        if m["isPassive"]:
            extra = max(extra, 5)
        order_qty = net_total + extra
        items.append({
            "lcsc": m["lcsc"],
            "comment": m["comment"],
            "footprint": m["footprint"],
            "netQty": net_total,
            "attritionSpare": extra,
            "orderQty": order_qty,
            "sources": dict(m["sources"]),
        })

    return {
        "ok": True,
        "boardsPerBom": boards,
        "attritionRatio": attrition,
        "inputBomCount": len(bom_paths),
        "rawSkuLines": raw_sku_sum,
        "consolidatedSkus": len(items),
        "skusDeduplicated": max(0, raw_sku_sum - len(items)),
        "totalOrderUnits": sum(i["orderQty"] for i in items),
        "items": items,
    }


def write_merged_csv(res: dict, out_csv: Path) -> None:
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["LCSC Part #", "Comment", "Footprint", "Net_Qty", "Attrition_Spare", "Order_Qty", "Source_Boards"])
        for it in res["items"]:
            src = "; ".join(f"{k}:{v}" for k, v in it["sources"].items())
            w.writerow([it["lcsc"], it["comment"], it["footprint"], it["netQty"], it["attritionSpare"], it["orderQty"], src])


def main() -> int:
    ap = argparse.ArgumentParser(description="BOM revision diff & multi-board procurement order consolidator.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pd = sub.add_parser("diff", help="Diff two BOM CSV files (V1 vs V2 ECO).")
    pd.add_argument("--before", type=Path, required=True)
    pd.add_argument("--after", type=Path, required=True)
    pd.add_argument("--out-md", type=Path, help="Optional Markdown diff report path")
    pd.add_argument("--json", action="store_true")

    pm = sub.add_parser("merge", help="Consolidate multiple board BOMs into one procurement CSV with SMT attrition.")
    pm.add_argument("--boms", type=Path, nargs="+", required=True)
    pm.add_argument("--boards", type=int, default=10, help="Board sets to build (default: 10)")
    pm.add_argument("--attrition", type=float, default=0.05, help="SMT attrition buffer ratio (default: 0.05)")
    pm.add_argument("--out", type=Path, help="Output consolidated CSV path")
    pm.add_argument("--json", action="store_true")

    args = ap.parse_args()
    try:
        if args.cmd == "diff":
            res = diff_boms(args.before, args.after)
        else:
            res = merge_boms(args.boms, args.boards, args.attrition)
    except (ValueError, OSError, csv.Error) as error:
        if args.json:
            print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        else:
            print(f"[BOM] {error}", file=sys.stderr)
        return 2

    if args.cmd == "diff":
        if args.out_md:
            args.out_md.parent.mkdir(parents=True, exist_ok=True)
            args.out_md.write_text(render_diff_md(res), encoding="utf-8")
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            s = res["summary"]
            print(
                f"[BOM-DIFF] {res['beforeFile']} -> {res['afterFile']} | "
                f"SKUs {s['beforeSkus']}->{s['afterSkus']} (+{s['addedSkuCount']}/-{s['removedSkuCount']}/~{s['qtyChangedCount']}) | "
                f"Substitutions={s['designatorSubstitutions']}"
            )
        return 0

    if args.out:
        write_merged_csv(res, args.out)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[BOM-MERGE] Merged {res['inputBomCount']} BOMs x {res['boardsPerBom']} sets -> "
            f"{res['consolidatedSkus']} unique SKUs (deduped {res['skusDeduplicated']}), {res['totalOrderUnits']} total pcs"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
