# Schematic Net-Class & PCB Routing Constraint Specification

- **Classified Nets**: `22` across `7` Net Classes

| Priority | Net Class | Min Width | Clearance | Impedance | Max Skew | Nets | Layout Guidance |
| :---: | --- | ---: | ---: | :---: | ---: | --- | --- |
| P1 | **DIFF_90R_USB** | 0.2 mm (7.9 mil) | 0.15 mm | 90D | <= 1.0 mm | `USB_DM`, `USB_DP` | Matched 90 Ohm differential pair over unbroken GND; <=2 vias |
| P1 | **GND** | 0.4 mm (15.7 mil) | 0.18 mm | - | - | `GND` | Use unbroken In1/Bottom GND plane + >=2 stitching vias per island |
| P1 | **POWER_HIGH** | 0.5 mm (19.7 mil) | 0.2 mm | - | - | `5V`, `VBAT`, `VBUS` | Size per IPC-2221 (>=20 mil) + multi-via transitions |
| P2 | **CLK_XTAL** | 0.18 mm (7.1 mil) | 0.2 mm | 50S | - | `SPI1_SCK` | Keep crystal <= 12mm, zero vias; add 33R damping on fast SPI_SCK |
| P2 | **POWER_LOGIC** | 0.3 mm (11.8 mil) | 0.15 mm | - | - | `3V3` | Star/plane feed with 100nF bypass <= 3mm from IC VDD pins |
| P3 | **I2C_OD** | 0.15 mm (5.9 mil) | 0.15 mm | - | - | `I2C1_SCL`, `I2C1_SDA` | Open-drain bus; keep total bus capacitance <= 400 pF |
| P4 | **SIGNAL_STD** | 0.15 mm (5.9 mil) | 0.15 mm | - | - | `BOOT0`, `CHG_PROG`, `GPIO_BUZZER_DRIVE`, `NRST`, `SPI1_CS`, `SPI1_MISO`, `SPI1_MOSI`, `UART_RX` (+4) | Standard JLCPCB 6/6 mil signal routing |
