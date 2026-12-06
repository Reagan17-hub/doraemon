#!/usr/bin/env python3
"""
test_fixture_gen.py - Pogo-Pin Bed-of-Nails Production Test Fixture & OpenSCAD Generator (`eda_skill.py jig-plan`).

Automates factory ICT / FCT bed-of-nails test jig planning from `design_spec.json`,
`pcb_placement_plan.json`, and/or explicit probe coordinates (`--probes`):
  1. Extracts existing `TP*` test points from placement or synthesizes a collision-free bottom-side
     pogo-pin grid covering actual `power_budget.rails`, dual-GND return, and `pin_allocation.pins`
     debug/bus nets (NRST, SWD/UART, I2C, CAN).
  2. Audits pairwise probe-to-probe pitch against `--min-pitch-mm` (default 2.54 mm for P75-E2/P100),
     board-edge keepout clearance (`--edge-keepout-mm`, default 3.0 mm), Bottom-side component courtyard
     collisions, and mounting-hole / alignment-pin keepout clearance.
  3. Emits a parametric 3D-printable OpenSCAD fixture (`pogo_jig.scad`) with PCB recess cradle,
     alignment guide pins, receptacle drill holes (e.g. R75-2S 1.32 mm), and bottom wire-channel.
  4. Emits a manufacturing & assembly report (`POGO_JIG_SPEC.md`) with probe coordinate table & jig BOM.

Usage:
  python scripts/test_fixture_gen.py --spec design_spec.json --placement pcb_placement_plan.json --out-scad pogo_jig.scad --out-md POGO_JIG_SPEC.md
  python scripts/test_fixture_gen.py --spec design_spec.json --probes probes.json --min-pitch-mm 2.54 --json
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

PROBE_SPECS = {
    "P50-B1": {"receptacle": "R50-2W", "drill_mm": 0.90, "min_pitch_mm": 1.27, "max_current_a": 2.0, "tip": "Spear (via/pad)"},
    "P75-E2": {"receptacle": "R75-2S", "drill_mm": 1.32, "min_pitch_mm": 1.91, "max_current_a": 3.0, "tip": "Conical 90-deg (test pad)"},
    "P100-E2": {"receptacle": "R100-2S", "drill_mm": 1.70, "min_pitch_mm": 2.54, "max_current_a": 3.0, "tip": "Conical 90-deg (heavy duty)"},
}


def _collect_targets(spec: dict) -> list[tuple[str, str]]:
    """Collect power rails & key debug/bus nets directly from design_spec.json."""
    targets: list[tuple[str, str]] = [("GND_A", "Power Return"), ("GND_B", "Power Return (Kelvin)")]
    seen = {"GND", "GND_A", "GND_B"}

    rails = (spec.get("power_budget") or {}).get("rails") or (spec.get("power_architecture") or {}).get("rails") or []
    if isinstance(rails, list):
        for r in rails:
            name = str(r.get("net") or r.get("name") or r.get("rail") or "").strip()
            if name and name.upper() not in seen:
                seen.add(name.upper())
                v = r.get("voltage_v", "?")
                targets.append((name, f"Power Rail ({v}V)"))
    elif isinstance(rails, dict):
        for k in rails.keys():
            if k.upper() not in seen:
                seen.add(k.upper())
                targets.append((str(k), "Power Rail"))

    if len(targets) <= 2:
        for fallback_net, role in (("VBUS_5V", "Power Input"), ("3V3", "Main Logic Rail")):
            seen.add(fallback_net)
            targets.append((fallback_net, role))

    pins = (spec.get("pin_allocation") or {}).get("pins") or []
    priority_buses = ("SYS", "SWD", "DBG", "I2C", "CAN", "RS485")
    for p in pins:
        net = str(p.get("net") or "").strip()
        bus = str(p.get("bus") or "").upper()
        role = str(p.get("role") or "").upper()
        if not net or net.upper() in seen:
            continue
        if any(bus.startswith(b) for b in priority_buses) or role in ("NRST", "SWDIO", "SWCLK", "UART_TX", "UART_RX", "BOOT0", "SDA", "SCL"):
            seen.add(net.upper())
            targets.append((net, f"{bus or 'SIG'} ({p.get('role') or 'Test'})"))
            if len(targets) >= 14:
                break

    if len(targets) <= 4:
        for fallback_net, role in (
            ("NRST", "Reset / Recovery"),
            ("SWDIO_TX", "Debug / Flash Data"),
            ("SWCLK_RX", "Debug / Flash Clock"),
            ("I2C_SDA", "Bus Sanity SDA"),
            ("I2C_SCL", "Bus Sanity SCL"),
        ):
            if fallback_net not in seen:
                seen.add(fallback_net)
                targets.append((fallback_net, role))
    return targets


def _bottom_obstacles(placement: dict) -> list[dict]:
    obs = []
    for item in (placement.get("placements") or []):
        des = str(item.get("designator") or "")
        if des.upper().startswith("TP"):
            continue
        layer = str(item.get("layer", "Top")).lower()
        if layer.startswith("b"):
            obs.append({
                "designator": des,
                "x_mm": float(item.get("x_mm", 0.0)),
                "y_mm": float(item.get("y_mm", 0.0)),
                "w_mm": max(1.0, float(item.get("w_mm", 2.0))),
                "h_mm": max(1.0, float(item.get("h_mm", 1.5))),
            })
    return obs


def _point_hits_obstacle(
    x: float,
    y: float,
    pad_r: float,
    bottom_obs: list[dict],
    holes: list[dict],
    part_clearance: float = 0.8,
) -> tuple[str | None, str]:
    for ob in bottom_obs:
        hw = ob["w_mm"] / 2.0 + pad_r + part_clearance
        hh = ob["h_mm"] / 2.0 + pad_r + part_clearance
        if abs(x - ob["x_mm"]) < hw and abs(y - ob["y_mm"]) < hh:
            return (
                "BOTTOM_PART_COLLISION",
                f"collides with bottom-side component {ob['designator']} at ({ob['x_mm']:.2f}, {ob['y_mm']:.2f}) mm",
            )
    for h in holes:
        hx = float(h.get("x_mm", h.get("x", 0.0)))
        hy = float(h.get("y_mm", h.get("y", 0.0)))
        hr = float(h.get("dia_mm", h.get("diameter_mm", 3.0))) / 2.0 + pad_r + 1.0
        if math.hypot(x - hx, y - hy) < hr:
            return (
                "HOLE_COLLISION",
                f"violates mounting-hole/alignment-pin keepout at ({hx:.2f}, {hy:.2f}) mm (r={hr:.2f} mm)",
            )
    return (None, "")


def _synthesize_probes(
    spec: dict,
    bw: float,
    bh: float,
    pitch: float,
    margin: float,
    bottom_obs: list[dict],
    holes: list[dict],
) -> list[dict]:
    """Generate a clean bottom-side test-point grid avoiding bottom parts & mounting holes."""
    targets = _collect_targets(spec)
    step = max(pitch, 3.2)
    pad_r = 0.6
    x_min = margin + 2.0
    x_max = bw - margin - 1.0
    y_min = margin + 2.0
    y_max = bh - margin - 1.0

    candidates: list[tuple[float, float]] = []
    y = y_min
    while y <= y_max + 1e-6:
        x = x_min
        while x <= x_max + 1e-6:
            hit_type, _ = _point_hits_obstacle(x, y, pad_r, bottom_obs, holes)
            if hit_type is None:
                candidates.append((round(x, 2), round(y, 2)))
            x += step
        y += step

    probes: list[dict] = []
    for idx, (net, role) in enumerate(targets):
        if idx < len(candidates):
            px, py = candidates[idx]
        else:
            px = round(min(x_max, x_min + (idx % 6) * step), 2)
            py = round(min(y_max, y_min + (idx // 6) * step), 2)
        probes.append({
            "id": f"TP{idx + 1}",
            "net": net,
            "role": role,
            "x_mm": px,
            "y_mm": py,
            "pad_dia_mm": 1.2,
            "source": "auto_synthesized",
        })
    return probes


def _extract_probes(
    spec: dict,
    placement: dict,
    explicit_probes: list[dict] | None,
    min_pitch: float,
    margin: float,
    bw: float,
    bh: float,
    bottom_obs: list[dict],
    holes: list[dict],
) -> list[dict]:
    if explicit_probes is not None:
        out = []
        for idx, p in enumerate(explicit_probes):
            out.append({
                "id": str(p.get("id") or f"TP{idx + 1}"),
                "net": str(p.get("net") or f"NET_{idx + 1}"),
                "role": str(p.get("role") or "Explicit Probe"),
                "x_mm": round(float(p.get("x_mm", 0.0)), 3),
                "y_mm": round(float(p.get("y_mm", 0.0)), 3),
                "pad_dia_mm": float(p.get("pad_dia_mm", 1.2)),
                "source": "explicit_probes",
            })
        return out

    tp_found = []
    for item in (placement.get("placements") or []):
        des = str(item.get("designator") or "")
        if des.upper().startswith("TP"):
            tp_found.append({
                "id": des,
                "net": str(item.get("net") or item.get("zone") or des),
                "role": "Placement Test Point",
                "x_mm": round(float(item.get("x_mm", 0.0)), 3),
                "y_mm": round(float(item.get("y_mm", 0.0)), 3),
                "pad_dia_mm": 1.2,
                "source": "placement_tp",
            })
    if tp_found:
        return tp_found
    return _synthesize_probes(spec, bw, bh, min_pitch, margin, bottom_obs, holes)


def audit_fixture(
    probes: list[dict],
    bw: float,
    bh: float,
    min_pitch_mm: float,
    edge_keepout_mm: float,
    probe_series: str,
    bottom_obs: list[dict],
    holes: list[dict],
) -> dict:
    pinfo = PROBE_SPECS.get(probe_series, PROBE_SPECS["P75-E2"])
    violations: list[dict] = []
    min_observed = float("inf")

    for i in range(len(probes)):
        pi = probes[i]
        x, y = pi["x_mm"], pi["y_mm"]
        pad_r = pi.get("pad_dia_mm", 1.2) / 2.0
        if x < edge_keepout_mm or x > (bw - edge_keepout_mm) or y < edge_keepout_mm or y > (bh - edge_keepout_mm):
            violations.append({
                "type": "EDGE_KEEPOUT",
                "probes": [pi["id"]],
                "detail": f"{pi['id']} ({pi['net']}) at ({x}, {y}) mm violates {edge_keepout_mm:.2f} mm edge keepout on {bw}x{bh} mm board",
            })
        hit_type, hit_msg = _point_hits_obstacle(x, y, pad_r, bottom_obs, holes)
        if hit_type:
            violations.append({
                "type": hit_type,
                "probes": [pi["id"]],
                "detail": f"{pi['id']} ({pi['net']}) at ({x}, {y}) mm {hit_msg}",
            })
        for j in range(i + 1, len(probes)):
            pj = probes[j]
            d = math.hypot(pi["x_mm"] - pj["x_mm"], pi["y_mm"] - pj["y_mm"])
            if d < min_observed:
                min_observed = d
            if d < min_pitch_mm - 1e-6:
                violations.append({
                    "type": "PITCH_COLLISION",
                    "probes": [pi["id"], pj["id"]],
                    "distance_mm": round(d, 3),
                    "required_mm": min_pitch_mm,
                    "detail": f"{pi['id']} <-> {pj['id']} center distance {d:.2f} mm < required {min_pitch_mm:.2f} mm ({probe_series})",
                })

    if min_observed == float("inf"):
        min_observed = 0.0

    return {
        "passed": len(violations) == 0,
        "probeCount": len(probes),
        "probeSeries": probe_series,
        "receptacle": pinfo["receptacle"],
        "drillDiameterMm": pinfo["drill_mm"],
        "minPitchRequiredMm": min_pitch_mm,
        "minPitchObservedMm": round(min_observed, 3),
        "edgeKeepoutMm": edge_keepout_mm,
        "bottomObstaclesChecked": len(bottom_obs),
        "mountingHolesChecked": len(holes),
        "violations": violations,
    }


def generate_scad(project: str, bw: float, bh: float, thick: float, probes: list[dict], holes: list[dict], drill_mm: float) -> str:
    wall = 6.0
    base_h = 18.0
    recess_d = max(1.6, thick)
    tol = 0.25
    outer_w = bw + 2 * wall
    outer_h = bh + 2 * wall

    lines = [
        f"// Parametric Pogo-Pin Bed-of-Nails Test Fixture — {project}",
        "// Generated by eda-concept-to-fab (test_fixture_gen.py)",
        "// Print in PETG/ABS/Resin (0.15 mm layer height; ream receptacle bores to final slip-fit).",
        "$fn = 48;",
        f"pcb_w = {bw:.2f};",
        f"pcb_h = {bh:.2f};",
        f"pcb_t = {thick:.2f};",
        f"wall = {wall:.2f};",
        f"tol = {tol:.2f};",
        f"base_h = {base_h:.2f};",
        f"recess_d = {recess_d:.2f};",
        f"receptacle_drill_d = {drill_mm:.2f};",
        "",
        "probes = [",
    ]
    for p in probes:
        lines.append(f"  [{p['x_mm']:.2f}, {p['y_mm']:.2f}], // {p['id']} ({p['net']})")
    lines.append("];")

    align_holes = holes or [
        {"x_mm": 3.5, "y_mm": 3.5, "dia_mm": 2.8},
        {"x_mm": round(bw - 3.5, 2), "y_mm": 3.5, "dia_mm": 2.8},
        {"x_mm": 3.5, "y_mm": round(bh - 3.5, 2), "dia_mm": 2.8},
        {"x_mm": round(bw - 3.5, 2), "y_mm": round(bh - 3.5, 2), "dia_mm": 2.8},
    ]
    lines.append("align_pins = [")
    for h in align_holes:
        hx = float(h.get("x_mm", h.get("x", 3.5)))
        hy = float(h.get("y_mm", h.get("y", 3.5)))
        hd = max(1.8, float(h.get("dia_mm", h.get("diameter_mm", 3.0))) - 0.25)
        lines.append(f"  [{hx:.2f}, {hy:.2f}, {hd:.2f}],")
    lines.append("];")

    lines.extend([
        "",
        "module pogo_jig_base() {",
        "  difference() {",
        "    // Main fixture block",
        f"    cube([{outer_w:.2f}, {outer_h:.2f}, base_h]);",
        "    // Top PCB seating cradle pocket",
        "    translate([wall - tol, wall - tol, base_h - recess_d])",
        "      cube([pcb_w + 2*tol, pcb_h + 2*tol, recess_d + 1]);",
        "    // Bottom wire-harness exit channel",
        "    translate([wall + 3, -1, -1])",
        "      cube([pcb_w - 6, pcb_h + wall + 2, 7.0]);",
        "    // Pogo receptacle vertical through-bores",
        "    for (p = probes)",
        "      translate([wall + p[0], wall + p[1], -1])",
        "        cylinder(h = base_h + 2, d = receptacle_drill_d);",
        "  }",
        "  // Corner / mounting-hole PCB alignment pins",
        "  for (a = align_pins)",
        "    translate([wall + a[0], wall + a[1], base_h - recess_d])",
        "      cylinder(h = recess_d + 3.5, d = a[2]);",
        "}",
        "",
        "pogo_jig_base();",
    ])
    return "\n".join(lines) + "\n"


def render_markdown(project: str, bw: float, bh: float, audit: dict, probes: list[dict], scad_name: str) -> str:
    status = "PASS" if audit["passed"] else "FAIL"
    lines = [
        f"# Pogo-Pin Bed-of-Nails Test Fixture Spec — {project}",
        "",
        f"- **Status**: **{status}**",
        f"- **DUT Board**: `{bw:.1f} x {bh:.1f} mm`",
        f"- **Probe Series**: `{audit['probeSeries']}` (Receptacle `{audit['receptacle']}`, Drill `{audit['drillDiameterMm']} mm`)",
        f"- **Probe Count**: `{audit['probeCount']}`",
        f"- **Min Probe Pitch**: `{audit['minPitchObservedMm']:.2f} mm` (Required `>= {audit['minPitchRequiredMm']:.2f} mm`)",
        f"- **Edge Keepout**: `>= {audit['edgeKeepoutMm']:.2f} mm`",
        f"- **Collision Audit**: `{audit['bottomObstaclesChecked']}` bottom-side parts & `{audit['mountingHolesChecked']}` mounting holes checked",
        f"- **3D CAD Cradle**: `{scad_name}`",
        "",
        "## Probe Coordinate Table (DUT Origin Bottom-Left)",
        "",
        "| Probe ID | Net | Role | X (mm) | Y (mm) | Pad Dia (mm) | Source |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | :--- |",
    ]
    for p in probes:
        lines.append(
            f"| `{p['id']}` | `{p['net']}` | {p['role']} | {p['x_mm']:.2f} | {p['y_mm']:.2f} | {p['pad_dia_mm']:.2f} | {p['source']} |"
        )

    lines.extend([
        "",
        "## Fixture Mechanical BOM",
        "",
        "| Qty | Item | Spec / Notes |",
        "| ---: | :--- | :--- |",
        f"| {audit['probeCount']} | Spring Test Probe | `{audit['probeSeries']}` (spare +4 recommended) |",
        f"| {audit['probeCount']} | Probe Receptacle Sleeve | `{audit['receptacle']}` (press-fit into `{audit['drillDiameterMm']} mm` bore) |",
        "| 1 | 3D-Printed Cradle Base | Export STL from `" + scad_name + "` (PETG/ABS, 40% infill) |",
        "| 1 | Toggle Clamp (Vertical) | GH-201-B or acrylic hold-down bridge with ESD foam |",
        "| 1 | 26 AWG Silicone Harness | Color-coded power (Red/Blk) + logic leads to FCT MCU / USB-UART |",
    ])

    if audit["violations"]:
        lines.extend(["", "## Audit Violations (MUST FIX)", ""])
        for v in audit["violations"]:
            lines.append(f"- **[{v['type']}]** {v['detail']}")
    else:
        lines.extend([
            "",
            "## Audit Verdict",
            "",
            "- All pogo-pin spacings, board-edge keepouts, bottom-side components, and mounting holes satisfy production bed-of-nails fixture rules.",
        ])
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Pogo-Pin Bed-of-Nails test fixture planner & OpenSCAD generator")
    ap.add_argument("--spec", help="Optional design_spec.json")
    ap.add_argument("--placement", help="Optional pcb_placement_plan.json")
    ap.add_argument("--probes", help="Optional explicit JSON list (or {\"probes\": [...]}) of test probe coordinates")
    ap.add_argument("--min-pitch-mm", type=float, default=2.54, help="Minimum center-to-center probe spacing in mm (default: 2.54)")
    ap.add_argument("--edge-keepout-mm", type=float, default=3.0, help="Minimum distance from board perimeter in mm (default: 3.0)")
    ap.add_argument("--probe-series", choices=sorted(PROBE_SPECS.keys()), default="P75-E2", help="Spring probe family (default: P75-E2)")
    ap.add_argument("--out-scad", help="Output OpenSCAD fixture file path (e.g. pogo_jig.scad)")
    ap.add_argument("--out-md", help="Output Markdown specification path (e.g. POGO_JIG_SPEC.md)")
    ap.add_argument("--json", action="store_true", help="Print JSON summary to stdout")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig")) if args.spec and Path(args.spec).exists() else {}
    placement = json.loads(Path(args.placement).read_text(encoding="utf-8-sig")) if args.placement and Path(args.placement).exists() else {}

    explicit_probes = None
    if args.probes:
        raw = json.loads(Path(args.probes).read_text(encoding="utf-8-sig"))
        explicit_probes = raw.get("probes", []) if isinstance(raw, dict) else list(raw)

    mech = spec.get("mechanical_and_stackup") or {}
    board = placement.get("board") or {}
    bw = float(board.get("width_mm") or mech.get("width_mm") or 70.0)
    bh = float(board.get("height_mm") or mech.get("height_mm") or 50.0)
    thick = float(mech.get("thickness_mm", 1.6))
    proj = (spec.get("project") or {}).get("friendly_name") or placement.get("project") or "Hardware DUT"
    holes = list(placement.get("mounting_holes") or mech.get("mounting_holes") or [])
    bottom_obs = _bottom_obstacles(placement)

    probes = _extract_probes(spec, placement, explicit_probes, args.min_pitch_mm, args.edge_keepout_mm, bw, bh, bottom_obs, holes)
    audit = audit_fixture(probes, bw, bh, args.min_pitch_mm, args.edge_keepout_mm, args.probe_series, bottom_obs, holes)

    scad_name = Path(args.out_scad).name if args.out_scad else "pogo_jig.scad"
    if args.out_scad:
        scad_path = Path(args.out_scad)
        scad_path.parent.mkdir(parents=True, exist_ok=True)
        scad_path.write_text(generate_scad(proj, bw, bh, thick, probes, holes, audit["drillDiameterMm"]), encoding="utf-8")

    if args.out_md:
        md_path = Path(args.out_md)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_markdown(proj, bw, bh, audit, probes, scad_name), encoding="utf-8")

    result = {
        "project": proj,
        "board": {"width_mm": bw, "height_mm": bh, "thickness_mm": thick},
        "audit": audit,
        "probes": probes,
        "outputs": {
            "scad": str(Path(args.out_scad).resolve()) if args.out_scad else None,
            "markdown": str(Path(args.out_md).resolve()) if args.out_md else None,
        },
    }

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if audit["passed"] else "FAIL"
        print(
            f"[jig-plan] {verdict} | {proj} ({bw:.1f}x{bh:.1f} mm) | "
            f"{audit['probeCount']}x {audit['probeSeries']} | minPitch={audit['minPitchObservedMm']:.2f} mm "
            f"(req >= {audit['minPitchRequiredMm']:.2f} mm) | violations={len(audit['violations'])}"
        )
        for v in audit["violations"]:
            print(f"  [!] {v['type']}: {v['detail']}")

    return 0 if audit["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
