"""ORBIT / 60 LAB Rev.C. Fixed board evidence, separate from operator files."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

HOME = Path(__file__).resolve().parent
ROOT = HOME.parent
FIRMWARE = ROOT / "Firmware" if (ROOT / "Firmware").is_dir() else ROOT / "fw"
PAGES = {
    "CLOCK": ("时钟", "U4 BT1 U1", "SCL SDA RTC_BAT",
              "对照可信时钟。核对后备电池方向，断开主电后再看是否保时。"),
    "TIMER": ("计时", "SW1 SW2 SW3 BZ1 Q1 R14 R15", "KEY_MIN KEY_MODE KEY_PLUS BUZZ BZ_GATE",
              "人工核对按键和蜂鸣器。时间未知或处于夜间时，固件会静音。"),
    "AIR": ("环境", "U6 U7 R20 R21", "SCL2 SDA2 V3V3",
            "与同环境独立参考对照温湿度和站点气压，留意板上自热与开孔。"),
    "LEVEL": ("水平", "U8 U1", "SCL2 SDA2",
              "按六个方向静置核对坐标轴。板面平放时，XY 投影太小可能没有滚转角。"),
    "LOG": ("日志", "U9 U6 R20 R21", "SCL2 SDA2 V3V3",
            "等 MEM=READY 和 DIRTY=0，再做断电回读，保留原始 CSV 供复查。"),
    "DISPLAY": ("显示", "J2 U5 D1 D60 R8 R19 R13 U10", "SCL SDA LUX IR_IN PIX_OUT LED00 LED59",
                "可选屏幕单独检查针序。依次确认 60 颗灯、光敏输入及红外，偏好开关不证明外设动作。"),
    "POWER": ("能源", "U2 U13 R29 R30 R31 C43", "V5_SW V5P IS_P IS_N",
              "在负载侧用独立仪表核对极性、零偏及负载变化。回读不覆盖 J4 供电支路。"),
    "SCOPE": ("波形", "J5 U15 R36 R38 R40 R41 R42 R43 C50", "SQUARE SMOOTH ADC_A ADC_B",
              "只在已确认的同板回环条件下检查方向与带宽。比较不同组率，结束后复查 PWM 关断。"),
    "STORE": ("现场", "U14 R32 R33 R34 R35", "MEM_CS MEM_CLK MEM_DI MEM_DO",
              "保留原数据。等扫描完成，核对标识与隔离扇区，再做已有记录的重启回读。"),
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while piece := f.read(1 << 20):
            h.update(piece)
    return h.hexdigest()


def compact(land_map: dict) -> dict:
    """Read only design identity and electrical references, no stock counters."""
    items = {item["code"]: {k: item[k] for k in ("mpn", "fp", "pkg")}
             for item in land_map["items"]}
    refs = {r["ref"]: {"page": int(r["page"][1:]), "code": r["code"],
                       "pins": [[p["pin"], p["net"]] for p in r["pads"]]}
            for r in land_map["refs"]}
    return {"items": items, "refs": refs}


def check_map(board: dict) -> set[str]:
    refs = board["refs"]
    items = board["items"]
    nets = set()
    for ref, item in refs.items():
        if not re.fullmatch(r"[A-Z]{1,2}[0-9]{1,3}", ref) or item["code"] not in items:
            raise ValueError("无效的位号或物料映射")
        if item["page"] not in range(1, 11) or not re.fullmatch(r"C[0-9]+", item["code"]):
            raise ValueError("无效的原理图页或商城编号")
        for pin, net in item["pins"]:
            if net:
                nets.add(net)
    counts = len(refs), len(items), len(nets), sum(len(r["pins"]) for r in refs.values())
    if counts != (255, 49, 123, 805):
        raise ValueError("板图版本与固定的 Rev.C 位号索引不同")
    for _, locations, names, _ in PAGES.values():
        validate_target(locations.split(), names.split(), board, nets)
    return nets


def validate_target(refs, nets, board, all_nets) -> None:
    if not set(refs) <= board["refs"].keys() or not set(nets) <= all_nets:
        raise ValueError("诊断规则引用未知位号或网络")
    touching = {net for r in refs for _, net in board["refs"][r]["pins"]}
    if not set(nets) <= touching:
        raise ValueError("列出的位号未覆盖相关网络 " + str(sorted(set(nets) - touching)))


def load_map() -> dict:
    board = json.loads((HOME / "parts.json").read_text("utf-8"))
    check_map(board)
    source = ROOT / "Footprints" / "Land-Map.json"
    if source.is_file() and compact(json.loads(source.read_text("utf-8-sig"))) != board:
        raise ValueError("随附 Land-Map.json 与 Rev.C 固定位号索引不同，请检查交付包")
    return board
