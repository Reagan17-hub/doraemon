# Hardware Reliability, Derating & MTBF Report — STM32F103 Hardware Board

- **Audit Status**: **PASS** (Errors: 0, Warnings: 0)
- **Analyzed Parts**: `46` | **Max Rail Voltage**: `5.0 V` | **Worst Peak `T_j`**: `55.6 °C`
- **Estimated Failure Rate (Telcordia SR-332 Baseline)**: `135.9 FIT` @ 25 °C -> **MTBF ≈ 7,358,352 hrs (840.0 yrs)**
- **Elevated Ambient (50 °C)**: `711.97 FIT` -> **MTBF ≈ 1,404,554 hrs (160.3 yrs)**
- **Predicted Field Survival**: `1-Year (25 °C) = 99.881%` | `3-Year (25 °C) = 99.643%` | `1-Year (50 °C) = 99.378%`

## Failure-Rate Contributors by Component Class (25 °C)

| Component Class | Qty | Base FIT Contribution | Share (%) |
| --- | ---: | ---: | ---: |
| `IC_OTHER` | 6 | 48.00 | 35.3% |
| `CONNECTOR` | 4 | 32.00 | 23.5% |
| `MECH_SW_BZ` | 3 | 30.00 | 22.1% |
| `DIODE_FET` | 3 | 9.00 | 6.6% |
| `MLCC` | 16 | 8.00 | 5.9% |
| `CRYSTAL` | 1 | 5.00 | 3.7% |
| `RESISTOR` | 13 | 3.90 | 2.9% |

## Derating & Thermal Stress Findings

- All checked component voltage and thermal stress margins are within acceptable limits.
