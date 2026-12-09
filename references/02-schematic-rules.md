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
- Connect **EVERY** pair/group of components belonging to the same functional block with **real orthogonal wires** (`connections` with `HV`/`VH`/`HVH`/`VHV` detour routing, or unified T-junction-split `buses` for 3+ pins — e.g. `USB-C VBUS → PPTC Fuse → 5V rail → C_in → LDO → 3V3 rail → C_out`, crystal to load caps, buttons to pull-up/pull-down resistors and RC caps).
- **Mandatory Intra-Module Real-Wire Gate**: Run `python scripts/eda_skill.py sch-wire audit --plans sch_plans/*_plan.json` (and `sch-wire route --plan raw.json --out wired.json` to auto-promote any floating intra-module `sideStubs`/`staircases` into real orthogonal wires/buses while keeping cross-block labels intact). `build_sch_sheet.js` also auto-merges same-net `connections` with T-junction splitting and auto-wires any remaining intra-block stubs (`autoWireIntraBlock !== false`).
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

## 4. Declarative Schematic Pipeline & Anti-Pattern Gallery

To avoid hand-coding fragile raw `SCH_Source*` scripts from scratch, follow the **4-step declarative pipeline**:

1. **Pre-inspect pinout & 10-grid parity**:
   ```powershell
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/inspect_parts_geometry.js --config-var __LCSC_IDS__ --config-json '["C3001172","C165948"]' --save-value parts_geom.json
   ```
2. **Auto-compile, lint & pre-BOM verify multi-page `sch_page_plan.json`** (from `design_spec.json` + `parts_geom.json`):
   ```powershell
   python scripts/eda_skill.py sch-gen spec-to-plan --spec design_spec.json --parts-geom parts_geom.json --out-dir sch_plans/
   python scripts/eda_skill.py sch-lint --plan sch_plans/P1_plan.json --parts-geom parts_geom.json --preview-svg preview_P1.svg
   python scripts/eda_skill.py sch-multipg --plans sch_plans/*_plan.json --parts-geom parts_geom.json --write-index sch_net_index.md
   python scripts/eda_skill.py sch-erc --plans sch_plans/*_plan.json --spec design_spec.json --out-md SCH_ERC_MATRIX_REPORT.md
   python scripts/eda_skill.py sch-netclass --plans sch_plans/*_plan.json --spec design_spec.json --out-json sch_net_classes.json --out-md SCH_NET_CLASSES.md
   python scripts/eda_skill.py sch-netlist --plans sch_plans/*_plan.json --out-net pre_eda.net --out-spice pre_eda.cir
   python scripts/eda_skill.py sch-bom --plans sch_plans/*_plan.json --out-bom pre_bom.csv
   python scripts/eda_skill.py sch-doc --plans sch_plans/*_plan.json --spec design_spec.json --out sch_review_pack.md
   python scripts/eda_skill.py sch-trace explore --plans sch_plans/*_plan.json --out-html sch_explorer.html
   ```
   Verify `sch-lint`, `sch-multipg`, `sch-erc`, and `sch-bom` all return `PASS` (`0` block overlaps, `0` title-block intrusions, `0` colliding NetFlags, `0` pin-short/NoConnect/shorted-passive conflicts, `0` `OUTPUT`/`POWER_OUT` contention, `0` cross-voltage errors, `0` cross-page duplicate designators, `0` split `3V3`/`3.3V` power rails, `0` cross-sheet net typos, clean pre-EDA BOM) and inspect `preview_P1.svg`, `sch_explorer.html`, `SCH_NET_CLASSES.md`, and `sch_review_pack.md` before calling `lceda-pro`.
3. **Build the page declaratively**:
   ```powershell
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/build_sch_sheet.js --config-var __SCH_PLAN__ --config-file sch_page_plan.json --save-evidence evidence/build_P1.json
   ```
4. **Run the Multi-Gate Live Schematic Self-Check**:
   - `verify_sch_grid.js` (`0` off-10-grid pins, `0` missing LCSC/footprint bindings)
   - `sch_wire_audit.js`, `sch_intra_module_wire_audit.js` (or `sch_auto_wire_intra_module.js` to auto-repair disconnected same-block islands) & `sch_netlabel_hygiene.js` (`0` off-grid wires/flags, strictly orthogonal wires, 100% real-wired intra-module BFS continuity, upright Power/GND flags)
   - `sch_auto_annotate_and_clean.js`, `sch_dnp_and_bom_attrs.js` & `sch_title_block.js` (0 unannotated/duplicate designators, DNP sync, uniform multi-page Title Block)
   - `audit_sch_aesthetics.js` (`0` stacked flags, `0` title-block intrusions, low stub ratio, horizontal labels)
   - `export_sch_audit.js` + `visual_png_audit.py` + `read_file` visual inspection of every 2400px `renderRegion` PNG
   - `netlist_audit.py` + `erc_topology_audit.py` (`0` dangling nets, `0` shorted passives, decoupling/I2C/CS/XTAL verified)
   - `SCH_Drc.check(true, false, true)` -> `violationCount === 0`

### Anti-Pattern vs Golden-Pattern Quick Reference

| Anti-Pattern (REJECT) | Golden Pattern (REQUIRED) |
| --- | --- |
| Stub-only floating islands (every pin gets a 20-unit stub + net label) | Wire components in the same block with **real orthogonal wires** (`connections` / `buses`); reserve net labels only for cross-block / cross-page buses |
| Stacking separate `GND` / `5V` flags on adjacent 10-unit IC pins | Merge adjacent same-rail pins into ONE horizontal/vertical split bus ending in **ONE upright flag** spaced `>= 40` units from neighbors |
| Vertical short stubs with net labels on top/bottom LQFP pins (90° text collisions) | Horizontal L-shaped staircase (`buildHorizontalStaircase`, `pitchY = 20`, **horizontal segment FIRST**) |
| Multiple separate `SCH_SourcePrimitiveWire.add` calls touching mid-segment (`SHOWFLOATING`) | ONE unified `line: [[...], [...]]` call with trunk split at every T-junction (`buildSplitBus`) |
| Showing full MPN strings on 64–256 identical matrix LEDs | Set `hideName: true` on homogeneous arrays so crisp designators (`D1..D256`) stay readable |

## 5. Mandatory Verification Gate Before PCB

1. Save & sync: `await eda.sch_Document.save(); await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });`
2. **Grid & Aesthetic Hygiene**: Run `scripts/eda/verify_sch_grid.js` AND `scripts/eda/audit_sch_aesthetics.js`. Require `gridCheckComplete` and `ok` from the grid check. If geometry is missing, inspect the page and designator in `uncheckedComponents`, confirm the symbol binding and CLI pin-geometry support, then rerun the check.
3. **Visual Audit via `SCH_Document.renderRegion`** (fast, works offline/online, never black):
   ```javascript
   const rImg = await eda.sch_Document.renderRegion({
     ...ctx,
     region: { minX: 0, minY: 0, maxX: 1655, maxY: 1170 },
     width: 2400,
     format: 'png'
   });
   ```
   Run `../scripts/visual_png_audit.py` AND inspect EVERY page PNG visually using `read_file`. Fix any overlapping text, clipped flags, or messy crossing before proceeding.
4. **Netlist & Topology ERC Audit**: Export Protel2 netlist (`getNetlistFile`) and run `../scripts/netlist_audit.py` + `../scripts/erc_topology_audit.py`. Confirm exact component count, `0` single-pin nets, and every critical rail/bus.
5. **SCH DRC = 0**: Confirm `drcPassed === true` and `drcVerbose.length === 0`.
