"""Exercise offline assembly handoff through the CLI and the received bytes."""
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from bom_cross_audit import run_cross_audit
from fab_package_audit import audit_fab_package
from gerber_dfm_audit import (audit_bom, audit_pnp, check_conversion, emit_jlc_smt_package, nearby_pairs,
                              read_assembly_bom)
from jlc_stock_check import evaluate_targets, parse_bom_csv
from release_pack import MANIFEST, fingerprint, pack_release, verify_archive
from render_dashboard import load_pnp_points
from self_test import make_synthetic_fab_fixtures
from skill_router import find_tools


def save_zip(path, files):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)


def unpack_in_memory(path):
    with zipfile.ZipFile(path) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


class AssemblyFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.g, self.b, self.p = make_synthetic_fab_fixtures(self.root)
        self.inputs = ("--gerber", self.g, "--bom", self.b, "--pnp", self.p)
        self.options = ("--name", "中文样板", "--rev", "V1", "--layers", "4")
        self.gate = self.root / "gate.json"
        self.archive = self.root / "review.zip"

    def cli(self, *args, ok=True):
        proc = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "eda_skill.py"), *args, "--json"],
                              cwd=self.root, capture_output=True, encoding="utf-8",
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(proc.returncode, 0 if ok else 1, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIs(data.get("ok", data.get("passed")), ok, data)
        return data

    def make_gate(self, *extra):
        report = self.cli("gate", *self.inputs, "--skip-online-stock", "--write-json", self.gate, *extra)
        self.assertEqual(json.loads(self.gate.read_text(encoding="utf-8")), report)
        self.assertIn("jlc_stock_check", report["gatesSkipped"])
        return report

    def test_trial_repairs_a_copy_and_does_not_reissue_the_same_package(self):
        original = {p: fingerprint(p) for p in (self.g, self.b, self.p)}
        self.archive.write_bytes(b"incomplete transfer")
        args = ["trial-release", *self.options, *self.inputs]
        kept = self.cli(*args, "--out-dir", "first", "--baseline", self.archive, "--strict-warnings")
        self.assertEqual(kept["decision"], "keep")
        self.assertFalse(kept["baseline"]["ok"])
        blocked = self.cli(*args, "--out-dir", "no-proof", "--baseline", self.archive,
                           "--require-same", ok=False)
        self.assertIn("--require-same", blocked["reason"])
        self.assertFalse((self.root / "no-proof/candidate").exists())
        self.assertEqual(kept["conversion"]["verifiedDesignators"], 3)
        self.assertTrue(kept["after"]["ok"])
        self.assertIn("jlc_stock_check", kept["after"]["skipped"])
        self.assertEqual(self.archive.read_bytes(), b"incomplete transfer")
        out = self.root / "first"
        zip_path = out / kept["candidate"]
        data = unpack_in_memory(zip_path)
        self.assertEqual(len(data), 5)
        self.assertNotIn(str(self.root), data[MANIFEST].decode())
        self.assertEqual(data[kept["files"]["gerber"]["path"]], self.g.read_bytes())
        self.assertEqual(fingerprint(zip_path)["sha256"], kept["sha256"])
        self.assertEqual(json.loads((out / "trial.json").read_bytes()), kept)
        self.assertIn(kept["candidate"], (out / "changes.html").read_text(encoding="utf-8"))
        again = self.cli(*args, "--out-dir", "again", "--baseline", zip_path, "--require-same")
        self.assertEqual(again["decision"], "unchanged")
        self.assertTrue(again["baseline"]["comparison"]["sameManufacturingData"])
        self.assertTrue(again["strictWarnings"])
        self.assertFalse((self.root / "again/candidate").exists())
        self.cli(*args, "--out-dir", "first", ok=False)
        self.assertEqual(fingerprint(zip_path)["sha256"], kept["sha256"])
        self.assertEqual({p: fingerprint(p) for p in original}, original)

    def test_compare_uses_actual_archived_components_and_escapes_the_review(self):
        args = ["trial-release", *self.options, *self.inputs]
        first = self.cli(*args, "--out-dir", "first")
        before = self.root / "first" / first["candidate"]
        self.b.write_text("Designator,Supplier Part,Footprint,Name\nC2,C307331,,\n"
                          "R1,C25744,,\nU1,C25744,QFN,<script>custom</script>\n")
        self.p.write_text("Designator,Layer,Mid X,Mid Y,Rotation\nc2,T,10,10,0\n"
                          "R1,B,20,20,-270\nU1,T,49,45.6,180\n")
        second = self.cli(*args, "--out-dir", "second", "--baseline", before)
        after = self.root / "second" / second["candidate"]
        diff = second["baseline"]["comparison"]
        self.assertFalse(diff["sameManufacturingData"])
        self.assertFalse(diff["gerberBytesChanged"])
        self.assertEqual(diff["changedDesignators"], 3)
        self.assertEqual([i["designator"] for i in diff["removed"]], ["C1"])
        self.assertEqual([i["designator"] for i in diff["added"]], ["C2"])
        self.assertEqual([i["designator"] for i in diff["modified"]], ["U1"])
        changes = diff["modified"][0]["changes"]
        self.assertEqual(set(changes), {"part", "footprint", "comment", "rotationDeg", "positionMm", "side"})
        self.assertEqual(changes["side"], {"before": "Bottom", "after": "Top"})
        self.assertEqual(changes["positionMm"]["after"], [49, 45.6])
        page = (self.root / "second/changes.html").read_text(encoding="utf-8")
        self.assertIn("&lt;script&gt;custom", page)
        self.assertNotIn("<script>custom", page)
        self.assertNotIn(b"<script>custom", unpack_in_memory(after)[second["files"]["checklist"]["path"]])
        self.assertIn("与原包比对", page)
        cmd = ("release", "compare", "--before", before, "--after", after)
        self.assertEqual(self.cli(*cmd)["comparison"], diff)
        self.assertEqual(self.cli(*cmd, "--require-same", ok=False)["comparison"], diff)
        blocked = self.cli(*args, "--out-dir", "repack", "--baseline", before, "--require-same", ok=False)
        self.assertEqual(blocked["baseline"]["comparison"], diff)
        self.assertTrue(blocked["after"]["ok"])
        self.assertEqual(blocked["decision"], "discard")
        self.assertIn("--require-same", blocked["reason"])
        self.assertFalse((self.root / "repack/candidate").exists())
        self.assertIn("本次限定为原样重打包", (self.root / "repack/changes.html").read_text(encoding="utf-8"))
        self.assertEqual(first["sha256"], fingerprint(before)["sha256"])
        after.write_bytes(after.read_bytes()[:-24])
        self.assertIn("After ZIP", self.cli(*cmd, ok=False)["failures"][0])

    def test_compare_ignores_grouping_and_full_turns_but_reports_changed_gerber_bytes(self):
        self.b.write_text('Designator,Supplier Part\n"U1,R1",C25744\nC1,C307331\n')
        self.p.write_bytes(self.p.read_bytes().replace(b"45.60,0", b"45.60,360"))
        self.make_gate()
        pack_release("demo", "1", self.archive, files=[self.g, self.b, self.p], gate_json=self.gate)
        self.b.write_text("Designator,Supplier Part\nC1,C307331\nR1,C25744\nU1,C25744\n")
        self.p.write_bytes(self.p.read_bytes().replace(b"45.60,360", b"45.60,0"))
        self.make_gate()
        other = self.root / "different.zip"
        pack_release("demo", "2", other, files=[self.g, self.b, self.p], gate_json=self.gate)
        args = ("release", "compare", "--before", self.archive, "--after", other, "--require-same")
        report = self.cli(*args)
        self.assertNotEqual(report["before"]["sha256"], report["after"]["sha256"])
        self.assertTrue(report["comparison"]["sameManufacturingData"])
        with zipfile.ZipFile(self.g, "a") as archive:
            archive.comment = b"Changed container, same geometry"
        self.make_gate()
        pack_release("demo", "3", other, files=[self.g, self.b, self.p], gate_json=self.gate)
        diff = self.cli(*args, ok=False)["comparison"]
        self.assertTrue(diff["gerberBytesChanged"])
        self.assertEqual(diff["changedDesignators"], 0)

    def test_trial_discards_invalid_placement_and_names_the_row(self):
        self.p.write_bytes(self.p.read_bytes().replace(b"B,20.00,20.00,90", b",20.00,20.00,"))
        result = self.cli("trial-release", *self.options, *self.inputs, "--out-dir", "bad", ok=False)
        self.assertEqual(result["decision"], "discard")
        out = self.root / "bad"
        self.assertFalse((out / "candidate").exists())
        self.assertFalse(list(out.rglob("*.csv")))
        self.assertIn(":3: R1", str(result["before"]["failures"]))
        self.assertNotIn("candidate/release.zip", (out / "changes.html").read_text(encoding="utf-8"))
        self.cli("jlc-prep", "--bom", self.b, "--cpl", self.p, "--out-dir", "jlc", ok=False)
        self.assertFalse((self.root / "jlc/JLC_CPL_READY.csv").exists())

    def test_strict_warnings_block_export_and_old_evidence_is_preserved(self):
        self.p.write_bytes(self.p.read_bytes().replace(b"48.25,45.60", b"120.00,45.60"))
        data = self.cli("gate", *self.inputs, "--skip-online-stock", "--strict-warnings",
                        "--emit-jlc-dir", "smt", "--write-json", self.gate, ok=False)
        self.assertIn("warning_policy", data["gates"])
        self.assertFalse((self.root / "smt").exists())
        self.assertFalse(json.loads(self.gate.read_bytes())["ok"])
        original = self.b.read_bytes()
        self.cli("gate", *self.inputs, "--skip-online-stock", "--write-json", self.b, ok=False)
        self.assertEqual(self.b.read_bytes(), original)

    def test_chinese_headers_units_and_round_trip(self):
        self.p.write_text("位号,层,中心点X,中心点Y,旋转角度\nU1,底层,48.25,45.60,360°\n"
                          "R1,底层,20,20,-90deg\nC1,顶层,400mil,10,0\n", encoding="utf-16")
        self.b.write_text("位号,立创编号,数量\nU1,C3001172,1\nR1,C25744,1\nC1,C307331,1\n", encoding="utf-16")
        smt = self.root / "smt"
        emit_jlc_smt_package(self.b, self.p, smt)
        cpl = smt / "JLC_CPL.csv"
        points = load_pnp_points(cpl, strict=True)
        self.assertEqual([p["layer"] for p in points], ["Bottom", "Bottom", "Top"])
        self.assertEqual([float(p["rot"]) for p in points], [0, 270, 0])
        self.assertAlmostEqual(points[-1]["x"], 10.16)
        self.assertEqual(audit_bom(smt / "JLC_BOM.csv")[0]["totalQty"], 3)
        cpl.write_bytes(cpl.read_bytes().replace(b"Bottom,270", b"Top,270"))
        with self.assertRaisesRegex(ValueError, "R1"):
            check_conversion(read_assembly_bom(self.b), load_pnp_points(self.p, strict=True), smt)
        with self.assertRaises(ValueError):
            emit_jlc_smt_package(self.b, self.p, smt)

    def test_fields_are_validated_by_value_and_not_only_by_header(self):
        for row in ("R1,,2,T,0", "R1,1,2,B,", "R1,1,2,B,nan", "R1,1,Inf,B,60", "R1,1,2,banana,0",
                    "R1,1,2,B,45\nr1,1,2,T,90", "R1,1,2,T,90,extra", ""):
            with self.subTest(row=row):
                self.p.write_text("Designator,Mid X,Mid Y,Layer,Rotation\n" + row)
                self.assertTrue(audit_pnp(self.p, {"R1"}, None)[1])
        for row in ("R1,2,C25744", "R1,1,Cabc", "R1,1,C25744\nr1,1,C25744", ""):
            with self.subTest(row=row):
                self.b.write_text("Designator,Qty,LCSC\n" + row)
                self.assertTrue(audit_bom(self.b)[2])
        self.b.write_text('Designator,Qty,LCSC\n"R1,R2",2,C25744\n')
        self.assertEqual(audit_bom(self.b)[1], {"R1", "R2"})

    def test_spatial_search_matches_original_pair_order_and_distance_boundary(self):
        rng = random.Random(412)
        for radius in (0, 0.05, 0.6, 1, 1.27):
            pts = [dict(des=str(i), layer=side, x=x, y=y)
                   for i, (side, x, y) in enumerate([
                       ("Top", 0, 0), ("Top", 0, radius), ("Top", -0.001, 0), ("Bottom", 0, 0),
                       *(("Top" if i % 2 else "Bottom", rng.randint(-25, 25) / 25, rng.randint(-25, 25) / 25)
                         for i in range(135)),
                   ])]
            expected = []
            for i, a in enumerate(pts):
                for b in pts[i + 1:]:
                    gap = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
                    if a["layer"] == b["layer"] and gap < radius:
                        expected.append((a, b, gap))
            self.assertEqual(nearby_pairs(pts, radius), (len(expected), expected[:12]))
        duplicates = [{"layer": "Top", "x": 0, "y": 0, "des": str(i)} for i in range(5000)]
        count, sample = nearby_pairs(duplicates, 0.05, 10)
        self.assertEqual(count, 5000 * 4999 // 2)
        self.assertEqual(len(sample), 10)
        self.assertEqual((sample[-1][0]["des"], sample[-1][1]["des"]), ("0", "10"))

    def test_conflicting_supplier_columns_stop_export_and_stock_lookup(self):
        self.b.write_text("Designator,Supplier Part,LCSC Part #\nU1,C25744,C3001172\n")
        net = self.root / "board.net"
        net.write_text("[\nDESIGNATOR\nU1\nSupplier Part\nC3001172\n]\n")
        issue = ":2: U1: conflicting supplier IDs C25744, C3001172"
        report = run_cross_audit([], self.b, None, net)
        self.assertFalse(report["passed"])
        self.assertIn(issue, report["issues"][0])
        with self.assertRaisesRegex(ValueError, issue):
            read_assembly_bom(self.b)
        with self.assertRaisesRegex(ValueError, issue):
            parse_bom_csv(self.b)
        for cmd in (("pcb-asm", "--pnp", self.p, "--out-html", "map.html"), ("pcb-mech", "--pnp", self.p)):
            self.assertIn(issue, self.cli(*cmd, "--bom", self.b, ok=False)["failures"][0])
        self.assertFalse((self.root / "map.html").exists())
        for row in ("U1,c3001172,C3001172", "U1,,C3001172", "U1,C3001172,"):
            self.b.write_text("Designator,Supplier Part,LCSC Part #\n" + row)
            self.assertEqual(read_assembly_bom(self.b)[0]["LCSC Part #"], "C3001172")
            self.assertEqual(parse_bom_csv(self.b), [("C3001172", 1, "U1")])
            self.assertEqual(run_cross_audit([], self.b, None, net)["bomIdsCompared"], 1)

    def test_grouped_placements_and_split_skus_use_one_stock_pool(self):
        self.b.write_text('Designator,LCSC Part #\n"R1,R2",C25744\nR3,c25744\n')
        rows = parse_bom_csv(self.b)
        self.assertEqual(rows, [("C25744", 2, "R1,R2"), ("C25744", 1, "R3")])
        part = {"code": "C25744", "status": "OK", "model": "R", "unitPriceUsd": 0.01,
                "libraryType": "base", "stock": 5}
        with patch("jlc_stock_check.query_jlc_smt", return_value=part) as query:
            report = evaluate_targets(rows, boards=2, max_cost=None, strict_stock=True, min_stock_mult=1, workers=2)
            query.assert_called_once_with("C25744")
        self.assertFalse(report["ok"])
        self.assertIn("5 < needed 6", report["failures"][0])
        self.assertEqual(report["items"][0]["designator"], "R1,R2,R3")
        self.assertEqual(report["singleBoardBomUsd"], 0.03)
        self.assertEqual((report["sourceRows"], report["lineItems"]), (2, 1))
        for value in ("0", "-1", "0.1", "NaN", "one"):
            self.b.write_text("Designator,LCSC,Qty\nR1,C25744," + value)
            with self.assertRaisesRegex(ValueError, "quantity"):
                parse_bom_csv(self.b)

    def test_invalid_layout_inputs_produce_diagnostics(self):
        self.cli("layout", "--pnp", self.p, "--min-courtyard-mm", "nan", ok=False)
        self.cli("layout", "--pnp", self.p, "--net", "missing.net", ok=False)
        self.cli("layout", "--pnp", self.p, "--gerber", self.p, ok=False)
        self.p.write_text("Designator,Mid X,Mid Y,Layer,Rotation\nR1,1e308,20,T,0\n")
        self.cli("layout", "--pnp", self.p, "--min-courtyard-mm", "0.05", ok=False)

    def test_protel_supplier_parts_must_match_bom(self):
        net = self.root / "board.net"
        net.write_text("[\nDESIGNATOR\nU1\nSupplier Part\nC25744\n]\n")
        self.b.write_text("Designator,立创编号,数量\nU1,C3001172,1\n", encoding="utf-8")
        audit = run_cross_audit([], self.b, None, net)
        self.assertFalse(audit["passed"])
        self.assertEqual(audit["lcscMismatches"], [{"designator": "U1", "bomLcsc": "C3001172", "netlistLcsc": "C25744"}])
        net.write_text("[\nU1\nLQFP\nMCU\n]\n")
        self.assertTrue(run_cross_audit([], self.b, None, net)["passed"])

    def test_repair_keeps_required_networks_and_folder_checks_supplier_ids(self):
        net = self.root / "approved.net"
        parts = {"U1": "C3001172", "R1": "C25744", "C1": "C307331"}
        text = "PROTEL NETLIST 2.0\n"
        for ref, part in parts.items():
            text += f"[\nDESIGNATOR\n{ref}\nSupplier Part\n{part}\n]\n"
        for pin, name in ((1, "3V3"), (2, "GND")):
            text += f"(\n{name}\n" + "".join(f"{ref}-{pin} X Passive\n" for ref in parts) + ")\n"
        net.write_text(text)
        correct = audit_fab_package(self.root)
        self.assertTrue(correct["passed"], correct)
        self.assertEqual(correct["crossArtifact"]["bomIdsCompared"], 3)
        net.write_text(text.replace("C3001172", "C25744"))
        wrong = audit_fab_package(self.root)
        self.assertFalse(wrong["passed"])
        self.assertIn("U1", str(wrong["issues"]))
        net.write_text(text)
        args = ["trial-release", *self.options, *self.inputs, "--net", net]
        kept = self.cli(*args, "--out-dir", "first", "--require-net", "3V3", "GND")
        old = self.root / "first" / kept["candidate"]
        self.assertNotIn("3V3", unpack_in_memory(old)[MANIFEST].decode())
        dropped = self.cli(*args, "--out-dir", "second", "--baseline", old, "--require-net", "GND", ok=False)
        self.assertIn("--require-net", dropped["reason"])
        self.assertFalse((self.root / "second/candidate").exists())

    def test_pack_refuses_stale_partial_mixed_and_unrelated_reports(self):
        full = self.make_gate("--emit-jlc-dir", "smt")
        smt = self.root / "smt"
        args = ["release", "pack", "--name", "board", "--rev", "1", "--out", self.archive,
                "--gate-json", self.gate, "--require-gate-pass", "--files"]
        result = self.cli(*args, self.g, self.b, self.p)
        self.assertEqual(result["gate"]["variant"], "source")
        valid = self.archive.read_bytes()
        self.b.write_bytes(self.b.read_bytes().replace(b"C25744", b"C25745"))
        self.cli(*args, self.g, self.b, self.p, ok=False)
        self.cli(*args, self.g, smt / "JLC_BOM.csv", self.p, ok=False)
        self.cli(*args, self.g, self.b, self.p, "--dirs", smt, ok=False)
        bom = smt / "JLC_BOM.csv"
        cpl = smt / "JLC_CPL.csv"
        csvs = bom.read_bytes(), cpl.read_bytes()
        bom.write_bytes(csvs[1])
        cpl.write_bytes(csvs[0])
        self.cli(*args, self.g, "--dirs", smt, ok=False)
        bom.write_bytes(csvs[0])
        cpl.write_bytes(csvs[1])
        cpl.write_bytes(cpl.read_bytes().replace(b"Bottom", b"Top"))
        self.cli(*args, self.g, "--dirs", smt, ok=False)
        for report in ({"ok": True}, {"ok": False}, {"ok": True, "gatesExecuted": ["netlist_audit"]}):
            self.gate.write_text(json.dumps(report))
            self.cli(*args, self.g, self.b, self.p, ok=False)
        full["gates"]["gerber_dfm_audit"]["ok"] = False
        self.gate.write_text(json.dumps(full))
        self.cli(*args, self.g, self.b, self.p, ok=False)
        self.assertEqual(self.archive.read_bytes(), valid)

    def test_recipient_recheck_uses_zip_bytes_even_if_inventory_is_recomputed(self):
        self.make_gate("--emit-jlc-dir", "smt")
        packed = pack_release("demo", "1", self.archive, files=[self.g], dirs=[self.root / "smt"],
                              gate_json=self.gate, require_gate=True)
        received = self.cli("release", "verify", "--archive", self.archive, "--recheck",
                            "--expected-sha256", packed["sha256"], "--gate-json", self.gate)
        self.assertTrue(received["externalDigestMatched"] and received["gateReportMatched"])
        self.assertIn("jlc_stock_check", received["recheck"]["gatesSkipped"])
        self.assertEqual(received["recheck"]["gates"]["gerber_dfm_audit"]["bom"]["totalQty"], 3)
        data = unpack_in_memory(self.archive)
        manifest = json.loads(data[MANIFEST])
        cpl = manifest["gate"]["files"]["pnp"]
        path = cpl["path"]
        data[path] = data[path].replace(b"Bottom,90", b",90")
        cpl.update(bytes=len(data[path]), sha256=hashlib.sha256(data[path]).hexdigest())
        manifest["files"] = [cpl if x["path"] == path else x for x in manifest["files"]]
        data[MANIFEST] = json.dumps(manifest)
        save_zip(self.archive, data)
        self.assertTrue(verify_archive(self.archive)["integrityVerified"])
        self.assertFalse(verify_archive(self.archive, expected_sha256=packed["sha256"])["ok"])
        self.assertFalse(verify_archive(self.archive, gate_json=self.gate)["ok"])
        self.p.unlink()
        checked = verify_archive(self.archive, recheck=True)
        self.assertFalse(checked["ok"])
        self.assertTrue(checked["integrityVerified"])
        self.assertIn("board side", str(checked["recheck"]["gates"]))

    def test_integrity_only_and_legacy_archive_are_not_gate_evidence(self):
        pack_release("demo", "1", self.archive, files=[self.g])
        self.assertTrue(verify_archive(self.archive)["ok"])
        self.assertFalse(verify_archive(self.archive, require_gate=True)["ok"])
        data = unpack_in_memory(self.archive)
        manifest = json.loads(data[MANIFEST])
        manifest.update(schema_version="1.0", gate={"ok": True, "mode": "fab"})
        data[MANIFEST] = json.dumps(manifest)
        save_zip(self.archive, data)
        self.assertTrue(verify_archive(self.archive)["ok"])
        self.assertFalse(verify_archive(self.archive)["gateBound"])
        self.assertFalse(verify_archive(self.archive, recheck=True)["ok"])

    def test_broken_zip_and_inconsistent_manifest_are_structured_failures(self):
        self.archive.write_bytes(b"truncated")
        self.cli("release", "verify", "--archive", self.archive, ok=False)
        for content in ("[]", "{", "{}", '{"files":[]}', '{"files":[],"files":[]}'):
            save_zip(self.archive, {MANIFEST: content})
            self.assertFalse(verify_archive(self.archive)["ok"])
        pack_release("demo", "1", self.archive, files=[self.g])
        files = unpack_in_memory(self.archive)
        original = json.loads(files[MANIFEST])
        item = original["files"][0]
        for changes in ({"fileCount": 3}, {"fileCount": True}, {"gate": {"ok": False}},
                        {"files": [dict(item, sha256="")]}, {"files": [dict(item, bytes="1")]},
                        {"files": [item, item], "fileCount": 2}, {"files": [None]}):
            with self.subTest(changes=changes):
                save_zip(self.archive, {**files, MANIFEST: json.dumps({**original, **changes})})
                self.assertFalse(verify_archive(self.archive)["ok"])
        for name in ("../outside.csv", "/BOM.csv", "C:/BOM.csv", "A\\B", "a/../b", "a//b", "NUL.txt"):
            bad = dict(original, files=[dict(item, path=name)])
            save_zip(self.archive, {name: self.g.read_bytes(), MANIFEST: json.dumps(bad)})
            self.assertFalse(verify_archive(self.archive)["ok"])
        save_zip(self.archive, files)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(self.archive, "a") as z:
                z.writestr(item["path"], self.g.read_bytes())
        self.assertFalse(verify_archive(self.archive)["ok"])

    def test_same_basename_and_failed_readback_preserve_previous_archive(self):
        folder = self.root / "other"
        folder.mkdir()
        other = folder / self.b.name.upper()
        other.write_bytes(b"second")
        self.archive.write_bytes(b"previous")
        with self.assertRaisesRegex(ValueError, "colliding"):
            pack_release("demo", "1", self.archive, files=[self.b, other])
        with self.assertRaisesRegex(ValueError, "overwrite"):
            pack_release("demo", "1", self.b, files=[self.b])
        with self.assertRaisesRegex(ValueError, "outside input"):
            pack_release("demo", "1", folder / "bad.zip", dirs=[folder])
        with patch("release_pack.verify_archive", return_value={"ok": False, "failures": ["readback failed"]}):
            with self.assertRaisesRegex(ValueError, "readback failed"):
                pack_release("demo", "1", self.archive, files=[self.b])
        self.assertEqual(self.archive.read_bytes(), b"previous")

    def test_bundle_requires_positive_and_consistent_drc_evidence(self):
        bundle = self.root / "bundle.json"
        payload = {"prefix": "V1", "files": {
            "V1_Gerber.zip": {"encoding": "base64", "data": base64.b64encode(self.g.read_bytes()).decode()},
            "V1_BOM.csv": {"encoding": "utf8", "data": self.b.read_text()},
            "V1_PickAndPlace.csv": {"encoding": "utf8", "data": self.p.read_text()},
        }}
        for drc in ({"passed": False, "totalCount": 1}, {"passed": True, "totalCount": 0, "errorCount": 1},
                    {"passed": True, "totalCount": None}):
            payload["drc"] = drc
            bundle.write_text(json.dumps({"ok": True, "value": payload}))
            self.cli("gate", "--unpack-bundle", bundle, "--out-dir", "exports", ok=False)
        self.assertFalse((self.root / "exports").exists())
        bad = self.cli("trial-release", *self.options, "--fab-bundle", bundle, "--out-dir", "bad", ok=False)
        self.assertIn("export_drc", str(bad["before"]["failures"]))
        payload["drc"] = {"passed": True, "totalCount": 0, "errorCount": 0}
        bundle.write_text(json.dumps(payload))
        kept = self.cli("trial-release", *self.options, "--fab-bundle", bundle, "--out-dir", "good")
        self.assertTrue(kept["assembly"]["exportDrc"]["ok"])
        self.assertIn("export_drc", kept["after"]["skipped"])
        old = self.root / "good" / kept["candidate"]
        dropped = self.cli("trial-release", *self.options, *self.inputs, "--baseline", old,
                           "--out-dir", "weaker", ok=False)
        self.assertIn("export_drc", dropped["reason"])
        self.assertFalse((self.root / "weaker/candidate").exists())

    def test_extracted_directory_is_verified_against_the_same_inventory(self):
        self.make_gate()
        pack_release("demo", "1", self.archive, files=[self.g, self.b, self.p], gate_json=self.gate)
        directory = self.root / "receiver"
        with zipfile.ZipFile(self.archive) as zf:
            zf.extractall(directory)  # Locally created, known fixture only.
        result = audit_fab_package(directory, gate_json=self.gate, require_gate=True)
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["manifestFilesVerified"], 3)
        extra = directory / "extra.txt"
        extra.write_bytes(b"x")
        self.assertFalse(audit_fab_package(directory)["passed"])
        extra.unlink()
        path = directory / MANIFEST
        manifest = json.loads(path.read_bytes())
        for item in manifest["files"]:
            del item["sha256"]
        path.write_text(json.dumps(manifest))
        bad = audit_fab_package(directory)
        self.assertFalse(bad["passed"])
        self.assertEqual(bad["manifestFilesVerified"], 0)

    def test_folder_refuses_to_combine_different_revisions(self):
        self.g = self.g.rename(self.root / "A_Gerber.zip")
        self.assertTrue(audit_fab_package(self.root)["passed"])
        six = audit_fab_package(self.root, 6)
        self.assertFalse(six["passed"])
        self.assertIn(".G3", str(six["issues"]))
        data = unpack_in_memory(self.g)
        data.update({"In3.G3": data["Gerber_G1.G1"], "In4.G4": data["Gerber_G2.G2"]})
        save_zip(self.g, data)
        self.assertTrue(audit_fab_package(self.root, 6)["passed"])
        self.assertFalse(audit_fab_package(self.root, 4)["passed"])
        other = self.root / "B_Gerber.zip"
        save_zip(other, {"In3.G3": data.pop("In3.G3")})
        save_zip(self.g, data)
        self.assertFalse(audit_fab_package(self.root, 6)["passed"])
        other.unlink()
        data.pop("In4.G4")
        save_zip(self.g, data)
        self.p.write_text("Designator,Layer,Rotation\nU1,Top,0\n")
        result = audit_fab_package(self.root)
        self.assertFalse(result["passed"])
        self.assertIn("coordinate", str(result["issues"]))
        self.assertTrue(audit_fab_package(self.root, require_smt=False)["passed"])

    def test_signoff_handles_missing_snapshot_and_delivers_reviewable_files(self):
        args = ["pcb-signoff", "--spec", SCRIPTS.parent / "resources/design_spec.template.json",
                *self.inputs, "--out-dir", "signoff"]
        bad = self.cli(*args, "--snapshot", "missing.json", ok=False)
        self.assertIn("snapshot", str(bad["failures"]))
        good = self.cli(*args)
        self.assertIn("pcb_route_audit", good["gatesSkipped"])
        self.assertEqual(Path(good["artifacts"]["gerberZip"]).read_bytes(), self.g.read_bytes())
        self.assertTrue(audit_fab_package(self.root / "signoff")["passed"])
        self.cli(*args, ok=False)

    def test_user_can_find_the_workflow(self):
        for query in ("制造包", "贴片交付", "发厂", "打包", "投板包", "Gerber交付", "offline SMT delivery"):
            self.assertEqual(find_tools(query)[0]["subcommand"], "trial-release")
        self.assertEqual(find_tools("收件验包")[0]["subcommand"], "release")
        for query in ("对比两个交付包", "贴片包有哪些差异", "compare two factory ZIPs", "比对发厂包里的料号"):
            self.assertIn("release compare --help", find_tools(query)[0]["usage"])
        self.assertIn("release verify --help", find_tools("验收交付包")[0]["usage"])

    @unittest.skipUnless(shutil.which("node"), "Node is needed to exercise fabrication export")
    def test_js_export_to_offline_review(self):
        result = subprocess.run(["node", str(Path(__file__).with_name("fab_export.cjs"))],
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        payload["files"]["V1_Gerber.zip"]["data"] = base64.b64encode(self.g.read_bytes()).decode()
        bundle = self.root / "bundle.json"
        bundle.write_text(json.dumps(payload))
        report = self.cli("gate", "--fab-bundle", bundle, "--skip-online-stock")
        self.assertEqual(report["gates"]["export_ratlines"]["count"], 0)
        self.assertEqual(report["gates"]["gerber_layer_audit"]["pnpSides"]["Bottom"], 1)
        payload["ratlines"] = 1
        bundle.write_text(json.dumps(payload))
        fail = self.cli("gate", "--fab-bundle", bundle, "--skip-online-stock", ok=False)
        self.assertFalse(fail["gates"]["export_ratlines"]["ok"])

    def test_snapshot_drc_ratlines_and_stackup_must_agree(self):
        snap = self.root / "snapshot.json"
        snap.write_text(json.dumps({"drc": {"totalCount": 0, "errorCount": 1}, "ratlines": None,
                                    "stackup": {"copper_layers": 2}}))
        fail = self.cli("gate", *self.inputs, "--layers", "4", "--snapshot", snap, "--skip-online-stock", ok=False)
        for name in ("snapshot_drc", "snapshot_ratlines", "input_validation"):
            self.assertFalse(fail["gates"][name]["ok"])
        self.assertIsNone(fail["assemblyEvidence"])
        snap.write_text(json.dumps({"drc": {"totalCount": 0}, "ratlines": 0}))
        good = self.cli("gate", "--snapshot", snap)
        self.assertTrue(good["gates"]["snapshot_ratlines"]["ok"])
        self.assertIn("export_drc", good["gatesSkipped"])

    def test_matching_reference_counts_do_not_hide_side_or_coordinate_errors(self):
        snap = self.root / "pcb.json"
        rows = [
            {"designator": "U1", "x_mm": 48.25, "y_mm": 45.6, "rotation": 360, "layer": 2},
            {"designator": "R1", "x_mm": 20.05, "y_mm": 20, "rotation": -270, "layer": 2},
            {"designator": "C1", "x_mm": 10, "y_mm": 10, "rotation": 0, "layer": 1},
        ]
        args = ["gate", "--snapshot", snap, "--pnp", self.p]
        snap.write_text(json.dumps({"components": rows}))
        good = self.cli(*args, "--same-placement-frame")
        self.assertEqual(good["gates"]["snapshot_placement"]["compared"], 3)
        rows[0]["layer"] = 1
        snap.write_text(json.dumps({"components": rows}))
        bad = self.cli(*args, ok=False)["gates"]["snapshot_placement"]
        self.assertIn("U1", bad["failures"][0])
        self.assertTrue(bad["differences"][0]["layerChanged"])
        rows[0].update(layer=2, rotation=1)
        rows[1]["x_mm"] = 20.051
        snap.write_text(json.dumps({"components": rows}))
        gap = self.cli(*args)["gates"]["snapshot_placement"]
        self.assertEqual(len(gap["warnings"]), 2)
        self.assertFalse(self.cli(*args, "--same-placement-frame", ok=False)["gates"]["snapshot_placement"]["ok"])
        rows[1]["designator"] = "R9"
        snap.write_text(json.dumps({"components": rows}))
        bad = self.cli(*args, ok=False)["gates"]["snapshot_placement"]
        self.assertEqual(bad["missingInSnapshot"], ["R1"])


if __name__ == "__main__":
    unittest.main()
