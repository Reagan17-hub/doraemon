#!/usr/bin/env python3
"""Create an offline hardware review checklist or check a review record against the same design inputs."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

import draft_inventory as inventory
from project_audit import draft_status

TEMPLATE = Path(__file__).resolve().parents[1] / "resources" / "review_checklist.template.html"
FORMAT = "eda-concept-to-fab/review/1"


def build_checklist_items(spec: dict) -> list[dict]:
    """Treat the specification as evidence for relevance, not as acceptance of a generic numerical limit."""
    project = spec.get("project") or {}
    mech = spec.get("mechanical_and_stackup") or {}
    layers = mech.get("copper_layers")
    mcu = (spec.get("pin_allocation") or {}).get("mcu") or "MCU"
    rails = ", ".join(str(r["net"]) for r in (spec.get("power_budget") or {}).get("rails", []) if r.get("net"))
    # Do not classify words like "surface", "capable" or "cancellation" as RF, BLE or CAN devices.
    features = json.dumps({k: v for k, v in spec.items() if k != "project"}, ensure_ascii=False).upper()
    if not spec.get("functional_blocks"):
        features += " " + str(project.get("concept_summary", "")).upper()
    sections = []

    def section(title, zh, *checks):
        sections.append({"section": title, "zh": zh,
                         "items": [{"text": text, "zh": cn} for text, cn in checks]})

    section("Power distribution & thermal margin", "供电与温升",
            (f"Check rail load margins and dropout against the budget ({rails or 'all rails'}).",
             f"对照电源预算，核实 {rails or '各路电源'} 的峰值负载、余量和压差。"),
            ("Check every IC supply and ground pin, local bypass capacitor and return path.",
             "逐个核对电源脚、地脚、就近去耦和回流路径。"),
            ("Verify effective capacitance under DC bias and component voltage ratings.",
             "根据器件资料核对耐压和直流偏压下的实际电容量。"),
            ("Record regulator loss and temperature margin at worst-case input and load.",
             "记录最不利输入和负载下的稳压器损耗与温升余量。"))
    section(f"{mcu} · Clock, reset & boot", f"{mcu} · 时钟、复位与启动",
            ("Check oscillator, load capacitors and reset circuit against this part's documentation.",
             "对照实际型号资料核对晶振、负载电容与复位电路。"),
            ("Verify boot pins and default levels while peripherals are powering up.",
             "核对外设上电时启动配置脚的电平。"),
            ("Check bus pull-ups, chip selects and the firmware's physical pin assignments.",
             "核对总线上拉、片选以及固件与实际引脚的对应关系。"),
            ("Verify programming and debug access, polarity and silkscreen labels.",
             "确认下载和调试接口可接触，脚序与丝印一致。"))
    layer_label = f"{layers}-layer" if layers else "PCB"
    layer_check = (("Check plane assignments and continuous return paths against the selected stackup.",
                    "逐层核对平面网络、内层走线和回流连续性。") if layers and int(layers) > 2 else
                   ("Trace the return path on both faces, particularly around slots and layer changes.",
                    "沿信号检查板面回流路径，重点查看开槽和换层处。"))
    section(f"{layer_label} layout & DFM", f"{str(layers) + ' 层板' if layers else 'PCB'}布局与可制造性",
            layer_check,
            ("Check the closed outline, cutouts, connector access and mounting-hole keepouts.",
             "检查板框闭合、开槽、连接器空间与安装孔禁布区。"),
            ("Check legends, polarity marks and exposed pads against the selected fabricator's process.",
             "按所选工艺复查丝印、极性标记与外露焊盘。"),
            ("Confirm fiducials, tool access and panel-edge clearances with the assembler.",
             "核对贴片基准点、工具空间及拼板边缘间距。"))
    if project.get("usb_mode") or re.search(r"USB|TYPE[- ]?C|VBUS", features):
        power = project.get("usb_mode") == "power_only"
        section("USB-C · Power only" if power else "USB-C · Power & data",
                "USB-C · 仅供电" if power else "USB-C · 供电与数据",
                ("Verify CC1 and CC2 independently against the chosen port role.",
                 "根据端口角色，分别核对 CC1、CC2 的实际接法。"),
                ("Check VBUS input protection, its placement and return path.",
                 "核对 VBUS 输入保护器件、放置位置与回流路径。"),
                (("Confirm the power-only requirement and no unintended USB data assignment.",
                  "核实仅供电需求，确认没有意外分配 USB 数据引脚。") if power else
                 ("Check both D+/D− contact groups, protection channels and differential routing.",
                  "核对两组 D+/D− 触点、保护通道和差分布线。")),
                ("Check shell, mating direction and enclosure access on the physical connector.",
                 "对照实物确认外壳接点、插接方向及机壳开口。"))
    if re.search(r"LIPO|TP4056|BATTERY|锂电", features):
        section("Lithium Battery & charging", "锂电池与充电",
                ("Check cell, connector polarity and protection against the approved battery specification.",
                 "按已确认的电池规格核对电芯、连接器极性和保护配置。"),
                ("Review charging limits and heat dissipation against cell and charger documentation.",
                 "按电芯及充电芯片资料复核充电限制和散热。"),
                ("Review power-path switching and charge termination under load.",
                 "核对电源路径切换和带负载时的充电终止条件。"))
    if re.search(r"ESP32|WROOM|WI-?FI|LORA|NRF52|BLUETOOTH|(?<![A-Z])(?:RF|BLE)(?![A-Z])|无线|蓝牙", features):
        section("Wireless RF & antenna", "无线与天线",
                ("Check antenna position and copper keepouts against the module drawing.",
                 "按模组图纸复核天线位置及各层禁布区。"),
                ("Check nearby metal, housing and switching components for interference.",
                 "核查附近金属、机壳和开关器件对天线的影响。"))
    if re.search(r"BUZZER|MOTOR|DRV8833|RELAY|SOLENOID|电机|蜂鸣器", features):
        section("Motor & inductive loads", "电机与感性负载",
                ("Review the driver protection, recirculation path and power-up state.",
                 "核对驱动保护、续流路径及上电默认状态。"),
                ("Check motor current path and local bypass components for the actual load.",
                 "按实际负载核实驱动电流路径与就近去耦。"))
    if re.search(r"(?<![A-Z])CAN(?![A-Z])|RS[-_ ]?485|TJA1051|SP3485", features):
        section("Industrial fieldbus · CAN / RS-485", "工业总线 · CAN / RS-485",
                ("Review termination and surge protection at the intended bus position.",
                 "按总线节点位置核对端接和接口保护。"),
                ("Check differential routing and H/L or A/B polarity labels.",
                 "检查差分走线和 H/L 或 A/B 极性标记。"))
    section("Manufacturing handoff", "生产交付",
            ("Review schematic and PCB DRC, ratlines and Gerber images for the current revision.",
             "核对本版原理图与 PCB 的 DRC、飞线及 Gerber 渲染图。"),
            ("Check assembly variant, BOM, placement, pin 1 and polarity in the manufacturer's viewer.",
             "在贴片预览中核实装配变体、BOM、贴片坐标、1 脚与极性。"))
    return sections


def checklist(spec, title, files, review=None, rebuild=None):
    from draft_support.mechanics import current_brief, span_label

    groups = build_checklist_items(spec)
    coverage = (review or {}).get("coverage") or {}
    if brief := current_brief(spec):
        changes = [{"text": "Check the revised outline, drill map and port openings against the enclosure.",
                    "zh": brief + "。请对照新外壳图纸核对板框、孔位和接口开窗。"}]
        for item in coverage.get("portSpans", []):
            changes.append({
                "text": (f"{item['net']} · {item['port']} to {item['peer']} · {item['distanceMm']:.2f} mm "
                         "centre spacing. Verify routing, protection placement and return path."),
                "zh": span_label(item) + "。请复核实际走线、保护器件位置和回流路径。"})
        groups.insert(0, {"section": "Enclosure revision", "zh": "外壳改版复核", "items": changes})
    notes = list(dict.fromkeys([*(review or {}).get("issues", []), *(review or {}).get("warnings", []),
                                *coverage.get("artifactIssues", []), *coverage.get("reviewItems", []),
                                *coverage.get("missingFunctions", []), *coverage.get("unverifiedFunctions", []),
                                *coverage.get("assumptions", [])]))
    count = (rebuild or {}).get("pendingManualFiles", 0)
    if count:
        notes.insert(0, inventory.manual_notice(count))
    if notes:
        groups.insert(0, {"section": "Design findings & assumptions", "zh": "本版待核对项与假设",
                          "items": [{"text": item, "zh": inventory.review_message(item)} for item in notes]})
    items = [entry for group in groups for entry in group["items"]]
    for idx, entry in enumerate(items, 1):
        entry["id"] = f"R{idx:02d}"
    data = {"format": FORMAT, "project": title, "revision": inventory.revision(spec), "sections": groups,
            "scope": "draft" if review else "spec", "files": files, "pendingManualFiles": count,
            "connectivity": (review or {}).get("state"), "layers": (spec.get("mechanical_and_stackup") or {}).get("copper_layers")}
    if (rebuild or {}).get("pendingManualIds"):
        data["pendingManualIds"] = rebuild["pendingManualIds"]
    data["scopeSha256"] = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                                   separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    return data


def draft_checklist(root, review=None):
    status = draft_status(root) if review is None else review
    coverage = status.get("coverage")
    if status["state"] == "unverified" or not coverage:
        raise ValueError("Missing or stale draft review. Run draft-check first")
    spec = inventory.read_record(root / "design_spec.json")
    rebuild = inventory.read_record(root / "rebuild.json") if inventory.regular(root / "rebuild.json") else {}
    if review is None and inventory.regular(root / inventory.MANIFEST):
        from draft_support import manual_files

        local = manual_files.pending(root, manual_files.inputs(root), inventory.recorded(root)[1])
        manual_files.include(rebuild, local)
    return checklist(spec, project_name(spec), coverage["reviewedFiles"], status, rebuild)


def project_name(spec):
    project = spec.get("project") or {}
    title = project.get("friendly_name") or project.get("project_name") or "Unnamed board"
    if not isinstance(title, str):
        raise ValueError("Expected a text project name")
    return title


def render_html(data):
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    return TEMPLATE.read_text(encoding="utf-8").replace("__REVIEW_CONFIG__", payload)


def valid_text(value, limit):
    # An HTML maxlength is expressed in UTF-16 code units, including surrogate pairs.
    return isinstance(value, str) and len(value.encode("utf-16-le")) <= 2 * limit


def inspect_record(data, record):
    if (record.get("format") != FORMAT or record.get("scopeSha256") != data["scopeSha256"]
            or record.get("revision") != data["revision"] or record.get("project") != data["project"]):
        raise ValueError("Review belongs to a different design, revision or checklist")
    rows = {item["id"]: item for section in data["sections"] for item in section["items"]}
    if not isinstance(record.get("items"), dict) or record["items"].keys() != rows.keys():
        raise ValueError("Review must contain every checklist item exactly once")
    if not valid_text(record.get("reviewer"), 120):
        raise ValueError("Invalid reviewer")
    counts = Counter()
    open_items, missing_notes = [], []
    for key, template in rows.items():
        item = record["items"][key]
        if (not isinstance(item, dict) or item.get("status") not in ("OPEN", "PASS", "NA", "FLAG")
                or not valid_text(item.get("note"), 8000)):
            raise ValueError(f"Invalid review item {key}")
        counts[item["status"]] += 1
        if item["status"] in ("OPEN", "FLAG"):
            open_items.append({"id": key, "text": template["zh"], "status": item["status"], "note": item["note"]})
        elif not item["note"].strip():
            missing_notes.append(key)
    complete = not open_items and bool(record["reviewer"].strip())
    return {"reviewer": record["reviewer"], "counts": {k: counts[k] for k in ("OPEN", "FLAG", "PASS", "NA")},
            "remaining": open_items, "complete": complete, "missingNotes": missing_notes,
            "documented": complete and not missing_notes}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    inputs = ap.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--spec", type=Path, help="Standalone design specification")
    inputs.add_argument("--draft", type=Path, help="Verified pipeline draft with its actual inputs and review findings")
    action = ap.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path, help="Write a self-contained offline checklist")
    action.add_argument("--record", type=Path, help="Check an exported review JSON against the selected version")
    ap.add_argument("--require-complete", action="store_true", help="Also require a reviewer and no OPEN or FLAG items")
    ap.add_argument("--require-evidence", action="store_true", help="Require a complete review and a note for each PASS/NA")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    try:
        if (args.require_complete or args.require_evidence) and not args.record:
            raise ValueError("--require-complete and --require-evidence require --record")
        if args.draft:
            data = draft_checklist(args.draft)
        else:
            spec = inventory.read_record(args.spec)
            data = checklist(spec, project_name(spec), {"design_spec.json": inventory.sha(args.spec)})
        result = {"ok": True, "project": data["project"], "revision": data["revision"], "scope": data["scope"],
                  "scopeSha256": data["scopeSha256"], "sectionCount": len(data["sections"]),
                  "itemCount": sum(len(g["items"]) for g in data["sections"]), "pendingManualFiles": data["pendingManualFiles"]}
        if args.record:
            result.update(inspect_record(data, inventory.read_record(args.record)))
            result["ok"] = result["documented"] if args.require_evidence else result["complete"] or not args.require_complete
        else:
            if args.out.exists() or args.out.is_symlink():
                raise ValueError("Choose a new output file to preserve existing work")
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(render_html(data))
            result["outHtml"] = str(args.out)
    except (ValueError, OSError, KeyError, AttributeError, TypeError, OverflowError, RecursionError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else
          f"[{'PASS' if result['ok'] else 'FAIL'}] {result.get('error') or result.get('outHtml') or result.get('counts')}")
    if not args.json and result.get("missingNotes"):
        print("缺少评审依据 · " + "、".join(result["missingNotes"]))
    if not args.json and "reviewer" in result and not result["reviewer"].strip():
        print("尚未填写评审人")
    return int(not result["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
