# Power Distribution Tree & Thermal Cascade Report

- **Input Source**: `USB-C 5V (TYPE-C-31-M-12 C165948 + dual 5.1k CC C25905 + USBLC6 ESD C2827654)`
- **Cascaded Input Current**: `65.0 mA` typ / `130.1 mA` peak (`0.65 W` peak)
- **System Conversion Efficiency**: `76.4%` typ / `76.4%` peak
- **Total Regulator Heat (Peak)**: `0.153 W`
- **Overall Audit Status**: **PASS** (Errors: 0, Warnings: 0)

## Rail-by-Rail Cascaded Budget & Thermal Margin

| Rail | Parent | V_out | Type | Direct (Typ/Pk) | Cascaded Total (Typ/Pk) | Rated / Util% | Peak Heat | Peak T_j | Status |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |
| `5V` | `INPUT` | 5.00 V | DIRECT | 20/40 mA | 65/130 mA | 500mA (26%) | 0.00 W | 25.0 C | **PASS** |
| `3V3` | `5V` | 3.30 V | LDO | 45/90 mA | 45/90 mA | 500mA (18%) | 0.15 W | 55.6 C | **PASS** |

## Power Tree Topology (Mermaid)

```mermaid
flowchart LR
  INPUT["INPUT (130 mA pk)"]
  INPUT -->|"130 mA"| 5V["5V 5V (DIRECT)<br/>130 mA pk | Tj 25C"]
  5V -->|"90 mA"| 3V3["3V3 3.3V (LDO)<br/>90 mA pk | Tj 56C"]
```
