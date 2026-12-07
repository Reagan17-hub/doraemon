# Schematic Architecture & Peer-Review Pack — STM32F103 Hardware Board

## 1. Schematic Overview

- **Sheets**: 2
- **Total Components**: 33 (21 unique LCSC SKUs)
- **Power/Ground Rails**: `3V3`, `5V`, `GND`, `VBUS`
- **Named Signal Nets**: 16

| Page | Size | Blocks | Components | Explicit NoConnects |
| --- | --- | ---: | ---: | ---: |
| `P1` | A3 | 6 | 28 | 0 |
| `P2` | A3 | 1 | 5 | 0 |

## 2. Power Distribution Tree

```mermaid
flowchart LR
  VBUS["USB-C VBUS"] -->|"PPTC Fuse"| R5V["5V Rail"]
  R5V["5V Rail"] -->|"3V3 LDO Regulator"| R3V3["3V3 Core Rail"]
```

## 3. Functional Block Signal Interconnect

```mermaid
flowchart LR
  BLK_DBG["SWD Debug, NRST RC & BOOT0 (P1)"]
  BLK_DEC_3V3["3V3 Decoupling Bank (10uF + 4x100nF) (P1)"]
  BLK_MCU["MCU Core & Auto-Fanout (STM32F103C8T6) (P1)"]
  BLK_MOSFET["Low-Side NMOS Driver (BUZZER_PWM) (P1)"]
  BLK_PWR["USB-C, Protection & 3V3 LDO Power Tree (P1)"]
  BLK_RS485["RS485 Transceiver, 120R & TVS ESD (P2)"]
  BLK_XTAL["12MHz HSE Crystal & Load Caps (P1)"]
  BLK_DBG <-->|"NRST"| BLK_MCU
  BLK_MCU <-->|"OSC_IN, OSC_OUT"| BLK_XTAL
```

## 4. Named Signal & Bus Matrix

| Signal Net | Sheets | Pin Count | Connected Pins (sample) |
| --- | --- | ---: | --- |
| `BOOT0` | `P1` | 2 | `R4.1`, `SW2.4` |
| `BUZZER_PWM` | `P1` | 2 | `R5.1`, `R6.1` |
| `BUZZER_PWM_DRN` | `P1` | 3 | `D1.1`, `J3.2`, `Q1.3` |
| `BUZZER_PWM_G` | `P1` | 2 | `Q1.1`, `R5.2` |
| `GPIO_BUZZER_DRIVE` | `P1` | 1 | `U1.PA0` |
| `NRST` | `P1` | 4 | `C10.1`, `R3.2`, `SW1.1`, `U1.NRST` |
| `OSC_IN` | `P1` | 3 | `C3.1`, `U1.PD0`, `Y1.1` |
| `OSC_OUT` | `P1` | 3 | `C4.1`, `U1.PD1`, `Y1.3` |
| `RS485_A` | `P2` | 4 | `D2.1`, `J4.1`, `R7.1`, `U4.6` |
| `RS485_B` | `P2` | 4 | `D2.2`, `J4.2`, `R7.2`, `U4.7` |
| `SWCLK` | `P1` | 1 | `U1.PA14` |
| `SWDIO` | `P1` | 1 | `U1.PA13` |
| `USB_CC1` | `P1` | 2 | `J1.A5`, `R1.1` |
| `USB_CC2` | `P1` | 2 | `J1.B5`, `R2.1` |
| `USB_DM` | `P1` | 1 | `U1.PA11` |
| `USB_DP` | `P1` | 1 | `U1.PA12` |

## 5. Tailored Schematic Peer-Review Checklist

- [ ] **10-Grid & Visual Readability**: All symbols align to exact 10-grid (`0 NETOBJECTONGRID`), upright Power/GND flags separated `>= 40` units, zero title-block intrusions.
- [ ] **ERC & Netlist Integrity**: `SCH_Drc.check()` = 0 violations, `0` single-pin nets, `0` split power-rail aliases (`3V3` vs `3.3V`).
- [ ] **USB-C Input Hygiene**: Verify `CC1` & `CC2` each have an independent `5.1kΩ 1%` pulldown to `GND`, PPTC hold current `>= 1.25 × I_peak`, and `USBLC6` ESD placed at connector.
- [ ] **Crystal Oscillator**: Verify `C1 = C2 ≈ 2 × (C_L - C_stray)` C0G/NP0 load capacitors and crystal metal lid pins grounded.
- [ ] **Inductive / MOSFET Stage**: Verify antiparallel flyback diode cathode tied to positive load rail and `10kΩ` gate pulldown on MCU side of gate resistor.
- [ ] **RS-485 / CAN Interface**: Verify `120Ω` bus termination placement, TVS ESD clamp (`SM712`), and transceiver `DE/RE` default pull state.
- [ ] **MCU Strapping & Debug**: Verify `NRST` pull-up + `100nF` RC, deterministic `BOOT0`/`BOOT1` pulldowns, accessible SWD header, and explicit `NoConnect` markers on unused pins.
