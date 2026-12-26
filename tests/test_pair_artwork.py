"""Independent check on the four teaching Gerbers. No PCB snapshots or planner imports."""

import itertools
import math
import re
import unittest
import zipfile
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "examples/pairlab"


def read_top(name):
    # Exact native format of these four exports only, in 10 nm ticks.
    with zipfile.ZipFile(FOLDER / (name + ".layers.zip")) as z:
        assert z.testzip() is None
        text = z.read("Gerber_TopLayer.GTL").decode("ascii")
    assert "%MOMM*%" in text and "%FSLAX45Y45*%" in text and "%ADD12C,0.254*%" in text
    lines = text.split("G04 Track Start*")[1].split("G04 Track End*")[0].strip().splitlines()
    assert lines.pop(0) == "G54D12*"
    paths = {}
    for cmd in lines:
        m = re.fullmatch(r"G01X(\d+)Y(\d+)D0([12])\*", cmd)
        assert m, cmd
        x, y, action = map(int, m.groups())
        if action == 2:
            assert x == 317500 and y not in paths
            points = paths[y] = []
        points.append((x, y))
    assert set(paths) == {1879600, 1625600, 762000, 508000}
    assert all(path[-1] == (3746500, y) for y, path in paths.items())
    return paths


class IndependentArtwork(unittest.TestCase):
    def test_horizontal_neighbour_from_native_plot_commands(self):
        seen = []
        for case, expected in [
            ("nearLong", [685800]),
            ("nearShort", [203200]),
            ("nearSplit", [215900, 215900]),
            ("nearFar", []),
        ]:
            paths = read_top(case)
            a = paths[1625600]
            b = paths[762000]
            # A_N dips close to B_P only above this exact horizontal plateau.
            self.assertEqual(b[2:4], [(546100, 660400), (3517900, 660400)])
            spans = [
                x2 - x1
                for (x1, y1), (x2, y2) in itertools.pairwise(a)
                if y1 == y2 and 546100 <= x1 < x2 <= 3517900 and 0 <= y1 - 660400 - 25400 <= 40000
            ]
            self.assertEqual(spans, expected)
            for path in (paths[1879600], a):
                self.assertTrue(all(x2 > x1 for (x1, _), (x2, _) in itertools.pairwise(path)))
            lengths = [sum(map(math.dist, v, v[1:])) / 100000 for v in (paths[1879600], a)]
            self.assertAlmostEqual(*lengths)
            seen.append((b, paths[508000], lengths[0], min(y for _, y in a) - 660400 - 25400))
        self.assertEqual(seen[0][:2], seen[1][:2])
        self.assertTrue(all(s[:2] == seen[0][:2] for s in seen))
        self.assertAlmostEqual(seen[0][2], seen[1][2])
        self.assertAlmostEqual(seen[0][2], 43.54850155, places=7)
        self.assertEqual([s[-1] for s in seen], [25400, 25400, 25400, 101600])
