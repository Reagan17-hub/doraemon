# Power Sequencing & Reset Timing Audit — STM32F103 Hardware Board

- **Status**: **PASS**
- **Rails Audited**: `2`
- **NRST Hold Time**: `15.0 ms` (Required `>= 8.0 ms`)

## Startup Sequence Table

| Order | Rail | Voltage | Source | Regulator | Start (ms) | Ready (ms) |
| ---: | :--- | ---: | :--- | :--- | ---: | ---: |
| 1 | `5V` | 5.00 V | `INPUT` | Direct via 500mA PPTC | 0.0 | 1.5 |
| 2 | `3V3` | 3.30 V | `5V` | ME6211C33M5G-N (C82942, SOT-23-5, 500mA) | 2.5 | 4.0 |

## Verdict

- All power rails sequence monotonically with safe IO back-power and NRST reset hold margins.
