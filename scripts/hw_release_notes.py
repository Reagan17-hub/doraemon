#!/usr/bin/env python3
"""
hw_release_notes.py - Hardware Revision Release Notes & Factory PCBA Cover Letter Generator (`eda_skill.py release-notes`).

Compiles a single executive `HW_RELEASE_NOTES.md` handover document for factory fab/SMT engineers,
firmware teammates, and hardware review boards from a project directory:
  - Board mechanical & stackup specification (dimensions, copper layers, finish, thickness)
  - Power rails & MCU interface summary
  - Sign-off & audit summary extracted from sibling reports (`PROJECT_AUDIT_CERTIFICATE.md`,
    `PCBA_QUOTE_ESTIMATE.md`, `RELIABILITY_REPORT.md`, `EMC_ESD_AUDIT.md`)
  - Optional ECO BOM revision diff (when `--before-bom` is supplied)
  - JLCPCB Fab & SMT upload checklist & polarity verification reminder

Usage:
  python scripts/hw_release_notes.py --project-dir examples/esp32-s3-epaper --rev V1.0 --out examples/esp32-s3-epaper/HW_RELEASE_NOTES.md
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from draft_inventory import manual_notice, pending_manual, revision
from draft_support.mechanics import current_brief

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bom_diff import diff_boms  # noqa: E402
from project_audit import draft_status


def _extract_line(path: Path, pattern: str) -> str:
    if not path.exists():
        return ""
    txt = path.read_text(encoding="utf-8", errors="replace")
    for ln in txt.splitlines():
        if re.search(pattern, ln, re.I):
            return ln.strip().lstrip("- ")
    return ""


def build_release_notes(
    project_dir: Path,
    rev: str | None = None,
    summary_note: str = "",
    before_bom: Path | None = None,
    *,
    manual_count: int | None = None,
) -> tuple[str, dict]:
    root = project_dir.resolve()
    spec_p = root / "design_spec.json"
    spec = json.loads(spec_p.read_text(encoding="utf-8-sig")) if spec_p.exists() else {}
    proj = spec.get("project") or {}
    rev = revision(spec, rev) or "Unspecified"
    name = proj.get("friendly_name") or proj.get("project_name") or root.name
    concept = proj.get("concept_summary") or ""
    mech = spec.get("mechanical_and_stackup") or {}
    bw = mech.get("width_mm", "?")
    bh = mech.get("height_mm", "?")
    layers = mech.get("copper_layers", "TBD")
    finish = mech.get("surface_finish", "TBD")
    thick = mech.get("thickness_mm", "TBD")
    review = draft_status(root)
    if manual_count is None:
        manual_count = pending_manual(root)
    mcu = (spec.get("pin_allocation") or {}).get("mcu") or "MCU"
    rails = (spec.get("power_budget") or {}).get("rails") or []

    # Collect highlights from existing engineering reports
    cert_line = _extract_line(root / "PROJECT_AUDIT_CERTIFICATE.md", r"Draft completeness")
    rel_line = _extract_line(root / "RELIABILITY_REPORT.md", r"Estimated Failure Rate")
    emc_line = _extract_line(root / "EMC_ESD_AUDIT.md", r"Overall Status")
    quote_line = _extract_line(root / "PCBA_QUOTE_ESTIMATE.md", r"\|\s*5 pcs\s*\|")

    # Optional ECO BOM diff
    bom_cur = next((p for p in [root / "pre_eda_bom.csv", root / "jlc_smt" / "JLC_BOM.csv"] if p.exists()), None)
    bom_delta = None
    if before_bom and before_bom.exists() and bom_cur:
        bom_delta = diff_boms(before_bom, bom_cur)

    # Inventory of present handover files
    deliverables = [
        p.relative_to(root).as_posix()
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.suffix.lower() in (".json", ".csv", ".md", ".html", ".svg", ".dxf", ".scad", ".net", ".h", ".py", ".ino")
        and p.name != "HW_RELEASE_NOTES.md"
    ]

    date_str = dt.date.today().isoformat()
    lines = [
        f"# Hardware Review Notes — {name} ({rev})",
        "",
        f"**Draft connectivity — {review['state'].upper()}** · {len(review['warnings'])} warning(s). "
        "Verify the editable project, DRC, ratlines and manufacturing exports before ordering.",
        *[f"- {message}" for message in review["issues"] + review["warnings"]],
        *([f"- **交接待确认** · {manual_notice(manual_count)}"] if manual_count else []),
        "",
        f"- **Release Revision**: `{rev}` | **Date**: `{date_str}`",
        f"- **Target MCU**: `{mcu}`",
        f"- **PCB** — `{bw} × {bh} mm`, `{layers}` copper layers, thickness (mm) `{thick}`, finish `{finish}`",
    ]
    brief = current_brief(spec)
    if brief:
        lines.append(f"- **机械改版** · {brief}")
    if concept:
        label = "最初需求，机械尺寸以本版为准" if brief else "Product Summary"
        lines.append(f"- **{label}** · {concept}")
    if summary_note:
        lines.append(f"- **Revision Notes**: {summary_note}")
    coverage = review.get("coverage")
    if coverage:
        lines.extend(["", "## Requirements review", "",
                      "See [requirements and assumptions](REQUIREMENTS_REVIEW.md)."])
        for key in ("missingFunctions", "unverifiedFunctions", "artifactIssues"):
            lines.extend(f"- {key} · {item}" for item in coverage[key])
        if coverage["ok"]:
            lines.append("- Listed circuit requirements matched the editable draft.")
        if coverage.get("matchedDeliverables"):
            lines.append(f"- {len(coverage['matchedDeliverables'])} generated files matched. Verify the target hardware separately.")
        lines.extend(f"- Review before handoff · {item}" for item in coverage.get("reviewItems", []))

    lines.extend(["", "## Power Architecture Summary", "", "| Rail | Nominal V | Peak Current | Regulator |", "| --- | ---: | ---: | --- |"])
    for r in rails:
        lines.append(f"| `{r.get('net','')}` | {r.get('voltage_v','-')} V | {r.get('peak_ma','-')} mA | {r.get('regulator', r.get('regulator_type','-'))} |")

    lines.extend(["", "## Engineering Verification Highlights", ""])
    if cert_line:
        lines.append(f"- {cert_line}")
    if emc_line:
        lines.append(f"- **EMC / ESD / Safety Audit**: {emc_line}")
    if rel_line:
        lines.append(f"- **Reliability & MTBF**: {rel_line}")
    if quote_line:
        lines.append(f"- **Prototype Batch Estimate (5 pcs)**: `{quote_line}`")
    if not any([cert_line, emc_line, rel_line, quote_line]):
        lines.append("- Run `eda_skill.py audit-project` or `eda_skill.py sch-signoff` to populate sign-off metrics.")

    if bom_delta:
        s = bom_delta["summary"]
        lines.extend([
            "",
            "## ECO BOM Revision Delta",
            "",
            f"- **Comparison**: `{bom_delta['beforeFile']}` → `{bom_delta['afterFile']}`",
            f"- **SKUs**: `{s['beforeSkus']}` → `{s['afterSkus']}` (`+{s['addedSkuCount']}` added, `-{s['removedSkuCount']}` removed, `{s['qtyChangedCount']}` qty changed, `{s['designatorSubstitutions']}` part substitutions)",
        ])

    lines.extend([
        "",
        "## Factory Fab & SMT Assembly Order Checklist",
        "",
        "- [ ] Verify copper layers, solder mask, silk, paste, outline and drills in the Gerber package.",
        f"- [ ] Confirm the stackup ({layers} copper layers), material, finish, copper weight and required impedances with the fabricator.",
        "- [ ] Upload `JLC_BOM.csv` & `JLC_CPL.csv`; inspect component rotations on JLCPCB 3D/2D SMT viewer against `ibom.html` & `SMT_POLARITY_CHECKLIST.md`.",
        "- [ ] On arrival, execute Phase 1 Cold-Board Short-Circuit Check in `BRINGUP_TEST_PLAN.md` BEFORE applying power.",
        "",
        f"## Release Package Inventory ({len(deliverables)} Artifacts)",
        "",
        *[f"- `{d}`" for d in deliverables],
        "",
    ])

    meta = {
        "ok": True,
        "project": name,
        "revision": rev,
        "date": date_str,
        "deliverableCount": len(deliverables),
        "hasBomDiff": bom_delta is not None,
    }
    return "\n".join(lines), meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate executive Hardware Release Notes & Factory Cover Letter.")
    ap.add_argument("--project-dir", type=Path, required=True, help="Hardware project directory")
    ap.add_argument("--rev", help="Hardware revision (defaults to project.revision, otherwise Unspecified)")
    ap.add_argument("--notes", default="", help="Optional release/ECO summary note")
    ap.add_argument("--before-bom", type=Path, help="Optional previous-revision BOM CSV for automatic ECO diff")
    ap.add_argument("--out", type=Path, required=True, help="Output Markdown path (e.g. HW_RELEASE_NOTES.md)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    md_text, meta = build_release_notes(args.project_dir, rev=args.rev, summary_note=args.notes, before_bom=args.before_bom)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(md_text, encoding="utf-8")
    meta["outMd"] = str(args.out)

    if args.json:
        print(json.dumps(meta, indent=2, ensure_ascii=False))
    else:
        print(f"[RELEASE-NOTES] Generated {args.out} ({meta['project']} {meta['revision']}, {meta['deliverableCount']} deliverables indexed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
