# Phase 4 & 5: 2/4-Layer PCB Layout, Routing, DRC Zeroing & Fab Export

## 1. Units, Stackup & Board Outline

- EasyEDA Pro PCB API coordinates are in **mil** (`1 mm = 39.37007874 mil`). Use helper `mm(v) = Math.round(v * 39.37007874 * 100) / 100`.
- For existing boards preserve the original outline, stackup and locks. Work on a [complete project copy](./23-jlceda-layout.md). For file projects keep the `.eprj3` index with `sch/`, `pcb/`, `panel/` and the other project files.
- Only initialize an empty outline. [create_pcb_outline.js](../scripts/eda/create_pcb_outline.js) writes and saves a closed path on layer 11. Supply `width_mm`, `height_mm`, `copper_layers`, the origin and any mounting holes explicitly. Positive `corner_radius_mm` produces straight chamfers. Check the actual contour and non-plated drills.
- Existing layer-11 lines block initialization. Existing polylines also block it by default. Only an intentional `replaceExisting: true` on a reviewed copy permits replacing old polylines. Check cutouts and existing holes separately before any such operation.
- Example four-layer stackup for a new design, subject to the actual board rules
    - `1` (`Top Layer`): Signal
    - `15` (`INNER_1`): Named `GND`, solid copper pour (`In1_GND`, net `'GND'`, inset `0.5 mm` from board edge)
    - `16` (`INNER_2`): Named `5V` (or `3V3`), solid copper pour (`In2_5V`, net `'5V'`, inset `0.5 mm` from board edge)
    - `2` (`Bottom Layer`): Signal

## 2. Mechanical-First Placement & Pad Orientation Verification

1. Verify the board's linked schematic and review the import preview before updating the PCB. For existing boards compare Unique IDs and affected nets using the [ECO workflow](./08-eco-verification.md).
2. Place **mechanically constrained components** first:
   - Display/LED matrices centered on Top (`layer: 1`). Rotate 0402 matrix LEDs (`rotation: 90` vertical) when rows run horizontally on L1 and columns run vertically on L4 — so horizontal Cathode traces never cross Anode pads!
   - Edge connectors (USB-C, DC jack) flush to target board edge. **Always inspect actual pad coordinates** via `PCB_PrimitiveComponent.getAllPinsByPrimitiveId()` right after placing to verify the mating opening faces OUTWARD toward the board edge and SMD pads face INWARD!
   - Buttons, through-hole headers, and mounting holes placed clear of top-side arrays and board edges.
3. Place **ICs & bypass capacitors**:
   - Group each driver/MCU right behind or adjacent to its signal sinks (e.g. Left/Right display drivers directly below their respective half-matrices; MCU centered between them).
   - Keep crystal + load caps tight to `OSC_IN`/`OSC_OUT`, decoupling caps tight to `VDD`/`GND` pins, and pull-ups near their buses.
4. Persist locked mechanical coordinates, board outline, and stackup into `design_lock.json`.

## 3. Critical routes and native autorouting

### 3.1 Pre-Route Deterministic Arrays
For regular matrices (e.g. 32×8 LED matrix):
- Read exact pad `(x, y)` via `getAllPinsByPrimitiveId`.
- Route straight horizontal rows on L1 (`width: 8`, `primitiveLock: true`) + outer fanout vias (`12mil` hole / `24mil` dia — matches EasyEDA Pro default DRC `viaInnerdiameterMin = 0.30mm`, `viaOuterdiameterMin = 0.50mm`).
- Drop 1 short vertical stub + `12/24mil` via per LED anode into the inter-row gap (verify `>= 10mil` clearance to both adjacent pads), then connect all column vias with a straight vertical trace on L4 (`layer: 2`, `width: 8`, `primitiveLock: true`).

### 3.2 Preview native routing in the existing stack

On the working copy, lock critical copper. Use `mode: "native"` with `dryRun: true` as in section 4. The wrapper's `--dry-run` only prints a proposed invocation. The script preview reads the active board, layer IDs, network scope and initial ratline count. Check `projectId`, `pcbUuid`, `stack`, `props` and `before`. Set `targetLayers` to the existing copper count and `routeLayers` to allowed layer IDs. Limit work with `nets` or `ignoreNets` where useful.

After review, include the verified IDs in the config and set `dryRun` to `false` on that copy. Native routing keeps existing copper, rebuilds existing pours when present and saves on successful routing. Design any new planes separately. Check fine-pitch neck-downs, current capacity, actual signal layers and return paths. If a track lands on an unintended layer, stop and inspect the copy. Do not change the stack or clear inner copper to retry.

Check `result.failedNets`, `complete`, `ratlinesRemaining` and detailed DRC. A scoped run can return `ok: true` with work still outstanding. Save, reopen and [capture the board](./23-jlceda-layout.md) before comparing candidates.

### 3.3 Clearance-Verified Inner-Plane Stitching & Slot Clearance Cleanup
- For a USB-C slot violation, inspect the exact track and shield connection. Only remove a redundant bridge after confirming an alternate return path and permission to change that copper. Rebuild pours and repeat connectivity and DRC checks.
- For disconnected islands, locate the actual ratline endpoints. Preview stitching with `__STITCH_CFG__.dryRun = true` and check the proposed drill, pad, stub and plane connection against rules on every layer.

## 4. Turnkey Declarative PCB Pipeline (Phase 4 Scripts)

Use the matching stages on a verified copy. Set `$sid` from `invoke preflight --json` and verify the active PCB first. Skip step 1 on existing boards. List each sheet explicitly in PowerShell.
1. **New board only**. Prepare `outline.json` with the reviewed dimensions and layer count from section 1. See the [sample file](../examples/pulselab/outline.json).
   ```powershell
   python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/create_pcb_outline.js --config-var __BOARD_SPEC__ --config-file outline.json
   ```
2. **Placement after reviewed import**. Check the SVG, then set `dryRun: true` in the placement file. Inspect `proposed`, `missing` and `conflicts` before changing it to `false` to apply.
   ```powershell
   python scripts/eda_skill.py pcb-place --spec design_spec.json --plans sch_plans/P1_plan.json --out pcb_placement_plan.json --preview-svg pcb_plan.svg
   python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/apply_pcb_placement.js --config-var __PCB_PLACE__ --config-file pcb_placement_plan.json
   ```
3. **Edge-Connector Orientation & Silkscreen DFM Gate**:
   ```powershell
   python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/pcb_silk_and_orient.js --save-value pcb_silk_orient.json
   ```
4. **Native route preview**. For this four-layer example, the outer layers have IDs 1 and 2. Use the actual count and allowed layers. Plan any critical traces first with `pcb_route_critical_nets.js` and a reviewed `__CRIT_ROUTES__` file. Follow section 3.2 to apply.
   ```powershell
   python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/pcb_autoroute_clean.js --config-var __ROUTE_CFG__ --config-json '{"mode":"native","targetLayers":4,"routeLayers":[1,2],"dryRun":true}' --save-value route-preview.json
   ```
   Review plane shapes and antenna keepouts in the editor. `pcb_pour_planes.js` can replace existing pours on target layers. Keep it separate from routing and inspection.
5. **Pre-Export Copper SI/PI, Real Pour & Connectivity, PDN Thermal, Rules & DRC Gate**:
   ```powershell
   # Review test points, thermal vias and keepouts before the final routing pass.
   python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/audit_pcb_rules.js --save-value pcb_rules_audit.json
   python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/snapshot_pcb.js --save-value pcb_snapshot.json
   python scripts/eda_skill.py pcb-route --snapshot pcb_snapshot.json --spec design_spec.json
   python scripts/eda_skill.py pcb-pour --snapshot pcb_snapshot.json --spec design_spec.json --out-md PCB_POUR_CONN_AUDIT.md
   python scripts/eda_skill.py pcb-pdn audit --spec design_spec.json --snapshot pcb_snapshot.json
   ```
6. **One-Shot Manufacturing Sign-Off & Handover Bundle** (after `export_fab_bundle.js`):
   ```powershell
   python scripts/eda_skill.py pcb-signoff --spec design_spec.json --gerber outputs/V1_Gerber.zip --bom outputs/V1_BOM.csv --pnp outputs/V1_PickAndPlace.csv --net outputs/V1_NET.net --snapshot pcb_snapshot.json --out-dir pcb_signoff/
   ```

## 5. DRC Zeroing, Visual Audit & Manufacturing Export

1. **DRC and connectivity**. Confirm `pcb_Drc.check(true, false, false)` passes, `checkDetailed()` reports a passed state with zero failures and violations, and all ratline pages total zero. Missing or stale results require investigation.
2. **Visual audit**. Inspect the rendered PCB image from the [bundle exporter](../scripts/eda/export_fab_bundle.js). If missing, capture the correct tab manually. Review both sides and the manufacturing layers at full resolution.
3. **Export Suite** (save via `SYS_FileSystem.saveFileToFileSystem` in CLI sessions or return Base64 via `FileReader.readAsDataURL` and decode on disk):
   - **Gerber**: `pcb_ManufactureData.getGerberFile('<Name>_Gerber')` -> `.zip`
   - `pcb_ManufactureData.getBomFile('<Name>_BOM', 'xlsx')` and `'csv'` provide BOM exports. Use [the bundle exporter](../scripts/eda/export_fab_bundle.js) to decode UTF-16 or UTF-8 CSV before [offline handoff checks](./12-release.md).
   - **Pick-and-Place**: `pcb_ManufactureData.getPickAndPlaceFile('<Name>_PickAndPlace', 'xlsx', 'mm')` + `'csv'`
   - Request `pcb_ManufactureData.getPcbOrderUrl()` only if the user asks for an order link. Opening a page or submitting an order needs explicit authorization.
4. **Automated DFM Audit**: Run `../scripts/gerber_dfm_audit.py` on the exported Gerber ZIP, BOM CSV, and PnP CSV. Confirm `PASS` before closing out.
