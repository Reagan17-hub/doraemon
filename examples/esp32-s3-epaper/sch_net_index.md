# Multi-Page Schematic Net Index

- **Pages**: 2
- **Total Components**: 35
- **Unique Nets**: 25 (5 cross-sheet)
- **Audit Result**: PASS

## Sheet Summary

| Page | Source | Components | Lint Status |
| --- | --- | ---: | --- |
| `P1` | `P1_plan.json` | 28 | PASS |
| `P2` | `P2_plan.json` | 7 | PASS |

## Cross-Sheet Signals & Power Rails

| Net | Pages (Tap Count) | Kind |
| --- | --- | --- |
| `3V3` | `P1` (10), `P2` (2) | Power/GND |
| `5V` | `P1` (6), `P2` (2) | Power/GND |
| `GND` | `P1` (23), `P2` (2) | Power/GND |
| `I2C1_SCL` | `P1` (1), `P2` (1) | Signal/Bus |
| `I2C1_SDA` | `P1` (1), `P2` (1) | Signal/Bus |

## Sheet Interconnect Graph

```mermaid
flowchart LR
  "P1" <-->|"5 shared nets"| "P2"
```
