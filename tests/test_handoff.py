"""Offline checks for actual connector contacts, addresses, GPIO identities and file drift."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from bringup_fw_gen import generate_arduino, generate_micropython
from bringup_testplan import generate_testplan, render_markdown as bench_md
from bus_addr_audit import audit_buses, render_markdown as bus_md
from concept_to_spec import compile_spec
from fw_scaffold_gen import PLATFORMIO_ENTRY, render_platformio_ini
from gen_board_header import generate_py_pins, generate_c_header
from harness_gen import _extract_connectors, render_svg
from pcb_place_planner import edge_pose, mechanical_issues, render_pcb_plan_svg
from pcb_dxf_export import build_dxf
from skill_router import find_tools

CONCEPT = "我想做5块 60x40 mm 双层 USB-C 仅供电的 STM32F103C8T6 温湿度计，指定 SHT40，外接 I²C OLED"


class Handoff(unittest.TestCase):
    def test_external_module_address_not_invented(self):
        spec = compile_spec(CONCEPT)
        audit = audit_buses(spec)
        self.assertEqual([(d["part"], d["addr7Hex"]) for d in audit["i2cDevices"]], [("SHT40", "0x44")])
        self.assertEqual(len(audit["unverifiedDevices"]), 1)
        for output in (bus_md(audit), bench_md(generate_testplan(spec))):
            self.assertIn("OLED", output)
            self.assertIn("REVIEW", output)
            self.assertIn("0x44", output)
            self.assertNotIn("0x3C", output)
            self.assertNotIn("USB Enumeration", output)

    def test_address_and_pixels_are_not_board_dimensions(self):
        for label in ("OLED 地址为 0x3D", "OLED @0x3D", "SSD1306 OLED (address: 0x3D)"):
            spec = compile_spec(f"STM32F103 USB-C power only, 128x64 {label}, SHT40, 60 x 40 mm")
            self.assertEqual(spec["mechanical_and_stackup"]["width_mm"], 60)
            devices = audit_buses(spec)
            self.assertFalse(devices["unverifiedDevices"])
            self.assertEqual({d["addr7Hex"] for d in devices["i2cDevices"]}, {"0x3D", "0x44"})
            self.assertIn("0x3D", bench_md(generate_testplan(spec)))
        for label in ("OLED 0x3C", "128x64 OLED", "分辨率 240x135"):
            self.assertEqual(compile_spec(label)["mechanical_and_stackup"]["width_mm"], 65)
        for label in ("OLED 0x80", "OLED 0x3C/0x3D"):
            with self.assertRaises(ValueError):
                compile_spec(label)

    def test_explicit_devices_and_separate_buses(self):
        spec = compile_spec(CONCEPT)
        spec["i2c_devices"] = [{"bus": "I2C1", "part": "OLED", "addr7": 61}]
        results = audit_buses(spec)
        self.assertEqual({(d["source"], d["addr7Hex"]) for d in results["i2cDevices"]},
                         {("spec", "0x3D"), ("catalog", "0x44")})
        self.assertFalse(results["unverifiedDevices"])
        a = {"part": "AHT20", "addr7": "0x38", "bus": "I2C1"}
        self.assertTrue(audit_buses({"i2c_devices": [a, dict(a, bus="I2C2")]})["ok"])
        self.assertFalse(generate_testplan({"i2c_devices": [a, a]})["ok"])
        ambiguous = {"functional_blocks": [{"name": "Sensor", "part_model": "SHT30 / AHT20", "interfaces": ["I2C"]}]}
        self.assertFalse(audit_buses(ambiguous)["i2cDevices"])
        for data in ([None], {"x": 5}, [dict(a, alts="0x33")], *[[dict(a, addr7=v)] for v in (-1, 128, "0x100", True, 3.5, None)]):
            with self.subTest(data=data):
                self.assertFalse(audit_buses({"i2c_devices": data})["ok"])

    def test_alternatives_must_work_across_the_whole_bus(self):
        pair = audit_buses(cli_devices=["SSD1306", "SSD1306"])
        self.assertTrue(pair["ok"] and pair["warnings"])
        self.assertEqual(pair["collisions"][0]["severity"], "WARN")
        triple = audit_buses(cli_devices=["SSD1306"] * 3)
        self.assertFalse(triple["ok"])
        self.assertEqual(triple["collisions"][0]["severity"], "ERROR")
        spec = {"i2c_devices": [{"part": "Other", "addr7": "0x69"}]}
        self.assertFalse(audit_buses(spec, ["MPU6050", "DS3231"])["ok"])

    def test_order_codes_are_fixed_not_address_straps(self):
        report = audit_buses(cli_devices=["SHT40-AD1B-R2", "SHT40-BD1B-R2", "SHT40-CD1B-R3"])
        self.assertEqual([d["addr7Hex"] for d in report["i2cDevices"]], ["0x44", "0x45", "0x46"])
        self.assertFalse(report["warnings"] or report["errors"])
        for query in ("SHT40", "SHT40-UNKNOWN"):
            self.assertTrue(audit_buses(cli_devices=[query])["unverifiedDevices"])
        spec = compile_spec(CONCEPT)
        spec["i2c_devices"] = [{"part": "SHT40", "addr7": "0x45"}]
        self.assertFalse(audit_buses(spec)["ok"])

    def test_micropython_uses_the_actual_port(self):
        settings = {}
        pin_names = types.SimpleNamespace(B6=object(), B7=object())

        class Pin:
            cpu = pin_names

            def __init__(self, name):
                self.name = name

        class SoftI2C:
            def __init__(self, **kwargs):
                settings.update(kwargs)

            def scan(self):
                return [0x44]

        scope = {"__name__": "test_board"}
        fake = types.SimpleNamespace(Pin=Pin, SoftI2C=SoftI2C)
        with patch.dict(sys.modules, {"machine": fake}):
            exec(generate_micropython(compile_spec(CONCEPT)), scope)
        output = io.StringIO()
        with patch("time.sleep", side_effect=StopIteration), contextlib.redirect_stdout(output):
            with self.assertRaises(StopIteration):
                scope["run_bringup"]()
        self.assertIs(settings["scl"].name, pin_names.B6)
        self.assertIs(settings["sda"].name, pin_names.B7)
        self.assertIn("0x44", output.getvalue())

    def test_firmware_targets_and_syntax(self):
        spec = compile_spec(CONCEPT)
        src = generate_arduino(spec)
        self.assertIn("Wire.setSDA(PB7);", src)
        self.assertIn("Wire.setSCL(PB6);", src)
        self.assertLess(src.index("Wire.setSCL"), src.index("Wire.begin();"))
        self.assertIn("board = genericSTM32F103C8\n", render_platformio_ini(spec))
        self.assertNotIn("CDC", render_platformio_ini(spec))
        self.assertIn("#include <Wire.h>", PLATFORMIO_ENTRY)
        spec["project"].update(project_name='A "B"\nline', friendly_name="*/\nBad banner")
        pins = {}
        exec(generate_py_pins(spec, "01234567"), pins)
        self.assertEqual(pins["PINS"]["I2C1_SCL"], "PB6")
        self.assertNotIn("\nBad banner", generate_c_header(spec, "01234567"))
        spec["pin_allocation"] = {"mcu": "ESP32-S3", "pins": [
            {"bus": "I2C1", "role": "SDA", "net": "SDA", "mcu_pin": "GPIO8"},
            {"bus": "I2C1", "role": "SCL", "net": "SCL", "mcu_pin": "IO9"},
        ]}
        self.assertIn("Wire.begin(8, 9);", generate_arduino(spec))
        self.assertIn("scl=Pin(9), sda=Pin(8)", generate_micropython(spec))
        spec["pin_allocation"]["mcu"] = "unknown"
        self.assertNotIn("board =", render_platformio_ini(spec))
        self.assertIn("REVIEW", render_platformio_ini(spec))

    def test_bad_or_duplicate_pin_aliases_do_not_drive_hardware(self):
        for mp in ("PB6", "PB16", "TXD0", "GPIO6", "", None):
            spec = compile_spec(CONCEPT)
            spec["pin_allocation"]["pins"][-1]["mcu_pin"] = mp
            self.assertTrue(generate_arduino(spec).startswith("#error"))
            self.assertIn("raise RuntimeError", generate_micropython(spec))
        spec = compile_spec(CONCEPT)
        pins = spec["pin_allocation"]["pins"]
        pins.append(dict(pins[-1], mcu_pin="PA3"))
        self.assertIn("Multiple assignments", generate_micropython(spec))
        pins[-1].update(bus='I2C"\nalt')
        self.assertIn("Invalid bus name", generate_arduino(spec))
        pins.pop()
        pins[-1]["role"], pins[-2]["role"] = pins[-2]["role"], pins[-1]["role"]
        self.assertIn("conflicts", generate_micropython(spec))

    def test_platformio_profiles_do_not_leak_memory_or_usb_settings(self):
        spec = compile_spec("ESP32-S3 USB-C power only SHT40")
        self.assertIn("N16R8", str(spec["project"]["assumptions"]))
        for concept in ("ESP32-S3-WROOM-1-N8", "ESP32-S3-MINI-1", "ESP32-S3 N8R2", "nRF52840", "ESP32-S33"):
            with self.subTest(concept=concept), self.assertRaises(ValueError):
                compile_spec(concept)
        named = compile_spec("ESP32-S3-WROOM-1-N16R8, SHT40")
        self.assertEqual(named["pin_allocation"]["mcu"], "ESP32-S3-WROOM-1-N16R8")
        ini = render_platformio_ini(spec)
        for field in ("espressif32@6.12.0", "board_build.arduino.memory_type = qio_opi",
                      "board_upload.flash_size = 16MB", "board_build.partitions = default_16MB.csv",
                      "-DBOARD_HAS_PSRAM"):
            self.assertIn(field, ini)
        self.assertNotIn("USB_CDC", ini)
        spec["pin_allocation"]["mcu"] = "ESP32-S3-WROOM-1-N8"
        plain = render_platformio_ini(spec)
        for field in ("qio_opi", "16MB", "BOARD_HAS_PSRAM"):
            self.assertNotIn(field, plain)
        spec["pin_allocation"]["mcu"] = "ESP32-S33"
        self.assertIn("REVIEW", render_platformio_ini(spec))
        pico = compile_spec("RP2040 SHT40 USB-C power only")
        self.assertIn("board = pico\n", render_platformio_ini(pico))
        self.assertIn("PIN_WIRE_SDA == 4 && PIN_WIRE_SCL == 5", generate_arduino(pico))

    def test_harness_does_not_invent_pins_or_hide_conflicts(self):
        spec = compile_spec(CONCEPT)
        connectors = _extract_connectors(spec, [])
        self.assertEqual([(c["designator"], c["pins"]) for c in connectors], [("J1", [])])
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "legacy.json"
            long_net = "TEST_SIGNAL_WITH_A_LONG_LABEL_AND_SUFFIX_A"
            plan = {"parts": [{"designator": "J2", "pinNets": {"10": long_net, "2": "GND"}}]}
            path.write_text(json.dumps(plan), encoding="utf-8")
            connectors = _extract_connectors({}, [path])
            self.assertEqual([pin["pin"] for pin in connectors[0]["pins"]], ["2", "10"])
            svg = ET.fromstring(render_svg("A & B", connectors))
            self.assertIn(long_net, "".join(svg.itertext()))
            plan.update(nets=[{"name": "VBAT", "pins": ["J2.2"]}])
            path.write_text(json.dumps(plan), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "J2.2"):
                _extract_connectors({}, [path])

    def test_rotated_connector_and_hole_geometry(self):
        self.assertEqual(edge_pose({"edge": "left"}, 60, 40, (10, 6)), (3.5, 20, 270))
        self.assertEqual(edge_pose({"edge": "right"}, 60, 40, (10, 6)), (56.5, 20, 90))
        self.assertEqual(edge_pose({"x_mm": -0.5, "y_mm": 22}, 60, 40, (10, 6))[:2], (-0.5, 22))
        hole = {"x_mm": 32, "y_mm": 11, "diameter_mm": 2.4, "keepout_mm": 4.2}
        spec = {"mechanical_and_stackup": {"mounting_holes": [hole], "edge_connectors": [
            {"designator": "J1", "rotation": 90, "x_mm": 56.5, "y_mm": 20, "layer": "Top"}]}}
        item = {"designator": "J1", "w_mm": 10, "h_mm": 6, "rotation": 90, "x_mm": 56.5, "y_mm": 20,
                "lcsc": "C165948", "layer": "Top", "zone": "EDGE_CONNECTOR", "lock": True}
        plan = {"board": {"width_mm": 60, "height_mm": 40}, "mounting_holes": [hole], "placements": [item]}
        self.assertEqual(mechanical_issues(spec, plan), [])
        svg = render_pcb_plan_svg(plan)
        self.assertIn('r="14.4"', svg)
        self.assertIn('r="50.4"', svg)
        text, counts = build_dxf(spec, plan)
        self.assertIn("53.5000\n20\n15.0000", text)
        self.assertEqual(counts["outlineSegs"], 4)
        item.update(layer="Bottom")
        self.assertIn("layer", str(mechanical_issues(spec, plan)))

    def test_router(self):
        self.assertIn("trial-handoff", str(find_tools("交付文件试修", limit=1)))


if __name__ == "__main__":
    unittest.main()
