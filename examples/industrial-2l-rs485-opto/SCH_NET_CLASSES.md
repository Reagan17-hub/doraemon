# Schematic Net-Class & PCB Routing Constraint Specification

- **Classified Nets**: `20` across `7` Net Classes

| Priority | Net Class | Min Width | Clearance | Impedance | Max Skew | Nets | Layout Guidance |
| :---: | --- | ---: | ---: | :---: | ---: | --- | --- |
| P1 | **DIFF_90R_USB** | 0.2 mm (7.9 mil) | 0.15 mm | 90D | <= 1.0 mm | `USB_DM`, `USB_DP` | Matched 90 Ohm differential pair over unbroken GND; <=2 vias |
| P1 | **GND** | 0.4 mm (15.7 mil) | 0.18 mm | - | - | `GND` | Use unbroken In1/Bottom GND plane + >=2 stitching vias per island |
| P1 | **POWER_HIGH** | 0.5 mm (19.7 mil) | 0.2 mm | - | - | `5V`, `VBUS` | Size per IPC-2221 (>=20 mil) + multi-via transitions |
| P2 | **CLK_XTAL** | 0.18 mm (7.1 mil) | 0.2 mm | 50S | - | `OSC_IN`, `OSC_OUT`, `SWCLK` | Keep crystal <= 12mm, zero vias; add 33R damping on fast SPI_SCK |
| P2 | **DIFF_120R_FIELD** | 0.2 mm (7.9 mil) | 0.2 mm | 120D | <= 2.5 mm | `RS485_A`, `RS485_B` | Coupled 120 Ohm CAN/RS485 pair; place TVS & termination at connector |
| P2 | **POWER_LOGIC** | 0.3 mm (11.8 mil) | 0.15 mm | - | - | `3V3` | Star/plane feed with 100nF bypass <= 3mm from IC VDD pins |
| P4 | **SIGNAL_STD** | 0.15 mm (5.9 mil) | 0.15 mm | - | - | `BOOT0`, `BUZZER_PWM`, `BUZZER_PWM_DRN`, `BUZZER_PWM_G`, `GPIO_BUZZER_DRIVE`, `NRST`, `SWDIO`, `USB_CC1` (+1) | Standard JLCPCB 6/6 mil signal routing |
