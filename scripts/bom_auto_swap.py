#!/usr/bin/env python3
"""
bom_auto_swap.py - Pin-Compatible LCSC Part Swapper for Out-of-Stock / Obsolete BOM Replacements (`eda_skill.py auto-swap`).

Safely swaps an out-of-stock LCSC part in `sch_page_plan.json` (and optional `design_spec.json`) ONLY after
verifying package & pin-count / pin-number compatibility:
  1. Checks a small list of pin-compatible layouts or live `--parts-geom` pin keys and footprints.
     Ratings, values and pin functions still require a datasheet review.
  2. Rejects (Exit 1) any incompatible swap (mismatched pin count, mismatched package, or missing required pin keys)!
  3. Rewrites matching `lcsc` entries cleanly and emits a swap audit summary.

Usage:
  python scripts/bom_auto_swap.py --plan sch_plans/P1_plan.json --from-lcsc C82942 --to-lcsc C15651 --out-plan sch_plans/P1_swapped.json
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

from draft_support.catalogue import FIELDS, resolve, valid_code

# Verified pin-to-pin compatible LCSC families (package + pinout identical)
COMPAT_FAMILIES: dict[str, dict] = {
    "LDO_SOT23_5_STD": {
        "package": "SOT-23-5",
        "pins": {"1", "2", "3", "4", "5"},  # 1=VIN, 2=GND, 3=EN, 4=NC/BP, 5=VOUT
        "parts": {"C82942", "C15651"},
    },
    "RESISTOR_0402": {
        "package": "0402",
        "pins": {"1", "2"},
        "parts": {"C25744", "C25905", "C25741", "C11702", "C25879"},
    },
    "CAPACITOR_0402": {
        "package": "0402",
        "pins": {"1", "2"},
        "parts": {"C307331", "C1525", "C15525"},
    },
}


def _find_family(lcsc: str) -> tuple[str, dict] | tuple[None, None]:
    code = lcsc.upper().strip()
    for fname, info in COMPAT_FAMILIES.items():
        if code in info["parts"]:
            return fname, info
    return None, None


def perform_swap(plan: dict, from_lcsc: str, to_lcsc: str, parts_geom: dict | None = None, force: bool = False) -> tuple[dict, dict]:
    src = from_lcsc.upper().strip()
    dst = to_lcsc.upper().strip()
    issues: list[str] = []
    warnings: list[str] = []

    if not valid_code(dst) or len(dst) < 4:
        issues.append(f"Invalid target LCSC part code '{dst}' (pseudo C99* or malformed)")

    # 1. Compatibility check via --parts-geom or built-in COMPAT_FAMILIES
    compat_mode = "unknown"
    geom_map = {str(p.get("lcsc") or "").upper(): p for p in ((parts_geom or {}).get("parts") or [])}
    if src in geom_map and dst in geom_map:
        compat_mode = "parts_geom"
        p_src = {str(x.get("pinNumber") or "").upper() for x in (geom_map[src].get("pins") or []) if x.get("pinNumber")}
        p_dst = {str(x.get("pinNumber") or "").upper() for x in (geom_map[dst].get("pins") or []) if x.get("pinNumber")}
        if not p_src or p_src != p_dst:
            issues.append(f"Pin-number mismatch in parts_geom: {src} has {sorted(p_src)} vs {dst} has {sorted(p_dst)}")
        fp_src = geom_map[src].get("footprintName") or geom_map[src].get("footprint")
        fp_dst = geom_map[dst].get("footprintName") or geom_map[dst].get("footprint")
        if (not fp_src or fp_src != fp_dst or
                geom_map[src].get("footprintUuid") != geom_map[dst].get("footprintUuid")):
            issues.append(f"Footprint mismatch: {src} ({fp_src}) vs {dst} ({fp_dst})")
    else:
        f_src, _ = _find_family(src)
        f_dst, _ = _find_family(dst)
        if f_src and f_dst:
            compat_mode = f"kb:{f_src}"
            if f_src != f_dst:
                issues.append(f"Incompatible component families: {src} ({f_src}) cannot be swapped with {dst} ({f_dst})")
        elif not force:
            issues.append(
                f"Cannot verify pin-to-pin compatibility between {src} and {dst} (not in same KB family and no --parts-geom provided; pass --force only after manual datasheet pinout check)"
            )
        else:
            compat_mode = "forced"
            warnings.append(f"Manual --force override used for {src} -> {dst}; verify pinout in EasyEDA before PCB import")

    upgraded = copy.deepcopy(plan)
    swapped_refs: list[str] = []
    targets = [c for c in upgraded.get("components") or [] if str(c.get("lcsc") or "").upper().strip() == src]
    if not issues:
        try:
            replacement = resolve({"lcsc": dst}, geom_map.get(dst))
            for c in targets:
                resolve(c, geom_map.get(src))
        except ValueError as exc:
            issues.append(str(exc))
        else:
            for c in targets:
                for key in FIELDS:
                    c.pop(key, None)
                c.update(replacement)
                swapped_refs.append(str(c.get("designator") or "?"))
        if not targets:
            warnings.append(f"Source part {src} not found in plan components (0 parts updated)")

    return upgraded, {
        "passed": len(issues) == 0,
        "from_lcsc": src,
        "to_lcsc": dst,
        "compat_mode": compat_mode,
        "swapped_count": len(swapped_refs),
        "swapped_designators": swapped_refs,
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Pin-compatible LCSC part swapper for schematic plans")
    ap.add_argument("--plan", type=Path, required=True, help="Input sch_page_plan.json")
    ap.add_argument("--from-lcsc", required=True, help="Out-of-stock/obsolete LCSC ID to replace")
    ap.add_argument("--to-lcsc", required=True, help="Replacement LCSC ID")
    ap.add_argument("--parts-geom", type=Path, default=None, help="Optional parts_geom.json for live pin/footprint verification")
    ap.add_argument("--out-plan", type=Path, default=None, help="Output updated sch_page_plan.json")
    ap.add_argument("--force", action="store_true", help="Allow unverified swap after manual datasheet confirmation")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
    pgeom = json.loads(args.parts_geom.read_text(encoding="utf-8-sig")) if args.parts_geom and args.parts_geom.exists() else None
    upgraded, res = perform_swap(plan, args.from_lcsc, args.to_lcsc, parts_geom=pgeom, force=args.force)

    if res["passed"] and args.out_plan:
        args.out_plan.parent.mkdir(parents=True, exist_ok=True)
        args.out_plan.write_text(json.dumps(upgraded, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[auto-swap] {verdict} | {res['from_lcsc']} -> {res['to_lcsc']} ({res['compat_mode']}) | "
            f"Swapped={res['swapped_count']} ({', '.join(res['swapped_designators']) or 'none'})"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
