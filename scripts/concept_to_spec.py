#!/usr/bin/env python3
"""
concept_to_spec.py - Deterministic one-sentence hardware concept decomposer &
`design_spec.json` compiler (supports both Chinese and English product descriptions).

Parses a natural-language product concept to automatically synthesize:
  - Mechanical outline (width_mm x height_mm), copper layer count (2L/4L/6L), and BOM target (USD)
  - MCU profile (CH32V203, ESP32-S3, STM32F103, RP2040) with VDD, crystal, and baseline pin-mux
  - Power tree (USB-C 5V, PPTC sizing with >=25% headroom, LDO/Buck thermal parameters, optional TP4056 LiPo)
  - Detected peripheral blocks (LED matrix, IMU, e-paper/OLED, temp/humidity, buzzer, WS2812, buttons, SD)
    with estimated current budgets and provisional LCSC part numbers

Check the resulting design_spec.json against the original request and run the pipeline
to audit power, pin assignments, actual schematic connections and generated files.

Usage:
  python scripts/concept_to_spec.py --concept "做一块USB-C供电的ESP32-S3温湿度墨水屏桌搭，带锂电池充电和蜂鸣器，尺寸70x50mm，4层板，BOM控制在15美元内" --out design_spec.json --markdown
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

from pcb_place_planner import LCSC_SIZE_MM, edge_pose

MCU_PROFILES = {
    "ESP32-S3": {
        "pattern": r"esp32[-_\s]?s3",
        "model": "ESP32-S3-WROOM-1-N16R8",
        "lcsc": "C2913202",
        "vdd_v": 3.3,
        "typ_ma": 95,
        "peak_ma": 280,
        "ft_5v": False,
        "needs_ext_xtal": False,
        "base_pins": [
            {"mcu_pin": "EN",     "net": "NRST",   "bus": "SYS", "role": "NRST",  "bus_v": 3.3, "ft_5v": False, "pull": "10k pull-up + 100nF"},
            {"mcu_pin": "GPIO19", "net": "USB_DM", "bus": "USB", "role": "DM",    "bus_v": 3.3, "ft_5v": False, "pull": "none"},
            {"mcu_pin": "GPIO20", "net": "USB_DP", "bus": "USB", "role": "DP",    "bus_v": 3.3, "ft_5v": False, "pull": "none"},
            {"mcu_pin": "TXD0",   "net": "UART_TX","bus": "DBG", "role": "UART_TX","bus_v": 3.3,"ft_5v": False, "pull": "header"},
            {"mcu_pin": "RXD0",   "net": "UART_RX","bus": "DBG", "role": "UART_RX","bus_v": 3.3,"ft_5v": False, "pull": "header"},
        ],
        "i2c_pins": [("GPIO8", "I2C1_SDA", "SDA"), ("GPIO9", "I2C1_SCL", "SCL")],
        "spi_pins": [("GPIO10", "SPI1_CS", "CS"), ("GPIO12", "SPI1_SCK", "SCK"), ("GPIO11", "SPI1_MOSI", "MOSI"), ("GPIO13", "SPI1_MISO", "MISO")],
        "gpio_pool": ["GPIO4", "GPIO5", "GPIO6", "GPIO7", "GPIO15", "GPIO16"],
    },
    "STM32F103": {
        "pattern": r"stm32(?:f103(?:c8t6)?)?(?![a-z0-9])",
        "model": "STM32F103C8T6",
        "lcsc": "C8734",
        "vdd_v": 3.3,
        "typ_ma": 45,
        "peak_ma": 90,
        "ft_5v": True,
        "needs_ext_xtal": True,
        "xtal_mhz": 8.0,
        "base_pins": [
            {"mcu_pin": "PD0",  "net": "OSC_IN",  "bus": "XTAL", "role": "OSC_IN",  "bus_v": 3.3, "ft_5v": False, "pull": "none"},
            {"mcu_pin": "PD1",  "net": "OSC_OUT", "bus": "XTAL", "role": "OSC_OUT", "bus_v": 3.3, "ft_5v": False, "pull": "none"},
            {"mcu_pin": "NRST", "net": "NRST",    "bus": "SYS",  "role": "NRST",    "bus_v": 3.3, "ft_5v": False, "pull": "10k pull-up + 100nF"},
            {"mcu_pin": "PA11", "net": "USB_DM",  "bus": "USB",  "role": "DM",      "bus_v": 3.3, "ft_5v": True,  "pull": "none"},
            {"mcu_pin": "PA12", "net": "USB_DP",  "bus": "USB",  "role": "DP",      "bus_v": 3.3, "ft_5v": True,  "pull": "none"},
            {"mcu_pin": "PA13", "net": "SWDIO",   "bus": "SWD",  "role": "SWDIO",   "bus_v": 3.3, "ft_5v": True,  "pull": "internal"},
            {"mcu_pin": "PA14", "net": "SWCLK",   "bus": "SWD",  "role": "SWCLK",   "bus_v": 3.3, "ft_5v": True,  "pull": "internal"},
        ],
        "i2c_pins": [("PB6", "I2C1_SCL", "SCL"), ("PB7", "I2C1_SDA", "SDA")],
        "spi_pins": [("PA4", "SPI1_CS", "CS"), ("PA5", "SPI1_SCK", "SCK"), ("PA6", "SPI1_MISO", "MISO"), ("PA7", "SPI1_MOSI", "MOSI")],
        "gpio_pool": ["PA0", "PA1", "PA2", "PA3", "PB0", "PB1"],
    },
    "RP2040": {
        "pattern": r"rp2040(?![a-z0-9])",
        "model": "RP2040",
        "lcsc": "C2040",
        "vdd_v": 3.3,
        "typ_ma": 50,
        "peak_ma": 120,
        "ft_5v": False,
        "needs_ext_xtal": True,
        "xtal_mhz": 12.0,
        "base_pins": [
            {"mcu_pin": "XIN",    "net": "OSC_IN",  "bus": "XTAL", "role": "OSC_IN",  "bus_v": 3.3, "ft_5v": False, "pull": "none"},
            {"mcu_pin": "XOUT",   "net": "OSC_OUT", "bus": "XTAL", "role": "OSC_OUT", "bus_v": 3.3, "ft_5v": False, "pull": "none"},
            {"mcu_pin": "RUN",    "net": "NRST",    "bus": "SYS",  "role": "NRST",    "bus_v": 3.3, "ft_5v": False, "pull": "10k pull-up"},
            {"mcu_pin": "USB_DM", "net": "USB_DM",  "bus": "USB",  "role": "DM",      "bus_v": 3.3, "ft_5v": False, "pull": "27R series"},
            {"mcu_pin": "USB_DP", "net": "USB_DP",  "bus": "USB",  "role": "DP",      "bus_v": 3.3, "ft_5v": False, "pull": "27R series"},
            {"mcu_pin": "SWDIO",  "net": "SWDIO",   "bus": "SWD",  "role": "SWDIO",   "bus_v": 3.3, "ft_5v": False, "pull": "header"},
            {"mcu_pin": "SWCLK",  "net": "SWCLK",   "bus": "SWD",  "role": "SWCLK",   "bus_v": 3.3, "ft_5v": False, "pull": "header"},
        ],
        "i2c_pins": [("GPIO4", "I2C1_SDA", "SDA"), ("GPIO5", "I2C1_SCL", "SCL")],
        "spi_pins": [("GPIO17", "SPI1_CS", "CS"), ("GPIO18", "SPI1_SCK", "SCK"), ("GPIO19", "SPI1_MOSI", "MOSI"), ("GPIO16", "SPI1_MISO", "MISO")],
        "gpio_pool": ["GPIO6", "GPIO7", "GPIO8", "GPIO9", "GPIO10", "GPIO11"],
    },
    "CH32V203": {
        "pattern": r"ch32(?:v203(?:c8t6)?)?(?![a-z0-9])|risc-?v",
        "model": "CH32V203C8T6",
        "lcsc": "C3001172",
        "vdd_v": 3.3,
        "typ_ma": 40,
        "peak_ma": 80,
        "ft_5v": True,
        "needs_ext_xtal": True,
        "xtal_mhz": 12.0,
        "base_pins": [
            {"mcu_pin": "PD0",  "net": "OSC_IN",  "bus": "XTAL", "role": "OSC_IN",  "bus_v": 3.3, "ft_5v": False, "pull": "none"},
            {"mcu_pin": "PD1",  "net": "OSC_OUT", "bus": "XTAL", "role": "OSC_OUT", "bus_v": 3.3, "ft_5v": False, "pull": "none"},
            {"mcu_pin": "NRST", "net": "NRST",    "bus": "SYS",  "role": "NRST",    "bus_v": 3.3, "ft_5v": False, "pull": "10k pull-up + 100nF"},
            {"mcu_pin": "PA11", "net": "USB_DM",  "bus": "USB",  "role": "DM",      "bus_v": 3.3, "ft_5v": True,  "pull": "none"},
            {"mcu_pin": "PA12", "net": "USB_DP",  "bus": "USB",  "role": "DP",      "bus_v": 3.3, "ft_5v": True,  "pull": "none"},
            {"mcu_pin": "PA13", "net": "SWDIO",   "bus": "SWD",  "role": "SWDIO",   "bus_v": 3.3, "ft_5v": True,  "pull": "internal"},
            {"mcu_pin": "PA14", "net": "SWCLK",   "bus": "SWD",  "role": "SWCLK",   "bus_v": 3.3, "ft_5v": True,  "pull": "internal"},
        ],
        "i2c_pins": [("PB6", "I2C1_SCL", "SCL"), ("PB7", "I2C1_SDA", "SDA")],
        "spi_pins": [("PA4", "SPI1_CS", "CS"), ("PA5", "SPI1_SCK", "SCK"), ("PA6", "SPI1_MISO", "MISO"), ("PA7", "SPI1_MOSI", "MOSI")],
        "gpio_pool": ["PA0", "PA1", "PA2", "PA3", "PB0", "PB1"],
    },
}

PERIPHERAL_CATALOG = [
    {
        "pattern": r"点阵|led\s*matrix|ht16k33",
        "name": "LED Matrix Array & Drivers",
        "part_model": "HT16K33A + 0402 LED Matrix",
        "lcsc": "C5444737",
        "bus": "I2C",
        "rail": "5V",
        "typ_ma": 200,
        "peak_ma": 450,
        "notes": "Dedicated A3 matrix page(s); verify 5V-tolerant MCU I2C pins or level shifter.",
    },
    {
        "pattern": r"墨水屏|e-?paper|e-?ink|epd",
        "name": "E-Paper Display Interface",
        "part_model": "24-pin FPC E-Paper + Boost",
        "lcsc": "",
        "bus": "SPI",
        "rail": "3V3",
        "typ_ma": 15,
        "peak_ma": 50,
        "notes": "SPI + BUSY/RST/DC GPIOs; include Schottky boost circuit per panel datasheet.",
    },
    {
        "pattern": r"oled|ssd1306|sh1106",
        "name": "OLED Display",
        "part_model": "I2C OLED module header",
        "lcsc": "C124378",
        "template": "oled_i2c_fpc",
        "bus": "I2C",
        "rail": "3V3",
        "typ_ma": 20,
        "peak_ma": 40,
        "notes": "4.7k I2C pull-ups to 3V3 + 100nF/10uF local decoupling.",
    },
    {
        "pattern": r"温湿度|sht30|sht40|aht20|bme280|temp.*humid",
        "name": "Temperature & Humidity Sensor",
        "part_model": "SHT40-AD1B-R2",
        "lcsc": "C2909890",
        "template": "sensor_i2c_env",
        "bus": "I2C",
        "rail": "3V3",
        "typ_ma": 2,
        "peak_ma": 5,
        "notes": "Keep thermally isolated from LDO/MCU heat sources; add board cutout slot if precision needed.",
    },
    {
        "pattern": r"imu|六轴|陀螺仪|lsm6ds|mpu6050|bmi270",
        "name": "6-Axis IMU Sensor",
        "part_model": "LSM6DS3TR-C",
        "lcsc": "C967633",
        "bus": "SPI",
        "rail": "3V3",
        "typ_ma": 2,
        "peak_ma": 5,
        "notes": "10k pull-up on SPI CS; 100nF decoupling on VDD & VDDIO.",
    },
    {
        "pattern": r"蜂鸣器|buzzer|beeper",
        "name": "Buzzer & Driver",
        "part_model": "Passive Buzzer + NMOS + 1N4148WS",
        "lcsc": "C2128",
        "bus": "GPIO",
        "rail": "5V",
        "typ_ma": 15,
        "peak_ma": 40,
        "notes": "Include antiparallel flyback diode (1N4148WS C2128) and 10k gate pulldown.",
    },
    {
        "pattern": r"ws2812|neopixel|rgb\s*led|彩灯",
        "name": "Addressable RGB LED",
        "part_model": "WS2812B + 330R Series",
        "lcsc": "C25104",
        "bus": "GPIO",
        "rail": "5V",
        "typ_ma": 30,
        "peak_ma": 120,
        "notes": "330R series damping resistor (C25104) on DIN + 100nF per LED.",
    },
    {
        "pattern": r"锂电|电池|lipo|battery|充电|tp4056",
        "name": "LiPo Charger & Power-Path",
        "part_model": "TP4056-42-ESOP8 + SS34 + P-MOSFET",
        "lcsc": "C16581",
        "bus": "POWER",
        "rail": "5V",
        "typ_ma": 0,
        "peak_ma": 0,
        "notes": "TP4056 (C16581) + P-MOSFET & SS34 (C8678) USB power-path so load never blocks charge termination.",
    },
    {
        "pattern": r"按键|button|key|switch|开关",
        "name": "User Tactile Buttons",
        "part_model": "TS-1187A-B-F-B",
        "lcsc": "C692461",
        "bus": "GPIO",
        "rail": "3V3",
        "typ_ma": 1,
        "peak_ma": 2,
        "notes": "Diagonal pins 1 & 4 across switch contact; 10k pull-up + optional 100nF debounce.",
    },
]


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name.lower()).strip("-")
    return s or "eda-product"


def requested_features(concept: str) -> str:
    """Remove explicitly excluded options without dropping the original request from the spec."""
    option = (
        r"\s*(?:外接|板载|配备|添加|使用|a\s+|an\s+)?"
        r"(?:锂电池?(?:充电)?|电池(?:充电)?|充电|蜂鸣器|按键|温湿度(?:传感器)?|墨水屏|屏幕|显示屏|"
        r"oled(?:显示屏|\s+display)?|sht(?:30|40)|aht20|bme280|qwiic|buzzer|battery(?:\s+charger)?|lipo|buttons?|display|e-?paper)"
    )
    return re.sub(
        r"(?:不需要|不用|不要|去掉|取消|不带|无需|不含|不加|不装|不接|不使用|不支持|\bwithout\b|\bno\b)"
        + option + r"(?:\s*(?:和|及|与|、|或|以及|\band\b|\bor\b)" + option + r")*",
        " ", concept, flags=re.I,
    )


def _board_size(concept: str):
    """Prefer dimensions with units. Exclude hex addresses and pixel resolutions."""
    pattern = r"(?<![\d.])(\d+(?:\.\d+)?)\s*[xX×*]\s*(\d+(?:\.\d+)?)(?![\d.])\s*(mm|毫米)?"
    candidates = []
    for size in re.finditer(pattern, concept, re.I):
        if size[3]:
            return size
        prefix, suffix = concept[:size.start()], concept[size.end():]
        if re.match(r"0x[0-9a-f]+", size[0], re.I):
            continue
        if re.match(r"px\b|像素|pixels?|分辨率", suffix, re.I) or re.search(r"(?:resolution|分辨率)\s*[:：]?\s*$", prefix, re.I):
            continue
        if (size[1], size[2]) in {("128", "64"), ("128", "32")} and re.search(r"oled|ssd1306|sh1106", concept, re.I):
            if not re.search(r"(?:板框|板子|板尺寸|pcb|board)\s*[:：]?\s*$", prefix, re.I):
                continue
        candidates.append(size)
    return candidates[0] if candidates else None


def _oled_address(concept: str) -> list[dict]:
    pattern = (
        r"(?:oled|ssd1306|sh1106)\s*(?:显示屏|模块|module|display)?\s*[(（]?\s*"
        r"(?:i[2²]c\s*)?(?:7[- ]?bit|7\s*位)?\s*(?:地址|address|addr|at)?\s*"
        r"(?:为|是|[:：=@])?\s*(0x[0-9a-f]+)(?![a-z0-9])"
    )
    values = set()
    for match in re.finditer(pattern, concept, re.I):
        addr = int(match[1], 16)
        if not 0x08 <= addr <= 0x77:
            raise ValueError("请提供与扫描范围一致的 OLED 7 位地址，或在 --spec 中明确设置 i2c_devices。")
        if re.match(r"\s*(?:或|/|or|、)\s*0x", concept[match.end():], re.I):
            raise ValueError("存在多个候选 OLED 地址，请在 --spec 中明确地址和备选地址。")
        values.add(addr)
    if len(values) > 1:
        raise ValueError("存在多个 OLED 地址，请在 --spec 中分别列出器件和总线。")
    if not values:
        return []
    name = re.search(r"ssd1306|sh1106", concept, re.I)
    return [{"bus": "I2C1", "part": name[0].upper() if name else "OLED", "block": "OLED Display",
             "addr7": f"0x{values.pop():02X}", "hint": "Specified in the product concept. Verify module straps."}]


def compile_spec(concept: str, project_name: str | None = None) -> dict:
    original_concept = concept
    concept = requested_features(concept)
    assumptions = []
    # 1. Extract board dimensions (e.g. 70x50mm, 96.5 × 49.5 mm)
    m_dim = _board_size(concept)
    width_mm = float(m_dim.group(1)) if m_dim else 65.0
    height_mm = float(m_dim.group(2)) if m_dim else 45.0
    if min(width_mm, height_mm) <= 0:
        raise ValueError("Board dimensions must be positive")
    usb_x, usb_y, _ = edge_pose({"edge": "top"}, width_mm, height_mm, LCSC_SIZE_MM["C165948"])
    if not m_dim:
        assumptions.append("未指定板框尺寸，草案暂用 65 × 45 mm。")

    # 2. Extract copper layers (default 4L for dense/USB/wireless, 2L if explicitly requested)
    m_lay = re.search(r"(?<!\d)(\d+|[单双两一二四六八十])\s*[- ]?\s*(?:层|layers?|L\b)", concept, re.I)
    layer_counts = {"单": 1, "一": 1, "双": 2, "两": 2, "二": 2, "四": 4, "六": 6, "八": 8, "十": 10}
    layers = int(layer_counts.get(m_lay[1], m_lay[1])) if m_lay else 4
    if layers not in {2, 4, 6}:
        raise ValueError(f"不支持自动生成 {layers} 层板，请提供明确的 --spec 和叠层设计。")
    if not m_lay:
        assumptions.append("未指定铜层数，草案暂用四层。")

    # An assembly side constrains placement, independently of copper layer count.
    sides = []
    for side, label, english in (("Top", "顶面|顶层|正面", "top"), ("Bottom", "底面|底层|背面", "bottom")):
        pattern = (rf"(?:仅|只|全部|全板|一律)(?:允许|在|用|做|采用)?(?:{label})(?:贴装|贴片|装配|放置)"
                   rf"|(?:所有器件|全部器件|元器件全部)(?:都)?(?:放在|装在|放|贴在)(?:{label})"
                   rf"|(?:{label})(?:单面贴装|单面贴片)|\b{english}[- ](?:side[- ])?only (?:assembly|smt|placement)\b")
        if re.search(pattern, concept, re.I):
            sides.append(side)
    if len(sides) > 1:
        raise ValueError("同时要求仅顶面和仅底面装配，请核对装配面要求。")
    if not sides and re.search(r"单面(?:贴装|贴片|装配)|\bsingle[- ]sided (?:assembly|smt|placement)\b", concept, re.I):
        sides.append("Top")
        assumptions.append("单面装配未指定板面，草案按仅顶面贴装，请确认。")

    # 3. Extract target BOM cost in USD (or convert RMB/元 roughly at 7.2)
    target_bom = 15.0
    m_usd = re.search(r"(?:\$|USD\s*)(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:美元|美金|USD)", concept, re.I)
    m_rmb = re.search(r"(\d+(?:\.\d+)?)\s*(?:元|RMB|CNY|块钱)", concept, re.I)
    if not m_rmb:
        m_rmb = re.search(r"(?:预算|成本|BOM|单价)[^\d，。；,]{0,12}(\d+(?:\.\d+)?)\s*块(?!板)", concept, re.I)
    if m_usd:
        target_bom = float(m_usd.group(1) or m_usd.group(2))
    elif m_rmb:
        target_bom = round(float(m_rmb.group(1)) / 7.2, 2)
    quantity = re.search(r"(?:打样|制作|生产|做|数量|首批)\s*([1-9]\d*)\s*(?:块|片|套)", concept)

    # 4. Detect MCU archetype (default CH32V203)
    for token in re.findall(r"(?:stm32[a-z0-9]*|ch32[a-z0-9]*|rp2\d{3}|nrf5\d{4}|esp32(?:[-_ ]?[scph]\d+)?)(?![a-z0-9])", concept, re.I):
        if not any(re.fullmatch(profile["pattern"], token, re.I) for profile in MCU_PROFILES.values()):
            raise ValueError(f"Unsupported MCU '{token}'. Supply a matching --spec and verified pin map. "
                             "内置模板无法匹配指定主控，未替换型号。")
    mcu_key = "CH32V203"
    for k, prof in MCU_PROFILES.items():
        if re.search(prof["pattern"], concept, re.I):
            mcu_key = k
            break
    else:
        assumptions.append("未识别到受支持的主控型号，草案暂用 CH32V203C8T6。")
    if len([p for p in MCU_PROFILES.values() if re.search(p["pattern"], concept, re.I)]) > 1:
        raise ValueError("Multiple MCU profiles requested. Supply an explicit --spec for the selected design.")
    mcu = MCU_PROFILES[mcu_key]
    if mcu_key == "ESP32-S3":
        variants = re.findall(r"esp32[-_ ]?s3[-_ ]((?:wroom|mini)[a-z0-9_-]+|n\d+[a-z0-9]*)", concept, re.I)
        for variant in variants:
            if variant.replace("_", "-").upper() not in {"WROOM-1", "WROOM-1-N16R8", "N16R8"}:
                raise ValueError(f"ESP32-S3-{variant} 缺少匹配的模组模板。请用 --spec 指定实际型号、料号和引脚。")
        if not re.search(r"n16r8(?![a-z0-9])", concept, re.I):
            assumptions.append("未指定模组容量，暂按 ESP32-S3-WROOM-1-N16R8（C2913202）生成，请核对内存与引脚。")
    if mcu_key == "STM32F103":
        assumptions.append("采用 STM32F103C8T6 的 48 脚封装，3V3 单电源，未设置独立后备电源。")
        if re.search(r"后备电源|后备电池|纽扣电池|备用电池|backup battery|独立\s*VBAT", concept, re.I):
            raise ValueError("独立后备电源需要在 --spec 中明确指定 vbat_net，不能使用默认 3V3 接法。")
    power_only = bool(re.search(
        r"(?:usb(?:\s*[- ]?c)?|type[- ]?c)\s*(?:接口|端口)?\s*"
        r"(?:(?:仅|只)(?:用于|作|用作)?(?:供电|充电|电源)|纯供电|power[- ]only|charge[- ]only)"
        r"|(?:无需|不要|不需要|禁用)\s*usb\s*(?:数据|通信|通讯)",
        concept, re.I,
    ))

    if not power_only and not re.search(r"数据|通讯|通信|传输|data|USB\s*2\.0", concept, re.I):
        assumptions.append("未明确 USB 用途，暂按 USB-C 供电与数据处理。如只需电源，请明确写“USB-C 仅供电”。")

    # 5. Detect peripherals
    blocks = [
        {
            "name": f"MCU / Control ({mcu_key})",
            "part_model": mcu["model"],
            "lcsc_id": mcu["lcsc"],
            "interfaces": ["SYS"] if power_only else ["USB", "SYS"],
            "notes": "Per-VDD 100nF (C307331) + 10uF (C96446) decoupling; deterministic BOOT/NRST.",
        }
    ]

    i_5v_typ, i_5v_peak = 20.0, 40.0
    i_3v3_typ, i_3v3_peak = float(mcu["typ_ma"]), float(mcu["peak_ma"])
    need_i2c = False
    need_spi = False
    gpio_needed: list[str] = []
    bus_checks = []
    i2c_devices = []

    for per in PERIPHERAL_CATALOG:
        if re.search(per["pattern"], concept, re.I):
            per = dict(per)
            if per.get("template") == "sensor_i2c_env":
                requested = re.search(r"sht30|aht20|bme280|sht40[-_][a-z0-9-]+", concept, re.I)
                if requested and requested[0].upper() != "SHT40-AD1B-R2":
                    per.update(part_model=requested[0].upper(), lcsc="", template="")
                elif not re.search(r"sht40", concept, re.I):
                    assumptions.append("未指定温湿度传感器型号，草案暂用 SHT40-AD1B-R2。")
            if per.get("template") == "oled_i2c_fpc":
                i2c_devices = _oled_address(concept)
                oled = re.search(r"ssd1306|sh1106", concept, re.I)
                if oled:
                    per["part_model"] = oled[0].upper() + " I2C OLED module header"
                assumptions.append("OLED 使用外接模块接口，按 GND、3V3、SCL、SDA 排列，需对照模块确认。")
            blocks.append({
                "name": per["name"],
                "part_model": per["part_model"],
                "lcsc_id": per["lcsc"],
                "interfaces": [per["bus"]],
                "notes": per["notes"],
                **({"template": per["template"]} if "template" in per else {}),
                **({"qwiic": True} if per.get("template") == "sensor_i2c_env" and re.search("qwiic", concept, re.I) else {}),
            })
            if per["rail"] == "5V":
                i_5v_typ += per["typ_ma"]
                i_5v_peak += per["peak_ma"]
            else:
                i_3v3_typ += per["typ_ma"]
                i_3v3_peak += per["peak_ma"]
            if per["bus"] == "I2C":
                need_i2c = True
                if per["rail"] == "5V":
                    bus_checks.append({
                        "bus": "I2C1",
                        "pullup_v": 5.0,
                        "mcu_vdd_v": mcu["vdd_v"],
                        "mcu_pins_5v_tolerant": mcu["ft_5v"],
                        "has_level_shifter": not mcu["ft_5v"],
                    })
            elif per["bus"] == "SPI":
                need_spi = True
            elif per["bus"] == "GPIO":
                gpio_needed.append(per["name"])

    # 6. Build Pin-Mux allocation cleanly
    pins = [dict(p) for p in mcu["base_pins"] if not power_only or p["bus"] != "USB"]
    if need_i2c:
        blocks[0]["interfaces"].append("I2C1")
        pull_v = 5.0 if any(b["bus"] == "I2C1" and b["pullup_v"] == 5.0 for b in bus_checks) else 3.3
        for mpin, net, role in mcu["i2c_pins"]:
            pins.append({
                "mcu_pin": mpin,
                "net": net,
                "bus": "I2C1",
                "role": role,
                "bus_v": pull_v,
                "ft_5v": mcu["ft_5v"],
                "level_shifter": (pull_v > 3.6 and not mcu["ft_5v"]),
                "pull": f"4.7k pull-up to {'5V' if pull_v > 3.6 else '3V3'}",
            })
    if need_spi:
        blocks[0]["interfaces"].append("SPI1")
        for mpin, net, role in mcu["spi_pins"]:
            pins.append({
                "mcu_pin": mpin,
                "net": net,
                "bus": "SPI1",
                "role": role,
                "bus_v": 3.3,
                "ft_5v": mcu["ft_5v"],
                "pull": "10k pull-up to 3V3" if role == "CS" else "none",
            })
    for idx, gname in enumerate(gpio_needed):
        if idx < len(mcu["gpio_pool"]):
            net_slug = re.sub(r"[^A-Z0-9]+", "_", gname.upper()).strip("_")[:12]
            pins.append({
                "mcu_pin": mcu["gpio_pool"][idx],
                "net": "BUZZER_PWM" if gname == "Buzzer & Driver" else f"GPIO_{net_slug}",
                "bus": "GPIO",
                "role": "IO",
                "bus_v": 3.3,
                "ft_5v": mcu["ft_5v"],
                "pull": "10k pull-down/up per circuit",
            })

    # 7. Size Power Tree (choose ME6211 500mA vs AMS1117 1A vs Buck based on thermal Pd)
    ldo_pd = (5.0 - 3.3) * (i_3v3_peak / 1000.0)
    if i_3v3_peak <= 220:
        reg_type, reg_name, reg_max, r_th = "LDO", "ME6211C33M5G-N (C82942, SOT-23-5, 500mA)", 500, 200
    elif ldo_pd <= 0.7:
        reg_type, reg_name, reg_max, r_th = "LDO", "AMS1117-3.3 (C6186, SOT-223, 1A)", 1000, 90
    else:
        reg_type, reg_name, reg_max, r_th = "BUCK", "3.3V Synchronous Buck (2A, >85% eff)", 2000, 60

    total_peak = i_5v_peak + (i_3v3_peak * (3.3 / (5.0 * 0.85)) if reg_type == "BUCK" else i_3v3_peak)
    # Standard PPTC hold steps (mA) ensuring >=25% headroom
    pptc_steps = [500, 750, 1000, 1500, 2000, 3000]
    pptc_hold = next((s for s in pptc_steps if s >= total_peak * 1.25), math.ceil(total_peak * 1.3 / 100) * 100)

    crystals = []
    if mcu["needs_ext_xtal"]:
        crystals.append({
            "name": "Y1",
            "freq_mhz": mcu.get("xtal_mhz", 12.0),
            "rated_cl_pf": 20.0,
            "c1_pf": 33.0,
            "c2_pf": 33.0,
            "c_stray_pf": 4.0,
            "tolerance_pf": 2.5,
        })

    friendly = project_name or f"{mcu_key} Hardware Board"
    slug = _slugify(friendly)

    return {
        "schema_version": "1.1",
        "project": {
            "friendly_name": friendly,
            "project_name": slug,
            "concept_summary": original_concept.strip(),
            "assumptions": assumptions,
            "usb_mode": "power_only" if power_only else "data",
            "eda_project_uuid": "",
        },
        "functional_blocks": blocks,
        **({"i2c_devices": i2c_devices} if i2c_devices else {}),
        "power_budget": {
            "input_source": "USB-C 5V (TYPE-C-31-M-12 C165948 + dual 5.1k CC C25905)",
            "protection": {"type": "PPTC", "hold_ma": pptc_hold, "trip_ma": pptc_hold * 2},
            "rails": [
                {
                    "net": "5V",
                    "voltage_v": 5.0,
                    "typical_ma": round(i_5v_typ, 1),
                    "peak_ma": round(i_5v_peak, 1),
                    "max_current_ma": pptc_hold,
                    "source_rail": "INPUT",
                    "regulator_type": "DIRECT",
                    "regulator": f"Direct via {pptc_hold}mA PPTC",
                },
                {
                    "net": "3V3",
                    "voltage_v": 3.3,
                    "vin_v": 5.0,
                    "typical_ma": round(i_3v3_typ, 1),
                    "peak_ma": round(i_3v3_peak, 1),
                    "max_current_ma": reg_max,
                    "source_rail": "5V",
                    "included_in_source_rail": False,
                    "regulator_type": reg_type,
                    "regulator": reg_name,
                    "r_th_ja_c_per_w": r_th,
                    "t_amb_c": 25,
                    "t_j_max_c": 125,
                },
            ],
        },
        "bus_checks": bus_checks,
        "crystals": crystals,
        "pin_allocation": {
            "mcu": mcu["model"],
            **({"supply_net": "3V3", "vbat_net": "3V3", "boot0_net": "BOOT0"} if mcu_key == "STM32F103" else {}),
            "mcu_vdd_v": mcu["vdd_v"],
            "require_system_pins": True,
            "pins": pins,
        },
        "cost_and_sourcing": {
            **({"board_quantity": int(quantity[1])} if quantity else {}),
            "target_single_board_bom_usd": target_bom,
            "actual_single_board_bom_usd": None,
            "prefer_jlc_basic_passives": True,
            "require_lcsc_id_every_part": True,
            "min_stock_multiplier": 5,
        },
        "mechanical_and_stackup": {
            "width_mm": width_mm,
            "height_mm": height_mm,
            "copper_layers": layers,
            "stackup_description": "L1 Signal / In1 GND / In2 5V / L4 Signal" if layers == 4 else f"{layers}-Layer Standard Stackup",
            **({"assembly_side": sides[0]} if sides else {}),
            "top_face_allocation": [],
            "bottom_face_allocation": [],
            "edge_connectors": [{"designator": "J1", "type": "USB-C", "edge": "top",
                                 "x_mm": usb_x, "y_mm": usb_y, "lock": True}],
            "mounting_holes": [],
        },
    }


def render_summary_md(spec: dict) -> str:
    m = spec["mechanical_and_stackup"]
    pb = spec["power_budget"]
    lines = [
        f"## Compiled Spec Summary — `{spec['project']['friendly_name']}`",
        "",
        f"- **Concept**: {spec['project']['concept_summary']}",
        f"- **Board**: `{m['width_mm']} × {m['height_mm']} mm`, `{m['copper_layers']}L` ({m['stackup_description']})",
        f"- **Target Single-Board BOM**: `<= ${spec['cost_and_sourcing']['target_single_board_bom_usd']:.2f}`",
        f"- **Protection**: `{pb['protection']['type']} {pb['protection']['hold_ma']} mA hold`",
        "",
        "### Functional Blocks",
        "",
        "| Block | Suggested Part | Starter LCSC | Interfaces |",
        "| --- | --- | --- | --- |",
    ]
    for b in spec["functional_blocks"]:
        lines.append(f"| {b['name']} | {b['part_model']} | `{b['lcsc_id'] or 'TBD'}` | {', '.join(b['interfaces'])} |")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Compile a hardware concept into a draft design_spec.json for review")
    ap.add_argument("--concept", required=True, help="One-sentence hardware product idea (Chinese or English)")
    ap.add_argument("--name", default=None, help="Optional friendly project name")
    ap.add_argument("--out", type=Path, default=None, help="Write compiled design_spec.json to path")
    ap.add_argument("--markdown", action="store_true", help="Print Markdown decomposition summary")
    ap.add_argument("--json", action="store_true", help="Print compiled JSON to stdout")
    args = ap.parse_args()

    try:
        spec = compile_spec(args.concept, project_name=args.name)
    except ValueError as error:
        if args.json:
            print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        else:
            print(error, file=sys.stderr)
        return 1
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(spec, ensure_ascii=False, indent=2))
    elif args.markdown:
        print(render_summary_md(spec))
    else:
        m = spec["mechanical_and_stackup"]
        print(
            f"Compiled spec '{spec['project']['friendly_name']}': {m['width_mm']}x{m['height_mm']}mm {m['copper_layers']}L, "
            f"MCU={spec['pin_allocation']['mcu']}, blocks={len(spec['functional_blocks'])}, "
            f"pins={len(spec['pin_allocation']['pins'])}, PPTC={spec['power_budget']['protection']['hold_ma']}mA, "
            f"targetBOM=${spec['cost_and_sourcing']['target_single_board_bom_usd']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
