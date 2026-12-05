#!/usr/bin/env python3
"""
gerber_dfm_audit.py - Automated geometric & assembly DFM verifier for exported
Gerber ZIP, BOM CSV, and Pick-and-Place CSV.

Checks:
  1. Gerber ZIP contains expected copper layers (2L: GTL/GBL; 4L: +G1/G2; 6L: +G3/G4),
     board outline (GKO), silkscreen (GTO/GBO), solder mask (GTS/GBS), and drill files (DRL).
  2. Parses .GKO outline geometry to verify exported Gerber board dimensions (width x height mm).
  3. Parses .DRL Excellon drill tables to verify min drill diameter >= fab capability (default 0.15mm).
  4. Every BOM row has a valid real LCSC C-number (not blank, not C99xxxxxxx pseudo-ID), supporting EN/CN headers.
  5. Pick-and-Place CSV parses cleanly, matches BOM designators, checks for stacked duplicate (x,y,layer) parts,
     and optionally checks all placements fall inside the board outline bounds.

Usage:
  python gerber_dfm_audit.py --gerber PromptBadge_V2_Gerber.zip --bom PromptBadge_V2_BOM.csv --pnp PromptBadge_V2_PickAndPlace.csv --layers 4 --width-mm 96.5 --height-mm 49.5
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
import zipfile
from pathlib import Path


def read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def _col(row: dict, *keys: str) -> str:
    for k in keys:
        if k in row and row[k] is not None:
            return str(row[k]).strip()
    lower_map = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
    for k in keys:
        v = lower_map.get(k.lower())
        if v is not None:
            return str(v).strip()
    return ""


def _parse_float_mm(val: str) -> float | None:
    if not val:
        return None
    s = val.strip().lower()
    factor = 1.0
    if s.endswith("mil"):
        factor = 0.0254
        s = s[:-3]
    elif s.endswith("mm"):
        s = s[:-2]
    try:
        return float(s.strip()) * factor
    except ValueError:
        return None


def parse_gko_bbox_mm(gko_text: str) -> dict | None:
    """Parse RS-274X Gerber outline file for X/Y min/max bounding box in mm."""
    unit_to_mm = 1.0
    if "%MOIN*%" in gko_text:
        unit_to_mm = 25.4
    elif "%MOMM*%" in gko_text:
        unit_to_mm = 1.0

    m_fs = re.search(r"%FS[LT][AI]X(\d)(\d)Y(\d)(\d)\*%", gko_text)
    x_dec = int(m_fs.group(2)) if m_fs else 4
    y_dec = int(m_fs.group(4)) if m_fs else 4
    x_scale = (10.0 ** (-x_dec)) * unit_to_mm
    y_scale = (10.0 ** (-y_dec)) * unit_to_mm

    xs: list[float] = []
    ys: list[float] = []
    cur_x: float | None = None
    cur_y: float | None = None
    for cmd in gko_text.split("*"):
        cmd = cmd.strip()
        if not cmd or cmd.startswith("%") or cmd.startswith("G04"):
            continue
        mx = re.search(r"X([+-]?\d+)", cmd)
        my = re.search(r"Y([+-]?\d+)", cmd)
        if mx:
            cur_x = int(mx.group(1)) * x_scale
        if my:
            cur_y = int(my.group(1)) * y_scale
        if (mx or my) and ("D01" in cmd or "D02" in cmd or "D03" in cmd):
            if cur_x is not None:
                xs.append(cur_x)
            if cur_y is not None:
                ys.append(cur_y)

    if not xs or not ys:
        return None
    return {
        "minX_mm": round(min(xs), 3),
        "maxX_mm": round(max(xs), 3),
        "minY_mm": round(min(ys), 3),
        "maxY_mm": round(max(ys), 3),
        "width_mm": round(max(xs) - min(xs), 3),
        "height_mm": round(max(ys) - min(ys), 3),
    }


def parse_drl_stats(drl_texts: list[str]) -> dict:
    """Parse Excellon drill files for tool diameters (mm) and total drill hits."""
    tools_mm: list[float] = []
    hits = 0
    for txt in drl_texts:
        to_mm = 1.0 if "METRIC" in txt.upper() else 25.4
        for m in re.finditer(r"(?m)^T\d+[^\r\n]*C([0-9.]+)", txt):
            d_mm = round(float(m.group(1)) * to_mm, 4)
            if d_mm > 0:
                tools_mm.append(d_mm)
        for ln in txt.splitlines():
            s = ln.strip()
            if s.startswith("X") and "Y" in s and not s.startswith("X0Y0"):
                hits += 1
    return {
        "toolCount": len(tools_mm),
        "minDrill_mm": min(tools_mm) if tools_mm else None,
        "maxDrill_mm": max(tools_mm) if tools_mm else None,
        "drillHits": hits,
    }


def audit_gerber(
    zip_path: Path,
    layers: int,
    expect_w: float | None,
    expect_h: float | None,
    dim_tol_mm: float,
    min_drill_mm: float,
) -> tuple[dict, list[str], list[str]]:
    failures: list[str] = []
    warnings: list[str] = []
    if not zip_path.exists() or zip_path.stat().st_size == 0:
        return {"exists": False}, [f"Gerber ZIP missing or empty: {zip_path}"], warnings

    with zipfile.ZipFile(zip_path, "r") as zf:
        entries = {info.filename: info.file_size for info in zf.infolist()}
        required_exts = [".GTL", ".GBL", ".GKO", ".GTS", ".GBS", ".GTO", ".GBO", ".DRL"]
        if layers >= 4:
            required_exts.extend([".G1", ".G2"])
        if layers >= 6:
            required_exts.extend([".G3", ".G4"])

        present = {}
        for ext in required_exts:
            matches = [(n, s) for n, s in entries.items() if n.upper().endswith(ext)]
            present[ext] = matches
            if not matches:
                failures.append(f"Missing required Gerber layer/file matching *{ext}")
            elif all(s == 0 for _, s in matches):
                failures.append(f"Gerber layer *{ext} is 0 bytes")

        # Parse GKO outline bounding box
        gko_bbox = None
        if present.get(".GKO"):
            gko_name = present[".GKO"][0][0]
            gko_bbox = parse_gko_bbox_mm(zf.read(gko_name).decode("utf-8", errors="replace"))
            if gko_bbox and expect_w is not None and expect_h is not None:
                dw = abs(gko_bbox["width_mm"] - expect_w)
                dh = abs(gko_bbox["height_mm"] - expect_h)
                if dw > dim_tol_mm or dh > dim_tol_mm:
                    failures.append(
                        f"Gerber GKO board size mismatch: expected {expect_w}x{expect_h}mm, "
                        f"got {gko_bbox['width_mm']}x{gko_bbox['height_mm']}mm (tol {dim_tol_mm}mm)"
                    )

        # Parse DRL drill sizes
        drl_texts = [zf.read(n).decode("utf-8", errors="replace") for n, _ in present.get(".DRL", [])]
        drl_stats = parse_drl_stats(drl_texts)
        if drl_stats["minDrill_mm"] is not None and drl_stats["minDrill_mm"] < min_drill_mm:
            failures.append(
                f"Min drill {drl_stats['minDrill_mm']}mm < fab limit {min_drill_mm}mm"
            )
        if drl_stats["drillHits"] == 0 and layers >= 4:
            warnings.append("Zero Excellon drill hits parsed in DRL files")

    info = {
        "fileCount": len(entries),
        "zipBytes": zip_path.stat().st_size,
        "requiredPresent": {k: len(v) for k, v in present.items()},
        "gkoBbox": gko_bbox,
        "drill": drl_stats,
    }
    return info, failures, warnings


def audit_bom(bom_path: Path) -> tuple[dict, set[str], list[str]]:
    failures = []
    text = read_text_auto(bom_path)
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in sample.splitlines()[0] else csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)

    designators: set[str] = set()
    missing_lcsc = []
    pseudo_lcsc = []
    total_qty = 0
    rows = 0

    for row in reader:
        des_str = _col(row, "Designator", "Ref", "位号")
        sp = _col(row, "Supplier Part", "LCSC", "LCSC Part", "LCSC Part #", "供应商编号", "立创编号")
        if not des_str and not sp:
            continue
        rows += 1
        qty_s = _col(row, "Quantity", "Qty", "数量") or "0"
        qty = int(float(qty_s)) if qty_s else 0
        total_qty += qty
        for d in [x.strip() for x in re.split(r"[,;\s]+", des_str) if x.strip()]:
            designators.add(d)
        if not sp or not sp.upper().startswith("C"):
            missing_lcsc.append(des_str)
        elif sp.upper().startswith("C99"):
            pseudo_lcsc.append(f"{des_str}:{sp}")

    if missing_lcsc:
        failures.append(f"BOM rows missing LCSC C-number: {missing_lcsc}")
    if pseudo_lcsc:
        failures.append(f"BOM rows using community pseudo C99* IDs: {pseudo_lcsc}")

    return {"rows": rows, "totalQty": total_qty, "uniqueDesignators": len(designators)}, designators, failures


def audit_pnp(
    pnp_path: Path,
    bom_designators: set[str],
    gko_bbox: dict | None,
) -> tuple[dict, list[str], list[str]]:
    failures: list[str] = []
    warnings: list[str] = []
    text = read_text_auto(pnp_path)
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in sample.splitlines()[0] else csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)

    pnp_des: set[str] = set()
    layers_seen: dict[str, int] = {}
    coords: list[tuple[str, str, float, float]] = []
    out_of_bounds: list[str] = []

    for row in reader:
        d = _col(row, "Designator", "Ref", "位号")
        if not d:
            continue
        pnp_des.add(d)
        ly = _col(row, "Layer", "Side", "层") or "unknown"
        layers_seen[ly] = layers_seen.get(ly, 0) + 1
        mx = _parse_float_mm(_col(row, "Mid X", "Center-X(mm)", "PosX", "X", "中心点X"))
        my = _parse_float_mm(_col(row, "Mid Y", "Center-Y(mm)", "PosY", "Y", "中心点Y"))
        if mx is not None and my is not None:
            coords.append((d, ly, mx, my))
            if gko_bbox:
                margin = 5.0  # allow slight overhang for edge USB-C connectors
                if not (
                    gko_bbox["minX_mm"] - margin <= mx <= gko_bbox["maxX_mm"] + margin
                    and gko_bbox["minY_mm"] - margin <= my <= gko_bbox["maxY_mm"] + margin
                ):
                    out_of_bounds.append(f"{d}@({mx:.2f},{my:.2f})")

    # Detect stacked/duplicate coordinates on the same layer (< 0.05 mm apart)
    overlaps: list[str] = []
    for i in range(len(coords)):
        d1, l1, x1, y1 = coords[i]
        for j in range(i + 1, len(coords)):
            d2, l2, x2, y2 = coords[j]
            if l1 == l2 and math.hypot(x1 - x2, y1 - y2) < 0.05:
                overlaps.append(f"{d1}&{d2}({l1}@{x1:.2f},{y1:.2f})")

    missing_in_pnp = sorted(bom_designators - pnp_des)
    extra_in_pnp = sorted(pnp_des - bom_designators)
    if missing_in_pnp:
        failures.append(f"Designators in BOM missing from PnP ({len(missing_in_pnp)}): {missing_in_pnp[:15]}")
    if overlaps:
        failures.append(f"Duplicate/stacked PnP coordinates on same layer ({len(overlaps)}): {overlaps[:10]}")
    if out_of_bounds:
        warnings.append(f"PnP placements >5mm outside Gerber outline ({len(out_of_bounds)}): {out_of_bounds[:10]}")

    return {
        "pnpCount": len(pnp_des),
        "byLayer": layers_seen,
        "missingInPnp": missing_in_pnp[:20],
        "extraInPnp": extra_in_pnp[:20],
        "stackedOverlaps": overlaps[:10],
        "outOfBounds": out_of_bounds[:10],
    }, failures, warnings


def emit_jlc_smt_package(bom_path: Path, pnp_path: Path, out_dir: Path) -> dict:
    """Convert EasyEDA BOM/PnP CSVs into ready-to-upload JLCPCB SMT CSVs + polarity checklist."""
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. JLC_BOM.csv: Comment, Designator, Footprint, LCSC Part #
    bom_text = read_text_auto(bom_path)
    b_sample = bom_text[:2048]
    try:
        b_dialect = csv.Sniffer().sniff(b_sample, delimiters="\t,;")
    except csv.Error:
        b_dialect = csv.excel_tab if "\t" in b_sample.splitlines()[0] else csv.excel
    b_reader = csv.DictReader(io.StringIO(bom_text), dialect=b_dialect)

    des_to_meta: dict[str, tuple[str, str, str]] = {}
    bom_out_path = out_dir / "JLC_BOM.csv"
    bom_rows_written = 0
    with bom_out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for row in b_reader:
            des_str = _col(row, "Designator", "Ref", "位号")
            lcsc = _col(row, "Supplier Part", "LCSC", "LCSC Part", "LCSC Part #", "供应商编号", "立创编号")
            if not des_str and not lcsc:
                continue
            comment = _col(row, "Name", "Comment", "Value", "Manufacturer Part", "名称", "值") or lcsc
            fp = _col(row, "Footprint", "Package", "封装")
            w.writerow([comment, des_str, fp, lcsc])
            bom_rows_written += 1
            for d in [x.strip() for x in re.split(r"[,;\s]+", des_str) if x.strip()]:
                des_to_meta[d] = (comment, fp, lcsc)

    # 2. JLC_CPL.csv: Designator, Mid X, Mid Y, Layer, Rotation
    pnp_text = read_text_auto(pnp_path)
    p_sample = pnp_text[:2048]
    try:
        p_dialect = csv.Sniffer().sniff(p_sample, delimiters="\t,;")
    except csv.Error:
        p_dialect = csv.excel_tab if "\t" in p_sample.splitlines()[0] else csv.excel
    p_reader = csv.DictReader(io.StringIO(pnp_text), dialect=p_dialect)

    cpl_out_path = out_dir / "JLC_CPL.csv"
    cpl_rows_written = 0
    polarity_groups: dict[tuple[str, str, str, str, str], list[str]] = {}
    polar_prefixes = ("U", "D", "LED", "Q", "J", "SW", "Y", "IC")

    with cpl_out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for row in p_reader:
            d = _col(row, "Designator", "Ref", "位号")
            if not d:
                continue
            mx = _parse_float_mm(_col(row, "Mid X", "Center-X(mm)", "PosX", "X", "中心点X"))
            my = _parse_float_mm(_col(row, "Mid Y", "Center-Y(mm)", "PosY", "Y", "中心点Y"))
            ly_raw = _col(row, "Layer", "Side", "层").upper()
            layer = "Top" if ly_raw.startswith("T") else ("Bottom" if ly_raw.startswith("B") else ly_raw or "Top")
            rot = _col(row, "Rotation", "Rot", "旋转角度") or "0"
            w.writerow([d, f"{mx:.4f}mm" if mx is not None else "", f"{my:.4f}mm" if my is not None else "", layer, rot])
            cpl_rows_written += 1

            prefix = re.match(r"^[A-Za-z]+", d)
            if prefix and prefix.group(0).upper() in polar_prefixes:
                comment, fp, lcsc = des_to_meta.get(d, ("", "", ""))
                key = (lcsc, comment, fp, layer, rot)
                polarity_groups.setdefault(key, []).append(d)

    # 3. SMT_POLARITY_CHECKLIST.md
    chk_path = out_dir / "SMT_POLARITY_CHECKLIST.md"
    lines = [
        "# JLCPCB SMT Polarity & Rotation Sign-Off Checklist",
        "",
        "Verify Pin-1 dot / Cathode band / Connector opening orientation in JLCPCB 3D Placement Preview before paying:",
        "",
        "| LCSC | Part / Comment | Footprint | Layer | Rotation | Qty | Designators | Checked |",
        "| --- | --- | --- | --- | ---: | ---: | --- | :---: |",
    ]
    for (lcsc, comment, fp, layer, rot), dlist in sorted(polarity_groups.items()):
        preview = ", ".join(dlist[:6]) + (f" ... (+{len(dlist)-6})" if len(dlist) > 6 else "")
        lines.append(f"| `{lcsc}` | {comment} | {fp} | {layer} | {rot}° | {len(dlist)} | {preview} | [ ] |")
    chk_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {
        "outDir": str(out_dir),
        "jlcBomCsv": str(bom_out_path),
        "jlcBomRows": bom_rows_written,
        "jlcCplCsv": str(cpl_out_path),
        "jlcCplRows": cpl_rows_written,
        "polarityChecklistMd": str(chk_path),
        "polarityGroupCount": len(polarity_groups),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify Gerber ZIP, BOM CSV, and Pick-and-Place CSV for DFM readiness")
    ap.add_argument("--gerber", type=Path, required=True)
    ap.add_argument("--bom", type=Path, required=True)
    ap.add_argument("--pnp", type=Path, required=True)
    ap.add_argument("--layers", type=int, default=4, choices=[2, 4, 6])
    ap.add_argument("--width-mm", type=float, default=None, help="Expected board width (mm) to verify against GKO")
    ap.add_argument("--height-mm", type=float, default=None, help="Expected board height (mm) to verify against GKO")
    ap.add_argument("--dim-tol-mm", type=float, default=0.25, help="Allowed GKO dimension tolerance in mm (default 0.25)")
    ap.add_argument("--min-drill-mm", type=float, default=0.15, help="Minimum fab-capable drill diameter in mm (default 0.15)")
    ap.add_argument("--emit-jlc-dir", type=Path, default=None, help="Emit JLCPCB-ready JLC_BOM.csv, JLC_CPL.csv & SMT_POLARITY_CHECKLIST.md")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    g_info, g_fail, g_warn = audit_gerber(
        args.gerber, args.layers, args.width_mm, args.height_mm, args.dim_tol_mm, args.min_drill_mm
    )
    b_info, b_des, b_fail = audit_bom(args.bom)
    p_info, p_fail, p_warn = audit_pnp(args.pnp, b_des, g_info.get("gkoBbox"))
    jlc_pkg = emit_jlc_smt_package(args.bom, args.pnp, args.emit_jlc_dir) if args.emit_jlc_dir else None

    failures = g_fail + b_fail + p_fail
    warnings = g_warn + p_warn
    report = {
        "ok": len(failures) == 0,
        "expectedLayers": args.layers,
        "gerber": g_info,
        "bom": b_info,
        "pnp": p_info,
        "jlcSmtPackage": jlc_pkg,
        "warnings": warnings,
        "failures": failures,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        bbox = g_info.get("gkoBbox")
        dim_s = f"{bbox['width_mm']}x{bbox['height_mm']}mm" if bbox else "unknown"
        drl = g_info.get("drill") or {}
        drl_s = f"min={drl.get('minDrill_mm')}mm, hits={drl.get('drillHits')}"
        print(f"Gerber ({args.layers}L): {g_info.get('fileCount',0)} files, {g_info.get('zipBytes',0)} B | GKO: {dim_s} | Drills: {drl_s}")
        print(f"BOM: {b_info['rows']} line items, {b_info['totalQty']} total parts ({b_info['uniqueDesignators']} unique designators)")
        print(f"PnP: {p_info['pnpCount']} placements | Layers: {p_info['byLayer']} | Overlaps: {len(p_info['stackedOverlaps'])}")
        for w in warnings:
            print(f"[WARN] {w}")
        for f in failures:
            print(f"[FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
