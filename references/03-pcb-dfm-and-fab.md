# Phase 4 & 5: 2/4-Layer PCB Layout, Routing, DRC Zeroing & Fab Export

## 1. Units, Stackup & Board Outline

- EasyEDA Pro PCB API coordinates are in **mil** (`1 mm = 39.37007874 mil`). Use helper `mm(v) = Math.round(v * 39.37007874 * 100) / 100`.
- Draw exact board outline on `EPCB_LayerId.BOARD_OUTLINE = 11` using `PCB_PrimitivePolyline.create('', 11, poly, 10, false)`.
- Configure copper layers via `PCB_Layer.setTheNumberOfCopperLayers(2 | 4)`.
  - Standard 4-layer stackup:
    - `1` (`Top Layer`): Signal
    - `15` (`INNER_1`): Named `GND`, solid copper pour (`In1_GND`, net `'GND'`, inset `0.5 mm` from board edge)
    - `16` (`INNER_2`): Named `5V` (or `3V3`), solid copper pour (`In2_5V`, net `'5V'`, inset `0.5 mm` from board edge)
    - `2` (`Bottom Layer`): Signal

## 2. Mechanical-First Placement & Pad Orientation Verification

1. Run `await eda.pcb_Document.importChanges(undefined, true)` (`force=true` skips interactive dialogs).
2. Place **mechanically constrained components** first:
   - Display/LED matrices centered on Top (`layer: 1`). Rotate 0402 matrix LEDs (`rotation: 90` vertical) when rows run horizontally on L1 and columns run vertically on L4 — so horizontal Cathode traces never cross Anode pads!
   - Edge connectors (USB-C, DC jack) flush to target board edge. **Always inspect actual pad coordinates** via `PCB_PrimitiveComponent.getAllPinsByPrimitiveId()` right after placing to verify the mating opening faces OUTWARD toward the board edge and SMD pads face INWARD!
   - Buttons, through-hole headers, and mounting holes placed clear of top-side arrays and board edges.
3. Place **ICs & bypass capacitors**:
   - Group each driver/MCU right behind or adjacent to its signal sinks (e.g. Left/Right display drivers directly below their respective half-matrices; MCU centered between them).
   - Keep crystal + load caps tight to `OSC_IN`/`OSC_OUT`, decoupling caps tight to `VDD`/`GND` pins, and pull-ups near their buses.
4. Persist locked mechanical coordinates, board outline, and stackup into `design_lock.json`.

## 3. Hybrid Routing Strategy & `ULTRA_FAST` 4-Layer Workaround

### 3.1 Pre-Route Deterministic Arrays
For regular matrices (e.g. 32×8 LED matrix):
- Read exact pad `(x, y)` via `getAllPinsByPrimitiveId`.
- Route straight horizontal rows on L1 (`width: 8`, `primitiveLock: true`) + outer fanout vias (`12mil` hole / `24mil` dia — matches EasyEDA Pro default DRC `viaInnerdiameterMin = 0.30mm`, `viaOuterdiameterMin = 0.50mm`).
- Drop 1 short vertical stub + `12/24mil` via per LED anode into the inter-row gap (verify `>= 10mil` clearance to both adjacent pads), then connect all column vias with a straight vertical trace on L4 (`layer: 2`, `width: 8`, `primitiveLock: true`).

### 3.2 `ULTRA_FAST` Autorouter 4-Layer Layer-Swap Workaround (CRITICAL)
In EasyEDA Pro v4.1.x, when layers `15` (`INNER_1`) and `16` (`INNER_2`) are active `SIGNAL` layers, `ULTRA_FAST` may route signal tracks onto `15`/`16` and mis-map Bottom-layer tracks onto layer `16` (disconnecting layer `2` SMD pads).

**Proven Clean Procedure for 4-Layer Boards (`L1 Signal / In1 GND / In2 Power / L4 Signal`)**:
1. Before calling `startAutoRouting`, ensure layers `15` and `16` have zero pours/tracks and call `await eda.pcb_Layer.setTheNumberOfCopperLayers(2)`.
2. Run `startAutoRouting` strictly on `layers: [{ id: 1, dir: 'H' }, { id: 2, dir: 'V' }]` with:
   - `optimization: EPCB_AutoRoutingOptimization.ULTRA_FAST`
   - `existingPrimitiveMode: EPCB_AutoRoutingExistingPrimitiveMode.KEEP` (preserves locked pre-routed arrays and locked ECO tracks!)
   - **Fine-pitch rule**: Do NOT force oversized `14–20 mil` power trace classes onto nets touching `0.5 mm`-pitch IC or USB-C pads; let `auto-cal` neck down cleanly (`5/7.5/10 mil` tiers) to avoid `Safe Spacing` violations.
3. Poll `getAutoJobStatus(jobId)` until `state === 'completed'`.
4. Immediately restore 4 copper layers:
   - `await eda.pcb_Layer.setTheNumberOfCopperLayers(4)`
   - `modifyLayer(15, { name: 'GND', type: 'SIGNAL' })` & `modifyLayer(16, { name: '5V', type: 'SIGNAL' })`
   - Create full solid inner copper pours (`In1_GND` on `15`, `In2_5V` on `16`, inset `0.5 mm`) and call `await eda.pcb_PrimitivePour.rebuildAllCopperRegions()`.
   - Verify `byLayer` shows `0` signal tracks on layers `15` and `16`!

### 3.3 Clearance-Verified Inner-Plane Stitching & Slot Clearance Cleanup
- **USB-C / Mounting Slot Clearance**: Check `checkDetailed()` for `Safe Spacing` against `Slot Region` (often caused by a redundant L1 `GND` bridge between two through-hole USB-C shield legs that are already tied through `In1_GND`). Delete that redundant bridge and rebuild pours.
- **Disconnected Power/GND Islands**: If any `GND` or `5V` island remains disconnected (`getRatlines()`), walk that exact island (`track.getEntireTrack()`) and scan for a `12/24mil` via position with `>= 23 mil` distance from every other-net track, via, and pad on BOTH L1 and L4. Drop the via (or short clear stub + via) and rebuild pours so the island stitches straight into `In1_GND` / `In2_5V` with **0 spacing violations**.

## 4. Turnkey Declarative PCB Pipeline (Phase 4 Scripts)

Avoid hand-writing fragile PCB API boilerplate; chain the bundled scripts in order:
1. **Board Outline, Stackup & Mounting Holes**:
   ```powershell
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/create_pcb_outline.js --config-var __BOARD_SPEC__ --config-file design_spec.json
   ```
2. **Collision-Free Placement Plan & Lock-Safe Execution** (after `importChanges`):
   ```powershell
   python scripts/eda_skill.py pcb-place --spec design_spec.json --plans sch_plans/*_plan.json --out pcb_placement_plan.json --preview-svg pcb_plan.svg
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/apply_pcb_placement.js --config-var __PCB_PLACE__ --config-file pcb_placement_plan.json
   ```
3. **Edge-Connector Orientation & Silkscreen DFM Gate**:
   ```powershell
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/pcb_silk_and_orient.js --config-var __SILK_CFG__ --config-json '{"autoFix":true}' --save-value pcb_silk_orient.json
   ```
4. **Critical-Net Pre-Route + Clean 2L/4L `ULTRA_FAST` Autorouting + Real Copper Pours**:
   ```powershell
   # Optional: pre-route critical crystal/decoupling/power traces with locked 45-deg copper before KEEP autoroute
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/pcb_route_critical_nets.js --config-var __CRIT_ROUTES__ --config-file crit_routes.json
   # Auto-route (handles 2L drop -> route -> 4L restore + inset pours, or 2L Top/Bottom GND pours)
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/pcb_autoroute_clean.js --config-var __ROUTE_CFG__ --config-json '{"targetLayers":4,"in1Net":"GND","in2Net":"5V"}'
   # Universal 2L/4L real solid copper pour builder with optional RF antenna keepout exclusion
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/pcb_pour_planes.js --config-var __POUR_CFG__ --config-json '{"layers":4,"in1Net":"GND","in2Net":"5V","outerGndPour":true}'
   ```
   If disconnected power/GND islands remain, run `scripts/eda/pcb_stitch_islands.js`; for residual degenerate stubs or `Slot Region` redundant outer bridges, run `scripts/eda/pcb_clean_drc.js`.
5. **Pre-Export Copper SI/PI, Real Pour & Connectivity, PDN Thermal, Rules & DRC Gate**:
   ```powershell
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/pcb_thermal_and_keepout.js --config-var __THERMAL_RF_CFG__ --config-file thermal_rf.json
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/pcb_add_testpoints.js --config-var __TP_CFG__ --config-json '{"nets":["3V3","5V","GND","NRST","SWDIO","SWCLK"]}'
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/audit_pcb_rules.js --save-value pcb_rules_audit.json
   python scripts/eda_skill.py invoke run --session <SID> --script scripts/eda/snapshot_pcb.js --save-value pcb_snapshot.json
   python scripts/eda_skill.py pcb-route --snapshot pcb_snapshot.json --spec design_spec.json
   python scripts/eda_skill.py pcb-pour --snapshot pcb_snapshot.json --spec design_spec.json --out-md PCB_POUR_CONN_AUDIT.md
   python scripts/eda_skill.py pcb-pdn audit --spec design_spec.json --snapshot pcb_snapshot.json
   ```
6. **One-Shot Manufacturing Sign-Off & Handover Bundle** (after `export_fab_bundle.js`):
   ```powershell
   python scripts/eda_skill.py pcb-signoff --spec design_spec.json --gerber outputs/V1_Gerber.zip --bom outputs/V1_BOM.csv --pnp outputs/V1_PickAndPlace.csv --net outputs/V1_NET.net --snapshot pcb_snapshot.json --out-dir pcb_signoff/
   ```

## 5. DRC Zeroing, Visual Audit & Manufacturing Export

1. **DRC Gate**: Both `await eda.pcb_Drc.check(true, false, false) === true` AND `(await eda.pcb_Drc.checkDetailed()).totalCount === 0`.
2. **Visual Audit**: Call `zoomToBoardOutline()` + `getCurrentRenderedAreaImage()`, save `pcb_final.png`, and visually inspect it with `read_file`.
3. **Export Suite** (save via `SYS_FileSystem.saveFileToFileSystem` in CLI sessions or return Base64 via `FileReader.readAsDataURL` and decode on disk):
   - **Gerber**: `pcb_ManufactureData.getGerberFile('<Name>_Gerber')` -> `.zip`
   - `pcb_ManufactureData.getBomFile('<Name>_BOM', 'xlsx')` and `'csv'` provide BOM exports. Use [the bundle exporter](../scripts/eda/export_fab_bundle.js) to decode UTF-16 or UTF-8 CSV before [offline handoff checks](./12-release.md).
   - **Pick-and-Place**: `pcb_ManufactureData.getPickAndPlaceFile('<Name>_PickAndPlace', 'xlsx', 'mm')` + `'csv'`
   - Request `pcb_ManufactureData.getPcbOrderUrl()` only if the user asks for an order link. Opening a page or submitting an order needs explicit authorization.
4. **Automated DFM Audit**: Run `../scripts/gerber_dfm_audit.py` on the exported Gerber ZIP, BOM CSV, and PnP CSV. Confirm `PASS` before closing out.
