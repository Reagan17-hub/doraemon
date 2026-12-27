"""Re-export a saved teaching board versus moving its capacitor or changing a used aperture."""

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from layout_support import plane_gerber as gb
from layout_support import reexport as same
from skill_router import find_tools

EX = ROOT / "examples/looplab"
A = EX / "large-left.layers.zip"
B = EX / "large-reexport.layers.zip"


class Reexport(unittest.TestCase):
    def test_find_explicit_reexport(self):
        for label in ("同一块板两次出图", "Gerber 重导", "光圈编号变化", "Gerber re-export"):
            self.assertEqual(find_tools(label, 1)[0]["subcommand"], "gerber-diff")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.edited = self.directory / "另存.zip"
        self.output = self.directory / "复验.html"

    def mutate(self, key, old, new):
        with zipfile.ZipFile(A) as z, zipfile.ZipFile(self.edited, "w") as out:
            self.assertIn(key, z.namelist())
            for member in z.namelist():
                raw = z.read(member)
                if member == key:
                    self.assertIn(old, raw)
                    if new is None:
                        continue
                    raw = raw.replace(old, new, 1)
                out.writestr(member, raw)
        return self.edited

    def test_actual_second_export_and_no_clobber(self):
        result = same.check(SimpleNamespace(before=A, after=B, out_html=self.output))
        self.assertFalse(result["identicalBytes"])
        self.assertEqual(result["decision"], "match")
        self.assertEqual(len(result["members"]), 7)
        for row in result["members"]:
            self.assertEqual(row["status"], "sameCommands")
            self.assertEqual(row["before"]["resolvedSha256"], row["after"]["resolvedSha256"])
        self.assertIn(result["afterSha256"], self.output.read_text(encoding="utf-8"))
        with self.assertRaises((FileExistsError, ValueError)):
            same.check(SimpleNamespace(before=A, after=A, out_html=self.output))
        self.assertTrue(same.compare(A, A)["identicalBytes"])

    def test_only_active_ink_changes_vs_moved_capacitor(self):
        self.assertEqual(same.compare(EX / "left.layers.zip", B)["changed"], [gb.SILK])
        delta = same.compare(EX / "large.layers.zip", B)
        self.assertFalse(delta["ok"])
        self.assertEqual(set(delta["changed"]), {gb.TOP, gb.SILK, gb.MASK})

    def test_no_rounding_or_ignoring_used_apertures_and_drills(self):
        pairs = [
            (gb.TOP, b"0.3048*%", b"0.30481*%"),
            (gb.SILK, b"0.1778*%", b"0.17781*%"),
            (gb.VIA, b"X13.93952", b"X13.93953"),
        ]
        for key, old, new in pairs:
            with self.subTest(member=key):
                changed = same.compare(A, self.mutate(key, old, new))
                self.assertEqual(changed["changed"], [key])
                self.assertEqual(changed["decision"], "review")

    def test_unknown_commands_missing_members_and_implicit_d_codes_stop(self):
        for data in (b"D10*", b"%LPD*%", b"G54D987*", b"%ADD10C,0.1*%", b"G36*", b"M01*"):
            with self.subTest(command=data), self.assertRaises(ValueError):
                same.compare(A, self.mutate(gb.TOP, b"M02*", data + b"\nM02*"))
        with self.assertRaises(ValueError):
            same.compare(A, self.mutate(gb.PTH, b"M30", None))

    def test_other_members_require_identical_content(self):
        for sample in (b'{"ok":true}', b'{"ok":false}'):
            self.assertEqual(same.resolve("FlyingProbeTesting.json", sample), (sample, 0))
        with zipfile.ZipFile(A) as z, zipfile.ZipFile(self.edited, "w") as out:
            for k in z.namelist():
                out.writestr(k, z.read(k))
            out.writestr("FlyingProbeTesting.json", b"{}")
        change = same.compare(A, self.edited)
        self.assertEqual(change["changed"], ["FlyingProbeTesting.json"])
        self.assertFalse(change["ok"])
