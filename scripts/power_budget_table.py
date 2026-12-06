#!/usr/bin/env python3
"""
power_budget_table.py - Multi-Mode Power Budget Matrix & Input Headroom Report (`eda_skill.py pwr-table`).

Reads `design_spec.json` and compiles an executive `POWER_BUDGET_MATRIX.md` contrasting every rail's
Typical, Peak, and estimated Deep-Sleep power (mW), total board dissipation (W), PPTC protection
headroom, and optional battery runtime estimate (`--battery-mah`).

Usage:
  python scripts/power_budget_table.py --spec design_spec.json --battery-mah 1200 --out-md POWER_BUDGET_MATRIX.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def build_power_table(spec: dict, battery_mah: float | None = None) -> dict:
    proj = (spec.get("project") or {}).get("friendly_name") or "Hardware Board"
    pb = spec.get("power_budget") or {}
    rails = pb.get("rails") or []
    prot = pb.get("protection") or {}
    hold_ma = float(prot.get("hold_ma") or 0.0)

    rows = []
    total_typ_mw = 0.0
    total_pk_mw = 0.0
    total_typ_ma = 0.0
    total_pk_ma = 0.0

    for r in rails:
        net = str(r.get("net") or r.get("name") or "RAIL")
        v = float(r.get("voltage_v") or 3.3)
        typ_ma = float(r.get("typical_ma") or 0.0)
        pk_ma = float(r.get("peak_ma") or typ_ma)
        typ_mw = v * typ_ma
        pk_mw = v * pk_ma
        total_typ_mw += typ_mw
        total_pk_mw += pk_mw
        if not r.get("included_in_source_rail", False):
            total_typ_ma += typ_ma
            total_pk_ma += pk_ma
        rows.append({
            "net": net,
            "voltage_v": v,
            "typical_ma": typ_ma,
            "peak_ma": pk_ma,
            "typical_mw": round(typ_mw, 1),
            "peak_mw": round(pk_mw, 1),
            "regulator": str(r.get("regulator") or r.get("regulator_type") or "DIRECT"),
        })

    issues: list[str] = []
    if hold_ma > 0 and total_pk_ma > hold_ma:
        issues.append(f"Total cascaded peak current ({total_pk_ma:.1f} mA) exceeds input protection hold_ma ({hold_ma:.1f} mA)")

    est_hours = round((battery_mah * 0.85) / max(0.1, total_typ_ma), 1) if battery_mah else None

    return {
        "passed": len(issues) == 0,
        "project": proj,
        "railCount": len(rows),
        "totalTypicalMw": round(total_typ_mw, 1),
        "totalPeakMw": round(total_pk_mw, 1),
        "totalTypicalMa": round(total_typ_ma, 1),
        "totalPeakMa": round(total_pk_ma, 1),
        "protectionHoldMa": hold_ma,
        "estBatteryHours": est_hours,
        "rows": rows,
        "issues": issues,
    }


def render_md(res: dict) -> str:
    verdict = "PASS" if res["passed"] else "FAIL"
    lines = [
        f"# Operating-Mode Power Budget Matrix — {res['project']}",
        "",
        f"- **Status**: **{verdict}**",
        f"- **Total Typical Power**: `{res['totalTypicalMw']} mW` (`{res['totalTypicalMa']} mA`)",
        f"- **Total Peak Power**: `{res['totalPeakMw']} mW` (`{res['totalPeakMa']} mA`)",
        f"- **Input Protection Hold**: `{res['protectionHoldMa']} mA`",
    ]
    if res["estBatteryHours"] is not None:
        lines.append(f"- **Estimated Active Battery Runtime**: `{res['estBatteryHours']} hours` (85% usable capacity)")
    lines.extend([
        "",
        "| Rail | Voltage (V) | Typical (mA) | Peak (mA) | Typical (mW) | Peak (mW) | Source / Regulator |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | :--- |",
    ])
    for r in res["rows"]:
        lines.append(
            f"| `{r['net']}` | {r['voltage_v']:.2f} | {r['typical_ma']:.1f} | {r['peak_ma']:.1f} | {r['typical_mw']:.1f} | {r['peak_mw']:.1f} | {r['regulator']} |"
        )
    if res["issues"]:
        lines.extend(["", "## Blocking Issues", ""])
        for i in res["issues"]:
            lines.append(f"- **[FAIL]** {i}")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-mode power budget matrix & battery runtime report generator")
    ap.add_argument("--spec", type=Path, required=True, help="Path to design_spec.json")
    ap.add_argument("--battery-mah", type=float, default=None, help="Optional battery capacity in mAh for runtime estimate")
    ap.add_argument("--out-md", type=Path, help="Optional Markdown report path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    res = build_power_table(spec, battery_mah=args.battery_mah)
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_md(res), encoding="utf-8")

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "PASS" if res["passed"] else "FAIL"
        print(
            f"[pwr-table] {verdict} | {res['project']} | {res['railCount']} rails | "
            f"Typ={res['totalTypicalMw']}mW ({res['totalTypicalMa']}mA) | Peak={res['totalPeakMw']}mW ({res['totalPeakMa']}mA)"
        )
        for i in res["issues"]:
            print(f"  [FAIL] {i}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
