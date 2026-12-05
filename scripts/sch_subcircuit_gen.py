#!/usr/bin/env python3
"""
sch_subcircuit_gen.py - Parametric schematic sub-circuit & full-sheet blueprint generator.

Auto-compiles proven, 10-grid-aligned, `sch_plan_lint.py`-verified `sch_page_plan.json`
blocks (consuming verified JLC SMT Golden Parts from `references/05-circuit-patterns.md`):
  - `usbc_power`      USB-C + dual 5.1k CC1/CC2 + USBLC6 ESD + PPTC + 10uF + ME6211 3V3 LDO
  - `xtal_hse`        12MHz SMD3225 crystal + dual 33pF C0G load capacitors + GND bus
  - `decoupling_bank` N x 100nF + 10uF bulk bank with merged Power/GND rails (1 upright flag each)
  - `swd_reset_boot`  1x4 SWD header + RESET/BOOT tactile buttons + 10k pulls + 100nF NRST RC
  - `i2c_pullups`     Dual I2C SCL/SDA pull-up resistors (4.7k or 2.2k) tied to 3V3/5V rail
  - `led_matrix`      Parameterized R x C homogeneous 0402 LED matrix on dedicated A3 page (`hideName: true`)

Can emit a single block OR compose multiple blocks cleanly onto one non-overlapping A3 sheet.

Usage:
  python scripts/sch_subcircuit_gen.py compose --blocks usbc_power xtal_hse decoupling_bank swd_reset_boot i2c_pullups --out P1_plan.json
  python scripts/sch_subcircuit_gen.py led-matrix --rows 8 --cols 16 --prefix L --start-ref 1 --out P2_matrix_plan.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _snap10(v: float) -> int:
    return int(round(v / 10.0) * 10)


class RefCounter:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    def next(self, prefix: str) -> str:
        n = self.counts.get(prefix, 0) + 1
        self.counts[prefix] = n
        return f"{prefix}{n}"


def gen_usbc_power(bx: int, by: int, refs: RefCounter) -> dict:
    j_usb = refs.next("J")
    r_cc1 = refs.next("R")
    r_cc2 = refs.next("R")
    u_esd = refs.next("U")
    f_pptc = refs.next("F")
    c_5v = refs.next("C")
    u_ldo = refs.next("U")
    c_3v3 = refs.next("C")

    comps = [
        {"designator": j_usb,  "lcsc": "C165948",  "x": bx + 80,  "y": by + 260, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_cc1,  "lcsc": "C25905",   "x": bx + 80,  "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_cc2,  "lcsc": "C25905",   "x": bx + 150, "y": by + 130, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": u_esd,  "lcsc": "C2827654", "x": bx + 220, "y": by + 260, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": f_pptc, "lcsc": "C883111",  "x": bx + 240, "y": by + 350, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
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
            "taps": [f"{j_usb}.A1B12", f"{r_cc1}.2", f"{r_cc2}.2", f"{u_esd}.2", f"{c_5v}.2", f"{u_ldo}.2", f"{c_3v3}.2"],
            "flag": {"type": "Ground", "pos": bx + 280, "dir": -1, "stubLen": 30},
        },
    ]
    return {
        "block": {"id": "BLK_PWR", "title": "USB-C, Protection & 3V3 LDO Power Tree", "x": bx, "y": by, "width": 540, "height": 460},
        "components": comps,
        "connections": conns,
        "buses": buses,
    }


def gen_xtal_hse(bx: int, by: int, refs: RefCounter) -> dict:
    y1 = refs.next("Y")
    c1 = refs.next("C")
    c2 = refs.next("C")
    comps = [
        {"designator": y1, "lcsc": "C9002", "x": bx + 180, "y": by + 260, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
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
        "block": {"id": "BLK_XTAL", "title": "12MHz HSE Crystal & Load Caps", "x": bx, "y": by, "width": 360, "height": 360},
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


def gen_swd_reset_boot(bx: int, by: int, refs: RefCounter) -> dict:
    j_swd = refs.next("J")
    sw_rst = refs.next("SW")
    r_rst = refs.next("R")
    c_rst = refs.next("C")
    sw_boot = refs.next("SW")
    r_boot = refs.next("R")

    comps = [
        {"designator": j_swd,   "lcsc": "C2691448", "x": bx + 80,  "y": by + 220, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_rst,   "lcsc": "C25744",   "x": bx + 200, "y": by + 280, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": sw_rst,  "lcsc": "C692461",  "x": bx + 200, "y": by + 160, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": c_rst,   "lcsc": "C307331",  "x": bx + 280, "y": by + 160, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": sw_boot, "lcsc": "C692461",  "x": bx + 380, "y": by + 260, "rotation": 0,  "anchorParityX": "even10", "anchorParityY": "even10"},
        {"designator": r_boot,  "lcsc": "C25744",   "x": bx + 380, "y": by + 150, "rotation": 90, "anchorParityX": "even10", "anchorParityY": "even10"},
    ]
    conns = [
        {"net": "NRST",  "from": f"{r_rst}.2",   "to": f"{sw_rst}.1",  "route": "VH"},
        {"net": "NRST",  "from": f"{sw_rst}.1",  "to": f"{c_rst}.1",   "route": "HV"},
        {"net": "BOOT0", "from": f"{sw_boot}.4", "to": f"{r_boot}.1",  "route": "VH"},
    ]
    buses = [
        {"net": "3V3", "axis": "H", "fixed": by + 350, "taps": [f"{j_swd}.1", f"{r_rst}.1", f"{sw_boot}.1"], "flag": {"type": "Power", "pos": bx + 240, "dir": 1, "stubLen": 30}},
        {"net": "GND", "axis": "H", "fixed": by + 80,  "taps": [f"{j_swd}.4", f"{sw_rst}.4", f"{c_rst}.2", f"{r_boot}.2"], "flag": {"type": "Ground", "pos": bx + 240, "dir": -1, "stubLen": 30}},
    ]
    return {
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
        "components": comps,
        "connections": [],
        "buses": buses,
        "staircases": [],
        "noConnects": [],
    }


def compose_blocks(block_names: list[str], page_name: str, rail: str, dec_count: int) -> dict:
    refs = RefCounter()
    # Clean non-overlapping 2-row A3 shelf packing (above title block keepout y >= 190)
    slots = [
        (40,  660),
        (610, 660),
        (1000, 660),
        (40,  190),
        (530, 190),
        (920, 190),
    ]
    blocks = []
    comps = []
    conns = []
    buses = []

    for idx, bname in enumerate(block_names):
        bx, by = slots[idx % len(slots)]
        if bname == "usbc_power":
            part = gen_usbc_power(bx, by, refs)
        elif bname == "xtal_hse":
            part = gen_xtal_hse(bx, by, refs)
        elif bname == "decoupling_bank":
            part = gen_decoupling_bank(bx, by, refs, count=dec_count, rail=rail)
        elif bname == "swd_reset_boot":
            part = gen_swd_reset_boot(bx, by, refs)
        elif bname == "i2c_pullups":
            part = gen_i2c_pullups(bx, by, refs, bus_name="I2C1", rail=rail)
        else:
            raise ValueError(f"Unknown block '{bname}'")
        blocks.append(part["block"])
        comps.extend(part["components"])
        conns.extend(part["connections"])
        buses.extend(part["buses"])

    return {
        "schema_version": "1.0",
        "pageName": page_name,
        "sheetSize": "A3",
        "blocks": blocks,
        "components": comps,
        "connections": conns,
        "buses": buses,
        "staircases": [],
        "noConnects": [],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Parametric schematic sub-circuit & A3 LED matrix blueprint compiler")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_cmp = sub.add_parser("compose", help="Compose standard hardware sub-circuit blocks onto one A3 sch_page_plan.json")
    p_cmp.add_argument(
        "--blocks",
        nargs="+",
        choices=["usbc_power", "xtal_hse", "decoupling_bank", "swd_reset_boot", "i2c_pullups"],
        required=True,
    )
    p_cmp.add_argument("--page-name", default="P1")
    p_cmp.add_argument("--rail", default="3V3", help="Rail for decoupling_bank & i2c_pullups (default 3V3)")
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

    args = ap.parse_args()
    if args.cmd == "compose":
        plan = compose_blocks(args.blocks, args.page_name, args.rail, args.dec_count)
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
