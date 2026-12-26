"""Exercise exam selection, source provenance, and 17P timing without external files or hardware."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from test_draft_coverage import run_cli

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import lanqiao
from lanqiao_support.sources import sources, verify
from lanqiao_support.trace import Monitor, replay

PAPERS = json.loads((lanqiao.ASSETS / "papers.json").read_bytes())
EXAMPLE = ROOT / "examples/lanqiao/17P.json"


class Lanqiao(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    @unittest.skipUnless(shutil.which("gcc"), "Optional host checks require GCC")
    def test_portable_c99_measurements(self):
        exe = self.root / "measurements.exe"
        subprocess.run(["gcc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-Wconversion", "-pedantic",
                        str(ROOT / "tests/lanqiao_measurement.c"), "-o", str(exe)], check=True, timeout=45)
        subprocess.run([str(exe)], check=True, timeout=10)

    def test_provenance_and_scope(self):
        result = run_cli("lanqiao")
        s = result["summary"]
        self.assertEqual((s["papers"], s["combined"], s["objective"], s["files"], s["pages"], s["practice"]),
                         (27, 4, 22, 49, 178, 81))
        self.assertEqual(s["editions"], list(range(6, 18)))
        self.assertEqual(len({p["id"] for p in PAPERS}), 27)
        self.assertEqual(len({f["file"] for f in sources(PAPERS)}), 49)
        self.assertEqual(len({f["sha256"] for f in sources(PAPERS)}), 49)
        for f in sources(PAPERS):
            self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$")
            self.assertRegex(f["file"], r"^第\d+届_[^/\\]+\.pdf$")
        for p in PAPERS:
            self.assertEqual(len(p["topics"]), len(set(p["topics"])))
            self.assertGreaterEqual(len(p["practice"]), 2)
            self.assertTrue(all(item["prompt"] and item["answer"] for item in p["practice"]))
            for rule in p["rules"]:
                start, end = re.match(r"第(\d+)(?:–(\d+))?页 · ", rule).groups()
                self.assertTrue(1 <= int(start) <= int(end or start) <= p["source"]["pages"])
            obj = p["objective"]
            if obj:
                self.assertEqual(obj["source"]["pages"], len(obj["focus"]))
                self.assertTrue(1 <= obj["practice"]["page"] <= len(obj["focus"]))
            else:
                self.assertTrue(p["id"] == "16P2" or p["kind"] == "综合卷")

    def test_router_and_variants(self):
        for q in ("蓝桥杯嵌入式测频", "CT117E-M4", "Lanqiao embedded firmware"):
            self.assertEqual(run_cli("find", q)["matches"][0]["subcommand"], "lanqiao")
        result = run_cli("lanqiao", "--year", "第十一届", "--stage", "省赛", "--session", "2")
        self.assertEqual([p["id"] for p in result["papers"]], ["11P2-U", "11P2-G"])
        result = run_cli("lanqiao", "--paper", "11p2", "--group", "研究生")
        self.assertEqual(result["papers"][0]["id"], "11P2-G")
        self.assertIn("互换", "".join(result["papers"][0]["rules"]))
        result = run_cli("lanqiao", "--paper", "15P", "--detail")
        self.assertEqual([p["id"] for p in result["papers"]], ["15P1", "15P2"])
        self.assertIsNone(run_cli("lanqiao", "--paper", "16P2")["papers"][0]["objective"])

    def test_filter_intersection_and_unknown(self):
        result = run_cli("lanqiao", "--topic", "adc", "--topic", "UART")
        self.assertTrue(result["papers"])
        for p in result["papers"]:
            self.assertTrue({"ADC", "串口"} <= set(p["topics"]))
        result = run_cli("lanqiao", "--search", "DMA", "--edition", "16")
        self.assertEqual([p["id"] for p in result["papers"]], ["16P1"])
        result = run_cli("lanqiao", "--search", "第十六届省赛")
        self.assertEqual([p["id"] for p in result["papers"]], ["16P1", "16P2"])
        result = run_cli("lanqiao", "--search", "PB15", "--year", "17")
        self.assertEqual(result["papers"][0]["id"], "17P")
        for flags in [("--paper", "11P1"), ("--paper", "17F"), ("--topic", "XYZ"), ("--stage", ""),
                      ("--paper", "06F", "--group", "U"), ("--year", "2026")]:
            self.assertIn("error", run_cli("lanqiao", *flags, expected=2))

    def test_source_verification_folder_and_zip(self):
        name, blob = "试卷.pdf", b"local fixture"
        papers = [{"source": {"file": name, "sha256": hashlib.sha256(blob).hexdigest()}, "objective": None}]
        sub = self.root / "样本"
        sub.mkdir()
        path = sub / name
        self.assertEqual(verify(sub, papers)["issues"][0]["reason"], "missing")
        path.write_bytes(blob)
        self.assertEqual(verify(sub, papers)["matched"], 1)
        path.write_bytes(b"changed")
        self.assertEqual(verify(sub, papers)["issues"][0]["reason"], "different")
        z = self.root / "样本.zip"
        with zipfile.ZipFile(z, "w", compression=zipfile.ZIP_DEFLATED) as out:
            out.writestr("多层/路径/" + name, blob)
            out.writestr("ignore.cmd", b"marker")
        self.assertEqual(verify(z, papers)["matched"], 1)
        self.assertFalse((self.root / "ignore.cmd").exists())
        with zipfile.ZipFile(z, "a") as out:
            out.writestr("副本/" + name, blob)
        self.assertEqual(verify(z, papers)["issues"][0]["reason"], "duplicate")
        self.assertEqual(path.read_bytes(), b"changed")

    def test_failed_source_comparison_prevents_export(self):
        dest = self.root / "study.html"
        result = run_cli("lanqiao", "--paper", "17P", "--source", self.root, "--out-html", dest, expected=1)
        self.assertEqual(len(result["verification"]["issues"]), 2)
        self.assertFalse(dest.exists())

    def test_html_scoped_offline_and_non_clobbering(self):
        dest = self.root / "小组练习.html"
        run_cli("lanqiao", "--paper", "16P", "--out-html", dest)
        text = dest.read_text(encoding="utf8")
        payload = json.loads(re.search(r'id="study" type="application/json">(.*?)</script>', text)[1])
        self.assertEqual([p["id"] for p in payload["papers"]], ["16P1", "16P2"])
        self.assertIn("PB15", payload["board"])
        self.assertNotIn("F103", payload["board"])
        for outside in ("15P1", "17P", "第14届国赛", "第17届"):
            self.assertNotIn(outside, text)
        self.assertIn("PA15", payload["papers"][1]["wiring"])
        self.assertIn("F103", lanqiao.board_notes(PAPERS[:1]))
        self.assertNotIn("G431", lanqiao.board_notes(PAPERS[:1]))
        self.assertNotRegex(text, r"<script[^>]+src=|https?://")
        self.assertNotIn(str(self.root), text)
        self.assertNotIn("__STUDY_DATA__", text)
        self.assertIn("error", run_cli("lanqiao", "--out-html", dest, expected=2))
        self.assertEqual(dest.read_text(encoding="utf8"), text)
        altered = deepcopy(PAPERS[:1])
        altered[0]["title"] = "</script><script>alert(1)"
        path = self.root / "escape.html"
        lanqiao.write_html(path, altered)
        self.assertNotIn(altered[0]["title"], path.read_text(encoding="utf8"))

    def test_replay_example_and_injected_failure(self):
        result = run_cli("lanqiao", "--replay", EXAMPLE)["trace"]
        self.assertIs(result["matched"], True)
        self.assertEqual(result["compared"], 27)
        trace = json.loads(EXAMPLE.read_bytes())
        trace["steps"][8]["observed"]["LD3"] = False
        path = self.root / "故障记录.json"
        path.write_text(json.dumps(trace), encoding="utf8")
        result = run_cli("lanqiao", "--paper", "17p", "--replay", path, expected=1)["trace"]
        self.assertEqual(result["mismatches"], 1)
        self.assertFalse(result["matched"])
        row = result["rows"][8]
        self.assertEqual(row["ms"], 11100)
        self.assertEqual(row["differences"], [{"field": "LD3", "expected": True, "observed": False}])
        self.assertIn("error", run_cli("lanqiao", "--paper", "16P", "--replay", path, expected=2))

    def test_duplicate_fields_and_invalid_types_fail_closed(self):
        path = self.root / "trace.json"
        path.write_text('{"paper":"17P","steps":[{"hz":999,"hz":1000,"mv":200}]}', encoding="utf8")
        self.assertIn("重复", run_cli("lanqiao", "--replay", path, expected=2)["error"])
        for edit in ({"observed": {"D": True}}, {"observed": {"LD1": 0}}, {"observed": {}},
                     {"observed": {"P": float("nan")}}, {"observed": {"QX": 3}},
                     {"mv": True}, {"hz": -1}, {"mv": 3301}, {"ticks": 0}, {"ticks": 100001},
                     {"ms": 300}, {"key": "B5"}, {"heldMs": 2000}, {"key": None}):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                replay({"paper": "17P", "steps": [{"mv": 0, "hz": 0, **edit}]})
        self.assertIsNone(replay({"paper": "17P", "steps": [{"mv": 0, "hz": 0}]})["matched"])

class PipelineMonitor(unittest.TestCase):
    @staticmethod
    def advance(m, ticks, mv=0, hz=0):
        for _ in range(ticks):
            sample = m.sample(mv, hz)
        return sample

    def test_volume_keeps_fraction_and_alarm_uses_raw_frequency(self):
        m = Monitor()
        for f, flow, alarm in [(799, 0, False), (800, 4, False), (8000, 40, False), (8001, 40, True)]:
            state = m.sample(0, f)
            self.assertEqual((state["F"], state["LD1"]), (flow, alarm))
        self.assertEqual(m.residual, 16800)
        m = Monitor()
        self.assertEqual(self.advance(m, 14, hz=8000)["Q"], 0)
        self.assertEqual(m.sample(0, 8000)["Q"], 1)
        self.assertEqual(self.advance(m, 15, hz=8000)["Q"], 2)
        m.litres = 999_999_998
        self.assertEqual(self.advance(m, 15, hz=8001)["Q"], 999_999_999)

    def test_volume_clear_only_at_valid_release(self):
        m = Monitor()
        self.advance(m, 29, hz=8000)
        self.assertEqual(m.sample(0, 8000, "B4", 1999)["Q"], 2)
        self.advance(m, 10, hz=8000)
        self.assertEqual(m.sample(0, 8000, "B4", 2000)["Q"], 0)
        self.assertEqual(m.residual, 0)
        self.assertEqual(self.advance(m, 14, hz=8000)["Q"], 0)
        self.assertEqual(m.sample(0, 8000)["Q"], 1)

    def test_zero_calibration_recomputes_slope_and_guards_full_scale(self):
        m = Monitor()
        self.assertEqual(m.sample(300, 0, "B3", 1999)["VoffsetMv"], 0)
        self.assertEqual(m.sample(300, 0, "B3", 2000)["P"], 0)
        for mv, pressure in [(299, 0), (300, 0), (1800, 5), (3300, 10)]:
            self.assertEqual(m.sample(mv, 0)["P"], pressure)
        with self.assertRaisesRegex(ValueError, "3300"):
            m.sample(3300, 0, "B3", 2000)

    def test_control_uses_exact_dead_band_not_display_precision(self):
        m = Monitor()
        m.sample(300, 0, "B3", 2050)
        m.sample(1650, 0, "B2")
        self.assertEqual(self.advance(m, 10, 1650)["D"], 5)
        below = self.advance(m, 10, 1649)
        self.assertEqual((below["P"], below["D"]), (4.5, 6))
        self.assertEqual(self.advance(m, 10, 1950)["D"], 6)
        above = self.advance(m, 10, 1951)
        self.assertEqual((above["P"], above["D"]), (5.5, 5))
        self.assertEqual(self.advance(m, 950, 0)["D"], 95)
        self.assertEqual(self.advance(m, 950, 3300)["D"], 5)

    def test_only_page_exit_can_commit_and_manual_ramp_holds(self):
        m = Monitor()
        m.sample(0, 0, "B1")
        m.sample(0, 0, "B3")
        self.assertEqual(m.edit["TarD"], 10)
        before = self.advance(m, 30)
        self.assertEqual((before["D"], before["TarD"], before["LD4"]), (5, 5, False))
        start = m.sample(0, 0, "B1")
        self.assertEqual((start["D"], start["TarD"], start["LD4"]), (5, 10, True))
        self.assertEqual(self.advance(m, 9)["D"], 5)
        self.assertEqual(m.sample(0, 0)["D"], 6)
        m.sample(0, 0, "B3")
        self.assertEqual(m.active["FH"], 20)
        self.assertEqual(m.edit["FH"], 21)
        m.sample(0, 0, "B1")
        self.assertEqual(m.active["FH"], 21)
        end = self.advance(m, 38)
        self.assertEqual((end["D"], end["LD4"]), (10, False))
        self.assertEqual(self.advance(m, 30)["D"], 10)

    def test_alarms_are_independent_and_recover_without_stale_timers(self):
        m = Monitor(duty=65)
        m.active["TarD"] = 65
        self.assertFalse(self.advance(m, 30, hz=1999)["LD2"])
        m.active["TarD"] = m.duty = 70
        self.assertFalse(self.advance(m, 30, hz=2000)["LD2"])
        self.assertFalse(self.advance(m, 21, hz=1999)["LD2"])
        self.assertTrue(m.sample(0, 1999)["LD2"])
        self.assertFalse(m.sample(0, 4001)["LD2"])
        self.assertFalse(self.advance(m, 20, hz=4001)["LD3"])
        self.assertTrue(m.sample(0, 4001)["LD3"])
        self.assertFalse(m.sample(330, 4001)["LD3"])
        self.assertFalse(self.advance(m, 21, 329, 4001)["LD3"])
        self.assertTrue(m.sample(329, 4001)["LD3"])
        self.assertFalse(m.sample(329, 4000)["LD3"])

    def test_inactive_target_mode_and_parameter_bounds(self):
        m = Monitor()
        for _ in range(2):
            m.sample(0, 0, "B1")
            self.assertEqual(list(m.edit)[m.focus], "TarD")
            m.sample(0, 0, "B2")
            for _ in range(20):
                m.sample(0, 0, "B3")
            state = m.sample(0, 0, "B1")
            self.assertEqual(state["TarP"], 9.5)
            self.assertFalse(state["LD4"])
            self.assertEqual(list(m.edit)[m.focus], "FH")
            for field, bound in [("FH", 4), ("FL", 4), ("PL", 2), ("DH", 5)]:
                for _ in range(40):
                    m.sample(0, 0, "B4")
                self.assertEqual(m.edit[field], bound)
                m.sample(0, 0, "B2")
            m.sample(0, 0, "B1")
        self.assertEqual(m.page, "MAIN")
        self.assertEqual(m.offset, 0)


if __name__ == "__main__":
    unittest.main()
