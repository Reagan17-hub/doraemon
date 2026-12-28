#!/usr/bin/env python3
"""
sch_plan_diff.py - Declarative schematic blueprint diff & surgical Mode B ECO patch compiler.

Compares a baseline `before_plan.json` against an updated `after_plan.json` and emits an
exact, `Unique ID`-preserving `sch_eco.json` directly consumable by `scripts/eda/apply_sch_eco.js`:
  - Same designator, changed LCSC ID -> `replace: [{ designator, lcsc, fromLcsc }]`
  - Newly added designators          -> `addComponents: [...]`
  - Deleted designators              -> `removeDesignators: [...]`
  - Newly added orthogonal wires     -> `addConnections: [...]`
  - Newly added buses                -> `addBuses: [...]`
  - Moved/rotated components         -> flagged in `movedComponents` advisory
  - Optional `--lock design_lock.json`: exits with code 2 (LOCK CONFLICT) if any locked
    component is replaced or removed without an authorized lock override.

Usage:
  python scripts/sch_plan_diff.py --before P1_v1.json --after P1_v2.json [--lock design_lock.json] --out-eco sch_eco.json [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from draft_support.catalogue import resolve


def _conn_key(c: dict) -> tuple[str, str, str]:
    return (
        str(c.get("net") or "").strip(),
        str(c.get("from") or "").strip().upper(),
        str(c.get("to") or "").strip().upper(),
    )


def _bus_key(b: dict) -> tuple[str, str, int, tuple[str, ...]]:
    return (
        str(b.get("net") or "").strip(),
        str(b.get("axis") or "H").upper(),
        int(round(float(b.get("fixed", 0)))),
        tuple(sorted(str(t).strip().upper() for t in (b.get("taps") or []))),
    )


def diff_plans(before: dict, after: dict, lock_data: dict | None = None) -> tuple[dict, dict]:
    b_comps = {str(c.get("designator", "")).strip(): c for c in (before.get("components") or []) if c.get("designator")}
    a_comps = {str(c.get("designator", "")).strip(): c for c in (after.get("components") or []) if c.get("designator")}

    replace: list[dict] = []
    add_components: list[dict] = []
    remove_designators: list[str] = []
    moved_components: list[dict] = []

    for des, ac in sorted(a_comps.items()):
        identity = resolve(ac)
        if des not in b_comps:
            add_components.append({
                "designator": des,
                **identity,
                "x": ac.get("x", 0),
                "y": ac.get("y", 0),
                "rotation": ac.get("rotation", 0),
                "anchorParityX": ac.get("anchorParityX", "even10"),
                "anchorParityY": ac.get("anchorParityY", "even10"),
                **({"hideName": True} if ac.get("hideName") else {}),
            })
        else:
            bc = b_comps[des]
            old_lcsc = str(bc.get("lcsc") or "").upper()
            new_lcsc = str(ac.get("lcsc") or "").upper()
            if old_lcsc != new_lcsc:
                replace.append({"designator": des, **identity, "fromLcsc": old_lcsc})
            elif bc.get("footprint") and ac.get("footprint") != bc["footprint"]:
                raise ValueError(f"{des}: review footprint change before applying ECO")
            if (
                float(bc.get("x", 0)) != float(ac.get("x", 0))
                or float(bc.get("y", 0)) != float(ac.get("y", 0))
                or float(bc.get("rotation", 0)) != float(ac.get("rotation", 0))
            ):
                moved_components.append({
                    "designator": des,
                    "before": {"x": bc.get("x"), "y": bc.get("y"), "rotation": bc.get("rotation", 0)},
                    "after": {"x": ac.get("x"), "y": ac.get("y"), "rotation": ac.get("rotation", 0)},
                })

    for des in sorted(b_comps):
        if des not in a_comps:
            remove_designators.append(des)

    b_conn_keys = {_conn_key(c) for c in (before.get("connections") or [])}
    add_connections = [c for c in (after.get("connections") or []) if _conn_key(c) not in b_conn_keys]
    removed_connections = [
        c for c in (before.get("connections") or [])
        if _conn_key(c) not in {_conn_key(x) for x in (after.get("connections") or [])}
    ]

    b_bus_keys = {_bus_key(b) for b in (before.get("buses") or [])}
    add_buses = [b for b in (after.get("buses") or []) if _bus_key(b) not in b_bus_keys]

    # Check lock conflicts against design_lock.json if provided
    lock_conflicts: list[str] = []
    if lock_data:
        locked_comps = set()
        for lc in (lock_data.get("locked_components") or []):
            d = str(lc.get("designator") or "").strip() if isinstance(lc, dict) else str(lc).strip()
            if d:
                locked_comps.add(d)
        for r in replace:
            if r["designator"] in locked_comps:
                lock_conflicts.append(
                    f"Locked component '{r['designator']}' cannot be replaced ({r['fromLcsc']} -> {r['lcsc']}) without lock_manager.py override"
                )
        for d in remove_designators:
            if d in locked_comps:
                lock_conflicts.append(
                    f"Locked component '{d}' cannot be removed without lock_manager.py override"
                )

    eco_patch = {
        "pageName": after.get("pageName") or before.get("pageName") or "P1",
        "replace": replace,
        "addComponents": add_components,
        "addConnections": add_connections,
        "addBuses": add_buses,
        "removeDesignators": remove_designators,
    }
    summary = {
        "ok": len(lock_conflicts) == 0,
        "pageName": eco_patch["pageName"],
        "replaceCount": len(replace),
        "addComponentCount": len(add_components),
        "removeComponentCount": len(remove_designators),
        "addConnectionCount": len(add_connections),
        "removedConnectionCount": len(removed_connections),
        "addBusCount": len(add_buses),
        "movedComponents": moved_components,
        "lockConflicts": lock_conflicts,
    }
    return eco_patch, summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Declarative schematic plan diff & surgical ECO patch compiler")
    ap.add_argument("--before", type=Path, required=True, help="Baseline sch_page_plan.json")
    ap.add_argument("--after", type=Path, required=True, help="Updated sch_page_plan.json")
    ap.add_argument("--lock", type=Path, help="Optional design_lock.json to enforce locked component protection")
    ap.add_argument("--out-eco", type=Path, help="Optional output path for apply_sch_eco.js __SCH_ECO__ JSON")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    before = json.loads(args.before.read_text(encoding="utf-8-sig"))
    after = json.loads(args.after.read_text(encoding="utf-8-sig"))
    lock_data = json.loads(args.lock.read_text(encoding="utf-8-sig")) if args.lock else None

    try:
        eco_patch, summary = diff_plans(before, after, lock_data=lock_data)
    except ValueError as exc:
        ap.error(str(exc))

    if args.out_eco and summary["ok"]:
        args.out_eco.parent.mkdir(parents=True, exist_ok=True)
        args.out_eco.write_text(json.dumps(eco_patch, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps({"summary": summary, "ecoPatch": eco_patch}, ensure_ascii=False, indent=2))
    else:
        print(
            f"Schematic Plan Diff ({summary['pageName']}): "
            f"replace={summary['replaceCount']}, add={summary['addComponentCount']}, "
            f"remove={summary['removeComponentCount']}, +conns={summary['addConnectionCount']}, "
            f"+buses={summary['addBusCount']}"
        )
        for r in eco_patch["replace"]:
            print(f"  [REPLACE] {r['designator']}: {r['fromLcsc']} -> {r['lcsc']} (Unique ID preserved)")
        for a in eco_patch["addComponents"]:
            print(f"  [ADD]     {a['designator']} ({a['lcsc']}) @ ({a['x']},{a['y']})")
        for d in eco_patch["removeDesignators"]:
            print(f"  [REMOVE]  {d}")
        for m in summary["movedComponents"]:
            print(f"  [MOVED]   {m['designator']}: {m['before']} -> {m['after']}")
        for c in summary["lockConflicts"]:
            print(f"  [LOCK CONFLICT] {c}")
        if args.out_eco and summary["ok"]:
            print(f"Surgical ECO patch written -> {args.out_eco}")
        print(f"RESULT: {'CLEAN' if summary['ok'] else 'LOCK_CONFLICT'}")

    return 0 if summary["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
