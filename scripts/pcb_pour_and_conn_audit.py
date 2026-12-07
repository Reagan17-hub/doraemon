#!/usr/bin/env python3
"""
pcb_pour_and_conn_audit.py - PCB Real Copper Connectivity, 2L/4L Copper Pour & Stitching-Via Auditor (`eda_skill.py pcb-pour`).

Audits `pcb_snapshot.json` (plus optional `design_spec.json`) to guarantee every net is wired with
real copper and every required plane/GND layer has a valid inset copper pour:
  1. Zero Unrouted Airwires: fails if `ratlines > 0` or if multi-pin nets have zero copper tracks/pours.
  2. Real Copper Pour Verification:
     - 4L boards: requires solid pours on In1 (layer 15, GND) & In2 (layer 16, power) with >= 0.30 mm edge inset
       and 0 illegal signal tracks cutting across In1/In2.
     - 2L boards: requires real GND copper pour on Bottom (layer 2) or Top (layer 1) with >= 0.25 mm inset.
  3. GND Plane Stitching Vias: checks that poured boards include GND vias stitching copper layers together.
  4. RF Antenna Keepout Purity: flags pours or tracks intruding into declared `rf_keepout` bounding box.

Usage:
  python scripts/pcb_pour_and_conn_audit.py --snapshot pcb_snapshot.json [--spec design_spec.json] [--out-md PCB_POUR_CONN_AUDIT.md]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def _norm_layer(val) -> int:
    if isinstance(val, int):
        return val
    s = str(val or "").strip().lower()
    mapping = {
        "1": 1, "top": 1, "toplayer": 1, "l1": 1,
        "2": 2, "bottom": 2, "bottomlayer": 2, "l2": 2, "l4": 2,
        "15": 15, "in1": 15, "inner1": 15, "inner_1": 15,
        "16": 16, "in2": 16, "inner2": 16, "inner_2": 16,
    }
    return mapping.get(s, -1)


def _rect_overlap(a: dict, b: dict) -> bool:
    return not (a["x2"] <= b["x1"] or b["x2"] <= a["x1"] or a["y2"] <= b["y1"] or b["y2"] <= a["y1"])


def audit_pcb_pour_and_conn(snapshot: dict, spec: dict | None = None) -> dict:
    issues: list[str] = []
    warnings: list[str] = []

    board = snapshot.get("board") or {}
    layers = int(
        board.get("layers")
        or ((spec or {}).get("mechanical_and_stackup") or {}).get("layers")
        or 2
    )
    bw = float(board.get("width_mm") or ((spec or {}).get("mechanical_and_stackup") or {}).get("width_mm") or 0)
    bh = float(board.get("height_mm") or ((spec or {}).get("mechanical_and_stackup") or {}).get("height_mm") or 0)

    ratlines = int(snapshot.get("ratlines") or snapshot.get("unrouted_ratlines") or 0)
    if ratlines > 0:
        issues.append(f"{ratlines} unrouted ratline(s) remain: all PCB nets must be connected with real copper tracks or pours")

    tracks = snapshot.get("tracks") or []
    vias = snapshot.get("vias") or []
    pours = snapshot.get("pours") or []

    tracks_by_layer: dict[int, int] = {}
    routed_nets: set[str] = set()
    for t in tracks:
        lid = _norm_layer(t.get("layer"))
        tracks_by_layer[lid] = tracks_by_layer.get(lid, 0) + 1
        net = str(t.get("net") or "").strip().upper()
        if net:
            routed_nets.add(net)

    pours_by_layer: dict[int, list[dict]] = {}
    poured_nets: set[str] = set()
    for p in pours:
        lid = _norm_layer(p.get("layer"))
        pours_by_layer.setdefault(lid, []).append(p)
        net = str(p.get("net") or "").strip().upper()
        if net:
            poured_nets.add(net)
        inset = p.get("inset_mm")
        min_inset = 0.30 if lid in (15, 16) else 0.25
        if inset is not None and float(inset) < min_inset - 1e-6:
            issues.append(
                f"Copper pour '{p.get('name') or net}' on layer {lid} has inset {float(inset):.2f}mm < {min_inset:.2f}mm edge clearance"
            )
        if p.get("rebuilt") is False:
            issues.append(f"Copper pour '{p.get('name') or net}' on layer {lid} is stale (call rebuildAllCopperRegions())")

    # 1. Layer-specific copper pour requirements
    if layers >= 4:
        in1_pours = pours_by_layer.get(15, [])
        in2_pours = pours_by_layer.get(16, [])
        if not in1_pours:
            issues.append("4-layer board missing solid copper pour on In1 (layer 15, GND): run scripts/eda/pcb_pour_planes.js")
        if not in2_pours:
            issues.append("4-layer board missing solid copper pour on In2 (layer 16, Power): run scripts/eda/pcb_pour_planes.js")
        illegal_inner = tracks_by_layer.get(15, 0) + tracks_by_layer.get(16, 0)
        if illegal_inner > 0:
            issues.append(
                f"4-layer inner planes (In1/In2) contain {illegal_inner} signal track(s) splitting reference planes: "
                f"re-run pcb_autoroute_clean.js 2L->4L workaround"
            )
    else:
        gnd_2l = any(
            str(p.get("net") or "").strip().upper() in ("GND", "VSS", "AGND", "DGND")
            for lid in (1, 2)
            for p in pours_by_layer.get(lid, [])
        )
        if not gnd_2l:
            issues.append(
                "2-layer board has ZERO real GND copper pours on Top/Bottom: run scripts/eda/pcb_pour_planes.js to pour GND & reduce EMI"
            )

    # 2. Check GND stitching vias when copper pours exist
    gnd_vias = [v for v in vias if str(v.get("net") or "").strip().upper() in ("GND", "VSS", "AGND", "DGND")]
    if pours and len(gnd_vias) == 0:
        issues.append("Copper pours exist but 0 GND stitching vias found: run scripts/eda/pcb_gnd_via_fence.js or pcb_stitch_islands.js")
    elif pours and bw > 0 and bh > 0:
        area_cm2 = (bw * bh) / 100.0
        min_vias = max(2, int(area_cm2 / 10.0))
        if len(gnd_vias) < min_vias:
            warnings.append(f"Low GND stitching via count ({len(gnd_vias)} for {area_cm2:.1f} cm^2; >= {min_vias} recommended)")

    # 3. Check required nets from snapshot or spec have real copper tracks or pours
    expected_nets = [str(n).strip().upper() for n in (snapshot.get("expected_nets") or []) if str(n).strip()]
    missing_copper_nets = [n for n in expected_nets if n not in routed_nets and n not in poured_nets]
    if missing_copper_nets:
        issues.append(f"Nets with ZERO real copper tracks or pours: {', '.join(missing_copper_nets[:10])}")

    # 4. Optional RF antenna keepout purity check
    rf_keepout = snapshot.get("rf_keepout") or ((spec or {}).get("mechanical_and_stackup") or {}).get("rf_keepout")
    if isinstance(rf_keepout, dict) and all(k in rf_keepout for k in ("x1", "y1", "x2", "y2")):
        for p in pours:
            bbox = p.get("bbox_mm")
            if isinstance(bbox, dict) and all(k in bbox for k in ("x1", "y1", "x2", "y2")):
                if _rect_overlap(rf_keepout, bbox):
                    issues.append(
                        f"Copper pour '{p.get('name') or p.get('net')}' on layer {_norm_layer(p.get('layer'))} intrudes into RF antenna keepout zone!"
                    )

    return {
        "passed": len(issues) == 0,
        "results": {
            "layers": layers,
            "ratlines": ratlines,
            "total_tracks": len(tracks),
            "tracks_by_layer": tracks_by_layer,
            "total_pours": len(pours),
            "pours_by_layer": {str(k): len(v) for k, v in pours_by_layer.items()},
            "gnd_stitch_vias": len(gnd_vias),
        },
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="PCB real copper connectivity, 2L/4L pour & stitching-via auditor")
    ap.add_argument("--snapshot", type=Path, required=True, help="Path to pcb_snapshot.json")
    ap.add_argument("--spec", type=Path, default=None, help="Optional design_spec.json")
    ap.add_argument("--out-md", type=Path, default=None, help="Optional Markdown audit report path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    snap = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
    spec = json.loads(args.spec.read_text(encoding="utf-8-sig")) if args.spec and args.spec.exists() else None
    res = audit_pcb_pour_and_conn(snap, spec)

    if args.out_md:
        r = res["results"]
        lines = [
            "# PCB Real Copper Routing & Pour Audit",
            "",
            f"- **Verdict**: **{'PASS' if res['passed'] else 'FAIL'}**",
            f"- **Stackup**: `{r['layers']}L` | **Ratlines**: `{r['ratlines']}` | **Tracks**: `{r['total_tracks']}` | **Pours**: `{r['total_pours']}` | **GND Stitching Vias**: `{r['gnd_stitch_vias']}`",
            "",
        ]
        if res["issues"]:
            lines.append("## Blocking Issues")
            for i in res["issues"]:
                lines.append(f"- [FAIL] {i}")
            lines.append("")
        if res["warnings"]:
            lines.append("## Warnings")
            for w in res["warnings"]:
                lines.append(f"- [WARN] {w}")
            lines.append("")
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text("\n".join(lines), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        r = res["results"]
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[pcb-pour] {verdict} ({r['layers']}L) | ratlines={r['ratlines']} | tracks={r['total_tracks']} | "
            f"pours={r['total_pours']} ({r['pours_by_layer']}) | gnd_vias={r['gnd_stitch_vias']}"
        )
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
