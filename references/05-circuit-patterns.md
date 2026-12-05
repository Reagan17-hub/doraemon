# Hardware Sub-Circuit Design Patterns & Verified JLC Golden Parts

Use this checklist during **Phase 1–3 (Concept Decomposition & Schematic Design)** and **Phase E2 (ECO Addition)** to prevent classic missing-component and electrical-hygiene bugs.

---

## 1. Mandatory Sub-Circuit Engineering Checklists

### 1.1 USB-C 5V Sink & Protection
- **CC Pulldowns**: Place **two independent `5.1kΩ 1%` resistors** (`CC1 → GND` and `CC2 → GND`). Never tie `CC1` and `CC2` together onto one resistor (breaks USB-C E-Marker active cables!).
- **Over-current Protection**: Series PPTC resettable fuse on `VBUS → 5V` sized `I_hold >= 1.25 × I_peak_total`, plus `10µF` bulk decoupling on `5V`.
- **ESD Protection**: Add `USBLC6-2SC6` (SOT-23-6) right behind the USB-C connector on `D+/D-/VBUS` whenever USB data is exposed to external cables.
- **Shield / Shell (`EH1–EH4`)**: Tie cleanly to `GND` (or via RC/1MΩ if chassis-isolated). On 4-layer boards with `In1 = GND`, never add redundant L1 copper bridges across the connector's mechanical slot region.

### 1.2 Power Regulation (LDO vs Buck)
- **Linear LDO** (e.g. `ME6211C33M5G-N` 500mA SOT-23-5, `AMS1117-3.3` 1A SOT-223):
  - Always check thermal limit: `P_d = (V_in - V_out) × I_peak`, `T_j = T_amb + P_d × R_thJA <= 125°C` (prefer `<= 100°C`).
  - Place `>= 1µF–10µF` ceramic cap on both `VIN` and `VOUT` close to pins; tie active-high `CE`/`EN` to `VIN` unless software-controlled.
- **Step-Down Buck** (use when `(V_in - V_out) × I_peak > 0.35 W` or `V_in >= 9V`):
  - Verify feedback divider: `V_out = V_ref × (1 + R_top / R_bot)` using 1% resistors.
  - Keep `VIN` bypass cap, switch node (`SW`), inductor, and catch diode/GND loop ultra-tight and away from analog/crystal traces.
- **LiPo Charging + USB Power-Path**:
  - For `TP4056` (1A linear LiPo charger): set `R_PROG = 1200 / I_chg(A)` (e.g. `2.2kΩ` ≈ 540 mA, `1.2kΩ` = 1 A).
  - If the system draws load while charging, add a **P-MOSFET + Schottky (`SS34`) power-path switch** so USB powers the load directly without preventing `TP4056` charge termination (`I_term = 0.1 × I_chg`).

### 1.3 MCU Core, Clock, Reset & Boot Strapping
- **Decoupling**: Every `VDD`/`VDDA`/`VBAT` pin gets its own `100nF (0402)` capacitor within `<= 3 mm` of the pin, plus at least one `10µF` bulk cap per rail.
- **Reset (`NRST`)**: `10kΩ` pull-up to `VDD` + `100nF` to `GND` (plus optional tactile button to `GND`).
- **Boot Pins**: Never leave `BOOT0` or `BOOT1` floating (`10kΩ` deterministic pulldown/pullup per datasheet; add button or jumper for ISP/DFU).
- **Crystal Oscillator**:
  - `C1 = C2 ≈ 2 × (C_L_rated - C_stray)` where `C_stray ≈ 3–5 pF` (e.g. `C_L = 20 pF` → `33 pF`).
  - Verify via `scripts/spec_budget_audit.py`. Keep crystal + `C1`/`C2` tight to `OSC_IN`/`OSC_OUT` with unbroken `GND` plane underneath.
- **Debug Header**: Always include an accessible `1×4` SWD (`3V3, SWDIO, SWCLK, GND`) or UART/JTAG programming header.

### 1.4 Digital Buses (`I2C`, `SPI`, `UART`, `WS2812`)
- **I2C**: External pull-ups (`4.7kΩ` @ 100 kHz, `2.2kΩ` @ 400 kHz) to bus voltage. **Hard Rule**: If pulled up to `5V` on a `3.3V` MCU, confirm datasheet **5V-Tolerant (`FT`)** pins (and document in `design_spec.json` `bus_checks`) or insert a MOSFET level shifter.
- **SPI**: Add `10kΩ` pull-up on every `CS` line so slaves stay high-Z during MCU reset/programming. Keep `SCK/MOSI/MISO` short and reference over solid `GND`.
- **WS2812 / Addressable LEDs**: `330Ω` series damping resistor on `DIN` + `100nF` bypass cap per LED + bulk `100µF` at rail entry.
- **Inductive Loads (Buzzers, Relays, Motors)**: Always place a fast flyback diode (`1N4148WS` for small buzzers, `SS34` for motors/relays) antiparallel across the coil + gate/base pulldown resistor (`10kΩ`) on the low-side MOSFET/BJT driver.

---

## 2. Verified JLC SMT Golden-Part Shortlist

> **Mandatory Rule**: Always re-verify live stock & price via `scripts/jlc_stock_check.py` during Phase 2 / Phase E2 before locking any BOM. Prefer **`base` (JLC Basic)** parts for all passives to avoid `$3/part` extended feeder fees.

| Category | Value / Function | Package | LCSC ID | JLC Class | Typical Use |
| --- | --- | --- | --- | --- | --- |
| Resistor | `10kΩ 1%` | 0402 | `C25744` | **Basic** | Pull-ups (`NRST`, `CS`, buttons), pulldowns (`BOOT`) |
| Resistor | `5.1kΩ 1%` | 0402 | `C25905` | **Basic** | USB-C `CC1`/`CC2` independent pulldowns |
| Resistor | `4.7kΩ 1%` | 0402 | `C25900` | **Basic** | I2C pull-ups (100 kHz) |
| Resistor | `2.2kΩ 1%` | 0402 | `C25879` | **Basic** | I2C fast-mode pull-ups (400 kHz) / `TP4056` PROG |
| Resistor | `1kΩ 1%` | 0402 | `C11702` | **Basic** | Status LED current limiting, gate/base drive |
| Resistor | `330Ω 1%` | 0402 | `C25104` | **Basic** | WS2812 series damping, low-current LEDs |
| Capacitor | `100nF 16V X7R` | 0402 | `C307331` | **Basic** | Universal per-pin IC decoupling & `NRST` RC |
| Capacitor | `1µF 10V X5R` | 0402 | `C52923` | **Basic** | LDO input/output bypass, sensor decoupling |
| Capacitor | `10µF 10V X5R` | 0603 | `C96446` | **Basic** | Rail bulk decoupling (`5V`, `3V3`) |
| Capacitor | `33pF 50V C0G` | 0402 | `C1562` | **Basic** | 20 pF crystal load capacitors |
| Crystal | `12 MHz 20pF 10ppm` | SMD3225-4P | `C9002` | **Basic** | USB-capable MCU HSE crystal |
| Diode | `1N4148WS` | SOD-323 | `C2128` | **Basic** | Signal clamping, small buzzer flyback |
| Schottky | `SS34 (3A/40V)` | SMA | `C8678` | **Basic** | Reverse polarity protection, USB/LiPo power-path |
| LDO | `AMS1117-3.3 (1A)` | SOT-223 | `C6186` | **Basic** | Higher-current 5V→3.3V regulation (dropout ~1.1V) |
| LDO | `ME6211C33M5G-N (500mA)` | SOT-23-5 | `C82942` | Extended | Low-dropout compact 5V→3.3V LDO (`CE` active-high) |
| USB-C | `TYPE-C-31-M-12 (16P)` | SMD | `C165948` | Extended | Standard USB 2.0 + 5V Type-C receptacle |
| ESD | `USBLC6-2SC6` | SOT-23-6 | `C2827654` | Extended | USB 2.0 D+/D-/VBUS ESD protection |
| Fuse | `BSMD0805-075-12V` | 0805 | `C883111` | Extended | 0.75A hold / 1.5A trip PPTC resettable fuse |
| Charger | `TP4056-42-ESOP8` | ESOP-8 | `C16581` | Extended | 1-cell 4.2V LiPo linear charger (up to 1A) |
| Switch | `TS-1187A-B-F-B` | SMD 5.1×5.1 | `C692461` | Extended | Compact tactile button (diagonal pins 1 & 4) |
| Header | `PZ254V-11-04P (1×4)` | THT 2.54mm | `C2691448` | Extended | Standard 4-pin SWD / UART / I2C header |
| MCU | `CH32V203C8T6` | LQFP-48 | `C3001172` | Extended | RISC-V 144 MHz, USB, 2×I2C, 2×SPI, 5V-tolerant IO |
| IMU | `LSM6DS3TR-C` | LGA-14 | `C967633` | Extended | 6-axis accel+gyro, SPI/I2C |
