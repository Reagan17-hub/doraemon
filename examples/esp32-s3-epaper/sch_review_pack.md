# Schematic Architecture & Peer-Review Pack — ESP32-S3 E-Paper Desk Widget

## 1. Schematic Overview

- **Sheets**: 2
- **Total Components**: 35 (21 unique LCSC SKUs)
- **Power/Ground Rails**: `3V3`, `5V`, `GND`, `VBAT`, `VBUS`, `VSYS`
- **Named Signal Nets**: 19

| Page | Size | Blocks | Components | Explicit NoConnects |
| --- | --- | ---: | ---: | ---: |
| `P1` | A3 | 5 | 28 | 0 |
| `P2` | A3 | 2 | 7 | 0 |

## 2. Power Distribution Tree

```mermaid
flowchart LR
  VBUS["USB-C VBUS"] -->|"PPTC Fuse"| R5V["5V Rail"]
  VBUS["USB-C VBUS"] -->|"TP4056 Charger"| VBAT["VBAT (1S LiPo)"]
  VBUS["USB-C VBUS"] -->|"SS34 Power-Path"| VSYS["VSYS Rail"]
  VBAT["VBAT (1S LiPo)"] -->|"AO3401A P-MOS"| VSYS["VSYS Rail"]
  R5V["5V Rail"] -->|"3V3 LDO Regulator"| R3V3["3V3 Core Rail"]
```

## 3. Functional Block Signal Interconnect

```mermaid
flowchart LR
  BLK_DBG["SWD Debug, NRST RC & BOOT0 (P1)"]
  BLK_DEC_3V3["3V3 Decoupling Bank (10uF + 4x100nF) (P1)"]
  BLK_I2C1["I2C1 Pull-Ups (4.7k to 3V3) (P2)"]
  BLK_LIPO["TP4056 LiPo Charger & USB Power-Path (P1)"]
  BLK_MCU["MCU Core & Auto-Fanout (ESP32-S3-WROOM-1-N16R8) (P1)"]
  BLK_MOSFET["Low-Side NMOS Driver (BUZZER_PWM) (P2)"]
  BLK_PWR["USB-C, Protection & 3V3 LDO Power Tree (P1)"]
  BLK_DBG <-->|"NRST"| BLK_MCU
  BLK_I2C1 <-->|"I2C1_SCL, I2C1_SDA"| BLK_MCU
```

## 4. Named Signal & Bus Matrix

| Signal Net | Sheets | Pin Count | Connected Pins (sample) |
| --- | --- | ---: | --- |
| `BOOT0` | `P1` | 2 | `R6.1`, `SW2.4` |
| `BUZZER_PWM` | `P2` | 2 | `R10.1`, `R9.1` |
| `BUZZER_PWM_DRN` | `P2` | 3 | `D2.1`, `J4.2`, `Q2.3` |
| `BUZZER_PWM_G` | `P2` | 2 | `Q2.1`, `R9.2` |
| `CHG_PROG` | `P1` | 2 | `R3.1`, `U4.2` |
| `GPIO_BUZZER_DRIVE` | `P1` | 1 | `U1.GPIO4` |
| `I2C1_SCL` | `P1`, `P2` | 2 | `R7.2`, `U1.GPIO9` |
| `I2C1_SDA` | `P1`, `P2` | 2 | `R8.2`, `U1.GPIO8` |
| `NRST` | `P1` | 4 | `C10.1`, `R5.2`, `SW1.1`, `U1.EN` |
| `SPI1_CS` | `P1` | 1 | `U1.GPIO10` |
| `SPI1_MISO` | `P1` | 1 | `U1.GPIO13` |
| `SPI1_MOSI` | `P1` | 1 | `U1.GPIO11` |
| `SPI1_SCK` | `P1` | 1 | `U1.GPIO12` |
| `UART_RX` | `P1` | 1 | `U1.RXD0` |
| `UART_TX` | `P1` | 1 | `U1.TXD0` |
| `USB_CC1` | `P1` | 2 | `J1.A5`, `R1.1` |
| `USB_CC2` | `P1` | 2 | `J1.B5`, `R2.1` |
| `USB_DM` | `P1` | 1 | `U1.GPIO19` |
| `USB_DP` | `P1` | 1 | `U1.GPIO20` |

## 5. Tailored Schematic Peer-Review Checklist

- [ ] **10-Grid & Visual Readability**: All symbols align to exact 10-grid (`0 NETOBJECTONGRID`), upright Power/GND flags separated `>= 40` units, zero title-block intrusions.
- [ ] **ERC & Netlist Integrity**: `SCH_Drc.check()` = 0 violations, `0` single-pin nets, `0` split power-rail aliases (`3V3` vs `3.3V`).
- [ ] **USB-C Input Hygiene**: Verify `CC1` & `CC2` each have an independent `5.1kΩ 1%` pulldown to `GND`, PPTC hold current `>= 1.25 × I_peak`, and `USBLC6` ESD placed at connector.
- [ ] **LiPo Charger & Power-Path**: Verify `R_prog` matches battery `<= 0.5C` charge rate and P-MOSFET (`AO3401A`) body diode blocks USB back-feed into `VBAT`.
- [ ] **I2C Bus Pull-Ups**: Verify pull-up value (`4.7kΩ` @ 100kHz / `2.2kΩ` @ 400kHz) and MCU 5V-tolerance if pulled up above `VDD`.
- [ ] **Inductive / MOSFET Stage**: Verify antiparallel flyback diode cathode tied to positive load rail and `10kΩ` gate pulldown on MCU side of gate resistor.
- [ ] **MCU Strapping & Debug**: Verify `NRST` pull-up + `100nF` RC, deterministic `BOOT0`/`BOOT1` pulldowns, accessible SWD header, and explicit `NoConnect` markers on unused pins.
