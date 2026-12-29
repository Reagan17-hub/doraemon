"""Conservative text-to-mask and text-to-graphics checks on known Pro 4.1 top Gerbers.

Compare boxes enclosing the complete stroke or region. A small lower bound
requires review. It does not by itself prove that the ink intersects.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

from layout_compare import digest, number, require

from . import plane_gerber as gb
from .bypass_geometry import gap, hull

ROUND_RECT = "7404b6c314efc2d7eddec469b83981ef6858be2502c5835886ff5768b270d32e"
PROLOGUE = {gb.FORMAT, "%MOMM*%", "G75*"}
SHAPE = re.compile(r"%ADD(\d{2,5})(C|R|O|RoundRect),([^*]{1,90})\*%")
MOVE = re.compile(r"G0([123])X(-?\d{1,9})Y(-?\d{1,9})(?:I(-?\d{1,9})J(-?\d{1,9}))?D0([123])\*")


def extent(kind, params, macro):
    require(all(re.fullmatch(r"-?\d{1,4}(?:\.\d{1,7})?", v) for v in params), "Unknown aperture size")
    values = list(map(float, params))
    require(values[0] > 0, "Nonpositive pen width")
    if kind == "RoundRect":
        require(macro and len(values) == 5, "Expected the 4.1 round rectangle macro")
        w, a, b, c, d = values
        require((a == c or b == d) and a * d != b * c, "Rotated or degenerate mask aperture")
        return max(abs(a), abs(c)) + w / 2, max(abs(b), abs(d)) + w / 2
    require(len(values) == (1 if kind == "C" else 2) and values[-1] > 0, "Invalid aperture")
    return values[0] / 2, values[-1] / 2


def bounds(a, b, radius, delta):
    x, y = a
    u, v = b
    if delta:
        # The whole circle encloses either sweep. Never replace an arc with its chord.
        x, y = x + delta[0], y + delta[1]
        r = math.hypot(*delta)
        require(r > 0 and abs(r - math.dist((x, y), b)) <= 0.00003, "Bad silk arc")
        radius += r + 0.00003
        u, v = x, y
    return min(x, u) - radius, min(y, v) - radius, max(x, u) + radius, max(y, v) + radius


def read(text, layer, records=None):
    mask = layer == "TopSolderMaskLayer"
    rows = [s.strip() for s in text.splitlines() if s.strip()]
    require(
        2 < len(rows) <= 50000 and rows[0] == f"G04 Layer: {layer}*" and rows[-1] == "M02*",
        "Check legend layer, file size or terminator",
    )
    opened, header, defs = set(), set(), {}
    macro = False
    group = pen = cursor = region = None
    result = defaultdict(list)
    for s in rows[:-1]:
        if m := re.fullmatch(r"G04 (\w+) (Start|End)\*", s):
            name, action = m.groups()
            if action == "Start":
                require(
                    not group
                    and name not in opened
                    and header == PROLOGUE
                    and name in ({"Pad"} if mask else {"Text", "PolygonModel", "Circle"}),
                    "Unsupported or repeated legend section",
                )
                group = name
                opened.add(name)
            else:
                require(name == group and region is None, "Unmatched Gerber group")
                group = None
            cursor = pen = None
        elif re.fullmatch(r"G04 [^*]*\*", s):
            continue
        elif not opened and s in PROLOGUE and s not in header:
            header.add(s)
        elif mask and not opened and not macro and digest(s.encode("ascii")) == ROUND_RECT:
            macro = True
        elif not opened and (m := SHAPE.fullmatch(s)):
            key, kind, params = m.groups()
            require(key not in defs and (mask or kind == "C"), "Duplicate or unknown legend aperture")
            defs[key] = extent(kind, params.split("X"), macro), (kind, params)
        elif m := re.fullmatch(r"G54D(\d{2,5})\*", s):
            require(group and region is None and m[1] in defs, "Unknown legend pen")
            (pen, aperture), cursor = defs[m[1]], None
        elif s == "G36*" and group in ("PolygonModel", "Circle") and region is None:
            cursor = None
            region = []
        elif s == "G37*" and region and len(region) > 1:
            require(cursor == region[0], "Open silk region")
            result[group].append(hull(region[1:]))
            cursor = region = None
        elif m := MOVE.fullmatch(s):
            require(pen and group and (m[1] == "1") == (m[4] is None), "Unknown Gerber stroke")
            p = gb.mm((int(m[2]), int(m[3])))
            dx, dy = pen
            delta = gb.mm((int(m[4]), int(m[5]))) if m[4] is not None else None
            if mask:
                require(m[6] == "3" and not delta, "Expected mask flashes only")
                if records is not None:
                    records[p] += (aperture,)
                result["centers"].append(p)
                result[group].append((p[0] - dx, p[1] - dy, p[0] + dx, p[1] + dy))
            elif m[6] == "2":
                require(not delta and not region, "Unexpected pen move or region hole")
                if region is not None:
                    region.append(p)
            else:
                require(m[6] == "1" and cursor is not None, "Unknown silk stroke")
                if records is not None:
                    x, y = (round(v * gb.UNIT) for v in cursor)
                    token = (group, aperture, region is not None, m[1], int(m[2]) - x, int(m[3]) - y, delta)
                    records[x, y, token] += 1
                target = region if region is not None else result[group]
                target.append(bounds(cursor, p, 0 if region is not None else dx, delta))
            cursor = p
        else:
            raise ValueError("Unsupported top Gerber command")
    require(region is None and group in (None, "PolygonModel"), "Unclosed legend section")
    return result


def check_artwork(first, second, offset_mil):
    """Preserve each mask aperture and the multiset of ink strokes modulo one translation."""

    def inventory(evidence):
        files = gb.files(evidence.archive, legend=True)
        mask, silk = defaultdict(tuple), Counter()
        read(files[gb.MASK], "TopSolderMaskLayer", mask)
        read(files[gb.SILK], "TopSilkscreenLayer", silk)
        apertures = {name: mask[p] for name, (p, _) in evidence.plane.top_lands.items()}
        require(
            all(len(v) == 1 for v in apertures.values()) and len(apertures) == len(mask),
            "Cannot bind top mask openings to unique pads",
        )
        return apertures, silk

    old_mask, old = inventory(first)
    new_mask, new = inventory(second)
    require(old_mask == new_mask, "Mask apertures changed")
    dx, dy = (round(v * 0.0254 * gb.UNIT) for v in offset_mil)
    # Consume each earlier stroke first. Its unmatched copies can only move forward
    # along the translation vector, even if a moved stroke lands on an old one.
    for key in sorted(old, key=lambda k: k[0] * dx + k[1] * dy):
        x, y, token = key
        fixed = min(new[key], old[key])
        new[key] -= fixed
        new[x + dx, y + dy, token] -= old[key] - fixed
    require(not any(new.values()), "Unrelated top legend changes")


def inspect(archive, minimum, *, four_layer=False):
    require(number(minimum) and 0 < minimum <= 1000, "Specify a positive text margin in millimetres")
    files = gb.files(archive, legend=True, four_layer=four_layer)
    mask = read(files[gb.MASK], "TopSolderMaskLayer")
    silk = read(files[gb.SILK], "TopSilkscreenLayer")
    top = gb.artwork(files[gb.TOP], "TopLayer")
    require(
        Counter(p for p, _ in top.pads) == Counter(mask["centers"]),
        "Expected one mask opening at each top pad and tented vias",
    )
    labels = silk["Text"]
    graphics = silk["PolygonModel"] + silk["Circle"]
    require(
        labels and graphics and mask["Pad"] and len(labels) * (len(graphics) + len(mask["Pad"])) <= 4000000,
        "Check exported text, footprint outlines, mask and legend review budget",
    )
    report = {
        "textStrokes": len(labels),
        "maskOpenings": len(mask["Pad"]),
        "graphics": len(graphics),
        "minimumMm": minimum,
        "clear": True,
    }
    for name, boxes in (("textToMask", mask["Pad"]), ("textToGraphics", graphics)):
        dist, a, b = min((gap(x, y), x, y) for x in labels for y in boxes)
        report[name] = dict(
            lowerBoundMm=round(dist, 8),
            textBoxMm=[round(n, 8) for n in a],
            otherBoxMm=[round(n, 8) for n in b],
        )
        if dist + 1e-10 < minimum:
            report["clear"] = False
    return report
