"""One offline LCSC identity per order code. Project IDs are never library UUIDs."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


DEFAULT = Path(__file__).resolve().parents[2] / "resources/lcsc_catalogue.json"
FIELDS = ("mpn", "manufacturer", "supplierFootprint", "footprint", "lcscUrl",
          "deviceUuid", "footprintUuid", "footprintSource")
BOM_FIELDS = {"Manufacturer Part": "mpn", "Manufacturer": "manufacturer",
              "Supplier Footprint": "supplierFootprint", "LCSC URL": "lcscUrl"}


def valid_code(code):
    return bool(re.fullmatch(r"C(?!99)[1-9][0-9]*", code))


def _unique(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(f"Duplicate catalogue key {key}")
        fields[key] = value
    return fields


def load_catalogue(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    if (not isinstance(data, dict) or data.get("version") != 1
            or not isinstance(data.get("parts"), dict) or not data["parts"]):
        raise ValueError("Expected LCSC catalogue version 1 with a non-empty parts object")
    for code, row in data["parts"].items():
        required = ("mpn", "manufacturer", "package", "footprint", "retrieved", "url")
        if not valid_code(code) or not isinstance(row, dict) or any(
                not isinstance(row.get(k), str) or not row[k].strip() or not row[k].isprintable() for k in required):
            raise ValueError(f"{code}: incomplete LCSC record")
        url = urlsplit(row["url"])
        if (url.scheme != "https" or url.netloc not in ("item.szlcsc.com", "www.lcsc.com")
                or not url.path.endswith(".html") or (url.netloc == "www.lcsc.com"
                and not re.search(rf"[/_]{code}\.html$", url.path))):
            raise ValueError(f"{code}: invalid product URL")
        if row["footprint"].upper() in ("-", "SMD", "TH", "THT", "UNKNOWN") or (
                row["package"] == "-" and not row.get("drawing")):
            raise ValueError(f"{code}: missing footprint or drawing")
        if "footprintUuid" in row or "deviceUuid" in row:
            for k in ("deviceUuid", "footprintUuid"):
                if not re.fullmatch("[0-9a-f]{32}", row.get(k, "")):
                    raise ValueError(f"{code}: invalid {k}")
        elif not row.get("footprintUrl", "").startswith("https://image.easyeda.com/component_svgs/"):
            raise ValueError(f"{code}: provide Pro UUIDs or an LCSC footprint drawing")
        local = row.get("localLand")
        if local is not None and (not isinstance(local, dict)
                                  or not all(local.get(k) for k in ("name", "drawing", "reason", "sha256"))
                                  or not row.get("footprintUuid")):
            raise ValueError(f"{code}: incomplete local footprint review")
        for part, field in [(row, "landSha256")] + ([(local, "sha256")] if local else []):
            pads = part.get("padNumbers")
            if not isinstance(pads, list) or not pads or not all(isinstance(n, str) and n.strip() for n in pads):
                raise ValueError(f"{code}: missing physical pad numbers")
            if field in part and not re.fullmatch("[0-9a-f]{64}", part[field]):
                raise ValueError(f"{code}: invalid land digest")
        aliases = row.get("packageAliases", [])
        if not isinstance(aliases, list) or not all(isinstance(v, str) and v.strip() for v in aliases):
            raise ValueError(f"{code}: invalid package aliases")
    return data["parts"]


@lru_cache(maxsize=1)
def catalogue():
    return load_catalogue(DEFAULT)


def resolve(part, inspected=None):
    """Bind a draft to the product and original footprint, never to a project's edited lands."""
    code = str(part.get("lcsc") or "").strip().upper()
    ref = part.get("designator", "?")
    record = catalogue().get(code)
    result = {"lcsc": code}
    if record:
        result.update(mpn=record["mpn"], manufacturer=record["manufacturer"],
                      supplierFootprint=record["package"], lcscUrl=record["url"],
                      footprint=record["footprint"],
                      footprintSource="jlceda" if "footprintUuid" in record else "lcsc-drawing")
        for key in ("deviceUuid", "footprintUuid"):
            if key in record:
                result[key] = record[key]
    else:
        if part.get("footprintSource") in ("jlceda", "lcsc-drawing") or part.get("lcscUrl"):
            raise ValueError(f"{ref} {code}: unknown LCSC number with a stale product binding")
        result.update({k: part[k] for k in FIELDS if part.get(k)})
        result["footprintSource"] = "unverified"
    # A partial pin-only file is useful for wiring but supplies no library binding.
    if inspected:
        if str(inspected.get("lcsc", code)).strip().upper() != code:
            raise ValueError(f"{ref} {code}: inspected LCSC number differs")
        for key, source in (("mpn", "mpn"), ("footprint", "footprintName"),
                            ("deviceUuid", "deviceUuid"), ("footprintUuid", "footprintUuid")):
            actual = inspected.get(source)
            if actual and result.get(key) and result[key] != actual:
                raise ValueError(f"{ref} {code}: inspected {source} {actual!r} differs from {result[key]!r}")
        if all(inspected.get(key) for key in ("mpn", "footprintName", "footprintUuid", "deviceUuid")):
            result.update(mpn=inspected["mpn"], footprint=inspected["footprintName"],
                          footprintUuid=inspected["footprintUuid"], deviceUuid=inspected["deviceUuid"])
            if record and result["footprintSource"] != "jlceda":
                result["footprintSource"] = "inspected"
    if record:
        if not record.get("footprintUuid") and part.get("footprintSource") == "inspected":
            for key in ("deviceUuid", "footprintUuid"):
                if not part.get(key) or (result.get(key) and result[key] != part[key]):
                    raise ValueError(f"{ref} {code}: inconsistent inspected {key}")
                result[key] = part[key]
            result["footprintSource"] = "inspected"
        for field in FIELDS:
            if (field == "footprintSource" and part.get(field) == "lcsc-drawing"
                    and result[field] == "inspected"):
                continue
            if field in part and field in result and part[field] != result[field]:
                raise ValueError(f"{ref} {code}: {field} {part[field]!r} differs from {result[field]!r}")
        if result["footprintSource"] == "lcsc-drawing" and any(k in part for k in ("deviceUuid", "footprintUuid")):
            raise ValueError(f"{ref} {code}: no reviewed Pro device and footprint binding")
        if result["footprintSource"] == "inspected":
            for key in ("deviceUuid", "footprintUuid"):
                if not re.fullmatch("[0-9a-f]{32}", str(result[key])):
                    raise ValueError(f"{ref} {code}: invalid inspected {key}")
    return result


def bind_parts(parts, geometry=None):
    by_code = {}
    for row in (geometry or {}).get("parts", []):
        code = str(row.get("lcsc") or "").strip().upper()
        if code in by_code:
            raise ValueError(f"Ambiguous inspected device for {code}")
        by_code[code] = row
    for part in parts:
        part.update(resolve(part, by_code.get(part["lcsc"].strip().upper())))
    return parts
