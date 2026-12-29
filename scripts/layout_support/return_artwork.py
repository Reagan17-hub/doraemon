"""Bind a closed four-layer JLCEDA project to actual copper, drills and IPC-D-356A."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import math

from layout_compare import canonical, digest, named, number, require
from . import bypass_legend, ipc_witness
from . import plane_binding as bind, plane_gerber as gb
from .plane_geometry import Plane


@dataclass
class Copper:
    rows: list
    planes: dict
    checks: dict
    top: gb.Artwork
    bottom: gb.Artwork
    holes: dict
    fixed_art: str


def check_stack(layout):
    stack = layout.evidence["stackup"]
    require(stack["unit"] == "mil" and layout.layers == [1, 2, 15, 16], "Use the supported four-layer stack")
    layers = [l for l in stack["layers"] if l["kind"] != "other"]
    require(number(stack["totalThickness"]) and
            math.isclose(stack["totalThickness"], math.fsum(l["thickness"] for l in stack["layers"]),
                         abs_tol=1e-5), "Stack thickness differs from the layer sum")
    require([l["layerId"] for l in layers] == [1, 361, 15, 362, 16, 363, 2] and
            [l["kind"] for l in layers] == ["copper", "dielectric"] * 3 + ["copper"] and
            all(number(l["thickness"]) and l["thickness"] > 0 and number(l["zIndex"]) for l in layers)
            and all(a["zIndex"] < b["zIndex"] for a, b in zip(layers, layers[1:])),
            "Check physical order and positive thicknesses, including every dielectric")
    require(all(l["layerType"] == "SIGNAL" for l in layers if l["layerId"] in gb.INNER),
            "Use positive inner signal layers with reference pours")
    return [dict(id=l["layerId"], kind=l["kind"], mm=round(l["thickness"] * .0254, 6)) for l in layers]


def check_export(view, result):
    d = result["drc"]
    groups = d["groups"]
    require(result.get("ok") is True and result["pcbUuid"] == view.evidence["pcbUuid"]
            and type(result["remaining"]) is int and result["remaining"] == 0
            and d["state"] == "passed" and not d.get("error") and d.get("passed", True) is True
            and all(type(d[k]) is int and d[k] == 0 for k in ("totalCount", "failedItems"))
            and d["violations"] == [] and all(d.get(k) in (None, 0) for k in ("errorCount", "warningCount"))
            and isinstance(groups, list) and len(groups) >= 8
            and all(named(g["name"]) and type(g["count"]) is int and g["count"] == 0 for g in groups)
            and len({g["name"] for g in groups}) == len(groups), "Unconfirmed export DRC or ratlines")
    return [g["name"] for g in groups]


def contact(art, center, outer, holes):
    """Require the entire land inside the main positive region, excluding isolated flashes."""
    if not gb.inside(center, art.rings[0]) or any(gb.inside(center, r) for r in art.rings[1:]):
        return False
    if any(math.dist(center, other) <= outer + r + bind.PITCH for other, r in holes.items() if other != center):
        return False
    return all(bind.distance(center, a, b) > outer + bind.PITCH
               for ring in art.rings for a, b in zip(ring, ring[1:]))


def load(index, info, layout, result, archive, ipc, policy):
    ref = policy["reference"]
    stack = check_stack(layout)
    drc = check_export(layout, result)
    snap = layout.data
    require(len(snap["pours"]) == len(result["pours"]) == 2 and
            {p["layer"] for p in snap["pours"]} == {p["layer"] for p in result["pours"]} == set(gb.INNER) and
            len({p["id"] for p in result["pours"]}) == 2, "Need exactly two linked inner pours")
    require(ref in layout.pinmap and len(layout.pads) + len(snap["vias"]) <= 2000
            and len(snap["tracks"]) <= 10000 and all(t["layer"] in (1, 2) for t in snap["tracks"]),
            "Expected a reference net and a small board with outer layer traces only")
    ipc_result = ipc_witness.audit(layout, ipc, four_layer=True)
    files = gb.files(archive, legend=True, four_layer=True)
    top = gb.artwork(files[gb.TOP], "TopLayer")
    bottom = gb.artwork(files[gb.BOTTOM], "BottomLayer")
    outline = gb.artwork(files[gb.OUTLINE], "BoardOutlineLayer")
    require(not bottom.rings and not bottom.strokes and not top.rings and not top.strokes,
            "Extra copper pours on the signal layers")
    bind.wire_matches(layout, top, bottom, outline)
    holes = gb.drills(files[gb.PTH])
    via_holes = gb.drills(files[gb.VIA])
    require(via_holes and Counter(top.vias) == Counter(bottom.vias), "Outer via flashes differ")
    vias = snap["vias"]
    flashes = bind.register(vias, top.vias, "top via")
    rows = []
    for v, (p, (shape, w, h)) in zip(vias, flashes):
        require(shape == "C" and w == h and p in via_holes and p in holes and holes[p] == via_holes[p]
                and 0 < holes[p] < w / 2, "Check registration of plated drill and annulus")
        rows.append(dict(net=v["net"], center=p, radius=w/2, drill=holes[p], contacts=[]))
    planes, counts = {}, {}
    for layer, name in gb.INNER.items():
        label = "L" + str(layer-13)
        boundary, = [p for p in snap["pours"] if p["layer"] == layer]
        pour, = [p for p in result["pours"] if p["layer"] == layer]
        require(named(pour["id"]) and pour["net"] == boundary["net"] == ref and
                boundary["fill"] == "solid" and boundary["preserveSilos"] is False and boundary["rebuilt"] is True,
                "Check reference net, solid fill and island removal on " + label)
        art = gb.artwork(files[name], "InnerLayer" + str(layer-14))
        require(art.rings and art.strokes and not art.tracks and Counter(art.vias) == Counter(top.vias)
                and Counter(art.pads) == Counter(bottom.pads)
                and len(holes) * sum(map(len, art.rings)) <= 2_000_000,
                "Missing, modified or unsupported inner copper on " + label)
        rim = bind.check_fill(pour, art)
        bind.check_boundary(boundary["boundary_mil"], art)
        fill_hash = bind.native_plane(index, info, layout, art, layer=layer, pour=pour)
        bind.terminals(layout, ref, top, art, holes, via_holes, rim_count=rim)
        for row in rows:
            if row["net"] == ref and contact(art, row["center"], row["radius"], holes):
                row["contacts"].append(label)
        anchored = sum(label in v["contacts"] for v in rows)
        require(anchored, "No full reference annulus inside " + label)
        counts[label] = dict(connectedVias=anchored, nativeFillSha256=fill_hash, rimStrokes=rim,
                             innerVoids=len(art.rings)-1)
        planes[label] = Plane(art.rings, art.strokes, sorted(holes.items()))
    legend = bypass_legend.inspect(archive, policy["legendMarginMm"], four_layer=True)
    silk, mask = Counter(), defaultdict(tuple)
    text = bypass_legend.read(files[gb.SILK], "TopSilkscreenLayer", silk)["Text"]
    bypass_legend.read(files[gb.MASK], "TopSolderMaskLayer", mask)
    bounds = layout.data["board_outline"]
    gap = min(min(a-bounds["min_x_mm"], b-bounds["min_y_mm"], bounds["max_x_mm"]-c, bounds["max_y_mm"]-d)
              for a, b, c, d in text)
    legend["textToEdgeMm"] = round(gap, 8)
    legend["clear"] &= gap >= policy["legendMarginMm"]
    checks = dict(gerberSha256=digest(archive), stack=stack, platedHoles=len(holes), viaDrills=len(via_holes),
                  reference=counts, legend=legend, ipc=ipc_result, drcGroups=drc)
    # Unused aperture declarations varied even on repeat exports. Check the actual flashes and ink.
    fixed = bind.sha([sorted(map(canonical, art.pads)) for art in (top, bottom)]
                     + [sorted(map(canonical, silk.items())), sorted(map(canonical, mask.items()))])
    return Copper(rows, planes, checks, top, bottom, holes, fixed)
