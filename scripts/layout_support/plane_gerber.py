"""Narrow reader for unmirrored, 4.5 metric, positive JLCEDA Pro exports.

Not a general CAM parser. Unknown drawing commands, polarity, transforms,
drill profiles and multiple fill regions stop the assessment.
"""

from __future__ import annotations

import io
import math
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field

from .paths import require

UNIT = 100_000
TOP = "Gerber_TopLayer.GTL"
BOTTOM = "Gerber_BottomLayer.GBL"
OUTLINE = "Gerber_BoardOutlineLayer.GKO"
PTH = "Drill_PTH_Through.DRL"
VIA = "Drill_PTH_Through_Via.DRL"
SILK = "Gerber_TopSilkscreenLayer.GTO"
MASK = "Gerber_TopSolderMaskLayer.GTS"
INNER = {15: "Gerber_InnerLayer1.G1", 16: "Gerber_InnerLayer2.G2"}
CUSTOM = "Gerber_CustomLayer1.GCL"
MAX_ZIP = 32 << 20
MAX_EDGES = 2_048


def files(blob, *, legend=False, four_layer=False):
    require(0 < len(blob) <= MAX_ZIP, "Gerber ZIP empty or over 32 MiB")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        entries = z.infolist()
        require(
            len(entries) <= 128 and sum(x.file_size for x in entries) <= 128 << 20, "Oversized Gerber set"
        )
        seen, out = set(), {}
        supported = {TOP, BOTTOM, OUTLINE, PTH, VIA}
        if legend:
            supported.update((SILK, MASK))
        if four_layer:
            supported.update(INNER.values())
            supported.add(CUSTOM)  # LeadShapeLayer on the observed C49257 footprint
        for obj in entries:
            name = obj.filename
            require(
                name == obj.orig_filename
                and "/" not in name
                and "\\" not in name
                and ":" not in name
                and name.strip(" .") == name
                and name.casefold() not in seen,
                "Ambiguous Gerber member",
            )
            seen.add(name.casefold())
            if name not in supported:
                require(
                    name.lower().endswith(
                        (".gto", ".gbo", ".gts", ".gbs", ".gtp", ".gbp", ".gdl", ".gdd", ".txt", ".json")
                    ),
                    "Unsupported layer, drill file or archive member: " + name,
                )
                continue
            require(
                obj.file_size <= 8 << 20
                and not obj.flag_bits & 1
                and obj.compress_type in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED),
                "Unsupported Gerber compression",
            )
            out[name] = z.read(obj).decode("ascii")
        require({TOP, BOTTOM, OUTLINE} <= out.keys(), "Export GTL, GBL and GKO together")
        if four_layer:
            require(set(INNER.values()) <= out.keys(), "Export both positive inner layers")
            if CUSTOM in out:
                require(out[CUSTOM].startswith("G04 Layer: CustomLayer1*"), "Unexpected auxiliary layer")
        if legend:
            require({SILK, MASK} <= out.keys(), "Include the top silk and mask GTO/GTS exports")
        return out


def mm(p):
    return p[0] / UNIT, p[1] / UNIT


def cross(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def inside(p, ring):
    return (
        sum(
            (a[1] > p[1]) != (b[1] > p[1]) and cross(a, b, p) * (b[1] - a[1]) > 0
            for a, b in zip(ring, ring[1:])
        )
        % 2
        == 1
    )


def disjoint(a, b, c, d):
    return (
        max(a[0], b[0]) < min(c[0], d[0])
        or max(c[0], d[0]) < min(a[0], b[0])
        or max(a[1], b[1]) < min(c[1], d[1])
        or max(c[1], d[1]) < min(a[1], b[1])
        or cross(a, b, c) * cross(a, b, d) > 0
        or cross(c, d, a) * cross(c, d, b) > 0
    )


def uncut(vertices):
    """Undo the exporter's exactly retraced cut-ins. No chords across the ground."""
    require(
        4 <= len(vertices) <= MAX_EDGES and vertices[0] == vertices[-1], "Unsupported or open copper region"
    )
    edges = Counter((a, b) for a, b in zip(vertices, vertices[1:]) if a != b)
    require(edges and max(edges.values()) == 1, "Repeated region edge")
    keep = [(a, b) for a, b in edges if (b, a) not in edges]
    nxt = dict(keep)
    require(nxt and len(nxt) == len(keep) and set(nxt) == set(nxt.values()), "Ambiguous region cut-ins")
    rings = []
    while nxt:
        start = next(iter(nxt))
        ring = [start]
        while True:
            ring.append(nxt.pop(ring[-1]))
            if ring[-1] == start:
                break
        require(len(ring) >= 4, "Degenerate pour contour")
        rings.append(ring)
    # A dark region with two independent islands cannot establish which one
    # carries the ground connection. Touching/self-intersecting rings also stop.
    for i, (a, b) in enumerate(keep):
        for c, d in keep[i + 1 :]:
            if b == c or d == a:
                x, y, z = (a, b, d) if b == c else (c, d, b)
                require(
                    cross(x, y, z) or (y[0] - x[0]) * (z[0] - y[0]) + (y[1] - x[1]) * (z[1] - y[1]) > 0,
                    "Contour doubles back",
                )
                continue
            require(disjoint(a, b, c, d), "Crossing region edges")
    rings.sort(key=lambda r: -abs(sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(r, r[1:]))))
    for ring in rings[1:]:
        require(
            inside(ring[0], rings[0])
            and not any(inside(ring[0], other) for other in rings[1:] if other is not ring),
            "Separated or nested copper islands",
        )
    return [[mm(p) for p in ring] for ring in rings]


@dataclass
class Artwork:
    tracks: list = field(default_factory=list)
    pads: list = field(default_factory=list)
    vias: list = field(default_factory=list)
    rings: list = field(default_factory=list)
    strokes: list = field(default_factory=list)
    cutpoints: set = field(default_factory=set)


FORMAT = "%FSLAX45Y45*%"
TOKEN = re.compile(r"G0([123])X(-?\d{1,9})Y(-?\d{1,9})(?:I(-?\d{1,9})J(-?\d{1,9}))?D0([123])\*")
APERTURE = re.compile(r"%ADD(\d{2,5})([CRO]),(\d{1,4}(?:\.\d{1,7})?)(?:X(\d{1,4}(?:\.\d{1,7})?))?\*%")


def artwork(text, layer):
    art = Artwork()
    header, seen, definitions = set(), set(), {}
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    require(
        lines and lines[-1] == "M02*" and lines[0] == f"G04 Layer: {layer}*",
        "Wrong Gerber layer or terminator",
    )
    require(len(lines) <= 100_000, "Too many Gerber commands")
    scope = aperture = pos = region = None
    for row in lines[:-1]:
        if m := re.fullmatch(r"G04 (Track|Pad|Via|Copper|PolygonModel) (Start|End)\*", row):
            name, action = m.groups()
            if action == "Start":
                allowed = {"PolygonModel"} if layer == "BoardOutlineLayer" else {"Pad", "Via", "Track"}
                if layer in ("BottomLayer", "InnerLayer1", "InnerLayer2"):
                    allowed.add("Copper")
                require(
                    header == {FORMAT, "%MOMM*%", "G75*"}
                    and name in allowed
                    and not scope
                    and name not in seen,
                    "Unexpected object section or Gerber format",
                )
                scope = name
                seen.add(scope)
            else:
                require(scope == name and region is None, "Wrong object section")
                scope = None
            aperture = pos = None
        elif not seen and re.fullmatch(r"G04 [^*%]*\*", row):
            if row.startswith("G04 Scale:"):
                require(
                    row == "G04 Scale: 100 percent, Rotated: No, Reflected: No*",
                    "Export without transforms",
                )
        elif not seen and row in (FORMAT, "%MOMM*%", "G75*"):
            require(row not in header, "Duplicate Gerber format command")
            header.add(row)
        elif not seen and (m := APERTURE.fullmatch(row)):
            key, shape, w, h = m.groups()
            require(
                key not in definitions
                and (shape == "C") == (h is None)
                and min(float(w), float(h or w)) > 0,
                "Invalid aperture",
            )
            definitions[key] = shape, float(w), float(h or w)
        elif row == "G36*":
            require(scope == "Copper" and not art.rings and region is None, "Need one pour region")
            region, pos = [], None
        elif row == "G37*":
            require(region is not None, "Missing region start")
            art.rings = uncut(region)
            if layer in ("InnerLayer1", "InnerLayer2"):
                edges = set(zip(region, region[1:]))
                art.cutpoints = {mm(a) for a, b in edges if a != b and (b, a) in edges}
            region = pos = None
        elif m := re.fullmatch(r"G54D(\d{2,5})\*", row):
            require(scope and region is None and m[1] in definitions, "Missing aperture definition")
            aperture, pos = definitions[m[1]], None
        elif m := TOKEN.fullmatch(row):
            interpolation, x, y, i, j, code = m.groups()
            q = int(x), int(y)
            require((interpolation == "1") == (i is None), "Missing or misplaced arc centre")
            if region is not None:
                require(
                    interpolation == "1" and code == ("1" if region else "2"),
                    "Need one linear cut-in contour",
                )
                region.append(q)
            else:
                require(scope and aperture, "Drawing without object or aperture")
                shape, width, height = aperture
                if scope in ("Pad", "Via"):
                    require(code == "3" and interpolation == "1", "Unsupported pad drawing")
                    (art.pads if scope == "Pad" else art.vias).append((mm(q), aperture))
                elif code == "2":
                    require(interpolation == "1", "Unsupported move")
                else:
                    require(code == "1" and pos is not None and pos != q and shape == "C", "Invalid stroke")
                    if scope == "Copper":
                        c = None
                        if i is not None:
                            c = pos[0] + int(i), pos[1] + int(j)
                            require(
                                c != pos and abs(math.dist(pos, c) - math.dist(q, c)) <= 2,
                                "Invalid copper arc",
                            )
                        art.strokes.append(
                            (
                                mm(pos),
                                mm(q),
                                width / 2,
                                mm(c) if c else None,
                                1 if interpolation == "3" else -1 if c else 0,
                            )
                        )
                    else:
                        require(
                            interpolation == "1",
                            "Only straight tracks and rectangular boards are supported",
                        )
                        art.tracks.append((mm(pos), mm(q), width))
            pos = q
        else:
            raise ValueError("Unsupported Gerber command: " + row[:80])
    require((scope is None or scope == "PolygonModel") and region is None and seen, "Truncated drawing")
    require(len(art.strokes) <= MAX_EDGES, "Too many outline strokes")
    return art


def drills(text):
    data = [r.strip() for r in text.splitlines() if r.strip() and not r.startswith(";")]
    require(
        text.startswith(";TYPE=PLATED")
        and data[:2] == ["M48", "METRIC,LZ,0000.00000"]
        and data[-1:] == ["M30"]
        and data.count("%") == 1,
        "Need plated metric through drills",
    )
    at = data.index("%")
    require(data[at + 1 : at + 3] == ["G05", "G90"], "Unsupported drilling mode")
    tools, active, holes = {}, None, {}
    for row in data[2:at]:
        m = re.fullmatch(r"(T\d{1,4})C(\d{1,4}(?:\.\d{1,7})?)", row)
        require(m and m[1] not in tools and float(m[2]) > 0, "Invalid drill tool")
        tools[m[1]] = float(m[2])
    for row in data[at + 3 : -1]:
        if row in tools:
            active = tools[row]
        else:
            m = re.fullmatch(r"X(-?\d{1,4}(?:\.\d{1,5})?)Y(-?\d{1,4}(?:\.\d{1,5})?)", row)
            require(m and active is not None, "Unexpected drill command")
            pt = float(m[1]), float(m[2])
            require(pt not in holes, "Duplicate hole")
            holes[pt] = active / 2
    return holes
