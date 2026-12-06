# Schematic Pin-Direction ERC & Voltage-Domain Matrix Report

- **Overall Status**: **PASS** (Errors: `0`, Warnings: `1`)
- **Coverage**: `22` nets, `74` pin endpoints, `1` differential pairs

## Audit Summary

| Check | Status | Details |
| --- | --- | --- |
| Pin-Direction ERC Matrix | **WARN** | Audited 22 nets: 0 contention/power-fight error(s), 1 undriven warning(s). |
| Mixed-Voltage Domain Crossing | **PASS** | Verified 12 MCU pins against 3.3V domain: 0 over-voltage crossing error(s). |
| Differential-Pair Symmetry | **PASS** | Checked 1 differential pair(s): 0 missing-leg error(s). |

## ERC Warnings

- **[WARN]** [ERC-UNDRIVEN] Net 'UART_RX' has INPUT pin(s) (U1.RXD0) with no driver or pull resistor.
