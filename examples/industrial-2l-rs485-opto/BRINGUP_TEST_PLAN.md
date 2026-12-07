# First-Power-On Bring-Up & Factory QC Test Plan — STM32F103 Hardware Board

- **Target MCU**: `STM32F103C8T6`
- **Recommended Bench PSU Setup**: `5.0 V` | Initial Current Limit: **`150 mA`** (Peak Load Limit: `250 mA`)
- **Total Verification Gates**: `10` (Complete Phase 1 Cold Check BEFORE applying power!)

## Sequential Lab Bench Verification Checklist

| ID | Phase | Test Item | Target Min | Target Max | Unit | Measured | Pass/Fail | Procedure / Notes |
| --- | --- | --- | ---: | ---: | --- | --- | --- | --- |
| `T01` | 0-Visual | Board Outline & Polarity Check (80.0x55.0 mm, 2L) | 0 | 0 | defects | _____ | [ ] | Verify IC pin-1 dots, diode cathodes, electrolytic polarity, and no solder bridges on fine-pitch pins. |
| `T02` | 1-ColdCheck | Resistance-to-GND on rail 5V (Power OFF) | 100 | INF | Ohm | _____ | [ ] | Measure with DMM resistance/diode mode (red on 5V, black on GND). Abort if < 50 Ohm. |
| `T03` | 1-ColdCheck | Resistance-to-GND on rail 3V3 (Power OFF) | 100 | INF | Ohm | _____ | [ ] | Measure with DMM resistance/diode mode (red on 3V3, black on GND). Abort if < 50 Ohm. |
| `T04` | 2-PowerOn | Idle Input Current @ 5.0V (PSU I_lim = 150 mA) | 1 | 108 | mA | _____ | [ ] | Set bench PSU to 5.0V / 150 mA current limit before switching output ON. |
| `T05` | 2-PowerOn | Rail Voltage 5V (Direct via 500mA PPTC) | 4.75 | 5.25 | V | _____ | [ ] | Tolerance +/-5% around 5.00V nominal. |
| `T06` | 2-PowerOn | Rail Voltage 3V3 (ME6211C33M5G-N (C82942, SOT-23-5, 500mA)) | 3.20 | 3.40 | V | _____ | [ ] | Tolerance +/-3% around 3.30V nominal. |
| `T07` | 3-Digital | MCU Reset Pin NRST (NRST) Idle High | 2.80 | 3.46 | V | _____ | [ ] | Verify reset button pulls low to < 0.2V and cleanly rebounds on release. |
| `T08` | 3-Digital | USB Enumeration (STM32F103C8T6 CDC/JTAG or Bootloader) | 1 | 1 | device | _____ | [ ] | Connect USB-C to host PC; verify COM/CDC port enumerates without VBUS droop. |
| `T09` | 4-Functional | Subsystem Smoke Test: Buzzer & Driver (Passive Buzzer + NMOS + 1N4148WS) | PASS | PASS | bool | _____ | [ ] | Include antiparallel flyback diode (1N4148WS C2128) and 10k gate pulldown. |
| `T10` | 4-Thermal | 10-Min Peak Load Thermal Soak (PSU I_lim = 250 mA) | 20 | 70 | degC | _____ | [ ] | Verify no regulator, charger, or inductor exceeds 70 C case temp at 25 C ambient. |
