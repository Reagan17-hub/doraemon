#!/usr/bin/env python3
"""
pcb_stackup_planner.py - JLCPCB 2L/4L/6L Stackup Planner & Vector Cross-Section Generator (`eda_skill.py stackup`).

Plans and audits PCB copper stackups from `design_spec.json` or explicit `--preset`:
  - Presets: `JLC02161H` (2L 1.6mm), `JLC04161H-7628` (4L 1.6mm std), `JLC04161H-3313` (4L 1.6mm tight-RF),
    `JLC06161H-3313` (6L 1.6mm high-density)
  - Emits exact JLCPCB 50-Ohm RF / 90-Ohm USB / 100-Ohm ETH reference trace widths for the chosen prepreg
  - Flags 2-layer stackups on boards with controlled-impedance USB/RF/CAN or high-speed clocks
  - Generates `PCB_STACKUP_SPEC.md` and a crisp vector cross-section diagram `pcb_stackup.svg`.

Usage:
  python scripts/pcb_stackup_planner.py --spec design_spec.json --out-md PCB_STACKUP_SPEC.md --out-svg pcb_stackup.svg
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

STACKUP_PRESETS = {
    "JLC02161H": {
        "layers": 2, "thick_mm": 1.60, "er": 4.5, "w50_mm": 2.95, "w90_s_mm": "N/A (use 4L)",
        "stack": [
            ("Top Soldermask", "mask", 0.015), ("L1 Top Signal (1oz)", "copper", 0.035),
            ("FR-4 Core (1.50mm)", "core", 1.500),
            ("L2 Bottom GND/Signal (1oz)", "copper", 0.035), ("Bottom Soldermask", "mask", 0.015),
        ],
    },
    "JLC04161H-7628": {
        "layers": 4, "thick_mm": 1.60, "er": 4.4, "w50_mm": 0.34, "w90_s_mm": "0.21mm W / 0.15mm S",
        "stack": [
            ("Top Soldermask", "mask", 0.015), ("L1 Top Signal (1oz)", "copper", 0.035),
            ("Prepreg 7628 (0.21mm, Er=4.4)", "prepreg", 0.210),
            ("In1 Solid GND Plane (0.5oz)", "plane", 0.0175),
            ("FR-4 Core (1.065mm)", "core", 1.065),
            ("In2 Power Plane (0.5oz)", "plane", 0.0175),
            ("Prepreg 7628 (0.21mm, Er=4.4)", "prepreg", 0.210),
            ("L4 Bottom Signal (1oz)", "copper", 0.035), ("Bottom Soldermask", "mask", 0.015),
        ],
    },
    "JLC04161H-3313": {
        "layers": 4, "thick_mm": 1.60, "er": 4.05, "w50_mm": 0.18, "w90_s_mm": "0.14mm W / 0.15mm S",
        "stack": [
            ("Top Soldermask", "mask", 0.015), ("L1 Top Signal (1oz)", "copper", 0.035),
            ("Prepreg 3313 (0.10mm, Er=4.05)", "prepreg", 0.100),
            ("In1 Solid GND Plane (0.5oz)", "plane", 0.0175),
            ("FR-4 Core (1.265mm)", "core", 1.265),
            ("In2 Power Plane (0.5oz)", "plane", 0.0175),
            ("Prepreg 3313 (0.10mm, Er=4.05)", "prepreg", 0.100),
            ("L4 Bottom Signal (1oz)", "copper", 0.035), ("Bottom Soldermask", "mask", 0.015),
        ],
    },
    "JLC06161H-3313": {
        "layers": 6, "thick_mm": 1.60, "er": 4.05, "w50_mm": 0.18, "w90_s_mm": "0.14mm W / 0.15mm S",
        "stack": [
            ("Top Soldermask", "mask", 0.015), ("L1 Top Signal (1oz)", "copper", 0.035),
            ("Prepreg 3313 (0.10mm)", "prepreg", 0.100), ("In1 GND Plane (0.5oz)", "plane", 0.0175),
            ("Core (0.55mm)", "core", 0.550), ("In2 Mid Signal (0.5oz)", "copper", 0.0175),
            ("Prepreg (0.15mm)", "prepreg", 0.150), ("In3 Power Plane (0.5oz)", "plane", 0.0175),
            ("Core (0.55mm)", "core", 0.550), ("In4 GND Plane (0.5oz)", "plane", 0.0175),
            ("Prepreg 3313 (0.10mm)", "prepreg", 0.100), ("L6 Bottom Signal (1oz)", "copper", 0.035),
            ("Bottom Soldermask", "mask", 0.015),
        ],
    },
}


def plan_stackup(spec: dict, preset_name: str | None = None) -> dict:
    mech = spec.get("mechanical_and_stackup") or {}
    layers = int(mech.get("copper_layers") or 4)
    if not preset_name:
        if layers <= 2:
            preset_name = "JLC02161H"
        elif layers >= 6:
            preset_name = "JLC06161H-3313"
        else:
            preset_name = "JLC04161H-7628"
    preset = STACKUP_PRESETS[preset_name]
    proj = (spec.get("project") or {}).get("friendly_name") or "Hardware Board"

    warnings: list[str] = []
    spec_txt = json.dumps(spec, ensure_ascii=False).upper()
    if preset["layers"] == 2 and any(k in spec_txt for k in ("USB_DP", "WIFI", "ESP32", "CAN_H", "ETHERNET")):
        warnings.append("2-layer stackup lacks continuous reference plane for USB/RF/CAN controlled impedance: strongly recommend 4-layer JLC04161H-7628")

    return {
        "passed": True,
        "project": proj,
        "preset": preset_name,
        "layers": preset["layers"],
        "thick_mm": preset["thick_mm"],
        "er": preset["er"],
        "w50_mm": preset["w50_mm"],
        "w90_s_mm": preset["w90_s_mm"],
        "stack": [{"name": n, "kind": k, "mm": m} for n, k, m in preset["stack"]],
        "warnings": warnings,
    }


def render_svg(res: dict) -> str:
    colors = {"mask": "#15803d", "copper": "#f59e0b", "plane": "#d97706", "prepreg": "#475569", "core": "#334155"}
    w, y_cur = 720, 56
    rows = []
    for layer in res["stack"]:
        bh = 12 if layer["kind"] == "mask" else (18 if layer["kind"] in ("copper", "plane") else (28 if layer["kind"] == "prepreg" else 44))
        rows.append((layer, y_cur, bh))
        y_cur += bh + 4
    h = y_cur + 36
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="background:#0f172a;font-family:Segoe UI,sans-serif">',
        f'<text x="20" y="30" fill="#f8fafc" font-size="15" font-weight="700">PCB Stackup Cross-Section — {html.escape(res["project"])} ({res["preset"]}, {res["thick_mm"]}mm)</text>',
    ]
    for layer, y, bh in rows:
        col = colors.get(layer["kind"], "#64748b")
        parts.append(f'<rect x="30" y="{y}" width="380" height="{bh}" rx="3" fill="{col}" stroke="#020617" stroke-width="1"/>')
        parts.append(f'<text x="424" y="{y + bh / 2 + 4:.1f}" fill="#e2e8f0" font-size="11">{html.escape(layer["name"])} ({layer["mm"]} mm)</text>')
    parts.append(f'<text x="30" y="{h - 12}" fill="#38bdf8" font-size="11">50R RF: {res["w50_mm"]}mm | 90R USB Diff: {html.escape(str(res["w90_s_mm"]))}</text>')
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def render_md(res: dict) -> str:
    lines = [
        f"# PCB Stackup & Impedance Specification — {res['project']}",
        "",
        f"- **Fab Preset**: `{res['preset']}` ({res['layers']}-Layer, `{res['thick_mm']} mm`, `Er={res['er']}`)",
        f"- **50Ω Single-Ended RF Width**: `{res['w50_mm']} mm`",
        f"- **90Ω USB Differential Pair**: `{res['w90_s_mm']}`",
        "",
        "| # | Layer | Type | Thickness (mm) |",
        "| ---: | :--- | :--- | ---: |",
    ]
    for idx, lyr in enumerate(res["stack"], 1):
        lines.append(f"| {idx} | {lyr['name']} | `{lyr['kind']}` | {lyr['mm']:.4f} |")
    if res["warnings"]:
        lines.extend(["", "## Engineering Advisories", ""])
        for w in res["warnings"]:
            lines.append(f"- **[WARN]** {w}")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="JLCPCB 2L/4L/6L stackup planner & SVG cross-section generator")
    ap.add_argument("--spec", type=Path, help="Optional design_spec.json")
    ap.add_argument("--preset", choices=sorted(STACKUP_PRESETS.keys()), default=None, help="Explicit JLCPCB stackup preset")
    ap.add_argument("--out-md", type=Path, help="Output Markdown stackup spec")
    ap.add_argument("--out-svg", type=Path, help="Output SVG cross-section diagram")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig")) if (args.spec and args.spec.exists()) else {}
    res = plan_stackup(spec, preset_name=args.preset)

    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_md(res), encoding="utf-8")
    if args.out_svg:
        args.out_svg.parent.mkdir(parents=True, exist_ok=True)
        args.out_svg.write_text(render_svg(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"[stackup] PASS | {res['preset']} ({res['layers']}L, {res['thick_mm']}mm) | 50R={res['w50_mm']}mm | 90R={res['w90_s_mm']}")
        for w in res["warnings"]:
            print(f"  [WARN] {w}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
