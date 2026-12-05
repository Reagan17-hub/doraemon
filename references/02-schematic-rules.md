# Phase 3: Clean Editable Schematic Engineering Rules

Passing `SCH_Drc.check()` alone is **NOT** sufficient — a schematic that passes DRC with stub-only floating islands or overlapping flags is unreviewable and unacceptable. Every generated schematic must be clean, human-readable, and visually audited.

## 1. Sheet Sizing & Functional Partitioning

- **Default Sheet Size**:
  - Use **A4 (`1170 × 825`)** only for small single-page circuits (< 25 parts).
  - Use **A3 (`1655 × 1170`)** for MCU + peripheral pages and dense arrays (e.g. 16×8 LED matrices).
- **Resizing Sheet to A3 via CLI**:
  Open the schematic page first (`openDocument` + `waitForDocumentReady`), then call:
  ```javascript
  await eda.dmt_Schematic.modifySchematicPageTitleBlock(true, {
    'Page Size': { showTitle: false, showValue: false, value: 'A3' },
    Size: { showTitle: false, showValue: false, value: 'A3' },
    Width: { showTitle: false, showValue: false, value: 1655 },
    Height: { showTitle: false, showValue: false, value: 1170 }
  });
  ```
- **Multi-Page Partitioning**:
  - Page 1 (`P1`): Power / USB / MCU / Clock / UI / Sensors / Debug — divided into clear rectangular boxes (`SCH_SourcePrimitiveRectangle.add`) with section titles (`SCH_SourcePrimitiveText.add`).
  - Page 2+ (`P2`, `P3`, ...): High-density repetitive blocks (e.g., LED matrix halves, channel banks).
  - Note: In EasyEDA Pro, `NetFlag` (`5V`, `3V3`, `GND`) and wire `net` labels connect globally across pages of the same schematic (always verify in the exported Protel2 netlist!).

## 2. Exact 10-Grid Parity & Pin Geometry Rules

- **Never hardcode pin coordinates**: Always read back placed pin coordinates with `SCH_SourcePin.getGeometry()`.
- **Eliminate `NETOBJECTONGRID` Warnings Proactively**:
  - EasyEDA Pro's schematic grid is `10` (in 10mil units).
  - Inspect `LIB_Symbol.getGeometry()` relative pin offsets `(dx, dy)` before choosing component anchor `(cx, cy)`:
    - If a symbol's pins are at `±15`, `±35`, `±55`, or `±125` (ending in `5`), place the anchor at an odd multiple of 5 (e.g., `x = 175`, `y = 955`) so `cx + dx` and `cy + dy` land on **exact multiples of 10**!
    - If pins are at `±20`, `±30`, `±50`, `±90`, place the anchor on exact multiples of 10.
  - Keep all wire vertices, bus coordinates, and flag anchors on exact multiples of 10.

## 3. Clean Wiring & Anti-Overlap Rules

### 3.1 Unified Multi-Segment `WIRE` Groups (CRITICAL)
- `SCH_SourcePrimitiveWire.add` creates a **new independent `WIRE` group** on every call; separate `WIRE` groups touching at an endpoint do **NOT** auto-merge!
- **Always** pass all connected segments of a bus/rail/subtree in a single call using `line: [[x1,y1,x2,y2], [x2,y2,x3,y3], ...]`.
- **T-Junction Split Rule**: Never end a branch in the middle of a continuous segment. Always split the main segment at the T-point into `[xA, y, xT, y]` and `[xT, y, xB, y]`, plus the branch `[xT, y, xT, yBranch]`, so EasyEDA Pro renders a clean junction dot and never raises `SHOWFLOATING`.

### 3.2 Real Inter-Component Wiring & Merged Power/GND Rails
- Connect components belonging to the same functional block with **real orthogonal wires** (e.g. `USB-C VBUS → PPTC Fuse → 5V rail → C_in → LDO → 3V3 rail → C_out`, crystal to load caps, buttons to pull-up/pull-down resistors and RC caps).
- **Never stack power/GND flags on adjacent 10-unit IC pins**:
  - Merge multiple `GND` pins (e.g. USB-C `EH1–4`, IMU `SDx/SCx/GND/GND`, decoupling cap bank `C1–C4`) onto ONE shared orthogonal bus ending in ONE upright `GND` flag (`rotation: 0`).
  - Keep every `Power` flag upright (`rotation: 0`, pointing up) and every `Ground` flag upright (`rotation: 0`, pointing down), separated by at least `40` units from neighboring flags and symbol outlines.

### 3.3 Horizontal Staircase Fanouts for Top/Bottom IC Pins
- When a `WIRE` has `net: 'SIGNAL'`, EasyEDA places the net name on its **first segment** (vertical segments rotate the text 90°, which collides on 10-unit pin pitch!).
- For top/bottom pins of an IC (e.g. LQFP-48), route an L-shaped staircase spaced **20 units apart in Y**, putting the **horizontal segment FIRST** in `line: [[xEnd, yStair, pin.x, yStair], [pin.x, yStair, pin.x, pin.y]]`. Every net label renders cleanly horizontal with zero overlap.

### 3.4 Dense Arrays (LED Matrices, Connectors)
- Keep at least `30` units gap between adjacent LED pin tips (e.g., `70 × 100` pitch on A3 for 16×8 LEDs).
- Hide repetitive long MPN `Name` attributes on array parts so only crisp designators (`D1..D256`) show:
  ```javascript
  await eda.sch_SourcePrimitiveComponent.updateAttribute({
    ...ctx, primitiveId, key: 'Name', valueVisible: false
  });
  ```

### 3.5 Critical Electrical Hygiene Checklist
- Mark every intentional unused pin with `SCH_SourcePin.setNoConnect({ ...ctx, primitiveId, pinId, noConnect: true })`.
- Never leave MCU boot/config pins floating (`BOOT0` pulldown, `BOOT1/PB2` pulldown when entering ISP, `NRST` pull-up + cap).
- Pull up `SPI CS` pins (`10kΩ` to VDD) so peripherals stay deselected during MCU reset.
- Verify USB-C `CC1` & `CC2` each have their own independent `5.1kΩ` pulldown to GND (never share a single 5.1kΩ resistor across CC1+CC2!).

### 3.6 Known `lceda-pro` Schematic Pitfall (`v4.1.126`)
- **`SCH_SourcePrimitiveComponent.update`** can strip `Device`/`Footprint` binding (`MISSDEVICE`/`MISSFOOTPRINT`) if called without full device context. Always run `SCH_Drc.check()` after any `update`; for part swaps prefer `SCH_SourcePrimitiveComponent.replace` (which preserves `Unique ID`), or remove + re-add during initial greenfield builds before PCB import.

## 4. Mandatory Verification Gate Before PCB

1. Save & sync: `await eda.sch_Document.save(); await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });`
2. **Visual Audit via `SCH_Document.renderRegion`** (fast, works offline/online, never black):
   ```javascript
   const rImg = await eda.sch_Document.renderRegion({
     ...ctx,
     region: { minX: 0, minY: 0, maxX: 1655, maxY: 1170 },
     width: 2400,
     format: 'png'
   });
   ```
   Decode and inspect EVERY page PNG visually using `read_file`. Fix any overlapping text, clipped flags, or messy crossing before proceeding.
3. **Netlist Audit**: Export Protel2 netlist (`getNetlistFile`) and run `../scripts/netlist_audit.py`. Confirm exact component count, `0` single-pin nets, and every critical rail/bus.
4. **SCH DRC = 0**: Confirm `drcPassed === true` and `drcVerbose.length === 0`.
