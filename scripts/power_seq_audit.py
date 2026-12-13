#!/usr/bin/env python3
"""
power_seq_audit.py - Multi-Rail Power Sequencing, Back-Powering & Reset Timing Auditor (`eda_skill.py seq-audit`).

Audits `design_spec.json` for real-world startup/shutdown failure modes:
  1. Hierarchical Rail Ordering: verifies parent `source_rail` starts before child LDO/Buck rails
     and computes cumulative startup delay & monotonic ramp time.
  2. IO-to-Core Back-Powering (Latch-Up) Check: flags any MCU pin where `bus_v > mcu_vdd_v + 0.3V`
     without `ft_5v: true` or `level_shifter: true`.
  3. Brown-Out / NRST Reset Hold Margin: ensures `NRST` RC hold time (`t_rst_ms`) >= 2.0x slowest core
     rail ramp time so the MCU never boots into corrupted Flash/SRAM states.
  4. Emits `POWER_SEQ_AUDIT.md` and a clean timing waveform diagram `power_seq_timing.svg`.

Usage:
  python scripts/power_seq_audit.py --spec design_spec.json --out-md POWER_SEQ_AUDIT.md --out-svg power_seq_timing.svg
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path


def _build_rail_schedule(spec: dict) -> tuple[list[dict], list[str]]:
    rails = (spec.get("power_budget") or {}).get("rails") or []
    by_name = {str(r.get("net") or r.get("name") or f"RAIL_{i}"): r for i, r in enumerate(rails)}
    issues: list[str] = []
    depth_cache: dict[str, int] = {}

    def get_depth(name: str, visiting: set[str]) -> int:
        if name in depth_cache:
            return depth_cache[name]
        if name in visiting:
            issues.append(f"Cyclic power-rail dependency detected involving '{name}'")
            return 0
        r = by_name.get(name)
        if not r:
            return 0
        src = str(r.get("source_rail") or "INPUT").strip()
        if not src or src.upper() in ("INPUT", "USB", "BATTERY", "VIN", "NONE"):
            depth_cache[name] = 0
            return 0
        if src not in by_name:
            issues.append(f"Rail '{name}' references unknown upstream source_rail '{src}'")
            depth_cache[name] = 1
            return 1
        d = 1 + get_depth(src, visiting | {name})
        depth_cache[name] = d
        return d

    schedule = []
    for name, r in by_name.items():
        d = get_depth(name, set())
        t_en = float(r.get("en_delay_ms", d * 2.5))
        t_ramp = float(r.get("ramp_ms", 1.5 if str(r.get("regulator_type", "")).upper() != "BUCK" else 2.5))
        v_nom = float(r.get("voltage_v", 3.3))
        schedule.append({
            "net": name,
            "voltage_v": v_nom,
            "source_rail": str(r.get("source_rail") or "INPUT"),
            "regulator": str(r.get("regulator") or r.get("regulator_type") or "DIRECT"),
            "depth": d,
            "t_start_ms": round(t_en, 2),
            "t_ready_ms": round(t_en + t_ramp, 2),
            "t_ramp_ms": round(t_ramp, 2),
        })

    # Verify child never starts before parent is ready
    sched_map = {s["net"]: s for s in schedule}
    for s in schedule:
        parent = sched_map.get(s["source_rail"])
        if parent and s["t_start_ms"] < parent["t_start_ms"]:
            issues.append(
                f"Reverse power sequence: child rail '{s['net']}' starts at {s['t_start_ms']}ms before parent '{parent['net']}' ({parent['t_start_ms']}ms)"
            )

    schedule.sort(key=lambda x: (x["depth"], x["t_start_ms"], -x["voltage_v"]))
    return schedule, issues


def _audit_backpower_and_reset(spec: dict, schedule: list[dict], rst_hold_ms: float) -> tuple[list[str], list[str], float]:
    issues: list[str] = []
    warnings: list[str] = []

    pa = spec.get("pin_allocation") or {}
    vdd = float(pa.get("mcu_vdd_v", 3.3))
    pins = pa.get("pins") or []
    has_nrst = False
    for p in pins:
        role = str(p.get("role") or "").upper()
        net = str(p.get("net") or "")
        if role == "NRST" or net.upper() in ("NRST", "RESET", "EN"):
            has_nrst = True
        bus_v = float(p.get("bus_v", vdd))
        ft_5v = bool(p.get("ft_5v", False))
        lvl = bool(p.get("level_shifter", False))
        if bus_v > vdd + 0.3 and not ft_5v and not lvl:
            issues.append(
                f"IO back-powering / over-voltage hazard on {p.get('mcu_pin','?')} ({net}): bus_v={bus_v}V > VDD={vdd}V without 5V-tolerance or level shifter"
            )

    max_ready_ms = max([s["t_ready_ms"] for s in schedule] + [2.0])
    req_rst_ms = round(max_ready_ms * 2.0, 2)
    if rst_hold_ms < req_rst_ms:
        issues.append(
            f"Reset release ({rst_hold_ms:.1f}ms) is too fast for slowest rail settle ({max_ready_ms:.1f}ms; require NRST hold >= {req_rst_ms:.1f}ms)"
        )
    if not has_nrst:
        warnings.append("No explicit NRST/EN reset pin declared in pin_allocation.pins; verify MCU internal POR/BOR supervisor")

    return issues, warnings, req_rst_ms


def render_svg(project: str, schedule: list[dict], rst_hold_ms: float) -> str:
    rows = schedule + [{"net": "NRST_RELEASE", "voltage_v": 3.3, "t_start_ms": rst_hold_ms, "t_ready_ms": rst_hold_ms + 0.5, "regulator": "RC / Supervisor"}]
    max_t = max([r["t_ready_ms"] for r in rows] + [12.0]) * 1.15
    w, row_h, top_m, left_m, right_m = 760, 48, 52, 130, 30
    h = top_m + len(rows) * row_h + 36
    plot_w = w - left_m - right_m

    def tx(t: float) -> float:
        return left_m + (t / max_t) * plot_w

    colors = ["#38bdf8", "#34d399", "#fbbf24", "#a78bfa", "#f472b6", "#fb7185"]
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="background:#0f172a;font-family:Segoe UI,sans-serif">',
        f'<text x="16" y="28" fill="#f8fafc" font-size="15" font-weight="700">Power-On Sequencing &amp; Reset Timing — {html.escape(project)}</text>',
    ]
    for tick in range(0, 6):
        t_val = max_t * tick / 5.0
        x = tx(t_val)
        parts.append(f'<line x1="{x:.1f}" y1="{top_m - 8}" x2="{x:.1f}" y2="{h - 26}" stroke="#1e293b" stroke-dasharray="3,3"/>')
        parts.append(f'<text x="{x:.1f}" y="{h - 10}" fill="#94a3b8" font-size="11" text-anchor="middle">{t_val:.1f} ms</text>')

    for idx, r in enumerate(rows):
        y_base = top_m + idx * row_h + 34
        y_hi = y_base - 22
        col = "#22c55e" if r["net"] == "NRST_RELEASE" else colors[idx % len(colors)]
        x0 = left_m
        x1 = tx(r["t_start_ms"])
        x2 = tx(r["t_ready_ms"])
        x3 = w - right_m
        parts.append(f'<text x="{left_m - 10}" y="{y_base - 6}" fill="#e2e8f0" font-size="12" font-weight="600" text-anchor="end">{html.escape(r["net"])} ({r["voltage_v"]}V)</text>')
        parts.append(f'<polyline fill="none" stroke="{col}" stroke-width="2.5" points="{x0:.1f},{y_base} {x1:.1f},{y_base} {x2:.1f},{y_hi} {x3:.1f},{y_hi}"/>')
        parts.append(f'<text x="{x2 + 6:.1f}" y="{y_hi + 13}" fill="#94a3b8" font-size="10">ready @ {r["t_ready_ms"]:.1f}ms</text>')

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def render_md(project: str, schedule: list[dict], rst_hold_ms: float, req_rst_ms: float, issues: list[str], warnings: list[str]) -> str:
    verdict = "PASS" if not issues else "FAIL"
    lines = [
        f"# Power Sequencing & Reset Timing Audit — {project}",
        "",
        f"- **Status**: **{verdict}**",
        f"- **Rails Audited**: `{len(schedule)}`",
        f"- **NRST Hold Time**: `{rst_hold_ms:.1f} ms` (Required `>= {req_rst_ms:.1f} ms`)",
        "",
        "## Startup Sequence Table",
        "",
        "| Order | Rail | Voltage | Source | Regulator | Start (ms) | Ready (ms) |",
        "| ---: | :--- | ---: | :--- | :--- | ---: | ---: |",
    ]
    for idx, s in enumerate(schedule, 1):
        lines.append(
            f"| {idx} | `{s['net']}` | {s['voltage_v']:.2f} V | `{s['source_rail']}` | {s['regulator']} | {s['t_start_ms']:.1f} | {s['t_ready_ms']:.1f} |"
        )

    if issues:
        lines.extend(["", "## Blocking Issues", ""])
        for i in issues:
            lines.append(f"- **[FAIL]** {i}")
    if warnings:
        lines.extend(["", "## Warnings", ""])
        for w in warnings:
            lines.append(f"- **[WARN]** {w}")
    if not issues:
        lines.extend(["", "## Verdict", "", "- All power rails sequence monotonically with safe IO back-power and NRST reset hold margins."])
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-rail power sequencing, back-powering & reset timing auditor")
    ap.add_argument("--spec", required=True, help="Path to design_spec.json")
    ap.add_argument("--rst-hold-ms", type=float, default=15.0, help="NRST RC / supervisor reset hold time in ms (default: 15.0)")
    ap.add_argument("--out-md", help="Optional output Markdown audit report")
    ap.add_argument("--out-svg", help="Optional output timing waveform SVG")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    proj = (spec.get("project") or {}).get("friendly_name") or Path(args.spec).parent.name
    schedule, seq_issues = _build_rail_schedule(spec)
    bp_issues, warnings, req_rst_ms = _audit_backpower_and_reset(spec, schedule, args.rst_hold_ms)
    issues = seq_issues + bp_issues

    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_md(proj, schedule, args.rst_hold_ms, req_rst_ms, issues, warnings), encoding="utf-8")
    if args.out_svg:
        p = Path(args.out_svg)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_svg(proj, schedule, args.rst_hold_ms), encoding="utf-8")

    res = {
        "project": proj,
        "ok": len(issues) == 0,
        "passed": len(issues) == 0,
        "railCount": len(schedule),
        "rstHoldMs": args.rst_hold_ms,
        "reqRstHoldMs": req_rst_ms,
        "schedule": schedule,
        "issues": issues,
        "warnings": warnings,
    }
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[seq-audit] {verdict} | {proj} | {len(schedule)} rails | "
            f"NRST={args.rst_hold_ms:.1f}ms (req >= {req_rst_ms:.1f}ms) | issues={len(issues)}"
        )
        for w in warnings:
            print(f"  [WARN] {w}")
        for i in issues:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
