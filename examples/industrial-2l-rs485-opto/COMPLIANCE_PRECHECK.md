# Regulatory, Environmental & Shipping Compliance Pre-Check — STM32F103 Hardware Board

- **Pre-Check Status**: **PASS** (Passed: 3/3, Advisories/Warnings: 0, Blockers: 0)
- **Surface Finish**: `Lead-Free HASL` | **Max Voltage**: `5.0 V` | **Wireless**: `False` | **Lithium Battery**: `False`

## Compliance Matrix

| ID | Standard / Domain | Status | Assessment | Required Action |
| --- | --- | :---: | --- | --- |
| `ROHS-FINISH` | RoHS 3 (EU 2015/863) | **PASS** | Surface finish 'Lead-Free HASL' is RoHS 3 / Lead-Free compatible. | Confirm SAC305 lead-free reflow profile and RoHS-compliant BOM parts at order. |
| `EMC-CLASSB` | FCC Part 15B / CE EMC | **PASS** | Non-wireless digital hardware — subject only to unintentional-radiator conducted/radiated emissions (Class B). | Maintain unbroken 4L GND plane and USB/IO ESD protection. |
| `SAFE-SELV` | IEC 62368-1 / SELV | **PASS** | Max declared voltage (5.0 V) stays strictly within <= 60 V DC SELV safe low-voltage domain. | Power via UL/CE-certified external USB-C / DC adapter. |

## Silkscreen & Enclosure Labeling Checklist

- [ ] Board Name, Hardware Revision (`Rev X.Y`), and Manufacturing Date Code on PCB silkscreen
- [ ] Lead-Free / `RoHS` symbol & WEEE crossed-out wheeled bin on product label (EU market)
- [ ] `Contains FCC ID` / CE mark on outer enclosure (if wireless module populated)
