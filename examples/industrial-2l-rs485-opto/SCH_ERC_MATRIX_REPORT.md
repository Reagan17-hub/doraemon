# Schematic Pin-Direction ERC & Voltage-Domain Matrix Report

- **Overall Status**: **PASS** (Errors: `0`, Warnings: `0`)
- **Coverage**: `20` nets, `82` pin endpoints, `2` differential pairs

## Audit Summary

| Check | Status | Details |
| --- | --- | --- |
| Pin-Direction ERC Matrix | **PASS** | Audited 20 nets: 0 contention/power-fight error(s), 0 undriven warning(s). |
| Mixed-Voltage Domain Crossing | **PASS** | Verified 8 MCU pins against 3.3V domain: 0 over-voltage crossing error(s). |
| Differential-Pair Symmetry | **PASS** | Checked 2 differential pair(s): 0 missing-leg error(s). |
