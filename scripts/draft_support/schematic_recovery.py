"""Find missing schematic endpoints against recorded bytes. Never infer wiring from a signal name."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import draft_inventory as inventory
from netlist_audit import parse_protel2
from sch_netlist_gen import compile_sheets, render_protel2
from sch_subcircuit_gen import rendered_sheets
from schematic_trial import physical_pin, symbols_by_part


def _sheets(files):
    return {name for name in files if inventory.is_sheet(name)}


def _originals(root, reference, need, prior):
    """Only accept a byte-for-byte replay. Never open a path taken from a manifest."""
    found = {}
    if not need:
        return found
    if reference is not None:
        folder = reference / "sch_plans"
        if not (inventory.regular(reference, directory=True) and inventory.regular(folder, directory=True)):
            raise ValueError("--reference 应指向包含 sch_plans 的同版备份目录")
        for path in folder.iterdir():
            name = "sch_plans/" + path.name
            if name in need and inventory.regular(path):
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() == prior[name]:
                    found[name] = data
        return found
    spec = inventory.read_record(root / "design_spec.json")
    geometry = inventory.read_record(root / "parts_geom.json") if "parts_geom.json" in prior else None
    for sheet, text in rendered_sheets(spec, geometry):
        name = f"sch_plans/{sheet['pageName']}_plan.json"
        if name in need:
            data = inventory.recorded_bytes(text.encode(), prior[name])
            if data is not None:
                found[name] = data
    return found


def _without_pins(page, missing):
    """Prove the edit was only deletion of the selected contacts, including the original wire geometry."""
    page = copy.deepcopy(page)
    for field in ("sideStubs", "staircases"):
        for group in page.get(field) or []:
            ref = group.get("comp") or group.get("ref")
            group["pins"] = [p for p in group["pins"] if f"{ref}-{p['pin']}" not in missing]
    for bus in page.get("buses") or []:
        bus["taps"] = [tap for tap in bus["taps"] if tap.replace(".", "-", 1) not in missing]
    if page.get("connections"):
        # An edge can only be restored if BOTH ends were absent. Do not silently reroute a surviving pin.
        page["connections"] = [edge for edge in page["connections"] if not all(
            edge[key].replace(".", "-", 1) in missing for key in ("from", "to"))]
    return page


def _canonical(obj):
    # JSON equality distinguishes true from 1. Preserve list order, coordinates, notes and every other field.
    return json.dumps(obj, allow_nan=False, sort_keys=True, ensure_ascii=False)


def _only_losses(before, now, pins):
    if not pins:
        return False
    reduced = _without_pins(before, pins)
    if _canonical(reduced) == _canonical(now):
        return True
    # Some editors remove an entire stub or bus when its last pin disappears.
    for field, key in (("sideStubs", "pins"), ("staircases", "pins"), ("buses", "taps")):
        if field in reduced:
            reduced[field] = [entry for original, entry in zip(before[field], reduced[field])
                              if entry[key] or not original[key]]
    return _canonical(reduced) == _canonical(now)


def _pin_map(nets):
    pins = {}
    seen = set()
    if len({name.casefold() for name in nets}) != len(nets):
        raise ValueError("存在仅大小写不同的网络，请先确认网络名称")
    for name, members in nets.items():
        for endpoint in members:
            if endpoint.casefold() in seen:
                raise ValueError(f"重复或多重分配的端点 · {endpoint}")
            seen.add(endpoint.casefold())
            pins[endpoint] = name
    return pins


def _compare(report, sheets, original, current, lock):
    owners = {}
    nc = set()
    locked = {item["designator"].casefold() for item in lock.get("locked_components", [])}
    nets = {name.casefold() for name in lock.get("locked_nets", [])}
    for name, page in sheets.items():
        nc.update(token.replace(".", "-", 1).casefold() for token in page.get("noConnects", []))
        for comp in page["components"]:
            ref = comp["designator"]
            if ref.casefold() in owners:
                raise ValueError("位号不唯一 · " + ref)
            owners[ref.casefold()] = (Path(name).name, comp)
            if comp.get("lock") or comp.get("primitiveLock"):
                locked.add(ref.casefold())

    prior = _pin_map(original)
    actual = _pin_map(current)
    for pin in sorted(prior.keys() | actual.keys()):
        previous = prior.get(pin)
        now = actual.get(pin)
        if previous == now:
            continue
        ref, sep, number = pin.partition("-")
        sheet, comp = owners.get(ref.casefold(), (None, {}))
        page_lost = sheet in report["restorePages"]
        kind = "added" if not previous else "reassigned" if now else "page" if page_lost else "missing"
        row = {"endpoint": pin, "sheet": sheet, "lcsc": comp.get("lcsc"), "kind": kind,
               "net": previous, "actual": now}
        report["pins"].append(row)
        if not sep or not number or ref != comp.get("designator") or not comp.get("lcsc"):
            report["blockers"].append(f"{pin} · 位号、料号或引脚依据不足")
        if now:
            report["blockers"].append(f"{pin} · 已接 {now}，不自动拆线或改接")
        elif kind == "missing":
            report["restorePins"].append(pin)
        if pin.casefold() in nc:
            report["blockers"].append(f"{pin} · 已标记 NoConnect")
        if ref.casefold() in locked or (previous or "").casefold() in nets:
            report["blockers"].append(f"{pin} · {previous or now} 涉及设计锁")


def _analyze(root, prior, current, reference, report):
    if not prior:
        raise ValueError("没有原始清单或复核指纹，不能自动还原图页和引脚")
    for key in ("design_spec.json", *sorted(inventory.CONSTRAINTS)):
        if key in prior and prior[key] != current.get(key):
            raise ValueError(f"{key} 缺失或与原记录不同，请先核实并恢复同版文件")
    expected, present = _sheets(prior), _sheets(current)
    if extra := sorted(present - expected):
        raise ValueError("出现未记录的图页，请先确认修订 · " + ", ".join(extra))
    lost = expected - present
    changed = {name for name in present if current[name] != prior[name]}
    report["restorePages"] = sorted(Path(name).name for name in lost)
    report["netlistSha256"] = prior["pre_eda.net"]
    pages = {key: inventory.read_record(root / key) for key in sorted(present)}
    current_model = compile_sheets(pages.values())
    need = lost | changed
    recovered = _originals(root, reference, need, prior)
    missing = sorted(need - recovered.keys())
    if missing and reference is not None:
        raise ValueError("备份缺页或 SHA-256 与原记录不同 · " + ", ".join(missing))
    if lost - recovered.keys():
        raise ValueError("不能精确重现缺失页，请用 --reference 指定同版备份 · " + ", ".join(sorted(lost)))
    historical = dict(pages)
    for key, data in sorted(recovered.items()):
        historical[key] = json.loads(data.decode("utf-8-sig"), object_pairs_hook=inventory.unique)
        report["pages"].append({"sheet": Path(key).name, "sha256": prior[key],
                                "source": "reference" if reference else "spec", "missing": key in lost})
    if not missing:
        model = compile_sheets(historical[key] for key in sorted(historical))
        report["basis"] = "recordedSheets"
    elif current.get("pre_eda.net") == prior["pre_eda.net"] and not lost:
        # With custom pages, recover only endpoint membership, never component values or footprints.
        model = {"components": current_model["components"], "nets": parse_protel2(root / "pre_eda.net")["nets"]}
        report["basis"] = "recordedNetlist"
        report["notes"].append("部分图页无法按规格精确重现。可提供同版 --reference 或核对当前页和符号资料。")
    else:
        raise ValueError("无法确认原版图页及网表，请用 --reference 提供同版备份 · " + ", ".join(missing))
    if inventory.recorded_bytes(render_protel2(model).encode(), prior["pre_eda.net"]) is None:
        raise ValueError("原网表摘要不符。请检查料号、封装、图页与网表版本")
    if not need:
        report.update(status="intact", method="none")
        return {}
    lock = inventory.read_record(root / "design_lock.json") if "design_lock.json" in current else {}
    # Existing user edits, locks and NoConnect markers take priority over historical metadata.
    _compare(report, {**historical, **pages}, model["nets"], current_model["nets"], lock)
    if "parts_geom.json" in current:
        symbols = symbols_by_part(inventory.read_record(root / "parts_geom.json"))
        for row in report["pins"]:
            code = (row["lcsc"] or "").upper()
            if code in symbols and row["net"] and not row["actual"]:
                pin = physical_pin(row["endpoint"], row["net"], code, symbols[code])
                row["symbolPin"] = str(pin.get("pinName") or pin.get("pinNumber"))
    exact = not missing
    for name in sorted(changed):
        pins = {r["endpoint"] for r in report["pins"] if r["kind"] == "missing" and r["sheet"] == Path(name).name}
        if name not in recovered or not _only_losses(historical[name], pages[name], pins):
            exact = False
            report["notes"].append(f"{name} · 无法证明只有断线，不能整页替换")
    if not report["restorePins"] and not lost:
        report["blockers"].append("未发现可还原的缺失端点，请核对图页的其他编辑")
    if not exact:
        if lost:
            report["blockers"].append("缺页与其他改版同时存在，请先核对修订")
        if model["components"] != current_model["components"]:
            report["blockers"].append("器件、料号或封装已变化")
        for item in report["pins"]:
            if item["kind"] == "missing" and item["net"] not in current_model["nets"]:
                report["blockers"].append(f"{item['net']} · 目标网络已消失，不能直接补线")
    if report["blockers"]:
        return {}
    report.update(method="exact" if exact else "geometry", status="ready" if exact else "review")
    if not exact:
        report["notes"].append("仅在核实当前图页及实际符号引脚后使用 --use-sheets 和 --parts-geom。")
    return recovered if exact else {}


def plan(root, prior, current, reference=None):
    report = {"status": "blocked", "method": "none", "restorePages": [], "restorePins": [],
              "pins": [], "pages": [], "blockers": [], "notes": []}
    try:
        data = _analyze(root, prior, current, reference, report)
    except (OSError, ValueError, KeyError, AttributeError, TypeError, IndexError, RecursionError, OverflowError) as exc:
        report["blockers"].append(str(exc) or type(exc).__name__)
        data = {}
    return report, data


def verify_reference(reference, report):
    prior = {"sch_plans/" + page["sheet"]: page["sha256"] for page in report["pages"]}
    if not prior or _originals(None, reference, prior.keys(), prior).keys() != prior.keys():
        raise ValueError("复验期间备份图页发生变化，未发布候选")


def apply(root, report, data, requested_pins, requested_pages, use_sheets):
    """Apply only to the private snapshot. Return any additions that still need geometry and trial replay."""
    if report["status"] == "blocked":
        raise ValueError(" / ".join(report["blockers"]))
    if report["status"] == "intact":
        raise ValueError("原图页与记录一致，没有需要恢复的图页或端点")
    for option, requested, planned in (("--restore-pins", requested_pins, report["restorePins"]),
                                       ("--restore-pages", requested_pages, report["restorePages"])):
        if sorted(requested) != sorted(planned):
            raise ValueError(f"{option} 与缺失项不一致，请核对范围 · " + (", ".join(planned) or "无"))
    if report["method"] == "geometry":
        if not use_sheets:
            raise ValueError("无法精确还原整页。核实当前图页后加 --use-sheets，并提供已核实的符号几何")
        result = {}
        for entry in report["pins"]:
            result.setdefault(entry["net"], []).append(entry["endpoint"])
        return result
    expected = {"sch_plans/" + page["sheet"]: page["sha256"] for page in report["pages"]}
    for name, content in data.items():
        if hashlib.sha256(content).hexdigest() != expected.get(name):
            raise ValueError("图页恢复数据已改变 · " + name)
        path = root / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content)
    return {}
