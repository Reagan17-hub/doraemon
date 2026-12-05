#!/usr/bin/env python3
"""
lock_manager.py - Automated `design_lock.json` bootstrapper and audited ECO override manager.

Subcommands:
  init      Generate a baseline `design_lock.json` from `pcb_snapshot.json` (+ optional `design_spec.json`).
  override  Apply an explicit user-authorized ECO unlock/update to `design_lock.json`, bump revision,
            and append a structured audit entry to `eco_history`.

Usage:
  python lock_manager.py init --snapshot pcb_snapshot.json --spec design_spec.json --lock-components J1 J2 SW1 SW2 SW3 --lock-prefix D --out design_lock.json
  python lock_manager.py init --snapshot pcb_snapshot.json --lock-all --out design_lock.json
  python lock_manager.py override --lock design_lock.json --rev 1.1.0 --summary "Relocate J1 to left edge" --unlock-component J1 --refresh-from after_pcb_snapshot.json
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

CRITICAL_NET_PATTERNS = (
    r"^(5V|3V3|3\.3V|1V8|VBAT|VBUS|GND|AGND|DGND)$",
    r"^USB_(DP|DM|D\+|D-|CC1|CC2)$",
    r"^(SWDIO|SWCLK|NRST|BOOT0|BOOT1)$",
    r"^(I2C\d*_(SCL|SDA)|SPI\d*_(SCK|MOSI|MISO|CS))$",
)


def _is_critical_net(name: str) -> bool:
    u = name.upper()
    return any(re.match(pat, u) for pat in CRITICAL_NET_PATTERNS)


def _matches_prefix(des: str, prefixes: list[str]) -> bool:
    u = des.upper()
    for pref in prefixes:
        pu = pref.upper()
        if u.startswith(pu) and len(u) > len(pu) and u[len(pu)].isdigit():
            return True
    return False


def cmd_init(args: argparse.Namespace) -> int:
    snap = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
    spec = json.loads(args.spec.read_text(encoding="utf-8-sig")) if args.spec and args.spec.exists() else {}

    proj = spec.get("project") or {}
    outline = snap.get("board_outline") or {}
    stackup = snap.get("stackup") or {}

    explicit_set = {d.upper() for d in (args.lock_components or [])}
    prefixes = args.lock_prefix or []
    locked_comps = []
    for c in (snap.get("components") or []):
        des = str(c.get("designator") or "")
        if not des:
            continue
        if args.lock_all or des.upper() in explicit_set or _matches_prefix(des, prefixes):
            locked_comps.append({
                "designator": des,
                "layer": c.get("layer"),
                "x_mm": c.get("x_mm"),
                "y_mm": c.get("y_mm"),
                "rotation": c.get("rotation", 0),
                "tolerance_mm": args.comp_tol_mm,
                "reason": "Baseline mechanical/placement lock" if args.lock_all else "Explicitly locked interface/array part",
            })

    snap_nets = snap.get("nets") or []
    if args.lock_nets:
        locked_nets = sorted(set(args.lock_nets))
    else:
        locked_nets = sorted(n for n in snap_nets if _is_critical_net(n))

    # Extract budgets from design_spec.json if provided
    budgets: dict = {}
    cs = spec.get("cost_and_sourcing") or {}
    if cs.get("target_single_board_bom_usd") is not None:
        budgets["max_bom_cost_usd"] = cs["target_single_board_bom_usd"]
    pb = spec.get("power_budget") or {}
    if (pb.get("protection") or {}).get("hold_ma") is not None:
        budgets["max_5v_ma"] = pb["protection"]["hold_ma"]
    for r in (pb.get("rails") or []):
        if str(r.get("net", "")).upper() == "3V3" and r.get("max_current_ma") is not None:
            budgets["max_3v3_ma"] = r["max_current_ma"]

    lock_doc = {
        "schema_version": "1.0",
        "version": args.version,
        "project_uuid": args.project_uuid or proj.get("eda_project_uuid", ""),
        "project_name": args.project_name or proj.get("project_name", ""),
        "board_outline": {
            "width_mm": outline.get("width_mm"),
            "height_mm": outline.get("height_mm"),
            "tolerance_mm": args.outline_tol_mm,
        },
        "stackup": {
            "copper_layers": stackup.get("copper_layers", 2),
            "inner_planes": stackup.get("inner_planes") or {},
            "forbid_inner_signal_tracks": True,
        },
        "locked_components": locked_comps,
        "locked_nets": locked_nets,
        "budgets": budgets,
        "eco_history": [
            {
                "rev": args.version,
                "date": datetime.date.today().isoformat(),
                "summary": "Initial baseline lock bootstrapped from PCB snapshot",
                "unlocked_overrides": [],
            }
        ],
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(lock_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"Initialized {args.out}: outline={lock_doc['board_outline']['width_mm']}x{lock_doc['board_outline']['height_mm']}mm, "
        f"{lock_doc['stackup']['copper_layers']}L, locked_components={len(locked_comps)}, locked_nets={len(locked_nets)}"
    )
    return 0


def cmd_override(args: argparse.Namespace) -> int:
    lock = json.loads(args.lock.read_text(encoding="utf-8-sig"))
    overrides_recorded: list[str] = []

    unlock_comps = {d.upper() for d in (args.unlock_component or [])}
    if unlock_comps:
        before_n = len(lock.get("locked_components") or [])
        lock["locked_components"] = [
            c for c in (lock.get("locked_components") or [])
            if str(c.get("designator", "")).upper() not in unlock_comps
        ]
        removed = before_n - len(lock["locked_components"])
        overrides_recorded.append(f"Unlocked component(s): {sorted(unlock_comps)} (removed {removed} lock entries)")

    unlock_nets = set(args.unlock_net or [])
    if unlock_nets:
        lock["locked_nets"] = [n for n in (lock.get("locked_nets") or []) if n not in unlock_nets]
        overrides_recorded.append(f"Unlocked net(s): {sorted(unlock_nets)}")

    if args.unlock_outline:
        overrides_recorded.append("Unlocked board_outline for update")

    # Optionally re-lock updated coordinates/outline from post-ECO snapshot
    if args.refresh_from:
        snap = json.loads(args.refresh_from.read_text(encoding="utf-8-sig"))
        snap_map = {str(c.get("designator", "")).upper(): c for c in (snap.get("components") or [])}
        if args.unlock_outline and snap.get("board_outline"):
            lock["board_outline"]["width_mm"] = snap["board_outline"].get("width_mm")
            lock["board_outline"]["height_mm"] = snap["board_outline"].get("height_mm")
            overrides_recorded.append(
                f"Re-locked board_outline to {lock['board_outline']['width_mm']}x{lock['board_outline']['height_mm']}mm"
            )
        for des_u in sorted(unlock_comps):
            if des_u in snap_map:
                sc = snap_map[des_u]
                lock.setdefault("locked_components", []).append({
                    "designator": sc["designator"],
                    "layer": sc.get("layer"),
                    "x_mm": sc.get("x_mm"),
                    "y_mm": sc.get("y_mm"),
                    "rotation": sc.get("rotation", 0),
                    "tolerance_mm": 0.1,
                    "reason": f"Re-locked after ECO {args.rev}: {args.summary}",
                })
                overrides_recorded.append(f"Re-locked {sc['designator']} at ({sc.get('x_mm')},{sc.get('y_mm')}) L{sc.get('layer')}")

    lock["version"] = args.rev
    lock.setdefault("eco_history", []).append({
        "rev": args.rev,
        "date": datetime.date.today().isoformat(),
        "summary": args.summary,
        "unlocked_overrides": overrides_recorded,
    })

    out_path = args.out or args.lock
    out_path.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Updated lock {out_path} -> rev {args.rev} ({len(overrides_recorded)} override record(s))")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Bootstrap and manage design_lock.json across ECO revisions")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Bootstrap design_lock.json from pcb_snapshot.json")
    p_init.add_argument("--snapshot", type=Path, required=True)
    p_init.add_argument("--spec", type=Path)
    p_init.add_argument("--out", type=Path, required=True)
    p_init.add_argument("--version", default="1.0.0")
    p_init.add_argument("--project-uuid", default="")
    p_init.add_argument("--project-name", default="")
    p_init.add_argument("--lock-components", nargs="*", default=[])
    p_init.add_argument("--lock-prefix", nargs="*", default=[], help="Lock all designators with prefix+digits, e.g. D SW J")
    p_init.add_argument("--lock-all", action="store_true", help="Lock every component in snapshot")
    p_init.add_argument("--lock-nets", nargs="*", default=[])
    p_init.add_argument("--outline-tol-mm", type=float, default=0.05)
    p_init.add_argument("--comp-tol-mm", type=float, default=0.1)
    p_init.set_defaults(func=cmd_init)

    p_ov = sub.add_parser("override", help="Record an audited ECO override in design_lock.json")
    p_ov.add_argument("--lock", type=Path, required=True)
    p_ov.add_argument("--out", type=Path, help="Optional output path (defaults to overwriting --lock)")
    p_ov.add_argument("--rev", required=True, help="New lock revision, e.g. 1.1.0")
    p_ov.add_argument("--summary", required=True, help="Human-readable ECO reason")
    p_ov.add_argument("--unlock-component", nargs="*", default=[])
    p_ov.add_argument("--unlock-net", nargs="*", default=[])
    p_ov.add_argument("--unlock-outline", action="store_true")
    p_ov.add_argument("--refresh-from", type=Path, help="Post-ECO pcb_snapshot.json to re-lock updated positions/outline")
    p_ov.set_defaults(func=cmd_override)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
