#!/usr/bin/env python3
"""
sch_variant_gen.py - Schematic Assembly Variant & DNP (Do Not Populate) BOM Manager (`eda_skill.py sch-variant`).

Generates multiple assembly variants (e.g. `PROTO_FULL` vs `PROD_LITE` vs `NO_BUZZER`) from a single
unified set of `sch_plans/*_plan.json` blueprints without duplicating schematics:
  - Marks specified designators as `dnp: true` (footprint kept on PCB, excluded from SMT BOM)
  - Supports per-variant part swaps (`--swap R5=C25900` or `R5=C25900:4.7k`)
  - Emits variant-filtered `BOM_<variant>.csv`, `dnp_config_<variant>.json` (feeding
    `scripts/eda/sch_dnp_and_bom_attrs.js`), and a side-by-side `SCH_VARIANTS_MATRIX.md`!

Usage:
  python scripts/sch_variant_gen.py --plans sch_plans/*_plan.json --variant PROD_LITE --dnp Q1 R9 D1 --swap R2=C25900:4.7k --out-dir variants/
  python scripts/sch_variant_gen.py --plans sch_plans/*_plan.json --variants-file variants.json --out-dir variants/
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path


def _parse_swap(spec: str) -> tuple[str, str, str]:
    # Format: DES=LCSC[:VALUE]
    if "=" not in spec:
        raise ValueError(f"Invalid --swap '{spec}' (expected DES=LCSC or DES=LCSC:VALUE)")
    des, rhs = spec.split("=", 1)
    if ":" in rhs:
        lcsc, val = rhs.split(":", 1)
    else:
        lcsc, val = rhs, ""
    return des.strip(), lcsc.strip().upper(), val.strip()


def _collect_base_parts(plan_paths: list[Path]) -> list[dict]:
    parts: list[dict] = []
    for pp in plan_paths:
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        sheet = str(plan.get("pageName") or pp.stem)
        for c in plan.get("components") or []:
            des = str(c.get("designator") or "").strip()
            if des:
                parts.append({
                    "designator": des,
                    "lcsc": str(c.get("lcsc") or "").upper(),
                    "value": str(c.get("value") or c.get("name") or c.get("lcsc") or ""),
                    "footprint": str(c.get("footprint") or ""),
                    "sheet": sheet,
                    "dnp": bool(c.get("dnp", False)),
                })
    return sorted(parts, key=lambda p: p["designator"])


def build_variants(
    plan_paths: list[Path],
    variants_def: dict[str, dict],
    out_dir: Path,
) -> dict:
    base_parts = _collect_base_parts(plan_paths)
    base_by_des = {p["designator"]: p for p in base_parts}
    out_dir.mkdir(parents=True, exist_ok=True)

    variant_summaries: dict[str, dict] = {}
    matrix_cells: dict[str, dict[str, str]] = defaultdict(dict)  # des -> {variant: status}

    for vname, vcfg in variants_def.items():
        dnp_set = {d.strip() for d in (vcfg.get("dnp") or []) if d.strip()}
        swaps = dict(vcfg.get("swaps") or {})
        unknown = [d for d in sorted(dnp_set | set(swaps.keys())) if d not in base_by_des]
        if unknown:
            return {"ok": False, "error": f"Variant '{vname}' references unknown designator(s): {unknown}"}

        # Group populated parts for JLCPCB BOM
        grouped: dict[tuple[str, str, str], list[str]] = defaultdict(list)
        pop_cnt = 0
        dnp_cnt = 0
        swap_cnt = 0

        for p in base_parts:
            des = p["designator"]
            if des in dnp_set or p["dnp"]:
                dnp_cnt += 1
                matrix_cells[des][vname] = "DNP"
                continue
            lcsc = p["lcsc"]
            val = p["value"]
            if des in swaps:
                sw = swaps[des]
                lcsc = str(sw.get("lcsc") or lcsc).upper()
                val = str(sw.get("value") or lcsc)
                swap_cnt += 1
                matrix_cells[des][vname] = f"SWAP:{lcsc}"
            else:
                matrix_cells[des][vname] = "POP"
            pop_cnt += 1
            grouped[(lcsc, val, p["footprint"])].append(des)

        # Write BOM_<variant>.csv
        bom_csv = out_dir / f"BOM_{vname}.csv"
        with bom_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #", "Quantity"])
            for (lcsc, val, fp), refs in sorted(grouped.items(), key=lambda kv: kv[1][0]):
                w.writerow([val or lcsc, ",".join(sorted(refs)), fp or "SMD", lcsc, len(refs)])

        # Write EasyEDA Pro JS config for sch_dnp_and_bom_attrs.js
        eda_cfg = {
            "variant": vname,
            "dnpDesignators": sorted(dnp_set),
            "valueOverrides": {d: swaps[d].get("value") or swaps[d].get("lcsc") for d in sorted(swaps)},
        }
        eda_cfg_p = out_dir / f"dnp_config_{vname}.json"
        eda_cfg_p.write_text(json.dumps(eda_cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        variant_summaries[vname] = {
            "populatedCount": pop_cnt,
            "dnpCount": dnp_cnt,
            "swappedCount": swap_cnt,
            "uniqueSkus": len(grouped),
            "bomCsv": str(bom_csv),
            "edaConfigJson": str(eda_cfg_p),
        }

    # Write side-by-side SCH_VARIANTS_MATRIX.md
    vnames = list(variants_def.keys())
    md_lines = [
        "# Schematic Assembly Variants & DNP Population Matrix",
        "",
        "| Designator | Base LCSC | Base Value | " + " | ".join(vnames) + " |",
        "| --- | --- | --- | " + " | ".join(["---"] * len(vnames)) + " |",
    ]
    diff_rows = 0
    for p in base_parts:
        des = p["designator"]
        row_vals = [matrix_cells[des].get(vn, "POP") for vn in vnames]
        if any(v != "POP" for v in row_vals):
            diff_rows += 1
            md_lines.append(f"| `{des}` | `{p['lcsc'] or '-'}` | {p['value']} | " + " | ".join(f"**{v}**" if v != "POP" else v for v in row_vals) + " |")
    if diff_rows == 0:
        md_lines.append("| *(All parts identical across variants)* | - | - | " + " | ".join(["POP"] * len(vnames)) + " |")
    md_lines.append("")

    matrix_md = out_dir / "SCH_VARIANTS_MATRIX.md"
    matrix_md.write_text("\n".join(md_lines), encoding="utf-8")

    return {
        "ok": True,
        "baseComponentCount": len(base_parts),
        "variantCount": len(vnames),
        "deltaPartCount": diff_rows,
        "matrixMd": str(matrix_md),
        "variants": variant_summaries,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate DNP/swap schematic assembly variants, BOMs & EasyEDA JS configs.")
    ap.add_argument("--plans", type=Path, nargs="+", required=True, help="Input sch_page_plan.json files")
    ap.add_argument("--variants-file", type=Path, help="Optional JSON file mapping variant_name -> {dnp:[...], swaps:{DES:{lcsc,value}}}")
    ap.add_argument("--variant", default="CUSTOM", help="Single variant name (used with --dnp / --swap)")
    ap.add_argument("--dnp", nargs="*", default=[], help="Designators to mark Do-Not-Populate")
    ap.add_argument("--swap", nargs="*", default=[], help="Part swaps as DES=LCSC[:VALUE]")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output directory")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.variants_file:
        vdef = json.loads(args.variants_file.read_text(encoding="utf-8-sig"))
    else:
        swaps_map = {}
        for s in args.swap:
            d, lcsc, val = _parse_swap(s)
            swaps_map[d] = {"lcsc": lcsc, "value": val}
        vdef = {
            "BASE": {"dnp": [], "swaps": {}},
            args.variant: {"dnp": args.dnp, "swaps": swaps_map},
        }

    res = build_variants(args.plans, vdef, args.out_dir)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        if not res["ok"]:
            print(f"[SCH-VARIANT] FAIL: {res['error']}", file=sys.stderr)
            return 1
        print(
            f"[SCH-VARIANT] Built {res['variantCount']} variant(s) from {res['baseComponentCount']} parts "
            f"({res['deltaPartCount']} differing refs) -> {res['matrixMd']}"
        )
        for vn, vs in res["variants"].items():
            print(f"  - {vn:12s}: POP={vs['populatedCount']}, DNP={vs['dnpCount']}, SWAP={vs['swappedCount']}, SKUs={vs['uniqueSkus']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
