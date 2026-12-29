"""Cross-check a PCB snapshot against the observed JLCEDA Pro 4.1.126 IPC-D-356A subset.

The comparison is in 0.1 mil ticks. Reject unsupported dialects and geometry
instead of falling back to a proximity search or to endpoint counts alone.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from layout_compare import angle, digest, number, require

GRID_MM = 0.00254
LAND = re.compile(
    r"(317|327)(.{17})(.{6})-(.{4}) (D[0-9]{4}| {5})PA(00|01)"
    r"X ([0-9]{6})Y ([0-9]{6})X([0-9]{4})Y([0-9]{4}| {4})(R[0-9]{3}| {4}) S([023])"
)
POINT = re.compile(r"(?:X([0-9]{1,6}))?(?:Y([0-9]{1,6}))?")
NAME = re.compile(r"[A-Za-z0-9_+./$-]+")


def _body(raw, max_records, four_layer):
    require(isinstance(raw, bytes) and 0 < len(raw) <= 8 * 1024 * 1024, "Use IPC bytes up to 8 MiB")
    text = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n")
    offset = 2 if four_layer else 0
    require(text.count("\n") < max_records + 19 + offset, "Too many IPC records for this snapshot")
    lines = text.split("\n")
    require(all(s and s.isprintable() and len(s) <= 512 for s in lines), "Malformed IPC lines")
    metadata = ("Project Name:", "Board Name:", "PCB Name:", "Date:", "Time:")
    require(
        all(s.startswith("C  " + key) for s, key in zip(lines[: len(metadata)], metadata, strict=True)),
        "Expected Pro IPC header",
    )
    require(
        lines[5:10+offset]
        == [
            "C  --------------- Layer Stackup --------------------",
            "C  Top Layer",
            *(["C  Inner1", "C  Inner2"] if four_layer else []),
            "C  Bottom Layer",
            "C  ------------- Replace The Group ------------------",
            "C  --------------------------------------------------",
        ],
        "Expected Pro IPC with matching stack and no aliases",
    )
    require(
        [s.split() for s in lines[10+offset:17+offset]]
        == [
            ["P", "JOB"],
            ["P", "CODE", "UTF-8"],
            ["P", "UNITS", "CUST", "0"],
            ["P", "TITLE"],
            ["P", "NUM", "1.0"],
            ["P", "REV", "A"],
            ["P", "VER", "IPC-D-356A"],
        ],
        "Expected Pro IPC-D-356A with CUST 0 units",
    )
    require(lines[-1] == "999" and lines[-2].startswith("389BOARD_EDGE "), "Incomplete IPC trailer")
    border = lines[-2].split()
    require(len(border) >= 6 and re.fullmatch(r"X[0-9]+Y[0-9]+", border[1]), "Unknown IPC outline record")
    points = list(_points(border[2:], None))
    require(points[0] == points[-1], "Open IPC outline")
    return lines[17+offset:-2]


def _points(tokens, previous):
    # A missing ordinate means retain it. Modal state may continue on 078,
    # never across two independent 378 records, even on the same net.
    for token in tokens:
        match = POINT.fullmatch(token)
        require(match and (previous or all(match.groups())), "Malformed IPC point or missing initial X/Y")
        previous = tuple(int(v) if v else previous[i] for i, v in enumerate(match.groups()))
        yield previous


def _segment(a, b):
    require(a != b, "Degenerate IPC segment")
    return (a, b) if a < b else (b, a)


def _tracks(lines, four_layer):
    previous = None
    pending = False
    for line in lines:
        if line.startswith("378"):
            require(not pending, "IPC 378 has no segment")
            fields = line[18:].split()
            net = line[3:18].rstrip()
            require(
                NAME.fullmatch(net)
                and net != "N/C"
                and len(fields) >= 3
                and (fields[0] == "L01" or (four_layer and fields[0] == "L04"))
                and re.fullmatch(r"X[1-9][0-9]{0,3}", fields[1]),
                "Expected supported IPC 378 layer with width and initial point",
            )
            layer = 1 if fields[0] == "L01" else 2
            width = int(fields[1][1:])
            previous, tokens, pending = None, fields[2:], True
        else:
            tokens = line[3:].split()
            require(line.startswith("078 ") and previous and tokens, "Unknown IPC record or orphan 078")
        for pt in _points(tokens, previous):
            if previous:
                pending = False
                yield net, width, _segment(previous, pt), layer
            previous = pt
    require(not pending, "Incomplete IPC 378")


def _read(raw, layout, four_layer):
    # At most one record per land or via, and two points per segment,
    # even when every second point begins a continuation.
    lands = len(layout.evidence["pads"]) + len(layout.data["vias"])
    lines = _body(raw, lands + 2 * len(layout.data["tracks"]), four_layer)
    pads, vias = {}, {}
    start = 0
    for line in lines:
        if line.startswith("378"):
            break
        m = LAND.fullmatch(line)
        require(m, f"Malformed IPC land or unexpected record on line {start + (20 if four_layer else 18)}")
        kind, net, ref, pin, drill, layer, x, y, w, h, rotation, mode = m.groups()
        net, ref, pin = net.rstrip(), ref.rstrip(), pin.rstrip()
        pt = int(x), int(y)
        hole = int(drill[1:].strip() or 0)
        require(NAME.fullmatch(net) and NAME.fullmatch(ref), "Ambiguous IPC name")
        if ref == "VIA":
            require(
                not pin
                and kind == "317"
                and layer == "00"
                and mode == "3"
                and not h.strip()
                and not rotation.strip()
                and pt not in vias
                and 0 < hole < int(w)
                and net != "N/C",
                "Invalid or duplicate IPC via",
            )
            vias[pt] = (net, hole, int(w))
        else:
            key = ref, pin
            require(NAME.fullmatch(pin) and key not in pads, f"Invalid or duplicate IPC pad {ref}.{pin}")
            require(
                (kind, layer, mode) == (("317", "00", "0") if hole else ("327", "01", "2"))
                and (hole or not drill.strip())
                and bool(h.strip()) == bool(rotation.strip()),
                f"Invalid IPC drill, layer or shape at {ref}.{pin}",
            )
            dims = (int(w), int(h), int(rotation[1:])) if h.strip() else (int(w),)
            pads[key] = (net, pt, hole, dims)
        start += 1
    require(pads and start < len(lines), "Missing IPC pads or tracks")
    return pads, vias, _tracks(lines[start:], four_layer)


def _position(row):
    # Pads and vias were read at 0.1 mil, then saved with 3 decimals in mm.
    # Reproduce the second rounding too, so a 1 um edit cannot pass as a match.
    pt = tuple(row[k] for k in ("x_mm", "y_mm"))
    ticks = tuple(round(v / GRID_MM) for v in pt)
    require(
        all(v == ((n * 254 + 50) // 100) / 1000 for v, n in zip(pt, ticks, strict=True)),
        "Off-grid IPC pad or via",
    )
    return ticks


def _size(mil):
    # Round holes (e.g. 43.308 mil) and pad sizes independently to the IPC grid.
    require(number(mil) and 0 < mil < 1000, "Unsupported IPC size")
    q = mil * 10
    require(round(q) > 0 and abs(q - round(q)) < 0.5 - 1e-9, "Ambiguous IPC dimension")
    return round(q)


def _pad(row):
    shape = row["shape_mil"]
    hole = row["hole_mil"]
    if row["layer"] == 12:
        require(isinstance(hole, list) and len(hole) == 2 and hole[0] == "ROUND", "Expected round PTH")
        drill = _size(hole[1])
    else:
        require(row["layer"] == 1 and hole is None, "Expected top SMD pad")
        drill = 0
    require(isinstance(shape, list) and len(shape) >= 3, "Missing IPC pad dimensions")
    w, h = map(_size, shape[1:3])
    require(drill < min(w, h), "Invalid IPC drill size")
    if shape[0] == "RECT":
        deg = angle(row)
        require(
            shape[3:] == [0] and number(shape[3]) and deg % 90 == 0,
            "Expected square corners and orthogonal pad",
        )
        dims = w, h, int(deg)
    else:
        require(
            drill and len(shape) == 3 and shape[0] == "ELLIPSE" and shape[1] == shape[2], "Expected round PTH"
        )
        dims = (w,)
    return row["net"] or "N/C", _position(row), drill, dims


def _tick(mm):
    # Trace coordinates and widths retain sub-micrometre resolution in the
    # snapshot. Accept floating point representation noise only.
    n = round(mm / GRID_MM)
    # Form the rational tick before conversion. At 5488 ticks, n*.00254 and
    # the editor's 548.8*.0254 are on opposite sides of the correctly rounded value.
    require(abs(mm - (n * 254) / 100000) <= math.ulp(mm), "Trace not representable on the IPC grid")
    return n


def _check(layout, raw, four_layer):
    require(
        layout.layers == ([1, 2, 15, 16] if four_layer else [1, 2])
        and all(p["layer"] == 1 for p in layout.parts.values())
        and layout.evidence["freePads"] == []
        and layout.evidence["unsupported"] == {}
        and "N/C" not in layout.data["nets"],
        "IPC subset requires the specified stack, top components, no free pads or reserved net names",
    )
    if four_layer:
        copper = [r["layerId"] for r in layout.evidence["stackup"]["layers"] if r["kind"] == "copper"]
        require(copper == [1, 15, 16, 2], "Unexpected IPC layer order")
    pads, vias, tracks = _read(raw, layout, four_layer)
    for row in layout.evidence["pads"]:
        key = row["ref"], row["pin"]
        require(pads.pop(key, None) == _pad(row), f"IPC pad mismatch at {key[0]}.{key[1]}")
    require(not pads, f"Extra IPC pad {next(iter(pads), None)}")
    for via in layout.data["vias"]:
        require(type(via["type"]) is int and via["type"] == 0, "Expected through via")
        expected = via["net"], _size(via["drill_mil"]), _size(via["diameter_mil"])
        require(vias.pop(_position(via), None) == expected, f"IPC via mismatch on {via['net']}")
    require(not vias, "Extra IPC via")
    expected_tracks = Counter()
    for t in layout.data["tracks"]:
        require(t["layer"] == 1 or (four_layer and t["layer"] == 2), "Unexpected IPC trace layer")
        a, b = [(_tick(t[f"x{i}_mm"]), _tick(t[f"y{i}_mm"])) for i in (1, 2)]
        expected_tracks[t["net"], _tick(t["width_mm"]), _segment(a, b), t["layer"]] += 1
    for key in tracks:
        require(expected_tracks[key] > 0, f"Unexpected IPC segment on {key[0]} at {key[2]} (0.1 mil)")
        expected_tracks[key] -= 1
    missing = next(expected_tracks.elements(), None)
    if missing:
        raise ValueError(f"Missing IPC segment on {missing[0]} at {missing[2]} (0.1 mil)")
    return {
        "pads": len(layout.evidence["pads"]),
        "vias": len(layout.data["vias"]),
        "tracks": len(layout.data["tracks"]),
        "noConnects": sum(p["net"] == "" for p in layout.evidence["pads"]),
        "ipcSha256": digest(raw),
        "gridMm": GRID_MM,
        "limits": [
            ("Pro 4.1.126 CUST 0 subset. L01/L04 straight traces, top SMD and round drills." if four_layer else
             "Pro 4.1.126 CUST 0 subset. Top straight traces, rectangular SMD pads and round-drilled through holes."),
            ("Four layers, nonnegative coordinates and unaliased ASCII names. No free pads." if four_layer else
             "Two layers, nonnegative coordinates and unaliased ASCII names. No free pads."),
            "Dimensions resolve to 0.1 mil. Check N/C assignments against the schematic separately.",
            "No outline, pour, mask, MPN, DRC, electrical or physical test verification.",
        ],
    }


def audit(layout, raw: bytes, *, four_layer=False) -> dict:
    """Match the entire supported inventory of a Layout to an independent IPC export."""
    try:
        return _check(layout, raw, four_layer)
    except (KeyError, TypeError, IndexError, AttributeError, ArithmeticError) as exc:
        raise ValueError("Incomplete PCB or IPC evidence") from exc
