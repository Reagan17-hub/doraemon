"""Replay the independent Pro IPC export. All negative controls stay in memory."""

import hashlib
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import series_trial
from layout_compare import Layout
from layout_support.ipc_witness import audit

EX = ROOT / "examples/serieslab"
IPC = EX / "near.ipc"
RAW = IPC.read_bytes()
LINES = RAW.splitlines()
DRV = next(s for s in LINES if s.startswith(b"378DRV"))
VIA = next(s for s in LINES if b"VIA   -" in s)
CONT = next(s for s in LINES if s.startswith(b"078"))


def sample():
    return Layout.load(EX / "near.json")


class IpcWitness(unittest.TestCase):
    def setUp(self):
        self.board = sample()

    def reject_edits(self, cases):
        for old, new in cases:
            with self.subTest(old=old, new=new):
                self.assertIn(old, RAW)
                with self.assertRaises(ValueError):
                    audit(self.board, RAW.replace(old, new, 1))

    def test_native_export_and_raw_identity(self):
        for raw in (RAW, b"\xef\xbb\xbf" + b"\r\n".join(LINES), RAW.replace(b"SeriesLab", "实验".encode())):
            row = audit(self.board, raw)
            self.assertEqual((row["pads"], row["vias"], row["tracks"], row["noConnects"]), (24, 2, 34, 2))
            self.assertEqual(row["ipcSha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(row["gridMm"], 0.00254)
            self.assertTrue(row["limits"])
            self.assertEqual(json.loads(json.dumps(row, allow_nan=False)), row)

    def test_modal_restart_and_reversed_segment_have_same_inventory(self):
        expanded = RAW.replace(CONT, b"078 X6762Y4374\n078 X6012Y4374")
        expanded = expanded.replace(DRV, DRV.replace(b"X6012Y3626 X6753", b"X6753Y3626 X6012Y3626"))
        self.assertEqual(audit(self.board, expanded)["tracks"], 34)
        # A continuation can be folded back into its original coordinate list.
        self.assertEqual(audit(self.board, RAW.replace(b"\n078 ", b" "))["tracks"], 34)
        split = RAW.replace(DRV, DRV.replace(b" X6753", b"\n078 X6753"))
        self.assertEqual(audit(self.board, split)["tracks"], 34)

    def test_non_target_network_is_checked_as_well(self):
        self.reject_edits(
            [
                (b"378GND", b"378OUT"),
                (b"L01 X140", b"L01 X141"),
                (b"L01 X140", b"L02 X140"),
                (b"X6762Y4374", b"X6763Y4374"),
                (b"Y6450  X1750", b"Y6451  X1750"),
                (b"X1750Y7200", b"X1750Y7201"),
                (b"X1000Y5000", b"Y5000"),
                (b"378V3V3", b"379V3V3"),
                (b"078 ", b"079 "),
                (CONT + b"\n", b""),
                (CONT, b"078 "),
                (CONT, b"078 X6762Y4374Z0 X6012"),
                (CONT, b"078 X6762Y4374 X6762"),
                (DRV, DRV.replace(b"X6012Y3626", b"X6012")),
                (DRV, DRV.replace(b" X6753", b"")),
                (DRV, DRV + b"\n" + DRV),
                (DRV + b"\n", b""),
                (DRV, b"078 X6012Y3626 X6753"),
                (b"389BOARD_EDGE", DRV.rsplit(b" ", 1)[0] + b"\n389BOARD_EDGE"),
            ]
        )

    def test_deleting_or_duplicating_any_native_record_is_rejected(self):
        for index, line in enumerate(LINES):
            for replacement in ([], [line, line]):
                with self.subTest(record=index + 1, copies=len(replacement)):
                    changed = LINES[:index] + replacement + LINES[index + 1 :]
                    with self.assertRaises(ValueError):
                        audit(self.board, b"\n".join(changed))

    def test_pad_identity_net_nc_diameter_rotation_and_layer(self):
        pin = next(s for s in LINES if s.startswith(b"327DRV"))
        self.reject_edits(
            [
                (b"327N/C", b"327GND"),
                (b"327DRV", b"327N/C"),
                (b"327DRV", b"327OUT"),
                (b"R2    -1", b"R2    -2"),
                (b"R2    -1", b"R9    -1"),
                (b"PA01X", b"PA02X"),
                (b"PA00X", b"PA01X"),
                (b"X 006753", b"X 006754"),
                (b"Y 005200", b"Y 005199"),
                (b"X0315", b"X0316"),
                (b"Y0354", b"Y0355"),
                (b"R090", b"R270"),
                (b"R270", b"R090"),
                (b"D0433", b"D0434"),
                (b"X0630Y ", b"X0640Y "),
                (b"327GND", b"317GND"),
                (pin, pin + b"\n" + pin),
                (pin + b"\n", b""),
                (pin, pin + b" extra"),
            ]
        )

    def test_vias_are_separate_and_exact(self):
        self.reject_edits(
            [
                (VIA, VIA + b"\n" + VIA),
                (VIA + b"\n", b""),
                (b"VIA   - ", b"VIA   -1"),
                (VIA, VIA.replace(b"GND", b"OUT")),
                (VIA, VIA.replace(b"Y 002976", b"Y 002977")),
                (b"D0120", b"D0121"),
                (b"X0240", b"X0241"),
                (b"S3", b"S0"),
                (b"VIA   -", b"TP1   -"),
            ]
        )
        data = self.board.data
        data["vias"] = []
        data["summary"]["viaCount"] = data["netTrackStats"]["GND"]["via_count"] = 0
        no_vias = Layout(self.board.path, data, "")
        self.assertEqual(audit(no_vias, b"\n".join(s for s in LINES if b"VIA   -" not in s))["vias"], 0)

    def test_snapshot_rounding_and_unknown_geometry(self):
        # The 43.308 mil connector drill is reported as D0433. A one-micron
        # pad change, however, cannot be explained by the two-step readout.
        self.board.pads["J1.1"]["hole_mil"][1] = 43.31
        self.assertEqual(audit(self.board, RAW)["pads"], 24)
        for what, change in [
            ("pin", lambda b: b.pads["R2.1"].update(x_mm=17.154)),
            ("through", lambda b: b.pads["J1.1"].update(hole_mil=["ROUND", 43.4])),
            ("slot", lambda b: b.pads["J2.1"].update(hole_mil=["SLOT", 43.3])),
            ("circle", lambda b: b.pads["J2.2"].update(shape_mil=["ELLIPSE", 63, 63.01])),
            ("rounded", lambda b: b.pads["R2.1"].update(shape_mil=["RECT", 31.8, 34, 1])),
            ("angle", lambda b: b.pads["R2.1"].update(rotation=0.5)),
            ("zero", lambda b: b.pads["J1.1"].update(hole_mil=["ROUND", 0])),
            ("half tick", lambda b: b.pads["J1.1"].update(hole_mil=["ROUND", 43.35])),
            ("via", lambda b: b.data["vias"][0].update(type=1)),
            ("diameter", lambda b: b.data["vias"][0].update(diameter_mil=25)),
            ("absent", lambda b: b.data["vias"][0].pop("drill_mil")),
            ("width", lambda b: b.data["tracks"][0].update(width_mm=0.35559)),
            ("endpoint", lambda b: b.data["tracks"][0].update(x1_mm=2.54001)),
            ("layer", lambda b: b.data["tracks"][0].update(layer=2)),
            ("free", lambda b: b.evidence["freePads"].append({})),
            ("reserved", lambda b: b.data["nets"].append("N/C")),
        ]:
            with self.subTest(what=what):
                board = sample()
                change(board)
                with self.assertRaises(ValueError):
                    audit(board, RAW)

    def test_units_envelope_and_unknown_records(self):
        self.reject_edits(
            [
                (b"CUST 0", b"CUST 1"),
                (b"CUST 0", b"CUST 0\nP  UNITS  CUST 0"),
                (b"CUST 0", b""),
                (b"CODE  UTF-8", b"CODE  ASCII"),
                (b"356A", b"356B"),
                (b"Top Layer", b"Inner Layer"),
                (b"Bottom Layer", b"Top Layer"),
                (b"327GND", b"078 X0\n327GND"),
                (b"389BOARD_EDGE", b"379BOARD_EDGE"),
                (b"389BOARD_EDGE", b"000UNKNOWN\n389BOARD_EDGE"),
                (b"999\n", b""),
                (b"999\n", b"999\n" + DRV + b"\n999\n"),
                (b"IPC-D", b"IPC-\x00D"),
            ]
        )
        for raw in (None, b"", b"\xff", b"999", b"X" * (8 * 1024 * 1024 + 1)):
            with self.assertRaises(ValueError):
                audit(self.board, raw)

    def test_series_path_ipc_is_paired_with_the_selected_snapshot(self):
        for inputs, code in [(["near"], 0), (["far"], 2), (["near", "middle"], 2)]:
            out = io.StringIO()
            with redirect_stdout(out):
                rc = series_trial.main(
                    [
                        "path",
                        "--pair",
                        "U1.4/R2.1/R2.2/U2.2",
                        "--net",
                        str(EX / "SeriesLab.net"),
                        "--snapshot",
                        *(str(EX / (n + ".json")) for n in inputs),
                        "--ipc",
                        str(IPC),
                        "--json",
                    ]
                )
            row = json.loads(out.getvalue())
            self.assertEqual(rc, code, row.get("error"))
            if rc == 0:
                self.assertEqual(row["items"][0]["ipc"], audit(self.board, RAW))
            else:
                self.assertFalse(row["ok"])
                self.assertIn("IPC", row["error"])
