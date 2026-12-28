#!/usr/bin/env python3
"""
sch_subcircuit_gen.py - Parametric schematic sub-circuit & multi-page blueprint compiler.

Auto-compiles 10 proven, 10-grid-aligned, `sch_plan_lint.py`-verified `sch_page_plan.json`
building blocks (consuming verified JLC SMT Golden Parts from `references/05-circuit-patterns.md`):
  1. `usbc_power`      USB-C + dual 5.1k CC1/CC2 + USBLC6 ESD + PPTC + 10uF + ME6211 3V3 LDO
  2. `lipo_charger`    TP4056 1S LiPo charger + JST-PH + R_prog + AO3401A/SS34 USB power-path ORing
  3. `buck_dcdc`       SY8089AAAC synchronous buck + 2.2uH inductor + 10uF/22uF + FB resistor divider
  4. `xtal_hse`        Spec-selected HSE crystal + dual load capacitors + merged GND bus
  5. `decoupling_bank` N x 100nF + 10uF bulk bank with merged Power/GND rails (1 upright flag each)
  6. `swd_reset_boot`  1x4 SWD header + RESET/BOOT tactile buttons + 10k pulls + 100nF NRST RC
  7. `i2c_pullups`     Dual I2C SCL/SDA pull-up resistors (4.7k or 2.2k) tied to 3V3/5V rail
  8. `mosfet_driver`   Low-side AO3400A NMOS buzzer/relay/motor stage + 100R gate + 10k PD + 1N4148WS flyback
  9. `rs485_can`       SP3485EN transceiver + 120R termination + SM712 TVS ESD + 100nF + 3-pin bus header
 10. `led_matrix`      Parameterized R x C homogeneous 0402 LED matrix on dedicated A3 page (`hideName: true`)
 11. `uart_usb_bridge` CH340C USB-UART bridge + dual S8050 auto-reset (DTR/RTS) + 1k TX/RX isolation + 100nF
 12. `spi_flash_sd`    W25Q64JVSSIQ 8MB SPI NOR Flash + 10k CS/WP/HOLD pull-ups + 33R SCK damping + 100nF
 13. `adc_battery_sense` Low-Iq 100k/100k VBAT voltage divider + 100nF ADC anti-alias filter cap
 14. `level_shifter`   2-ch bidirectional 3V3<->5V BSS138 MOSFET I2C/UART level shifter + 4x 10k pull-ups
 15. `status_leds_keys` Power LED + User LED (1k limiters) + hardware-debounced User Tactile Key (10k + 100nF)
 16. `oled_i2c_fpc`    0.96" I2C OLED 4-pin header (GND/3V3/SCL/SDA) + 100nF/10uF local decoupling
 17. `motor_hbridge`   DRV8833 dual H-bridge DC motor driver + VM 100nF/10uF bulk caps + 4-pin motor terminal
 18. `audio_i2s_amp`   MAX98357A Class-D I2S speaker amp + 100k SD pull-up + 100nF/10uF + 2-pin speaker header
 19. `opamp_buffer`    LMV358 rail-to-rail op-amp buffer/sensor front-end + input RC anti-alias filter + 100nF
 20. `can_transceiver` TJA1051T/3 CAN-FD transceiver + 120.8R split termination (60.4R+60.4R+4.7nF) + TVS + header
 21. `sd_card_slot`    MicroSD/TF SPI/SDIO slot (TF-01A C91145) + 4x 10k pull-ups + 100nF/10uF local decoupling
 22. `rtc_battery`     PCF8563/DS3231 I2C RTC + CR1220 backup cell + 32.768kHz XTAL + 100nF + INT pull-up
 23. `sensor_i2c_env`  SHT40/BME280 I2C precision environment sensor + 100nF decoupling + 4-pin Qwiic header
 24. `eth_rmii_phy`    LAN8720A RMII Ethernet PHY + 25MHz XTAL + 49.9R termination + 100nF/2.2uF + RJ45 header
 25. `isolated_opto_in` EL357N/PC817 24V->3V3 isolated digital input + 4.7k limit + 1N4148 reverse clamp + 10k PU
 26. `current_sense_ina` INA219/INA180 high-side current monitor + 50mOhm shunt + 100nF + I2C/ADC output
 27. `lora_rf_module`  RA-01S/SX1262 LoRa RF module + 100nF/10uF decoupling + IPEX 50R antenna connector + SPI stubs
 28. `relay_driver`    5V relay (HK4100F) + AO3400A low-side driver + 1N4148 flyback + 100R/10k + 3-pin COM/NO/NC
 29. `rotary_encoder`  EC11 mechanical rotary encoder + dual 10k pull-ups + dual 10nF RC debounce + push switch
 30. `usb_pd_sink`     CH224K USB-C PD 5V/9V/12V/20V trigger IC + VBUS 1k limit + CFG1 voltage-select R + 100nF + PG

Also provides `spec-to-plan` to compile a `design_spec.json` directly into lint-clean,
conflict-free multi-page `sch_page_plan.json` files (`P1_plan.json`, `P2_matrix_plan.json`, ...).

Usage:
  python scripts/sch_subcircuit_gen.py compose --blocks usbc_power lipo_charger buck_dcdc xtal_hse decoupling_bank swd_reset_boot i2c_pullups mosfet_driver --out P1_plan.json
  python scripts/sch_subcircuit_gen.py led-matrix --rows 8 --cols 16 --prefix L --start-ref 1 --out P2_matrix_plan.json
  python scripts/sch_subcircuit_gen.py spec-to-plan --spec design_spec.json --out-dir sch_plans/
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from draft_support.catalogue import bind_parts, catalogue

ALL_COMPOSABLE_BLOCKS = [
    "usbc_power",
    "lipo_charger",
    "buck_dcdc",
    "xtal_hse",
    "decoupling_bank",
    "swd_reset_boot",
    "i2c_pullups",
    "mosfet_driver",
    "rs485_can",
    "uart_usb_bridge",
    "spi_flash_sd",
    "adc_battery_sense",
    "level_shifter",
    "status_leds_keys",
    "oled_i2c_fpc",
    "motor_hbridge",
    "audio_i2s_amp",
    "opamp_buffer",
    "can_transceiver",
    "sd_card_slot",
    "rtc_battery",
    "sensor_i2c_env",
    "eth_rmii_phy",
    "isolated_opto_in",
    "current_sense_ina",
    "lora_rf_module",
    "relay_driver",
    "rotary_encoder",
    "usb_pd_sink",
]


def _snap10(v: float) -> int:
    return int(round(v / 10.0) * 10)


class RefCounter:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    def next(self, prefix: str) -> str:
        n = self.counts.get(prefix, 0) + 1
        self.counts[prefix] = n
        return f"{prefix}{n}"


PPTC_PARTS = {500: "C2977522", 750: "C883111"}
XTAL_PARTS = {8: "C2682774", 12: "C9002"}


def gen_usbc_power(bx: int, by: int, refs: RefCounter, *, power_only=False, hold_ma=750) -> dict:
    j_usb = refs.next("J")
    r_cc1 = refs.next("R")
    r_cc2 = refs.next("R")
    u_esd = refs.next("U") if not power_only else None
    f_pptc = refs.next("F")
    c_5v = refs.next("C")
    u_ldo = refs.next("U")
    c_3v3 = refs.next("C")

    comps = [
        {"designator": j_usb,  "lcsc": "C165948",  "x": bx + 80,  "y": by + 260, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_cc1,  "lcsc": "C25905",   "x": bx + 80,  "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_cc2,  "lcsc": "C25905",   "x": bx + 150, "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": f_pptc, "lcsc": PPTC_PARTS[hold_ma], "value": f"PPTC {hold_ma:g}mA", "x": bx + 240, "y": by + 350, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_5v,   "lcsc": "C96446",   "x": bx + 330, "y": by + 220, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_ldo,  "lcsc": "C82942",   "x": bx + 410, "y": by + 310, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_3v3,  "lcsc": "C96446",   "x": bx + 490, "y": by + 220, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "VBUS",    "from": f"{j_usb}.A4B9", "to": f"{f_pptc}.1", "route": "HV"},
        {"net": "USB_CC1", "from": f"{j_usb}.A5",   "to": f"{r_cc1}.1",  "route": "VH"},
        {"net": "USB_CC2", "from": f"{j_usb}.B5",   "to": f"{r_cc2}.1",  "route": "VH"},
        {"net": "5V",      "from": f"{f_pptc}.2",   "to": f"{u_ldo}.1",  "route": "HV"},
    ]
    buses = [
        {
            "net": "5V",
            "axis": "H",
            "fixed": by + 390,
            "taps": [f"{f_pptc}.2", f"{c_5v}.1", f"{u_ldo}.1", f"{u_ldo}.3"],
            "flag": {"type": "Power", "pos": bx + 330, "dir": 1, "stubLen": 30},
        },
        {
            "net": "3V3",
            "axis": "H",
            "fixed": by + 390,
            "taps": [f"{u_ldo}.5", f"{c_3v3}.1"],
            "flag": {"type": "Power", "pos": bx + 490, "dir": 1, "stubLen": 30},
        },
        {
            "net": "GND",
            "axis": "H",
            "fixed": by + 70,
            "taps": [f"{j_usb}.A1B12", f"{r_cc1}.2", f"{r_cc2}.2", f"{c_5v}.2", f"{u_ldo}.2", f"{c_3v3}.2"],
            "flag": {"type": "Ground", "pos": bx + 280, "dir": -1, "stubLen": 30},
        },
    ]
    if u_esd:
        comps.insert(3, {"designator": u_esd, "lcsc": "C2827654", "x": bx + 220, "y": by + 260,
                         "rotation": 0, "anchorParityX": "even10", "anchorParityY": "even10"})
        buses[-1]["taps"].insert(3, f"{u_esd}.2")
    return {
        "block": {"id": "BLK_PWR", "title": "USB-C, Protection & 3V3 LDO Power Tree", "x": bx, "y": by, "width": 540, "height": 460},
        "components": comps,
        "connections": conns,
        "buses": buses,
    }


def gen_lipo_charger(bx: int, by: int, refs: RefCounter) -> dict:
    c_in = refs.next("C")
    u_chg = refs.next("U")
    r_prog = refs.next("R")
    c_bat = refs.next("C")
    j_bat = refs.next("J")
    q_pp = refs.next("Q")
    d_pp = refs.next("D")
    r_gpd = refs.next("R")

    comps = [
        {"designator": c_in,   "lcsc": "C96446",  "x": bx + 70,  "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_chg,  "lcsc": "C16581",  "x": bx + 160, "y": by + 250, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_prog, "lcsc": "C25879",  "x": bx + 160, "y": by + 140, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_bat,  "lcsc": "C96446",  "x": bx + 260, "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": j_bat,  "lcsc": "C131337", "x": bx + 260, "y": by + 140, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": q_pp,   "lcsc": "C15127",  "x": bx + 370, "y": by + 260, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": d_pp,   "lcsc": "C8678",   "x": bx + 370, "y": by + 350, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_gpd,  "lcsc": "C25741",  "x": bx + 460, "y": by + 190, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "CHG_PROG", "from": f"{u_chg}.2", "to": f"{r_prog}.1", "route": "VH"},
    ]
    buses = [
        {
            "net": "VBUS",
            "axis": "H",
            "fixed": by + 380,
            "taps": [f"{c_in}.1", f"{u_chg}.4", f"{u_chg}.8", f"{d_pp}.1", f"{q_pp}.1", f"{r_gpd}.1"],
            "flag": {"type": "Power", "pos": bx + 120, "dir": 1, "stubLen": 30},
        },
        {
            "net": "VBAT",
            "axis": "H",
            "fixed": by + 310,
            "taps": [f"{u_chg}.5", f"{c_bat}.1", f"{j_bat}.1", f"{q_pp}.2"],
            "flag": {"type": "Power", "pos": bx + 260, "dir": 1, "stubLen": 30},
        },
        {
            "net": "VSYS",
            "axis": "H",
            "fixed": by + 380,
            "taps": [f"{d_pp}.2", f"{q_pp}.3"],
            "flag": {"type": "Power", "pos": bx + 440, "dir": 1, "stubLen": 30},
        },
        {
            "net": "GND",
            "axis": "H",
            "fixed": by + 70,
            "taps": [f"{c_in}.2", f"{u_chg}.1", f"{u_chg}.3", f"{r_prog}.2", f"{c_bat}.2", f"{j_bat}.2", f"{r_gpd}.2"],
            "flag": {"type": "Ground", "pos": bx + 260, "dir": -1, "stubLen": 30},
        },
    ]
    return {
        "block": {"id": "BLK_LIPO", "title": "TP4056 LiPo Charger & USB Power-Path", "x": bx, "y": by, "width": 520, "height": 440},
        "components": comps,
        "connections": conns,
        "buses": buses,
    }


def gen_buck_dcdc(bx: int, by: int, refs: RefCounter, vin: str = "5V", vout: str = "3V3") -> dict:
    c_in = refs.next("C")
    u_buck = refs.next("U")
    l_sw = refs.next("L")
    r_top = refs.next("R")
    r_bot = refs.next("R")
    c_out = refs.next("C")

    comps = [
        {"designator": c_in,   "lcsc": "C96446",  "x": bx + 70,  "y": by + 220, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_buck, "lcsc": "C78988",  "x": bx + 170, "y": by + 240, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": l_sw,   "lcsc": "C83423", "x": bx + 280, "y": by + 280, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_top,  "lcsc": "C25741",  "x": bx + 340, "y": by + 210, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_bot,  "lcsc": "C25768",  "x": bx + 340, "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_out,  "lcsc": "C159801", "x": bx + 420, "y": by + 220, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "BUCK_SW", "from": f"{u_buck}.3", "to": f"{l_sw}.1",  "route": "HV"},
        {"net": "BUCK_FB", "from": f"{u_buck}.5", "to": f"{r_top}.2", "route": "HV"},
        {"net": "BUCK_FB", "from": f"{r_top}.2",  "to": f"{r_bot}.1", "route": "VH"},
    ]
    buses = [
        {
            "net": vin,
            "axis": "H",
            "fixed": by + 350,
            "taps": [f"{c_in}.1", f"{u_buck}.4", f"{u_buck}.1"],
            "flag": {"type": "Power", "pos": bx + 120, "dir": 1, "stubLen": 30},
        },
        {
            "net": vout,
            "axis": "H",
            "fixed": by + 350,
            "taps": [f"{l_sw}.2", f"{r_top}.1", f"{c_out}.1"],
            "flag": {"type": "Power", "pos": bx + 380, "dir": 1, "stubLen": 30},
        },
        {
            "net": "GND",
            "axis": "H",
            "fixed": by + 70,
            "taps": [f"{c_in}.2", f"{u_buck}.2", f"{r_bot}.2", f"{c_out}.2"],
            "flag": {"type": "Ground", "pos": bx + 240, "dir": -1, "stubLen": 30},
        },
    ]
    return {
        "block": {"id": f"BLK_BUCK_{vout}", "title": f"Sync Buck DC-DC ({vin} -> {vout})", "x": bx, "y": by, "width": 480, "height": 420},
        "components": comps,
        "connections": conns,
        "buses": buses,
    }


def gen_xtal_hse(bx: int, by: int, refs: RefCounter, freq=12) -> dict:
    y1 = refs.next("Y")
    c1 = refs.next("C")
    c2 = refs.next("C")
    comps = [
        {"designator": y1, "lcsc": XTAL_PARTS[freq], "value": f"{freq:g}MHz 20pF", "x": bx + 180, "y": by + 260, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c1, "lcsc": "C1562", "x": bx + 110, "y": by + 150, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c2, "lcsc": "C1562", "x": bx + 250, "y": by + 150, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "OSC_IN",  "from": f"{y1}.1", "to": f"{c1}.1", "route": "HV"},
        {"net": "OSC_OUT", "from": f"{y1}.3", "to": f"{c2}.1", "route": "HV"},
    ]
    buses = [
        {
            "net": "GND",
            "axis": "H",
            "fixed": by + 80,
            "taps": [f"{y1}.2", f"{y1}.4", f"{c1}.2", f"{c2}.2"],
            "flag": {"type": "Ground", "pos": bx + 180, "dir": -1, "stubLen": 30},
        }
    ]
    return {
        "block": {"id": "BLK_XTAL", "title": f"{freq:g}MHz HSE Crystal & Load Caps", "x": bx, "y": by, "width": 360, "height": 360},
        "components": comps,
        "connections": conns,
        "buses": buses,
    }


def gen_decoupling_bank(bx: int, by: int, refs: RefCounter, count: int = 4, rail: str = "3V3") -> dict:
    pitch = 70
    comps = []
    top_taps = []
    bot_taps = []
    c_bulk = refs.next("C")
    comps.append({"designator": c_bulk, "lcsc": "C96446", "x": bx + 60, "y": by + 180, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"})
    top_taps.append(f"{c_bulk}.1")
    bot_taps.append(f"{c_bulk}.2")
    for i in range(count):
        c = refs.next("C")
        cx = bx + 60 + (i + 1) * pitch
        comps.append({"designator": c, "lcsc": "C307331", "x": cx, "y": by + 180, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"})
        top_taps.append(f"{c}.1")
        bot_taps.append(f"{c}.2")

    w = _snap10(120 + count * pitch)
    mid_x = _snap10(bx + w / 2)
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 270, "taps": top_taps, "flag": {"type": "Power",  "pos": mid_x, "dir": 1,  "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 90,  "taps": bot_taps, "flag": {"type": "Ground", "pos": mid_x, "dir": -1, "stubLen": 30}},
    ]
    return {
        "block": {"id": f"BLK_DEC_{rail}", "title": f"{rail} Decoupling Bank (10uF + {count}x100nF)", "x": bx, "y": by, "width": w, "height": 360},
        "components": comps,
        "connections": [],
        "buses": buses,
    }


def gen_swd_reset_boot(bx: int, by: int, refs: RefCounter, *, buttons=True) -> dict:
    j_swd = refs.next("J")
    r_rst = refs.next("R")
    c_rst = refs.next("C")
    r_boot = refs.next("R")

    def component(ref, code, x, y, rotation=0):
        return {"designator": ref, "lcsc": code, "x": bx + x, "y": by + y, "rotation": rotation,
                "anchorParityX": "even10", "anchorParityY": "even10"}

    comps = [component(j_swd, "C2691448", 80, 220), component(r_rst, "C25744", 200, 280, 90),
             component(c_rst, "C307331", 280, 160, 90), component(r_boot, "C25744", 380, 150, 90)]
    power = [f"{j_swd}.1", f"{r_rst}.1"]
    ground = [f"{j_swd}.4", f"{c_rst}.2", f"{r_boot}.2"]
    extra = {}
    if buttons:
        sw_rst, sw_boot = refs.next("SW"), refs.next("SW")
        comps.insert(2, component(sw_rst, "C692461", 200, 160))
        comps.insert(4, component(sw_boot, "C692461", 380, 260))
        power.append(f"{sw_boot}.1")
        ground.insert(1, f"{sw_rst}.4")
        conns = [
            {"net": "NRST", "from": f"{r_rst}.2", "to": f"{sw_rst}.1", "route": "VH"},
            {"net": "NRST", "from": f"{sw_rst}.1", "to": f"{c_rst}.1", "route": "HV"},
            {"net": "BOOT0", "from": f"{sw_boot}.4", "to": f"{r_boot}.1", "route": "VH"},
        ]
    else:
        # Keep the reset RC, BOOT0 strap and programming header without physical switches.
        conns = [{"net": "NRST", "from": f"{r_rst}.2", "to": f"{c_rst}.1", "route": "VH"}]
        extra["sideStubs"] = [{"comp": r_boot, "dirX": 1, "stubLen": 30, "pins": [{"pin": "1", "net": "BOOT0"}]}]
    buses = [
        {"net": "3V3", "axis": "H", "fixed": by + 350, "taps": power,
         "flag": {"type": "Power", "pos": bx + 240, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 80, "taps": ground,
         "flag": {"type": "Ground", "pos": bx + 240, "dir": -1, "stubLen": 30}},
    ]
    return {
        **extra,
        "block": {"id": "BLK_DBG", "title": "SWD Debug, NRST RC & BOOT0", "x": bx, "y": by, "width": 460, "height": 420},
        "components": comps,
        "connections": conns,
        "buses": buses,
    }


def gen_i2c_pullups(bx: int, by: int, refs: RefCounter, bus_name: str = "I2C1", rail: str = "3V3", fast_mode: bool = False) -> dict:
    lcsc = "C25879" if fast_mode else "C25900"
    val = "2.2k" if fast_mode else "4.7k"
    r_scl = refs.next("R")
    r_sda = refs.next("R")
    comps = [
        {"designator": r_scl, "lcsc": lcsc, "x": bx + 90,  "y": by + 160, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_sda, "lcsc": lcsc, "x": bx + 180, "y": by + 160, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    buses = [
        {"net": rail,             "axis": "H", "fixed": by + 240, "taps": [f"{r_scl}.1", f"{r_sda}.1"], "flag": {"type": "Power", "pos": bx + 140, "dir": 1, "stubLen": 30}},
        {"net": f"{bus_name}_SCL", "axis": "H", "fixed": by + 90,  "taps": [f"{r_scl}.2"]},
        {"net": f"{bus_name}_SDA", "axis": "H", "fixed": by + 60,  "taps": [f"{r_sda}.2"]},
    ]
    return {
        "block": {"id": f"BLK_{bus_name}", "title": f"{bus_name} Pull-Ups ({val} to {rail})", "x": bx, "y": by, "width": 270, "height": 320},
        "components": comps,
        "connections": [],
        "buses": buses,
    }


def gen_mosfet_driver(bx: int, by: int, refs: RefCounter, ctrl_net: str = "BUZZER_PWM", load_rail: str = "5V") -> dict:
    r_gate = refs.next("R")
    r_pd = refs.next("R")
    q_drv = refs.next("Q")
    d_fly = refs.next("D")
    j_load = refs.next("J")

    comps = [
        {"designator": r_gate, "lcsc": "C25076",  "x": bx + 80,  "y": by + 190, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_pd,   "lcsc": "C25744",  "x": bx + 150, "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": q_drv,  "lcsc": "C20917",  "x": bx + 220, "y": by + 190, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": d_fly,  "lcsc": "C2128",   "x": bx + 220, "y": by + 280, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": j_load, "lcsc": "C131337", "x": bx + 300, "y": by + 280, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": f"{ctrl_net}_G",   "from": f"{r_gate}.2", "to": f"{q_drv}.1",  "route": "HV"},
        {"net": f"{ctrl_net}_DRN", "from": f"{q_drv}.3",  "to": f"{d_fly}.1",  "route": "VH"},
        {"net": f"{ctrl_net}_DRN", "from": f"{d_fly}.1",  "to": f"{j_load}.2", "route": "HV"},
    ]
    buses = [
        {"net": ctrl_net,  "axis": "H", "fixed": by + 190, "taps": [f"{r_gate}.1", f"{r_pd}.1"]},
        {"net": load_rail, "axis": "H", "fixed": by + 330, "taps": [f"{d_fly}.2", f"{j_load}.1"], "flag": {"type": "Power", "pos": bx + 260, "dir": 1, "stubLen": 30}},
        {"net": "GND",     "axis": "H", "fixed": by + 70,  "taps": [f"{r_pd}.2", f"{q_drv}.2"],   "flag": {"type": "Ground", "pos": bx + 180, "dir": -1, "stubLen": 30}},
    ]
    return {
        "block": {"id": "BLK_MOSFET", "title": f"Low-Side NMOS Driver ({ctrl_net})", "x": bx, "y": by, "width": 360, "height": 380},
        "components": comps,
        "connections": conns,
        "buses": buses,
    }


def gen_rs485_can(bx: int, by: int, refs: RefCounter, bus_name: str = "RS485") -> dict:
    c_byp = refs.next("C")
    u_txrx = refs.next("U")
    r_term = refs.next("R")
    d_tvs = refs.next("D")
    j_bus = refs.next("J")

    comps = [
        {"designator": c_byp,  "lcsc": "C307331", "x": bx + 70,  "y": by + 220, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_txrx, "lcsc": "C8963",   "x": bx + 160, "y": by + 220, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_term, "lcsc": "C25079",  "x": bx + 260, "y": by + 220, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": d_tvs,  "lcsc": "C12067", "x": bx + 260, "y": by + 130, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": j_bus,  "lcsc": "C131339", "x": bx + 360, "y": by + 220, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    buses = [
        {"net": "3V3",           "axis": "H", "fixed": by + 320, "taps": [f"{c_byp}.1", f"{u_txrx}.8"], "flag": {"type": "Power", "pos": bx + 120, "dir": 1, "stubLen": 30}},
        {"net": f"{bus_name}_A", "axis": "H", "fixed": by + 260, "taps": [f"{u_txrx}.6", f"{r_term}.1", f"{d_tvs}.1", f"{j_bus}.1"]},
        {"net": f"{bus_name}_B", "axis": "H", "fixed": by + 180, "taps": [f"{u_txrx}.7", f"{r_term}.2", f"{d_tvs}.2", f"{j_bus}.2"]},
        {"net": "GND",           "axis": "H", "fixed": by + 70,  "taps": [f"{c_byp}.2", f"{u_txrx}.5", f"{d_tvs}.3", f"{j_bus}.3"], "flag": {"type": "Ground", "pos": bx + 210, "dir": -1, "stubLen": 30}},
    ]
    return {
        "block": {"id": f"BLK_{bus_name}", "title": f"{bus_name} Transceiver, 120R & TVS ESD", "x": bx, "y": by, "width": 420, "height": 380},
        "components": comps,
        "connections": [],
        "buses": buses,
    }


MCU_DEFAULT_LCSC = {
    "CH32V203": "C3001172",
    "ESP32-S3": "C2913202",
    "STM32F103": "C8734",
    "RP2040": "C2040",
}


def _resolve_mcu_info(spec: dict) -> tuple[str, str]:
    mcu_name = str(spec.get("pin_allocation", {}).get("mcu") or "MCU")
    lcsc = ""
    for fb in (spec.get("functional_blocks") or []):
        nm = str(fb.get("name") or "").upper()
        if "MCU" in nm or "CONTROL" in nm:
            lcsc = str(fb.get("lcsc_id") or "").strip().upper()
            if fb.get("part_model"):
                mcu_name = str(fb["part_model"])
            break
    if not lcsc:
        up = mcu_name.upper()
        for k, code in MCU_DEFAULT_LCSC.items():
            if k in up:
                lcsc = code
                break
    if lcsc in catalogue():
        mpn = catalogue()[lcsc]["mpn"]
        family = next((k for k, code in MCU_DEFAULT_LCSC.items() if code == lcsc), None)
        if mcu_name.strip().upper() not in {"MCU", mpn.upper(), family}:
            raise ValueError(f"MCU model {mcu_name!r} differs from {lcsc} ({mpn})")
        mcu_name = mpn
    return mcu_name, lcsc


# ST DS5319, figure 8 (LQFP48 only).
F103_PINS = {name: str(i) for i, name in enumerate((
    "VBAT PC13 PC14 PC15 PD0 PD1 NRST VSSA VDDA PA0 PA1 PA2 "
    "PA3 PA4 PA5 PA6 PA7 PB0 PB1 PB2 PB10 PB11 VSS_1 VDD_1 "
    "PB12 PB13 PB14 PB15 PA8 PA9 PA10 PA11 PA12 PA13 VSS_2 VDD_2 "
    "PA14 PA15 PB3 PB4 PB5 PB6 PB7 BOOT0 PB8 PB9 VSS_3 VDD_3"
).split(), start=1)}


def f103_pins(pa, allocated, geom):
    if pa.get("supply_net") != "3V3":
        raise ValueError("The built-in C8734 profile requires 3V3")
    assignments = {**{k: "3V3" for k in ("VDD_1", "VDD_2", "VDD_3", "VDDA")},
                   **{k: "GND" for k in ("VSS_1", "VSS_2", "VSS_3", "VSSA")}}
    for name, field in (("VBAT", "vbat_net"), ("BOOT0", "boot0_net")):
        if pa.get(field):
            assignments[name] = pa[field]
    for k, v in allocated.items():
        if k in assignments or k not in F103_PINS or k == "VBAT":
            raise ValueError(f"Reserved or unrecognized C8734 signal pin {k}")
        assignments[k] = v["net"]
    inspected = {}
    for pin in (geom or {}).get("pins", []):
        number = str(pin.get("pinNumber", ""))
        if number in inspected:
            raise ValueError(f"Duplicate C8734 symbol pin {number}")
        inspected[number] = pin
    for name, net in assignments.items():
        number = F103_PINS[name]
        symbol_pin = inspected.get(number, {})
        if geom is not None:
            label = str(symbol_pin.get("pinName") or "").upper().strip()
            prefix = re.split(r"[/ (-]", label)[0]
            aliases = {name, name.replace("_", ""), re.sub(r"_\d$", "", name)}
            if not symbol_pin or (label and label != number and prefix not in aliases):
                raise ValueError(f"C8734 pin {number} must match {name}, found {label or 'no pin'}")
        yield number, net, symbol_pin


def gen_mcu_block(bx: int, by: int, refs: RefCounter, spec: dict, parts_geom: dict | None = None) -> dict:
    """Auto-compile the MCU block with sideStubs, staircases, power/GND buses, and NoConnects."""
    mcu_name, lcsc = _resolve_mcu_info(spec)
    if not lcsc:
        raise ValueError(f"No LCSC part supplied for MCU {mcu_name!r}")
    u_mcu = refs.next("U")

    # Look up real symbol geometry if provided
    geom = None
    if parts_geom:
        for p in (parts_geom.get("parts") or []):
            if str(p.get("lcsc") or "").upper() == lcsc:
                geom = p
                break

    px = (geom or {}).get("anchorParityX", "even10")
    py = (geom or {}).get("anchorParityY", "even10")
    cx = _snap10(bx + 260) + (5 if px == "odd5" else 0)
    cy = _snap10(by + 230) + (5 if py == "odd5" else 0)

    comps = [{
        "designator": u_mcu,
        "lcsc": lcsc,
        "x": cx,
        "y": cy,
        "rotation": 0,
        "anchorParityX": px,
        "anchorParityY": py,
    }]

    alloc_pins = (spec.get("pin_allocation") or {}).get("pins") or []
    alloc_by_key: dict[str, dict] = {}
    for ap in alloc_pins:
        k = str(ap.get("mcu_pin") or "").strip().upper()
        if k:
            alloc_by_key[k] = ap

    side_left: list[dict] = []
    side_right: list[dict] = []
    stair_top: list[dict] = []
    stair_bot: list[dict] = []
    vdd_taps: list[str] = []
    gnd_taps: list[str] = []
    no_connects: list[str] = []

    pa = spec.get("pin_allocation") or {}
    if lcsc == "C8734" and mcu_name.upper() == "STM32F103C8T6" and pa.get("supply_net"):
        for number, net, pin in f103_pins(pa, alloc_by_key, geom):
            if net in ("3V3", "GND"):
                (vdd_taps if net == "3V3" else gnd_taps).append(f"{u_mcu}.{number}")
            else:
                dx, dy = float(pin.get("dx", 0)), float(pin.get("dy", 0))
                if abs(dy) > abs(dx):
                    group = stair_top if dy > 0 else stair_bot
                else:
                    group = side_left if dx < 0 or (not dx and int(number) <= 24) else side_right
                group.append({"pin": number, "net": net})
    elif geom and geom.get("pins"):
        for gp in geom["pins"]:
            pnum = str(gp.get("pinNumber") or "").strip()
            pname = str(gp.get("pinName") or "").strip()
            pnum_u = pnum.upper()
            pname_u = pname.upper()
            dx = float(gp.get("dx", 0))
            dy = float(gp.get("dy", 0))

            # Classify power/GND pins first
            if re.match(r"^(GND|VSS|AGND|DGND|EP|EPAD)\d*$", pname_u):
                gnd_taps.append(f"{u_mcu}.{pnum or pname}")
                continue
            if re.match(r"^(VDD|VDDA|VCC|3V3|3\.3V|VBAT)\d*$", pname_u):
                vdd_taps.append(f"{u_mcu}.{pnum or pname}")
                continue

            matched = alloc_by_key.get(pname_u) or alloc_by_key.get(pnum_u)
            if not matched:
                # Try prefix match (e.g. "PA11/USBDM" matches "PA11")
                for ak, av in alloc_by_key.items():
                    if pname_u.startswith(ak + "/") or pname_u.startswith(ak + "_"):
                        matched = av
                        break

            if matched:
                entry = {"pin": pnum or pname, "net": str(matched.get("net") or "")}
                if abs(dx) >= abs(dy):
                    (side_left if dx < 0 else side_right).append(entry)
                else:
                    (stair_top if dy > 0 else stair_bot).append(entry)
            else:
                if pnum or pname:
                    no_connects.append(f"{u_mcu}.{pnum or pname}")
    else:
        # Offline spec-driven fanout: group system/clock/USB/SWD on left, peripheral buses on right
        for ap in alloc_pins:
            mp = str(ap.get("mcu_pin") or "").strip()
            net = str(ap.get("net") or "").strip()
            bus = str(ap.get("bus") or "").upper()
            if not mp or not net:
                continue
            entry = {"pin": mp, "net": net}
            if bus in ("SYS", "XTAL", "USB", "SWD", "POWER"):
                side_left.append(entry)
            else:
                side_right.append(entry)

    side_stubs = []
    if side_left:
        side_stubs.append({"comp": u_mcu, "dirX": -1, "stubLen": 70, "pins": side_left})
    if side_right:
        side_stubs.append({"comp": u_mcu, "dirX": 1, "stubLen": 70, "pins": side_right})

    staircases = []
    if stair_top:
        staircases.append({"comp": u_mcu, "dirY": 1, "dirX": 1, "startOffset": 20, "pitchY": 20, "stubLenX": 70, "pins": stair_top})
    if stair_bot:
        staircases.append({"comp": u_mcu, "dirY": -1, "dirX": 1, "startOffset": 20, "pitchY": 20, "stubLenX": 70, "pins": stair_bot})

    buses = []
    if vdd_taps:
        buses.append({"net": "3V3", "axis": "H", "fixed": by + 390, "taps": vdd_taps, "flag": {"type": "Power", "pos": bx + 260, "dir": 1, "stubLen": 30}})
    if gnd_taps:
        buses.append({"net": "GND", "axis": "H", "fixed": by + 70, "taps": gnd_taps, "flag": {"type": "Ground", "pos": bx + 260, "dir": -1, "stubLen": 30}})

    return {
        "block": {"id": "BLK_MCU", "title": f"MCU Core & Auto-Fanout ({mcu_name})", "x": bx, "y": by, "width": 520, "height": 460},
        "components": comps,
        "connections": [],
        "buses": buses,
        "sideStubs": side_stubs,
        "staircases": staircases,
        "noConnects": no_connects,
    }


def gen_led_matrix_page(rows: int, cols: int, prefix: str, start_ref: int, page_name: str, lcsc: str) -> dict:
    """Generate a full A3 homogeneous R x C LED matrix page with hideName=true and unified row/col buses."""
    pitch_x = 80
    pitch_y = 100
    x0 = 140
    y_top = 1010
    comps = []
    row_taps: dict[int, list[str]] = {r: [] for r in range(rows)}
    col_taps: dict[int, list[str]] = {c: [] for c in range(cols)}

    idx = start_ref
    for r in range(rows):
        cy = y_top - r * pitch_y
        for c in range(cols):
            cx = x0 + c * pitch_x
            des = f"D{idx}"
            idx += 1
            comps.append({
                "designator": des,
                "lcsc": lcsc,
                "x": cx,
                "y": cy,
                "rotation": 0,
                "hideName": True,
                "anchorParityX": "even10",
                "anchorParityY": "even10",
            })
            row_taps[r].append(f"{des}.1")
            col_taps[c].append(f"{des}.2")

    buses = []
    for r in range(rows):
        buses.append({"net": f"{prefix}_COM{r}", "axis": "H", "fixed": y_top - r * pitch_y - 30, "taps": row_taps[r]})
    for c in range(cols):
        buses.append({"net": f"{prefix}_ROW{c}", "axis": "V", "fixed": x0 + c * pitch_x + 30, "taps": col_taps[c]})

    return {
        "schema_version": "1.0",
        "pageName": page_name,
        "sheetSize": "A3",
        "blocks": [
            {
                "id": f"MAT_{prefix}",
                "title": f"{rows}x{cols} LED Matrix ({prefix}, D{start_ref}..D{idx - 1})",
                "x": 40,
                "y": 190,
                "width": 1570,
                "height": 930,
            }
        ],
        "components": bind_parts(comps),
        "connections": [],
        "buses": buses,
        "staircases": [],
        "noConnects": [],
    }


def gen_uart_usb_bridge(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """CH340C USB-to-UART bridge + dual S8050 DTR/RTS auto-reset + TX/RX 1k isolation."""
    u_ch = refs.next("U")
    c_dec = refs.next("C")
    r_tx = refs.next("R")
    r_rx = refs.next("R")
    q_en = refs.next("Q")
    q_io0 = refs.next("Q")
    r_b1 = refs.next("R")
    r_b2 = refs.next("R")
    comps = [
        {"designator": u_ch,  "lcsc": "C84681",  "x": bx + 140, "y": by + 240, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_dec, "lcsc": "C307331", "x": bx + 70,  "y": by + 150, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_tx,  "lcsc": "C21190",  "x": bx + 260, "y": by + 310, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_rx,  "lcsc": "C21190",  "x": bx + 260, "y": by + 250, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_b1,  "lcsc": "C25744",  "x": bx + 260, "y": by + 180, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_b2,  "lcsc": "C25744",  "x": bx + 260, "y": by + 120, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": q_en,  "lcsc": "C2146",   "x": bx + 370, "y": by + 180, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": q_io0, "lcsc": "C2146",   "x": bx + 370, "y": by + 110, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "CH_TXD",  "from": f"{u_ch}.2",  "to": f"{r_tx}.1",  "route": "HV"},
        {"net": "CH_RXD",  "from": f"{u_ch}.3",  "to": f"{r_rx}.1",  "route": "HV"},
        {"net": "CH_DTR",  "from": f"{u_ch}.13", "to": f"{r_b1}.1",  "route": "HV"},
        {"net": "CH_RTS",  "from": f"{u_ch}.14", "to": f"{r_b2}.1",  "route": "HV"},
        {"net": "DTR_B",   "from": f"{r_b1}.2",  "to": f"{q_en}.1",  "route": "HV"},
        {"net": "RTS_B",   "from": f"{r_b2}.2",  "to": f"{q_io0}.1", "route": "HV"},
        {"net": "CH_RTS",  "from": f"{q_en}.2",  "to": f"{r_b2}.1",  "route": "VH"},
        {"net": "CH_DTR",  "from": f"{q_io0}.2", "to": f"{r_b1}.1",  "route": "VH"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 370, "taps": [f"{u_ch}.16", f"{u_ch}.4", f"{c_dec}.1"], "flag": {"type": "Power", "pos": bx + 140, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 60,  "taps": [f"{u_ch}.1", f"{c_dec}.2"], "flag": {"type": "Ground", "pos": bx + 140, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": u_ch,  "side": "left",  "stubLen": 30, "pins": [{"pin": "5", "net": "USB_DP"}, {"pin": "6", "net": "USB_DM"}]},
        {"comp": r_tx,  "side": "right", "stubLen": 30, "pins": [{"pin": "2", "net": "UART_RX"}]},
        {"comp": r_rx,  "side": "right", "stubLen": 30, "pins": [{"pin": "2", "net": "UART_TX"}]},
        {"comp": q_en,  "side": "right", "stubLen": 30, "pins": [{"pin": "3", "net": "NRST"}]},
        {"comp": q_io0, "side": "right", "stubLen": 30, "pins": [{"pin": "3", "net": "BOOT0"}]},
    ]
    return {
        "block": {"id": "UART_USB", "title": "USB-UART Bridge & Auto-Reset (CH340C)", "x": bx, "y": by, "width": 460, "height": 420},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_spi_flash_sd(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """W25Q64JVSSIQ 8MB SPI NOR Flash + 10k CS/WP/HOLD pull-ups + 33R SCK damping + 100nF."""
    u_fl = refs.next("U")
    c_fl = refs.next("C")
    r_cs = refs.next("R")
    r_sck = refs.next("R")
    comps = [
        {"designator": u_fl,  "lcsc": "C179171", "x": bx + 200, "y": by + 200, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_fl,  "lcsc": "C307331", "x": bx + 310, "y": by + 200, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_cs,  "lcsc": "C25744",  "x": bx + 110, "y": by + 280, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_sck, "lcsc": "C25105",  "x": bx + 90,  "y": by + 160, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "FLASH_CS",  "from": f"{u_fl}.1",  "to": f"{r_cs}.2",  "route": "HV"},
        {"net": "FLASH_SCK", "from": f"{r_sck}.2", "to": f"{u_fl}.6",  "route": "HV"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 330, "taps": [f"{u_fl}.8", f"{u_fl}.3", f"{u_fl}.7", f"{c_fl}.1", f"{r_cs}.1"], "flag": {"type": "Power", "pos": bx + 200, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 70,  "taps": [f"{u_fl}.4", f"{c_fl}.2"], "flag": {"type": "Ground", "pos": bx + 200, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": r_sck, "side": "left", "stubLen": 30, "pins": [{"pin": "1", "net": "SPI1_SCK"}]},
        {"comp": u_fl,  "side": "left", "stubLen": 30, "pins": [{"pin": "5", "net": "SPI1_MOSI"}, {"pin": "2", "net": "SPI1_MISO"}]},
    ]
    return {
        "block": {"id": "SPI_FLASH", "title": "SPI NOR Flash 8MB (W25Q64 + 33R SCK)", "x": bx, "y": by, "width": 380, "height": 380},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_adc_battery_sense(bx: int, by: int, refs: RefCounter) -> dict:
    """Low-Iq 100k/100k VBAT voltage divider + 100nF ADC sample-and-hold filter cap."""
    r_top = refs.next("R")
    r_bot = refs.next("R")
    c_filt = refs.next("C")
    comps = [
        {"designator": r_top,  "lcsc": "C25741",  "x": bx + 100, "y": by + 230, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_bot,  "lcsc": "C25741",  "x": bx + 100, "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_filt, "lcsc": "C307331", "x": bx + 190, "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "VBAT_ADC", "from": f"{r_top}.2", "to": f"{r_bot}.1",  "route": "VH"},
        {"net": "VBAT_ADC", "from": f"{r_bot}.1", "to": f"{c_filt}.1", "route": "HV"},
    ]
    buses = [
        {"net": "VBAT", "axis": "H", "fixed": by + 290, "taps": [f"{r_top}.1"], "flag": {"type": "Power", "pos": bx + 100, "dir": 1, "stubLen": 30}},
        {"net": "GND",  "axis": "H", "fixed": by + 60,  "taps": [f"{r_bot}.2", f"{c_filt}.2"], "flag": {"type": "Ground", "pos": bx + 140, "dir": -1, "stubLen": 30}},
    ]
    return {
        "block": {"id": "ADC_SENSE", "title": "VBAT ADC Sense Divider (100k/100k + 100nF)", "x": bx, "y": by, "width": 270, "height": 340},
        "components": comps,
        "connections": conns,
        "buses": buses,
    }


def gen_level_shifter(bx: int, by: int, refs: RefCounter) -> dict:
    """2-channel bidirectional 3V3 <-> 5V BSS138 MOSFET I2C/UART level shifter."""
    q1 = refs.next("Q")
    q2 = refs.next("Q")
    r_l1 = refs.next("R")
    r_h1 = refs.next("R")
    r_l2 = refs.next("R")
    r_h2 = refs.next("R")
    comps = [
        {"designator": r_l1, "lcsc": "C25744", "x": bx + 90,  "y": by + 260, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": q1,   "lcsc": "C52895",  "x": bx + 180, "y": by + 260, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_h1, "lcsc": "C25744", "x": bx + 280, "y": by + 260, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_l2, "lcsc": "C25744", "x": bx + 90,  "y": by + 140, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": q2,   "lcsc": "C52895",  "x": bx + 180, "y": by + 140, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_h2, "lcsc": "C25744", "x": bx + 280, "y": by + 140, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "LS_LV1", "from": f"{r_l1}.2", "to": f"{q1}.2", "route": "HV"},
        {"net": "LS_HV1", "from": f"{q1}.3",   "to": f"{r_h1}.2", "route": "HV"},
        {"net": "LS_LV2", "from": f"{r_l2}.2", "to": f"{q2}.2", "route": "HV"},
        {"net": "LS_HV2", "from": f"{q2}.3",   "to": f"{r_h2}.2", "route": "HV"},
    ]
    buses = [
        {"net": "3V3", "axis": "H", "fixed": by + 330, "taps": [f"{r_l1}.1", f"{r_l2}.1", f"{q1}.1", f"{q2}.1"], "flag": {"type": "Power", "pos": bx + 120, "dir": 1, "stubLen": 30}},
        {"net": "5V",  "axis": "H", "fixed": by + 330, "taps": [f"{r_h1}.1", f"{r_h2}.1"], "flag": {"type": "Power", "pos": bx + 280, "dir": 1, "stubLen": 30}},
    ]
    return {
        "block": {"id": "LVL_SHIFT", "title": "2-Ch 3V3<->5V BSS138 Level Shifter", "x": bx, "y": by, "width": 360, "height": 380},
        "components": comps,
        "connections": conns,
        "buses": buses,
    }


def gen_status_leds_keys(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """Power LED + User Status LED (1k limiters) + hardware-debounced User Tactile Key."""
    r_pwr = refs.next("R")
    d_pwr = refs.next("D")
    r_usr = refs.next("R")
    d_usr = refs.next("D")
    sw_usr = refs.next("SW")
    r_pu = refs.next("R")
    c_deb = refs.next("C")
    comps = [
        {"designator": r_pwr,  "lcsc": "C21190",  "x": bx + 70,  "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": d_pwr,  "lcsc": "C72043",  "x": bx + 70,  "y": by + 150, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_usr,  "lcsc": "C21190",  "x": bx + 150, "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": d_usr,  "lcsc": "C72041",  "x": bx + 150, "y": by + 150, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_pu,   "lcsc": "C25744",  "x": bx + 250, "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": sw_usr, "lcsc": "C318884", "x": bx + 250, "y": by + 140, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_deb,  "lcsc": "C307331", "x": bx + 330, "y": by + 140, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "PWR_LED_A", "from": f"{r_pwr}.2", "to": f"{d_pwr}.1", "route": "VH"},
        {"net": "USR_LED_A", "from": f"{r_usr}.2", "to": f"{d_usr}.1", "route": "VH"},
        {"net": "USER_KEY",  "from": f"{r_pu}.2",  "to": f"{sw_usr}.1", "route": "VH"},
        {"net": "USER_KEY",  "from": f"{sw_usr}.1", "to": f"{c_deb}.1", "route": "HV"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 310, "taps": [f"{r_pwr}.1", f"{r_pu}.1"], "flag": {"type": "Power", "pos": bx + 160, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 70,  "taps": [f"{d_pwr}.2", f"{d_usr}.2", f"{sw_usr}.2", f"{c_deb}.2"], "flag": {"type": "Ground", "pos": bx + 200, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": r_usr, "side": "left", "stubLen": 30, "pins": [{"pin": "1", "net": "STATUS_LED"}]},
    ]
    return {
        "block": {"id": "UI_LED_KEY", "title": "Status LEDs & Debounced User Key", "x": bx, "y": by, "width": 400, "height": 360},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_oled_i2c_fpc(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """0.96-inch I2C OLED 4-pin header + 100nF/10uF local decoupling."""
    j_oled = refs.next("J")
    c_hf = refs.next("C")
    c_blk = refs.next("C")
    comps = [
        {"designator": j_oled, "lcsc": "C124378", "x": bx + 110, "y": by + 180, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_hf,   "lcsc": "C307331", "x": bx + 190, "y": by + 180, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_blk,  "lcsc": "C96446",  "x": bx + 260, "y": by + 180, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 270, "taps": [f"{j_oled}.2", f"{c_hf}.1", f"{c_blk}.1"], "flag": {"type": "Power", "pos": bx + 190, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 70,  "taps": [f"{j_oled}.1", f"{c_hf}.2", f"{c_blk}.2"], "flag": {"type": "Ground", "pos": bx + 190, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": j_oled, "side": "left", "stubLen": 30, "pins": [{"pin": "3", "net": "I2C1_SCL"}, {"pin": "4", "net": "I2C1_SDA"}]},
    ]
    return {
        "block": {"id": "OLED_I2C", "title": "I2C OLED Display Header (GND/3V3/SCL/SDA)", "x": bx, "y": by, "width": 320, "height": 340},
        "components": comps,
        "connections": [],
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_motor_hbridge(bx: int, by: int, refs: RefCounter) -> dict:
    """DRV8833 dual H-bridge DC motor driver + VM decoupling + 4-pin motor terminal."""
    u_drv = refs.next("U")
    c_vm1 = refs.next("C")
    c_vm2 = refs.next("C")
    r_slp = refs.next("R")
    j_mot = refs.next("J")
    comps = [
        {"designator": c_vm1, "lcsc": "C307331", "x": bx + 70,  "y": by + 220, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_vm2, "lcsc": "C96446",  "x": bx + 140, "y": by + 220, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_slp, "lcsc": "C25744",  "x": bx + 140, "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_drv, "lcsc": "C50506",  "x": bx + 250, "y": by + 210, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": j_mot, "lcsc": "C124378", "x": bx + 380, "y": by + 210, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "DRV_NSLEEP", "from": f"{r_slp}.2", "to": f"{u_drv}.1",  "route": "HV"},
        {"net": "MOT_A1",     "from": f"{u_drv}.2", "to": f"{j_mot}.1",  "route": "HV"},
        {"net": "MOT_A2",     "from": f"{u_drv}.4", "to": f"{j_mot}.2",  "route": "HV"},
        {"net": "MOT_B1",     "from": f"{u_drv}.7", "to": f"{j_mot}.3",  "route": "HV"},
        {"net": "MOT_B2",     "from": f"{u_drv}.5", "to": f"{j_mot}.4",  "route": "HV"},
    ]
    buses = [
        {"net": "5V",  "axis": "H", "fixed": by + 330, "taps": [f"{c_vm1}.1", f"{c_vm2}.1", f"{r_slp}.1", f"{u_drv}.12"], "flag": {"type": "Power", "pos": bx + 200, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 60,  "taps": [f"{c_vm1}.2", f"{c_vm2}.2", f"{u_drv}.13", f"{u_drv}.17"], "flag": {"type": "Ground", "pos": bx + 200, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": u_drv, "side": "left", "stubLen": 30, "pins": [{"pin": "16", "net": "MOT_AIN1"}, {"pin": "15", "net": "MOT_AIN2"}, {"pin": "9", "net": "MOT_BIN1"}, {"pin": "10", "net": "MOT_BIN2"}]},
    ]
    return {
        "block": {"id": "MOTOR_DRV", "title": "Dual H-Bridge Motor Driver (DRV8833)", "x": bx, "y": by, "width": 440, "height": 390},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_audio_i2s_amp(bx: int, by: int, refs: RefCounter, rail: str = "5V") -> dict:
    """MAX98357A Class-D I2S Audio Amplifier + 100k SD pull-up + decoupling + speaker terminal."""
    u_amp = refs.next("U")
    c_hf = refs.next("C")
    c_blk = refs.next("C")
    r_sd = refs.next("R")
    j_spk = refs.next("J")
    comps = [
        {"designator": c_hf,  "lcsc": "C307331", "x": bx + 70,  "y": by + 210, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_blk, "lcsc": "C96446",  "x": bx + 140, "y": by + 210, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_sd,  "lcsc": "C25741",  "x": bx + 140, "y": by + 120, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_amp, "lcsc": "C910544", "x": bx + 250, "y": by + 200, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": j_spk, "lcsc": "C131337", "x": bx + 360, "y": by + 200, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "AMP_SD", "from": f"{r_sd}.2",  "to": f"{u_amp}.4", "route": "HV"},
        {"net": "SPK_P",  "from": f"{u_amp}.9", "to": f"{j_spk}.1", "route": "HV"},
        {"net": "SPK_N",  "from": f"{u_amp}.10","to": f"{j_spk}.2", "route": "HV"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 320, "taps": [f"{c_hf}.1", f"{c_blk}.1", f"{r_sd}.1", f"{u_amp}.7", f"{u_amp}.8"], "flag": {"type": "Power", "pos": bx + 200, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 60,  "taps": [f"{c_hf}.2", f"{c_blk}.2", f"{u_amp}.3", f"{u_amp}.11", f"{u_amp}.15", f"{u_amp}.17"], "flag": {"type": "Ground", "pos": bx + 200, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": u_amp, "side": "left", "stubLen": 30, "pins": [{"pin": "1", "net": "I2S_DIN"}, {"pin": "16", "net": "I2S_BCLK"}, {"pin": "14", "net": "I2S_LRCLK"}]},
    ]
    return {
        "block": {"id": "AUDIO_I2S", "title": "I2S Class-D Audio Amp (MAX98357A)", "x": bx, "y": by, "width": 420, "height": 380},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_opamp_buffer(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """LMV358 rail-to-rail op-amp unity-gain buffer + input RC anti-alias filter + decoupling."""
    r_in = refs.next("R")
    c_in = refs.next("C")
    u_op = refs.next("U")
    c_dec = refs.next("C")
    comps = [
        {"designator": r_in,  "lcsc": "C25744",  "x": bx + 80,  "y": by + 200, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_in,  "lcsc": "C307331", "x": bx + 150, "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_op,  "lcsc": "C63813",   "x": bx + 240, "y": by + 200, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_dec, "lcsc": "C307331", "x": bx + 320, "y": by + 140, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "ANA_FILT", "from": f"{r_in}.2", "to": f"{u_op}.3", "route": "HV"},
        {"net": "ANA_FILT", "from": f"{r_in}.2", "to": f"{c_in}.1", "route": "VH"},
        {"net": "ANA_BUF",  "from": f"{u_op}.1", "to": f"{u_op}.2", "route": "VH"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 300, "taps": [f"{u_op}.8", f"{c_dec}.1"], "flag": {"type": "Power", "pos": bx + 240, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 60,  "taps": [f"{c_in}.2", f"{u_op}.4", f"{c_dec}.2"], "flag": {"type": "Ground", "pos": bx + 200, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": r_in, "side": "left",  "stubLen": 30, "pins": [{"pin": "1", "net": "SENSOR_RAW"}]},
        {"comp": u_op, "side": "right", "stubLen": 30, "pins": [{"pin": "1", "net": "ANA_BUF"}]},
    ]
    return {
        "block": {"id": "OPAMP_BUF", "title": "Rail-to-Rail Op-Amp Buffer (LMV358 + RC)", "x": bx, "y": by, "width": 380, "height": 360},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_can_transceiver(bx: int, by: int, refs: RefCounter, rail: str = "5V") -> dict:
    """TJA1051T/3 CAN-FD transceiver + 120.8R split termination (60.4R+60.4R+4.7nF) + TVS + 2-pin CAN header."""
    u_can = refs.next("U")
    c_dec = refs.next("C")
    r_t1 = refs.next("R")
    r_t2 = refs.next("R")
    c_sp = refs.next("C")
    d_tvs = refs.next("D")
    j_can = refs.next("J")
    comps = [
        {"designator": c_dec, "lcsc": "C307331", "x": bx + 70,  "y": by + 180, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_can, "lcsc": "C38695",  "x": bx + 160, "y": by + 220, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_t1,  "lcsc": "C60310",  "x": bx + 260, "y": by + 270, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_t2,  "lcsc": "C60310",  "x": bx + 260, "y": by + 160, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_sp,  "lcsc": "C1538",   "x": bx + 330, "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": d_tvs, "lcsc": "C15771", "x": bx + 330, "y": by + 250, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": j_can, "lcsc": "C131337", "x": bx + 410, "y": by + 220, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "CAN_H",     "from": f"{u_can}.7", "to": f"{r_t1}.1",  "route": "HV"},
        {"net": "CAN_H",     "from": f"{r_t1}.1",  "to": f"{d_tvs}.1", "route": "HV"},
        {"net": "CAN_H",     "from": f"{d_tvs}.1", "to": f"{j_can}.1", "route": "HV"},
        {"net": "CAN_L",     "from": f"{u_can}.6", "to": f"{r_t2}.2",  "route": "HV"},
        {"net": "CAN_L",     "from": f"{r_t2}.2",  "to": f"{d_tvs}.2", "route": "HV"},
        {"net": "CAN_L",     "from": f"{d_tvs}.2", "to": f"{j_can}.2", "route": "HV"},
        {"net": "CAN_SPLIT", "from": f"{r_t1}.2",  "to": f"{r_t2}.1",  "route": "VH"},
        {"net": "CAN_SPLIT", "from": f"{r_t2}.1",  "to": f"{c_sp}.1",  "route": "HV"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 330, "taps": [f"{c_dec}.1", f"{u_can}.3"], "flag": {"type": "Power", "pos": bx + 140, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 60,  "taps": [f"{c_dec}.2", f"{u_can}.2", f"{u_can}.8", f"{c_sp}.2", f"{d_tvs}.3"], "flag": {"type": "Ground", "pos": bx + 200, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": u_can, "side": "left", "stubLen": 30, "pins": [{"pin": "1", "net": "CAN_TX"}, {"pin": "4", "net": "CAN_RX"}]},
    ]
    return {
        "block": {"id": "CAN_BUS", "title": "CAN-FD Transceiver & Split Term (TJA1051T)", "x": bx, "y": by, "width": 460, "height": 390},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_sd_card_slot(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """MicroSD/TF card socket (TF-01A C91145) + 4x 10k SPI pull-ups + 100nF/10uF decoupling."""
    j_sd = refs.next("J")
    r_cs = refs.next("R")
    r_di = refs.next("R")
    r_do = refs.next("R")
    r_cd = refs.next("R")
    c_hf = refs.next("C")
    c_blk = refs.next("C")
    comps = [
        {"designator": c_hf,  "lcsc": "C307331", "x": bx + 70,  "y": by + 180, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_blk, "lcsc": "C96446",  "x": bx + 130, "y": by + 180, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_cs,  "lcsc": "C25744",  "x": bx + 190, "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_di,  "lcsc": "C25744",  "x": bx + 240, "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_do,  "lcsc": "C25744",  "x": bx + 290, "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_cd,  "lcsc": "C25744",  "x": bx + 340, "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": j_sd,  "lcsc": "C91145",  "x": bx + 390, "y": by + 150, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "SD_CS",   "from": f"{r_cs}.2", "to": f"{j_sd}.2", "route": "VH"},
        {"net": "SD_MOSI", "from": f"{r_di}.2", "to": f"{j_sd}.3", "route": "VH"},
        {"net": "SD_MISO", "from": f"{r_do}.2", "to": f"{j_sd}.7", "route": "VH"},
        {"net": "SD_CD",   "from": f"{r_cd}.2", "to": f"{j_sd}.9", "route": "VH"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 320, "taps": [f"{c_hf}.1", f"{c_blk}.1", f"{r_cs}.1", f"{r_di}.1", f"{r_do}.1", f"{r_cd}.1", f"{j_sd}.4"], "flag": {"type": "Power", "pos": bx + 210, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 60,  "taps": [f"{c_hf}.2", f"{c_blk}.2", f"{j_sd}.6"], "flag": {"type": "Ground", "pos": bx + 210, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": j_sd, "side": "left", "stubLen": 30, "pins": [{"pin": "5", "net": "SD_SCK"}]},
    ]
    return {
        "block": {"id": "SD_CARD", "title": "MicroSD / TF SPI Card Slot (TF-01A)", "x": bx, "y": by, "width": 460, "height": 380},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_rtc_battery(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """I2C RTC (PCF8563 C7440) + 32.768kHz XTAL + CR1220 coin-cell backup + 100nF + INT pull-up."""
    u_rtc = refs.next("U")
    y_rtc = refs.next("Y")
    bt_rtc = refs.next("BT")
    c_dec = refs.next("C")
    r_int = refs.next("R")
    comps = [
        {"designator": bt_rtc, "lcsc": "C964721",  "x": bx + 80,  "y": by + 200, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": y_rtc,  "lcsc": "C32346",  "x": bx + 150, "y": by + 130, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_dec,  "lcsc": "C307331", "x": bx + 150, "y": by + 240, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_rtc,  "lcsc": "C7440",   "x": bx + 260, "y": by + 200, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_int,  "lcsc": "C25744",  "x": bx + 350, "y": by + 240, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "RTC_X1",   "from": f"{y_rtc}.1",  "to": f"{u_rtc}.1", "route": "HV"},
        {"net": "RTC_X2",   "from": f"{y_rtc}.2",  "to": f"{u_rtc}.2", "route": "HV"},
        {"net": "RTC_INT",  "from": f"{r_int}.2",  "to": f"{u_rtc}.3", "route": "VH"},
        {"net": "VBAT_RTC", "from": f"{bt_rtc}.1", "to": f"{u_rtc}.8", "route": "HV"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 320, "taps": [f"{c_dec}.1", f"{r_int}.1"], "flag": {"type": "Power", "pos": bx + 220, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 60,  "taps": [f"{bt_rtc}.2", f"{c_dec}.2", f"{u_rtc}.4"], "flag": {"type": "Ground", "pos": bx + 220, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": u_rtc, "side": "right", "stubLen": 30, "pins": [{"pin": "5", "net": "I2C1_SDA"}, {"pin": "6", "net": "I2C1_SCL"}]},
    ]
    return {
        "block": {"id": "RTC_BACKUP", "title": "I2C Real-Time Clock & CR1220 Backup", "x": bx, "y": by, "width": 420, "height": 380},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_sensor_i2c_env(bx: int, by: int, refs: RefCounter, rail: str = "3V3", *, with_header=True) -> dict:
    """SHT40-AD1B-R2 (C2909890), local decoupling and four-pin header."""
    u_sen = refs.next("U")
    c_dec = refs.next("C")
    comps = [
        {"designator": c_dec, "lcsc": "C307331", "x": bx + 80,  "y": by + 180, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_sen, "lcsc": "C2909890","x": bx + 180, "y": by + 190, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 290, "taps": [f"{c_dec}.1", f"{u_sen}.3"], "flag": {"type": "Power", "pos": bx + 180, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 70,  "taps": [f"{c_dec}.2", f"{u_sen}.4"], "flag": {"type": "Ground", "pos": bx + 180, "dir": -1, "stubLen": 30}},
    ]
    block = {"id": "I2C_ENV_SENSOR", "title": "I2C Temp/Humidity Sensor", "x": bx, "y": by, "width": 360, "height": 350}
    part = {"block": block, "components": comps, "connections": [], "buses": buses}
    if with_header:
        j_qwc = refs.next("J")
        block["title"] += " & Qwiic Port"
        comps.append({"designator": j_qwc, "lcsc": "C160404", "x": bx + 300, "y": by + 190,
                      "rotation": 0, "anchorParityX": "even10", "anchorParityY": "even10"})
        buses[0]["taps"].append(f"{j_qwc}.2")
        buses[1]["taps"].append(f"{j_qwc}.1")
        part["connections"] = [
            {"net": "I2C1_SDA", "from": f"{u_sen}.1", "to": f"{j_qwc}.3", "route": "HV"},
            {"net": "I2C1_SCL", "from": f"{u_sen}.2", "to": f"{j_qwc}.4", "route": "HV"},
        ]
    else:
        part["sideStubs"] = [{"comp": u_sen, "dirX": 1, "stubLen": 40, "pins": [
            {"pin": "1", "net": "I2C1_SDA"}, {"pin": "2", "net": "I2C1_SCL"}]}]
    return part


def gen_eth_rmii_phy(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """LAN8720A RMII Ethernet PHY + 25MHz XTAL + 49.9R term resistors + 100nF/2.2uF + RJ45 header."""
    u_phy = refs.next("U")
    y_25m = refs.next("Y")
    c_dec = refs.next("C")
    r_txp = refs.next("R")
    r_txn = refs.next("R")
    j_rj = refs.next("J")
    comps = [
        {"designator": c_dec, "lcsc": "C307331", "x": bx + 70,  "y": by + 180, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": y_25m, "lcsc": "C9006",   "x": bx + 140, "y": by + 120, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_phy, "lcsc": "C17146",  "x": bx + 220, "y": by + 210, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_txp, "lcsc": "C25120",  "x": bx + 320, "y": by + 260, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_txn, "lcsc": "C25120",  "x": bx + 320, "y": by + 160, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": j_rj,  "lcsc": "C124378", "x": bx + 410, "y": by + 210, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "PHY_XTAL1", "from": f"{y_25m}.1", "to": f"{u_phy}.5",  "route": "HV"},
        {"net": "PHY_XTAL2", "from": f"{y_25m}.3", "to": f"{u_phy}.4",  "route": "HV"},
        {"net": "ETH_TXP",   "from": f"{u_phy}.21","to": f"{r_txp}.2",  "route": "HV"},
        {"net": "ETH_TXP",   "from": f"{r_txp}.2", "to": f"{j_rj}.1",   "route": "HV"},
        {"net": "ETH_TXN",   "from": f"{u_phy}.20","to": f"{r_txn}.2",  "route": "HV"},
        {"net": "ETH_TXN",   "from": f"{r_txn}.2", "to": f"{j_rj}.2",   "route": "HV"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 330, "taps": [f"{c_dec}.1", f"{u_phy}.1", f"{r_txp}.1", f"{r_txn}.1"], "flag": {"type": "Power", "pos": bx + 200, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 60,  "taps": [f"{c_dec}.2", f"{y_25m}.2", f"{y_25m}.4", f"{u_phy}.25"], "flag": {"type": "Ground", "pos": bx + 200, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": u_phy, "side": "left", "stubLen": 30, "pins": [{"pin": "11", "net": "RMII_CRS"}, {"pin": "13", "net": "RMII_MDC"}]},
    ]
    return {
        "block": {"id": "ETH_RMII", "title": "LAN8720A RMII Ethernet PHY", "x": bx, "y": by, "width": 470, "height": 390},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_isolated_opto_in(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """EL357N/PC817 isolated 24V->3V3 industrial digital input + 4.7k limit + 1N4148 + 10k PU + 100nF."""
    r_in = refs.next("R")
    d_rev = refs.next("D")
    u_opt = refs.next("U")
    r_pu = refs.next("R")
    c_flt = refs.next("C")
    comps = [
        {"designator": r_in,  "lcsc": "C25900",  "x": bx + 80,  "y": by + 230, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": d_rev, "lcsc": "C2128",   "x": bx + 150, "y": by + 160, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_opt, "lcsc": "C29981",  "x": bx + 230, "y": by + 200, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_pu,  "lcsc": "C25744",  "x": bx + 320, "y": by + 260, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_flt, "lcsc": "C307331", "x": bx + 380, "y": by + 160, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "OPTO_ANODE", "from": f"{r_in}.2",  "to": f"{u_opt}.1", "route": "HV"},
        {"net": "OPTO_ANODE", "from": f"{d_rev}.2", "to": f"{u_opt}.1", "route": "VH"},
        {"net": "ISO_IN_COM", "from": f"{d_rev}.1", "to": f"{u_opt}.2", "route": "HV"},
        {"net": "ISO_DIN_MCU","from": f"{u_opt}.4", "to": f"{r_pu}.2",  "route": "HV"},
        {"net": "ISO_DIN_MCU","from": f"{r_pu}.2",  "to": f"{c_flt}.1", "route": "HV"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 330, "taps": [f"{r_pu}.1"], "flag": {"type": "Power", "pos": bx + 320, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 70,  "taps": [f"{u_opt}.3", f"{c_flt}.2"], "flag": {"type": "Ground", "pos": bx + 310, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": r_in, "side": "left", "stubLen": 30, "pins": [{"pin": "1", "net": "FIELD_IN_24V"}]},
    ]
    return {
        "block": {"id": "ISO_OPTO_IN", "title": "Isolated 24V->3V3 Optocoupler Input (EL357N)", "x": bx, "y": by, "width": 440, "height": 390},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_current_sense_ina(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """High-side current monitor (INA219 C87469) + 50mOhm shunt + 100nF decoupling + I2C output."""
    r_sh = refs.next("R")
    c_dec = refs.next("C")
    u_ina = refs.next("U")
    comps = [
        {"designator": r_sh,  "lcsc": "C104926",  "x": bx + 100, "y": by + 260, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_dec, "lcsc": "C307331", "x": bx + 100, "y": by + 150, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_ina, "lcsc": "C87469",  "x": bx + 240, "y": by + 210, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "ISENSE_P", "from": f"{r_sh}.1", "to": f"{u_ina}.1", "route": "HV"},
        {"net": "ISENSE_N", "from": f"{r_sh}.2", "to": f"{u_ina}.2", "route": "HV"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 330, "taps": [f"{c_dec}.1", f"{u_ina}.4"], "flag": {"type": "Power", "pos": bx + 180, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 70,  "taps": [f"{c_dec}.2", f"{u_ina}.3"], "flag": {"type": "Ground", "pos": bx + 180, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": u_ina, "side": "right", "stubLen": 30, "pins": [{"pin": "5", "net": "I2C1_SCL"}, {"pin": "6", "net": "I2C1_SDA"}]},
    ]
    return {
        "block": {"id": "ISENSE_INA", "title": "High-Side Current Monitor (INA219 + 50mR)", "x": bx, "y": by, "width": 360, "height": 390},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_lora_rf_module(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """SX1262/RA-01S LoRa RF module + 100nF/10uF decoupling + IPEX 50R connector + SPI/DIO1 stubs."""
    c_hf = refs.next("C")
    c_blk = refs.next("C")
    u_rf = refs.next("U")
    j_ant = refs.next("J")
    comps = [
        {"designator": c_hf,  "lcsc": "C307331", "x": bx + 70,  "y": by + 190, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_blk, "lcsc": "C96446",  "x": bx + 130, "y": by + 190, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_rf,  "lcsc": "C724871","x": bx + 240, "y": by + 200, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": j_ant, "lcsc": "C88374",  "x": bx + 360, "y": by + 220, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "RF_ANT_50R", "from": f"{u_rf}.1", "to": f"{j_ant}.1", "route": "HV"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 320, "taps": [f"{c_hf}.1", f"{c_blk}.1", f"{u_rf}.3"], "flag": {"type": "Power", "pos": bx + 180, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 70,  "taps": [f"{c_hf}.2", f"{c_blk}.2", f"{u_rf}.2", f"{u_rf}.9", f"{u_rf}.16", f"{j_ant}.2", f"{j_ant}.3"], "flag": {"type": "Ground", "pos": bx + 180, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": u_rf, "side": "left", "stubLen": 30, "pins": [{"pin": "4", "net": "LORA_NRST"}, {"pin": "15", "net": "LORA_CS"}, {"pin": "10", "net": "LORA_BUSY"}]},
    ]
    return {
        "block": {"id": "LORA_RF", "title": "LoRa RF Module & 50R IPEX Antenna", "x": bx, "y": by, "width": 420, "height": 380},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_relay_driver(bx: int, by: int, refs: RefCounter) -> dict:
    """5V relay (HK4100F) + AO3400A NMOS driver + 1N4148 flyback + 100R/10k + 3-pin terminal."""
    r_g = refs.next("R")
    r_pd = refs.next("R")
    q_drv = refs.next("Q")
    d_fly = refs.next("D")
    k_rel = refs.next("K")
    j_out = refs.next("J")
    comps = [
        {"designator": r_g,   "lcsc": "C25076", "x": bx + 80,  "y": by + 160, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_pd,  "lcsc": "C25744", "x": bx + 140, "y": by + 110, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": q_drv, "lcsc": "C20917", "x": bx + 200, "y": by + 150, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": d_fly, "lcsc": "C2128",  "x": bx + 200, "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": k_rel, "lcsc": "C185866", "x": bx + 290, "y": by + 220, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": j_out, "lcsc": "C131339","x": bx + 390, "y": by + 220, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "RELAY_GATE", "from": f"{r_g}.2",   "to": f"{q_drv}.1", "route": "HV"},
        {"net": "RELAY_GATE", "from": f"{r_pd}.1",  "to": f"{q_drv}.1", "route": "VH"},
        {"net": "RELAY_COIL", "from": f"{q_drv}.3", "to": f"{d_fly}.1", "route": "VH"},
        {"net": "RELAY_COIL", "from": f"{d_fly}.1", "to": f"{k_rel}.11", "route": "HV"},
        {"net": "RELAY_COM",  "from": f"{k_rel}.6", "to": f"{j_out}.1", "route": "HV"},
        {"net": "RELAY_COM",  "from": f"{k_rel}.7", "to": f"{k_rel}.6", "route": "VH"},
        {"net": "RELAY_NO",   "from": f"{k_rel}.12", "to": f"{j_out}.2", "route": "HV"},
        {"net": "RELAY_NC",   "from": f"{k_rel}.1", "to": f"{j_out}.3", "route": "HV"},
    ]
    buses = [
        {"net": "5V",  "axis": "H", "fixed": by + 330, "taps": [f"{d_fly}.2", f"{k_rel}.2"], "flag": {"type": "Power", "pos": bx + 240, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 60,  "taps": [f"{r_pd}.2", f"{q_drv}.2"], "flag": {"type": "Ground", "pos": bx + 180, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": r_g, "side": "left", "stubLen": 30, "pins": [{"pin": "1", "net": "RELAY_CTRL"}]},
    ]
    return {
        "block": {"id": "RELAY_DRV", "title": "5V Relay Driver & Flyback Clamp", "x": bx, "y": by, "width": 450, "height": 390},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_rotary_encoder(bx: int, by: int, refs: RefCounter, rail: str = "3V3") -> dict:
    """EC11 mechanical rotary encoder + dual 10k pull-ups + dual 10nF RC hardware debounce + push switch."""
    sw_enc = refs.next("SW")
    r_a = refs.next("R")
    r_b = refs.next("R")
    c_a = refs.next("C")
    c_b = refs.next("C")
    comps = [
        {"designator": sw_enc, "lcsc": "C202365", "x": bx + 110, "y": by + 190, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_a,    "lcsc": "C25744",  "x": bx + 210, "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_b,    "lcsc": "C25744",  "x": bx + 290, "y": by + 250, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_a,    "lcsc": "C57112",  "x": bx + 210, "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_b,    "lcsc": "C57112",  "x": bx + 290, "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "ENC_A", "from": f"{sw_enc}.A", "to": f"{r_a}.2", "route": "HV"},
        {"net": "ENC_A", "from": f"{r_a}.2",    "to": f"{c_a}.1", "route": "VH"},
        {"net": "ENC_B", "from": f"{sw_enc}.B", "to": f"{r_b}.2", "route": "HV"},
        {"net": "ENC_B", "from": f"{r_b}.2",    "to": f"{c_b}.1", "route": "VH"},
    ]
    buses = [
        {"net": rail,  "axis": "H", "fixed": by + 320, "taps": [f"{r_a}.1", f"{r_b}.1"], "flag": {"type": "Power", "pos": bx + 250, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 60,  "taps": [f"{sw_enc}.C", f"{sw_enc}.E", f"{c_a}.2", f"{c_b}.2"], "flag": {"type": "Ground", "pos": bx + 200, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": sw_enc, "side": "left", "stubLen": 30, "pins": [{"pin": "D", "net": "ENC_SW"}]},
    ]
    return {
        "block": {"id": "ROTARY_ENC", "title": "EC11 Rotary Encoder & RC Debounce", "x": bx, "y": by, "width": 360, "height": 380},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def gen_usb_pd_sink(bx: int, by: int, refs: RefCounter) -> dict:
    """CH224K USB-C PD 5V/9V/12V/20V Sink Trigger IC + VBUS 1k + CFG1 resistor + 100nF decoupling."""
    r_vdd = refs.next("R")
    c_vdd = refs.next("C")
    r_cfg = refs.next("R")
    u_pd = refs.next("U")
    comps = [
        {"designator": r_vdd, "lcsc": "C21190",  "x": bx + 80,  "y": by + 260, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_vdd, "lcsc": "C307331", "x": bx + 150, "y": by + 160, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_cfg, "lcsc": "C25890",  "x": bx + 150, "y": by + 260, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_pd,  "lcsc": "C970725", "x": bx + 270, "y": by + 200, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "PD_VDD",  "from": f"{r_vdd}.2", "to": f"{c_vdd}.1", "route": "HV"},
        {"net": "PD_VDD",  "from": f"{c_vdd}.1", "to": f"{u_pd}.1",  "route": "HV"},
        {"net": "PD_CFG1", "from": f"{r_cfg}.1", "to": f"{u_pd}.9",  "route": "HV"},
    ]
    buses = [
        {"net": "VBUS", "axis": "H", "fixed": by + 330, "taps": [f"{r_vdd}.1"], "flag": {"type": "Power", "pos": bx + 120, "dir": 1, "stubLen": 30}},
        {"net": "GND",  "axis": "H", "fixed": by + 60,  "taps": [f"{c_vdd}.2", f"{r_cfg}.2", f"{u_pd}.11"], "flag": {"type": "Ground", "pos": bx + 180, "dir": -1, "stubLen": 30}},
    ]
    side_stubs = [
        {"comp": u_pd, "side": "right", "stubLen": 30, "pins": [{"pin": "7", "net": "USB_CC1"}, {"pin": "6", "net": "USB_CC2"}, {"pin": "10", "net": "PD_PG"}]},
    ]
    return {
        "block": {"id": "USB_PD_SINK", "title": "CH224K USB-C PD Sink Trigger (5V-20V)", "x": bx, "y": by, "width": 380, "height": 390},
        "components": comps,
        "connections": conns,
        "buses": buses,
        "sideStubs": side_stubs,
    }


def _block_size_hint(bname: str, dec_count: int) -> tuple[int, int]:
    sizes = {
        "usbc_power": (540, 460),
        "lipo_charger": (520, 440),
        "buck_dcdc": (480, 420),
        "xtal_hse": (360, 360),
        "decoupling_bank": (_snap10(120 + dec_count * 70), 360),
        "swd_reset_boot": (460, 420),
        "i2c_pullups": (270, 320),
        "mosfet_driver": (360, 380),
        "rs485_can": (420, 380),
        "uart_usb_bridge": (460, 420),
        "spi_flash_sd": (380, 380),
        "adc_battery_sense": (270, 340),
        "level_shifter": (360, 380),
        "status_leds_keys": (400, 360),
        "oled_i2c_fpc": (320, 340),
        "motor_hbridge": (440, 390),
        "audio_i2s_amp": (420, 380),
        "opamp_buffer": (380, 360),
        "can_transceiver": (460, 390),
        "sd_card_slot": (460, 380),
        "rtc_battery": (420, 380),
        "sensor_i2c_env": (360, 350),
        "eth_rmii_phy": (470, 390),
        "isolated_opto_in": (440, 390),
        "current_sense_ina": (360, 390),
        "lora_rf_module": (420, 380),
        "relay_driver": (450, 390),
        "rotary_encoder": (360, 380),
        "usb_pd_sink": (380, 390),
    }
    if bname not in sizes:
        raise ValueError(f"Unknown block '{bname}'")
    return sizes[bname]


def _build_block(bname: str, bx: int, by: int, refs: RefCounter, rail: str, dec_count: int) -> dict:
    if bname == "usbc_power":
        return gen_usbc_power(bx, by, refs)
    if bname == "lipo_charger":
        return gen_lipo_charger(bx, by, refs)
    if bname == "buck_dcdc":
        return gen_buck_dcdc(bx, by, refs, vin="5V", vout=rail)
    if bname == "xtal_hse":
        return gen_xtal_hse(bx, by, refs)
    if bname == "decoupling_bank":
        return gen_decoupling_bank(bx, by, refs, count=dec_count, rail=rail)
    if bname == "swd_reset_boot":
        return gen_swd_reset_boot(bx, by, refs)
    if bname == "i2c_pullups":
        return gen_i2c_pullups(bx, by, refs, bus_name="I2C1", rail=rail)
    if bname == "mosfet_driver":
        return gen_mosfet_driver(bx, by, refs)
    if bname == "rs485_can":
        return gen_rs485_can(bx, by, refs)
    if bname == "uart_usb_bridge":
        return gen_uart_usb_bridge(bx, by, refs, rail=rail)
    if bname == "spi_flash_sd":
        return gen_spi_flash_sd(bx, by, refs, rail=rail)
    if bname == "adc_battery_sense":
        return gen_adc_battery_sense(bx, by, refs)
    if bname == "level_shifter":
        return gen_level_shifter(bx, by, refs)
    if bname == "status_leds_keys":
        return gen_status_leds_keys(bx, by, refs, rail=rail)
    if bname == "oled_i2c_fpc":
        return gen_oled_i2c_fpc(bx, by, refs, rail=rail)
    if bname == "motor_hbridge":
        return gen_motor_hbridge(bx, by, refs)
    if bname == "audio_i2s_amp":
        return gen_audio_i2s_amp(bx, by, refs)
    if bname == "opamp_buffer":
        return gen_opamp_buffer(bx, by, refs, rail=rail)
    if bname == "can_transceiver":
        return gen_can_transceiver(bx, by, refs)
    if bname == "sd_card_slot":
        return gen_sd_card_slot(bx, by, refs, rail=rail)
    if bname == "rtc_battery":
        return gen_rtc_battery(bx, by, refs, rail=rail)
    if bname == "sensor_i2c_env":
        return gen_sensor_i2c_env(bx, by, refs, rail=rail)
    if bname == "eth_rmii_phy":
        return gen_eth_rmii_phy(bx, by, refs, rail=rail)
    if bname == "isolated_opto_in":
        return gen_isolated_opto_in(bx, by, refs, rail=rail)
    if bname == "current_sense_ina":
        return gen_current_sense_ina(bx, by, refs, rail=rail)
    if bname == "lora_rf_module":
        return gen_lora_rf_module(bx, by, refs, rail=rail)
    if bname == "relay_driver":
        return gen_relay_driver(bx, by, refs)
    if bname == "rotary_encoder":
        return gen_rotary_encoder(bx, by, refs, rail=rail)
    if bname == "usb_pd_sink":
        return gen_usb_pd_sink(bx, by, refs)
    raise ValueError(f"Unknown block '{bname}'")


def inspected_pins(geometry, code):
    matches = [p for p in geometry.get("parts", []) if p.get("lcsc") == code]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous geometry for {code}")
    pins = {}
    for item in (matches[0].get("pins") or []) if matches else []:
        number = str(item.get("pinNumber", "")).upper().strip()
        if not number or number in pins:
            raise ValueError(f"Missing or duplicate {code} pin {number}")
        pins[number] = item
    return pins


def wire_usb_protection(part, geometry, refs):
    # TECH PUBLIC C2827654. The two pins of each pass-through channel must stay paired.
    pins = inspected_pins(geometry, "C2827654")
    if not pins:
        return
    order = {"1": "IO1", "2": "GND", "3": "IO2", "4": "IO2", "5": "VBUS", "6": "IO1"}
    if set(pins) != set(order):
        raise ValueError("C2827654 requires all six numbered pins")
    for n, role in order.items():
        label = re.sub(r"[/ _-]", "", str(pins[n].get("pinName") or "").upper())
        if label and label not in {n, role}:
            raise ValueError(f"C2827654 pin {n}: expected {role}, found {label}")
    chip = next(c for c in part["components"] if c["lcsc"] == "C2827654")
    chip["value"] = "USBLC6-2SC6"
    esd = chip["designator"]
    cap = refs.next("C")
    part["components"].append({"designator": cap, "lcsc": "C307331", "rotation": 90,
                               "x": chip["x"] + 40, "y": chip["y"] - 100})
    part["connections"].extend([
        {"net": "VBUS", "from": part["connections"][0]["from"], "to": f"{esd}.5", "route": "HV"},
        {"net": "VBUS", "from": f"{esd}.5", "to": f"{cap}.1", "route": "VH"},
    ])
    next(b for b in part["buses"] if b["net"] == "GND")["taps"].append(f"{cap}.2")
    for side, dp, dm in ((-1, "1", "3"), (1, "6", "4")):
        part.setdefault("sideStubs", []).append({"comp": esd, "dirX": side, "stubLen": 40, "pins": [
            {"pin": dp, "net": "USB_DP"}, {"pin": dm, "net": "USB_DM"}]})


def connector_stubs(block, part, spec, geometry):
    """Expose allocated interfaces only when this template identifies both endpoints."""
    assigned = {p.get("net") for p in (spec.get("pin_allocation") or {}).get("pins", [])}
    connector = part["components"][0]
    pins = []
    if block == "swd_reset_boot" and {"SWDIO", "SWCLK"} <= assigned:
        # The skill's four-pin header convention is 3V3, SWDIO, SWCLK, GND.
        pins = [{"pin": "2", "net": "SWDIO"}, {"pin": "3", "net": "SWCLK"}]
    if block == "usbc_power" and {"USB_DP", "USB_DM"} <= assigned:
        # Require both data contacts on each polarity from the actual symbol.
        # Leave power-only/unknown connectors for the connectivity review.
        inspected = inspected_pins(geometry, connector["lcsc"])
        numbers = set(inspected)
        for digit, net in (("6", "USB_DP"), ("7", "USB_DM")):
            contacts = [f"A{digit}", f"B{digit}"]
            if "".join(contacts) in numbers and set(contacts) & numbers:
                raise ValueError(f"Ambiguous mixed USB contacts for {net}")
            if set(contacts) <= numbers:
                pins.extend({"pin": contact, "net": net} for contact in contacts)
            elif "".join(contacts) in numbers:
                pins.append({"pin": "".join(contacts), "net": net})
            else:
                return []
        for item in pins:
            label = str(inspected[item["pin"]].get("pinName", "")).upper().replace("USB_", "")
            wrong = {"DM", "D-"} if item["net"] == "USB_DP" else {"DP", "D+"}
            if label in wrong or label in {"VBUS", "GND", "NC"}:
                raise ValueError(f"{item['pin']} symbol label {label} contradicts {item['net']}")
    if not pins:
        return []
    return [{"comp": connector["designator"], "dirX": 1, "stubLen": 40, "pins": pins}]


def compose_sheets(
    block_names: list[str],
    page_prefix: str = "P",
    start_page: int = 1,
    rail: str = "3V3",
    dec_count: int = 4,
    refs: RefCounter | None = None,
    spec: dict | None = None,
    parts_geom: dict | None = None,
) -> list[dict]:
    """Pack an arbitrary list of hardware blocks onto 1 or more non-overlapping A3 sheets."""
    refs = refs or RefCounter()
    x_min, x_max = 40, 1610
    y_min, y_max = 190, 1130  # y >= 190 clears A3 bottom-right title block keepout (y <= 160)
    gap = 30

    sheets: list[dict] = []
    cur_blocks: list[dict] = []
    cur_comps: list[dict] = []
    cur_conns: list[dict] = []
    cur_buses: list[dict] = []
    cur_stubs: list[dict] = []
    cur_stairs: list[dict] = []
    cur_ncs: list[str] = []

    cursor_x = x_min
    row_top = y_max
    row_max_h = 0
    page_idx = start_page

    def _flush() -> None:
        nonlocal cur_blocks, cur_comps, cur_conns, cur_buses, cur_stubs, cur_stairs, cur_ncs, page_idx
        if not cur_blocks:
            return
        sheets.append({
            "schema_version": "1.0",
            "pageName": f"{page_prefix}{page_idx}",
            "sheetSize": "A3",
            "blocks": cur_blocks,
            "components": bind_parts(cur_comps, parts_geom),
            "connections": cur_conns,
            "buses": cur_buses,
            "sideStubs": cur_stubs,
            "staircases": cur_stairs,
            "noConnects": cur_ncs,
        })
        page_idx += 1
        cur_blocks, cur_comps, cur_conns, cur_buses, cur_stubs, cur_stairs, cur_ncs = [], [], [], [], [], [], []

    for bname in block_names:
        bw, bh = (520, 460) if bname == "mcu_core" else _block_size_hint(bname, dec_count)
        if cursor_x + bw > x_max and cursor_x > x_min:
            row_top = _snap10(row_top - row_max_h - gap)
            cursor_x = x_min
            row_max_h = 0
        if row_top - bh < y_min:
            _flush()
            cursor_x = x_min
            row_top = y_max
            row_max_h = 0

        bx = _snap10(cursor_x)
        by = _snap10(row_top - bh)
        if bname == "mcu_core":
            part = gen_mcu_block(bx, by, refs, spec or {}, parts_geom=parts_geom)
        elif bname == "swd_reset_boot" and spec and "buttons" in spec.get("project", {}).get("excluded_features", []):
            part = gen_swd_reset_boot(bx, by, refs, buttons=False)
        elif bname == "sensor_i2c_env" and spec:
            header = any(b.get("qwiic") is True for b in spec.get("functional_blocks", []))
            part = gen_sensor_i2c_env(bx, by, refs, rail=rail, with_header=header)
        elif bname == "usbc_power" and spec:
            hold_ma = (spec.get("power_budget", {}).get("protection") or {}).get("hold_ma", 750)
            if hold_ma not in PPTC_PARTS:
                raise ValueError(f"No verified PPTC for {hold_ma} mA. Supply a matching power block.")
            part = gen_usbc_power(bx, by, refs, power_only=spec.get("project", {}).get("usb_mode") == "power_only",
                                  hold_ma=hold_ma)
        elif bname == "xtal_hse" and spec and spec.get("crystals"):
            crystal = spec["crystals"][0]
            freq = crystal.get("freq_mhz")
            if freq not in XTAL_PARTS or crystal.get("rated_cl_pf", 20) != 20:
                raise ValueError(f"No matching HSE crystal for {freq} MHz and requested load capacitance")
            part = gen_xtal_hse(bx, by, refs, freq=freq)
        else:
            part = _build_block(bname, bx, by, refs, rail=rail, dec_count=dec_count)
        if spec and bname in ("swd_reset_boot", "usbc_power"):
            stubs = connector_stubs(bname, part, spec, parts_geom or {})
            if bname == "usbc_power" and stubs:
                wire_usb_protection(part, parts_geom, refs)
            cur_stubs.extend(stubs)
        for stub in part.get("sideStubs", []):
            if stub.get("side") in ("left", "right"):
                stub.setdefault("dirX", -1 if stub["side"] == "left" else 1)
        part["block"].update(template=bname, designators=[c["designator"] for c in part["components"]])
        cur_blocks.append(part["block"])
        cur_comps.extend(part["components"])
        cur_conns.extend(part["connections"])
        cur_buses.extend(part["buses"])
        cur_stubs.extend(part.get("sideStubs") or [])
        cur_stairs.extend(part.get("staircases") or [])
        cur_ncs.extend(part.get("noConnects") or [])

        cursor_x = _snap10(cursor_x + bw + gap)
        row_max_h = max(row_max_h, bh)

    _flush()
    return sheets


def compose_blocks(block_names: list[str], page_name: str, rail: str, dec_count: int) -> dict:
    sheets = compose_sheets(block_names, page_prefix=page_name, start_page=1, rail=rail, dec_count=dec_count)
    if len(sheets) > 1:
        raise ValueError(
            f"{len(block_names)} blocks overflow a single A3 sheet ({len(sheets)} sheets needed); "
            "use `spec-to-plan` or split blocks across pages"
        )
    sheets[0]["pageName"] = page_name
    return sheets[0]


def compile_spec_to_plans(spec: dict, parts_geom: dict | None = None) -> list[dict]:
    """Inspect a design_spec.json and emit a conflict-free multi-page set of sch_page_plan.json."""
    functions = spec.get("functional_blocks", [])
    templates = {b.get("template") for b in functions}
    # Only scan selected functionality. The original request can include exclusions.
    text_blob = " ".join(str(v) for b in functions for v in (
        b.get("name", ""), b.get("part_model", ""), *b.get("interfaces", []))).lower()
    text_blob += " " + str((spec.get("power_budget") or {}).get("input_source", "")).lower()
    text_blob += " " + " ".join(str(p.get("net", "")).lower() for p in spec.get("pin_allocation", {}).get("pins", []))
    blocks: list[str] = []

    if (spec.get("pin_allocation") or {}).get("pins"):
        blocks.append("mcu_core")
    if "usb" in text_blob or "type-c" in text_blob or "5v" in text_blob:
        blocks.append("usbc_power")
    if any(k in text_blob for k in ("lipo", "tp4056", "battery", "锂电")):
        blocks.append("lipo_charger")
    if any(
        str(r.get("regulator_type", "")).upper() == "BUCK"
        for r in (spec.get("power_budget", {}).get("rails") or [])
    ):
        blocks.append("buck_dcdc")
    if spec.get("crystals") or "xtal" in text_blob or "osc_in" in text_blob:
        blocks.append("xtal_hse")
    blocks.append("decoupling_bank")
    blocks.append("swd_reset_boot")
    if "i2c" in text_blob:
        blocks.append("i2c_pullups")
    if any(k in text_blob for k in ("buzzer", "mosfet", "motor", "relay", "蜂鸣器")):
        blocks.append("mosfet_driver")
    if any(k in text_blob for k in ("rs485", "rs-485", "can_h", "canh", "max3485", "sp3485")):
        blocks.append("rs485_can")
    if any(k in text_blob for k in ("ch340", "cp2102", "usb-uart", "usb_uart")):
        blocks.append("uart_usb_bridge")
    if any(k in text_blob for k in ("w25q", "nor flash", "spi flash", "sdcard", "microsd")):
        blocks.append("spi_flash_sd")
    if any(k in text_blob for k in ("vbat_adc", "battery_sense", "batt_adc", "adc_sense")):
        blocks.append("adc_battery_sense")
    if (any(p.get("level_shifter") is True for p in spec.get("pin_allocation", {}).get("pins", []))
            or any(b.get("has_level_shifter") is True for b in spec.get("bus_checks", []))
            or any(k in text_blob for k in ("level_shift", "bss138", "5v_i2c", "5v_uart"))):
        blocks.append("level_shifter")
    if any(k in text_blob for k in ("status_led", "user_key", "user_button")):
        blocks.append("status_leds_keys")
    if "oled_i2c_fpc" in templates or "oled" in text_blob or "ssd1306" in text_blob:
        blocks.append("oled_i2c_fpc")
    if "sensor_i2c_env" in templates or "sht40-ad1b-r2" in text_blob:
        blocks.append("sensor_i2c_env")
    if any(k in text_blob for k in ("drv8833", "h-bridge", "hbridge", "dc_motor")):
        blocks.append("motor_hbridge")
    if any(k in text_blob for k in ("max98357", "i2s_amp", "class-d", "speaker_amp")):
        blocks.append("audio_i2s_amp")
    if any(k in text_blob for k in ("lmv358", "opamp", "op-amp", "analog_buffer")):
        blocks.append("opamp_buffer")
    if any(k in text_blob for k in ("tja1051", "can_fd", "can-fd", "sn65hvd230")):
        blocks.append("can_transceiver")

    refs = RefCounter()
    sheets = compose_sheets(
        blocks, page_prefix="P", start_page=1, rail="3V3", dec_count=4,
        refs=refs, spec=spec, parts_geom=parts_geom,
    )

    # Auto-add dedicated A3 LED matrix page if spec mentions a matrix
    if re.search(r"led\s*matrix|矩阵|16x8|8x16|16×8", text_blob):
        # Start LED designator index strictly past any D* already allocated on earlier pages
        start_d = refs.counts.get("D", 0) + 1
        mat_page = gen_led_matrix_page(
            rows=8,
            cols=16,
            prefix="L",
            start_ref=start_d,
            page_name=f"P{len(sheets) + 1}_Matrix",
            lcsc="C264407",
        )
        sheets.append(mat_page)

    return sheets


def rendered_sheets(spec, geometry=None):
    """Use the same routing, JSON encoding and line endings for builds and historical comparisons."""
    from sch_module_wire_router import route_intra_module_wires

    for sheet in compile_spec_to_plans(spec, parts_geom=geometry):
        routed, _ = route_intra_module_wires(sheet)
        yield routed, json.dumps(routed, ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Parametric schematic sub-circuit & multi-page blueprint compiler")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_cmp = sub.add_parser("compose", help="Compose standard hardware sub-circuit blocks onto one A3 sch_page_plan.json")
    p_cmp.add_argument("--blocks", nargs="+", choices=ALL_COMPOSABLE_BLOCKS, required=True)
    p_cmp.add_argument("--page-name", default="P1")
    p_cmp.add_argument("--rail", default="3V3", help="Rail for buck_dcdc, decoupling_bank & i2c_pullups (default 3V3)")
    p_cmp.add_argument("--dec-count", type=int, default=4, help="Number of 100nF caps in decoupling_bank (default 4)")
    p_cmp.add_argument("--out", type=Path, required=True)

    p_mat = sub.add_parser("led-matrix", help="Generate a full A3 R x C homogeneous LED matrix sch_page_plan.json")
    p_mat.add_argument("--rows", type=int, default=8)
    p_mat.add_argument("--cols", type=int, default=16)
    p_mat.add_argument("--prefix", default="L", help="Bus net prefix, e.g. L or R")
    p_mat.add_argument("--start-ref", type=int, default=1, help="Starting LED designator index (default 1 -> D1)")
    p_mat.add_argument("--page-name", default="P2")
    p_mat.add_argument("--lcsc", default="C264407", help="LED LCSC ID (default C264407 0402 red)")
    p_mat.add_argument("--out", type=Path, required=True)

    p_spec = sub.add_parser("spec-to-plan", help="Compile design_spec.json directly into multi-page sch_page_plan.json files")
    p_spec.add_argument("--spec", type=Path, required=True, help="Input design_spec.json")
    p_spec.add_argument("--parts-geom", type=Path, help="Optional parts_geom.json for geometry-aware MCU sideStubs/staircases/noConnects")
    p_spec.add_argument("--out-dir", type=Path, required=True, help="Output directory for P1_plan.json, P2_plan.json, ...")

    args = ap.parse_args()
    from sch_module_wire_router import route_intra_module_wires

    if args.cmd == "spec-to-plan":
        try:
            spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
            pgeom = json.loads(args.parts_geom.read_text(encoding="utf-8-sig")) if args.parts_geom else None
            sheets = list(rendered_sheets(spec, pgeom))
        except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
            ap.error(f"Cannot compile schematic: {exc}")
        args.out_dir.mkdir(parents=True, exist_ok=True)
        written = []
        for s, text in sheets:
            out_path = args.out_dir / f"{s['pageName']}_plan.json"
            out_path.write_text(text, encoding="utf-8")
            written.append(out_path)
            print(
                f"Generated {out_path}: page={s['pageName']} ({s['sheetSize']}), "
                f"blocks={len(s['blocks'])}, components={len(s['components'])}, "
                f"connections={len(s['connections'])}, buses={len(s['buses'])}, "
                f"sideStubs={sum(len(x.get('pins') or []) for x in s.get('sideStubs') or [])}, "
                f"noConnects={len(s.get('noConnects') or [])}"
            )
        print(f"Total sheets generated: {len(written)}")
        return 0

    if args.cmd == "compose":
        plan = compose_blocks(args.blocks, args.page_name, args.rail, args.dec_count)
        plan, _ = route_intra_module_wires(plan)
    else:
        plan = gen_led_matrix_page(args.rows, args.cols, args.prefix, args.start_ref, args.page_name, args.lcsc)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"Generated {args.out}: page={plan['pageName']} ({plan['sheetSize']}), "
        f"blocks={len(plan['blocks'])}, components={len(plan['components'])}, "
        f"connections={len(plan['connections'])}, buses={len(plan['buses'])}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
