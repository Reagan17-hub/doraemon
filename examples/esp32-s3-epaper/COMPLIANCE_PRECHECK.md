# Regulatory, Environmental & Shipping Compliance Pre-Check — ESP32-S3 E-Paper Desk Widget

- **Pre-Check Status**: **PASS** (Passed: 3/4, Advisories/Warnings: 1, Blockers: 0)
- **Surface Finish**: `Lead-Free HASL` | **Max Voltage**: `5.0 V` | **Wireless**: `True` | **Lithium Battery**: `True`

## Compliance Matrix

| ID | Standard / Domain | Status | Assessment | Required Action |
| --- | --- | :---: | --- | --- |
| `ROHS-FINISH` | RoHS 3 (EU 2015/863) | **PASS** | Surface finish 'Lead-Free HASL' is RoHS 3 / Lead-Free compatible. | Confirm SAC305 lead-free reflow profile and RoHS-compliant BOM parts at order. |
| `RF-MODULAR` | FCC Part 15C / CE RED | **PASS** | Pre-certified wireless module detected — eligible for modular approval shortcut (unintentional radiator Class B scan). | Print 'Contains FCC ID: ...' on enclosure label, preserve full antenna keepout, and keep firmware within certified TX power. |
| `BATT-UN383` | UN38.3 / IEC 62133 | **WARN** | Lithium battery subsystem detected — air transport requires UN38.3 test summary & pack-level PCM/NTC safety. | Source UL1642/IEC62133-certified cells with built-in protection circuit (PCM), keep charge <= 0.5C, and obtain vendor UN38.3 MSDS. |
| `SAFE-SELV` | IEC 62368-1 / SELV | **PASS** | Max declared voltage (5.0 V) stays strictly within <= 60 V DC SELV safe low-voltage domain. | Power via UL/CE-certified external USB-C / DC adapter. |

## Silkscreen & Enclosure Labeling Checklist

- [ ] Board Name, Hardware Revision (`Rev X.Y`), and Manufacturing Date Code on PCB silkscreen
- [ ] Lead-Free / `RoHS` symbol & WEEE crossed-out wheeled bin on product label (EU market)
- [ ] `Contains FCC ID` / CE mark on outer enclosure (if wireless module populated)
