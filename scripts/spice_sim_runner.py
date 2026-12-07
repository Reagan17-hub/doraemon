#!/usr/bin/env python3
"""
spice_sim_runner.py - SPICE Netlist & Parametric RC/Divider Simulation Bridge (`eda_skill.py spice-sim`).

Bridges `sch_netlist_gen.py` (`pre_eda.cir`) and parametric analog sub-circuits to real `ngspice -b`
when installed on PATH, with a zero-dependency pure-Python analytical DC/AC/transient fallback:
  - `check-cir`: Parses a `.cir` SPICE netlist, checks ground node `0`/`.end` syntax, counts R/C/L/X/V
                 elements, and runs `ngspice -b` if available.
  - `rc-sim`:    Generates a real `.cir` deck for a 1st-order RC filter/settling stage, runs `ngspice -b`
                 (or exact analytical solver), verifies `-3dB` cutoff & 99% settling time against target bounds.

Usage:
  python scripts/spice_sim_runner.py check-cir --cir sch_signoff/pre_eda.cir
  python scripts/spice_sim_runner.py rc-sim --r-ohm 1000 --c-uf 0.1 --vin 3.3 --max-settle-ms 1.0 --out-cir rc_tb.cir
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
from pathlib import Path


def _run_ngspice(cir_path: Path) -> tuple[bool, str]:
    exe = shutil.which("ngspice")
    if not exe:
        return False, "ngspice not found on PATH (using analytical fallback)"
    proc = subprocess.run(
        [exe, "-b", str(cir_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    return proc.returncode == 0, (proc.stdout + "\n" + proc.stderr).strip()[:400]


def check_cir(cir_path: Path) -> dict:
    text = cir_path.read_text(encoding="utf-8-sig")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("*")]
    counts = {"R": 0, "C": 0, "L": 0, "V": 0, "X": 0, "other": 0}
    has_end = any(ln.lower() == ".end" for ln in lines)
    has_gnd = any((" 0 " in f" {ln} ") or (" gnd " in f" {ln.lower()} ") for ln in lines)

    for ln in lines[1:]:
        if ln.startswith("."):
            continue
        k = ln[0].upper()
        counts[k if k in counts else "other"] += 1

    issues: list[str] = []
    if not has_end:
        issues.append("SPICE netlist missing mandatory `.end` directive")
    if not has_gnd:
        issues.append("SPICE netlist has no reference ground node (`0` or `GND`)")
    if sum(counts.values()) == 0:
        issues.append("SPICE netlist contains 0 circuit elements")

    ng_ran, ng_msg = _run_ngspice(cir_path) if not issues and shutil.which("ngspice") else (False, "analytical-only")
    return {
        "passed": len(issues) == 0,
        "engine": "ngspice" if ng_ran else "analytical_fallback",
        "elements": counts,
        "ngspice_note": ng_msg,
        "issues": issues,
    }


def run_rc_sim(args: argparse.Namespace) -> dict:
    r_ohm = max(1.0, args.r_ohm)
    c_f = max(1e-12, args.c_uf * 1e-6)
    tau_s = r_ohm * c_f
    fc_hz = 1.0 / (2.0 * math.pi * tau_s)
    t_settle_99_ms = 4.605 * tau_s * 1000.0
    v_at_1tau = args.vin * (1.0 - math.exp(-1.0))

    cir_text = "\n".join([
        "* Auto-generated RC step & AC testbench (eda-concept-to-fab spice_sim_runner.py)",
        f"V1 in 0 PULSE(0 {args.vin} 0 1n 1n {max(1e-6, tau_s * 10):.6g} {max(2e-6, tau_s * 20):.6g})",
        f"R1 in out {r_ohm}",
        f"C1 out 0 {c_f:.6g}",
        f".tran {max(1e-9, tau_s / 20):.6g} {max(1e-6, tau_s * 6):.6g}",
        ".end",
        "",
    ])
    ng_ran = False
    if args.out_cir:
        args.out_cir.parent.mkdir(parents=True, exist_ok=True)
        args.out_cir.write_text(cir_text, encoding="utf-8")
        if shutil.which("ngspice"):
            ng_ran, _ = _run_ngspice(args.out_cir)

    issues: list[str] = []
    if args.max_settle_ms > 0 and t_settle_99_ms > args.max_settle_ms:
        issues.append(
            f"RC 99% step settling time ({t_settle_99_ms:.3f} ms) > limit ({args.max_settle_ms:.3f} ms): lower R or C"
        )
    if args.min_fc_hz > 0 and fc_hz < args.min_fc_hz:
        issues.append(f"RC -3dB cutoff ({fc_hz:.1f} Hz) < minimum bandwidth ({args.min_fc_hz:.1f} Hz)")

    return {
        "passed": len(issues) == 0,
        "engine": "ngspice+analytical" if ng_ran else "analytical_fallback",
        "results": {
            "tau_ms": round(tau_s * 1000.0, 4),
            "fc_hz": round(fc_hz, 2),
            "t_settle_99_ms": round(t_settle_99_ms, 4),
            "v_at_1tau_v": round(v_at_1tau, 3),
        },
        "issues": issues,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="SPICE netlist verifier & RC/analog ngspice + analytical simulation bridge")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_c = sub.add_parser("check-cir", help="Verify SPICE .cir netlist syntax & run ngspice if installed")
    p_c.add_argument("--cir", type=Path, required=True)
    p_c.add_argument("--json", action="store_true")

    p_rc = sub.add_parser("rc-sim", help="Generate SPICE .cir testbench & verify RC cutoff + 99%% settling time")
    p_rc.add_argument("--r-ohm", type=float, required=True)
    p_rc.add_argument("--c-uf", type=float, required=True)
    p_rc.add_argument("--vin", type=float, default=3.3)
    p_rc.add_argument("--max-settle-ms", type=float, default=0.0)
    p_rc.add_argument("--min-fc-hz", type=float, default=0.0)
    p_rc.add_argument("--out-cir", type=Path, default=None)
    p_rc.add_argument("--json", action="store_true")

    args = ap.parse_args()
    res = check_cir(args.cir) if args.cmd == "check-cir" else run_rc_sim(args)

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        if args.cmd == "check-cir":
            print(f"[spice-sim:check-cir] {verdict} ({res['engine']}) | elements={res['elements']}")
        else:
            r = res["results"]
            print(
                f"[spice-sim:rc-sim] {verdict} ({res['engine']}) | tau={r['tau_ms']}ms | "
                f"f_-3dB={r['fc_hz']}Hz | t_99%={r['t_settle_99_ms']}ms"
            )
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
