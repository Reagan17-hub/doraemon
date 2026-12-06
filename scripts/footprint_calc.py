#!/usr/bin/env python3
"""
footprint_calc.py - IPC-7351B SMD Land-Pattern, Courtyard & Stencil Window-Pane Calculator (`eda_skill.py footprint`).

Computes manufacturable PCB footprint pad geometry, silkscreen courtyard excess, and QFN thermal-pad
paste stencil window-pane splits per IPC-7351B density levels (`A` Most / `B` Nominal / `C` Least):
  1. `chip`: 2-terminal SMD passives (`0402`, `0603`, `0805`, `1206`, or custom `--L --W --T`)
  2. `qfn` : Leadless QFN/DFN packages (`--pins 32 --pitch 0.5 --body 5.0 --ep 3.2`) with automatic
             65% paste-mask window-pane grid (`2x2`/`3x3`) & thermal-via recommendations to prevent
             solder floating/voiding during reflow!
  3. `soic`: Gull-wing SOIC/TSSOP/LQFP dual-row packages (`--pins 8 --pitch 1.27 --span 6.0 --lead-len 0.7 --lead-w 0.42`)
  Optional `--out-svg footprint.svg` renders a scaled 2D CAD land-pattern drawing!

Usage:
  python scripts/footprint_calc.py chip --pkg 0603 --density B --out-svg r0603.svg
  python scripts/footprint_calc.py qfn --pins 32 --pitch 0.5 --body 5.0 --ep 3.2 --out-svg qfn32.svg
  python scripts/footprint_calc.py soic --pins 8 --pitch 1.27 --span 6.0 --lead-len 0.7 --lead-w 0.42
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

CHIP_PRESETS = {
    "0402": (1.00, 0.50, 0.25),
    "0603": (1.60, 0.80, 0.35),
    "0805": (2.00, 1.25, 0.45),
    "1206": (3.20, 1.60, 0.55),
}

# (J_toe, J_heel, J_side, courtyard_excess) in mm
DENSITY_CHIP = {
    "A": (0.40, 0.00, 0.05, 0.50),
    "B": (0.30, 0.00, 0.00, 0.25),
    "C": (0.20, 0.00, -0.05, 0.10),
}
DENSITY_GULL = {
    "A": (0.55, 0.45, 0.05, 0.50),
    "B": (0.35, 0.35, 0.03, 0.25),
    "C": (0.15, 0.25, 0.01, 0.10),
}
DENSITY_QFN = {
    "A": (0.40, 0.00, 0.00, 0.50),
    "B": (0.30, 0.00, -0.02, 0.25),
    "C": (0.20, 0.00, -0.04, 0.10),
}


def calc_chip(pkg: str | None, L: float | None, W: float | None, T: float | None, density: str = "B") -> dict:
    if pkg:
        p = pkg.upper()
        if p not in CHIP_PRESETS:
            return {"ok": False, "error": f"Unknown chip preset '{pkg}'. Use {sorted(CHIP_PRESETS)} or pass --L/--W/--T."}
        L, W, T = CHIP_PRESETS[p]
    assert L and W and T
    jt, jh, js, cy = DENSITY_CHIP[density]
    z_max = round(L + 2.0 * jt, 3)
    g_min = round(max(0.20, (L - 2.0 * T) - 2.0 * jh), 3)
    pad_w = round((z_max - g_min) / 2.0, 3)
    pad_h = round(max(0.25, W + 2.0 * js), 3)
    c_span = round((z_max + g_min) / 2.0, 3)
    cy_w = round(z_max + 2.0 * cy, 3)
    cy_h = round(max(W, pad_h) + 2.0 * cy, 3)
    return {
        "ok": True,
        "family": "chip",
        "name": pkg or f"CHIP_{L:.1f}x{W:.1f}",
        "density": density,
        "padWidthMm": pad_w,
        "padHeightMm": pad_h,
        "centerToCenterMm": c_span,
        "innerGapMm": g_min,
        "outerSpanMm": z_max,
        "courtyardMm": {"w": cy_w, "h": cy_h},
        "pads": [
            {"id": "1", "x": round(-c_span / 2, 3), "y": 0.0, "w": pad_w, "h": pad_h},
            {"id": "2", "x": round(c_span / 2, 3), "y": 0.0, "w": pad_w, "h": pad_h},
        ],
        "bodyMm": {"w": L, "h": W},
    }


def calc_soic(pins: int, pitch: float, span: float, lead_len: float, lead_w: float, density: str = "B") -> dict:
    if pins < 4 or pins % 2 != 0 or pitch <= 0:
        return {"ok": False, "error": "SOIC/TSSOP requires an even pin count >= 4 and pitch > 0."}
    jt, jh, js, cy = DENSITY_GULL[density]
    z_max = round(span + 2.0 * jt, 3)
    g_min = round(max(0.40, (span - 2.0 * lead_len) - 2.0 * jh), 3)
    pad_len = round((z_max - g_min) / 2.0, 3)
    pad_w = round(min(pitch - 0.16, lead_w + 2.0 * js), 3)
    c_span = round((z_max + g_min) / 2.0, 3)
    per_side = pins // 2
    row_span = (per_side - 1) * pitch

    pads = []
    for i in range(per_side):
        y = round(row_span / 2.0 - i * pitch, 3)
        pads.append({"id": str(i + 1), "x": round(-c_span / 2.0, 3), "y": y, "w": pad_len, "h": pad_w})
    for i in range(per_side):
        y = round(-row_span / 2.0 + i * pitch, 3)
        pads.append({"id": str(per_side + i + 1), "x": round(c_span / 2.0, 3), "y": y, "w": pad_len, "h": pad_w})

    body_w = max(1.5, round(span - 2.0 * lead_len, 2))
    body_h = round(row_span + pitch, 2)
    return {
        "ok": True,
        "family": "soic",
        "name": f"SOIC-{pins}_P{pitch:g}",
        "density": density,
        "pins": pins,
        "pitchMm": pitch,
        "padLengthMm": pad_len,
        "padWidthMm": pad_w,
        "padGapClearanceMm": round(pitch - pad_w, 3),
        "centerToCenterMm": c_span,
        "courtyardMm": {"w": round(z_max + 2 * cy, 2), "h": round(body_h + 2 * cy, 2)},
        "bodyMm": {"w": body_w, "h": body_h},
        "pads": pads,
    }


def calc_qfn(pins: int, pitch: float, body: float, lead_len: float = 0.45, lead_w: float = 0.25, ep: float = 0.0, density: str = "B") -> dict:
    if pins < 8 or pins % 4 != 0 or pitch <= 0 or body <= 0:
        return {"ok": False, "error": "QFN requires pin count divisible by 4 (>= 8) and body/pitch > 0."}
    jt, jh, js, cy = DENSITY_QFN[density]
    per_side = pins // 4
    pad_len = round(lead_len + jt + 0.05, 3)
    pad_w = round(min(pitch - 0.15, max(0.18, lead_w + 2.0 * js)), 3)
    z_max = round(body + 2.0 * jt, 3)
    c_pos = round((z_max - pad_len) / 2.0, 3)
    span_side = (per_side - 1) * pitch

    pads = []
    # Left (1..N), Bottom (N+1..2N), Right (2N+1..3N), Top (3N+1..4N)
    for i in range(per_side):
        pads.append({"id": str(i + 1), "x": -c_pos, "y": round(span_side / 2 - i * pitch, 3), "w": pad_len, "h": pad_w})
    for i in range(per_side):
        pads.append({"id": str(per_side + i + 1), "x": round(-span_side / 2 + i * pitch, 3), "y": -c_pos, "w": pad_w, "h": pad_len})
    for i in range(per_side):
        pads.append({"id": str(2 * per_side + i + 1), "x": c_pos, "y": round(-span_side / 2 + i * pitch, 3), "w": pad_len, "h": pad_w})
    for i in range(per_side):
        pads.append({"id": str(3 * per_side + i + 1), "x": round(span_side / 2 - i * pitch, 3), "y": c_pos, "w": pad_w, "h": pad_len})

    ep_info = None
    if ep > 0:
        # IPC-7525 stencil paste window-pane split (~65% paste area to prevent QFN floating)
        grid_n = 2 if ep <= 3.6 else 3
        pane_gap = 0.25
        target_scale = math.sqrt(0.65)
        pane_w = round(((ep * target_scale) - (grid_n - 1) * pane_gap * 0.5) / grid_n, 2)
        ep_info = {
            "copperPadMm": ep,
            "stencilGrid": f"{grid_n}x{grid_n}",
            "pastePaneSizeMm": pane_w,
            "targetPasteCoveragePct": 65,
            "thermalViasRecommended": f"{grid_n}x{grid_n} vias (0.25-0.30mm drill, tented/plugged on bottom)",
        }
        pads.append({"id": str(pins + 1), "x": 0.0, "y": 0.0, "w": ep, "h": ep, "isEp": True})

    return {
        "ok": True,
        "family": "qfn",
        "name": f"QFN-{pins}_{body:g}x{body:g}mm_P{pitch:g}",
        "density": density,
        "pins": pins,
        "pitchMm": pitch,
        "padLengthMm": pad_len,
        "padWidthMm": pad_w,
        "padGapClearanceMm": round(pitch - pad_w, 3),
        "exposedPad": ep_info,
        "courtyardMm": {"w": round(z_max + 2 * cy, 2), "h": round(z_max + 2 * cy, 2)},
        "bodyMm": {"w": body, "h": body},
        "pads": pads,
    }


def render_svg(res: dict) -> str:
    cy = res["courtyardMm"]
    bw, bh = res["bodyMm"]["w"], res["bodyMm"]["h"]
    span = max(cy["w"], cy["h"]) + 1.6
    vb = span / 2.0
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-vb:.2f} {-vb:.2f} {span:.2f} {span:.2f}" width="380" height="380" style="background:#0f172a;border-radius:8px">',
        f'<rect x="{-cy["w"]/2:.3f}" y="{-cy["h"]/2:.3f}" width="{cy["w"]:.3f}" height="{cy["h"]:.3f}" fill="none" stroke="#94a3b8" stroke-width="{span*0.006:.4f}" stroke-dasharray="{span*0.02:.3f} {span*0.015:.3f}" />',
        f'<rect x="{-bw/2:.3f}" y="{-bh/2:.3f}" width="{bw:.3f}" height="{bh:.3f}" fill="#1e293b" fill-opacity="0.6" stroke="#f8fafc" stroke-width="{span*0.008:.4f}" />',
    ]
    for p in res["pads"]:
        col = "#b45309" if p.get("isEp") else "#f59e0b"
        parts.append(
            f'<rect x="{p["x"] - p["w"]/2:.3f}" y="{-p["y"] - p["h"]/2:.3f}" width="{p["w"]:.3f}" height="{p["h"]:.3f}" rx="{min(p["w"],p["h"])*0.12:.3f}" fill="{col}" fill-opacity="0.88" stroke="#fef08a" stroke-width="{span*0.004:.4f}" />'
        )
    # Pin-1 dot
    if res["pads"]:
        p1 = res["pads"][0]
        parts.append(f'<circle cx="{p1["x"] - p1["w"]*0.7:.3f}" cy="{-p1["y"] - p1["h"]*0.7:.3f}" r="{span*0.022:.3f}" fill="#ef4444" />')
    parts.append("</svg>")
    return "\n".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description="IPC-7351B SMD footprint land-pattern & stencil window-pane calculator.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pc = sub.add_parser("chip", help="2-terminal chip passive (0402/0603/0805/1206 or custom L/W/T)")
    pc.add_argument("--pkg", help="Standard preset: 0402, 0603, 0805, 1206")
    pc.add_argument("--L", type=float); pc.add_argument("--W", type=float); pc.add_argument("--T", type=float)
    pc.add_argument("--density", choices=["A", "B", "C"], default="B")
    pc.add_argument("--out-svg", type=Path); pc.add_argument("--json", action="store_true")

    ps = sub.add_parser("soic", help="Gull-wing SOIC/TSSOP dual-row package")
    ps.add_argument("--pins", type=int, required=True)
    ps.add_argument("--pitch", type=float, required=True)
    ps.add_argument("--span", type=float, required=True, help="Tip-to-tip lead span (mm)")
    ps.add_argument("--lead-len", type=float, default=0.7)
    ps.add_argument("--lead-w", type=float, default=0.42)
    ps.add_argument("--density", choices=["A", "B", "C"], default="B")
    ps.add_argument("--out-svg", type=Path); ps.add_argument("--json", action="store_true")

    pq = sub.add_parser("qfn", help="Leadless QFN/DFN package with optional exposed thermal pad")
    pq.add_argument("--pins", type=int, required=True)
    pq.add_argument("--pitch", type=float, required=True)
    pq.add_argument("--body", type=float, required=True, help="Square body width (mm)")
    pq.add_argument("--lead-len", type=float, default=0.45)
    pq.add_argument("--lead-w", type=float, default=0.25)
    pq.add_argument("--ep", type=float, default=0.0, help="Exposed thermal pad width (mm)")
    pq.add_argument("--density", choices=["A", "B", "C"], default="B")
    pq.add_argument("--out-svg", type=Path); pq.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "chip":
        res = calc_chip(args.pkg, args.L, args.W, args.T, args.density)
    elif args.cmd == "soic":
        res = calc_soic(args.pins, args.pitch, args.span, args.lead_len, args.lead_w, args.density)
    else:
        res = calc_qfn(args.pins, args.pitch, args.body, args.lead_len, args.lead_w, args.ep, args.density)

    if res.get("ok") and args.out_svg:
        args.out_svg.parent.mkdir(parents=True, exist_ok=True)
        args.out_svg.write_text(render_svg(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        if not res.get("ok"):
            print(f"[FOOTPRINT] FAIL: {res.get('error')}", file=sys.stderr)
            return 1
        cy = res["courtyardMm"]
        print(f"[FOOTPRINT] {res['name']} (IPC-7351B Level {res['density']}) | Courtyard={cy['w']}x{cy['h']}mm | Pads={len(res['pads'])}")
        if res.get("exposedPad"):
            ep = res["exposedPad"]
            print(f"  EP={ep['copperPadMm']}mm -> Stencil {ep['stencilGrid']} window-pane ({ep['pastePaneSizeMm']}mm panes, ~{ep['targetPasteCoveragePct']}% paste)")
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
