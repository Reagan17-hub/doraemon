"""Scope bench readings to a design, then assess observations independently of the operator's verdict."""
from __future__ import annotations

from collections import Counter
import csv
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
from pathlib import Path
import re

import bringup_testplan as plans
import draft_inventory as inventory
from project_audit import draft_status

FORMAT = "eda-concept-to-fab/bench/1"
BINDING = ("format", "project", "revision", "scopeSha256")
STATES = ("PASS", "FAIL", "INVALID", "REVIEW", "OPEN")
ORIGINS = {"unknown": "来源未声明", "measured": "实物测量（记录人声明）", "simulated": "模拟数据"}
MAX_BYTES = 8 * 1024 * 1024
ERRORS = (OSError, ValueError, TypeError, AttributeError, IndexError, KeyError, OverflowError, RecursionError, csv.Error)
# Ratios convert the displayed unit to the test plan unit. Keep case meaningful (mA vs MA).
UNITS = {
    "V": {"V": "1", "v": "1", "mV": "0.001", "mv": "0.001"},
    "mA": {"mA": "1", "ma": "1", "A": "1000", "a": "1000", "uA": "0.001", "µA": "0.001", "μA": "0.001"},
    "Ohm": {"Ohm": "1", "ohm": "1", "Ω": "1", "kΩ": "1000", "kOhm": "1000", "kohm": "1000", "MΩ": "1000000"},
    "degC": {"degC": "1", "°C": "1", "℃": "1"},
    "defects": {"defects": "1"},
    "device": {"device": "1"},
}
NUMBER = r"([+-]?(?:[0-9]{1,9}(?:\.[0-9]{1,6})?|\.[0-9]{1,6}))\s*([^\s0-9.,+/-]*)"
VERDICTS = {"": "", "PASS": "PASS", "FAIL": "FAIL", "REVIEW": "REVIEW",
            "通过": "PASS", "失败": "FAIL", "不通过": "FAIL", "待确认": "REVIEW"}


def configuration(root, review=None):
    """Use the local generator and the actual reviewed files, never thresholds supplied by a log."""
    review = draft_status(root) if review is None else review
    coverage = review.get("coverage")
    if not coverage or review["state"] == "unverified":
        raise ValueError("草案复验记录缺失或已过期，请先运行 draft-check")
    spec = inventory.read_record(root / "design_spec.json")
    plan = plans.generate_testplan(spec)
    actual = (root / "BRINGUP_TEST_PLAN.md").read_text(encoding="utf-8-sig")
    if actual != plans.render_markdown(plan):
        raise ValueError("本版测试计划与规格不相符，请核实 BRINGUP_TEST_PLAN.md")
    for step in plan["steps"]:
        if "bus" in step:
            devices = [d for d in plan["detectedI2cDevices"] if d["bus"] == step["bus"]]
            step["addresses"] = sorted({d["address7Bit"] for d in devices if d["address7Bit"] != "REVIEW"})
            step["unresolved"] = not devices or any(d["address7Bit"] == "REVIEW" for d in devices)
    # Translated display labels can evolve without invalidating a saved measurement.
    scope_steps = [{k: v for k, v in step.items() if k != "zh"} for step in plan["steps"]]
    binding = {"files": coverage["reviewedFiles"], "plan": {**plan, "steps": scope_steps}}
    raw = json.dumps(binding, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return {"format": FORMAT, "project": plan["project"], "revision": inventory.revision(spec),
            "scopeSha256": hashlib.sha256(raw.encode()).hexdigest(), "steps": plan["steps"],
            "busFindings": plan["busFindings"], "columns": plans.CSV_COLUMNS,
            "numberPattern": NUMBER, "units": UNITS, "verdicts": VERDICTS, "maxBytes": MAX_BYTES,
            "origins": ORIGINS}


def blank_record(config):
    record = {key: config[key] for key in BINDING}
    record.update(serial="", operator="", origin="unknown", items={
        step["step_id"]: {"value": "", "verdict": "", "note": ""} for step in config["steps"]})
    return record


def _text(value, limit, *, multiline=False):
    return (isinstance(value, str) and len(value.encode("utf-16-le")) <= limit * 2
            and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]" if multiline else r"[\x00-\x1f\x7f]", value))


def validate_record(config, record):
    if not isinstance(record, dict) or any(record.get(key) != config[key] for key in BINDING):
        raise ValueError("实测记录与项目、修订版或本次设计文件不匹配")
    if set(record) - {"origin"} != {*BINDING, "serial", "operator", "items"}:
        raise ValueError("记录字段不完整或含有未知字段")
    if not isinstance(record.get("origin", "unknown"), str) or record.get("origin", "unknown") not in ORIGINS:
        raise ValueError("记录来源无效")
    if not _text(record["serial"], 120) or not _text(record["operator"], 120):
        raise ValueError("请核实板号和记录人")
    items = record["items"]
    if not isinstance(items, dict) or set(items) != {s["step_id"] for s in config["steps"]}:
        raise ValueError("实测记录需要包含本版的每一个测试项，且每项只出现一次")
    for key, item in items.items():
        if (not isinstance(item, dict) or set(item) != {"value", "verdict", "note"}
                or item["verdict"] not in ("", "PASS", "FAIL", "REVIEW")
                or not _text(item["value"], 300) or not _text(item["note"], 4000, multiline=True)):
            raise ValueError(f"{key} 的读数、结论或备注格式无效")


def _same_target(text, target):
    if text == target:
        return True
    if target in ("PASS", "REVIEW") or not re.fullmatch(r"[+-]?[0-9]{1,9}(?:\.[0-9]{1,6})?", text):
        return False
    return Decimal(text) == Decimal(target)


def from_csv(config, text):
    """Match all legacy columns by name and each row by ID, preserving operator notes verbatim."""
    header = text.splitlines()[0] if text else ""
    delimiter = next((sep for sep in (",", ";", "\t") if len(header.split(sep)) == len(plans.CSV_COLUMNS)), None)
    if not delimiter:
        raise ValueError("需要 testplan 生成的九列 CSV，请保留原始文件")
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    columns = [col.strip() for col in next(rows)]
    if len(columns) != len(plans.CSV_COLUMNS) or set(columns) != set(plans.CSV_COLUMNS):
        raise ValueError("CSV 表头与 testplan 模板不匹配")
    steps = {s["step_id"]: s for s in config["steps"]}
    record = blank_record(config)
    for row in rows:
        if not row:
            continue
        if len(row) != len(columns):
            raise ValueError(f"CSV 第 {rows.line_num} 行列数不对")
        data = dict(zip(columns, row))
        key = data["Step_ID"].strip()
        step = steps.pop(key, None)
        if not step:
            raise ValueError(f"CSV 第 {rows.line_num} 行测试编号未知或重复 · {key}")
        for col, field in (("Phase", "phase"), ("Test_Item", "item"), ("Unit", "unit")):
            if data[col] != step[field]:
                raise ValueError(f"{key} · {col} 与本版计划不一致")
        if not (_same_target(data["Target_Min"], step["target_min"])
                and _same_target(data["Target_Max"], step["target_max"])):
            raise ValueError(f"{key} · CSV 目标范围与本版计划不一致")
        note = data["Technician_Notes"]
        record["items"][key] = {"value": data["Measured_Value"],
                                "verdict": VERDICTS.get(data["Pass_Fail"].strip().upper()),
                                "note": "" if note == step["notes"] else note}
    if steps:
        raise ValueError("CSV 缺少测试项 · " + ", ".join(steps))
    return record


def load_record(config, path: Path, expected=None):
    if not inventory.regular(path):
        raise ValueError(f"找不到实测记录 · {path.name}")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("单份实测记录超过 8 MiB")
    digest = hashlib.sha256(data).hexdigest()
    if expected is not None and digest != expected.lower():
        raise ValueError(f"{path.name} 与预期的 SHA-256 不符")
    text = data.decode("utf-8-sig")
    is_json = text.lstrip().startswith("{")
    record = json.loads(text, object_pairs_hook=inventory.unique) if is_json else from_csv(config, text)
    validate_record(config, record)
    return record, digest, is_json


def _reading(text, unit):
    match = re.fullmatch(NUMBER, text)
    if not match or match[2] not in {"", *UNITS[unit]}:
        raise ValueError("读数或单位无效，预期 " + unit)
    value = Decimal(match[1]) * Decimal(UNITS[unit].get(match[2], "1"))
    if unit in ("device", "defects") and (value < 0 or value != value.to_integral_value()):
        raise ValueError("数量应为非负整数")
    return value


def _scan(scan):
    if not scan or scan.strip().upper() in ("NONE", "无应答"):
        return []
    tokens = re.split(r"[\s,，;；]+", scan.strip())
    if not all(re.fullmatch(r"0[xX][0-7]?[a-fA-F0-9]", v) for v in tokens):
        raise ValueError("请用 7 位十六进制地址，如 0x3D 0x44")
    addresses = sorted({f"0x{int(v, 16):02X}" for v in tokens})
    if len(addresses) != len(tokens):
        raise ValueError("I²C 地址重复")
    return addresses


def _observation(step, value, result):
    unit = step["unit"]
    if unit == "bool":
        observed = VERDICTS.get(value.upper())
        if observed not in ("PASS", "FAIL"):
            raise ValueError("功能测试请记录 PASS 或 FAIL")
        return ("FAIL", "功能测试失败") if observed == "FAIL" else ("", "")
    if unit == "V / ACK":
        reading, _, scan = value.partition("@")
        unit = "V"
    else:
        reading, scan = value, ""
    number = _reading(reading.strip(), unit)
    result.update(normalized=str(number), unit=unit)
    if step["target_min"] == "REVIEW":
        return "NOTE", "需填写实际判据和核对依据"
    if not Decimal(step["target_min"]) <= number <= Decimal(step["target_max"]):
        if unit == "defects":
            return "FAIL", f"缺陷数应为 {step['target_max']}"
        if unit == "device":
            return "FAIL", f"应枚举出 {step['target_max']} 个设备"
        return "FAIL", f"超出计划范围 {step['target_min']}–{step['target_max']} {unit}"
    if "addresses" in step:
        if not scan.strip():
            return "REVIEW", "缺少扫描结果，请用电压 @ 7 位地址列表"
        addresses = _scan(scan)
        missing = sorted(set(step["addresses"]) - set(addresses))
        extra = sorted(set(addresses) - set(step["addresses"]))
        result.update(addresses=addresses, missingAddresses=missing, unexpectedAddresses=extra)
        if missing:
            return "FAIL", "缺少应答 " + "、".join(missing)
        if step["unresolved"]:
            return "REVIEW", "本版计划尚未确定全部预期地址"
        if extra:
            return "REVIEW", "出现计划外地址 " + "、".join(extra)
    return "", ""


def assess(step, item):
    result = {"id": step["step_id"], "item": step["item"], **item}
    value, verdict = item["value"].strip(), item["verdict"]
    if not value:
        status, message = {"": ("OPEN", "未录入"), "FAIL": ("FAIL", "人工标记失败"),
                           "REVIEW": ("REVIEW", "人工标记待确认"), "PASS": ("INVALID", "通过项缺少实测值")}[verdict]
    else:
        try:
            status, message = _observation(step, value, result)
        except (ValueError, InvalidOperation) as exc:
            status, message = "INVALID", str(exc)
        if verdict == "FAIL":
            status, message = "FAIL", "人工标记失败" + (" · " + message if message else "")
        elif status == "NOTE":
            documented = item["note"].strip() and item["note"].strip() != step["notes"].strip()
            status = "PASS" if verdict == "PASS" and documented else "REVIEW"
            if status == "PASS":
                message = "人工判据已记录"
        elif not status:
            status, message = ("PASS", "读数与判定一致") if verdict == "PASS" else ("REVIEW", "待人工确认")
    result.update(status=status, reason=message)
    return result


def audit(config, record, *, bound):
    validate_record(config, record)
    rows = [assess(step, record["items"][step["step_id"]]) for step in config["steps"]]
    counts = Counter(row["status"] for row in rows)
    pending = []
    if not bound:
        pending.append("CSV 仅匹配测试计划，请在实测工作台核实设计、修订版和板号。")
    if not record["serial"].strip() or not record["operator"].strip():
        pending.append("请填写板号和记录人。")
    if config["busFindings"]:
        pending.extend(config["busFindings"])
    return {"ok": not (counts["FAIL"] or counts["INVALID"]), "scopeBound": bound,
            "origin": record.get("origin", "unknown"),
            "serial": record["serial"], "operator": record["operator"],
            "complete": not pending and counts["PASS"] == len(rows), "reviewItems": pending,
            "counts": {k: counts[k] for k in STATES}, "rows": rows,
            "remaining": [row["id"] for row in rows if row["status"] != "PASS"]}
