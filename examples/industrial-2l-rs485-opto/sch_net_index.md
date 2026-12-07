# Multi-Page Schematic Net Index

- **Pages**: 2
- **Total Components**: 33
- **Unique Nets**: 20 (2 cross-sheet)
- **Audit Result**: PASS

## Sheet Summary

| Page | Source | Components | Lint Status |
| --- | --- | ---: | --- |
| `P1` | `P1_plan.json` | 28 | PASS |
| `P2` | `P2_plan.json` | 5 | PASS |

## Cross-Sheet Signals & Power Rails

| Net | Pages (Tap Count) | Kind |
| --- | --- | --- |
| `3V3` | `P1` (10), `P2` (2) | Power/GND |
| `GND` | `P1` (22), `P2` (4) | Power/GND |

## Sheet Interconnect Graph

```mermaid
flowchart LR
  "P1" <-->|"2 shared nets"| "P2"
```
