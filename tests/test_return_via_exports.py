"""Regression cases found in the ViaLab Pro 4.1.126 manufacturing and image exports."""
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from gerber_dfm_audit import audit_gerber
from gerber_layer_audit import audit_gerber_layers, parse_rs274x_metrics
from layout_compare import digest, read_pin_map
from layout_support import plane_gerber as gb, reexport
from sch_part_check import audit_part_pinouts
from visual_png_audit import inspect_png

LAB = ROOT / "examples/vialab"
ORIGINAL = LAB / "paired/layers.zip"
SECOND = LAB / "reexport.zip"


def png(rows):
    def chunk(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))
    header = struct.pack(">IIBBBBB", len(rows[0])//4, len(rows), 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) +
            chunk(b"IDAT", zlib.compress(b"".join(b"\x00" + row for row in rows))) + chunk(b"IEND", b""))


class ViaLabExports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def edit(self, name, old=None, new=None):
        copy = self.root / "test.zip"
        with zipfile.ZipFile(SECOND) as src, zipfile.ZipFile(copy, "w") as out:
            self.assertIn(name, src.namelist())
            for member in src.namelist():
                raw = src.read(member)
                if name == member:
                    if old is None:
                        continue
                    self.assertIn(old, raw)
                    raw = raw.replace(old, new, 1)
                out.writestr(member, raw)
        return copy

    def test_second_export_preserves_all_selected_apertures_and_layers(self):
        result = reexport.compare(ORIGINAL, SECOND)
        self.assertTrue(result["ok"])
        self.assertFalse(result["identicalBytes"])
        self.assertEqual(len(result["members"]), 17)
        self.assertEqual(sum(d["status"] == "identical" for d in result["members"]), 2)
        for name in gb.INNER.values():
            with self.subTest(name):
                archive = self.edit(name, b"%ADD10C,0.2032", b"%ADD10C,0.2031")
                self.assertEqual(reexport.compare(ORIGINAL, archive)["changed"], [name])
                with self.assertRaises(ValueError):
                    reexport.compare(ORIGINAL, self.edit(name))
        self.assertEqual(reexport.compare(ORIGINAL, self.edit(gb.CUSTOM))["changed"], [gb.CUSTOM])

    def test_published_download_is_the_same_native_board_and_assembly_review(self):
        with zipfile.ZipFile(LAB/"ViaLab.zip") as pack:
            self.assertIsNone(pack.testzip())
            def read(name):
                return pack.read("ViaLab/" + name)
            lines = read("SHA256SUMS").decode().splitlines()
            sums = {row[66:]: row[:64] for row in lines}
            self.assertEqual(len(sums), len(lines))
            self.assertCountEqual(pack.namelist(), ["ViaLab/" + k for k in [*sums, "SHA256SUMS"]])
            for name, sha in sums.items():
                self.assertEqual(digest(read(name)), sha, name)
            for p in (LAB/"paired").rglob("*"):
                if p.is_file():
                    self.assertEqual(p.read_bytes(), read(p.relative_to(LAB/"paired").as_posix()))
            self.assertEqual(read("exports/ViaLab_Gerber.zip"), SECOND.read_bytes())
            self.assertEqual(read("schematic/ViaLab_P1.png"), (LAB/"ViaLab-P1.png").read_bytes())
            self.assertEqual(read("preview/3D.png"), (LAB/"ViaLab-3D.png").read_bytes())
            table = read_pin_map(read("schematic.net"))
            for name in ("schematic/ViaLab_NET.net", "exports/ViaLab_PCB.net"):
                actual = read_pin_map(read(name))
                self.assertEqual(table.keys(), actual.keys())
                for k in table:
                    self.assertCountEqual(table[k], actual[k])
            review = json.loads(read("verification/assembly/trial.json"))
            self.assertEqual(review["decision"], "keep")
            self.assertEqual(digest(read("verification/assembly/gate.json")), review["gateSha256"])
            self.assertEqual(digest(read("verification/assembly/candidate/release.zip")), review["sha256"])
            self.assertTrue(json.loads(read("verification/schematic-drc.json"))["drc"]["passed"])
            self.assertTrue(json.loads(read("verification/assembly/recheck.json"))["ok"])
            self.assertIn(b"<!doctype html>", read("index.html"))
            for label in re.findall(r'href="([^"]+)"', read("index.html").decode()):
                self.assertIn(label, sums)

    def test_conservative_fallback_rechecks_definitions_if_dialect_unknown(self):
        with zipfile.ZipFile(SECOND) as z:
            bottom = z.read(gb.BOTTOM).decode("ascii")
        self.assertEqual(parse_rs274x_metrics(bottom)["minFeature_mm"], .0265)
        stats = parse_rs274x_metrics(bottom, gb.BOTTOM)
        self.assertEqual(stats["minFeature_mm"], .254)
        self.assertEqual(stats["unusedDefinitionsIgnored"], 1)
        for variant in (bottom.replace("4.1.126", "5.0"), bottom.replace("M02*", "G54D999*\nM02*")):
            self.assertEqual(parse_rs274x_metrics(variant, gb.BOTTOM)["minFeature_mm"], .0265)
        self.assertTrue(audit_gerber_layers(SECOND, 4, None, None)["ok"])
        thin = self.edit(gb.BOTTOM, b"C,0.254*%", b"C,0.02*%")
        self.assertFalse(audit_gerber_layers(thin, 4, None, None)["ok"])

    def test_drill_subset_must_match_exactly(self):
        info, err, warn = audit_gerber(SECOND, 4, 50.8, 33.02, .001, .3)
        self.assertEqual((err, warn), ([], []))
        self.assertEqual(info["drill"]["viaDrills"], 11)
        self.assertEqual(info["drill"]["drillHits"], 20)
        self.assertEqual(info["drill"]["rawDrillHits"], 31)
        for old, new in ((b"T01C0.30480", b"T01C0.30481"), (b"X26.416Y11.176", b"X26.416Y11.17599")):
            _, errors, _ = audit_gerber(self.edit(gb.VIA, old, new), 4, 50.8, 33.02, .001, .3)
            self.assertIn("Via drill centres", " ".join(errors))

    def test_transparent_colour_is_invisible_and_black_sheet_ink_is_visible(self):
        path = self.root / "test.png"
        hidden = b"\x00\x00\x00\x00"
        for ink, visible in [(b"\0\0\0\xff", True), (b"\0\0\0\x80", True),
                             (b"\xff\0\0\0", False), (b"\xff\xff\xff\xff", False)]:
            path.write_bytes(png([(hidden + ink)*5]*8))
            self.assertEqual(inspect_png(path, 10, 8, .8)["ok"], visible)
        self.assertTrue(inspect_png(LAB/"ViaLab-P1.png", 640, 400, .8)["ok"])

    def test_ti_dbv_supply_and_ground(self):
        source = LAB/"P1-plan.json"
        check = audit_part_pinouts([source])
        self.assertTrue(check["ok"])
        self.assertEqual(check["warningCount"], 0)
        self.assertEqual({p["designator"] for p in check["parts"]}, {"U1", "U2"})
        plan = json.loads(source.read_bytes())
        for group in plan["sideStubs"]:
            if group["comp"] == "U1":
                for pin in group["pins"]:
                    if pin["pin"] == "5":
                        pin["net"] = "GND"
        changed = self.root / "reversed.json"
        changed.write_text(json.dumps(plan), encoding="utf8")
        self.assertFalse(audit_part_pinouts([changed])["ok"])
