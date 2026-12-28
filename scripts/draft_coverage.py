"""Reconcile requested functions with actual schematic pins, netlist, BOM and placement."""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from pathlib import Path

import bringup_fw_gen
import bringup_testplan
import bus_addr_audit
import emc_esd_audit
import fw_scaffold_gen
import gen_board_header
import harness_gen
from bom_cross_audit import _parse_bom, run_cross_audit
from draft_inventory import completed, inspect_draft, preview_name, regular
from draft_support import dxf_check
from draft_support.catalogue import FIELDS, catalogue
from draft_support.mechanics import port_spans, span_label
from erc_topology_audit import run_erc
from netlist_audit import parse_protel2
from netlist_trial import unique_connections
from pcb_dxf_export import build_dxf
from pcb_place_planner import mechanical_issues, render_pcb_plan_svg
from placement_trial import conflicts, geometry, mechanical_lock_check
from project_audit import HANDOFF_FILES, draft_files
from sch_netlist_gen import compile_plans_to_netlist, render_protel2, render_spice
from sch_plan_lint import render_preview_svg
from sch_subcircuit_gen import F103_PINS, PPTC_PARTS, XTAL_PARTS


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_connections)


def pages(root):
    paths = sorted((root / "sch_plans").glob("*_plan.json"))
    if not paths or len({p.name.casefold() for p in paths}) != len(paths):
        raise ValueError("Expected distinct sch_plans/*_plan.json files")
    return paths


def check_requirements(spec, model):
    blocks = spec.get("functional_blocks") or []
    parts = {d: c["lcsc"] for d, c in model["components"].items()}
    pins = defaultdict(dict)
    members = defaultdict(set)
    issues = []
    pin_issues = []
    for name, tokens in model["nets"].items():
        for token in tokens:
            ref, pin = token.split("-", 1)
            if pin in pins[ref] or ref not in parts:
                issues.append(f"{token} 存在多重分配或未知位号")
            pins[ref][pin] = name
            members[name].add(ref)

    checks = []
    def record(name, state, refs, detail):
        checks.append({"name": name, "status": state, "designators": sorted(refs), "detail": detail})

    gaps = spec.get("project", {}).get("unresolved_requirements", [])
    if not isinstance(gaps, list) or not all(isinstance(g, str) and g.strip() for g in gaps):
        raise ValueError("project.unresolved_requirements 必须为非空文本条目组成的列表")
    for gap in gaps:
        label, _, detail = gap.partition(" · ")
        record(label, "review", [], detail or gap)
    switches = {r for r, v in parts.items() if v == "C692461" or re.fullmatch(r"SW\d+", r, re.I)}
    for key in spec.get("project", {}).get("excluded_features", []):
        excluded = {
            "buttons": ("按键", switches),
            "user_buttons": ("用户按键", switches - members["NRST"] - members["BOOT0"]),
            "oled": ("OLED 接口", {r for r, v in parts.items() if v == "C124378"}),
            "buzzer": ("蜂鸣器", {r for r in parts if r.startswith("BZ")} | members.get("BUZZER_PWM", set())),
            "charger": ("充电电路", {r for r, v in parts.items() if v == "C16581"}),
        }
        if key not in excluded:
            record(str(key), "review", [], "需核实排除范围。")
            continue
        label, refs = excluded[key]
        record("排除" + label, "missing" if refs else "checked", refs,
               "检测到被排除的器件或网络" if refs else "未在编译结果中发现对应模板器件")

    def match(name, code, expected, extra=None):
        refs = [r for r, part in parts.items() if part == code]
        detail = " · ".join(f"{n}→{net}" for n, net in expected.items())
        if len(refs) == 1:
            ref = refs[0]
            for n, net in expected.items():
                actual = pins[ref].get(n)
                if actual != net:
                    pin_issues.append({"function": name, "lcsc": code, "endpoint": f"{ref}-{n}",
                                       "expected": net, "actual": actual, "kind": "wrongNet" if actual else "missing"})
                    issues.append(f"{name} · {ref}-{n} 应接 {net}，" + (f"实际接 {actual}" if actual else "当前未接"))
        good = [r for r in refs if all(pins[r].get(n) == net for n, net in expected.items())
                and (extra is None or extra(r))]
        if not good:
            record(name, "missing", refs, f"未找到符合接线要求的 {code} · {detail}")
        else:
            record(name, "checked", good, f"{code} · {detail}")
        return good

    pa = spec.get("pin_allocation") or {}
    ctrl = [b for b in blocks if "MCU" in b.get("name", "").upper() or "CONTROL" in b.get("name", "").upper()]
    mcu_refs = []
    if len(ctrl) == 1:
        b = ctrl[0]
        code = b.get("lcsc_id")
        required = {}
        if code == "C8734" and pa.get("mcu") == "STM32F103C8T6":
            if b.get("part_model") and b["part_model"].upper() != pa["mcu"]:
                issues.append(f"主控型号不一致 · {b['part_model']} 与 {pa['mcu']}")
            required.update({n: "GND" for n in ("8", "23", "35", "47")})
            required.update({n: pa.get("supply_net", "3V3") for n in ("9", "24", "36", "48")})
            required.update({"1": pa.get("vbat_net", "3V3"), "44": pa.get("boot0_net", "BOOT0")})
            for signal in pa.get("pins", []):
                number = F103_PINS.get(str(signal["mcu_pin"]).upper())
                if not number or number in required:
                    issues.append(f"主控引脚冲突或未知 · {signal['mcu_pin']}")
                else:
                    required[number] = signal["net"]
        if required and pa.get("pins"):
            mcu_refs = match(b["name"], code, required)
        else:
            mcu_refs = [r for r, v in parts.items() if code and v == code]
            signals = {p["net"] for p in pa.get("pins", [])}
            complete = any(signals and signals <= set(pins[r].values()) for r in mcu_refs)
            record(b["name"], "review" if complete else "missing", mcu_refs,
                   "请核对该型号的物理引脚和电源" if complete else "主控或分配的信号缺失")
    elif ctrl or pa.get("pins"):
        record("主控", "review", [], "需明确主控的型号与料号。")

    def on_bus(ref):
        return any(all(host in members[n] for n in ("I2C1_SCL", "I2C1_SDA")) for host in mcu_refs if host != ref)

    for b in blocks:
        if b in ctrl:
            continue
        name, code = b["name"], b.get("lcsc_id")
        if code == "C2909890":
            if b.get("part_model") and b["part_model"].upper() not in {"SHT40", "SHT40-AD1B-R2"}:
                issues.append(f"{name} · {b['part_model']} 与 C2909890 的模板不匹配")
            match(name, code, {"1": "I2C1_SDA", "2": "I2C1_SCL", "3": "3V3", "4": "GND"}, on_bus)
        elif code == "C124378" and "OLED" in name.upper():
            match(name, code, {"1": "GND", "2": "3V3", "3": "I2C1_SCL", "4": "I2C1_SDA"}, on_bus)
        elif code and isinstance(b.get("expected_pins"), dict) and b["expected_pins"]:
            match(name, code, b["expected_pins"])
        else:
            refs = [r for r, part in parts.items() if code and part == code]
            record(name, "review" if refs else "missing", refs,
                   f"{b.get('part_model') or name} · " + ("仅匹配料号，需要引脚依据" if refs else "缺少匹配器件或专用模板"))
    mode = (spec.get("project") or {}).get("usb_mode")
    if mode:
        def verify_usb(ref):
            valid = True
            for cc in ("USB_CC1", "USB_CC2"):
                if not any(parts.get(r) == "C25905" and set(pins[r].values()) == {cc, "GND"}
                           for r in members[cc]):
                    issues.append(f"{cc} · 未核实独立的 5.1 kΩ 下拉，请核对电阻和接地端。")
                    valid = False
            if mode == "power_only":
                return valid and not any(members.get(n) for n in ("USB_DP", "USB_DM"))
            if mode != "data" or not any(host in members["USB_DP"] & members["USB_DM"] for host in mcu_refs):
                valid = False
            for digit, signal in (("6", "USB_DP"), ("7", "USB_DM")):
                a, b = "A" + digit, "B" + digit
                if a+b in pins[ref] and (a in pins[ref] or b in pins[ref]):
                    issues.append(f"{ref} · {signal} 同时使用了合并和分开的触点编号")
                    valid = False
                for contact in (a, b, a+b):
                    if contact in pins[ref] and pins[ref][contact] != signal:
                        issues.append(f"{ref}-{contact} 应接 {signal}，实际接 {pins[ref][contact]}")
                        valid = False
                if not (pins[ref].get(a) == pins[ref].get(b) == signal or pins[ref].get(a+b) == signal):
                    valid = False
            return valid

        ports = match("USB-C 仅供电" if mode == "power_only" else "USB-C 供电与数据", "C165948",
                      {"A4B9": "VBUS", "A1B12": "GND", "A5": "USB_CC1", "B5": "USB_CC2"}, verify_usb)
        if mode == "data":
            if ports:
                data_pins = [f"{p}→{n}" for p, n in sorted(pins[ports[0]].items()) if n in ("USB_DP", "USB_DM")]
                checks[-1]["detail"] += " · " + " · ".join(data_pins)
            else:
                checks[-1]["detail"] += " · 核对主控和接口两侧的 D+、D− 触点及实际符号资料"
            protected = [r for r in run_erc(model)["verifiedUsbProtection"] if parts.get(r) == "C2827654"]
            record("USB 数据线保护", "checked" if protected else "review", protected,
                   "两组 I/O 及供电接线已核对" if protected else "需核对实际保护器件、两个通道和供电引脚")
    budget = spec.get("power_budget") or {}
    hold = (budget.get("protection") or {}).get("hold_ma")
    if hold is not None:
        if hold in PPTC_PARTS:
            match(f"输入保护 {hold:g} mA", PPTC_PARTS[hold], {"1": "VBUS", "2": "5V"})
        else:
            record("输入保护", "review", [], f"需核对 {hold} mA 料号")
    for xtal in spec.get("crystals", []):
        freq = xtal.get("freq_mhz")
        if freq in XTAL_PARTS and xtal.get("rated_cl_pf") == 20:
            match(f"主晶振 {freq:g} MHz", XTAL_PARTS[freq], {"1": "OSC_IN", "3": "OSC_OUT", "2": "GND", "4": "GND"})
        else:
            record("晶振", "review", [], "核对频率、额定负载与实际料号")
    for rail in budget.get("rails", []):
        if rail.get("net") == "3V3":
            code = re.search(r"C\d{4,}", rail.get("regulator", ""))
            if code and code[0] == "C82942":
                match("3V3 稳压", code[0], {"1": "5V", "2": "GND", "3": "5V", "5": "3V3"})
            elif code and code[0] not in parts.values():
                record("3V3 稳压", "missing", [], f"未找到规格中的 {code[0]}")
            else:
                record("3V3 稳压", "review", [], "核实稳压器的输入、输出及电源路径")
    missing = [c["name"] for c in checks if c["status"] == "missing"]
    unverified = [c["name"] for c in checks if c["status"] == "review"]
    return {"ok": bool(checks) and not (missing or unverified or issues), "checks": checks, "pinIssues": pin_issues,
            "missingFunctions": missing, "unverifiedFunctions": unverified, "artifactIssues": issues,
            "assumptions": spec.get("project", {}).get("assumptions", [])}


def review_lock(root, spec, model, placement, issues, items):
    """Check constraints that the draft actually represents. Keep PCB-only evidence pending."""
    path = root / "design_lock.json"
    if not regular(path):
        return
    lock = read_json(path)
    if not isinstance(lock, dict):
        raise ValueError("Expected a design_lock object")
    guard = mechanical_lock_check(placement, geometry(placement)[0], lock)
    issues.extend(guard["violations"])
    names = lock.get("locked_nets", [])
    if not isinstance(names, list) or not all(isinstance(name, str) and name for name in names):
        raise ValueError("设计锁中的 locked_nets 必须是网络名列表")
    for name in names:
        if not model["nets"].get(name):
            issues.append(f"锁定网络缺失 · {name}")
    stack = lock.get("stackup") or {}
    mech = spec.get("mechanical_and_stackup") or {}
    layers = placement["board"].get("copper_layers", mech.get("copper_layers"))
    if "copper_layers" in stack and stack["copper_layers"] != layers:
        issues.append(f"设计锁要求 {stack['copper_layers']} 层，草案为 {layers} 层。")
    locked_layers = stack.get("copper_layers", layers)
    if stack.get("inner_planes") or (stack and stack.get("forbid_inner_signal_tracks", True) and (locked_layers or 0) > 2):
        items.append("设计锁 · 需从 PCB 快照核实内层平面网络与内层走线。")
    budgets = lock.get("budgets") or {}
    if budgets:
        rails = (spec.get("power_budget") or {}).get("rails", [])
        peaks = {rail.get("net"): rail.get("peak_ma") for rail in rails}
        costs = spec.get("cost_and_sourcing") or {}
        evidence = {"max_5v_ma": peaks.get("5V"), "max_3v3_ma": peaks.get("3V3"),
                    "max_bom_cost_usd": costs.get("actual_single_board_bom_usd")}
        for key, limit in budgets.items():
            if limit is None:
                continue
            value = evidence.get(key)
            if type(limit) not in (int, float) or not math.isfinite(limit) or limit < 0:
                issues.append(f"设计锁预算无效 · {key}")
            elif value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
                issues.append(f"设计规格预算值无效 · {key}")
            elif value is not None and value > limit:
                issues.append(f"设计锁预算超限 · {key} · 规格值 {value}，上限 {limit}")
            else:
                items.append(f"设计锁 · {key} 上限 {limit}，需按实测电流或实际采购成本复核。")


def review_handoff(root: Path, spec: dict, plans: list[Path], model: dict, placement: dict, snapshot: dict) -> dict:
    """Regenerate in memory. Never patch a firmware project or a populated bench log."""
    buses = bus_addr_audit.audit_buses(spec)
    pins = fw_scaffold_gen.audit_mcu_strapping(spec)
    emc = emc_esd_audit.audit_emc_esd(spec, plans, root / "pre_eda_bom.csv")
    issues = [error for check in (buses, pins, emc) for error in check["errors"]]
    items = [warn for check in (buses, pins, emc) for warn in check["warnings"]]
    review_lock(root, spec, model, placement, issues, items)
    mech = spec.get("mechanical_and_stackup") or {}
    for layer, label in (("Top", "顶面"), ("Bottom", "底面")):
        allocation = mech.get(layer.lower() + "_face_allocation") or []
        if allocation:
            count = sum(p.get("layer") == layer for p in placement["placements"])
            items.append(f"{label}分配 · 当前 {count} 个器件，请按规格逐项核实 {', '.join(map(str, allocation))}。")
    for path in plans:
        sheet = read_json(path)
        for block in sheet.get("blocks") or []:
            if block.get("id") != "BLK_XTAL":
                continue
            title = re.search(r"(\d+(?:\.\d+)?)\s*MHz", str(block.get("title")), re.I)
            for crystal in spec.get("crystals") or []:
                freq = crystal.get("freq_mhz")
                if (title and isinstance(freq, (float, int)) and float(title[1]) != freq
                        and crystal.get("name") in (block.get("designators") or [])):
                    items.append(f"{path.name} · {crystal['name']} 图块标题为 {title[1]} MHz，规格为 {freq:g} MHz，请核对标注。")
    if (spec.get("mechanical_and_stackup") or {}).get("copper_layers") and "copper_layers" not in placement["board"]:
        items.append("pcb_placement_plan.json · 旧布局没有铜层数记录，请对照叠层复核。")
    connectors = harness_gen._extract_connectors(spec, plans, model)
    for connector in connectors:
        if not connector["pins"]:
            items.append(f"{connector['designator']} · 未找到接线端点，请复核接口定义。")
    title = harness_gen.project_title(spec)
    sha = snapshot["design_spec.json"][:8]
    py = bringup_fw_gen.generate_micropython(spec)
    ino = bringup_fw_gen.generate_arduino(spec)
    expected = {
        "HARNESS_SPEC.md": harness_gen.render_markdown(title, connectors),
        "harness_pinout.svg": harness_gen.render_svg(title, connectors),
        "BUS_ADDRESS_MAP.md": bus_addr_audit.render_markdown(buses),
        "BRINGUP_TEST_PLAN.md": bringup_testplan.render_markdown(bringup_testplan.generate_testplan(spec)),
        "EMC_ESD_AUDIT.md": emc_esd_audit.render_markdown(emc),
        "firmware/board_pins.h": gen_board_header.generate_c_header(spec, sha),
        "firmware/board_pins.py": gen_board_header.generate_py_pins(spec, sha),
        "firmware/bringup_smoke.py": py,
        "firmware/bringup_smoke.ino": ino,
        "firmware/platformio.ini": fw_scaffold_gen.render_platformio_ini(spec),
        "firmware/pins_map.json": spec.get("pin_allocation") or {},
    }
    try:
        expected["board_mech.dxf"] = build_dxf(spec, placement)[0]
        expected["pcb_plan_preview.svg"] = render_pcb_plan_svg(placement)
    except (ValueError, TypeError, KeyError) as error:
        issues.append(f"机械文件无法复验 · {error}")
    if fw_scaffold_gen.platformio_target(spec):
        expected["firmware/src/main.cpp"] = fw_scaffold_gen.PLATFORMIO_ENTRY
    else:
        items.append("firmware/platformio.ini · 请为实际 MCU 选择开发板和框架。")
        if "firmware/src/main.cpp" in snapshot:
            issues.append("firmware/src/main.cpp · 未匹配到编译目标，请核对已有入口。")
    if py.startswith("# REVIEW"):
        items.append("firmware/bringup_smoke.py · " + py.splitlines()[-1])
    if ino.startswith("#error"):
        items.append("firmware/bringup_smoke.ino · " + ino.strip())

    matched = []
    dxf = None
    # Only generated drafts supply a full handoff. A bare editable source is still reviewable.
    full = bool(set(snapshot).intersection(HANDOFF_FILES)) or any(
        (root / name).is_file() for name in ("PIPELINE_SUMMARY.md", "connectivity_review.json"))
    if not full:
        items.append("只有设计源文件，尚未核对线束图、上电计划和固件。请在新目录重建并复查。")
    else:
        for name, value in expected.items():
            if name not in snapshot:
                issues.append(f"{name} · 缺少交付文件，请在新目录重建。")
                continue
            try:
                actual = (root / name).read_text(encoding="utf-8-sig")
                if name == "board_mech.dxf":
                    dxf = dxf_check.inspect(actual, spec, placement)
                if isinstance(value, dict):
                    actual = json.loads(actual, object_pairs_hook=unique_connections)
                if actual == value:
                    matched.append(name)
                else:
                    issues.append(f"{name} · 与当前规格或原理图的生成结果不一致，请在新目录重建后比较，保留手工修改。")
            except (OSError, ValueError, KeyError, TypeError) as exc:
                issues.append(f"{name} · 读取失败 · {exc}")
    mismatches = sorted((set(expected) | (set(snapshot) & set(HANDOFF_FILES))) - set(matched))
    return {"matchedDeliverables": matched, "mismatchedDeliverables": mismatches, "mechanicalDxf": dxf,
            "wiredConnectors": connectors, "i2cDevices": buses["i2cDevices"],
            "unverifiedDevices": buses["unverifiedDevices"],
            "reviewItems": items, "artifactIssues": issues}


def audit(root: Path, *, check_inventory: bool = True) -> dict:
    snapshot = draft_files(root)
    spec = read_json(root / "design_spec.json")
    plans = pages(root)
    net = root / "pre_eda.net"
    bom = root / "pre_eda_bom.csv"
    placement = read_json(root / "pcb_placement_plan.json")
    model = compile_plans_to_netlist(plans)
    exported = parse_protel2(net)
    bom_map, _ = _parse_bom(bom)
    sync = run_cross_audit(plans, bom, None, net)
    issues = list(sync["issues"])
    issues.extend(mechanical_issues(spec, placement))
    try:
        for kind, *refs in conflicts(*geometry(placement), gap=0):
            reason = {"outside": "超出板框", "mounting-hole": "侵入安装孔禁布区", "clearance": "同面器件重叠"}[kind]
            issues.append(f"{reason} · {', '.join(refs)}")
    except ValueError as error:
        issues.append(f"布局数据无效 · {error}")
    blocks = spec.get("functional_blocks") or []
    if not blocks:
        issues.append("规格中没有 functional_blocks，无法核对需求。")
    placed = {}
    binding_counts = defaultdict(int)
    for c in placement["placements"]:
        ref = c["designator"]
        if ref in placed:
            issues.append(f"布局中位号重复 · {ref}")
        placed[ref] = c["lcsc"]
        expected = model["components"].get(ref, {})
        if c["lcsc"] in catalogue():
            for key in FIELDS:
                if c.get(key) != expected.get(key):
                    issues.append(f"{ref} 布局 {key} 与原理图不一致 · {c.get(key)} / {expected.get(key)}")
        binding_counts[expected.get("footprintSource", "unverified")] += 1
    parts = {d: c["lcsc"] for d, c in model["components"].items()}
    if not parts or not model["nets"]:
        issues.append("原理图缺少器件或网络。")
    for ref in sorted(parts.keys() | placed.keys()):
        if not parts.get(ref) or placed.get(ref) != parts.get(ref) or bom_map.get(ref) != parts.get(ref):
            issues.append(f"{ref} 料号不一致 · 原理图 {parts.get(ref)} · BOM {bom_map.get(ref)} · 布局 {placed.get(ref)}")
    for name in sorted(model["nets"].keys() | exported["nets"].keys()):
        expected = set(model["nets"].get(name, []))
        actual = set(exported["nets"].get(name, []))
        if expected != actual:
            issues.append(f"{name} 网表端点差异 · 缺少 {sorted(expected-actual)} · 多出 {sorted(actual-expected)}")
    if render_protel2(model) != net.read_text(encoding="utf-8-sig"):
        issues.append("pre_eda.net 与原理图重新编译的网表不同，请核对物料、端点及版本。")
    finished = completed(root)
    spice = root / "pre_eda.cir"
    if regular(spice):
        if spice.read_text(encoding="utf-8-sig") != render_spice(model):
            issues.append("pre_eda.cir 与原理图重新编译的 SPICE 不同。")
    elif finished:
        issues.append("pre_eda.cir · 缺少 SPICE 导出。")
    for path in plans:
        svg = root / preview_name(path.name)
        if regular(svg):
            if svg.read_text(encoding="utf-8-sig") != render_preview_svg(read_json(path)):
                issues.append(f"{svg.name} · 预览与可编辑页不一致。")
        elif finished:
            issues.append(f"{svg.name} · 缺少原理图预览。")
    report = check_requirements(spec, model)
    report["footprintSources"] = dict(binding_counts)
    if report["pinIssues"]:
        sources = {c["designator"]: p.name for p in plans for c in read_json(p)["components"]}
        for item in report["pinIssues"]:
            item["sheet"] = sources.get(item["endpoint"].split("-", 1)[0])
    handoff = review_handoff(root, spec, plans, model, placement, snapshot)
    if binding_counts.get("unverified"):
        handoff["reviewItems"].append("存在未收录的立创料号，请核对订货号和封装。")
    issues.extend(handoff.pop("artifactIssues"))
    report.update(handoff)
    revision = (spec.get("project") or {}).get("mechanical_revision") or {}
    if revision.get("movedPorts"):
        report["portSpans"] = port_spans(placement, model["nets"], revision["movedPorts"])
    if check_inventory and finished:
        inventory = inspect_draft(root)
        if not inventory["ok"]:
            report["inventory"] = inventory
            issues.extend("草案清单 · " + msg for msg in inventory["failures"])
    if snapshot != draft_files(root):
        issues.append("检查期间输入文件发生变化，请重新检查。")
    report["artifactIssues"].extend(issues)
    report.update(ok=report["ok"] and not issues, reviewedFiles=snapshot)
    return report


def markdown(report):
    def cell(value):
        return str(value).replace("|", r"\|").replace("\n", " ")
    lines = ["# 需求与设计核对", "", "仅核对规格列出的功能和可识别接线。器件参数、实际封装和板上性能仍需复核。",
             "", "| 功能 | 结果 | 位号 | 依据或缺口 |", "| --- | --- | --- | --- |"]
    states = {"checked": "已核对", "missing": "缺失或接线不符", "review": "待核对"}
    for check in report["checks"]:
        lines.append("| " + " | ".join(map(cell, [check["name"], states[check["status"]],
                                                   ", ".join(check["designators"]) or "—", check["detail"]])) + " |")
    if report.get("pinIssues"):
        lines.extend(["", "## 需核对的端点", "", "依据来自规格或匹配规则。先核实原始版本和实际符号，不能据此直接改接。", "",
                      "| 图页 | 端点 | 当前 | 要求 | 料号 |", "| --- | --- | --- | --- | --- |"])
        for item in report["pinIssues"]:
            lines.append("| " + " | ".join(map(cell, [item.get("sheet") or "—", item["endpoint"],
                                                       item["actual"] or "未接", item["expected"], item["lcsc"]])) + " |")
    if dxf := report.get("mechanicalDxf"):
        lines.extend(["", "## 机械文件回读", "",
                      f"板框 {dxf['widthMm']:g} × {dxf['heightMm']:g} mm，安装孔 {dxf['drills']} 个，"
                      f"禁布圈 {dxf['keepouts']} 个，板边接口 {'、'.join(dxf['ports']) or '无'}。",
                      "MOUNTING_HOLES 为孔径，HOLE_KEEPOUT 仅标示禁布范围。仍需核对实物、板边开口及封装。"])
    if report.get("portSpans"):
        lines.extend(["", "## 接口改位后的走线复核", "",
                      "仅统计连接两个器件的网络。中心距无法替代实际走线长度，请核对输入保护与回流路径。", ""])
        lines.extend("- " + span_label(item) for item in report["portSpans"])
    matched = report.get("matchedDeliverables", [])
    if matched:
        lines.extend(["", f"## 已比对 {len(matched)} 份交付文件", "",
                      "按当前规格和原理图重新生成后逐项比对。此检查不包含编译、烧录或实物测试。", "",
                      "、".join(f"`{name}`" for name in matched)])
    for key, label in (("artifactIssues", "文件差异与错误"), ("reviewItems", "交接前待确认"),
                       ("assumptions", "生成时的假设")):
        if report.get(key):
            lines.extend(["", "## " + label, "", *["- " + str(item) for item in report[key]]])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        report = audit(args.draft)
        print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else markdown(report))
        return int(not report["ok"])
    except (ValueError, OSError, TypeError, KeyError, AttributeError, IndexError) as exc:
        report = {"ok": False, "error": str(exc)}
        try:
            report["inventory"] = inspect_draft(args.draft)
        except (OSError, ValueError) as error:
            report["inventory"] = {"ok": False, "failures": [str(error)]}
        print(json.dumps(report, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
