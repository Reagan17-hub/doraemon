# Power Distribution Tree & Thermal Cascade Report

- **Input Source**: `USB-C 5V (TYPE-C-31-M-12 C165948 + dual 5.1k CC C25905 + USBLC6 ESD C2827654)`
- **Cascaded Input Current**: `80.0 mA` typ / `170.1 mA` peak (`0.85 W` peak)
- **System Conversion Efficiency**: `80.8%` typ / `82.0%` peak
- **Total Regulator Heat (Peak)**: `0.153 W`
- **Overall Audit Status**: **PASS** (Errors: 0, Warnings: 0)

## Rail-by-Rail Cascaded Budget & Thermal Margin

| Rail | Parent | V_out | Type | Direct (Typ/Pk) | Cascaded Total (Typ/Pk) | Rated / Util% | Peak Heat | Peak T_j | Status |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |
| `5V` | `INPUT` | 5.00 V | DIRECT | 35/80 mA | 80/170 mA | 500mA (34%) | 0.00 W | 25.0 C | **PASS** |
| `3V3` | `5V` | 3.30 V | LDO | 45/90 mA | 45/90 mA | 500mA (18%) | 0.15 W | 55.6 C | **PASS** |

## Power Tree Topology (Mermaid)

```mermaid
flowchart LR
  INPUT["INPUT (170 mA pk)"]
  INPUT -->|"170 mA"| 5V["5V 5V (DIRECT)<br/>170 mA pk | Tj 25C"]
  5V -->|"90 mA"| 3V3["3V3 3.3V (LDO)<br/>90 mA pk | Tj 56C"]
```
