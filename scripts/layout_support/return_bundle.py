"""Pair a portable native project with replayable before/after and independent manufacturing evidence."""
from __future__ import annotations

import base64
from collections import Counter
from dataclasses import dataclass
import math
from pathlib import Path
import re

import trace_trial as files
from eprj3_inspector import inspect_folder
from layout_compare import Layout, canonical, decode, digest, point, read_pin_map, require, write
from .native import check_native
from .plane_binding import distance
from .reopen import reopen
from .return_artwork import Copper, load
from .return_paths import review, validate
from .shorten import exact_key

NAMES = ("before.json", "after.json", "export.json", "layers.zip", "witness.ipc", "schematic.net")
VERSION = "return-via/1"


@dataclass
class Evidence:
    index: Path
    policy: dict
    view: Layout
    copper: Copper
    report: dict


def verify_parts(index, view):
    """Bind each placed part and its physical pad numbers, including deliberate NCs."""
    check = inspect_folder(index, placements=True)
    placed = check["placements"]
    require(check["passed"] and not check["warnings"] and list(check["copper_layers"].values()) == [4]
            and placed["components"] == len(view.parts)
            and placed["physical_pads"] == placed["logical_pins"] == len(view.pads),
            "Check schematic, board and pin identities. " + " | ".join(check["issues"] + check["warnings"]))
    pins = {}
    for row in placed["rows"]:
        ref = row["designator"]
        comp = view.parts[ref]
        require(row["uid"] == comp["uniqueId"] and row["footprint"] == comp["footprint"]
                and row["lcsc"] == comp["supplierPart"], "Device or footprint differs for " + ref)
        pins.update({f"{ref}.{pin}": net for pin, net in row["pin_nets"].items()})
    require(pins == {k: p["net"] for k, p in view.pads.items()}, "Physical pin map differs")
    return {k: placed[k] for k in ("components", "lcsc", "physical_pads", "logical_pins", "footprint_ids")}


def measure(index, policy, witness):
    validate(policy)
    netlist = read_pin_map(witness["schematic.net"])
    views = [Layout(Path(name), decode(witness[name]), digest(witness[name])) for name in NAMES[:2]]
    before, after = views
    history = reopen(before, after, netlist)
    require(history["ok"], "Reopen check failed. " + " | ".join(history["failures"]))
    original = files.source_files(index)
    _, info = files.identity(index, original)
    files.verify_bindings(after, info)
    parts = verify_parts(index, after)
    stamp = check_native(index, after, info, strict_lines=True, four_layer=True)
    export = decode(witness["export.json"])
    copper = load(index, info, after, export, witness["layers.zip"], witness["witness.ipc"], policy)
    observed = review(after, copper, policy)
    report = dict(**observed, policy=policy, drc=after.data["drc"], ratlines=after.data["ratlines"],
                  summary=after.data["summary"], checks=copper.checks, board=after.data["board"],
                  nativeSha256=stamp, reopen=history, placements=parts)
    return Evidence(index, policy, after, copper, report)


def witnesses(before, after, result, netlist):
    export = {k: result[k] for k in ("ok", "pcbUuid", "pours", "drc", "remaining")}
    packed = [(canonical(item) + "\n").encode("utf8") for item in (before, after, export)]
    packed.extend(base64.b64decode(result[k], validate=True) for k in ("zip", "ipc"))
    return dict(zip(NAMES, [*packed, netlist], strict=True))


def manifest(name, policy, project, witness):
    return dict(schema=VERSION, project=name, policy=policy, documents=files.fingerprint(project),
                evidence=files.fingerprint(witness))


def publish(out, name, policy, project, witness):
    out = out.absolute()
    out.mkdir(parents=True, exist_ok=False)
    files.copy_project(out / "project", name, project)
    for k in NAMES:
        write(out / k, witness[k])
    write(out / "manifest.json", files.encoded(manifest(name, policy, project, witness)))
    return audit(out)


def audit(folder):
    root = folder.absolute()
    require(root.is_dir() and not root.is_symlink(), "Provide an evidence directory")
    for name in ("manifest.json", *NAMES):
        p = root / name
        require(p.is_file() and not p.is_symlink() and 0 < p.stat().st_size <= 32 << 20,
                "Missing or oversized evidence file " + name)
    doc = decode((root / "manifest.json").read_bytes())
    name = doc["project"]
    require(isinstance(name, str) and re.fullmatch(r"[\w .()-]+\.eprj3", name) and name == name.strip(),
            "Expected an unqualified local .eprj3 name")
    index = root / "project" / name
    require(index.resolve().parent.parent == root.resolve() and not index.is_symlink(), "Redirected project")
    witness = {k: (root/k).read_bytes() for k in NAMES}
    expected = manifest(name, doc["policy"], files.source_files(index), witness)
    require(canonical(doc) == canonical(expected), "Mixed evidence or changed native project. Recapture together.")
    result = measure(index, doc["policy"], witness)
    result.report["case"] = root.name
    result.report["manifestSha256"] = digest((root/"manifest.json").read_bytes())
    return result


def free(via, layout, ref):
    """Conservatively pin locked vias or any reference via touching a track."""
    if via["net"] != ref or via["primitiveLock"]:
        return False
    p = point(via)
    radius = via["diameter_mil"] * .0127
    for t in layout.data["tracks"]:
        a = t["x1_mm"], t["y1_mm"]
        b = t["x2_mm"], t["y2_mm"]
        if distance(p, a, b) <= radius + t["width_mm"]/2 + .002:
            return False
    for pad in layout.pads.values():
        shape = pad["shape_mil"]
        if math.dist(p, point(pad)) <= radius + .0127*math.hypot(*shape[1:3]) + .002:
            return False
    return True


def inventory(layout, ref):
    result = Counter()
    for via in layout.data["vias"]:
        v = via.copy()
        if free(via, layout, ref):
            del v["x_mm"], v["y_mm"]
        result[canonical(v)] += 1
    return result


def comparable(first, other):
    require(first.policy == other.policy, "Use identical acceptance criteria")
    a, b = first.view, other.view
    checks = b.evaluate(a, {"minimize": ["total"]}, a.pinmap)
    require(checks["eligible"], "Different board or scope. " + " | ".join(checks["failures"]))
    ref = first.policy["reference"]
    require(Counter(map(exact_key, a.data["tracks"])) == Counter(map(exact_key, b.data["tracks"]))
            and inventory(a, ref) == inventory(b, ref) and first.copper.fixed_art == other.copper.fixed_art,
            "Only positions of free, unlocked reference vias may differ")
    def schematic(index):
        return {k: v for k, v in files.fingerprint(files.source_files(index)).items() if k.startswith("sch/")}
    require(schematic(first.index) == schematic(other.index), "Different schematic sources")


def compare(items):
    require(len(items) >= 2 and len({e.report["case"] for e in items}) == len(items),
            "Compare at least two distinct case names")
    for other in items[1:]:
        comparable(items[0], other)
    names = [e.report["case"] for e in items if e.report["passed"]]
    return dict(passed=bool(names), accepted=names, results=[e.report for e in items])
