#!/usr/bin/env python3
"""
self_test_report.py - CI JUnit XML & Categorized Markdown Self-Test Report Generator (`eda_skill.py test-report`).

Parses a saved `self_test.py` output log (`--from-log`) OR executes `scripts/self_test.py` directly,
categorizing every `[PASS]` / `[FAIL]` assertion by engineering domain (Schematic, PCB/DFM, Power/Analog,
BOM/Sourcing, ECO/Locks, Compliance/Firmware) and emitting:
  - Standard CI **JUnit XML** (`--out-junit self_test_junit.xml`)
  - Executive **Markdown QA Report** (`--out-md SELF_TEST_REPORT.md`)

Usage:
  python scripts/self_test_report.py --from-log test.log --out-junit self_test_junit.xml --out-md SELF_TEST_REPORT.md
  python scripts/self_test_report.py --out-junit self_test_junit.xml --out-md SELF_TEST_REPORT.md
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
LINE_RE = re.compile(r"^\[(PASS|FAIL)\]\s+(.+)$")


def _classify(case_name: str) -> str:
    low = case_name.lower()
    if any(k in low for k in ("sch_", "sch-", "schematic", "netlist", "erc_topology")):
        return "Schematic & Netlist"
    if any(k in low for k in ("pcb_", "gerber", "layout", "dxf", "enclosure", "ibom", "pogo", "fixture")):
        return "PCB, Gerber & Mechanical"
    if any(k in low for k in ("eco", "lock_")):
        return "Incremental ECO & Locks"
    if any(k in low for k in ("bom", "jlc_", "quote", "cross_audit", "fab_package")):
        return "BOM, Sourcing & Fab Pack"
    if any(k in low for k in ("power", "dcdc", "mosfet", "tvs", "crystal", "fuse", "motor", "opamp", "analog", "rf_", "thermal", "battery", "adc", "uart", "spi", "led_", "can_rs485", "impedance")):
        return "Power, Analog & SI Solvers"
    return "System, Firmware & Compliance"


def parse_log(text: str) -> list[dict]:
    cases: list[dict] = []
    for ln in text.splitlines():
        m = LINE_RE.match(ln.strip())
        if m:
            status, name = m.group(1), m.group(2).strip()
            cases.append({"status": status, "name": name, "category": _classify(name)})
    return cases


def write_junit(cases: list[dict], out_path: Path, elapsed_s: float) -> None:
    failures = sum(1 for c in cases if c["status"] == "FAIL")
    suite = ET.Element("testsuite", {
        "name": "eda-concept-to-fab",
        "tests": str(len(cases)),
        "failures": str(failures),
        "time": f"{elapsed_s:.2f}",
    })
    for c in cases:
        tc = ET.SubElement(suite, "testcase", {"classname": c["category"], "name": c["name"]})
        if c["status"] == "FAIL":
            fail = ET.SubElement(tc, "failure", {"message": c["name"]})
            fail.text = f"FAILED: {c['name']}"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(suite).write(out_path, encoding="utf-8", xml_declaration=True)


def render_md(cases: list[dict], elapsed_s: float) -> str:
    passed = sum(1 for c in cases if c["status"] == "PASS")
    failed = sum(1 for c in cases if c["status"] == "FAIL")
    cat_pass = Counter(c["category"] for c in cases if c["status"] == "PASS")
    cat_fail = Counter(c["category"] for c in cases if c["status"] == "FAIL")
    cats = sorted(set(cat_pass) | set(cat_fail))

    lines = [
        "# Skill Regression Self-Test QA Report",
        "",
        f"- **Verdict**: **{'PASS' if failed == 0 and passed > 0 else 'FAIL'}**",
        f"- **Total Checks**: `{len(cases)}` (`{passed}` PASS / `{failed}` FAIL) | **Elapsed**: `{elapsed_s:.2f}s`",
        "",
        "## Coverage by Engineering Domain",
        "",
        "| Domain | Passed | Failed |",
        "| :--- | ---: | ---: |",
    ]
    for cat in cats:
        lines.append(f"| {cat} | {cat_pass[cat]} | {cat_fail[cat]} |")

    if failed:
        lines.extend(["", "## Failed Cases", ""])
        for c in cases:
            if c["status"] == "FAIL":
                lines.append(f"- **[FAIL]** `{c['name']}`")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate JUnit XML & categorized Markdown report from self_test.py")
    ap.add_argument("--from-log", type=Path, help="Parse an existing self_test.py log instead of re-running")
    ap.add_argument("--online", action="store_true", help="Pass --online when executing self_test.py")
    ap.add_argument("--out-junit", type=Path, help="Output JUnit XML path")
    ap.add_argument("--out-md", type=Path, help="Output Markdown QA report path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    t0 = time.monotonic()
    if args.from_log:
        raw_text = args.from_log.read_text(encoding="utf-8-sig", errors="replace")
        rc = 0
    else:
        cmd = [sys.executable, str(SCRIPTS_DIR / "self_test.py"), *(["--online"] if args.online else [])]
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        raw_text = proc.stdout + "\n" + proc.stderr
        rc = proc.returncode
    elapsed = time.monotonic() - t0

    cases = parse_log(raw_text)
    passed = sum(1 for c in cases if c["status"] == "PASS")
    failed = sum(1 for c in cases if c["status"] == "FAIL")
    ok = (rc == 0) and (failed == 0) and (passed > 0)

    if args.out_junit:
        write_junit(cases, args.out_junit, elapsed)
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_md(cases, elapsed), encoding="utf-8")

    summary = {"ok": ok, "total": len(cases), "passed": passed, "failed": failed, "elapsedSec": round(elapsed, 2)}
    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(f"[test-report] {'PASS' if ok else 'FAIL'} | {passed}/{len(cases)} PASS ({failed} FAIL) in {elapsed:.2f}s")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
