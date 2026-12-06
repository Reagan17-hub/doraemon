#!/usr/bin/env python3
"""
sch_refdes_renumber.py - Geographical Multi-Page Schematic RefDes Annotator & Back-Annotation Map (`eda_skill.py sch-renum`).

Eliminates reference-designator gaps (e.g. R1, R2, R9, R14 after ECO edits) and reorders all
components geographically across sheets (Page order -> Top-to-Bottom -> Left-to-Right):
  - Respects `--lock J1 U1 ...` (locked ECO/mechanical designators keep their exact numbers,
    and their indices are reserved to guarantee zero collisions).
  - Atomically rewrites EVERY reference across `components`, `connections`, `buses`,
    `sideStubs`, `staircases`, and `noConnects`.
  - Emits `refdes_remap.json` (Old -> New back-annotation map) for PCB / ECO traceability.

Usage:
  python scripts/sch_refdes_renumber.py --plans P1_plan.json P2_plan.json --out-dir renum_plans/ --lock J1 U1 --out-map refdes_remap.json
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from collections import defaultdict
from pathlib import Path


def _split_ref(des: str) -> tuple[str, int | None]:
    m = re.match(r"^([A-Za-z_]+)(\d+)$", des.strip())
    if m:
        return m.group(1).upper(), int(m.group(2))
    return re.sub(r"\d+", "", des.strip()).upper() or "U", None


def _remap_ep(ep: str, remap: dict[str, str]) -> str:
    s = str(ep or "")
    if "." in s:
        d, pin = s.split(".", 1)
        return f"{remap.get(d.strip(), d.strip())}.{pin}"
    return remap.get(s.strip(), s)


def renumber_plans(plans: list[tuple[Path, dict]], locked: set[str] | None = None) -> tuple[list[tuple[Path, dict]], dict]:
    locked_set = {x.strip() for x in (locked or set()) if x.strip()}

    # Reserve indices already claimed by locked components
    used_nums: dict[str, set[int]] = defaultdict(set)
    all_entries: list[tuple[int, float, float, str]] = []  # (page_idx, row_band_desc, x, old_des)

    for p_idx, (_, plan) in enumerate(plans):
        for c in plan.get("components") or []:
            des = str(c.get("designator") or "").strip()
            if not des:
                continue
            pref, num = _split_ref(des)
            if des in locked_set:
                if num is not None:
                    used_nums[pref].add(num)
            else:
                # EasyEDA Y increases upward: Top-to-Bottom means descending Y grouped in 40-unit rows
                y = float(c.get("y", 0.0))
                x = float(c.get("x", 0.0))
                row_band = -round(y / 40.0) * 40.0
                all_entries.append((p_idx, row_band, x, des))

    # Deterministic geographical sort
    all_entries.sort(key=lambda t: (t[0], t[1], t[2], t[3]))

    next_counter: dict[str, int] = defaultdict(lambda: 1)
    remap: dict[str, str] = {d: d for d in locked_set}

    for _, _, _, old_des in all_entries:
        if old_des in remap:
            continue
        pref, _ = _split_ref(old_des)
        n = next_counter[pref]
        while n in used_nums[pref]:
            n += 1
        used_nums[pref].add(n)
        next_counter[pref] = n + 1
        remap[old_des] = f"{pref}{n}"

    # Apply atomic rewrite across every schematic plan
    out_plans: list[tuple[Path, dict]] = []
    for path, plan in plans:
        np = copy.deepcopy(plan)
        for c in np.get("components") or []:
            des = str(c.get("designator") or "").strip()
            if des in remap:
                c["designator"] = remap[des]
        for conn in np.get("connections") or []:
            if "from" in conn:
                conn["from"] = _remap_ep(conn["from"], remap)
            if "to" in conn:
                conn["to"] = _remap_ep(conn["to"], remap)
        for bus in np.get("buses") or []:
            if "taps" in bus:
                bus["taps"] = [_remap_ep(t, remap) for t in bus["taps"]]
        for ss in np.get("sideStubs") or []:
            for k in ("comp", "ref"):
                if k in ss and ss[k] in remap:
                    ss[k] = remap[ss[k]]
        for sc in np.get("staircases") or []:
            if "comp" in sc and sc["comp"] in remap:
                sc["comp"] = remap[sc["comp"]]
        if "noConnects" in np:
            np["noConnects"] = [_remap_ep(nc, remap) for nc in np["noConnects"]]
        out_plans.append((path, np))

    changed = {k: v for k, v in sorted(remap.items()) if k != v}
    report = {
        "ok": True,
        "sheetCount": len(plans),
        "totalComponents": len(remap),
        "lockedCount": len(locked_set),
        "changedCount": len(changed),
        "changed": changed,
        "fullMap": dict(sorted(remap.items())),
    }
    return out_plans, report


def main() -> int:
    ap = argparse.ArgumentParser(description="Geographically renumber multi-page schematic designators while preserving locked refs.")
    ap.add_argument("--plans", type=Path, nargs="+", required=True, help="Input sch_page_plan.json files (in sheet order)")
    ap.add_argument("--out-dir", type=Path, help="Output directory for renumbered plans")
    ap.add_argument("--in-place", action="store_true", help="Overwrite input plan files in place")
    ap.add_argument("--lock", nargs="*", default=[], help="Designators to keep unchanged (e.g. J1 U1)")
    ap.add_argument("--out-map", type=Path, help="Optional JSON path for Old->New back-annotation remap table")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not args.out_dir and not args.in_place:
        print("[ERROR] Provide either --out-dir <dir> or --in-place.", file=sys.stderr)
        return 1

    loaded = [(p, json.loads(p.read_text(encoding="utf-8-sig"))) for p in args.plans]
    out_plans, report = renumber_plans(loaded, locked=set(args.lock))

    for orig_p, new_plan in out_plans:
        dest = orig_p if args.in_place else (args.out_dir / orig_p.name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(new_plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.out_map:
        args.out_map.parent.mkdir(parents=True, exist_ok=True)
        args.out_map.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(
            f"[SCH-RENUM] Renumbered {report['totalComponents']} components across {report['sheetCount']} sheet(s) "
            f"(changed={report['changedCount']}, locked={report['lockedCount']})"
        )
        for old_r, new_r in list(report["changed"].items())[:12]:
            print(f"  {old_r} -> {new_r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
