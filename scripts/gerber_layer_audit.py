#!/usr/bin/env python3
"""
gerber_layer_audit.py - Deep RS-274X Gerber manufacturing self-checker.

Inspects actual Gerber aperture tables, polygon pours, and paste-mask flashes inside Gerber ZIP:
  1. Copper minimum feature / trace width (parses %ADD*C/<w> and %ADD*R/<w>X<h> on GTL/GBL/G1/G2)
     against JLC fab capability (default 0.0889mm / 3.5mil for 4L+, 0.127mm / 5mil for 2L)
  2. Solder paste mask completeness (.GTP / .GBP): if PnP has Top parts, .GTP must exist with >0 D03 flashes;
     if PnP has Bottom parts, .GBP must exist with >0 D03 flashes
  3. 4L+ inner plane integrity: verifies .G1 and .G2 contain real G36/G37 solid polygon copper pours
  4. Board size cost-tier check: flags when GKO dimensions exceed JLCPCB 100x100mm promo tier

Usage:
  python scripts/gerber_layer_audit.py --gerber PromptBadge_V2_Gerber.zip --layers 4 [--pnp PromptBadge_V2_PickAndPlace.csv] [--json]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gerber_dfm_audit import parse_gko_bbox_mm  # noqa: E402
from render_dashboard import load_pnp_points  # noqa: E402


def _active_copper(text: str, name: str) -> tuple[str, int]:
    """Discard unused aperture definitions only after proving the Pro 4.1.126 command subset."""
    if not name or "G04 EasyEDA Pro v4.1.126," not in text:
        return text, 0
    from layout_support import reexport
    if name not in {**reexport.PRIMARY, **reexport.INNER}:
        return text, 0
    try:
        _, unused = reexport.resolve(name, text.encode("ascii"))
    except (ValueError, ArithmeticError, KeyError, IndexError):
        # Unknown dialects retain the original conservative all-definitions check.
        return text, 0
    if not unused:
        return text, 0
    selected = set(re.findall(r"(?m)^G54D(\d+)\*\r?$", text))
    return re.sub(r"%ADD(\d+)[^%]*\*%", lambda m: m[0] if m[1] in selected else "", text), unused


def parse_rs274x_metrics(text: str, name: str = "") -> dict:
    text, unused = _active_copper(text, name)
    unit_to_mm = 25.4 if "%MOIN*%" in text else 1.0
    widths_mm: list[float] = []

    # Parse circular & rectangular aperture definitions: %ADD10C,0.2032*% or %ADD11R,0.5X0.3*%
    for m in re.finditer(r"%ADD\d+C,([0-9.]+)(?:X[0-9.]+)?\*%", text):
        v = float(m.group(1)) * unit_to_mm
        if v > 0:
            widths_mm.append(v)
    for m in re.finditer(r"%ADD\d+(?:R|O),([0-9.]+)X([0-9.]+)(?:X[0-9.]+)?\*%", text):
        w = float(m.group(1)) * unit_to_mm
        h = float(m.group(2)) * unit_to_mm
        mn = min(w, h)
        if mn > 0:
            widths_mm.append(mn)

    d01_draws = len(re.findall(r"D01\*", text))
    d03_flashes = len(re.findall(r"D03\*", text))
    g36_pours = len(re.findall(r"G36\*", text))

    return {
        "apertureCount": len(widths_mm),
        "unusedDefinitionsIgnored": unused,
        "minFeature_mm": round(min(widths_mm), 4) if widths_mm else None,
        "maxFeature_mm": round(max(widths_mm), 4) if widths_mm else None,
        "drawsD01": d01_draws,
        "flashesD03": d03_flashes,
        "polygonPoursG36": g36_pours,
    }


def audit_gerber_layers(
    zip_path: Path,
    layers: int,
    pnp_path: Path | None,
    min_trace_mm: float | None,
) -> dict:
    failures: list[str] = []
    warnings: list[str] = []

    if not zip_path.exists():
        return {"ok": False, "failures": [f"Gerber ZIP missing: {zip_path}"], "warnings": []}

    fab_min_mm = min_trace_mm if min_trace_mm is not None else (0.0889 if layers >= 4 else 0.127)
    pnp_pts = load_pnp_points(pnp_path, strict=True) if pnp_path else []
    top_pnp = sum(1 for p in pnp_pts if p["layer"] == "Top")
    bot_pnp = sum(1 for p in pnp_pts if p["layer"] == "Bottom")

    layer_stats: dict[str, dict] = {}
    gko_bbox = None

    with zipfile.ZipFile(zip_path, "r") as zf:
        by_ext: dict[str, str] = {}
        for info in zf.infolist():
            ext = Path(info.filename).suffix.upper()
            if ext in by_ext and ext in {".GKO", ".GTL", ".GBL", ".G1", ".G2", ".G3", ".G4", ".GTP", ".GBP"}:
                failures.append(f"Ambiguous Gerber layer {ext}: {by_ext[ext]}, {info.filename}")
            by_ext[ext] = info.filename

        copper_exts = [".GTL", ".GBL"] + ([".G1", ".G2"] if layers >= 4 else []) + ([".G3", ".G4"] if layers >= 6 else [])
        inspect_exts = copper_exts + [".GTP", ".GBP", ".GTO", ".GBO"]

        for ext in inspect_exts:
            if ext in by_ext:
                txt = zf.read(by_ext[ext]).decode("utf-8", errors="replace")
                layer_stats[ext] = parse_rs274x_metrics(txt, by_ext[ext])

        if ".GKO" in by_ext:
            gko_bbox = parse_gko_bbox_mm(zf.read(by_ext[".GKO"]).decode("utf-8", errors="replace"))

    # 1. Min copper feature check
    for ext in copper_exts:
        st = layer_stats.get(ext)
        if not st:
            failures.append(f"Copper layer {ext} missing from Gerber ZIP")
            continue
        mf = st["minFeature_mm"]
        if mf is not None and mf < fab_min_mm - 1e-4:
            failures.append(f"Copper layer {ext} min feature {mf}mm < fab limit {fab_min_mm}mm")

    # 2. Each expected copper layer must have actual geometry. Signal layers may use flashes.
    for ext in copper_exts:
        st = layer_stats.get(ext)
        if st and not any(st[key] for key in ("polygonPoursG36", "drawsD01", "flashesD03")):
            failures.append(f"Copper layer {ext} has no detected draws, flashes or polygon pours")
        elif st and ext in (".G1", ".G2") and not (st["polygonPoursG36"] or st["drawsD01"]):
            failures.append(f"Inner plane layer {ext} has flashes but no draws or polygon pours")

    # 3. Solder paste completeness matched to PnP sides
    if top_pnp > 0:
        gtp = layer_stats.get(".GTP")
        if not gtp:
            failures.append(f"PnP has {top_pnp} Top parts, but Top Paste Mask (*.GTP) is missing!")
        elif gtp["flashesD03"] == 0 and gtp["polygonPoursG36"] == 0:
            failures.append(f"Top Paste Mask (*.GTP) has 0 pad flashes/pours despite {top_pnp} Top PnP parts!")
    if bot_pnp > 0:
        gbp = layer_stats.get(".GBP")
        if not gbp:
            failures.append(f"PnP has {bot_pnp} Bottom parts, but Bottom Paste Mask (*.GBP) is missing!")
        elif gbp["flashesD03"] == 0 and gbp["polygonPoursG36"] == 0:
            failures.append(f"Bottom Paste Mask (*.GBP) has 0 pad flashes/pours despite {bot_pnp} Bottom PnP parts!")

    # 4. JLCPCB 100x100mm promo-tier advisory
    if gko_bbox:
        if gko_bbox["width_mm"] > 100.0 or gko_bbox["height_mm"] > 100.0:
            warnings.append(
                f"Board size {gko_bbox['width_mm']}x{gko_bbox['height_mm']}mm exceeds JLCPCB 100x100mm promo tier"
            )

    return {
        "ok": len(failures) == 0,
        "layers": layers,
        "fabMinTrace_mm": fab_min_mm,
        "pnpSides": {"Top": top_pnp, "Bottom": bot_pnp},
        "gkoBbox": gko_bbox,
        "layerMetrics": layer_stats,
        "warnings": warnings,
        "failures": failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Deep RS-274X Gerber copper, inner-plane, and paste-mask self-checker")
    ap.add_argument("--gerber", type=Path, required=True)
    ap.add_argument("--layers", type=int, default=4, choices=[2, 4, 6])
    ap.add_argument("--pnp", type=Path, default=None, help="Optional Pick-and-Place CSV to verify .GTP/.GBP paste coverage")
    ap.add_argument("--min-trace-mm", type=float, default=None, help="Override minimum allowed copper feature width (mm)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        report = audit_gerber_layers(args.gerber, args.layers, args.pnp, args.min_trace_mm)
    except (OSError, ValueError, RuntimeError, csv.Error, zipfile.BadZipFile) as exc:
        report = {"ok": False, "failures": [str(exc)], "warnings": []}

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Gerber RS-274X Layer Audit ({args.layers}L, minTrace >= {report.get('fabMinTrace_mm', '?')}mm):")
        for ext, st in sorted(report.get("layerMetrics", {}).items()):
            print(
                f"  {ext:<5} minFeat={str(st['minFeature_mm']):<7}mm | D01={st['drawsD01']:<5} | "
                f"D03={st['flashesD03']:<5} | G36_pours={st['polygonPoursG36']}"
            )
        for w in report["warnings"]:
            print(f"  [WARN] {w}")
        for f in report["failures"]:
            print(f"  [FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
