# Changelog

All notable changes to **`eda-concept-to-fab`** (`Reagan17-hub/doraemon`) are documented here.

## [v1.6.0] - 2026-12-05
### Added
- `scripts/impedance_calc.py` (`eda_skill.py imp`): Hammerstad-Jensen / edge-coupled microstrip controlled-impedance calculator preloaded with official JLCPCB 2L/4L stackups (`JLC3313`, `JLC2116`, `JLC7628`, `JLC2L`) for 50 Ω RF, 90 Ω USB 2.0, and 100 Ω differential pairs.
- `scripts/eda/audit_pcb_rules.js`: Read-only pre-export live PCB auditor checking copper layer track distribution, inner-plane track hygiene, min via/trace rules, remaining ratlines, and categorized DRC violations.

## [v1.5.0] - 2026-12-05
### Added
- `scripts/eco_visual_diff.py` (`eda_skill.py eco-diff`): Before-vs-After PCB ECO placement displacement comparator generating an interactive HTML5 SVG overlay map with amber displacement vector arrows, green added markers, red removed markers, and gold locked-part verification rings.

## [v1.4.0] - 2026-12-05
### Added
- `scripts/design_review_score.py`: Transparent 0–100 5-pillar Hardware Readiness & Design-Margin Scorecard (`A+`..`F`), integrated into `run_gate.py`, Markdown reports, HTML5 review dashboard, and `eda_skill.py score`.
- `.github/workflows/release.yml`: Automatic GitHub Release creation with downloadable skill ZIP + `.sha256` checksum on every `v*.*.*` tag push.
- `examples/esp32-s3-epaper/`: Browsable end-to-end generated reference outputs (`design_spec.json`, `sch_floorplan.json`, `board_pins.h`, `board_pins.py`).

## [v1.3.0] - 2026-12-05
### Added
- `scripts/gen_board_header.py`: Hardware-to-Firmware pinout generator (`board_pins.h` C/C++ header + `board_pins.py` MicroPython module) with `--verify-net` cross-checking against real exported Protel 2.0 `.net` netlists to eliminate hardware/firmware pin drift across ECO revisions.
- `scripts/eda_skill.py`: Unified single-entrypoint CLI dispatcher (`list` + 26 short subcommands forwarding to every underlying script).

## [v1.2.0] - 2026-12-05
### Added
- `scripts/concept_to_spec.py`: One-sentence Chinese/English hardware concept compiler generating `spec_budget_audit`-, `pinmux_audit`-, and `sch_layout_planner`-ready `design_spec.json` files + Markdown decomposition summaries.
- `.gitattributes`: Enforces consistent LF line endings across Windows, macOS, and Linux checkouts.
- `CHANGELOG.md`: Structured semantic version history.

## [v1.1.0] - 2026-12-05
### Added
- `scripts/pcb_freezone_finder.py`: 2D occupancy-grid collision-free placement slot finder for Mode B ECO additions (supports `--near <anchor>` proximity sorting).
- `scripts/eda/pcb_stitch_islands.js`: Clearance-verified (`>= 23 mil` L1+L4) inner-plane stitching via helper for disconnected power/GND islands.

## [v1.0.0] - 2026-12-05
### Added
- Complete Mode A (Concept-to-Fab) & Mode B (Surgical Incremental ECO) Agent Skill orchestrator (`SKILL.md`), 7 reference guides, 1 worked walkthrough, and 3 JSON/Markdown contract templates.
- 13-dimensional closed-loop self-check & self-healing engine (`run_gate.py`, `remediation_advisor.py`, `erc_topology_audit.py`, `pcb_layout_audit.py`, `gerber_dfm_audit.py`, `gerber_layer_audit.py`, `dft_bringup_audit.py`, `visual_png_audit.py`, `netlist_audit.py`, `lock_diff_guard.py`, `spec_budget_audit.py`, `pinmux_audit.py`, `eco_planner.py`).
- Construction-time schematic helpers (`inspect_parts_geometry.js`, `sch_geometry_lib.js`, `sch_layout_planner.py`), cross-platform `eda_invoke.py`, interactive HTML5 SVG dashboard (`render_dashboard.py`), BOM cost-at-scale optimizer (`bom_optimizer.py`), and SHA-256 factory release packager (`release_pack.py`).
- Cross-platform GitHub Actions CI matrix (`ubuntu-latest` + `windows-latest`, Python `3.10` & `3.12`) with zero external Python dependencies.
