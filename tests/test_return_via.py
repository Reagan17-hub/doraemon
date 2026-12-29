"""Offline replay of ViaLab's five native controls. Never opens a desktop session."""
from __future__ import annotations

from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import return_via as tool
import skill_router
import trace_trial as files
from layout_compare import canonical, decode, digest, read_pin_map
from layout_support import ipc_witness, plane_binding, plane_gerber as gb
from layout_support import return_artwork, return_bundle as bundle, return_editor, return_paths as paths
from layout_support.native import check_native
from layout_support.plane_geometry import Plane
from layout_support.return_plan import proposal
from layout_support.return_review import render

LAB = ROOT / "examples/vialab"
FINAL = LAB / "paired"
NET = (FINAL / "schematic.net").read_bytes()


def cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = tool.main(list(map(str, args)) + ["--json"])
    return code, json.loads((err if code == 2 else out).getvalue())


def changed_archive(source, key, old=None, new=None):
    out = io.BytesIO()
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(out, "w") as dst:
        assert key in src.namelist()
        for name in src.namelist():
            raw = src.read(name)
            if name == key:
                if old is None:
                    continue
                assert old in raw
                raw = raw.replace(old, new, 1)
            dst.writestr(name, raw)
    return out.getvalue()


class ViaLab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.controls = {k: bundle.audit(LAB / k) for k in return_editor.CASES}
        cls.final = cls.controls["paired"]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_saved_board_schematic_and_second_session(self):
        e = self.final
        r = e.report
        self.assertEqual(r["summary"], dict(componentCount=10, trackCount=26, viaCount=11, pourCount=2, netCount=7))
        self.assertEqual(r["placements"], dict(components=10, lcsc=5, physical_pads=29, logical_pins=29, footprint_ids=4))
        expected, actual = [read_pin_map(p) for p in ((LAB/"ViaLab.net").read_bytes(), NET)]
        self.assertEqual(actual.keys(), expected.keys())
        for net in expected:
            self.assertCountEqual(actual[net], expected[net])
        self.assertEqual(sorted(k for k, v in e.view.pads.items() if not v["net"]), ["U1.1", "U2.1"])
        self.assertEqual(r["board"], {"width_mm": 50.8, "height_mm": 33.02, "layers": 4})
        self.assertTrue(r["reopen"]["ok"])
        for snap in ("before", "after"):
            self.assertEqual(r["reopen"][snap]["drc"]["state"], "passed")
            self.assertEqual(r["reopen"][snap]["drc"]["totalCount"], 0)
            self.assertEqual(r["reopen"][snap]["ratlines"], 0)
        k = r["checks"]
        self.assertEqual(len(k["drcGroups"]), 8)
        self.assertEqual([z["id"] for z in k["stack"]], [1, 361, 15, 362, 16, 363, 2])
        self.assertEqual([z["mm"] for z in k["stack"]], [.035, .2104, .0152, 1.065, .0152, .2104, .035])
        self.assertEqual(k["platedHoles"], 20)
        self.assertEqual(k["viaDrills"], 11)
        self.assertEqual(k["ipc"]["tracks"], 26)
        self.assertEqual(k["ipc"]["noConnects"], 2)
        self.assertEqual(k["legend"]["textToMask"]["lowerBoundMm"], .8772)
        self.assertEqual(k["legend"]["textToEdgeMm"], 1.651)
        self.assertTrue(k["legend"]["clear"])

    def test_distance_and_contact_controls(self):
        all_cases = list(self.controls.values())
        for e, expected in zip(all_cases, (0, 1, 2, 1, 2), strict=True):
            with self.subTest(e.report["case"]):
                r = e.report
                self.assertEqual(r["covered"], expected)
                self.assertEqual(r["passed"], expected == 2)
                self.assertEqual(r["signalLengthMm"], 27.94762)
                self.assertEqual([a["reference"] for a in r["runs"]], ["L2", "L3", "L2"])
                self.assertTrue(all(a["clear"] for a in r["runs"]))
                self.assertEqual([a["center"] for a in r["switches"]], [(26.416, 10.16), (40.64, 10.16)])
        self.assertEqual(bundle.compare(all_cases[:3])["accepted"], ["paired"])
        self.assertEqual(bundle.compare(all_cases[3:])["accepted"], ["rescue"])
        self.assertFalse(bundle.compare(all_cases[:2])["passed"])
        with self.assertRaises(ValueError):
            bundle.compare([self.final, self.controls["rescue"]])
        notch = self.controls["notch"].report
        self.assertEqual(notch["switches"][0]["nearest"]["distanceMm"], 1.016)
        self.assertEqual(notch["switches"][0]["nearest"]["contacts"], ["L2"])
        self.assertEqual(notch["switches"][0]["status"], "plane-contact")
        self.assertEqual(notch["checks"]["reference"]["L3"]["connectedVias"], 6)
        self.assertEqual(self.controls["far"].report["switches"][0]["status"], "too-far")

    def test_grid_boundary_unique_matching_and_relief_limits(self):
        e = self.final
        self.assertEqual(paths.review(e.view, e.copper, dict(e.policy, maxDistanceMm=1.016))["covered"], 2)
        self.assertEqual(paths.review(e.view, e.copper, dict(e.policy, maxDistanceMm=1.01599999))["covered"], 0)
        self.assertEqual(len(paths.assignment([[0], [0]])), 1)
        self.assertEqual(paths.assignment([[0, 1], [0]]), {1: 0, 0: 1})
        risk = paths.review(e.view, e.copper, dict(e.policy, viaReliefMm=.8, padReliefMm=10))
        self.assertFalse(risk["passed"])
        self.assertFalse(risk["runs"][1]["clear"])
        self.assertTrue(any(not g["terminal"] for g in risk["runs"][1]["edgeRisks"]))
        with self.assertRaisesRegex(ValueError, "point-to-point"):
            paths.review(e.view, e.copper, dict(e.policy, signal="IN"))
        with self.assertRaises(ValueError):
            paths.review(e.view, e.copper, {**e.policy, "from": "R3.1"})

    def test_a_detached_slot_on_the_trace_or_between_vias_is_not_end_relief(self):
        def square(x, y, h):
            return [(x-h, y-h), (x+h, y-h), (x+h, y+h), (x-h, y+h), (x-h, y-h)]
        e = deepcopy(self.final)
        e.copper.planes["L3"].rings.append(square(33, 10.16, .008))
        r = paths.review(e.view, e.copper, e.policy)
        self.assertFalse(r["passed"])
        self.assertEqual(r["covered"], 2)
        self.assertFalse(r["runs"][1]["clear"])
        # Construct a clean radial test without the real export's overlapping outline strokes.
        # The extra slot lies strictly between the signal antipad and the GND annulus.
        ground = next(v for v in e.copper.rows if v["center"] == (26.416, 11.176))
        signal = (26.416, 10.16)
        layer = Plane([square(*signal, 2), square(*signal, .55)], [], sorted(e.copper.holes.items()))
        self.assertTrue(paths.approach(layer, signal, ground, e.policy))
        layer.rings.append(square(26.416, 10.80, .008))
        self.assertTrue(return_artwork.contact(layer, ground["center"], ground["radius"], e.copper.holes))
        self.assertFalse(paths.approach(layer, signal, ground, e.policy))
        e.copper.planes["L3"] = layer
        self.assertEqual(paths.review(e.view, e.copper, e.policy)["switches"][0]["status"], "blocked")

    def test_plan_and_edited_native_baseline_match(self):
        for group in ("far", "notch"):
            cfg = decode((LAB / ("move-" + group + ".json")).read_bytes())
            e = self.controls[group]
            result = proposal(e, cfg)
            expected = [(26.416, 11.176)] + ([(40.64, 11.176)] if group == "far" else [])
            self.assertEqual([m["toMm"] for m in result["moves"]], expected)
            self.assertTrue(result["requiresReopen"])
            self.assertEqual(result["source"], e.report["manifestSha256"])
        # Rescue is the real, persisted notch move. Only its approved XY may be reversed for the digest.
        moved = self.controls["rescue"]
        _, info = files.identity(moved.index, files.source_files(moved.index))
        pcb = (moved.index.parent/info["pcbs"][0]).read_text("utf8")
        uid, = [json.loads(s.split("||")[0])["id"] for s in pcb.splitlines()
                if s.startswith('{"type":"VIA"') and '"centerX":1040,"centerY":440,' in s]
        def native(change):
            return check_native(moved.index, moved.view, info, strict_lines=True,
                                four_layer=True, via_moves=[change])
        change = dict(result["moves"][0], id=uid)
        self.assertNotEqual(e.report["nativeSha256"], moved.report["nativeSha256"])
        self.assertEqual(native(change), e.report["nativeSha256"])
        for field in (dict(id="missing"), dict(net="V3V3"), dict(toMm=[0, 0])):
            with self.assertRaises(ValueError):
                native(dict(change, **field))

    def test_only_listed_free_vias_can_move(self):
        e = self.controls["notch"]
        cfg = decode((LAB/"move-notch.json").read_bytes())
        for update in (dict(viaCentersMm=[[26.416, 10.16]]), dict(viaCentersMm=[[40.64, 11.176]]),
                       dict(viaCentersMm=[[0, 0]]), dict(clearanceMm=3), dict(offsetMm=.1),
                       dict(offsetMm=2), dict(offsetMm=True), dict(extra=1), dict(viaCentersMm=[])):
            with self.subTest(update), self.assertRaises(ValueError):
                proposal(e, dict(cfg, **update))
        with self.assertRaises(ValueError):
            proposal(self.final, cfg)
        with self.assertRaises(ValueError):
            paths.validate(dict(e.policy, reference="OUT_B"))

    def test_reject_mixed_files_even_before_parsing(self):
        root = self.root / "mix"
        shutil.copytree(FINAL, root)
        (root / "witness.ipc").write_bytes((LAB / "notch" / "witness.ipc").read_bytes())
        with self.assertRaisesRegex(ValueError, "Mixed evidence"):
            bundle.audit(root)
        self.assertEqual(cli("audit", root)[0], 2)
        other = self.root / "wrong"
        shutil.copytree(FINAL, other)
        doc = decode((other / "manifest.json").read_bytes())
        doc["project"] = "../ViaLab.eprj3"
        (other / "manifest.json").write_text(canonical(doc), encoding="utf8")
        self.assertEqual(cli("audit", other)[0], 2)

    def test_missing_violations_groups_or_bad_export_cannot_pass(self):
        view = self.final.view
        doc = decode((FINAL/"export.json").read_bytes())
        for update in (dict(state="checking"), dict(groups=[]), dict(groups=doc["drc"]["groups"][:-1]),
                       dict(totalCount=1), dict(totalCount=False), dict(failedItems=1),
                       dict(violations=[{}]), dict(error="cancelled")):
            with self.subTest(update), self.assertRaises(ValueError):
                return_artwork.check_export(view, dict(doc, drc=dict(doc["drc"], **update)))
        for update in (dict(remaining=False), dict(remaining=1), dict(pcbUuid="other")):
            with self.assertRaises(ValueError):
                return_artwork.check_export(view, dict(doc, **update))

    def test_invalid_readback_fails_even_if_digest_is_refreshed(self):
        for file, change in (
            ("before.json", lambda d: d.update(ratlines=1)),
            ("after.json", lambda d: d["drc"].update(state="failed")),
            ("after.json", lambda d: d["vias"][0].update(type=1)),
            ("export.json", lambda d: d["pours"][0].update(net="other")),
            ("export.json", lambda d: d["pours"][0].update(fills=[])),
        ):
            with self.subTest(file):
                raw = {k: (FINAL/k).read_bytes() for k in bundle.NAMES}
                item = decode(raw[file])
                change(item)
                raw[file] = canonical(item).encode()
                with self.assertRaises(ValueError):
                    bundle.measure(self.final.index, self.final.policy, raw)

    def test_native_stack_removed_land_and_group_rejected(self):
        dest = self.root / "copy"
        shutil.copytree(FINAL, dest)
        path = dest / "project/pcb/PCB2.epcb2"
        original = path.read_bytes()
        for old, new in ((b'"zIndex":1004', b'"zIndex":1003'), (b'"unusedInnerLayers":[]', b'"unusedInnerLayers":[15]'),
                         (b'"name":"ViaLab 4L', b'"name":"Bad 4L')):
            self.assertIn(old, original)
            data = original.replace(old, new)
            path.write_bytes(data)
            doc = decode((dest/"manifest.json").read_bytes())
            doc["documents"]["pcb/PCB2.epcb2"] = digest(data)
            (dest/"manifest.json").write_text(canonical(doc), encoding="utf8")
            with self.subTest(old), self.assertRaises(ValueError):
                bundle.audit(dest)

    def test_gerber_inner_copper_and_drill_pairing(self):
        witness = {k: (FINAL/k).read_bytes() for k in bundle.NAMES}
        with self.assertRaises(ValueError):
            gb.files(witness["layers.zip"], legend=True)
        for params in [(gb.INNER[16],), (gb.INNER[15], b"%ADD10C,0.2032", b"%ADD10C,0.2035"),
                       (gb.VIA, b"X26.416Y11.176", b"X26.416Y11.175")]:
            witness["layers.zip"] = changed_archive(FINAL/"layers.zip", *params)
            with self.subTest(params), self.assertRaises(ValueError):
                bundle.measure(self.final.index, self.final.policy, witness)
        witness["layers.zip"] = (LAB/"notch/layers.zip").read_bytes()
        with self.assertRaises(ValueError):
            bundle.measure(self.final.index, self.final.policy, witness)

    def test_cut_in_junction_must_lie_on_a_retraced_chord(self):
        box = [(0, 0), (.5, 0), (1, 0), (1, 1), (0, 1), (0, 0)]
        self.assertEqual(plane_binding.rim_chords(box, [], {(.5, 0)}), box[:1]+box[2:])
        box[1] = (.5, .00004)
        with self.assertRaises(ValueError):
            plane_binding.rim_chords(box, [], {box[1]})
        self.assertEqual(plane_binding.rim_chords(box, [], set()), box)

    def test_ipc_bottom_layer_grid_and_nc(self):
        raw = (FINAL/"witness.ipc").read_bytes()
        with self.assertRaises(ValueError):
            ipc_witness.audit(self.final.view, raw)
        for old, new in ((b"L04 X100", b"L01 X100"), (b"X10400Y4000", b"X10401Y4000"),
                         (b"C  Inner2", b"C  Inner3"), (b"317OUT_B", b"317OUT_X")):
            self.assertIn(old, raw)
            with self.subTest(old), self.assertRaises(ValueError):
                ipc_witness.audit(self.final.view, raw.replace(old, new, 1), four_layer=True)

    def test_controls_and_cli_codes(self):
        with patch.object(return_editor, "resolve_cli_bin", side_effect=AssertionError("offline command")):
            path = self.root / "回流孔.html"
            rc, result = cli("lab", "--html", path)
            self.assertEqual(rc, 0)
            self.assertEqual(result["solid"]["accepted"], ["paired"])
            self.assertEqual(result["notch"]["accepted"], ["rescue"])
            html = path.read_text("utf8")
            self.assertIn("L3 缺口", html)
            self.assertNotIn("/*EVIDENCE*/[]", html)
            self.assertIn("default-src 'none'", html)
            # The download adds local links. The map controls and rendering code must stay in sync.
            with zipfile.ZipFile(LAB/"ViaLab.zip") as archive:
                shipped = archive.read("ViaLab/index.html").decode("utf8")
            self.assertEqual(shipped.split("const el=id=>", 1)[1], html.split("const el=id=>", 1)[1])
            self.assertEqual(cli("audit", FINAL, "--html", path)[0], 2)
            self.assertEqual(cli("audit", FINAL, "--html", FINAL/"project/pcb/result.html")[0], 2)
            self.assertEqual(cli("capture", self.final.index, "--netlist", FINAL/"schematic.net",
                                 "--policy", LAB/"policy.json", "--out", self.root/"test",
                                 "--html", self.final.index.parent/"result.html")[0], 2)
            self.assertEqual(cli("demo", "--out", self.root/"test",
                                 "--html", self.root/"test/project/result.html")[0], 2)
            self.assertEqual(cli("audit", FINAL)[0], 0)
            self.assertEqual(cli("audit", LAB/"notch")[0], 1)
            self.assertEqual(cli("compare", LAB/"far", LAB/"single")[0], 1)
            self.assertEqual(cli("compare", LAB/"far", FINAL)[0], 0)
            self.assertEqual(cli("compare", LAB/"notch", FINAL)[0], 2)
            self.assertEqual(cli("plan", LAB/"notch", "--allow", LAB/"move-notch.json")[0], 0)
            self.assertEqual(cli("trial", LAB/"notch", "--allow", LAB/"move-notch.json",
                                 "--out", self.root/"notch")[0], 2)

    def test_report_escapes_external_case_names_and_no_overwriting(self):
        e = deepcopy(self.final)
        e.report["case"] = "</script><em>case</em>"
        html = render([e]).decode("utf8")
        self.assertNotIn(e.report["case"], html)
        self.assertIn(r"\u003c/script\u003e", html)
        with patch.object(return_editor, "resolve_cli_bin", return_value="unused"), \
                patch.object(return_editor, "unopened", side_effect=AssertionError("must stop before opening")):
            for out in (e.index.parent/"new", self.root):
                with self.assertRaises(ValueError), return_editor.private_copy(e.index, out):
                    self.fail("entered an unsafe source directory")

    def test_native_bridges_parse_and_router_finds_host(self):
        for query in ("回流过孔", "四层板换层回流", "return via", "ViaLab", "stitching via"):
            self.assertEqual(skill_router.find_tools(query, 1)[0]["subcommand"], "return-via")
        if not shutil.which("node"):
            self.skipTest("Node not installed")
        code = ("const fs=require('fs'), AsyncFunction=(async()=>{}).constructor;"
                "for(const name of process.argv.slice(1))new AsyncFunction(fs.readFileSync(name,'utf8'));")
        scripts = [*LAB.glob("*.js"), ROOT/"scripts/eda/export_return_vias.js", ROOT/"scripts/eda/move_return_vias.js"]
        subprocess.run(["node", "-e", code, *map(str, scripts)], check=True, capture_output=True)
