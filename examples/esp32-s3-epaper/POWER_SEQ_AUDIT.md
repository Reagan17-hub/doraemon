# Power Sequencing & Reset Timing Audit — ESP32-S3 E-Paper Desk Widget

- **Status**: **PASS**
- **Rails Audited**: `2`
- **NRST Hold Time**: `15.0 ms` (Required `>= 8.0 ms`)

## Startup Sequence Table

| Order | Rail | Voltage | Source | Regulator | Start (ms) | Ready (ms) |
| ---: | :--- | ---: | :--- | :--- | ---: | ---: |
| 1 | `5V` | 5.00 V | `INPUT` | Direct via 750mA PPTC | 0.0 | 1.5 |
| 2 | `3V3` | 3.30 V | `5V` | AMS1117-3.3 (C6186, SOT-223, 1A) | 2.5 | 4.0 |

## Verdict

- All power rails sequence monotonically with safe IO back-power and NRST reset hold margins.
