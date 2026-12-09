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
import math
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
    for prefix in ("inner_", "inner", "in"):
        if s.startswith(prefix) and s[len(prefix):].isdigit():
            return 14 + int(s[len(prefix):])
    return int(s) if s.isdigit() else mapping.get(s, -1)


def _rect_overlap(a: dict, b: dict) -> bool:
    return not (a["x2"] <= b["x1"] or b["x2"] <= a["x1"] or a["y2"] <= b["y1"] or b["y2"] <= a["y1"])


def _bbox(value) -> dict | None:
    if not isinstance(value, dict):
        return None
    try:
        box = {key: float(value[key]) for key in ("x1", "y1", "x2", "y2")}
    except (KeyError, TypeError, ValueError):
        return None
    if all(map(math.isfinite, box.values())) and box["x1"] < box["x2"] and box["y1"] < box["y2"]:
        return box
    return None


def _track_points(track: dict) -> tuple[float, ...] | None:
    try:
        points = tuple(float(track[key]) for key in ("x1_mm", "y1_mm", "x2_mm", "y2_mm"))
    except (KeyError, TypeError, ValueError):
        return None
    return points if all(map(math.isfinite, points)) else None


def _segment_hits_rect(points: tuple[float, ...], box: dict) -> bool:
    x1, y1, x2, y2 = points
    lo, hi = 0.0, 1.0
    for start, end, low, high in ((x1, x2, box["x1"], box["x2"]), (y1, y2, box["y1"], box["y2"])):
        if start == end:
            if not low <= start <= high:
                return False
            continue
        near, far = sorted(((low - start) / (end - start), (high - start) / (end - start)))
        lo, hi = max(lo, near), min(hi, far)
    return lo <= hi


def _union_area(boxes: list[dict]) -> float:
    xs = sorted({box[key] for box in boxes for key in ("x1", "x2")})
    area = 0.0
    for left, right in zip(xs, xs[1:]):
        intervals = sorted((b["y1"], b["y2"]) for b in boxes if b["x1"] < right and b["x2"] > left)
        top = -math.inf
        for low, high in intervals:
            area += (right - left) * max(0.0, high - max(top, low))
            top = max(top, high)
    return area


def audit_pcb_pour_and_conn(snapshot: dict, spec: dict | None = None, *,
                            min_trace_mm: float = 0.127, split_gap_mm: float | None = None) -> dict:
    issues: list[str] = []
    warnings: list[str] = []

    board = snapshot.get("board") or {}
    outline = snapshot.get("board_outline") or {}
    stackup = snapshot.get("stackup") or {}
    mechanical = (spec or {}).get("mechanical_and_stackup") or {}
    layers = int(board.get("layers") or stackup.get("copper_layers") or mechanical.get("layers") or 2)
    bw = float(board.get("width_mm") or outline.get("width_mm") or mechanical.get("width_mm") or 0)
    bh = float(board.get("height_mm") or outline.get("height_mm") or mechanical.get("height_mm") or 0)
    if split_gap_mm is None:
        split_gap_mm = float(snapshot.get("split_gap_mm", mechanical.get("split_gap_mm", 0.25)))

    ratlines = int(snapshot.get("ratlines") or snapshot.get("unrouted_ratlines") or 0)
    if ratlines > 0:
        issues.append(f"{ratlines} unrouted ratline(s) remain: all PCB nets must be connected with real copper tracks or pours")

    tracks = snapshot.get("tracks") or []
    vias = snapshot.get("vias") or []
    pours = snapshot.get("pours") or []

    tracks_by_layer: dict[int, int] = {}
    routed_nets: set[str] = set()
    for i, t in enumerate(tracks, 1):
        width = float(t.get("width_mm") or 0)
        if 0 < width < min_trace_mm - 1e-9:
            issues.append(f"Track {i} ({t.get('net')}) width {width:.4f} mm < minimum {min_trace_mm:.4f} mm")
        points = _track_points(t)
        if t.get("length_mm") == 0 or (points and points[:2] == points[2:]):
            warnings.append(f"Track {i} ({t.get('net')}) has zero length")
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
        min_inset = 0.30 if 15 <= lid <= 46 else 0.25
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

    # Compare copper envelopes per layer and compute per-plane coverage.
    ground_nets = {"GND", "VSS", "AGND", "DGND"}
    coverage_by_plane = {}
    for lid, layer_pours in pours_by_layer.items():
        if lid not in (1, 2) and not 15 <= lid <= 46:
            continue
        with_bounds = [(p, _bbox(p.get("bbox_mm"))) for p in layer_pours]
        with_bounds = [(p, box) for p, box in with_bounds if box is not None]
        for i, (p, a) in enumerate(with_bounds):
            net = str(p.get("net") or "").strip().upper()
            for q, b in with_bounds[i + 1:]:
                other = str(q.get("net") or "").strip().upper()
                if not net or not other or net == other:
                    continue
                dx = max(0.0, a["x1"] - b["x2"], b["x1"] - a["x2"])
                dy = max(0.0, a["y1"] - b["y2"], b["y1"] - a["y2"])
                if _rect_overlap(a, b) or math.hypot(dx, dy) < split_gap_mm - 1e-9:
                    issues.append(f"Split-plane overlap or clearance violation on layer {lid}: {net} / {other}")
        if bw > 0 and bh > 0:
            for net in {str(p.get("net") or "").strip().upper() for p, _ in with_bounds}:
                if net in ground_nets or lid >= 15:
                    boxes = [box for p, box in with_bounds if str(p.get("net") or "").strip().upper() == net]
                    coverage_by_plane[lid, net] = min(100.0, 100 * _union_area(boxes) / (bw * bh))

    main_layers = {15} if layers >= 4 else {1, 2}
    main_coverage = [pct for (lid, net), pct in coverage_by_plane.items() if lid in main_layers and net in ground_nets]
    coverage = max(main_coverage or list(coverage_by_plane.values()), default=None)
    if main_coverage and max(main_coverage) < 25:
        warnings.append(f"Main GND pour covers only {max(main_coverage):.1f}% of board area")

    raw_keepout = snapshot.get("rf_keepout") or mechanical.get("rf_keepout")
    rf_keepout = _bbox(raw_keepout)
    if rf_keepout is None and isinstance(raw_keepout, dict) and bw > 0 and bh > 0:
        depth = float(raw_keepout.get("depthMm", raw_keepout.get("depth_mm", 0)))
        x, y = float(outline.get("min_x_mm", 0)), float(outline.get("min_y_mm", 0))
        rect = {"x1": x, "y1": y, "x2": x + bw, "y2": y + bh}
        edge = str(raw_keepout.get("edge", "")).lower()
        if depth > 0 and edge in {"left", "right", "top", "bottom"}:
            key, value = {"left": ("x2", x + depth), "right": ("x1", x + bw - depth),
                          "top": ("y1", y + bh - depth), "bottom": ("y2", y + depth)}[edge]
            rect[key] = value
            rf_keepout = rect
    if rf_keepout:
        for p in pours:
            bbox = _bbox(p.get("bbox_mm"))
            if bbox and _rect_overlap(rf_keepout, bbox):
                issues.append(f"Copper pour '{p.get('name') or p.get('net')}' on layer "
                              f"{_norm_layer(p.get('layer'))} intrudes into RF antenna keepout zone!")
        for i, t in enumerate(tracks, 1):
            points = _track_points(t)
            if points and _segment_hits_rect(points, rf_keepout):
                issues.append(f"Copper track {i} ({t.get('net')}) intrudes into RF antenna keepout zone!")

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
            "pour_coverage_pct": round(coverage, 2) if coverage is not None else None,
            "pour_coverage_by_plane_pct": {f"{lid}:{net}": round(pct, 2)
                                            for (lid, net), pct in sorted(coverage_by_plane.items())},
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
    ap.add_argument("--min-trace-mm", type=float, default=0.127, help="Minimum copper trace width in mm")
    ap.add_argument("--split-gap-mm", type=float, help="Minimum different-net split-plane gap in mm (default 0.25)")
    args = ap.parse_args()
    for option in (args.min_trace_mm, args.split_gap_mm):
        if option is not None and (not math.isfinite(option) or option < 0):
            ap.error("trace width and split-plane gap must be finite and nonnegative")

    snap = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
    spec = json.loads(args.spec.read_text(encoding="utf-8-sig")) if args.spec and args.spec.exists() else None
    res = audit_pcb_pour_and_conn(snap, spec, min_trace_mm=args.min_trace_mm, split_gap_mm=args.split_gap_mm)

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
