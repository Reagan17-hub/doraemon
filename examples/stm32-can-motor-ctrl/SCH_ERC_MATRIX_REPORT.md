# Schematic Pin-Direction ERC & Voltage-Domain Matrix Report

- **Overall Status**: **PASS** (Errors: `0`, Warnings: `1`)
- **Coverage**: `37` nets, `125` pin endpoints, `2` differential pairs

## Audit Summary

| Check | Status | Details |
| --- | --- | --- |
| Pin-Direction ERC Matrix | **PASS** | Audited 37 nets: 0 contention/power-fight error(s), 0 undriven warning(s). |
| Mixed-Voltage Domain Crossing | **PASS** | Verified 7 MCU pins against 3.3V domain: 0 over-voltage crossing error(s). |
| Differential-Pair Symmetry | **PASS** | Checked 2 differential pair(s): 0 missing-leg error(s). |

## ERC Warnings

- **[WARN]** [ERC-DIFFPAIR-ASYM] Diff pair 'CAN_H' (['D3', 'J4', 'R11', 'U6']) vs 'CAN_L' (['D3', 'J4', 'R12', 'U6']) connect to asymmetric component sets.
