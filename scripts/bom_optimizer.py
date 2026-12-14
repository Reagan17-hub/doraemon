#!/usr/bin/env python3
"""
bom_optimizer.py - BOM cost-at-scale analyzer, JLC extended feeder-fee savings advisor,
and supply-chain risk / alternative part recommender.

Capabilities:
  - Evaluates a BOM CSV (or pre-queried `jlc_stock_check.py --json` file)
  - Computes landed per-board SMT cost curve across quantities (1, 5, 10, 50, 100 boards),
    including amortized $3/type extended-part feeder fees
  - Ranks top BOM cost drivers & top extended-fee optimization candidates
  - Flags supply-chain risks (low stock, zero stock, high-qty extended passives)
  - With `--find-alternatives`, queries live JLCPCB SMT for in-stock / Basic substitutes

Usage:
  python scripts/bom_optimizer.py --bom PromptBadge_V2_BOM.csv --boards 5 --find-alternatives
  python scripts/bom_optimizer.py --stock-json stock_report.json --json
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jlc_stock_check import evaluate_targets, parse_bom_csv, search_jlc_smt  # noqa: E402

EXTENDED_FEE_USD = 3.0
QUANTITIES = (1, 5, 10, 50, 100)


def analyze_bom(stock_report: dict, target_boards: int, find_alternatives: bool) -> dict:
    items = stock_report.get("items") or []
    bom_1 = float(stock_report.get("singleBoardBomUsd") or 0.0)
    ext_cnt = int(stock_report.get("extendedPartTypes") or 0)
    basic_cnt = int(stock_report.get("basicPartTypes") or 0)
    ext_fee_total = round(ext_cnt * EXTENDED_FEE_USD, 2)

    # 1. Cost-at-scale curve (amortizing $3/extended feeder fee across N boards)
    cost_curve = []
    for n in QUANTITIES:
        amort_fee = ext_fee_total / n
        landed = bom_1 + amort_fee
        cost_curve.append({
            "boards": n,
            "bomPerBoardUsd": round(bom_1, 3),
            "amortizedFeederFeeUsd": round(amort_fee, 3),
            "landedComponentsPerBoardUsd": round(landed, 3),
            "totalRunComponentsUsd": round(landed * n, 2),
        })

    # 2. Top cost drivers
    ranked_cost = sorted(
        [i for i in items if i.get("status") == "OK"],
        key=lambda x: float(x.get("lineCostUsd") or 0.0),
        reverse=True,
    )
    top_drivers = [
        {
            "code": i["code"],
            "model": i.get("model", ""),
            "qty": i.get("qty", 0),
            "libraryType": i.get("libraryType", ""),
            "lineCostUsd": i.get("lineCostUsd", 0.0),
            "pctOfBom": round((float(i.get("lineCostUsd") or 0.0) / max(bom_1, 1e-6)) * 100.0, 1),
        }
        for i in ranked_cost[:5]
    ]

    # 3. Supply-chain risk & extended feeder-fee candidates
    supply_risks = []
    extended_candidates = []
    for i in items:
        code = i.get("code", "")
        qty = int(i.get("qty") or 0)
        stock = int(i.get("stock") or 0)
        needed = qty * target_boards
        lib_type = i.get("libraryType", "")
        model = i.get("model", "")
        pkg = i.get("package", "")

        if i.get("status") != "OK" or stock < needed * 5:
            risk = {
                "code": code,
                "model": model,
                "package": pkg,
                "stock": stock,
                "neededForRun": needed,
                "severity": "CRITICAL" if (i.get("status") != "OK" or stock < needed) else "WARN",
                "alternatives": [],
            }
            if find_alternatives and model:
                # Search by base part family (strip trailing package suffix after '-')
                kw = model.split("-")[0] if len(model.split("-")[0]) >= 4 else model
                try:
                    hits = search_jlc_smt(kw, limit=4, basic_only=False, min_stock=max(needed, 10))
                    risk["alternatives"] = [
                        {"code": h["code"], "stock": h["stock"], "type": h["libraryType"], "unitUsd": h["unitPriceUsd"], "model": h["model"], "package": h["package"]}
                        for h in hits if h["code"].upper() != code.upper()
                    ][:3]
                except Exception:
                    pass
            supply_risks.append(risk)

        if lib_type != "base" and i.get("status") == "OK":
            cand = {
                "code": code,
                "model": model,
                "package": pkg,
                "qty": qty,
                "potentialFeederSavingsUsd": EXTENDED_FEE_USD,
                "basicAlternatives": [],
            }
            if find_alternatives and pkg in ("0402", "0603", "0805", "SOT-23-5", "SOT-223", "SOD-323", "SMA"):
                try:
                    hits = search_jlc_smt(f"{pkg} {model.split()[0]}", limit=3, basic_only=True, min_stock=max(needed, 100))
                    cand["basicAlternatives"] = [
                        {"code": h["code"], "stock": h["stock"], "unitUsd": h["unitPriceUsd"], "model": h["model"]}
                        for h in hits[:2]
                    ]
                except Exception:
                    pass
            extended_candidates.append(cand)

    return {
        "ok": all(r["severity"] != "CRITICAL" for r in supply_risks),
        "targetBoards": target_boards,
        "summary": {
            "singleBoardBomUsd": round(bom_1, 4),
            "basicPartTypes": basic_cnt,
            "extendedPartTypes": ext_cnt,
            "extendedFeederFeeTotalUsd": ext_fee_total,
            "criticalRiskCount": sum(1 for r in supply_risks if r["severity"] == "CRITICAL"),
            "warnRiskCount": sum(1 for r in supply_risks if r["severity"] == "WARN"),
        },
        "costCurve": cost_curve,
        "topCostDrivers": top_drivers,
        "supplyRisks": supply_risks,
        "extendedFeeItems": extended_candidates,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Analyze BOM cost-at-scale, extended feeder fees, and supply-chain risks")
    ap.add_argument("--bom", type=Path, help="EasyEDA BOM CSV (runs live concurrent JLC SMT query)")
    ap.add_argument("--stock-json", type=Path, help="Pre-generated JSON from jlc_stock_check.py --json (offline)")
    ap.add_argument("--boards", type=int, default=5, help="Target prototype/batch board quantity (default 5)")
    ap.add_argument("--find-alternatives", action="store_true", help="Live-search in-stock / Basic substitutes for risky or extended parts")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.stock_json:
        stock_rep = json.loads(args.stock_json.read_text(encoding="utf-8-sig"))
    elif args.bom:
        try:
            targets = parse_bom_csv(args.bom)
        except (OSError, ValueError, csv.Error) as exc:
            print(json.dumps({"ok": False, "failures": [str(exc)]}) if args.json else f"[FAIL] {exc}")
            return 1
        stock_rep = evaluate_targets(targets, boards=args.boards, max_cost=None, strict_stock=False, min_stock_mult=5, workers=6)
    else:
        ap.error("Provide --bom or --stock-json")

    report = analyze_bom(stock_rep, target_boards=args.boards, find_alternatives=args.find_alternatives)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        s = report["summary"]
        print(
            f"=== BOM Optimizer (Target Run: {args.boards} boards) ===\n"
            f"Single-Board BOM: ${s['singleBoardBomUsd']:.2f} | Basic: {s['basicPartTypes']} | "
            f"Extended: {s['extendedPartTypes']} (Feeder Fees: ${s['extendedFeederFeeTotalUsd']:.0f})"
        )
        print("\nCost-at-Scale Curve (incl. amortized $3/extended feeder fee):")
        print(f"  {'Qty':>5}  {'BOM/bd':>8}  {'Fee/bd':>8}  {'Landed/bd':>10}  {'Run Total':>10}")
        for row in report["costCurve"]:
            print(
                f"  {row['boards']:>5}  ${row['bomPerBoardUsd']:>7.2f}  ${row['amortizedFeederFeeUsd']:>7.2f}  "
                f"${row['landedComponentsPerBoardUsd']:>9.2f}  ${row['totalRunComponentsUsd']:>9.2f}"
            )
        print("\nTop Cost Drivers:")
        for d in report["topCostDrivers"]:
            print(f"  - {d['code']:<9} {d['model']:<22} x{d['qty']:<4} ${d['lineCostUsd']:.2f} ({d['pctOfBom']}%, {d['libraryType']})")
        if report["supplyRisks"]:
            print("\nSupply-Chain Risks:")
            for r in report["supplyRisks"]:
                print(f"  [{r['severity']}] {r['code']} ({r['model']}): stock={r['stock']} vs need {r['neededForRun']} for {args.boards} boards")
                for a in r["alternatives"]:
                    print(f"         -> Alt: {a['code']} ({a['model']}, {a['package']}, stock={a['stock']}, ${a['unitUsd']:.4f}, {a['type']})")
        print(f"\nRESULT: {'PASS (no critical stockout)' if report['ok'] else 'ACTION NEEDED (critical stock risk)'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
