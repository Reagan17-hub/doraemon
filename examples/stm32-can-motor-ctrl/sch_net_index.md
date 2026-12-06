# Multi-Page Schematic Net Index

- **Pages**: 2
- **Total Components**: 46
- **Unique Nets**: 37 (3 cross-sheet)
- **Audit Result**: PASS

## Sheet Summary

| Page | Source | Components | Lint Status |
| --- | --- | ---: | --- |
| `P1` | `P1_plan.json` | 27 | PASS |
| `P2` | `P2_plan.json` | 19 | PASS |

## Cross-Sheet Signals & Power Rails

| Net | Pages (Tap Count) | Kind |
| --- | --- | --- |
| `3V3` | `P1` (15), `P2` (2) | Power/GND |
| `5V` | `P1` (6), `P2` (6) | Power/GND |
| `GND` | `P1` (22), `P2` (12) | Power/GND |

## Sheet Interconnect Graph

```mermaid
flowchart LR
  "P1" <-->|"3 shared nets"| "P2"
```
