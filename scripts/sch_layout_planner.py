#!/usr/bin/env python3
"""
sch_layout_planner.py - Deterministic multi-page A4/A3 schematic floorplan generator
from `design_spec.json`.

Prevents overcrowded pages, colliding functional blocks, and `OBJECTOUTSIDESHEET` /
title-block overlap BEFORE running Phase 3 `SCH_Source*` placement scripts:
  - Auto-selects A4 (1170x825) for small boards or A3 (1655x1170) for MCU/multi-block sheets
  - Reserves 40-unit outer sheet margins and bottom-right title-block keepout (380x130)
  - Splits dense array blocks (matrix / LED array / channel bank) onto dedicated pages (P2+)
  - Places all core functional blocks on a clean 10-grid orthogonal grid with verified
    zero bounding-box overlap and zero sheet/title-block collision

Usage:
  python scripts/sch_layout_planner.py --spec design_spec.json [--out sch_floorplan.json] [--json]
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

SHEETS = {
    "A4": {"width": 1170, "height": 825, "margin": 40, "titleBlockW": 360, "titleBlockH": 120},
    "A3": {"width": 1655, "height": 1170, "margin": 40, "titleBlockW": 380, "titleBlockH": 130},
}
ARRAY_KEYWORDS = re.compile(r"(matrix|array|led\s*grid|点阵|阵列|channel\s*bank)", re.I)


def snap10(v: float) -> int:
    return int(round(v / 10.0) * 10)


def _rects_overlap(a: dict, b: dict) -> bool:
    return not (
        a["x"] + a["width"] <= b["x"]
        or b["x"] + b["width"] <= a["x"]
        or a["y"] + a["height"] <= b["y"]
        or b["y"] + b["height"] <= a["y"]
    )


def plan_floorplan(spec: dict, force_sheet: str | None = None) -> dict:
    raw_blocks = list(spec.get("functional_blocks") or [])
    # Auto-derive standard supporting blocks if spec only lists high-level blocks
    names_lower = " ".join(str(b.get("name", "")).lower() for b in raw_blocks)
    if spec.get("power_budget") and "power" not in names_lower and "电源" not in names_lower:
        raw_blocks.insert(0, {"name": "Power & Protection", "part_model": (spec["power_budget"].get("input_source") or "Power")})
    if spec.get("crystals") and "clock" not in names_lower and "xtal" not in names_lower and "晶振" not in names_lower:
        raw_blocks.append({"name": "Clock / Crystal", "part_model": ", ".join(x.get("name", "Y1") for x in spec["crystals"])})
    if (spec.get("pin_allocation") or {}).get("pins") and "debug" not in names_lower and "swd" not in names_lower:
        raw_blocks.append({"name": "Debug / Boot / Reset", "part_model": "SWD & Controls"})

    core_blocks = []
    array_blocks = []
    for idx, b in enumerate(raw_blocks):
        title = str(b.get("name") or f"Block {idx + 1}")
        notes = str(b.get("notes") or "")
        if ARRAY_KEYWORDS.search(title) or ARRAY_KEYWORDS.search(notes):
            array_blocks.append(b)
        else:
            core_blocks.append(b)

    if not core_blocks:
        core_blocks = [{"name": "Main Circuit", "part_model": ""}]

    # Choose sheet size for P1
    pin_cnt = len(((spec.get("pin_allocation") or {}).get("pins") or []))
    sheet_size = force_sheet or ("A3" if (len(core_blocks) >= 4 or pin_cnt >= 10 or len(array_blocks) > 0) else "A4")
    sh = SHEETS[sheet_size]
    w, h, m = sh["width"], sh["height"], sh["margin"]
    tb_rect = {"x": w - m - sh["titleBlockW"], "y": m, "width": sh["titleBlockW"], "height": sh["titleBlockH"]}

    # Partition P1 usable area above the title-block band into clean grid cells
    usable_x0 = snap10(m)
    usable_w = snap10(w - 2 * m)
    usable_y0 = snap10(m + sh["titleBlockH"] + 20)
    usable_h = snap10(h - m - usable_y0)

    n = len(core_blocks)
    cols = 2 if n <= 4 else 3
    rows = max(1, math.ceil(n / cols))
    gap = 30
    cell_w = snap10((usable_w - (cols - 1) * gap) / cols)
    cell_h = snap10((usable_h - (rows - 1) * gap) / rows)

    p1_boxes = []
    for i, b in enumerate(core_blocks):
        r = i // cols
        c = i % cols
        bx = snap10(usable_x0 + c * (cell_w + gap))
        # Top-down visual ordering in EasyEDA Pro schematic coordinates (larger Y = top)
        by = snap10(h - m - (r + 1) * cell_h - r * gap)
        p1_boxes.append({
            "id": f"B{i + 1}",
            "title": str(b.get("name") or f"Block {i + 1}"),
            "partModel": str(b.get("part_model") or ""),
            "x": bx,
            "y": by,
            "width": cell_w,
            "height": cell_h,
            "titlePos": {"x": bx + 10, "y": by + cell_h - 20},
            "center": {"x": snap10(bx + cell_w / 2), "y": snap10(by + cell_h / 2)},
        })

    pages = [
        {
            "pageName": "P1",
            "sheetSize": sheet_size,
            "width": w,
            "height": h,
            "titleBlockKeepout": tb_rect,
            "blocks": p1_boxes,
        }
    ]

    # Dedicated A3 pages for dense repetitive array blocks
    for a_idx, ab in enumerate(array_blocks):
        ash = SHEETS["A3"]
        aw, ah, am = ash["width"], ash["height"], ash["margin"]
        atb = {"x": aw - am - ash["titleBlockW"], "y": am, "width": ash["titleBlockW"], "height": ash["titleBlockH"]}
        ay0 = snap10(am + ash["titleBlockH"] + 20)
        abox = {
            "id": f"ARR{a_idx + 1}",
            "title": str(ab.get("name") or f"Array {a_idx + 1}"),
            "partModel": str(ab.get("part_model") or ""),
            "x": snap10(am),
            "y": ay0,
            "width": snap10(aw - 2 * am),
            "height": snap10(ah - am - ay0),
            "titlePos": {"x": snap10(am) + 10, "y": snap10(ah - am - 20)},
            "center": {"x": snap10(aw / 2), "y": snap10((ah - am + ay0) / 2)},
        }
        pages.append({
            "pageName": f"P{a_idx + 2}",
            "sheetSize": "A3",
            "width": aw,
            "height": ah,
            "titleBlockKeepout": atb,
            "blocks": [abox],
        })

    # Self-verify 0 overlaps, 0 out-of-sheet bounds, 0 title-block collisions, 100% 10-grid alignment
    failures: list[str] = []
    for pg in pages:
        blks = pg["blocks"]
        tb = pg["titleBlockKeepout"]
        for b in blks:
            if b["x"] % 10 != 0 or b["y"] % 10 != 0 or b["width"] % 10 != 0 or b["height"] % 10 != 0:
                failures.append(f"{pg['pageName']}/{b['id']} not aligned to 10-grid")
            if b["x"] < 0 or b["y"] < 0 or b["x"] + b["width"] > pg["width"] or b["y"] + b["height"] > pg["height"]:
                failures.append(f"{pg['pageName']}/{b['id']} exceeds sheet bounds")
            if _rects_overlap(b, tb):
                failures.append(f"{pg['pageName']}/{b['id']} collides with title block")
        for i in range(len(blks)):
            for j in range(i + 1, len(blks)):
                if _rects_overlap(blks[i], blks[j]):
                    failures.append(f"{pg['pageName']}: {blks[i]['id']} overlaps {blks[j]['id']}")

    return {
        "ok": len(failures) == 0,
        "pageCount": len(pages),
        "pages": pages,
        "failures": failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate non-overlapping A4/A3 schematic floorplan from design_spec.json")
    ap.add_argument("--spec", type=Path, required=True, help="Path to design_spec.json")
    ap.add_argument("--sheet", choices=["A4", "A3"], default=None, help="Force P1 sheet size")
    ap.add_argument("--out", type=Path, default=None, help="Write floorplan JSON to file")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    plan = plan_floorplan(spec, force_sheet=args.sheet)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    else:
        print(f"Schematic Floorplan: {plan['pageCount']} page(s) | ok={plan['ok']}")
        for pg in plan["pages"]:
            print(f"  Page {pg['pageName']} ({pg['sheetSize']} {pg['width']}x{pg['height']}):")
            for b in pg["blocks"]:
                print(f"    - [{b['id']}] {b['title']:<26} rect=({b['x']},{b['y']}) {b['width']}x{b['height']}")
        for f in plan["failures"]:
            print(f"  [FAIL] {f}")
        print(f"RESULT: {'PASS' if plan['ok'] else 'FAIL'}")

    return 0 if plan["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
