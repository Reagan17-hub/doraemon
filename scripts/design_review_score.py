#!/usr/bin/env python3
"""
design_review_score.py - Quantitative 0-100 Hardware Readiness & Design-Margin Scorecard
computed transparently from `run_gate.py --json` telemetry across 5 engineering pillars:

  1. Electrical & Topology Integrity (25 pts): netlist_audit, erc_topology_audit, pinmux_audit
  2. Power & Thermal Margin          (20 pts): spec_budget_audit, power_seq_audit
  3. Manufacturing, Gerber & Layout  (25 pts): gerber_dfm_audit, gerber_layer_audit, pcb_layout_audit, pcb_route_audit, visual_png_audit
  4. Supply Chain & Cost Resilience  (15 pts): jlc_stock_check (stockout/low-stock/budget)
  5. Traceability, Lock & DFT        (15 pts): lock_diff_guard, unique_id_guard, cross_artifact_sync, dft_bringup_audit

Usage:
  python scripts/design_review_score.py --gate-json gate_report.json [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _grade(score: int, hard_ok: bool) -> str:
    if not hard_ok:
        return "F" if score < 60 else "D"
    if score >= 95:
        return "A+"
    if score >= 90:
        return "A"
    if score >= 82:
        return "B+"
    if score >= 75:
        return "B"
    return "C"


def _score_pillar(gates: dict, names: list[str], max_pts: int) -> dict:
    present = [n for n in names if n in gates]
    if not present:
        return {"score": 0, "max": 0, "evaluated": [], "notes": ["Not evaluated"]}

    pts = float(max_pts)
    notes: list[str] = []
    for n in present:
        g = gates[n] or {}
        fails = g.get("failures") or g.get("violations") or []
        warns = g.get("warnings") or []
        if not g.get("ok"):
            deduct = min(pts, max_pts * 0.5 + 3.0 * max(len(fails) - 1, 0))
            pts -= deduct
            notes.append(f"{n}: FAIL (-{deduct:.0f})")
        elif warns:
            deduct = min(pts, 3.0 * len(warns))
            pts -= deduct
            notes.append(f"{n}: {len(warns)} warn (-{deduct:.0f})")
    return {
        "score": max(0, int(round(pts))),
        "max": max_pts,
        "evaluated": present,
        "notes": notes or ["Full marks"],
    }


def score_gate_report(gate_report: dict) -> dict:
    gates = gate_report.get("gates") or {}
    hard_ok = bool(gate_report.get("ok") and gates) and all(g.get("ok") is True for g in gates.values())

    pillars = {
        "electrical_erc": _score_pillar(gates, ["netlist_audit", "erc_topology_audit", "pinmux_audit", "sch_part_check"], 25),
        "power_thermal": _score_pillar(gates, ["spec_budget_audit", "power_seq_audit"], 20),
        "dfm_layout_visual": _score_pillar(gates, ["gerber_dfm_audit", "gerber_layer_audit", "pcb_layout_audit", "pcb_route_audit", "visual_png_audit"], 25),
        "supply_chain": _score_pillar(gates, ["jlc_stock_check"], 15),
        "traceability_dft": _score_pillar(gates, ["lock_diff_guard", "unique_id_guard", "cross_artifact_sync", "dft_bringup_audit"], 15),
    }

    # Extra margin bonus/penalty nuances from spec_budget_audit (headroom & LDO Tj)
    spec_sum = (gates.get("spec_budget_audit") or {}).get("summary") or {}
    if isinstance(spec_sum.get("maxLdoTj_c"), (int, float)) and spec_sum["maxLdoTj_c"] > 95.0:
        pillars["power_thermal"]["score"] = max(0, pillars["power_thermal"]["score"] - 2)
        pillars["power_thermal"]["notes"].append(f"LDO Tj={spec_sum['maxLdoTj_c']}C > 95C (-2)")

    total = sum(p["score"] for p in pillars.values())
    max_total = sum(p["max"] for p in pillars.values())
    partial = bool(gate_report.get("gatesSkipped")) or max_total < 100
    grade = "N/A" if partial and hard_ok else _grade(total, hard_ok)

    if not hard_ok:
        verdict = "BLOCKED — Resolve hard gate failures before fabrication"
    elif partial:
        verdict = "PARTIAL COVERAGE — Only the executed checks passed"
    elif total >= 92:
        verdict = "PRODUCTION READY — High design margin across all pillars"
    elif total >= 82:
        verdict = "PROTOTYPE READY — Review advisories before batch scaling"
    else:
        verdict = "REVIEW ADVISED — Multiple margin/sourcing warnings present"

    return {
        "ok": hard_ok,
        "partial": partial,
        "totalScore": total,
        "maxScore": max_total,
        "grade": grade,
        "verdict": verdict,
        "pillars": pillars,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Score evaluated hardware checks from run_gate.py JSON")
    ap.add_argument("--gate-json", type=Path, required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    gate_report = json.loads(args.gate_json.read_text(encoding="utf-8-sig"))
    res = score_gate_report(gate_report)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"Hardware Readiness Score: {res['totalScore']}/{res['maxScore']} (Grade {res['grade']}) — {res['verdict']}")
        for k, v in res["pillars"].items():
            print(f"  - {k:<20} {v['score']:>2}/{v['max']:<2}  ({'; '.join(v['notes'])})")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
