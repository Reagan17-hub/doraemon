#!/usr/bin/env python3
"""
visual_png_audit.py - Pure-stdlib PNG render integrity & non-blank visual self-checker
for rendered schematic (`SCH_Document.renderRegion`) and PCB PNGs.

Zero external dependencies (uses only `struct` + `zlib`). Automatically catches:
  - Missing, corrupted, or 0-byte PNG files
  - Too-small / thumbnail renders (default min 640x400)
  - All-black, all-white, or solid-color blank canvas renders (e.g. unpainted viewport captures)
  - Low visual information / near-empty renders (non-background ink ratio < 0.8%)

Usage:
  python scripts/visual_png_audit.py --images v2_sch_P1.png v2_sch_P2.png v2_pcb_final.png [--json]
"""
from __future__ import annotations

import argparse
import collections
import json
import struct
import sys
import zlib
from pathlib import Path

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def inspect_png(path: Path, min_width: int, min_height: int, min_ink_pct: float) -> dict:
    if not path.exists() or path.stat().st_size == 0:
        return {"file": path.name, "ok": False, "error": "File missing or 0 bytes"}

    raw = path.read_bytes()
    if not raw.startswith(PNG_SIG):
        return {"file": path.name, "ok": False, "error": "Invalid PNG signature"}

    pos = 8
    width = height = bit_depth = color_type = interlace = 0
    idat_chunks: list[bytes] = []
    palette: bytes = b""
    transparency = b""

    while pos + 8 <= len(raw):
        length, ctype = struct.unpack(">I4s", raw[pos : pos + 8])
        cdata = raw[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", cdata)
        elif ctype == b"PLTE":
            palette = cdata
        elif ctype == b"tRNS":
            transparency = cdata
        elif ctype == b"IDAT":
            idat_chunks.append(cdata)
        elif ctype == b"IEND":
            break

    failures: list[str] = []
    warnings: list[str] = []
    if width < min_width or height < min_height:
        failures.append(f"Resolution {width}x{height} below minimum {min_width}x{min_height}")

    # Fast pixel sampling on non-interlaced 8-bit PNGs (all EasyEDA renders are 8-bit RGB/RGBA)
    non_bg_pct = None
    distinct_buckets = None
    mean_luma = None
    dominant_rgb = None

    if interlace == 0 and bit_depth == 8 and color_type in (0, 2, 3, 4, 6) and idat_chunks:
        bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
        stride = width * bpp
        try:
            buf = zlib.decompress(b"".join(idat_chunks))
        except zlib.error as exc:
            return {"file": path.name, "ok": False, "error": f"PNG zlib error: {exc}"}

        if len(buf) != (stride + 1) * height:
            return {"file": path.name, "ok": False, "error": "Unexpected PNG scanline length"}
        # Unfilter scanlines, then sample the visible image on white paper.
        step_y = max(1, height // 100)
        step_x = max(1, width // 140)
        prev = bytearray(stride)
        buckets: collections.Counter[tuple[int, int, int]] = collections.Counter()
        luma_sum = 0.0
        sample_count = 0

        idx = 0
        for y in range(height):
            ftype = buf[idx]
            if ftype > 4:
                return {"file": path.name, "ok": False, "error": "Unknown PNG filter"}
            idx += 1
            row = bytearray(buf[idx : idx + stride])
            idx += stride

            if ftype == 1:  # Sub
                for i in range(bpp, stride):
                    row[i] = (row[i] + row[i - bpp]) & 0xFF
            elif ftype == 2:  # Up
                for i in range(stride):
                    row[i] = (row[i] + prev[i]) & 0xFF
            elif ftype == 3:  # Average
                for i in range(stride):
                    left = row[i - bpp] if i >= bpp else 0
                    row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
            elif ftype == 4:  # Paeth
                for i in range(stride):
                    left = row[i - bpp] if i >= bpp else 0
                    up = prev[i]
                    ul = prev[i - bpp] if i >= bpp else 0
                    row[i] = (row[i] + _paeth(left, up, ul)) & 0xFF

            if y % step_y == 0:
                for x in range(0, width, step_x):
                    o = x * bpp
                    if color_type in (2, 6):
                        r, g, b = row[o], row[o + 1], row[o + 2]
                    elif color_type in (0, 4):
                        r = g = b = row[o]
                    else:  # indexed palette
                        pi = row[o] * 3
                        r, g, b = (palette[pi], palette[pi + 1], palette[pi + 2]) if pi + 3 <= len(palette) else (0, 0, 0)
                    # Pro exports black sheet graphics over transparent black. Ignoring alpha
                    # loses the frame and ink, and can count invisible colour noise as content.
                    alpha = 255
                    if color_type in (4, 6):
                        alpha = row[o + bpp - 1]
                    elif color_type == 3 and row[o] < len(transparency):
                        alpha = transparency[row[o]]
                    elif color_type == 0 and transparency and transparency == bytes((0, r)):
                        alpha = 0
                    elif color_type == 2 and transparency and transparency == bytes((0, r, 0, g, 0, b)):
                        alpha = 0
                    if alpha != 255:
                        r, g, b = (255 - ((255 - channel) * alpha + 127) // 255 for channel in (r, g, b))
                    buckets[(r >> 4, g >> 4, b >> 4)] += 1
                    luma_sum += 0.299 * r + 0.587 * g + 0.114 * b
                    sample_count += 1
            prev = row

        if sample_count > 0:
            dom_bucket, dom_cnt = buckets.most_common(1)[0]
            non_bg_pct = round((1.0 - dom_cnt / sample_count) * 100.0, 2)
            distinct_buckets = len(buckets)
            mean_luma = round(luma_sum / sample_count, 1)
            dominant_rgb = [dom_bucket[0] * 16, dom_bucket[1] * 16, dom_bucket[2] * 16]

            if distinct_buckets <= 1 or non_bg_pct < min_ink_pct:
                failures.append(
                    f"Blank/solid render detected (non-background ink={non_bg_pct}% < {min_ink_pct}%, "
                    f"buckets={distinct_buckets}, dominant RGB={dominant_rgb})"
                )
    else:
        warnings.append(f"Skipped pixel scan (bit_depth={bit_depth}, color_type={color_type}, interlace={interlace})")

    return {
        "file": path.name,
        "bytes": path.stat().st_size,
        "width": width,
        "height": height,
        "nonBackgroundPct": non_bg_pct,
        "distinctColorBuckets": distinct_buckets,
        "meanLuma": mean_luma,
        "dominantRgb": dominant_rgb,
        "ok": len(failures) == 0,
        "warnings": warnings,
        "failures": failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify rendered schematic and PCB PNGs are valid and non-blank")
    ap.add_argument("--images", nargs="+", type=Path, required=True, help="PNG file paths to inspect")
    ap.add_argument("--min-width", type=int, default=640)
    ap.add_argument("--min-height", type=int, default=400)
    ap.add_argument("--min-ink-pct", type=float, default=0.8, help="Minimum non-background pixel percentage (default 0.8%%)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    results = []
    all_failures = []
    all_warnings = []
    for img in args.images:
        r = inspect_png(img, args.min_width, args.min_height, args.min_ink_pct)
        results.append(r)
        if not r["ok"]:
            err_msg = r.get("error") or "; ".join(r.get("failures") or [])
            all_failures.append(f"{img.name}: {err_msg}")
        for w in (r.get("warnings") or []):
            all_warnings.append(f"{img.name}: {w}")

    report = {
        "ok": len(all_failures) == 0,
        "imageCount": len(results),
        "images": results,
        "warnings": all_warnings,
        "failures": all_failures,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for r in results:
            st = "PASS" if r["ok"] else "FAIL"
            print(
                f"  [{st}] {r['file']:<28} {r.get('width',0)}x{r.get('height',0)} | "
                f"ink={r.get('nonBackgroundPct')}% | colors={r.get('distinctColorBuckets')} | luma={r.get('meanLuma')}"
            )
        for f in all_failures:
            print(f"[FAIL] {f}")
        print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
