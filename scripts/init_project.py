#!/usr/bin/env python3
"""
init_project.py - Scaffolds a standardized hardware engineering workspace for Mode A
(Concept-to-Fab) or Mode B (Incremental ECO) with pre-populated `design_spec.json`,
`design_lock.json`, evidence/output directories, and a handover `README.md`.

Usage:
  python scripts/init_project.py --out-dir ./smart-sensor --name "Smart Sensor" --slug smart-sensor --concept "USB-C ESP32-S3 e-paper sensor" --width-mm 70 --height-mm 50 --layers 4 --max-bom-usd 15
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
RES_DIR = SKILL_DIR / "resources"


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return s or "eda-board"


def main() -> int:
    ap = argparse.ArgumentParser(description="Initialize a standardized eda-concept-to-fab project workspace")
    ap.add_argument("--out-dir", type=Path, required=True, help="Target project workspace directory")
    ap.add_argument("--name", required=True, help="Human-readable project name")
    ap.add_argument("--slug", default=None, help="Machine-safe lowercase slug (auto-generated if omitted)")
    ap.add_argument("--concept", default="", help="Original one-sentence product concept")
    ap.add_argument("--width-mm", type=float, default=60.0)
    ap.add_argument("--height-mm", type=float, default=40.0)
    ap.add_argument("--layers", type=int, default=4, choices=[2, 4, 6])
    ap.add_argument("--in1-net", default="GND")
    ap.add_argument("--in2-net", default="5V")
    ap.add_argument("--max-bom-usd", type=float, default=15.0)
    ap.add_argument("--overwrite", action="store_true", help="Overwrite existing design_spec.json / design_lock.json")
    args = ap.parse_args()

    slug = args.slug or slugify(args.name)
    root = args.out_dir
    for sub in ("evidence", "outputs", "jlc_smt", "eco"):
        (root / sub).mkdir(parents=True, exist_ok=True)

    spec_path = root / "design_spec.json"
    lock_path = root / "design_lock.json"
    readme_path = root / "README.md"

    if not args.overwrite and (spec_path.exists() or lock_path.exists()):
        print(f"[FAIL] Refusing to overwrite existing design_spec.json / design_lock.json in {root} (pass --overwrite)")
        return 1

    spec = json.loads((RES_DIR / "design_spec.template.json").read_text(encoding="utf-8"))
    spec["project"]["friendly_name"] = args.name
    spec["project"]["project_name"] = slug
    spec["project"]["concept_summary"] = args.concept or args.name
    spec["cost_and_sourcing"]["target_single_board_bom_usd"] = args.max_bom_usd
    spec["mechanical_and_stackup"]["width_mm"] = args.width_mm
    spec["mechanical_and_stackup"]["height_mm"] = args.height_mm
    spec["mechanical_and_stackup"]["copper_layers"] = args.layers
    spec["mechanical_and_stackup"]["stackup_description"] = (
        f"L1 Signal / In1 {args.in1_net} / In2 {args.in2_net} / L4 Signal"
        if args.layers == 4
        else f"{args.layers}-Layer Standard Stackup"
    )
    spec["pin_allocation"]["pins"] = []
    spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lock = json.loads((RES_DIR / "design_lock.template.json").read_text(encoding="utf-8"))
    lock["project_name"] = slug
    lock["board_outline"]["width_mm"] = args.width_mm
    lock["board_outline"]["height_mm"] = args.height_mm
    lock["stackup"]["copper_layers"] = args.layers
    lock["stackup"]["inner_planes"] = {"In1": args.in1_net, "In2": args.in2_net} if args.layers >= 4 else {}
    lock["locked_components"] = []
    lock["budgets"]["max_bom_cost_usd"] = args.max_bom_usd
    lock["eco_history"] = [
        {
            "rev": "0.1.0",
            "date": datetime.date.today().isoformat(),
            "summary": "Workspace scaffolded; update locked_components from pcb_snapshot.json after Phase 4 placement",
            "unlocked_overrides": [],
        }
    ]
    lock_path.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    readme = (
        f"# {args.name} (`{slug}`)\n\n"
        f"- **Concept**: {args.concept or args.name}\n"
        f"- **Board**: `{args.width_mm} × {args.height_mm} mm`, `{args.layers}L`\n"
        f"- **Target BOM**: `<= ${args.max_bom_usd:.2f}` / board\n\n"
        "## Directory Layout\n"
        "- `design_spec.json` — Functional blocks, power/thermal budget, crystal, pin-mux & mechanical spec\n"
        "- `design_lock.json` — Locked baseline constraints enforced across ECO revisions\n"
        "- `evidence/` — Raw JSON logs from `eda_invoke.py` & DRC runs\n"
        "- `outputs/` — Gerber ZIP, BOM, Pick-and-Place, Protel 2.0 `.net`, SCH/PCB PNGs, `fab_report.md`\n"
        "- `jlc_smt/` — JLCPCB-ready `JLC_BOM.csv`, `JLC_CPL.csv`, and `SMT_POLARITY_CHECKLIST.md`\n"
        "- `eco/` — Pre/post ECO snapshots and `eco_report.md` history\n"
    )
    readme_path.write_text(readme, encoding="utf-8")

    print(f"Scaffolded workspace: {root} ({args.width_mm}x{args.height_mm}mm, {args.layers}L, target BOM <= ${args.max_bom_usd:.2f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
