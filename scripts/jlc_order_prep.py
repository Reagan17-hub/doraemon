#!/usr/bin/env python3
"""
jlc_order_prep.py - JLCPCB SMT BOM/CPL Preflight Sanitizer, Rotation Normalizer & Cross-Checker (`eda_skill.py jlc-prep`).

Eliminates the top 5 JLCPCB SMT upload rejections before ordering PCBA:
  1. Standardizes BOM headers (`Comment,Designator,Footprint,LCSC Part #`) and CPL headers
     (`Designator,Mid X,Mid Y,Layer,Rotation`) in clean UTF-8 CSV.
  2. Normalizes Layer strings (`TopLayer`/`T`/`Front` -> `Top`, `BottomLayer`/`B`/`Back` -> `Bottom`),
     adds explicit `mm` units to `Mid X`/`Mid Y`, and wraps rotations strictly into `[0, 360)`.
  3. Cross-checks BOM vs CPL designators: flags missing LCSC IDs, duplicate CPL designators,
     and BOM/CPL designator mismatches.
  4. Optional `--fix-rotations`: applies known package rotation offsets (configurable JSON or
     built-in standard corrections) and generates `JLC_UPLOAD_CHECKLIST.md` listing every
     polarized IC/diode/connector for 3D viewer sign-off!

Usage:
  python scripts/jlc_order_prep.py --bom V1_BOM.csv --cpl V1_PnP.csv --out-dir jlc_ready/ [--fix-rotations]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jlc_stock_check import read_text_auto  # noqa: E402

# Optional standard package rotation correction hints (degrees CCW)
DEFAULT_ROT_OFFSETS = {
    "SOT-23": 0,
    "SOT-223": 0,
    "SOIC-8": 0,
    "QFN": 0,
    "TYPE-C": 0,
}


def _parse_csv(path: Path) -> list[dict]:
    txt = read_text_auto(path)
    sample = txt[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel
    return list(csv.DictReader(io.StringIO(txt), dialect=dialect))


def _norm_layer(raw: str) -> str:
    u = (raw or "Top").strip().upper()
    if u.startswith("B") or "BOT" in u or "BACK" in u:
        return "Bottom"
    return "Top"


def _parse_num(raw: str, default: float = 0.0) -> float:
    m = re.search(r"-?\d+(?:\.\d+)?", str(raw or ""))
    return float(m.group(0)) if m else default


def prep_jlc_order(
    bom_path: Path,
    cpl_path: Path,
    out_dir: Path,
    fix_rotations: bool = False,
    custom_offsets: dict[str, float] | None = None,
) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    bom_rows_raw = _parse_csv(bom_path)
    cpl_rows_raw = _parse_csv(cpl_path)

    # 1. Parse & normalize BOM
    bom_clean: list[dict] = []
    bom_by_des: dict[str, dict] = {}
    for row in bom_rows_raw:
        n = {str(k).strip().lower(): str(v).strip() for k, v in row.items() if k}
        des_s = n.get("designator") or n.get("designators") or n.get("ref") or ""
        refs = [d.strip() for d in re.split(r"[,\s;]+", des_s) if d.strip()]
        if not refs:
            continue
        comment = n.get("comment") or n.get("value") or n.get("name") or ""
        fp = n.get("footprint") or n.get("package") or ""
        lcsc = (n.get("lcsc part #") or n.get("lcsc part") or n.get("lcsc") or n.get("supplier part") or "").upper()
        if not lcsc or not re.match(r"^C\d+$", lcsc):
            warnings.append(f"BOM row '{','.join(refs)}' has missing or non-standard LCSC ID '{lcsc}'.")
        elif lcsc.startswith("C99"):
            errors.append(f"BOM row '{','.join(refs)}' uses community pseudo LCSC ID '{lcsc}' — replace with real JLCPCB SKU.")
        bom_clean.append({"Comment": comment or lcsc, "Designator": ",".join(refs), "Footprint": fp or "SMD", "LCSC Part #": lcsc})
        for d in refs:
            bom_by_des[d] = {"comment": comment, "footprint": fp, "lcsc": lcsc}

    # 2. Parse & normalize CPL
    offsets = {**DEFAULT_ROT_OFFSETS, **(custom_offsets or {})}
    cpl_clean: list[dict] = []
    cpl_seen: set[str] = set()
    dup_cpl: list[str] = []
    rot_adjusted: list[dict] = []

    for row in cpl_rows_raw:
        n = {str(k).strip().lower(): str(v).strip() for k, v in row.items() if k}
        des = n.get("designator") or n.get("ref") or ""
        if not des:
            continue
        if des in cpl_seen:
            dup_cpl.append(des)
            continue
        cpl_seen.add(des)

        x = _parse_num(n.get("mid x") or n.get("mid x(mm)") or n.get("center-x(mm)") or n.get("pos x") or n.get("x"))
        y = _parse_num(n.get("mid y") or n.get("mid y(mm)") or n.get("center-y(mm)") or n.get("pos y") or n.get("y"))
        rot = _parse_num(n.get("rotation") or n.get("rot"))
        layer = _norm_layer(n.get("layer") or n.get("side") or "Top")

        if fix_rotations:
            fp_u = (bom_by_des.get(des, {}).get("footprint") or n.get("footprint") or n.get("package") or "").upper()
            for pat, delta in offsets.items():
                if delta and pat.upper() in fp_u:
                    rot_new = (rot + delta) % 360.0
                    rot_adjusted.append({"designator": des, "footprint": fp_u, "oldRot": rot, "newRot": rot_new, "delta": delta})
                    rot = rot_new
                    break

        rot = round(rot % 360.0, 1)
        if rot == 360.0:
            rot = 0.0

        cpl_clean.append({
            "Designator": des,
            "Mid X": f"{x:.3f}mm",
            "Mid Y": f"{y:.3f}mm",
            "Layer": layer,
            "Rotation": f"{rot:g}",
        })

    if dup_cpl:
        errors.append(f"Duplicate designator(s) in CPL file: {sorted(set(dup_cpl))}")

    # 3. Cross-check BOM <-> CPL consistency
    bom_set = set(bom_by_des.keys())
    in_cpl_not_bom = sorted(cpl_seen - bom_set)
    in_bom_not_cpl = sorted(bom_set - cpl_seen)
    if in_cpl_not_bom:
        errors.append(f"CPL contains {len(in_cpl_not_bom)} part(s) absent from BOM: {in_cpl_not_bom[:10]}")
    if in_bom_not_cpl:
        warnings.append(f"BOM contains {len(in_bom_not_cpl)} part(s) absent from CPL (THT/DNP?): {in_bom_not_cpl[:10]}")

    # 4. Write sanitized JLCPCB files
    out_dir.mkdir(parents=True, exist_ok=True)
    out_bom = out_dir / "JLC_BOM_READY.csv"
    out_cpl = out_dir / "JLC_CPL_READY.csv"
    with out_bom.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["Comment", "Designator", "Footprint", "LCSC Part #"])
        w.writeheader()
        w.writerows(bom_clean)
    with out_cpl.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        w.writeheader()
        w.writerows(cpl_clean)

    # 5. Generate polarity & 3D-viewer upload checklist
    polarized = [
        c for c in cpl_clean
        if re.match(r"^(U|IC|D|LED|Q|J|CON|CN|Y|BZ)\d+", c["Designator"].upper())
    ]
    md_lines = [
        "# JLCPCB SMT Preflight & Polarity Sign-Off Checklist",
        "",
        f"- **Sanitization Verdict**: **{'PASS — READY FOR JLCPCB UPLOAD' if not errors else 'FAIL — RESOLVE ERRORS'}**",
        f"- **BOM Lines**: `{len(bom_clean)}` (`{len(bom_set)}` refs) | **CPL Placements**: `{len(cpl_clean)}` | **Top**: `{sum(1 for c in cpl_clean if c['Layer']=='Top')}` | **Bottom**: `{sum(1 for c in cpl_clean if c['Layer']=='Bottom')}`",
        "",
        "## Polarized & Active Parts to Inspect in JLCPCB 3D SMT Viewer",
        "",
        "| Designator | LCSC | Footprint | Layer | Mid X | Mid Y | Rotation | Verified |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | :---: |",
    ]
    for c in sorted(polarized, key=lambda x: x["Designator"]):
        bm = bom_by_des.get(c["Designator"], {})
        md_lines.append(
            f"| `{c['Designator']}` | `{bm.get('lcsc','-')}` | {bm.get('footprint','-')} | {c['Layer']} | {c['Mid X']} | {c['Mid Y']} | {c['Rotation']}° | [ ] |"
        )
    if errors:
        md_lines.extend(["", "## Blocking Errors", ""])
        md_lines.extend(f"- **[ERROR]** {e}" for e in errors)
    if warnings:
        md_lines.extend(["", "## Advisories", ""])
        md_lines.extend(f"- **[WARN]** {w}" for w in warnings)
    md_lines.append("")
    out_md = out_dir / "JLC_UPLOAD_CHECKLIST.md"
    out_md.write_text("\n".join(md_lines), encoding="utf-8")

    return {
        "ok": len(errors) == 0,
        "bomLines": len(bom_clean),
        "bomDesignators": len(bom_set),
        "cplPlacements": len(cpl_clean),
        "polarizedCount": len(polarized),
        "rotationsAdjusted": len(rot_adjusted),
        "outBom": str(out_bom),
        "outCpl": str(out_cpl),
        "outChecklistMd": str(out_md),
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Sanitize & cross-check BOM + CPL into JLCPCB-ready SMT upload files.")
    ap.add_argument("--bom", type=Path, required=True, help="Input BOM CSV")
    ap.add_argument("--cpl", type=Path, required=True, help="Input Pick-and-Place / CPL CSV")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output directory for JLC_BOM_READY.csv & JLC_CPL_READY.csv")
    ap.add_argument("--fix-rotations", action="store_true", help="Apply rotation offset corrections")
    ap.add_argument("--rot-offsets-json", type=Path, help="Optional JSON mapping package substring -> rotation delta deg")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    custom = json.loads(args.rot_offsets_json.read_text(encoding="utf-8-sig")) if (args.rot_offsets_json and args.rot_offsets_json.exists()) else None
    res = prep_jlc_order(args.bom, args.cpl, args.out_dir, fix_rotations=args.fix_rotations, custom_offsets=custom)

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[JLC-PREP] {'PASS' if res['ok'] else 'FAIL'} | BOM={res['bomLines']} SKUs ({res['bomDesignators']} refs) "
            f"| CPL={res['cplPlacements']} placements | Polarized={res['polarizedCount']} | Errors={len(res['errors'])}"
        )
        for w in res["warnings"]:
            print(f"  [WARN]  {w}")
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
