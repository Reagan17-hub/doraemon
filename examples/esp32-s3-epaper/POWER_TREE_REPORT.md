# Power Distribution Tree & Thermal Cascade Report

- **Input Source**: `USB-C 5V (TYPE-C-31-M-12 C165948 + dual 5.1k CC C25905 + USBLC6 ESD C2827654)`
- **Cascaded Input Current**: `147.1 mA` typ / `415.1 mA` peak (`2.075 W` peak)
- **System Conversion Efficiency**: `74.1%` typ / `72.5%` peak
- **Total Regulator Heat (Peak)**: `0.57 W`
- **Overall Audit Status**: **PASS** (Errors: 0, Warnings: 0)

## Rail-by-Rail Cascaded Budget & Thermal Margin

| Rail | Parent | V_out | Type | Direct (Typ/Pk) | Cascaded Total (Typ/Pk) | Rated / Util% | Peak Heat | Peak T_j | Status |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |
| `5V` | `INPUT` | 5.00 V | DIRECT | 35/80 mA | 147/415 mA | 750mA (55%) | 0.00 W | 25.0 C | **PASS** |
| `3V3` | `5V` | 3.30 V | LDO | 112/335 mA | 112/335 mA | 1000mA (34%) | 0.57 W | 76.3 C | **PASS** |

## Power Tree Topology (Mermaid)

```mermaid
flowchart LR
  INPUT["INPUT (415 mA pk)"]
  INPUT -->|"415 mA"| 5V["5V 5V (DIRECT)<br/>415 mA pk | Tj 25C"]
  5V -->|"335 mA"| 3V3["3V3 3.3V (LDO)<br/>335 mA pk | Tj 76C"]
```
