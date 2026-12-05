# Phase 1 & 2: Product Concept Decomposition & JLC SMT Sourcing

## 1. Decomposing a One-Sentence Product Concept

Convert any natural-language product idea into a machine-checkable `design_spec.json` (from `../resources/design_spec.template.json`) covering four mandatory axes:

### 1.1 Functional Architecture
- **Compute / Control**: MCU/SoC core, flash/RAM, required peripherals (USB, I2C count, SPI count, UART, ADC, timers), clock source (internal RC vs external crystal for USB/RF), debug/programming interface (SWD/JTAG/UART + BOOT pins).
- **Power Tree**: Input source (USB-C 5V, LiPo, DC jack), over-current protection (PPTC hold/trip rating), voltage regulators (LDO/Buck efficiency, dropout, thermal dissipation `P = (Vin - Vout) * I`), decoupling plan per IC power pin.
- **Peripherals / UI / Sensors**: Exact bus assignments (avoid pin-mux conflicts!), voltage-domain compatibility (e.g., verify MCU I/O is **5V-tolerant (FT)** before pulling I2C up to 5V!), interrupt/CS/reset lines.

### 1.2 Quantitative Budgets (Must Be Checked Numerically)
- **Current & Protection Budget**:
  - Sum typical and peak current per rail (`I_peak_5V`, `I_peak_3V3`).
  - Verify `I_typical_input < 0.8 * I_hold(PPTC)` and `I_peak_3V3 < 0.7 * I_max(LDO)`.
  - Verify LDO thermal dissipation `P_diss = (Vin - Vout) * I_3V3` is within package thermal limit (e.g., SOT-23-5 <= 250 mW continuous).
- **Clock Load Capacitance**:
  - For crystal nominal `CL` and board stray capacitance `C_stray` (typically 3–5 pF): `C1 = C2 ≈ 2 * (CL - C_stray)`.
- **BOM Cost & SMT Fee Budget**:
  - Prefer **JLC SMT Basic Parts (`base`)** for all resistors, capacitors, crystals, and common passives to avoid extended-part feeder change fees (`$3/part` on JLCPCB SMT).
  - Track extended-part count and single-board component cost explicitly.

### 1.3 Mechanical & Stackup Constraints
- **Board Dimensions**: Exact `width_mm × height_mm`, corner radius, mounting hole coordinates/diameters, keepout zones.
- **Stackup**:
  - 2-layer: `L1 Signal / L2 GND+Signal` (cost-sensitive, low-speed).
  - 4-layer: e.g. `L1 Signal / In1 GND / In2 Power(5V/3V3) / L4 Signal` (dense displays, USB/SPI/IMU, clean return paths).
- **Face Allocation**:
  - Front (Top/L1) vs Back (Bottom/L4) — e.g., unobstructed front LED display/buttons on Top, all ICs/connectors/passives on Bottom.
  - Edge connectors (USB-C, SD, barrel jack) must specify exact board edge and mating direction.

---

## 2. Component Discovery & Real-Time JLC SMT Verification

### 2.1 Discovery via `lceda-pro`
Use `eda.lib_Device.batchSearchDevices` (faster and richer than repeated `search()` calls):

```javascript
const sysLib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const groups = await eda.lib_Device.batchSearchDevices({
  uid: 'lcsc',
  queries: [
    { wd: 'CH32V203C8T6', limit: 3 },
    { wd: '10k 0402 basic', limit: 3 },
    { wd: '100nF 0402 basic', limit: 3 }
  ]
});
```

**Hard Rejection Rules**:
- Reject any result without a valid LCSC `Supplier Part` (C-number).
- Reject community pseudo-numbers (`C99xxxxxxx`) — they are NOT real LCSC/JLC SMT parts.
- Reject parts whose footprint does not match the required pin count or package (e.g., 20/24-pin `HT16K33A` cannot drive a 16×8 LED matrix; only 28-pin supports 16×8).

### 2.2 Real-Time JLC SMT Stock & Cost Verification
Run `../scripts/jlc_stock_check.py` against all candidate C-numbers:

```powershell
python "<skill_dir>/scripts/jlc_stock_check.py" --parts C3001172:1 C5444737:2 C264407:256 C25744:5
```

Check:
1. `stockCount > 0` (and for high-quantity parts like LEDs/caps, `stockCount >= 5 * qty_per_board * target_board_qty`).
2. If an essential specialty IC has low stock (e.g., `stockCount < qty_needed`), explicitly flag it to the user with alternative packages/parts or LCSC restock note.
3. Verify total single-board BOM cost and extended-part count fit `design_spec.json`.

### 2.3 Mandatory Pre-Placement Symbol & Pin Geometry Inspection
Before writing a single schematic wire, query every selected C-number via `LIB_Device.getByLcscIds` + `LIB_Symbol.getGeometry`:
- Record exact `pinNumber`, `pinName`, `side`, relative `(x, y)`, and `bodyBBox`.
- Verify polarity on diodes/LEDs (`A` vs `K`), LDO enable polarity (`CE` active-high vs active-low), crystal GND pins, 4-pin tactile switch internal contact pairing (diagonal pins 1 & 4 are always across the switch contact), and USB-C pin naming (`A4B9`/`B4A9`, `A1B12`/`B1A12`, `EH`).
