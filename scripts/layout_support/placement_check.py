"""Strict, read-only comparison of v4 schematic instances and actual PCB placements.

This compares embedded identities and lands. It does not query live distributors,
qualify a footprint against a datasheet, or establish connectivity from copper.
"""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import math

from draft_support.catalogue import valid_code


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _resolve(attrs, device, key):
    # A null override inherits. An explicit blank can mean a deleted assignment.
    return _text(device.get(key) if attrs.get(key) is None else attrs[key])


def attached_device(attrs):
    """Read only the structured embedded identifier, never an arbitrary name/label."""
    name = attrs.get("DeviceName")
    if isinstance(name, str) and name.lstrip().startswith("{"):
        return _text(json.loads(name).get("uuid"))
    return ""


def compare_catalogue(rows, records, issues, warnings, strict):
    """Check both physical pad multiplicity and provenance, even when SCH and PCB agree."""
    counts = defaultdict(int)
    pending = []
    for row in rows:
        code = row["lcsc"]
        record = records.get(code)
        ref = f"{row['pcb']} {row['designator']} {code}"
        problems = []
        if not record:
            status = "unknown"
        else:
            local = record.get("localLand") if not row["footprint_source"] else None
            expected = local or record
            row.update(catalogue_url=record["url"], catalogue_retrieved=record["retrieved"],
                       catalogue_package=record["package"], catalogue_mpn=record["mpn"],
                       catalogue_footprint=record["footprint"],
                       catalogue_footprint_uuid=record.get("footprintUuid"))
            if local:
                row["land_review"] = {"reason": local["reason"], "drawing": local["drawing"]}
            if row["mpn"] != record["mpn"]:
                problems.append(f"MPN {row['mpn']!r}, expected {record['mpn']!r}")
            if row["manufacturer"] not in (record["manufacturer"], record.get("libraryManufacturer")):
                problems.append(f"manufacturer {row['manufacturer']!r}, expected {record['manufacturer']!r}")
            if row["supplier_footprint"] not in (record["package"], *record.get("packageAliases", [])):
                problems.append(f"supplier package {row['supplier_footprint']!r}, expected {record['package']!r}")
            title = local["name"] if local else record["footprint"]
            if row["footprint_name"] != title:
                problems.append(f"footprint {row['footprint_name']!r}, expected {title!r}")
            if sorted(row["pad_numbers"]) != sorted(expected["padNumbers"]):
                problems.append("physical pad numbers or multiplicity differ")
            if record.get("deviceUuid") and row["device_source"] != record["deviceUuid"]:
                problems.append(f"device source differs from {record['deviceUuid']}")
            if not local and record.get("footprintUuid") and row["footprint_source"] != record["footprintUuid"]:
                problems.append(f"footprint source differs from {record['footprintUuid']}")
            digest = local["sha256"] if local else record.get("landSha256")
            if digest and digest != row["land_sha256"]:
                problems.append("land definition differs from reviewed footprint")
            if problems:
                status = "mismatch"
                issues.append(f"{ref} LCSC mismatch: " + ", ".join(problems))
            elif local:
                status = "reviewed-local"
            elif not record.get("footprintUuid"):
                status = "drawing-only"
            else:
                status = "matched"
        row["catalogue_status"] = status
        counts[status] += 1
        if status in ("unknown", "drawing-only"):
            pending.append(f"{ref} ({status})")
    if pending:
        (issues if strict else warnings).append("Missing reviewed LCSC/Pro binding: " + ", ".join(pending))
    return dict(counts)


class PlacementCheck:
    """One observer per native file. Never satisfy an absent PCB library from another file."""

    def __init__(self):
        self.sheets = {}
        self.pcbs = []
        self.issues = []
        self._sheet_uids = set()
        self.pages = {}
        self.units = {}
        self.compared_symbols = 0

    def begin(self, path):
        self.path = path
        self.device = {}
        self.names = {}
        self.lands = defaultdict(dict)
        self.pins = {}
        self.symbols = defaultdict(lambda: defaultdict(dict))
        self.headers = set()
        self.sources = {}
        return self.observe

    def observe(self, kind, uid, head, value):
        typ = head["type"]
        if typ == "DOCHEAD":
            if (kind, uid) in self.headers:
                self.issues.append(f"{self.path} repeated {kind} header {uid}")
            self.headers.add((kind, uid))
            return
        if typ == "META" and kind in {"DEVICE", "FOOTPRINT"}:
            self.sources[kind, uid] = _text((value or {}).get("source")).split("|", 1)[0]
            target = self.device if kind == "DEVICE" else self.names
            if value is None:
                target.pop(uid, None)
            elif kind == "DEVICE":
                target[uid] = value.get("attributes") or {}
            else:
                target[uid] = _text(value.get("title"))
            return
        if kind == "SYMBOL" and typ in ("PART", "PIN", "ATTR"):
            group, key = self.symbols[uid][typ], head["id"]
        elif kind == "FOOTPRINT" and typ == "PAD":
            group, key = self.lands[uid], head["id"]
        elif kind == "PCB" and typ == "PAD_NET":
            link = json.loads(head["id"])
            if not (isinstance(link, list) and len(link) == 4 and link[0] == typ
                    and all(isinstance(v, str) and v for v in link)):
                raise ValueError("Unsupported PAD_NET key")
            group, key = self.pins, tuple(link[1:])
        else:
            return
        if value is None:
            group.pop(key, None)
        else:
            group[key] = value

    def _package(self, ref, fp):
        pads = self.lands.get(fp, {})
        title = self.names.get(fp)
        if not title or not pads:
            self.issues.append(f"{self.path} {ref} missing embedded footprint title or lands ({fp})")
        for pid, item in pads.items():
            xy = [item.get(k) for k in ("centerX", "centerY")]
            shape = item.get("defaultPad") or {}
            size = [shape.get(k) for k in ("width", "height")]
            if not (pid and _text(item.get("num")) and _text(shape.get("padType"))
                    and all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in size)
                    and all(type(v) in (int, float) and math.isfinite(v) for v in xy)):
                self.issues.append(f"{self.path} {ref} incomplete physical land {pid}")
        # Keep ID, hole, dimensions, rotations, layer, mask/paste attributes and
        # repeated numbers. Same package names do not imply the same land pattern.
        return title, hashlib.sha256(_canonical(pads).encode("utf-8")).hexdigest()

    def _symbol(self, ref, symbol, unit, expected):
        data = self.symbols[symbol]
        pins = {i for i, row in data["PIN"].items() if row.get("partId") == unit}
        if not (symbol and unit and unit in data["PART"] and pins):
            self.issues.append(f"{self.path} {ref} missing SYMBOL / PART / PIN evidence")
            return
        numbers = defaultdict(list)
        for a in data["ATTR"].values():
            if a.get("key") == "Pin Number" and a.get("parentId") in pins:
                numbers[a["parentId"]].append(_text(a.get("value")))
        if any(len(numbers[i]) != 1 or not numbers[i][0] for i in pins):
            self.issues.append(f"{self.path} {ref} missing or ambiguous symbol pin numbers")
            return
        actual = {numbers[i][0] for i in pins}
        if len(actual) != len(pins) or actual != expected:
            self.issues.append(f"{self.path} {ref} check symbol pin mapping: "
                               f"symbol only {sorted(actual - expected)}, lands only {sorted(expected - actual)}")

        return {pid: numbers[pid][0] for pid in pins}

    def add(self, board, records, pcb=False):
        entries = {key: dict(v.get("attrs") or {}) for (t, key), v in records.items() if t == "COMPONENT"}
        seen = set()
        for (typ, _), v in records.items():
            if typ == "ATTR" and v.get("parentId") in entries:
                pid, key = v["parentId"], v["key"]
                if (pid, key) in seen:
                    self.issues.append(f"{self.path} {pid} ambiguous attribute {key}")
                seen.add((pid, key))
                inline = entries[pid].get(key)
                if (key in {"Device", "Symbol", "Footprint", "Designator", "Unique ID", "Supplier",
                            "Supplier Footprint", "Supplier Part", "Manufacturer", "Manufacturer Part"}
                        and inline is not None and inline != v.get("value")):
                    self.issues.append(f"{self.path} {pid} conflicting inline and ATTR {key}")
                entries[pid][key] = v.get("value")
        instances, uids, expected = {}, set(), set()
        nets = {}
        for pid, a in entries.items():
            ref, dev = _text(a.get("Designator")), _text(a.get("Device"))
            # Some v4 placements store only a serialized DeviceName UUID.
            # Never infer a part from its label or C-number-looking description.
            attached = attached_device(a)
            if attached and dev and attached != dev:
                self.issues.append(f"{self.path} {ref} conflicting Device and DeviceName UUID")
            if a.get("Device") is None and attached in self.device:
                dev = attached
            defaults = self.device.get(dev, {})
            if not ref and not pcb and not _text(defaults.get("Supplier Part")):
                continue  # border, port, marker
            uid = _text(a.get("Unique ID"))
            code = _resolve(a, defaults, "Supplier Part").upper()
            mpn = _resolve(a, defaults, "Manufacturer Part")
            fp = _resolve(a, defaults, "Footprint")
            if not (ref and dev and defaults and uid and mpn and fp and valid_code(code)):
                self.issues.append(f"{self.path} {ref or pid} needs reference, DEVICE, UID, LCSC code, MPN and footprint")
            supplier = _resolve(a, defaults, "Supplier")
            if supplier and supplier.upper() not in ("LCSC", "立创商城", "SZLCSC"):
                self.issues.append(f"{self.path} {ref} review supplier {supplier}")
            if ref in instances or uid in uids:
                self.issues.append(f"{self.path} {ref} ambiguous reference or UID, review duplicate or multipart device")
            uids.add(uid)
            # Explicit substitutions must be reconciled separately. Never silently
            # report the catalogue identity of an overridden device.
            for k in ("Supplier", "Supplier Part", "Manufacturer Part", "Manufacturer", "Supplier Footprint", "Footprint", "Symbol"):
                if a.get(k) is not None and _text(defaults.get(k)) and _text(a[k]) != _text(defaults[k]):
                    self.issues.append(f"{self.path} {ref} review {k} override")
            title, digest = self._package(ref, fp)
            symbol = _resolve(a, defaults, "Symbol")
            numbers = {_text(v.get("num")) for v in self.lands.get(fp, {}).values()}
            part = dict(designator=ref, uid=uid, device=dev, lcsc=code, mpn=mpn,
                        manufacturer=_resolve(a, defaults, "Manufacturer"), footprint=fp,
                        supplier_footprint=_resolve(a, defaults, "Supplier Footprint"), symbol=symbol,
                        device_source=self.sources.get(("DEVICE", dev), ""),
                        footprint_source=self.sources.get(("FOOTPRINT", fp), ""),
                        footprint_name=title, land_sha256=digest)
            instances[ref] = part
            if not pcb:
                unit = records["COMPONENT", pid].get("partId")
                self.units[board, ref] = unit, self._symbol(ref, symbol, unit, numbers)
                self.pages[board, ref] = self.path
                continue
            # Compare pin identifiers as well as the set of numbers. A pair
            # exchanged within one sheet still has exactly the same number set.
            unit, symbol_pins = self.units.get((board, ref), (None, None))
            if symbol_pins and symbol in self.symbols:
                if self._symbol(ref, symbol, unit, numbers) != symbol_pins:
                    self.issues.append(f"{self.path} {ref} SYMBOL pin IDs map to different numbers")
                else:
                    self.compared_symbols += 1
            if records["COMPONENT", pid].get("pinSwap"):
                self.issues.append(f"{self.path} {ref} explicit pin swap needs manual net review")
            pads = self.lands.get(fp, {})
            part.update(footprint_inherited=a.get("Footprint") is None, pads=len(pads),
                        pins=len(numbers), pin_numbers=sorted(numbers),
                        pad_numbers=sorted(_text(v.get("num")) for v in pads.values()))
            for pad_id, v in pads.items():
                if not _text(v.get("num")):
                    continue  # the missing number was reported by _package
                key = pid, v["num"], pad_id
                expected.add(key)
                net = self.pins.get(key, {}).get("padNet")
                if not isinstance(net, str):
                    self.issues.append(f"{self.path} {ref}.{v['num']} pad {pad_id} missing PAD_NET or NC record")
                elif nets.setdefault(key[:2], net) != net:
                    self.issues.append(f"{self.path} {ref}.{v['num']} repeated pin has conflicting nets")
            part["pin_nets"] = {n: nets.get((pid, n)) for n in sorted(numbers)}
        if pcb:
            for extra in sorted(self.pins.keys() - expected):
                self.issues.append(f"{self.path} orphan PAD_NET {extra}")
            self.pcbs.append((board, self.path, instances))
        else:
            for ref, part in instances.items():
                if (board, ref) in self.sheets or (board, part["uid"]) in self._sheet_uids:
                    self.issues.append(f"{self.path} {ref} duplicated across sheets, review multipart identity")
                self.sheets[board, ref] = part
            self._sheet_uids.update((board, uid) for uid in uids)

    def finish(self, netlist, records, issues, warnings, strict):
        seen, rows, identities = set(), [], {}
        if not self.pcbs:
            self.issues.append("No PCB to compare")
        for board, file, placed in self.pcbs:
            if not placed:
                self.issues.append(f"{file} no placements to compare")
            if not board:
                self.issues.append(f"{file} missing board assignment")
            if board in seen:
                self.issues.append(f"{file} more than one layout for this board, resolve the target variant")
            seen.add(board)
            schematic = {r: part for (b, r), part in self.sheets.items() if b == board}
            for ref in sorted(schematic.keys() - placed.keys()):
                self.issues.append(f"{file} {ref} missing placement, review PCB exclusion")
            for ref, part in sorted(placed.items()):
                if ref not in schematic:
                    self.issues.append(f"{file} {ref} no matching schematic placement on this board")
                else:
                    for k, v in schematic[ref].items():
                        if part[k] != v:
                            self.issues.append(f"{file} {ref} differs from schematic in {k}")
                for field in ("mpn", "manufacturer", "supplier_footprint"):
                    code, value = part["lcsc"], part[field]
                    if code and value and value != "-":
                        prior, old = identities.setdefault((code, field), (ref, value))
                        if value != old:
                            self.issues.append(f"{file} {code} conflicting {field} at {prior} and {ref}")
                rows.append(dict(board=board, pcb=file, page=self.pages.get((board, ref)), **part))
        for orphan in sorted({b for b, _ in self.sheets} - seen):
            self.issues.append(f"{orphan} schematic has no associated layout")
        net_sha, compared = None, False
        if netlist is not None:
            if len(self.pcbs) != 1:
                self.issues.append("A single external netlist requires a single layout")
            else:
                from layout_compare import read_pin_map
                from netlist_audit import parse_protel2_text
                raw = netlist.read_bytes()
                expected = {pin: name for name, pins in read_pin_map(raw).items() for pin in pins}
                components = parse_protel2_text(raw.decode("utf-8-sig"), unique_refs=True)["components"]
                actual = {}
                for row in rows:
                    # A pin-only extract has no component evidence. For a full
                    # export, check the fields in the very same bytes we hash.
                    ref = row["designator"]
                    if components and ref not in components:
                        self.issues.append(f"{ref} missing component in external netlist")
                    meta = components.get(ref, {})
                    for key, field in (("lcsc", "lcsc"), ("footprint", "footprint_name")):
                        if meta.get(key) and meta[key] != row[field]:
                            self.issues.append(f"{ref} external netlist {key} {meta[key]!r} differs from PCB {row[field]!r}")
                    for pin, name in row["pin_nets"].items():
                        if not name:
                            continue
                        key = row["designator"] + "-" + pin
                        if key in actual:
                            self.issues.append(f"Ambiguous endpoint {key}")
                        actual[key] = name
                for key in sorted(actual.keys() | expected.keys()):
                    if actual.get(key) != expected.get(key):
                        self.issues.append(f"{key} PCB net {actual.get(key)!r}, external net {expected.get(key)!r}")
                net_sha = hashlib.sha256(raw).hexdigest()
                compared = actual == expected
        counts = compare_catalogue(rows, records, self.issues, warnings, strict)
        matched = counts.get("matched", 0) + counts.get("reviewed-local", 0)
        return dict(scope="v4 placements vs offline LCSC records, embedded lands, pin numbers and PAD_NET membership",
                    netlist_sha256=net_sha, pin_nets_match=compared if net_sha else None,
                    compared_symbol_maps=self.compared_symbols,
                    missing_footprint_sources=[r["designator"] for r in rows if not r["footprint_source"]],
                    catalogue_verified=bool(rows) and not issues and not self.issues and matched == len(rows),
                    catalogue_counts=counts, catalogue_matched=matched,
                    components=len(rows), lcsc=len({r["lcsc"] for r in rows if r["lcsc"]}),
                    footprint_ids=len({r["footprint"] for r in rows}),
                    physical_pads=sum(r["pads"] for r in rows), logical_pins=sum(r["pins"] for r in rows),
                    inherited_footprints=sum(r["footprint_inherited"] for r in rows), rows=rows)
