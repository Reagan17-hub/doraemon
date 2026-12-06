#!/usr/bin/env python3
"""
spec_compare.py - Side-by-Side Hardware Architecture & Revision Trade-Off Comparator (`eda_skill.py compare`).

Compares two hardware project directories (`--dir-a`, `--dir-b`) or two `design_spec.json` files
across mechanical size/layers, MCU & pins, power cascade/efficiency/Tj, turnkey 5/50/500-pcs COGS,
reliability MTBF, and functional-block differences, emitting `SPEC_COMPARE.md` + JSON.

Usage:
  python scripts/spec_compare.py --dir-a examples/esp32-s3-epaper --dir-b examples/stm32-can-motor-ctrl --out-md SPEC_COMPARE.md
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pcba_quote_est import estimate_pcba_quote  # noqa: E402
from power_tree_audit import audit_power_tree  # noqa: E402
from reliability_audit import audit_reliability  # noqa: E402


def _summarize_side(spec_path: Path, bom_path: Path | None) -> dict:
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    proj = spec.get("project") or {}
    mech = spec.get("mechanical_and_stackup") or {}
    bw = float(mech.get("width_mm", 0.0))
    bh = float(mech.get("height_mm", 0.0))
    layers = int(mech.get("copper_layers", 2))
    finish = str(mech.get("surface_finish", "HASL"))
    pa = spec.get("pin_allocation") or {}
    mcu = str(pa.get("mcu") or "MCU")
    pin_cnt = len(pa.get("pins") or [])
    blocks = [str(b.get("name") or "") for b in (spec.get("functional_blocks") or []) if b.get("name")]

    pt = audit_power_tree(spec)
    pt_s = pt.get("summary") or {}
    max_tj = max([r.get("t_j_peak_c", 25.0) for r in (pt.get("rails") or [])] + [25.0])
    quote = estimate_pcba_quote(spec, bom_path)
    rel = audit_reliability(spec, bom_path)
    rel_s = rel.get("summary") or {}

    return {
        "name": proj.get("friendly_name") or spec_path.parent.name,
        "mcu": mcu,
        "pins": pin_cnt,
        "boardMm": f"{bw:g} x {bh:g} mm",
        "areaCm2": round(bw * bh / 100.0, 1),
        "layers": layers,
        "finish": finish,
        "inputPeakMa": pt_s.get("totalInputPeakMa", 0.0),
        "systemEffPct": pt_s.get("systemEffPeakPct", 0.0),
        "worstTjC": round(max_tj, 1),
        "partsCount": rel_s.get("totalParts", 0),
        "uniqueSkus": quote["partStats"]["uniqueSkus"],
        "cogs5Usd": quote["tiers"][0]["unitLandedCogsUsd"],
        "cogs50Usd": quote["tiers"][2]["unitLandedCogsUsd"],
        "cogs500Usd": quote["tiers"][-1]["unitLandedCogsUsd"],
        "mtbf25Yrs": rel_s.get("mtbfAt25CYears", 0.0),
        "blocks": blocks,
    }


def compare_designs(spec_a: Path, bom_a: Path | None, spec_b: Path, bom_b: Path | None) -> dict:
    a = _summarize_side(spec_a, bom_a)
    b = _summarize_side(spec_b, bom_b)
    set_a, set_b = set(a["blocks"]), set(b["blocks"])
    return {
        "ok": True,
        "optionA": a,
        "optionB": b,
        "deltas": {
            "areaCm2": round(b["areaCm2"] - a["areaCm2"], 1),
            "inputPeakMa": round(b["inputPeakMa"] - a["inputPeakMa"], 1),
            "worstTjC": round(b["worstTjC"] - a["worstTjC"], 1),
            "partsCount": b["partsCount"] - a["partsCount"],
            "cogs5Usd": round(b["cogs5Usd"] - a["cogs5Usd"], 2),
            "cogs50Usd": round(b["cogs50Usd"] - a["cogs50Usd"], 2),
            "cogs500Usd": round(b["cogs500Usd"] - a["cogs500Usd"], 2),
        },
        "blocksCommon": sorted(set_a & set_b),
        "blocksOnlyA": sorted(set_a - set_b),
        "blocksOnlyB": sorted(set_b - set_a),
    }


def render_markdown(res: dict) -> str:
    a, b, d = res["optionA"], res["optionB"], res["deltas"]
    lines = [
        f"# Hardware Architecture & Revision Trade-Off Matrix — {a['name']} vs {b['name']}",
        "",
        f"| Metric | Option A (`{a['name']}`) | Option B (`{b['name']}`) | Delta (B − A) |",
        "| --- | --- | --- | ---: |",
        f"| **Target MCU** | `{a['mcu']}` ({a['pins']} pins) | `{b['mcu']}` ({b['pins']} pins) | {b['pins']-a['pins']:+d} pins |",
        f"| **Board Size & Stackup** | {a['boardMm']} ({a['areaCm2']} cm², {a['layers']}L) | {b['boardMm']} ({b['areaCm2']} cm², {b['layers']}L) | {d['areaCm2']:+.1f} cm² |",
        f"| **Cascaded Input Peak** | {a['inputPeakMa']} mA (Eff {a['systemEffPct']}%) | {b['inputPeakMa']} mA (Eff {b['systemEffPct']}%) | {d['inputPeakMa']:+.1f} mA |",
        f"| **Worst Peak `T_j`** | {a['worstTjC']} °C | {b['worstTjC']} °C | {d['worstTjC']:+.1f} °C |",
        f"| **BOM Complexity** | {a['partsCount']} parts / {a['uniqueSkus']} SKUs | {b['partsCount']} parts / {b['uniqueSkus']} SKUs | {d['partsCount']:+d} parts |",
        f"| **Turnkey COGS (5 pcs)** | ${a['cogs5Usd']:.2f}/ea | ${b['cogs5Usd']:.2f}/ea | {d['cogs5Usd']:+.2f} USD |",
        f"| **Turnkey COGS (50 pcs)** | ${a['cogs50Usd']:.2f}/ea | ${b['cogs50Usd']:.2f}/ea | {d['cogs50Usd']:+.2f} USD |",
        f"| **Turnkey COGS (500 pcs)** | ${a['cogs500Usd']:.2f}/ea | ${b['cogs500Usd']:.2f}/ea | {d['cogs500Usd']:+.2f} USD |",
        f"| **Estimated MTBF (25 °C)** | {a['mtbf25Yrs']} yrs | {b['mtbf25Yrs']} yrs | {b['mtbf25Yrs']-a['mtbf25Yrs']:+.1f} yrs |",
        "",
        "## Functional Block Differences",
        "",
        f"- **Only in A**: {', '.join(res['blocksOnlyA']) or 'None'}",
        f"- **Only in B**: {', '.join(res['blocksOnlyB']) or 'None'}",
        f"- **Shared**: {', '.join(res['blocksCommon']) or 'None'}",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Side-by-side hardware architecture & revision trade-off comparator.")
    ap.add_argument("--dir-a", type=Path, help="Project directory A (auto-reads design_spec.json & pre_eda_bom.csv)")
    ap.add_argument("--dir-b", type=Path, help="Project directory B")
    ap.add_argument("--spec-a", type=Path, help="Explicit design_spec.json A")
    ap.add_argument("--spec-b", type=Path, help="Explicit design_spec.json B")
    ap.add_argument("--bom-a", type=Path)
    ap.add_argument("--bom-b", type=Path)
    ap.add_argument("--out-md", type=Path, help="Output Markdown comparison table")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec_a = args.spec_a or (args.dir_a / "design_spec.json" if args.dir_a else None)
    spec_b = args.spec_b or (args.dir_b / "design_spec.json" if args.dir_b else None)
    bom_a = args.bom_a or (args.dir_a / "pre_eda_bom.csv" if args.dir_a and (args.dir_a / "pre_eda_bom.csv").exists() else None)
    bom_b = args.bom_b or (args.dir_b / "pre_eda_bom.csv" if args.dir_b and (args.dir_b / "pre_eda_bom.csv").exists() else None)

    if not spec_a or not spec_b:
        print("[ERROR] Provide --dir-a & --dir-b (or --spec-a & --spec-b).", file=sys.stderr)
        return 1

    res = compare_designs(spec_a, bom_a, spec_b, bom_b)
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_markdown(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        a, b, d = res["optionA"], res["optionB"], res["deltas"]
        print(
            f"[COMPARE] {a['name']} vs {b['name']} | Area {d['areaCm2']:+.1f}cm2 | "
            f"Peak {d['inputPeakMa']:+.1f}mA | 50pcs COGS {d['cogs50Usd']:+.2f} USD | Parts {d['partsCount']:+d}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
