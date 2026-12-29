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
from bisect import insort
import csv
import html
import io
import json
import math
import re
import sys
import tempfile
import zipfile
from pathlib import Path

from render_dashboard import load_pnp_points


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
        entries = {info.filename: info.file_size for info in zf.infolist() if not info.is_dir()}
        if len({name.casefold() for name in entries}) != sum(not i.is_dir() for i in zf.infolist()):
            failures.append("Duplicate file name in Gerber archive")
        damaged = zf.testzip()
        if damaged:
            failures.append(f"Gerber CRC mismatch for {damaged}")
        required_exts = [".GTL", ".GBL", ".GKO", ".GTS", ".GBS", ".GTO", ".GBO", ".DRL"]
        if layers >= 4:
            required_exts.extend([".G1", ".G2"])
        if layers >= 6:
            required_exts.extend([".G3", ".G4"])
        for name in entries:
            ext = Path(name).suffix.upper()
            if re.fullmatch(r"\.G[0-9]+", ext) and ext not in required_exts:
                failures.append(f"Unexpected inner layer {name} for {layers}L stackup")

        present = {}
        for ext in required_exts:
            matches = [(n, s) for n, s in entries.items() if n.upper().endswith(ext)]
            present[ext] = matches
            if not matches:
                failures.append(f"Missing required Gerber layer/file matching *{ext}")
            elif any(s == 0 for _, s in matches):
                failures.append(f"Gerber layer *{ext} is 0 bytes")
            if len(matches) > 1 and ext != ".DRL":
                failures.append(f"Ambiguous Gerber layer {ext}: {[n for n, _ in matches]}")

        # Parse GKO outline bounding box
        gko_bbox = None
        if present.get(".GKO"):
            gko_name = present[".GKO"][0][0]
            gko_bbox = parse_gko_bbox_mm(zf.read(gko_name).decode("utf-8", errors="replace"))
            if not gko_bbox or min(gko_bbox["width_mm"], gko_bbox["height_mm"]) <= 0:
                failures.append(f"Cannot measure a non-empty board outline from {gko_name}")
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
        # In this Pro profile the via file is a subset of the plated drill file.
        # Prove centre AND diameter equality before reporting physical hole counts.
        from layout_support import plane_gerber as gb
        drills = {n: txt for (n, _), txt in zip(present[".DRL"], drl_texts)}
        if set(drills) == {gb.PTH, gb.VIA} and all(
                ";EasyEDA Pro Client v4.1.126," in txt for txt in drills.values()):
            try:
                plated, vias = (gb.drills(drills[n]) for n in (gb.PTH, gb.VIA))
            except ValueError:
                warnings.append("Unsupported Pro drill dialect. Counts include all raw drill records.")
            else:
                if not vias.items() <= plated.items():
                    failures.append("Via drill centres or sizes disagree with the plated drill file")
                else:
                    drl_stats.update(rawDrillHits=drl_stats["drillHits"], drillHits=len(plated),
                                     viaDrills=len(vias), viaFileIsSubset=True)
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


_PART_HEADERS = frozenset({
    "supplier part", "supplier part number", "lcsc", "lcsc part", "lcsc part #", "lcsc part number",
    "lcsc part no.", "lcsc part no", "lcsc编号", "供应商编号", "立创编号",
})


def supplier_part(row: dict, where: str) -> str:
    """Use one unambiguous part number, regardless of alias, case or CSV column order."""
    parts = {(value or "").strip().upper() for header, value in row.items()
             if header and header.strip().casefold() in _PART_HEADERS and (value or "").strip()}
    if len(parts) > 1:
        raise ValueError(f"{where}: conflicting supplier IDs {', '.join(sorted(parts))}")
    return next(iter(parts), "")


def read_assembly_bom(path: Path) -> list[dict]:
    """Read the same per-board rows for DFM, JLC conversion and recipient checks."""
    text = read_text_auto(path)
    try:
        dialect = csv.Sniffer().sniff(text[:2048], delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in text.partition("\n")[0] else csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect, strict=True)
    headers = [h.strip().casefold() for h in reader.fieldnames or [] if h.strip()]
    if len(headers) != len(set(headers)):
        raise ValueError(f"{path}:1: duplicate BOM column")
    rows = []
    seen: set[str] = set()
    for row in reader:
        where = f"{path}:{reader.line_num}"
        des = _col(row, "Designator", "Designators", "Ref", "Refdes", "Reference", "位号")
        refs = [d for d in re.split(r"[,;\s]+", des) if d]
        if not refs or None in row:
            raise ValueError(f"{where}: missing Designator or extra fields in BOM")
        for ref in refs:
            if ref.upper() in seen:
                raise ValueError(f"{where}: duplicate BOM designator {ref}")
            seen.add(ref.upper())
        qty = _col(row, "Quantity", "Qty", "数量")
        if qty and (not qty.isdecimal() or int(qty) != len(refs)):
            raise ValueError(f"{where}: {des} Quantity={qty} does not match {len(refs)} designators")
        lcsc = supplier_part(row, f"{where}: {des}")
        if not re.fullmatch(r"C[0-9]+", lcsc):
            raise ValueError(f"{where}: {des} missing or invalid LCSC C-number {lcsc!r}")
        if lcsc.startswith("C99"):
            raise ValueError(f"{where}: {des} uses a possible community pseudo-ID {lcsc}. Verify the supplier part")
        rows.append({
            "Comment": _col(row, "Name", "Comment", "Value", "Manufacturer Part", "名称", "值") or lcsc,
            "Designator": ",".join(refs),
            "Footprint": _col(row, "Footprint", "Package", "封装"),
            "LCSC Part #": lcsc,
        })
    if not rows:
        raise ValueError(f"{path}: no BOM rows")
    return rows


def audit_bom(bom_path: Path) -> tuple[dict, set[str], list[str]]:
    try:
        rows = read_assembly_bom(bom_path)
    except (OSError, ValueError, csv.Error) as exc:
        return {"rows": 0, "totalQty": 0, "uniqueDesignators": 0}, set(), [str(exc)]
    designators = {d.upper() for row in rows for d in row["Designator"].split(",")}
    count = len(designators)
    return {"rows": len(rows), "totalQty": count, "uniqueDesignators": count}, designators, []


def nearby_pairs(points: list[dict], distance: float, limit: int = 12) -> tuple[int, list[tuple]]:
    """Count same-side neighbours and keep a bounded sample in original CSV pair order."""
    if distance <= 0:
        return 0, []
    if not math.isfinite(distance):
        raise ValueError("Expected a finite placement clearance")
    cells = {}
    total = 0
    sample = []
    for j, point in enumerate(points):
        side, x, y = point["layer"], point["x"], point["y"]
        if not math.isfinite(x / distance) or not math.isfinite(y / distance):
            raise ValueError(f"{point['des']}: placement is out of numeric range")
        cx, cy = math.floor(x / distance), math.floor(y / distance)
        # A pair closer than one cell width must occupy the same or adjacent cells.
        # Group exact duplicates to avoid enumerating all pairs of unplaced parts at (0, 0).
        for ix in range(cx - 1, cx + 2):
            for iy in range(cy - 1, cy + 2):
                for (px, py), previous in cells.get((side, ix, iy), {}).items():
                    gap = math.hypot(px - x, py - y)
                    if gap >= distance:
                        continue
                    total += len(previous)
                    for i in previous[:limit]:
                        if len(sample) == limit and (i, j) >= sample[-1][:2]:
                            break
                        insort(sample, (i, j, gap))
                        if len(sample) > limit:
                            sample.pop()
        cells.setdefault((side, cx, cy), {}).setdefault((x, y), []).append(j)
    return total, [(points[i], points[j], gap) for i, j, gap in sample]


def audit_pnp(
    pnp_path: Path,
    bom_designators: set[str],
    gko_bbox: dict | None,
) -> tuple[dict, list[str], list[str]]:
    failures: list[str] = []
    warnings: list[str] = []
    try:
        points = load_pnp_points(pnp_path, strict=True)
        overlap_count, pairs = nearby_pairs(points, 0.05, 10)
    except (OSError, ValueError, csv.Error) as exc:
        return {"pnpCount": 0, "byLayer": {}, "stackedOverlaps": []}, [str(exc)], []
    pnp_des: set[str] = set()
    layers_seen: dict[str, int] = {}
    out_of_bounds: list[str] = []
    overlaps = [f"{a['des']}&{b['des']}({a['layer']}@{a['x']:.2f},{a['y']:.2f})" for a, b, _ in pairs]
    for pt in points:
        d, ly, mx, my = pt["des"], pt["layer"], pt["x"], pt["y"]
        pnp_des.add(d.upper())
        layers_seen[ly] = layers_seen.get(ly, 0) + 1
        if gko_bbox and not (
            gko_bbox["minX_mm"] - 5 <= mx <= gko_bbox["maxX_mm"] + 5
            and gko_bbox["minY_mm"] - 5 <= my <= gko_bbox["maxY_mm"] + 5
        ):
            out_of_bounds.append(f"{d}@({mx:.2f},{my:.2f})")

    missing_in_pnp = sorted(bom_designators - pnp_des)
    extra_in_pnp = sorted(pnp_des - bom_designators)
    if missing_in_pnp:
        failures.append(f"Designators in BOM missing from PnP ({len(missing_in_pnp)}): {missing_in_pnp[:15]}")
    if extra_in_pnp:
        failures.append(f"Designators in PnP missing from BOM ({len(extra_in_pnp)}): {extra_in_pnp[:15]}")
    if overlap_count:
        failures.append(f"Duplicate/stacked PnP coordinates on same layer ({overlap_count}): {overlaps}")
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


JLC_FILES = {"jlcBomCsv": "JLC_BOM.csv", "jlcCplCsv": "JLC_CPL.csv",
             "polarityChecklistMd": "SMT_POLARITY_CHECKLIST.md"}


def assembly_records(rows: list[dict], points: list[dict]) -> dict:
    """Join validated BOM and placements on reference, independent of row order/grouping."""
    parts = {ref.upper(): {"part": row["LCSC Part #"], "footprint": row["Footprint"], "comment": row["Comment"]}
             for row in rows for ref in row["Designator"].split(",")}
    if len(points) != len(parts) or {p["des"].upper() for p in points} != parts.keys():
        raise ValueError("BOM and placement designators differ")
    for pt in points:
        parts[pt["des"].upper()].update(side=pt["layer"], positionMm=[pt["x"], pt["y"]],
                                        rotationDeg=float(pt["rot"]) % 360)
    return parts


def read_assembly_records(bom: Path, pnp: Path) -> dict:
    return assembly_records(read_assembly_bom(bom), load_pnp_points(pnp, strict=True))


def changed_fields(before: dict, after: dict) -> dict:
    """The CPL writer emits six decimal places in mm. Compare angles modulo one full turn."""
    changes = {}
    for key, old in before.items():
        new = after[key]
        if old == new:
            continue
        if key == "positionMm" and all(abs(a - b) <= 0.00000051 for a, b in zip(old, new)):
            continue
        if key == "rotationDeg" and abs(math.remainder(new - old, 360)) <= 1e-8:
            continue
        changes[key] = {"before": old, "after": new}
    return changes


def check_conversion(rows: list[dict], points: list[dict], stage: Path) -> dict:
    """Read back the actual emitted CSVs and check every assembly field by reference."""
    source = assembly_records(rows, points)
    target = read_assembly_records(stage / JLC_FILES["jlcBomCsv"], stage / JLC_FILES["jlcCplCsv"])
    if target.keys() != source.keys():
        raise ValueError("JLC conversion changed the set of designators")
    for ref, item in source.items():
        changes = changed_fields(item, target[ref])
        if changes:
            raise ValueError(f"{ref}: JLC conversion changed {', '.join(changes)}")
    return {"ok": True, "verifiedDesignators": len(source)}


def emit_jlc_smt_package(bom_path: Path, pnp_path: Path, out_dir: Path) -> dict:
    """Stage a complete set in a fresh directory. Never fill in missing orientation."""
    rows = read_assembly_bom(bom_path)
    points = load_pnp_points(pnp_path, strict=True)
    des_to_meta = {ref.upper(): (row["Comment"], row["Footprint"], row["LCSC Part #"])
                   for row in rows for ref in row["Designator"].split(",")}
    if set(des_to_meta) != {pt["des"].upper() for pt in points}:
        raise ValueError("JLC export requires matching BOM and placement designators")
    if out_dir.exists() or out_dir.is_symlink():
        raise ValueError(f"Choose a new --emit-jlc-dir to preserve existing files: {out_dir}")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir.parent) as temp:
        stage = Path(temp) / "smt"
        stage.mkdir()
        with (stage / JLC_FILES["jlcBomCsv"]).open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

        groups: dict[tuple, list[str]] = {}
        with (stage / JLC_FILES["jlcCplCsv"]).open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
            for pt in points:
                d, layer = pt["des"], pt["layer"]
                rot = f"{float(pt['rot']) % 360:.12g}"
                writer.writerow([d, f"{pt['x']:.6f}mm", f"{pt['y']:.6f}mm", layer, rot])
                if re.match(r"^(?:U|D|LED|Q|J|SW|Y|IC|CON|CN|BZ)\d", d, re.I):
                    comment, fp, lcsc = des_to_meta[d.upper()]
                    groups.setdefault((lcsc, comment, fp, layer, rot), []).append(d)
        lines = [
            "# JLCPCB SMT Polarity & Rotation Sign-Off Checklist", "",
            "Confirm each pin 1, cathode and connector opening in the placement preview. "
            "Review any polarized parts outside the listed designator groups separately.", "",
            "| LCSC | Part / Comment | Footprint | Layer | Rotation | Qty | Designators | Checked |",
            "| --- | --- | --- | --- | ---: | ---: | --- | :---: |",
        ]
        for (lcsc, comment, fp, layer, rot), refs in sorted(groups.items()):
            fields = [lcsc, comment, fp, layer, rot + "°", str(len(refs)), ", ".join(refs), "[ ]"]
            cells = [html.escape(" ".join(s.splitlines()), quote=False).replace("|", r"\|") for s in fields]
            lines.append("| " + " | ".join(cells) + " |")
        (stage / JLC_FILES["polarityChecklistMd"]).write_text("\n".join(lines) + "\n", encoding="utf-8")
        conversion = check_conversion(rows, points, stage)
        stage.rename(out_dir)

    return {
        "outDir": str(out_dir),
        "conversion": conversion,
        **{key: str(out_dir / name) for key, name in JLC_FILES.items()},
        "jlcBomRows": len(rows), "jlcCplRows": len(points), "polarityGroupCount": len(groups),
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

    try:
        g_info, g_fail, g_warn = audit_gerber(
            args.gerber, args.layers, args.width_mm, args.height_mm, args.dim_tol_mm, args.min_drill_mm
        )
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as exc:
        g_info, g_fail, g_warn = {}, [f"{args.gerber}: {exc}"], []
    b_info, b_des, b_fail = audit_bom(args.bom)
    p_info, p_fail, p_warn = audit_pnp(args.pnp, b_des, g_info.get("gkoBbox"))
    failures = g_fail + b_fail + p_fail
    warnings = g_warn + p_warn
    jlc_pkg = None
    if args.emit_jlc_dir and not failures:
        try:
            jlc_pkg = emit_jlc_smt_package(args.bom, args.pnp, args.emit_jlc_dir)
        except (OSError, ValueError, csv.Error) as exc:
            failures.append(str(exc))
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
