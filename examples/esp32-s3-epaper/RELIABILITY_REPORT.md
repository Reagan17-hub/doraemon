# Hardware Reliability, Derating & MTBF Report — ESP32-S3 E-Paper Desk Widget

- **Audit Status**: **PASS** (Errors: 0, Warnings: 0)
- **Analyzed Parts**: `35` | **Max Rail Voltage**: `5.0 V` | **Worst Peak `T_j`**: `76.3 °C`
- **Estimated Failure Rate (Telcordia SR-332 Baseline)**: `104.3 FIT` @ 25 °C -> **MTBF ≈ 9,587,728 hrs (1094.5 yrs)**
- **Elevated Ambient (50 °C)**: `546.42 FIT` -> **MTBF ≈ 1,830,094 hrs (208.9 yrs)**
- **Predicted Field Survival**: `1-Year (25 °C) = 99.909%` | `3-Year (25 °C) = 99.726%` | `1-Year (50 °C) = 99.522%`

## Failure-Rate Contributors by Component Class (25 °C)

| Component Class | Qty | Base FIT Contribution | Share (%) |
| --- | ---: | ---: | ---: |
| `CONNECTOR` | 4 | 32.00 | 30.7% |
| `IC_OTHER` | 4 | 32.00 | 30.7% |
| `MECH_SW_BZ` | 2 | 20.00 | 19.2% |
| `DIODE_FET` | 4 | 12.00 | 11.5% |
| `MLCC` | 10 | 5.00 | 4.8% |
| `RESISTOR` | 11 | 3.30 | 3.2% |

## Derating & Thermal Stress Findings

- All checked component voltage and thermal stress margins are within acceptable limits.
