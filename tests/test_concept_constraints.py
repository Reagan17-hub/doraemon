"""From bilingual requirements to the actual compiled endpoints and mechanical files."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from concept_to_spec import compile_spec
from draft_coverage import check_requirements
from draft_support import dxf_check
from draft_support.mechanics import board_geometry, checked_holes, hole_conflict
from enclosure_scad_gen import build_scad
from ibom_gen import load_components
from pcb_dxf_export import build_dxf
from pcb_place_planner import render_pcb_plan_svg
from sch_netlist_gen import compile_plans_to_netlist
from sch_subcircuit_gen import compile_spec_to_plans
from skill_router import find_tools
from test_fixture_gen import _bottom_obstacles, _point_hits_obstacle, generate_scad


class ConceptConstraints(unittest.TestCase):
    def test_units_and_dimension_context(self):
        for s, size in (
            ("板框 60mm × 35mm", (60, 35)), ("板子 60毫米 * 3.5厘米", (60, 35)),
            ("6 × 4 cm, 128x64 OLED, address 0x3D", (60, 40)),
            ("宽 60mm，高 40mm，外壳尺寸 8×6 cm", (60, 40)),
            ("board size 2.5 x 1.25 inch", (63.5, 31.75)), ("1000 x 600 mil", (25.4, 15.24)),
            ("屏幕分辨率 240x135，机壳 80x60mm，孔距50x30mm", (65, 45)),
            ("OLED 0x3D, 128 x 64 pixels. PCB: 42 x 28", (42, 28)),
            ("USB-C 供电 2x3 pin header", (65, 45)), ("board width 6, height 4 cm", (60, 40)),
        ):
            with self.subTest(s=s):
                self.assertEqual(board_geometry(compile_spec(s))[:2], size)

    def test_declared_counts_and_copper_are_independent(self):
        for text, count in (("做十块", 10), ("打样二十三块", 23), ("数量：两片", 2), ("12 boards", 12),
                            ("Build 8 PCBs", 8), ("qty=3", 3), ("做一块", 1)):
            spec = compile_spec(text + " 双层板 BOM预算72元，底面单面贴装")
            self.assertEqual(spec["cost_and_sourcing"]["board_quantity"], count)
            self.assertEqual(spec["cost_and_sourcing"]["target_single_board_bom_usd"], 10)
            self.assertEqual(spec["mechanical_and_stackup"]["assembly_side"], "Bottom")
            self.assertEqual(spec["mechanical_and_stackup"]["copper_layers"], 2)

    def test_shared_units_and_count_per_corner(self):
        for text, count in (("两个安装孔", 2), ("3.2mm安装孔", None), ("4个直径3.2mm安装孔", 4),
                            ("四角各留 Ø2.7 mm 安装孔", 4)):
            self.assertEqual(compile_spec(text)["project"]["pending_mounting"]["count"], count)
        for phrase in ("四角安装孔", "四角各装1个M3安装孔"):
            spec = compile_spec("板框宽 64、高 38 毫米，" + phrase +
                                "直径 2.7mm、孔心距两条相邻边各 4.5mm、禁布半径 3.2mm。J1 要换到右边正中。")
            width, height, holes = board_geometry(spec)
            self.assertEqual((width, height), (64, 38))
            self.assertEqual(holes, [dict(x_mm=x, y_mm=y, diameter_mm=2.7, keepout_mm=3.2)
                                     for y in (4.5, 33.5) for x in (4.5, 59.5)])
            self.assertEqual(spec["mechanical_and_stackup"]["edge_connectors"][0]["edge"], "right")

    def test_exclude_only_user_switches_and_usb_data(self):
        for brief in ("USB-C 供电，不要 USB-C 数据，不要用户按键，保留复位按键，去掉有源蜂鸣器",
                      "USB-C on the left edge for power only. No user buttons or active buzzer. Keep reset button."):
            spec = compile_spec("STM32F103 " + brief + "，SSD1306，地址 0x3D")
            self.assertEqual(spec["project"]["usb_mode"], "power_only")
            self.assertEqual(spec["project"]["excluded_features"], ["user_buttons", "buzzer"])
            self.assertEqual(spec["i2c_devices"][0]["addr7"], "0x3D")
            components = [p for sheet in compile_spec_to_plans(spec) for p in sheet["components"]]
            self.assertEqual([p["designator"] for p in components if p["lcsc"] == "C692461"], ["SW1", "SW2"])
            self.assertEqual(len(spec["functional_blocks"]), 2)

    def test_port_coordinates_and_inset_are_independent(self):
        for phrase, expected in (
            ("USB-C 仅供电，左边居中", ("left", 4.3, 20)),
            ("USB-C 放在右边偏上 5 mm", ("right", 55.7, 25)),
            ("USB-C 在下边 X=24mm", ("bottom", 24, 4.3)),
            ("USB-C 顶边距右边 12mm", ("top", 48, 35.7)),
            ("Power-only USB-C centered on the right edge", ("right", 55.7, 20)),
            ("USB-C on left edge 12 mm from the bottom", ("left", 4.3, 12)),
        ):
            s = compile_spec("板框 60x40mm，" + phrase + "，四角安装孔直径 3.2mm，孔中心距板边4mm，禁布直径7mm")
            p = s["mechanical_and_stackup"]["edge_connectors"][0]
            self.assertEqual((p["edge"], p["x_mm"], p["y_mm"]), expected)
            self.assertEqual(board_geometry(s)[2][-1], {"x_mm": 56, "y_mm": 36, "diameter_mm": 3.2, "keepout_mm": 3.5})

    def test_unsupported_and_contradictory_input_not_promoted(self):
        for text in ("", " ", "0 boards", "3 boards, quantity=5", "4-layer 双层板", "板框 0×20mm",
                     "板框60×40mm，板框 80x60mm", "USB-C 不用 USB-C", "no buttons, add buttons",
                     "USB-C 左边，USB-C 右边", "USB-C 只供电，也要USB数据", "USB-C 左侧 X=12mm",
                     "USB-C 下边 X=100mm", "四角安装孔直径3.2mm，距边1mm",
                     "四角安装孔直径3.2mm，距边4mm，禁布半径1.5mm"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                compile_spec(text)
        spec = compile_spec("STM32F103 USB-C 仅供电，四角各一个M3安装孔，孔心边距4mm，microSD，蓝牙，CAN 收发器")
        self.assertFalse(board_geometry(spec)[2])
        model = {"components": {}, "nets": {}}
        result = check_requirements(spec, model)
        self.assertTrue({"microSD / TF", "蓝牙 / Bluetooth", "CAN", "安装孔"} <= set(result["unverifiedFunctions"]))

    def test_negation_affects_the_compiled_schematic(self):
        text = ("5 boards, 6 x 4 cm, 2-layer STM32F103, power-only USB-C on the right edge, "
                "no OLED, buzzer or buttons, SHT40, no BLE or microSD. Four corner mounting holes, "
                "diameter 3.2mm, 4mm from each edge, keepout radius 3.5mm")
        spec = compile_spec(text)
        self.assertEqual(spec["project"]["concept_summary"], text)
        self.assertEqual(spec["project"]["usb_mode"], "power_only")
        self.assertEqual(len(board_geometry(spec)[2]), 4)
        self.assertEqual(len(spec["functional_blocks"]), 2)
        self.assertFalse(spec["project"].get("unresolved_requirements"))
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for idx, sheet in enumerate(compile_spec_to_plans(spec)):
                path = Path(tmp) / f"P{idx}_plan.json"
                path.write_text(json.dumps(sheet), encoding="utf8")
                paths.append(path)
            model = compile_plans_to_netlist(paths)
        self.assertTrue(check_requirements(spec, model)["ok"])
        self.assertNotIn("C692461", {p["lcsc"] for p in model["components"].values()})
        self.assertFalse({"USB_DM", "USB_DP", "BUZZER_PWM"} & model["nets"].keys())
        for net, count in (("NRST", 3), ("BOOT0", 2), ("SWDIO", 2), ("SWCLK", 2)):
            self.assertEqual(len(model["nets"][net]), count)
        model["components"]["SW3"] = {"lcsc": "C692461"}
        self.assertFalse(check_requirements(spec, model)["ok"])

    def test_chinese_exclusions_do_not_drop_selected_features(self):
        for text in ("不要OLED、按键、蜂鸣器、RGB灯和充电功能，只要 SHT40",
                     "禁用 OLED 与蜂鸣器，无按键，不使用电池，带 SHT40"):
            spec = compile_spec("STM32F103，USB-C 仅供电，" + text)
            self.assertEqual([b["lcsc_id"] for b in spec["functional_blocks"]], ["C8734", "C2909890"])
            self.assertIn("buttons", spec["project"]["excluded_features"])
        self.assertEqual(len(compile_spec("STM32F103 minimum size")["functional_blocks"]), 1)

    def test_discovery(self):
        for query, command in (("打印孔位模板", "fit"), ("fit.json 机械试修", "trial-draft"),
                               ("调整板框", "trial-draft"), ("板边接口位置", "fit"),
                               ("replay trial", "draft-check"), ("board fit", "fit")):
            self.assertEqual(find_tools(query, 1)[0]["subcommand"], command)


class MechanicalGeometry(unittest.TestCase):
    def setUp(self):
        self.hole = {"x_mm": 4, "y_mm": 6, "drill_mm": 2.7, "keepout_dia_mm": 7}
        spec = compile_spec("60x40mm USB-C on right edge")
        spec["mechanical_and_stackup"].update(mounting_holes=[self.hole], thickness_mm=1.2)
        self.spec = spec
        self.plan = {"board": {"width_mm": 60, "height_mm": 40}, "mounting_holes": [copy.deepcopy(self.hole)],
                     "placements": [dict(designator="J1", lcsc="C165948", x_mm=55.7, y_mm=20, rotation=90,
                                         layer="Top", w_mm=9.5, h_mm=7.6, zone="EDGE_CONNECTOR", lock=True)]}

    def test_hole_aliases_and_layer_checks(self):
        w, h, holes = board_geometry(self.spec, self.plan)
        self.assertEqual(holes, [dict(x_mm=4, y_mm=6, diameter_mm=2.7, keepout_mm=3.5)])
        text, _ = build_dxf(self.spec, self.plan)
        self.assertEqual(dxf_check.inspect(text, self.spec, self.plan), dict(widthMm=w, heightMm=h, boardSegments=4,
                            drills=1, keepouts=1, ports=["J1"], units="mm", componentEnvelopes=1))
        for before, after in (("HOLE_KEEPOUT", "MOUNTING_HOLES"), ("1.3500", "1.4000"),
                              ("60.0000", "61.0000"), ("J1", "J9"), ("51.9000", "52.0000"),
                              ("$INSUNITS\n70\n4", "$INSUNITS\n70\n1"), ("EOF", "ENDSEC"), ("30\n0.0", "30\n1.0")):
            self.assertIn(before, text)
            with self.assertRaises(ValueError):
                dxf_check.inspect(text.replace(before, after, 1), self.spec, self.plan)
        self.plan["mounting_holes"][0]["drill_mm"] = 3.2
        with self.assertRaises(ValueError):
            build_dxf(self.spec, self.plan)

    def test_all_exporters_use_same_bore_and_no_phantom_pins(self):
        svg = ET.fromstring(render_pcb_plan_svg(self.plan))
        self.assertEqual([float(e.get("r")) for e in svg.findall("{*}circle")], [42, 16.2])
        scad, meta = build_scad(self.spec, self.plan)
        self.assertEqual(meta["standoffCount"], 1)
        self.assertEqual(meta["edgePorts"][0]["edge"], "right")
        self.assertIn("[4, 6, 2.7]", scad)
        self.assertIn("PCB_THICK    = 1.2", scad)
        self.assertIn("[4, 6, 2.4500]", generate_scad("board", 60, 40, 1.2, [], [self.hole], 1))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            path.write_text(json.dumps(self.plan), encoding="utf8")
            self.assertEqual(load_components(path, None, None, None)["holes"][0]["diameter_mm"], 2.7)
        self.assertEqual(build_scad({})[1]["standoffCount"], 0)
        jig = generate_scad("board", 60, 40, 1.2, [], [], 1)
        self.assertEqual(jig.split("align_pins = [")[1].split("];")[0].strip(), "")

    def test_bad_holes_and_contradictory_units(self):
        for holes in ([self.hole, self.hole], [dict(self.hole, diameter_mm=3.2)], [dict(self.hole, x_mm=1.35)],
                      [dict(self.hole, x_mm=False)], [dict(self.hole, keepout_mm=7)],
                      [dict(self.hole, keepout_dia_mm=2)], [dict(self.hole, drill_mm=float("nan"))]):
            with self.subTest(holes=holes), self.assertRaises(ValueError):
                checked_holes(holes, 60, 40)

    def test_radial_clearance_and_rotated_fixture_envelope(self):
        hole = checked_holes([self.hole], 60, 40)[0]
        self.assertFalse(hole_conflict((7, 9, 8, 10), hole, .6))
        self.assertTrue(hole_conflict((7, 8, 8, 10), hole, .6))
        self.assertEqual(_point_hits_obstacle(7.9, 6, .6, [], [hole])[0], "HOLE_COLLISION")
        self.plan["placements"][0]["layer"] = "Bottom"
        bottom = _bottom_obstacles(self.plan)
        self.assertAlmostEqual(bottom[0]["w_mm"], 7.6)
        self.assertAlmostEqual(bottom[0]["h_mm"], 9.5)


if __name__ == "__main__":
    unittest.main()
