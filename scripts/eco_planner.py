#!/usr/bin/env python3
"""
eco_planner.py - Automated ECO blast-radius analyzer, lock-conflict detector,
`apply_pcb_locks.js` config generator, and schematic `Unique ID` preservation guard.

Subcommands:
  plan        Analyze a proposed ECO against the current Protel 2.0 netlist & `design_lock.json`:
                - Computes exact touched components, affected nets, and 1-hop neighbor components.
                - Flags any direct conflict with `locked_components` or `locked_nets`.
                - Emits ready-to-use `globalThis.__ECO_UNLOCK__` JSON for `scripts/eda/apply_pcb_locks.js`.
  check-uids  Compare pre-ECO and post-ECO `sch_manifest.json` (from `export_sch_audit.js`) BEFORE
              calling `pcb_Document.importChanges()` to guarantee zero unaffected components lost
              or mutated their `Unique ID` (preventing accidental PCB footprint deletion).

Usage:
  python eco_planner.py plan --net PromptBadge_NET.net --lock design_lock.json --touch-components U2 R5 --touch-nets 3V3 --add-nets BUZZ_PWM
  python eco_planner.py check-uids --before before_sch_manifest.json --after after_sch_manifest.json --allow-replaced R5
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Reuse Protel 2.0 parser from sibling netlist_audit.py
sys.path.insert(0, str(Path(__file__).resolve().parent))
from netlist_audit import parse_protel2  # noqa: E402


def cmd_plan(args: argparse.Namespace) -> int:
    net_data = parse_protel2(args.net)
    lock = json.loads(args.lock.read_text(encoding="utf-8-sig")) if args.lock and args.lock.exists() else {}

    comps = net_data["components"]
    nets = net_data["nets"]

    # Build reverse index: designator -> set of nets
    comp_to_nets: dict[str, set[str]] = {}
    net_to_comps: dict[str, set[str]] = {}
    for net_name, pins in nets.items():
        cset: set[str] = set()
        for pin in pins:
            des = pin.split("-", 1)[0]
            cset.add(des)
            comp_to_nets.setdefault(des, set()).add(net_name)
        net_to_comps[net_name] = cset

    touched_comps = {c.strip() for c in (args.touch_components or []) if c.strip()}
    touched_nets = {n.strip() for n in (args.touch_nets or []) if n.strip()}
    added_nets = {n.strip() for n in (args.add_nets or []) if n.strip()}
    added_comps = {c.strip() for c in (args.add_components or []) if c.strip()}

    # Expand blast radius: nets attached to touched components
    affected_nets = set(touched_nets) | set(added_nets)
    for c in touched_comps:
        affected_nets |= comp_to_nets.get(c, set())

    # 1-hop neighbor components that share a touched/affected non-power net
    power_rails = {"GND", "AGND", "DGND", "5V", "3V3", "3.3V", "1V8", "VBUS", "VBAT"}
    signal_affected_nets = {n for n in affected_nets if n.upper() not in power_rails}
    neighbor_comps: set[str] = set()
    for n in signal_affected_nets:
        neighbor_comps |= net_to_comps.get(n, set())
    neighbor_comps -= touched_comps

    # Check conflicts with design_lock.json
    locked_comp_map = {str(c.get("designator", "")): c for c in (lock.get("locked_components") or [])}
    locked_nets_set = set(lock.get("locked_nets") or [])

    comp_conflicts = []
    for c in sorted(touched_comps):
        if c in locked_comp_map:
            comp_conflicts.append({
                "designator": c,
                "reason": locked_comp_map[c].get("reason", "Locked in design_lock.json"),
            })

    net_conflicts = sorted(n for n in affected_nets if n in locked_nets_set)

    # Ready-to-use apply_pcb_locks.js unlock config
    unlock_designators = sorted(touched_comps | added_comps)
    unlock_nets = sorted(signal_affected_nets | (touched_nets & power_rails))
    apply_locks_cfg = {
        "designators": unlock_designators,
        "nets": unlock_nets,
        "deleteUnlockedNetTracks": bool(args.reroute_affected),
    }

    unknown_comps = sorted(c for c in touched_comps if c not in comps)
    report = {
        "ok": len(comp_conflicts) == 0,
        "touchedComponents": sorted(touched_comps),
        "addedComponents": sorted(added_comps),
        "unknownComponentsInNetlist": unknown_comps,
        "affectedNets": sorted(affected_nets),
        "signalAffectedNets": sorted(signal_affected_nets),
        "oneHopNeighborComponents": sorted(neighbor_comps),
        "lockConflicts": {
            "lockedComponents": comp_conflicts,
            "lockedNets": net_conflicts,
            "requiresExplicitOverride": len(comp_conflicts) > 0,
        },
        "applyPcbLocksConfig": apply_locks_cfg,
        "applyPcbLocksJsHeader": f"globalThis.__ECO_UNLOCK__ = {json.dumps(apply_locks_cfg)};",
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=== ECO Blast-Radius Plan ===")
        print(f"Touched Components: {report['touchedComponents']} | Added: {report['addedComponents']}")
        print(f"Affected Nets ({len(report['affectedNets'])}): {report['affectedNets']}")
        print(f"1-Hop Signal Neighbors ({len(report['oneHopNeighborComponents'])}): {report['oneHopNeighborComponents'][:20]}")
        if unknown_comps:
            print(f"[WARN] Components not found in current netlist: {unknown_comps}")
        if comp_conflicts:
            print(f"[CONFLICT] Touches LOCKED components (confirm override via lock_manager.py): {comp_conflicts}")
        if net_conflicts:
            print(f"[NOTICE] Touches locked nets (must preserve all existing pins): {net_conflicts}")
        print(f"JS Lock Header: {report['applyPcbLocksJsHeader']}")
        print(f"RESULT: {'CLEAN (no locked-component override needed)' if report['ok'] else 'CONFLICT (explicit user override required)'}")

    return 0 if (report["ok"] or args.allow_conflicts) else 2


def _load_uid_map(manifest_path: Path) -> dict[str, dict]:
    data = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    comps = data.get("components") if isinstance(data, dict) else data
    out: dict[str, dict] = {}
    for c in (comps or []):
        des = str(c.get("designator") or "").strip()
        if des:
            out[des] = {
                "uniqueId": str(c.get("uniqueId") or "").strip(),
                "lcsc": str(c.get("lcsc") or "").strip(),
                "pageName": str(c.get("pageName") or "").strip(),
            }
    return out


def cmd_check_uids(args: argparse.Namespace) -> int:
    before = _load_uid_map(args.before)
    after = _load_uid_map(args.after)

    allow_removed = {d.strip().upper() for d in (args.allow_removed or [])}
    allow_replaced = {d.strip().upper() for d in (args.allow_replaced or [])}

    uid_changed: list[dict] = []
    unexpected_removed: list[str] = []
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))

    for d in removed:
        if d.upper() not in allow_removed:
            unexpected_removed.append(d)

    for d in sorted(set(before) & set(after)):
        bu, au = before[d]["uniqueId"], after[d]["uniqueId"]
        if bu and au and bu != au and d.upper() not in allow_replaced:
            uid_changed.append({"designator": d, "beforeUid": bu, "afterUid": au})

    failures: list[str] = []
    if uid_changed:
        failures.append(
            f"{len(uid_changed)} unaffected component(s) mutated Unique ID (risk of PCB footprint deletion on importChanges!): "
            f"{[x['designator'] for x in uid_changed[:15]]}"
        )
    if unexpected_removed:
        failures.append(f"{len(unexpected_removed)} component(s) unexpectedly removed: {unexpected_removed[:15]}")

    report = {
        "ok": len(failures) == 0,
        "beforeCount": len(before),
        "afterCount": len(after),
        "addedComponents": added,
        "removedComponents": removed,
        "uidChangedViolations": uid_changed,
        "unexpectedRemoved": unexpected_removed,
        "failures": failures,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Unique ID Guard: before={len(before)} -> after={len(after)} | +Added={added} | -Removed={removed}")
        for f in failures:
            print(f"[FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="ECO blast-radius planner and schematic Unique ID preservation guard")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="Compute ECO blast radius, lock conflicts, and apply_pcb_locks.js config")
    p_plan.add_argument("--net", type=Path, required=True, help="Current Protel 2.0 .net file")
    p_plan.add_argument("--lock", type=Path, help="Path to design_lock.json")
    p_plan.add_argument("--touch-components", nargs="*", default=[], help="Existing designators being modified/replaced/removed")
    p_plan.add_argument("--add-components", nargs="*", default=[], help="New designators being added")
    p_plan.add_argument("--touch-nets", nargs="*", default=[], help="Existing nets being tapped or modified")
    p_plan.add_argument("--add-nets", nargs="*", default=[], help="Brand new nets being introduced")
    p_plan.add_argument("--reroute-affected", action="store_true", help="Set deleteUnlockedNetTracks=true in JS config")
    p_plan.add_argument("--allow-conflicts", action="store_true", help="Exit 0 even when locked-component conflicts are reported")
    p_plan.add_argument("--json", action="store_true")
    p_plan.set_defaults(func=cmd_plan)

    p_uid = sub.add_parser("check-uids", help="Verify unaffected schematic components preserved their Unique IDs")
    p_uid.add_argument("--before", type=Path, required=True, help="Pre-ECO sch_manifest.json")
    p_uid.add_argument("--after", type=Path, required=True, help="Post-ECO sch_manifest.json")
    p_uid.add_argument("--allow-removed", nargs="*", default=[], help="Designators intentionally removed")
    p_uid.add_argument("--allow-replaced", nargs="*", default=[], help="Designators allowed to receive a new Unique ID (e.g. non-pin-compatible swap)")
    p_uid.add_argument("--json", action="store_true")
    p_uid.set_defaults(func=cmd_check_uids)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
