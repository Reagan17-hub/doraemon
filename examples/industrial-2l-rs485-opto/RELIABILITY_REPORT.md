# Hardware Reliability, Derating & MTBF Report — STM32F103 Hardware Board

- **Audit Status**: **PASS** (Errors: 0, Warnings: 0)
- **Analyzed Parts**: `33` | **Max Rail Voltage**: `5.0 V` | **Worst Peak `T_j`**: `55.6 °C`
- **Estimated Failure Rate (Telcordia SR-332 Baseline)**: `105.9 FIT` @ 25 °C -> **MTBF ≈ 9,442,871 hrs (1078.0 yrs)**
- **Elevated Ambient (50 °C)**: `554.8 FIT` -> **MTBF ≈ 1,802,444 hrs (205.8 yrs)**
- **Predicted Field Survival**: `1-Year (25 °C) = 99.907%` | `3-Year (25 °C) = 99.722%` | `1-Year (50 °C) = 99.515%`

## Failure-Rate Contributors by Component Class (25 °C)

| Component Class | Qty | Base FIT Contribution | Share (%) |
| --- | ---: | ---: | ---: |
| `CONNECTOR` | 4 | 32.00 | 30.2% |
| `IC_OTHER` | 4 | 32.00 | 30.2% |
| `MECH_SW_BZ` | 2 | 20.00 | 18.9% |
| `DIODE_FET` | 3 | 9.00 | 8.5% |
| `MLCC` | 11 | 5.50 | 5.2% |
| `CRYSTAL` | 1 | 5.00 | 4.7% |
| `RESISTOR` | 8 | 2.40 | 2.3% |

## Derating & Thermal Stress Findings

- All checked component voltage and thermal stress margins are within acceptable limits.
