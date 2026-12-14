#!/usr/bin/env python3
"""
jlc_stock_check.py - Fast concurrent real-time JLC SMT stock, Basic/Extended class,
unit price, alternative part search, BOM cost, and ECO BOM-delta verifier.

Usage:
  python jlc_stock_check.py --parts C3001172:1 C5444737:2 C264407:256
  python jlc_stock_check.py --bom PromptBadge_V2_BOM.csv --boards 5 --max-cost 25.0 --strict-stock
  python jlc_stock_check.py --bom after_bom.csv --compare-before before_bom.csv --json
  python jlc_stock_check.py --search "HT16K33A" --limit 6
  python jlc_stock_check.py --search "10k 0402 1%" --basic-only --limit 5
"""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import io
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from gerber_dfm_audit import read_text_auto, supplier_part

JLC_SMT_URL = "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList"


def _col(row: dict, *keys: str) -> str:
    for k in keys:
        if k in row and row[k] is not None:
            return str(row[k]).strip()
    lower_map = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
    for k in keys:
        v = lower_map.get(k.lower())
        if v is not None:
            return str(v).strip()
    return ""


def parse_bom_csv(bom_path: Path) -> list[tuple[str, int, str]]:
    text = read_text_auto(bom_path)
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in sample.partition("\n")[0] else csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect, strict=True)
    headers = [h.strip().casefold() for h in reader.fieldnames or [] if h.strip()]
    if len(headers) != len(set(headers)):
        raise ValueError(f"{bom_path}:1: duplicate BOM column")
    items: list[tuple[str, int, str]] = []
    for row in reader:
        qty_s = _col(row, "Quantity", "Qty", "数量")
        des = _col(row, "Designator", "Designators", "Ref", "Refdes", "Reference", "位号")
        where = f"{bom_path}:{reader.line_num}: {des}"
        if None in row:
            raise ValueError(f"{where}: unexpected extra CSV fields")
        code = supplier_part(row, where)
        if not code and not des:
            continue
        # JLC_BOM.csv carries grouped designators, but no explicit quantity.
        if qty_s:
            if not re.fullmatch(r"\d+(?:\.0+)?", qty_s) or int(qty_s.split(".")[0]) <= 0:
                raise ValueError(f"{where}: invalid quantity {qty_s!r}")
            qty = int(qty_s.split(".")[0])
        else:
            qty = len([ref for ref in re.split(r"[,;\s]+", des) if ref]) or 1
        items.append((code, qty, des))
    if not items:
        raise ValueError(f"{bom_path}: no BOM items")
    return items


def _post_jlc(payload_dict: dict, timeout: float = 12.0, retries: int = 2) -> dict:
    payload = json.dumps(payload_dict).encode("utf-8")
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            JLC_SMT_URL,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(0.8 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def _format_part(m: dict) -> dict:
    prices = m.get("componentPrices") or []
    unit_price = float(prices[0].get("productPrice", 0.0)) if prices else 0.0
    return {
        "code": m.get("componentCode", ""),
        "status": "OK",
        "stock": int(m.get("stockCount") or 0),
        "libraryType": m.get("componentLibraryType") or "unknown",
        "model": m.get("componentModelEn") or "",
        "package": m.get("componentSpecificationEn") or "",
        "brand": m.get("componentBrandEn") or "",
        "unitPriceUsd": unit_price,
    }


def query_jlc_smt(code: str, timeout: float = 10.0) -> dict:
    try:
        data = _post_jlc({"keyword": code, "pageSize": 5, "currentPage": 1}, timeout=timeout)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"code": code, "status": "QUERY_ERROR", "error": str(exc)}

    lst = (((data or {}).get("data") or {}).get("componentPageInfo") or {}).get("list") or []
    match = next((m for m in lst if (m.get("componentCode") or "").upper() == code.upper()), None)
    if not match:
        return {"code": code, "status": "NOT_IN_JLC_SMT", "stock": 0}
    return _format_part(match)


def search_jlc_smt(keyword: str, limit: int = 8, basic_only: bool = False, min_stock: int = 1) -> list[dict]:
    body: dict = {"keyword": keyword, "pageSize": max(limit * 2, 15), "currentPage": 1}
    if basic_only:
        body["componentLibraryType"] = "base"
    data = _post_jlc(body, timeout=12.0)
    lst = (((data or {}).get("data") or {}).get("componentPageInfo") or {}).get("list") or []
    out = []
    for m in lst:
        p = _format_part(m)
        if p["stock"] < min_stock:
            continue
        if basic_only and p["libraryType"] != "base":
            continue
        out.append(p)
        if len(out) >= limit:
            break
    out.sort(key=lambda x: (0 if x["libraryType"] == "base" else 1, -x["stock"]))
    return out


def evaluate_targets(
    targets: list[tuple[str, int, str]],
    boards: int,
    max_cost: float | None,
    strict_stock: bool,
    min_stock_mult: int,
    workers: int,
) -> dict:
    # One stock pool is shared by all footprints/lines using the same component.
    # Accumulate quantities before the stock check and ECO delta calculation.
    totals: dict[str, int] = {}
    refs: dict[str, list[str]] = {}
    for code, qty, des in targets:
        code = code.strip().upper()
        totals[code] = totals.get(code, 0) + qty
        if des:
            refs.setdefault(code, []).append(des)
    valid_codes = sorted(c for c in totals if re.fullmatch(r"C[0-9]+", c) and not c.startswith("C99"))
    cache: dict[str, dict] = {}
    if valid_codes:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(workers, len(valid_codes))) as ex:
            futs = {ex.submit(query_jlc_smt, c): c for c in valid_codes}
            for fut in concurrent.futures.as_completed(futs):
                c = futs[fut]
                cache[c] = fut.result()

    results = []
    failures = []
    warnings = []
    total_cost = 0.0
    basic_codes: set[str] = set()
    extended_codes: set[str] = set()

    for code, qty in totals.items():
        des = ",".join(refs.get(code, ()))
        if code not in cache:
            entry = {"code": code, "qty": qty, "designator": des, "status": "INVALID_LCSC_ID", "stock": 0}
            results.append(entry)
            failures.append(f"Invalid/pseudo LCSC ID '{code}' for {des or 'part'}")
            continue

        info = dict(cache[code])
        info["qty"] = qty
        info["designator"] = des
        needed = qty * boards
        info["needed"] = needed
        if info["status"] != "OK":
            failures.append(f"{code}: {info['status']} ({info.get('error', '')})")
        else:
            line_cost = info["unitPriceUsd"] * qty
            info["lineCostUsd"] = round(line_cost, 4)
            total_cost += line_cost
            if info["libraryType"] == "base":
                basic_codes.add(code)
            else:
                extended_codes.add(code)
            if info["stock"] == 0:
                failures.append(f"{code} ({info['model']}): OUT OF STOCK (0)")
            elif info["stock"] < needed:
                msg = f"{code} ({info['model']}): INSUFFICIENT STOCK ({info['stock']} < needed {needed})"
                if strict_stock:
                    failures.append(msg)
                else:
                    warnings.append(msg)
            elif info["stock"] < needed * min_stock_mult:
                warnings.append(
                    f"{code} ({info['model']}): LOW SAFETY BUFFER ({info['stock']} < {min_stock_mult}x needed {needed})"
                )
        results.append(info)

    total_cost = round(total_cost, 4)
    if max_cost is not None and total_cost > max_cost:
        failures.append(f"BOM cost ${total_cost:.2f} exceeds budget ${max_cost:.2f}")

    return {
        "ok": len(failures) == 0,
        "boards": boards,
        "sourceRows": len(targets),
        "lineItems": len(results),
        "basicPartTypes": len(basic_codes),
        "extendedPartTypes": len(extended_codes),
        "singleBoardBomUsd": total_cost,
        "estimatedExtendedFeeUsd": round(len(extended_codes) * 3.0, 2),
        "failures": failures,
        "warnings": warnings,
        "items": results,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify real-time JLC SMT stock, alternatives, and BOM cost")
    ap.add_argument("--parts", nargs="*", help="List of LCSC_CODE[:QTY], e.g. C3001172:1 C25744:5")
    ap.add_argument("--bom", type=Path, help="Path to EasyEDA BOM CSV file")
    ap.add_argument("--compare-before", type=Path, help="Pre-ECO BOM CSV to compute cost & part delta")
    ap.add_argument("--search", type=str, help="Search JLC SMT catalog for in-stock parts/alternatives")
    ap.add_argument("--basic-only", action="store_true", help="With --search, return JLC Basic parts only")
    ap.add_argument("--limit", type=int, default=8, help="With --search, max results")
    ap.add_argument("--boards", type=int, default=1, help="Number of boards to check stock against")
    ap.add_argument("--max-cost", type=float, default=None, help="Max allowed single-board BOM cost (USD)")
    ap.add_argument("--strict-stock", action="store_true", help="Fail (exit 1) whenever stock < qty * boards")
    ap.add_argument("--min-stock-mult", type=int, default=5, help="Warn when stock < mult * needed (default 5)")
    ap.add_argument("--workers", type=int, default=6, help="Concurrent HTTP query workers (default 6)")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    if args.search:
        try:
            hits = search_jlc_smt(args.search, limit=args.limit, basic_only=args.basic_only)
        except Exception as exc:
            print(json.dumps({"ok": False, "error": str(exc)}) if args.json else f"[FAIL] Search error: {exc}")
            return 1
        out = {"ok": len(hits) > 0, "keyword": args.search, "basicOnly": args.basic_only, "results": hits}
        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            print(f"JLC SMT Search: '{args.search}' (basic_only={args.basic_only}) -> {len(hits)} in-stock hit(s)")
            print(f"{'Code':<10} {'Stock':>10} {'Type':<7} {'Unit$':>7}  Model / Package")
            print("-" * 76)
            for h in hits:
                print(f"{h['code']:<10} {h['stock']:>10} {h['libraryType']:<7} {h['unitPriceUsd']:>7.4f}  {h['model']} ({h['package']})")
        return 0 if hits else 1

    try:
        if args.boards < 1 or args.workers < 1 or args.min_stock_mult < 0:
            raise ValueError("Expected positive boards and workers, and a nonnegative stock multiplier")
        targets = parse_bom_csv(args.bom) if args.bom else []
        before_targets = parse_bom_csv(args.compare_before) if args.compare_before else []
        for part in args.parts or []:
            code, sep, count = part.partition(":")
            qty = int(count) if sep else 1
            if qty <= 0:
                raise ValueError(f"{part}: expected a positive part quantity")
            targets.append((code.strip(), qty, ""))
    except (OSError, ValueError, csv.Error) as exc:
        print(json.dumps({"ok": False, "failures": [str(exc)]}) if args.json else f"[FAIL] {exc}")
        return 1
    if not targets:
        ap.error("Provide --parts, --bom, or --search")

    report = evaluate_targets(
        targets,
        boards=args.boards,
        max_cost=args.max_cost,
        strict_stock=args.strict_stock,
        min_stock_mult=args.min_stock_mult,
        workers=args.workers,
    )

    if args.compare_before:
        before_rep = evaluate_targets(
            before_targets,
            boards=args.boards,
            max_cost=None,
            strict_stock=False,
            min_stock_mult=args.min_stock_mult,
            workers=args.workers,
        )
        b_map = {r["code"].upper(): r["qty"] for r in before_rep["items"] if r.get("code")}
        a_map = {r["code"].upper(): r["qty"] for r in report["items"] if r.get("code")}
        report["ecoBomDelta"] = {
            "beforeBomUsd": before_rep["singleBoardBomUsd"],
            "afterBomUsd": report["singleBoardBomUsd"],
            "deltaBomUsd": round(report["singleBoardBomUsd"] - before_rep["singleBoardBomUsd"], 4),
            "beforeExtendedFeeUsd": before_rep["estimatedExtendedFeeUsd"],
            "afterExtendedFeeUsd": report["estimatedExtendedFeeUsd"],
            "deltaExtendedFeeUsd": round(report["estimatedExtendedFeeUsd"] - before_rep["estimatedExtendedFeeUsd"], 2),
            "addedCodes": sorted(set(a_map) - set(b_map)),
            "removedCodes": sorted(set(b_map) - set(a_map)),
            "qtyChangedCodes": {k: {"before": b_map[k], "after": a_map[k]} for k in sorted(set(a_map) & set(b_map)) if b_map[k] != a_map[k]},
        }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"{'Code':<10} {'Qty':>4} {'Stock':>10} {'Type':<7} {'Unit$':>7} {'Line$':>7}  Model / Package")
        print("-" * 78)
        for r in report["items"]:
            print(
                f"{r.get('code',''):<10} {r.get('qty',0):>4} {r.get('stock',0):>10} "
                f"{r.get('libraryType', r.get('status','')):<7} {r.get('unitPriceUsd',0):>7.4f} "
                f"{r.get('lineCostUsd',0):>7.4f}  {r.get('model','')} ({r.get('package','')})"
            )
        print("-" * 78)
        print(
            f"Single-board BOM: ${report['singleBoardBomUsd']:.2f} | Basic: {report['basicPartTypes']} | "
            f"Extended: {report['extendedPartTypes']} (feeder fee ~${report['estimatedExtendedFeeUsd']:.0f})"
        )
        if "ecoBomDelta" in report:
            d = report["ecoBomDelta"]
            print(
                f"ECO BOM Delta: ${d['beforeBomUsd']:.2f} -> ${d['afterBomUsd']:.2f} ({d['deltaBomUsd']:+.2f}) | "
                f"ExtFee {d['deltaExtendedFeeUsd']:+.0f} | +Codes: {d['addedCodes']} | -Codes: {d['removedCodes']}"
            )
        for w in report["warnings"]:
            print(f"[WARN] {w}")
        for f in report["failures"]:
            print(f"[FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
