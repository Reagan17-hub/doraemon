"""Registration, mismatched archives and native geometry for JLCEDA 4.1.126."""

import io
import sys
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from layout_compare import Layout, digest
from layout_support import plane_binding as pb
from layout_support import plane_gerber as gb

EX = ROOT / "examples/pulselab/plane"


def read_pair(key):
    return Layout.load(EX / (key + ".json")), (EX / (key + ".layers.zip")).read_bytes()


def repack(data, name=None, replace=None, extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(buf, "w") as new:
        for path in old.namelist():
            value = old.read(path)
            if path == name:
                if replace is None:
                    continue
                before, after = replace
                assert before in value, before
                value = value.replace(before, after, 1)
            new.writestr(path, value)
        if extra:
            new.writestr(extra, b"unexpected")
    return buf.getvalue()


class Gerber(unittest.TestCase):
    def setUp(self):
        self.view, self.zip = read_pair("notch")
        self.files = gb.files(self.zip)
        self.board = self.files[gb.BOTTOM]

    def test_route_and_drill_registration_all_examples(self):
        refs = []
        for key in ["notch", "bridge", "edge", "detour", "mixed"]:
            data, archive = read_pair(key)
            plane, meta = pb.load_plane(data, archive, "GND")
            self.assertEqual(meta["pads"], 25)
            self.assertEqual(meta["drillCount"], 8 if key == "mixed" else 4)
            self.assertEqual(meta["groundAnchors"], 5 if key == "mixed" else 1)
            self.assertEqual(len(plane.rings), 4)
            refs.append(meta["referenceSha256"])
        self.assertEqual(len(set(refs[:4])), 1)
        self.assertNotEqual(refs[0], refs[-1])

    def test_no_mixed_pair(self):
        _, other = read_pair("bridge")
        with self.assertRaisesRegex(ValueError, "Mixed"):
            pb.load_plane(self.view, other, "GND")
        self.view.data["captured_at"] = "other"
        with self.assertRaisesRegex(ValueError, "Mixed"):
            pb.load_plane(self.view, self.zip, "GND")

    def test_unbound_stop(self):
        self.view.data.pop("planeExport")
        with self.assertRaisesRegex(ValueError, "paired"):
            pb.load_plane(self.view, self.zip, "GND")

    def test_unknown_zip_members_and_parent_components(self):
        for path in (
            "nested/test.txt",
            "Drill_NPTH.DRL",
            "../outside.txt",
            "Z.G1",
            "gerber_toplayer.gtl",
            "C:copy.json",
            "bad.json.",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                gb.files(repack(self.zip, extra=path))

    def test_per_layer_limits(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(gb.TOP, b"0" * (1 + (8 << 20)))
        with self.assertRaisesRegex(ValueError, "compression"):
            gb.files(buf.getvalue())

    def test_refuse_coordinate_and_polarity_changes(self):
        for text in [
            self.board.replace("MOMM", "MOIN"),
            self.board.replace("X45Y45", "X46Y46"),
            self.board.replace("G36*", "%LPC*%\nG36*"),
            self.board.replace("G36*", "G36*\nG36*"),
            self.board.replace("Reflected: No", "Reflected: Yes"),
            self.board.replace("G37*", "G37*\nM02*"),
            self.board.replace("M02*", ""),
            self.board.replace("G54D10*", "G54D99*"),
            self.board.replace("G75*", "G74*"),
            self.board.replace("G37*", "G37*\n%LMY*%"),
        ]:
            with self.assertRaises(ValueError):
                gb.artwork(text, "BottomLayer")

    def test_unsupported_drawing_and_arc(self):
        for text in [
            self.board.replace("J0D01*", "J14930D01*", 1),
            self.board.replace("G03", "G01", 1),
            self.board.replace("G01", "G02", 1),
            self.board.replace("G54D10*", ""),
            self.board.replace("G36*", "G90*\nG36*"),
            self.board.replace("G04 Copper End*", ""),
        ]:
            with self.assertRaises(ValueError):
                gb.artwork(text, "BottomLayer")

    def test_wrong_file_type(self):
        with self.assertRaisesRegex(ValueError, "Wrong"):
            gb.artwork(self.files[gb.TOP], "BottomLayer")
        self.assertRaises(ValueError, gb.files, repack(self.zip, gb.OUTLINE))

    def test_drills_are_metric_absolute_and_not_repeated(self):
        text = self.files[gb.PTH]
        for value in [
            text.replace("G90", "G91"),
            text.replace("METRIC", "INCH"),
            text.replace("M30", "X2.032Y10.668\nM30"),
            text.replace("M30", "G85\nM30"),
            text.replace(";TYPE=PLATED", ";TYPE=NON_PLATED"),
        ]:
            with self.assertRaises(ValueError):
                gb.drills(value)

    def tamper(self, name, replacement, expected):
        data = repack(self.zip, name, replacement)
        # A regenerated ZIP checksum is no substitute for geometry checks.
        self.view.data["planeExport"]["gerberSha256"] = digest(data)
        with self.assertRaisesRegex(ValueError, expected):
            pb.load_plane(self.view, data, "GND")

    def test_no_missing_plated_drills(self):
        self.tamper(gb.PTH, None, "PTH drill")

    def test_outline(self):
        self.tamper(gb.OUTLINE, (b"X2540000", b"X2540100"), "Outline")

    def test_mismatched_track(self):
        self.tamper(gb.TOP, (b"X1485896Y542289", b"X1485896Y542290"), "track geometry")

    def test_mismatched_pad(self):
        self.tamper(gb.TOP, (b"X1485900Y542290", b"X1475900Y542290"), "pad")

    def test_mismatched_grids(self):
        self.tamper(gb.BOTTOM, (b"X843280Y411480", b"X843200Y411480"), "vertices|region")

    def test_changing_rim(self):
        self.tamper(gb.BOTTOM, (b"G03X833120", b"G02X833120"), "arc")

    def test_removing_only_intermediate_arc_vertices_is_detected(self):
        bottom = gb.artwork(self.board, "BottomLayer")
        del bottom.rings[0][2:4]
        with self.assertRaisesRegex(ValueError, "outside the native rim"):
            pb.check_fill(self.view.data["planeExport"]["pour"], bottom)

    def test_stale_fill_after_moving_only_the_boundary(self):
        for path in (
            [20, 20, "L", 20, 680, 980, 680, 980, 20, 450, 20, 450, 300, 420, 300, 420, 20, 20, 20],
            [40, 40, "L", 40, 660, 960, 660, 960, 40, 40, 40],
        ):
            view = deepcopy(self.view)
            view.data["pours"][0]["boundary_mil"] = path
            view.data["planeExport"]["snapshotSha256"] = pb.sha(
                {k: v for k, v in view.data.items() if k != "planeExport"}
            )
            with self.assertRaisesRegex(ValueError, "saved pour boundary"):
                pb.load_plane(view, self.zip, "GND")

    def test_via_subset_must_match(self):
        self.tamper(gb.VIA, (b"C0.30505", b"C0.30000"), "subset")

    def test_cannot_merge_same_position(self):
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            pb.register(
                [dict(x_mm=0, y_mm=0), dict(x_mm=0.001, y_mm=0)], [((0, 0), 1), ((0.001, 0), 2)], "pad"
            )

    def test_pour_and_layers(self):
        for patch in [dict(rebuilt=False), dict(preserveSilos=True), dict(net="other"), dict(fill="grid")]:
            view = deepcopy(self.view)
            view.data["pours"][0].update(patch)
            view.data["planeExport"]["snapshotSha256"] = pb.sha(
                {k: v for k, v in view.data.items() if k != "planeExport"}
            )
            with self.assertRaisesRegex(ValueError, "solid"):
                pb.load_plane(view, self.zip, "GND")
        self.assertRaises(ValueError, pb.load_plane, self.view, self.zip, "3V3")

    def test_bad_api_shapes(self):
        for value in ("ARC", True, 2):
            view = deepcopy(self.view)
            view.data["planeExport"]["pour"]["fills"][0]["path"][0][0] = value
            with self.assertRaises(ValueError):
                pb.load_plane(view, self.zip, "GND")

    def test_thermal_width_and_missing_ground_contact(self):
        view = deepcopy(self.view)
        view.data["planeExport"]["pour"]["fills"][-1]["strokeWidth"] = 0.75
        with self.assertRaisesRegex(ValueError, "Thermal"):
            pb.load_plane(view, self.zip, "GND")
        top = gb.artwork(self.files[gb.TOP], "TopLayer")
        bottom = gb.artwork(self.board, "BottomLayer")
        top.vias.clear()
        bottom.vias.clear()
        holes = gb.drills(self.files[gb.PTH])
        del holes[(12.92501, 6.50822)]
        view.data["vias"].clear()
        with self.assertRaisesRegex(ValueError, "reference annulus"):
            pb.terminals(view, "GND", top, bottom, holes, None)
