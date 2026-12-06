# First-Power-On Bring-Up & Factory QC Test Plan — ESP32-S3 E-Paper Desk Widget

- **Target MCU**: `ESP32-S3-WROOM-1-N16R8`
- **Recommended Bench PSU Setup**: `5.0 V` | Initial Current Limit: **`250 mA`** (Peak Load Limit: `550 mA`)
- **Total Verification Gates**: `15` (Complete Phase 1 Cold Check BEFORE applying power!)

## Expected I2C 7-Bit Device Map

| Device | Expected 7-Bit Address | Function |
| --- | --- | --- |
| `SHT30` | `0x44 / 0x45` | Temperature & Humidity Sensor |
| `AHT20` | `0x38` | Temperature & Humidity Sensor |

## Sequential Lab Bench Verification Checklist

| ID | Phase | Test Item | Target Min | Target Max | Unit | Measured | Pass/Fail | Procedure / Notes |
| --- | --- | --- | ---: | ---: | --- | --- | --- | --- |
| `T01` | 0-Visual | Board Outline & Polarity Check (70.0x50.0 mm, 4L) | 0 | 0 | defects | _____ | [ ] | Verify IC pin-1 dots, diode cathodes, electrolytic polarity, and no solder bridges on fine-pitch pins. |
| `T02` | 1-ColdCheck | Resistance-to-GND on rail 5V (Power OFF) | 100 | INF | Ohm | _____ | [ ] | Measure with DMM resistance/diode mode (red on 5V, black on GND). Abort if < 50 Ohm. |
| `T03` | 1-ColdCheck | Resistance-to-GND on rail 3V3 (Power OFF) | 100 | INF | Ohm | _____ | [ ] | Measure with DMM resistance/diode mode (red on 3V3, black on GND). Abort if < 50 Ohm. |
| `T04` | 2-PowerOn | Idle Input Current @ 5.0V (PSU I_lim = 250 mA) | 1 | 198 | mA | _____ | [ ] | Set bench PSU to 5.0V / 250 mA current limit before switching output ON. |
| `T05` | 2-PowerOn | Rail Voltage 5V (Direct via 750mA PPTC) | 4.75 | 5.25 | V | _____ | [ ] | Tolerance +/-5% around 5.00V nominal. |
| `T06` | 2-PowerOn | Rail Voltage 3V3 (AMS1117-3.3 (C6186, SOT-223, 1A)) | 3.20 | 3.40 | V | _____ | [ ] | Tolerance +/-3% around 3.30V nominal. |
| `T07` | 3-Digital | MCU Reset Pin NRST (EN) Idle High | 2.80 | 3.46 | V | _____ | [ ] | Verify reset button pulls low to < 0.2V and cleanly rebounds on release. |
| `T08` | 3-Digital | USB Enumeration (ESP32-S3-WROOM-1-N16R8 CDC/JTAG or Bootloader) | 1 | 1 | device | _____ | [ ] | Connect USB-C to host PC; verify COM/CDC port enumerates without VBUS droop. |
| `T09` | 3-Digital | I2C1 Idle Pull-Up & Device Scan (SDA=GPIO8, SCL=GPIO9) | 2.80 | 3.46 | V / ACK | _____ | [ ] | Run firmware/bringup_smoke.py or .ino; expect ACK from: SHT30(0x44 / 0x45), AHT20(0x38). |
| `T10` | 3-Digital | SPI Chip-Select SPI1_CS (GPIO10) Idle High | 2.80 | 3.46 | V | _____ | [ ] | Confirm external pull-up holds CS deselected during MCU reset/boot. |
| `T11` | 4-Functional | Subsystem Smoke Test: E-Paper Display Interface (24-pin FPC E-Paper + Boost) | PASS | PASS | bool | _____ | [ ] | SPI + BUSY/RST/DC GPIOs; include Schottky boost circuit per panel datasheet. |
| `T12` | 4-Functional | Subsystem Smoke Test: Temperature & Humidity Sensor (SHT30 / AHT20 (I2C)) | PASS | PASS | bool | _____ | [ ] | Keep thermally isolated from LDO/MCU heat sources; add board cutout slot if precision needed. |
| `T13` | 4-Functional | Subsystem Smoke Test: Buzzer & Driver (Passive Buzzer + NMOS + 1N4148WS) | PASS | PASS | bool | _____ | [ ] | Include antiparallel flyback diode (1N4148WS C2128) and 10k gate pulldown. |
| `T14` | 4-Functional | Subsystem Smoke Test: LiPo Charger & Power-Path (TP4056-42-ESOP8 + SS34 + P-MOSFET) | PASS | PASS | bool | _____ | [ ] | TP4056 (C16581) + P-MOSFET & SS34 (C8678) USB power-path so load never blocks charge termination. |
| `T15` | 4-Thermal | 10-Min Peak Load Thermal Soak (PSU I_lim = 550 mA) | 20 | 70 | degC | _____ | [ ] | Verify no regulator, charger, or inductor exceeds 70 C case temp at 25 C ambient. |
