# Hardware Release Notes & Factory Cover Letter — STM32F103 Hardware Board (V1.0)

- **Release Revision**: `V1.0` | **Date**: `2026-12-07`
- **Target MCU**: `STM32F103C8T6`
- **PCB Fabrication Spec**: `80.0 × 55.0 mm`, `2`-Layer FR-4 (`1.6 mm`), Surface Finish: `Lead-Free HASL`, Copper: `1 oz`
- **Product Summary**: 做一块24V工业STM32 RS-485通信采集板，带蜂鸣器和继电器控制，尺寸80x55mm，2层板，BOM控制在12美元内

## Power Architecture Summary

| Rail | Nominal V | Peak Current | Regulator |
| --- | ---: | ---: | --- |
| `5V` | 5.0 V | 80.0 mA | Direct via 500mA PPTC |
| `3V3` | 3.3 V | 90.0 mA | ME6211C33M5G-N (C82942, SOT-23-5, 500mA) |

## Engineering Verification Highlights

- **Pre-Fab Maturity Certificate**: **Overall Verdict**: **PASS** | **Maturity Score**: **`100 / 100` (Grade `A+`)**
- **EMC / ESD / Safety Audit**: **Overall Status**: **PASS** (Passed: 6/7, Warnings: 1, Errors: 0)
- **Reliability & MTBF**: **Estimated Failure Rate (Telcordia SR-332 Baseline)**: `105.9 FIT` @ 25 °C -> **MTBF ≈ 9,442,871 hrs (1078.0 yrs)**
- **Prototype Batch Estimate (5 pcs)**: `| 5 pcs | $2.00 | $52.06 (feeders $42) | $2.50 | $18.00 | $74.56 | **$14.91** |`

## Factory Fab & SMT Assembly Order Checklist

- [ ] Upload Gerber ZIP (`.GTL/.GBL/.G1/.G2/.GTO/.GBO/.GTS/.GBS/.GTP/.GBP/.GKO/.DRL`) and confirm exact board outline dimensions.
- [ ] Confirm `4-layer` impedance stackup (`JLC04161H-3313` if USB 90Ω / RF 50Ω controlled impedance requested).
- [ ] Upload `JLC_BOM.csv` & `JLC_CPL.csv`; inspect component rotations on JLCPCB 3D/2D SMT viewer against `ibom.html` & `SMT_POLARITY_CHECKLIST.md`.
- [ ] On arrival, execute Phase 1 Cold-Board Short-Circuit Check in `BRINGUP_TEST_PLAN.md` BEFORE applying power.

## Release Package Inventory (50 Artifacts)

- `bench_test_log.csv`
- `board_mech.dxf`
- `BRINGUP_TEST_PLAN.md`
- `BUS_ADDRESS_MAP.md`
- `COMPLIANCE_PRECHECK.md`
- `design_review_checklist.html`
- `design_spec.json`
- `EMC_ESD_AUDIT.md`
- `enclosure.scad`
- `FAB_SPEC_NOTES.md`
- `firmware/board_pins.h`
- `firmware/board_pins.py`
- `firmware/bringup_smoke.ino`
- `firmware/bringup_smoke.py`
- `firmware/pins_map.json`
- `hardware_portal.html`
- `harness_pinout.svg`
- `HARNESS_SPEC.md`
- `hw_calculators.html`
- `ibom.html`
- `pcb_3d_preview.html`
- `pcb_placement_plan.json`
- `pcb_plan_preview.svg`
- `pcb_stackup.svg`
- `PCB_STACKUP_SPEC.md`
- `pcba_cost_curve.svg`
- `PCBA_QUOTE_ESTIMATE.md`
- `PIPELINE_SUMMARY.md`
- `pogo_jig.scad`
- `POGO_JIG_SPEC.md`
- `POWER_SEQ_AUDIT.md`
- `power_seq_timing.svg`
- `power_tree.svg`
- `POWER_TREE_REPORT.md`
- `pre_eda.net`
- `pre_eda_bom.csv`
- `PROJECT_AUDIT_CERTIFICATE.md`
- `RELIABILITY_REPORT.md`
- `SCH_ERC_MATRIX_REPORT.md`
- `sch_explorer.html`
