#!/usr/bin/env python3
"""Compare completed routings of one PCB. This is a selection aid, never a fabricator sign-off."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import math
from pathlib import Path
import sys

from eda_invoke import call_cli_json, compose_script, drc_check, resolve_cli_bin
from layout_support.paths import PATH_KEYS, measure, parse_pair

HERE = Path(__file__).resolve().parent
EPS = 0.0011  # each coordinate in snapshot_pcb is rounded to a micrometre


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def micron(value):
    return int(Decimal(str(value)).scaleb(3).to_integral_value(rounding=ROUND_HALF_UP))


def point(row):
    x, y = row["x_mm"], row["y_mm"]
    require(number(x) and number(y), "Missing or non-finite coordinates")
    return x, y


def angle(row):
    require(number(row["rotation"]), "Missing or invalid rotation")
    return round(row["rotation"] % 360, 6) % 360


def named(value):
    return isinstance(value, str) and value.strip() != ""


def unique(items, key, label):
    result = {}
    for row in items:
        name = key(row)
        require(named(name) and name not in result, f"Missing or duplicate {label} {name!r}")
        result[name] = row
    return result


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def unique_object(pairs):
    obj = {}
    for k, v in pairs:
        require(k not in obj, f"Duplicate JSON key {k!r}")
        obj[k] = v
    return obj


def decode(data):
    obj = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_object)
    require(isinstance(obj, dict), "Expected a JSON object")
    canonical(obj)
    return obj


def read_pin_map(data):
    """Accept the exported Protel 2.0 pin rows or a pin-only extract.

    Generic importers may coalesce duplicates. Here a missing closing delimiter,
    an overwritten net or an endpoint belonging to two nets invalidates the evidence.
    """
    pairs, endpoints = {}, set()
    state, name = "top", None
    for line_no, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
        value = line.strip()
        if not value:
            continue
        if state == "component" and value == "]":
            state = "top"
        elif state == "net" and value == ")":
            require(name and pairs[name], f"Empty Protel2 net block at line {line_no}")
            state, name = "top", None
        elif state == "top" and value in ("[", "("):
            state = "component" if value == "[" else "net"
        elif state == "top" and not pairs and value.upper() in ("PROTEL NETLIST 2.0", "PROTEL NETLIST"):
            continue
        else:
            require(value not in ("[", "]", "(", ")") and state != "top",
                    f"Invalid Protel2 block at line {line_no}")
            if state == "component":
                continue
            if name is None:
                require(value not in pairs, f"Duplicate Protel2 net {value}")
                name = value
                pairs[name] = []
            else:
                pin = value.split()[0]
                ref, _, number = pin.rpartition("-")
                require(ref and number and pin not in endpoints, f"Invalid or duplicate Protel2 endpoint {pin}")
                endpoints.add(pin)
                pairs[name].append(pin)
    require(pairs and state == "top", "Empty or incomplete Protel2 netlist")
    return pairs


def digest(data):
    return hashlib.sha256(data).hexdigest()


def trace_coordinate(value):
    # Pro can reread e.g. 4.810759999999999 as 4.81076 mm after saving.
    # Only snap a float within one representable step of a grid point.
    # Keep off-grid geometry and widths exact, even below the path grid.
    on_grid = round(value, 7)
    if abs(on_grid - value) <= min(math.ulp(value), 1e-11):
        return float(on_grid)
    return value


def line_key(track):
    ends = sorted(
        (trace_coordinate(track[f"x{i}_mm"]), trace_coordinate(track[f"y{i}_mm"])) for i in (1, 2)
    )
    return canonical([track["net"], track["layer"], ends, track["width_mm"]])


def parse_policy(obj):
    allowed = {"allowMove", "minimize", "max", "plane", "minWidthMm"}
    require(set(obj) <= allowed, f"Unknown comparison options {sorted(set(obj)-allowed)}")
    for field in ("allowMove", "minimize"):
        items = obj.get(field, [])
        require(isinstance(items, list) and all(map(named, items)) and len(items) == len(set(items)),
                f"{field} must be a list of distinct names")
    require(obj.get("minimize"), "Define the metric order in minimize")
    for field in ("max", "minWidthMm"):
        limits = obj.get(field, {})
        require(isinstance(limits, dict) and all(named(k) and number(v) and v >= 0 for k, v in limits.items()),
                f"Invalid limits in {field}")
    for name, limit in obj.get("max", {}).items():
        if name == "vias" or name.startswith("hops:"):
            require(type(limit) is int, "Via and layer switch limits must be nonnegative integers")
    if "plane" in obj:
        plane = obj["plane"]
        require(isinstance(plane, dict) and set(plane) == {"layer", "net"} and named(plane["net"])
                and type(plane["layer"]) is int, "Plane needs layer (integer) and net (name)")
    return obj


@dataclass
class Layout:
    path: Path
    data: dict
    sha: str

    def __post_init__(self):
        s = self.data
        e = self.evidence = s.get("layoutEvidence")
        require(isinstance(e, dict), f"{self.path.name} 缺少逐焊盘证据，请运行 layout-compare capture 重新采集")
        require(type(e.get("version")) is int and e["version"] == 1 and named(e["pcbUuid"]), "Run layout-compare capture on the target PCB")
        require(all(isinstance(rows, list) for rows in (s["components"], s["tracks"], s["pours"], s["vias"],
                                                       s["nets"], e["pads"])), "Invalid inventory arrays")
        require(s["nets"] and all(map(named, s["nets"])) and len(set(s["nets"])) == len(s["nets"]),
                "Empty or duplicate net inventory")
        for row in [*s["components"], *s["tracks"], *s["pours"], *e["pads"]]:
            require(type(row["layer"]) is int, "Layer IDs must be integers")
        self.parts = unique(s["components"], lambda c: c["designator"], "component")
        unique(s["components"], lambda c: c["uniqueId"], "component UID")
        unique(s["components"], lambda c: c["primitiveId"], "component primitive")
        require(self.parts and e["pads"] and s["tracks"], "Empty or unrouted board")
        self.layers = e["copperLayers"]
        require(isinstance(self.layers, list) and all(type(i) is int for i in self.layers)
                and type(s["board"]["layers"]) is int and {1, 2}.issubset(self.layers)
                and len(set(self.layers)) == len(self.layers) == s["board"]["layers"],
                "Missing or inconsistent copper layers")
        require(isinstance(e["stackup"], dict) and e["stackup"].get("layers")
                and all(type(l["layerId"]) is int for l in e["stackup"]["layers"])
                and len(self.layers) == sum(l.get("kind") == "copper" for l in e["stackup"]["layers"])
                and set(self.layers) == {l["layerId"] for l in e["stackup"]["layers"] if l.get("kind") == "copper"},
                "Incomplete layer stack")
        require(e["outline_mil"] and all(isinstance(p, list) and p for p in e["outline_mil"]),
                "Missing outline path")
        box = s["board_outline"]
        for axis, size in (("x", "width_mm"), ("y", "height_mm")):
            lo, hi = box[f"min_{axis}_mm"], box[f"max_{axis}_mm"]
            require(all(number(v) for v in (lo, hi, box[size], s["board"][size])) and
                    hi > lo and abs(hi - lo - box[size]) <= EPS and s["board"][size] == box[size],
                    f"Invalid outline {size}")
        rules = e["rules"]
        require(isinstance(rules["current"].get("config"), dict) and rules["current"]["config"]
                and rules["nets"] and all(isinstance(rules[k], list)
                                         for k in ("nets", "regions", "differentialPairs", "lengthGroups")),
                "Missing design rules")
        self.rules = rules.copy()
        # Per-net assignments are keyed by net name. Preserve ordering of prioritized rules.
        if all(r.get("type") == "net" for r in rules["nets"]):
            assignments = unique(rules["nets"], lambda r: r["name"], "net rule")
            require(set(s["nets"]) <= assignments.keys(), "Missing per-net rule assignments")
            self.rules["nets"] = [assignments[n] for n in sorted(assignments)]
        require(isinstance(e["freePads"], list) and isinstance(e["unsupported"], dict), "Missing PCB inventory")
        require(not e["unsupported"], f"Review unsupported geometry in EDA {e['unsupported']}")
        for ref, c in self.parts.items():
            point(c)
            angle(c)
            require(named(c["footprint"]) and (named(c.get("supplierPart")) or named(c.get("part"))) and
                    type(c["primitiveLock"]) is bool and c["layer"] in self.layers, f"Incomplete component {ref}")
        self.pads = unique(e["pads"], lambda p: p["ref"] + "." + p["pin"], "pad")
        self.pinmap = defaultdict(set)
        for key, pad in self.pads.items():
            point(pad)
            angle(pad)
            require(pad["ref"] in self.parts and named(pad["pin"]) and isinstance(pad["net"], str)
                    and pad["shape_mil"] and pad["layer"] in [12, *self.layers], f"Incomplete pad {key}")
            if pad["net"]:
                self.pinmap[pad["net"]].add(pad["ref"] + "-" + pad["pin"])
        require({p["ref"] for p in self.pads.values()} == self.parts.keys(), "Missing component pads")
        require(set(self.pinmap) <= set(s["nets"]), "Pad names a net outside the inventory")
        for pad in e["freePads"]:
            point(pad)
            angle(pad)
            require(type(pad["layer"]) is int and pad["layer"] in [12, *self.layers] and pad["shape_mil"],
                    "Invalid free pad")
        self.length = defaultdict(float)
        summary_um = Counter()
        all_layers, widths = defaultdict(set), defaultdict(set)
        self.width = {}
        self.locked = Counter()
        for t in s["tracks"]:
            net = t["net"]
            coords = [t[k] for k in ("x1_mm", "y1_mm", "x2_mm", "y2_mm")]
            require(named(net) and net in s["nets"] and t["layer"] in self.layers and
                    all(number(x) for x in [*coords, t["width_mm"], t["length_mm"]]) and
                    t["width_mm"] > 0 and type(t["primitiveLock"]) is bool, "Invalid trace")
            length = math.dist(coords[:2], coords[2:])
            require(length > 0 and abs(length - t["length_mm"]) < 1e-6, f"Inconsistent trace length on {net}")
            self.length[net] += length
            summary_um[net] += micron(t["length_mm"])
            all_layers[net].add(t["layer"])
            widths[net].add(micron(t["width_mm"]))
            self.width[net] = min(self.width.get(net, math.inf), t["width_mm"])
            if t["primitiveLock"]:
                self.locked[line_key(t)] += 1
        for via in s["vias"]:
            point(via)
            require(named(via["net"]) and via["net"] in s["nets"] and number(via["drill_mil"]) and number(via["diameter_mil"])
                    and 0 < via["drill_mil"] < via["diameter_mil"] and type(via["primitiveLock"]) is bool,
                    "Invalid via")
            if via["primitiveLock"]:
                self.locked[canonical(via)] += 1
        for p in s["pours"]:
            require(named(p["net"]) and p["layer"] in self.layers and p["boundary_mil"] and named(p["fill"])
                    and type(p["preserveSilos"]) is bool, "Missing copper pour evidence")
        counts = {"componentCount": len(self.parts), "trackCount": len(s["tracks"]),
                  "pourCount": len(s["pours"]), "netCount": len(s["nets"])}
        if "viaCount" in s["summary"]:
            counts["viaCount"] = len(s["vias"])
        require(all(type(s["summary"].get(k)) is int and s["summary"][k] == v for k,v in counts.items()),
                "Incomplete snapshot totals")
        trace_counts = Counter(t["net"] for t in s["tracks"])
        via_counts = Counter(v["net"] for v in s["vias"])
        for net, stat in s["netTrackStats"].items():
            require(type(stat["track_count"]) is int and type(stat["via_count"]) is int
                    and stat["track_count"] == trace_counts[net]
                    and stat["via_count"] == via_counts[net],
                    f"Missing tracks or vias on {net}")
            require(isinstance(stat["layers"], list) and all(type(i) is int for i in stat["layers"])
                    and sorted(stat["layers"]) == sorted(all_layers[net]), f"Inconsistent trace layers on {net}")
            for field, fn in (("min_width_mm", min), ("max_width_mm", max)):
                require(number(stat[field]) and abs(fn(widths[net], default=0) - stat[field] * 1000) < 1e-6,
                        f"Inconsistent {field} on {net}")
            # The client summary accumulates individually rounded lengths.
            require(number(stat["length_mm"]) and abs(summary_um[net] - stat["length_mm"] * 1000) <= 1.000001,
                    f"Inconsistent net length on {net}")
        require(set(self.length) | {v["net"] for v in s["vias"]} == set(s["netTrackStats"]),
                "Missing net track summary")

    @classmethod
    def load(cls, path):
        data = path.read_bytes()
        return cls(path, decode(data), digest(data))

    def comparison_key(self):
        e = self.evidence
        zones = [{k: v for k,v in p.items() if k != "rebuilt"} for p in self.data["pours"]]
        return {
            "PCB identity": e["pcbUuid"], "outline": [self.data["board_outline"], e["outline_mil"]],
            "layer stack": e["stackup"], "rules": self.rules, "free pads": sorted(map(canonical, e["freePads"])),
            "nets": sorted(self.data["nets"]), "pours": sorted(map(canonical, zones)),
        }

    def metrics(self, policy, paths, failures):
        result = {"total": sum(self.length.values()), "vias": len(self.data["vias"])}
        result.update({"length:" + n: v for n,v in sorted(self.length.items())})
        graphs, attempted = {}, set()
        for name in dict.fromkeys([*policy["minimize"], *policy.get("max", {})]):
            if name.startswith(PATH_KEYS):
                metric, pair = name.split(":", 1)
                if pair not in attempted:
                    attempted.add(pair)
                    try:
                        paths[pair] = measure(self, pair, graphs)
                    except ValueError as exc:
                        failures.append(f"Unmeasurable path {pair} — {exc}")
                if pair in paths:
                    result[name] = paths[pair]["lengthMm" if metric == "path" else "switches"]
                continue
            if name.startswith("span:"):
                a, b = name[5:].split("/")
                require(a != b and a in self.pads and b in self.pads, f"Unknown or repeated pad in {name}")
                result[name] = math.dist(point(self.pads[a]), point(self.pads[b]))
            require(name in result, f"Unknown or missing metric {name}")
        return result

    def evaluate(self, original, policy, nets=None):
        s, failures, moves = self.data, [], []
        d = s.get("drc") or {}
        if not (isinstance(d, dict) and d.get("state") == "passed" and "failedItems" in d
                and drc_check(s, snapshot=True)["ok"]):
            failures.append("DRC is not confirmed clean")
        if type(s.get("ratlines")) is not int or s["ratlines"] != 0 or s.get("ratlineError"):
            failures.append(f"Unrouted connections or unknown ratlines ({s.get('ratlines')})")
        if any(p.get("rebuilt") is not True for p in s["pours"]):
            failures.append("Missing copper fill")
        if nets is not None:
            for name in sorted(self.pinmap.keys() | nets.keys()):
                if self.pinmap.get(name, set()) != set(nets.get(name, [])):
                    failures.append(f"Netlist mismatch on {name}")
        if plane := policy.get("plane"):
            layer, net = plane["layer"], plane["net"]
            targets = [p for p in s["pours"] if p["layer"] == layer]
            if not targets or any(p["net"] != net or p["fill"] != "solid" for p in targets):
                failures.append(f"Expected solid {net} pour on L{layer}")
            if any(t["layer"] == layer and t["net"] != net for t in s["tracks"]):
                failures.append(f"Other traces on reference layer L{layer}")
        if original is not self:
            key = self.comparison_key()
            for field, value in original.comparison_key().items():
                if canonical(key[field]) != canonical(value):
                    failures.append(f"Changed {field}")
            if original.locked - self.locked:
                failures.append("Locked trace or via changed")
            for ref in sorted(self.parts.keys() | original.parts.keys()):
                a, b = original.parts.get(ref), self.parts.get(ref)
                if not a or not b:
                    failures.append(f"Added or missing {ref}")
                    continue
                if any(a.get(k) != b.get(k) for k in ("uniqueId", "primitiveId", "footprint", "part", "supplierPart",
                                                       "layer", "primitiveLock")) or angle(a) != angle(b):
                    failures.append(f"Changed part, UID, side, angle or lock on {ref}")
                if point(a) != point(b):
                    moves.append(ref)
                    if a["primitiveLock"] or ref not in policy.get("allowMove", []):
                        failures.append(f"Unauthorized movement of {ref}")
            for key in sorted(self.pads.keys() | original.pads.keys()):
                a, b = original.pads.get(key), self.pads.get(key)
                if not a or not b or any(a[k] != b[k] for k in ("net", "layer", "shape_mil", "hole_mil")) or angle(a) != angle(b):
                    failures.append(f"Pad identity, net or geometry changed at {key}")
                    continue
                p1, p2 = original.parts[a["ref"]], self.parts[b["ref"]]
                if any(abs((b[axis] - a[axis]) - (p2[axis] - p1[axis])) > EPS for axis in ("x_mm","y_mm")):
                    failures.append(f"Pad coordinate changed relative to component at {key}")
        for name, floor in policy.get("minWidthMm", {}).items():
            if name not in self.width or self.width[name] < floor - 1e-9:
                failures.append(f"Check trace width for {name} against {floor} mm")
        paths = {}
        metrics = self.metrics(policy, paths, failures)
        exceeded = []
        for name, limit in policy.get("max", {}).items():
            if name in metrics and metrics[name] > limit + 1e-9:
                exceeded.append(name)
                failures.append(f"{name} {metrics[name]:.15g} > {limit}")
        return {"name": self.path.name, "sha256": self.sha, "eligible": not failures,
                **({"paths": paths} if paths else {}),
                **({"exceeded": exceeded} if exceeded else {}),
                "failures": failures, "moved": moves, "drc": d.get("totalCount") if isinstance(d, dict) else None,
                "ratlines": s.get("ratlines"), "metrics": {k: round(v, 6) for k,v in metrics.items()}}

    def drawing(self):
        return {"bounds": self.data["board_outline"], "layers": self.layers, "pads": list(self.pads.values()),
                "vias": self.data["vias"], "tracks": self.data["tracks"]}


def validate_policy_for(original, policy):
    for name in [*policy["minimize"], *policy.get("max", {})]:
        if name.startswith(PATH_KEYS):
            parse_pair(name.split(":", 1)[1], original.pads)
    for ref in policy.get("allowMove", []):
        require(ref in original.parts and not original.parts[ref]["primitiveLock"], f"Unknown or locked part {ref}")
    for name in policy.get("minWidthMm", {}):
        require(name in original.pinmap, f"Unknown width net {name}")
    if plane := policy.get("plane"):
        require(plane["net"] in original.pinmap and plane["layer"] in original.layers, "Unknown reference plane")

def compare(layouts, policy, nets=None):
    require(len(layouts) >= 2, "Supply a baseline and at least one candidate")
    original = layouts[0]
    validate_policy_for(original, policy)
    rows = [layout.evaluate(original, policy, nets) for layout in layouts]
    for i, row in enumerate(rows):
        row["index"] = i
        row["delta"] = {k: round(v - rows[0]["metrics"][k], 6) for k,v in row["metrics"].items()
                        if k in rows[0]["metrics"]}
    eligible = [r for r in rows if r["eligible"]]
    # Micrometre resolution matches the coordinate export. Stable order keeps the baseline in a tie.
    def key(row):
        return tuple(micron(row["metrics"][k]) for k in policy["minimize"])

    ranked = sorted(eligible, key=key)
    winner = ranked[0] if ranked else None
    difference = None
    if len(ranked) >= 2:
        difference = next((name for name, a, b in zip(policy["minimize"], key(ranked[0]), key(ranked[1]))
                           if a != b), None)
    idx = winner["index"] if winner else None
    decision = "reject" if winner is None else ("unchanged" if idx == 0 else "keep")
    return {"ok": bool(winner), "decision": decision, "selected": idx,
            "selectedFile": winner["name"] if winner else None, "netlistCompared": nets is not None,
            "policy": policy, "results": rows,
            "ranking": [r["index"] for r in ranked], "decisiveMetric": difference,
            "scope": "Straight trace centre lines, pad centres and captured checks only. Review pours, return paths, "
                     "silkscreen and fabrication files independently. Path metrics use the shortest explicit wire "
                     "per leg, excluding component interiors, copper fills and via depth."}


def render(report, layouts):
    template = HERE.parent / "resources" / "layout-comparison.template.html"
    payload = canonical({"report": report, "views": [l.drawing() for l in layouts]})
    safe = payload.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return template.read_text("utf-8").replace("__LAYOUT_DATA__", safe)


def capture(args):
    # The caller selects an open PCB. No document switching, saves or automatic write retries.
    config = {"pcbUuid": args.pcb_uuid, "projectId": args.project_id}
    js = compose_script(HERE/"eda"/"snapshot_pcb.js", "__LAYOUT_CAPTURE__", config)
    import tempfile
    with tempfile.TemporaryDirectory() as temp:
        source = Path(temp) / "capture.js"
        source.write_text(js, encoding="utf-8")
        rc, response = call_cli_json(resolve_cli_bin(args.cli_bin),
                                     ["invoke", "--session", args.session, "--code-file", str(source),
                                      "--timeout", "120000"], timeout=130)
    require(not rc and response.get("ok") is True, str(response.get("error") or "EDA capture failed"))
    s = response["value"]
    require(s.get("layoutEvidence"), "No layout evidence")
    data = (canonical(s) + "\n").encode()
    result = Layout(args.out, s, digest(data))
    write(args.out, data)
    return {"ok": True, "file": str(args.out), "sha256": result.sha, "pcbUuid": result.evidence["pcbUuid"],
            "components": len(result.parts), "pads": len(result.pads), "ratlines": s.get("ratlines"),
            "drc": s.get("drc")}


def write(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("xb") as out:
        out.write(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    cap = actions.add_parser("capture", help="Read active PCB with layout evidence into a new JSON file")
    cap.add_argument("--session", required=True)
    cap.add_argument("--out", required=True, type=Path)
    cap.add_argument("--pcb-uuid")
    cap.add_argument("--project-id")
    cap.add_argument("--cli-bin")
    diff = actions.add_parser("reopen", help="Compare two snapshots across save and reopen. Locate missing intervals.")
    diff.add_argument("--before", type=Path, required=True)
    diff.add_argument("--after", type=Path, required=True)
    diff.add_argument("--net", type=Path, required=True)
    diff.add_argument("--out-json", type=Path)
    diff.add_argument("--json", action="store_true")
    cmp = actions.add_parser("compare", help="Filter by hard limits, then compare in priority order")
    cmp.add_argument("--baseline", type=Path, required=True)
    cmp.add_argument("--candidate", type=Path, action="extend", nargs="+", required=True)
    cmp.add_argument("--policy", type=Path, required=True)
    cmp.add_argument("--net", type=Path, help="Expected Protel2 netlist from the verified schematic")
    cmp.add_argument("--out-html", type=Path)
    cmp.add_argument("--out-json", type=Path)
    for cmd in (cap, cmp):
        cmd.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        paths = [p for p in (getattr(args, f, None) for f in ("out", "out_json", "out_html")) if p]
        require(len({p.resolve() for p in paths}) == len(paths), "Use distinct output filenames")
        for p in paths:
            require(not p.exists(), f"Use a new output path. Already exists: {p}")
        if args.action == "capture":
            report = capture(args)
        elif args.action == "reopen":
            from layout_support.reopen import reopen

            require(not args.before.samefile(args.after), "Capture separate before and after snapshots")
            raw = args.net.read_bytes()
            report = reopen(Layout.load(args.before), Layout.load(args.after), read_pin_map(raw))
            report["netSha256"] = digest(raw)
            if args.out_json:
                write(args.out_json, (canonical(report)+"\n").encode("utf8"))
        else:
            rules = args.policy.read_bytes()
            policy = parse_policy(decode(rules))
            layouts = [Layout.load(p) for p in [args.baseline, *args.candidate]]
            net_bytes = args.net.read_bytes() if args.net else None
            nets = read_pin_map(net_bytes) if net_bytes is not None else None
            report = compare(layouts, policy, nets)
            report["policySha256"] = digest(rules)
            if args.net:
                report["netSha256"] = digest(net_bytes)
            if args.out_html:
                write(args.out_html, render(report, layouts).encode("utf-8"))
            if args.out_json:
                write(args.out_json, (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        if args.json or args.action == "capture":
            print(json.dumps(report, ensure_ascii=False, indent=2))
        elif args.action == "reopen":
            print(report["decision"], "线段", report["before"]["tracks"], "→", report["after"]["tracks"],
                  "飞线", report["before"]["ratlines"], "→", report["after"]["ratlines"])
            for problem in report["failures"]:
                print(problem)
            for key,label in (("missing","减少"),("added","新增")):
                for row in report[key][:20]:
                    print(label, row["net"], "L"+str(row["layer"]), row["startMm"], "→",
                          row["endMm"], "mm ×", row["count"])
            print("按网络、层、线宽、锁和中心线核对快照。保存与重开过程需另有记录。")
        else:
            print(report["decision"], report["selectedFile"] or "No eligible layout")
            print("已核对原理图网表" if report["netlistCompared"]
                  else "未提供 --net，仅比对快照之间的连接，未独立核对原理图网表")
            for row in report["results"]:
                print(row["index"], row["name"], " | ".join(row["failures"]) or "eligible", row["metrics"])
        return 0 if report["ok"] else 1
    except (OSError, KeyError, TypeError, AttributeError, ValueError, OverflowError, RecursionError) as exc:
        message = f"Check comparison inputs and evidence ({exc})"
        print(json.dumps({"ok": False, "error": message}, ensure_ascii=False) if args.json else message)
        return 2


if __name__ == "__main__":
    sys.exit(main())
