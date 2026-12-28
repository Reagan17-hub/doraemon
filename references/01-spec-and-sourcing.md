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

## 立创料号与专业版封装

[离线目录](../resources/lcsc_catalogue.json)以 C 号为唯一键。生成草案时，[统一解析器](../scripts/draft_support/catalogue.py)将订货信息、商城封装及 EDA 封装传给原理图、BOM、网表和 PCB 放置计划。BOM 中的 `Supplier Footprint` 是商城规格，`Footprint` 是具体封装名。例如 U14 与 U15 都有八个脚，实际焊盘间距和封装宽度仍须分别核实。

### 添加或更新记录

1. 按确切 C 号打开商城商品页，在 `version: 1` 的 `parts` 下加一项。照已有条目填写 `mpn`、`manufacturer`、`package`、`url`、`retrieved`、`footprint` 和 `padNumbers`。焊盘编号用字符串，保留重复号、字母和散热盘。商城封装为 `-` 时用 `drawing` 记录图纸依据。
2. 在专业版用 [inspect_parts_geometry.js](../scripts/eda/inspect_parts_geometry.js) 查询该 C 号，核对型号、符号脚号和封装图，再填写 `deviceUuid` 和 `footprintUuid`。工程内短 ID 不能充当库 UUID。只有商城封装图时提供 `footprintUrl` 并保留待核状态。品牌和封装异名仅在逐项确认后登记为该料号的 `libraryManufacturer` 和 `packageAliases`。
3. 需要固定焊盘版本时，在已审核的参考工程中读取 `land_sha256`，存为 `landSha256`。带改盘的工程用 `localLand` 单列名称、图纸、原因、物理焊盘号与 `sha256`，保留原库 UUID 与原始焊盘表。禁止用待核工程自动生成自己的通过依据。无摘要的条目只核来源、名称、焊盘号和数量，仍须核尺寸、公差及钢网。
4. 用 `python -B -X utf8 -m unittest discover -s tests -p test_lcsc_catalogue.py` 复验。用[原生工程核对命令](./29-multilayer-delivery.md)检查实放结果。未知料号不会自动套用通用 SMD 封装。带 `--parts-geom` 生成草案可补充实库查询结果，正式核验仍以复核后的目录为准。

ORBIT Rev.C 的 49 项来自固定版本的[商城字段及源摘要](https://github.com/Reagan17-hub/doraemon/blob/09a1ad551c93ac626dab33917561396962c6a9f1/Orbit60-Lab/Docs/source-fields.json)和[封装图与改盘记录](https://github.com/Reagan17-hub/doraemon/blob/09a1ad551c93ac626dab33917561396962c6a9f1/Orbit60-Lab/Footprints/Land-Map.json)，焊盘摘要取自仓库内的 Rev.C 原生工程。其余条目依据记录内的立创商品页、配套封装图和专业版库查询，其中 C83423 采用嘉立创贴片库的商品记录。下单时应重新核实料号后缀、额定值、封装版次、库存和交期。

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
