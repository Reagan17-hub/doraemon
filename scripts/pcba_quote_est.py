#!/usr/bin/env python3
"""
pcba_quote_est.py - Turnkey PCBA Batch Cost & Unit Landed COGS Estimator (`eda_skill.py quote`).

Computes transparent JLCPCB-style turnkey PCBA quotes across production volumes
(5 / 10 / 50 / 100 / 500 boards) from `design_spec.json` + BOM CSV (+ optional `jlc_stock_report.json`):
  - Bare PCB fabrication (2L/4L/6L, board area m^2, <=100x100mm promo, ENIG finish surcharge)
  - SMT Assembly setup, stencil, solder-joint fee ($0.0017/joint), Extended feeder fees ($3/type),
    dual-side assembly & THT hand-solder surcharge
  - Volume-tiered component BOM cost & international courier shipping estimate
  - Emits JSON, `PCBA_QUOTE_ESTIMATE.md`, and a vector SVG cost-curve chart (`pcba_cost_curve.svg`)

Usage:
  python scripts/pcba_quote_est.py --spec design_spec.json --bom pre_eda_bom.csv --out-md PCBA_QUOTE_ESTIMATE.md --out-svg pcba_cost_curve.svg
"""
from __future__ import annotations

import argparse
import csv
import html
import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jlc_stock_check import read_text_auto  # noqa: E402

# Known ultra-common JLC Basic passive/standard C-numbers
COMMON_BASIC_HINTS = {
    "C25744", "C25905", "C307331", "C96446", "C19702", "C1525", "C14663",
    "C2128", "C8678", "C6186", "C25879", "C25804", "C17414", "C2286", "C2297",
}

BATCH_TIERS = [
    (5,   1.00, 18.0),
    (10,  0.94, 22.0),
    (50,  0.80, 38.0),
    (100, 0.72, 55.0),
    (500, 0.60, 120.0),
]


def _estimate_part_stats(bom_path: Path | None, stock_json_path: Path | None, target_bom_usd: float) -> dict:
    total_qty = 0
    unique_skus = 0
    extended_types = 0
    tht_parts = 0
    total_pins_est = 0
    bom_unit_usd = 0.0

    if stock_json_path and stock_json_path.exists():
        st = json.loads(stock_json_path.read_text(encoding="utf-8-sig"))
        bom_unit_usd = float(st.get("singleBoardBomUsd") or 0.0)
        extended_types = int(st.get("extendedPartTypes") or 0)

    if bom_path and bom_path.exists():
        text = read_text_auto(bom_path)
        sample = text[:2048]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
        except csv.Error:
            dialect = csv.excel
        rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
        unique_skus = len(rows)
        est_ext = 0
        est_bom = 0.0
        for row in rows:
            norm = {str(k).strip().lower(): str(v).strip() for k, v in row.items() if k}
            des_s = norm.get("designator") or norm.get("designators") or ""
            des_list = [d.strip() for d in re.split(r"[,\s;]+", des_s) if d.strip()]
            qty_s = norm.get("quantity") or norm.get("qty") or ""
            qty = int(qty_s) if qty_s.isdigit() else max(1, len(des_list))
            lcsc = (norm.get("lcsc") or norm.get("lcsc part") or norm.get("supplier part") or "").upper()
            blob = f"{norm.get('comment','')} {norm.get('value','')} {norm.get('footprint','')} {norm.get('package','')} {des_s}".upper()

            total_qty += qty
            if any(k in blob for k in ("HDR", "PINHDR", "THT", "DIP", "PH-2", "2.54MM")):
                tht_parts += qty
                total_pins_est += qty * 4
            elif any(k in blob for k in ("WROOM", "ESP32", "STM32", "LQFP", "QFN")):
                total_pins_est += qty * 40
            elif any(k in blob for k in ("TYPE-C", "USBC", "FPC")):
                total_pins_est += qty * 16
            elif any(k in blob for k in ("SOP", "SOIC", "SOT-23-6", "SOT23-6", "ESOP")):
                total_pins_est += qty * 8
            elif any(k in blob for k in ("SOT-223", "SOT-23", "SOT23")):
                total_pins_est += qty * 3
            else:
                total_pins_est += qty * 2

            is_basic = (lcsc in COMMON_BASIC_HINTS) or (
                re.match(r"^(R|C)\d+", des_list[0].upper()) if des_list else False
            )
            if not is_basic:
                est_ext += 1

            # Rough BOM price estimate if no live stock JSON was supplied
            if any(k in blob for k in ("ESP32", "WROOM")):
                est_bom += qty * 3.80
            elif any(k in blob for k in ("STM32", "RP2040", "NRF52")):
                est_bom += qty * 2.20
            elif any(k in blob for k in ("SHT30", "AHT20", "BME280")):
                est_bom += qty * 1.40
            elif any(k in blob for k in ("TYPE-C", "FPC", "BUZZER", "TP4056", "USBLC6")):
                est_bom += qty * 0.25
            elif any(k in blob for k in ("AMS1117", "SOT", "DIODE", "SS34", "LED")):
                est_bom += qty * 0.08
            else:
                est_bom += qty * 0.015

        if extended_types == 0:
            extended_types = est_ext
        if bom_unit_usd <= 0.0:
            bom_unit_usd = min(target_bom_usd * 0.85, est_bom) if (target_bom_usd > 0 and est_bom <= 0) else est_bom

    if bom_unit_usd <= 0.0:
        bom_unit_usd = max(2.5, target_bom_usd * 0.65)
    if total_qty == 0:
        total_qty = 25
        unique_skus = 12
        extended_types = 4
        total_pins_est = 90

    return {
        "totalPartsPerBoard": total_qty,
        "uniqueSkus": unique_skus,
        "extendedPartTypes": extended_types,
        "thtPartsPerBoard": tht_parts,
        "estimatedJointsPerBoard": total_pins_est,
        "baseBomUnitUsd": round(bom_unit_usd, 2),
    }


def estimate_pcba_quote(
    spec: dict,
    bom_path: Path | None = None,
    stock_json_path: Path | None = None,
    dual_side: bool = False,
) -> dict:
    proj = spec.get("project") or {}
    proj_name = proj.get("friendly_name") or proj.get("project_name") or "Hardware Board"
    mech = spec.get("mechanical_and_stackup") or {}
    bw = float(mech.get("width_mm", 70.0))
    bh = float(mech.get("height_mm", 50.0))
    layers = int(mech.get("copper_layers", 4))
    finish = str(mech.get("surface_finish", "HASL")).upper()
    target_bom = float((spec.get("cost_and_sourcing") or {}).get("target_bom_usd", 15.0))

    pstats = _estimate_part_stats(bom_path, stock_json_path, target_bom)
    area_m2 = (bw * bh) / 1_000_000.0
    small_board = (bw <= 100.0 and bh <= 100.0)
    is_enig = "ENIG" in finish

    tiers = []
    for qty, bom_mult, ship_usd in BATCH_TIERS:
        # 1. Bare PCB fab estimate (JLCPCB-aligned pricing model)
        if layers <= 2:
            pcb_lot = 2.0 if (qty == 5 and small_board) else max(4.0, area_m2 * qty * 52.0 + 3.5)
        elif layers == 4:
            pcb_lot = 7.0 if (qty == 5 and small_board) else max(12.0, area_m2 * qty * 118.0 + 9.0)
        else:
            pcb_lot = max(45.0, area_m2 * qty * 220.0 + 30.0)
        if is_enig:
            pcb_lot += 18.0 + area_m2 * qty * 28.0

        # 2. PCBA Assembly (setup + stencil + solder joints + extended feeder fees + THT)
        setup_fee = 25.0 if (dual_side or layers >= 6) else 8.0
        stencil_fee = 7.0 if (dual_side or qty >= 50) else 1.5
        if dual_side:
            stencil_fee *= 2.0
        feeder_fee = pstats["extendedPartTypes"] * 3.0
        joint_fee = pstats["estimatedJointsPerBoard"] * qty * 0.0017
        tht_fee = (3.5 + pstats["thtPartsPerBoard"] * 4 * qty * 0.017) if pstats["thtPartsPerBoard"] > 0 else 0.0
        pcba_lot = setup_fee + stencil_fee + feeder_fee + joint_fee + tht_fee

        # 3. Component BOM
        bom_unit = pstats["baseBomUnitUsd"] * bom_mult
        bom_lot = bom_unit * qty

        total_lot = pcb_lot + pcba_lot + bom_lot + ship_usd
        unit_cogs = total_lot / qty

        tiers.append({
            "qty": qty,
            "pcbUsd": round(pcb_lot, 2),
            "pcbaAssemblyUsd": round(pcba_lot, 2),
            "feederFeeUsd": round(feeder_fee, 2),
            "bomUsd": round(bom_lot, 2),
            "shippingUsd": round(ship_usd, 2),
            "totalOrderUsd": round(total_lot, 2),
            "unitLandedCogsUsd": round(unit_cogs, 2),
            "unitBomUsd": round(bom_unit, 2),
        })

    tips: list[str] = []
    if pstats["extendedPartTypes"] >= 3:
        tips.append(
            f"Converting {pstats['extendedPartTypes']} Extended parts to JLC Basic saves up to "
            f"${pstats['extendedPartTypes'] * 3.0:.2f} per order in feeder-loading fees."
        )
    if dual_side:
        tips.append("Keeping all SMT components single-sided saves ~$24 in dual-side Standard PCBA setup & second stencil fees.")
    if is_enig:
        tips.append("Switching from ENIG to Lead-Free HASL (if no fine-pitch BGA) saves ~$18+ on prototype lots.")
    if pstats["thtPartsPerBoard"] > 0:
        tips.append("Replacing THT headers with SMD equivalents or leaving unpopulated for hand-solder eliminates wave/hand-solder surcharges.")

    return {
        "ok": True,
        "project": proj_name,
        "board": {"widthMm": bw, "heightMm": bh, "layers": layers, "finish": finish, "dualSideSmt": dual_side},
        "targetBomUsd": target_bom,
        "partStats": pstats,
        "tiers": tiers,
        "costDownTips": tips,
    }


def render_svg(quote: dict) -> str:
    tiers = quote["tiers"]
    max_unit = max(t["unitLandedCogsUsd"] for t in tiers) or 1.0
    w, h = 680, 310
    pad_l, pad_r, pad_t, pad_b = 64, 30, 58, 52
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    bar_w = 68
    step = plot_w / len(tiers)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="background:#0f172a;font-family:Segoe UI,Arial,sans-serif;border-radius:10px">',
        f'<text x="24" y="28" fill="#f8fafc" font-size="15" font-weight="700">Turnkey PCBA Unit Landed COGS Curve — {html.escape(quote["project"])}</text>',
        f'<text x="24" y="46" fill="#94a3b8" font-size="11">Board: {quote["board"]["widthMm"]}x{quote["board"]["heightMm"]}mm {quote["board"]["layers"]}L | Extended Feeder Fees: ${quote["partStats"]["extendedPartTypes"]*3:.0f}/order</text>',
    ]

    # Grid lines
    for i in range(5):
        gy = pad_t + plot_h * (1.0 - i / 4.0)
        gv = max_unit * (i / 4.0)
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="#1e293b" stroke-width="1" />')
        parts.append(f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" text-anchor="end" fill="#64748b" font-size="10">${gv:.1f}</text>')

    colors = [("#38bdf8", "BOM"), ("#f59e0b", "Assembly"), ("#10b981", "PCB"), ("#a855f7", "Ship")]
    for idx, t in enumerate(tiers):
        cx = pad_l + step * idx + (step - bar_w) / 2.0
        segs = [
            (t["bomUsd"] / t["qty"], "#38bdf8"),
            (t["pcbaAssemblyUsd"] / t["qty"], "#f59e0b"),
            (t["pcbUsd"] / t["qty"], "#10b981"),
            (t["shippingUsd"] / t["qty"], "#a855f7"),
        ]
        y_top = pad_t + plot_h
        for val, col in segs:
            bh_px = (val / max_unit) * plot_h
            y_top -= bh_px
            parts.append(f'<rect x="{cx:.1f}" y="{y_top:.1f}" width="{bar_w}" height="{max(0.5, bh_px):.1f}" fill="{col}" />')
        parts.append(f'<text x="{cx + bar_w/2:.1f}" y="{y_top - 6:.1f}" text-anchor="middle" fill="#f8fafc" font-size="11" font-weight="700">${t["unitLandedCogsUsd"]:.2f}</text>')
        parts.append(f'<text x="{cx + bar_w/2:.1f}" y="{pad_t + plot_h + 18:.1f}" text-anchor="middle" fill="#cbd5e1" font-size="11">{t["qty"]} pcs</text>')

    # Legend
    lx = pad_l
    for col, lbl in colors:
        parts.append(f'<rect x="{lx}" y="{h - 22}" width="11" height="11" rx="2" fill="{col}" />')
        parts.append(f'<text x="{lx + 16}" y="{h - 12}" fill="#94a3b8" font-size="11">{lbl}</text>')
        lx += 95

    parts.append("</svg>")
    return "\n".join(parts)


def render_markdown(quote: dict) -> str:
    b = quote["board"]
    ps = quote["partStats"]
    lines = [
        f"# Turnkey PCBA Batch Quote & Unit COGS Estimate — {quote['project']}",
        "",
        f"- **PCB Spec**: `{b['widthMm']} × {b['heightMm']} mm`, `{b['layers']}`-layer, `{b['finish']}`, `{'Dual-Side' if b['dualSideSmt'] else 'Single-Side'} SMT`",
        f"- **BOM Profile**: `{ps['totalPartsPerBoard']}` placements (`{ps['uniqueSkus']}` SKUs, `{ps['extendedPartTypes']}` Extended feeder types, ~`{ps['estimatedJointsPerBoard']}` solder joints/board)",
        f"- **Target Unit BOM Budget**: `\\${quote['targetBomUsd']:.2f}` | Estimated Base Unit BOM (5 pcs): `\\${ps['baseBomUnitUsd']:.2f}`",
        "",
        "## Volume Pricing Breakdown (USD)",
        "",
        "| Batch Qty | Bare PCB | PCBA Assembly (incl. Feeders) | Component BOM | Est. Courier | Total Order | **Unit Landed COGS** |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for t in quote["tiers"]:
        lines.append(
            f"| {t['qty']} pcs | ${t['pcbUsd']:.2f} | ${t['pcbaAssemblyUsd']:.2f} (feeders ${t['feederFeeUsd']:.0f}) "
            f"| ${t['bomUsd']:.2f} | ${t['shippingUsd']:.2f} | ${t['totalOrderUsd']:.2f} | **${t['unitLandedCogsUsd']:.2f}** |"
        )
    if quote["costDownTips"]:
        lines.extend(["", "## Actionable Cost-Down Recommendations", ""])
        lines.extend(f"- {tip}" for tip in quote["costDownTips"])
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Turnkey PCBA multi-tier batch cost & unit landed COGS estimator.")
    ap.add_argument("--spec", required=True, help="Path to design_spec.json")
    ap.add_argument("--bom", help="Optional BOM CSV path")
    ap.add_argument("--stock-json", help="Optional live jlc_stock_report.json path")
    ap.add_argument("--dual-side", action="store_true", help="Include dual-side SMT setup & second stencil cost")
    ap.add_argument("--out-md", help="Write Markdown quote report to this path")
    ap.add_argument("--out-svg", help="Write SVG unit-COGS stacked bar chart to this path")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    quote = estimate_pcba_quote(
        spec,
        Path(args.bom) if args.bom else None,
        Path(args.stock_json) if args.stock_json else None,
        dual_side=args.dual_side,
    )

    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_markdown(quote), encoding="utf-8")
    if args.out_svg:
        p = Path(args.out_svg)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_svg(quote), encoding="utf-8")

    if args.json:
        print(json.dumps(quote, indent=2, ensure_ascii=False))
    else:
        t5, t50, t500 = quote["tiers"][0], quote["tiers"][2], quote["tiers"][-1]
        print(
            f"[QUOTE] {quote['project']} | 5pcs=${t5['unitLandedCogsUsd']:.2f}/ea (${t5['totalOrderUsd']:.2f}) "
            f"| 50pcs=${t50['unitLandedCogsUsd']:.2f}/ea | 500pcs=${t500['unitLandedCogsUsd']:.2f}/ea"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
