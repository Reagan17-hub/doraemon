# Changelog

All notable changes to **`eda-concept-to-fab`** (`Reagan17-hub/doraemon`) are documented here.

## [Unreleased]

### ViaLab four-layer design and return paths

- Add [ViaLab Rev A](./examples/vialab/README.md), a native JLCEDA Pro design with schematic, PCB, assembly exports and five measured controls. Both the accepted and rejected positions pass the editor's DRC and ratline checks.
- Use [`return-via`](./references/30-return-vias.md) to replay both experiments offline, draw a new local copy, check saved geometry against two reference layers, drills and IPC-D-356A, or preview and trial explicit GND via moves. The offline viewer shows each transition on either plane.
- Extend `gerber-diff --jlceda-reexport` to compare both positive inner layers and the auxiliary footprint layer on the tested four-layer export. Document the [AI-assisted design methods and their limits](./references/22-ai-pcb.md).

### Six-layer JLCEDA placement and manufacturing checks

- Compare placed devices with schematic instances and embedded footprints in local v4 projects using `eprj3 inspect --placements`. Add `--netlist` to cross-check pin membership against an independent Protel 2.0 export.
- Read board outlines consistently across snapshots, routing and copper pours. Count assembly fiducials by face and reject missing outline evidence.
- Add the [ORBIT / 60 LAB Rev.C example](./examples/orbit60-lab/README.md) with a native project, independent netlist and [multilayer verification guide](./references/29-multilayer-delivery.md). The companion hardware branch includes the firmware, mechanical files, manufacturing data and offline checks.

## [v10.48.0] - 2026-12-27

### Series resistor placement, branches and width repairs

- Added [SeriesLab](./references/28-series-trials.md) and `series-trial`. Build six two-layer controls on copies in JLCEDA Pro or compare the included native readbacks offline. The example separates source and receiver lengths even when the total remains 18.75028 mm.
- Trace an explicit route through named pads, distinguish inline contacts from branches, measure continuous and cumulative width excursions and locate the offending coordinates in an offline HTML report. Cross-check supported JLCEDA IPC-D-356A records against the full snapshot.
- Screen multiple signal paths against the same saved candidate. The two partial successes in SeriesLab give no match until one physical layout satisfies both sets of limits.
- Screen authorised resistor translations or widen one bounded top-layer segment. Save only on independent copies. Verify the reopened native lines, placement, ground, artwork, DRC and ratlines before choosing an output. A real automatic merge reverted on reopen. The verified straight-line replacement preserves both endpoints and shortens the out-of-window interval from 3.048 mm to zero.
- Share two-lead planning and export checks with LoopLab. Distinguish single-step floating-point coordinate drift from actual copper changes, reject unmodelled group metadata for SeriesLab edits and preserve previous successful reopen records.

## [v10.47.0] - 2026-12-27

### Bypass capacitor placement and save verification

- Added [LoopLab](./references/27-bypass-trials.md) and `bypass-trial`. Rebuild a five-part schematic and a two-layer PCB in a copy of an empty JLCEDA Pro project. Compare five saved layouts offline, including two with identical pad gaps but different supply routes.
- Check the declared power and ground pins against a schematic netlist. Screen both local leads, footprint and trace clearance, reference copper and approved capacitor translations. Show the selected paths, rejected sites and original geometry in an interactive HTML report.
- Trial at most two alternatives on independent project copies. Reopen, verify the native records and exported layers, then keep a qualifying copy, retain the original or reject all. An actual top legend clearance failure now exercises fallback to the next candidate.
- Added `layout-compare reopen` and five paired save experiments. Locate missing or added spans by net, layer, width and lock. Distinguish segmentation changes from a gap in the copper.
- Added `gerber-diff --jlceda-reexport` for two exports from a saved Pro 4.1.126 board. Compare complete ordered plotting commands with selected apertures resolved. Record raw hashes separately and flag additional or missing data.
- Measured actual text strokes and connected mark heights in top silkscreen artwork. Add `--print-profile` to inspect each mark, or rebuild the larger typography with `demo --large-type` and check every export during the trial.
- Match axis-aligned top SMD rectangles using the observed 4.1.126 coordinate and dimension rounding when unambiguous. Continue checking plated holes and trace geometry independently.

## [v10.46.0] - 2026-12-27

### Differential routing and neighbour checks

- Added [PairLab](./references/26-pair-trials.md) and `pair-trial` for declared differential pairs in two-layer JLCEDA Pro projects. Measure endpoint and local mismatch, projected parallel coverage, pad exits, other-net spacing and reference copper. Review evidence offline in an interactive HTML report.
- Check optional per-neighbour parallel run and total limits. On two native boards with equal lengths and the same closest clearance, the measured overlap was 2.032 mm versus 6.858 mm. A separate control splits 4.318 mm over two shorter intervals.
- Screen up to 16 launch lengths. Try at most two symmetric fan-ins in isolated copies, recheck native pair polarity, reopen, inspect the manufacturing layers and verify the selected project against the source files. Keep an already eligible input unchanged.
- Verify a restricted four-spoke thermal connection for rectangular plated ground pads. Protect pad-pair groups and reject unsupported ultra-fast routing options in the scoped synchronous bridge.
- Bind the exercise inputs to the active teaching copy before creating the schematic, outline or placement. Report pair spacing and neighbour clearance separately on the command line.

## [v10.45.0] - 2026-12-26

### Added

- Added `plane-trial` for registered L1 signal and L2 reference coverage on supported JLCEDA Pro file projects. Inspect actual fill, Gerber rims, thermal spokes and plated holes. Report centre gaps, whole-width margin and through-hole endpoints separately.
- Added offline board and bend reviews with searchable pad pairs, shared warning locations, explicit unresolved paths, matching coordinates and print views. Mixed trace widths are read per segment.
- Trial up to two equal-length bend positions on independent local copies. Recheck DRC and ratlines, save, reopen, compare native records and bottom copper, then replay the decision offline.
- Added [a worked JLCEDA lesson](./references/25-reference-planes.md) and five paired examples. In the controlled notch case the 12.5741 mm FOUT path cleared a 1.9812 mm gap. A separate shared power detour removed five alerts but lengthened each affected path by 1.3323 mm and was declined.
- Documented a separate top legend export with a verified mark plan, including the rejected variant that lost polarity markings.

## [v10.44.0] - 2026-12-26
### Pad paths and local routing trials

- Measure explicit copper paths, layer transitions and series legs. Screen for detours and same-layer crossings and compare two boards at the same zoom.
- Try a local shortcut in an isolated JLCEDA file project. Reopen successful edits, check the native trace inventory and protected records, enforce pin maps and limits, and replay the decision offline. Keep failed autosaves out of the result folder. View successful and rejected trial records side by side in an offline case report.
- Reproduce the PulseLab bypass trial and a rejected output shortcut using [the walkthrough](./references/24-trace-trials.md). Both rejected routes had zero ratlines and a real spacing violation.

## [v10.43.0] - 2026-12-26
### PCB candidates and verified JLCEDA workflows

- Translate AI-assisted design methods into functional requirements, pin-level constraints and explicit engineering trade-offs. Reproduce three PulseLab variants from real JLCEDA Pro snapshots with `layout-compare`. Inspect each rejection, the deciding metric and layer views offline.
- Read a native file-project index together with its companion documents. Preserve ZIP support. Reuse verified parts after a pre-wiring interruption and check source bindings, real pin positions and saved Unique IDs.
- Preview placements and scoped native routing on copies. Preserve the existing copper stack by default. Explicitly opt into rebuilding planes, board outlines or the legacy routing workaround. Verify native rectangular and rounded outlines and stop for a stack refresh when needed.
- Pin fabrication exports to one active PCB. Reject incomplete DRC evidence, unreliable ratline counts, missing required artifacts and inconsistent comparison data. Exercise the composed scripts, candidate decisions and recovery paths with offline regression tests.

## [v10.42.0] - 2026-12-26
### Transferable Lanqiao techniques

- Learn from 32 methods with 135 worked examples across the 49 indexed paper files. Each method identifies the relevant wording, explains the decision and supplies a way to test it.
- Use `lanqiao --tips` by number, concept, symptom or quantity. Combine selections and compare only matching examples in the offline viewer. Existing self-assessments remain compatible for an unchanged selection of papers.
- Check five portable C99 timing examples and trace LCD, GPIO I²C and SysTick behavior through the included references to the supplied BSP versions.

## [v10.41.0] - 2026-12-26
### Lanqiao embedded study and firmware checks

- Find 27 distinct practical variants and the 22 accompanying theory papers by edition, stage, session, group or topic. Each card names the source file and pages. Optionally compare local papers by SHA-256 without extracting the archive.
- Add a CT117E and CT117E-M4 wiring guide, a training sequence and 81 original practice prompts with worked checks. Export a standalone offline study page with self-assessment and portable progress.
- Trace STM32 firmware symptoms to the supplied manual editions. Exercise 16P2 conversion and 17P integration, control and rollover timing with optional host-side C99 tests.
- Replay 17P input samples, compare optional observations and report the first differing fields by time. Keep calibration, flow integration, configuration changes, duty ramps and sustained alarms distinct from board measurements.

## [v10.40.0] - 2026-12-20
### Board fit and reproducible enclosure revisions

- Read multi-line UTF-8 briefs with `--concept-file`. Keep board quantities, physical units, display resolution, copper layers and assembly faces separate. Report incomplete mounting patterns and unsupported functions in coverage.
- Respect excluded functions in the schematic and compiled netlist. Distinguish removing user buttons from removing all physical switches while keeping reset, boot and debug connections.
- Use `fit` or the offline mechanical workbench to measure centre distances, overlay a new outline, edit circular holes, reposition edge ports, print a calibrated template and exchange a source-bound `fit.json`.
- Apply `trial-draft --fit` to a private copy. Require explicit connector moves and opt-in relocation of other parts. Respect design locks, preserve manual files and verify unchanged schematic pages, netlist, BOM and SPICE.
- Separate drills from keepout circles. Read back the generated DXF units, outlines, rotated component envelopes and port labels. Keep hole sizes consistent across the PCB, enclosure and fixture previews.
- Replay kept trials against the original and surface two-component net distances in the revision report and review checklist. Keep the initial brief distinct from the revised dimensions and require new review and bench evidence.

## [v10.39.0] - 2026-12-19
### Reproducible engineering handoffs
- Use `handoff` to check a design, checklist, board roster and selected retests together. Generate a single data file with the editable design inputs and explicitly selected records. Keep operator firmware, filled worksheets and existing HTML outside it.
- Use `handoff --verify` to independently rebuild the project and compare generated files against the original inventory. Apply stricter receiving criteria or pin the handoff digest, original manifest and revision. Failed checks publish diagnostics only.
- Open the local report to filter review items and boards, compare before/after readings and see which criteria still need evidence. Separate collaboration, documented review, operator declarations and manufacturing approval.
- Find decided items with missing notes in the offline review checklist or use `review-ui --require-evidence`. Preserve the existing completion check for older reviews.
- Preserve recorded line endings on byte-equivalent regenerated deliverables to retain review and bench bindings across hosts. Accept UTF-8 BOM input in multi-sheet checks.

## [v10.38.0] - 2026-12-18
### Bench measurements and verified retests
- Open the offline worksheet from the project portal to enter readings, review units and I²C responses, import a test plan CSV and resume an in-progress retest. Export identified records for the current design revision.
- Use `bench-check` to verify measurements against the generated plan. Check a batch against a board roster, identify common issues and exclude duplicate, unidentified and wrong-revision records.
- Distinguish simulated, undeclared and operator-declared bench data. `--require-measured` requires a complete result and an explicit declaration for each record.
- Use `trial-retest` to compare measurements on the same physical board. Preserve the original records and publish a new copy only after independently checking it against the initial readings and the allowed scope. Recipients can replay the decision with `--verify` and apply stricter acceptance criteria.
- Rebuilds now account for changed worksheets, edited firmware and user source files across all draft repair paths. `trial-handoff` saves these separately and supports receipt verification and original replay with `draft-check`. Newly detected edits remain pending after acknowledgement of an older review.

## [v10.37.0] - 2026-12-17
### Schematic recovery and review
- Locate missing pages and endpoints with `draft-check --diagnose`. Restore only the requested losses in a private copy using the original file digests. Preserve other edits through explicit symbol-based replay. Locked, reassigned and unverified connections block recovery.
- Independently rebuild received designs with `draft-check --recheck`. Use `--original` to reproduce a saved repair and compare pages, connections, moves, generated files and review results with the receipt.
- Keep pending manual work visible in the candidate, subsequent rebuilds and handoff notes. Acknowledging reviewed files requires the matching intact draft and records the source digest.
- Carry the supplied hardware revision through generated reports. The bilingual offline design checklist now includes current findings and assumptions, local progress, filters, JSON import and Markdown export. `review-ui --record` checks the record against the design and lists remaining work.
- The engineering portal includes final reports and links each checked designator to its BOM rows. Search the entire list, display 100 rows per page and print the complete filtered selection.

## [v10.36.0] - 2026-12-14
### Beautified (Tapered Luminous Header Underlines, Live Telemetry Rev-Dot, Unified 9-Bay Hover Physics & Flowing Workflow Chevrons)
- **Studio Precision & Kinetic Polish (`scripts/jlc_workbench_bridge.py`)**: Added tapered `1.5px` luminous header divider accents (`.card-head::after`) shifting with active discipline color on `.composer-card` and emerald on `.queue-card`; upgraded `.card-meta` telemetry pills (`#char-count` / `#rev-badge`) with anodized specular rim depth plus a glowing emerald live dot inside `#rev-badge`; unified `.progress-wrap` hover elevation (`-1.5px` lift + bottom luminous hover hairline) with all 5 KPI cards and 3 In-EDA action tiles alongside a delicate bottom specular reflection on `.telemetry-bar`; added staggered left-to-right flowing chevron shimmer across `.empty-steps` arrows, specular hover glow on `.estart-btn` starter pills, and inner top rim depth on `.copy-mini` and `.sug-reply` (**7/7 workbench regression tests + `doctor --strict` + full `self_test.py` PASS**).

## [v10.35.0] - 2026-12-14
### Beautified (Mirrored Split-Pane Studio Lighting, CNC-Recessed Control Trays, 36px Focus-Rail Search Bar, Active Console Rail & Silkscreen CAD Coordinates)
- **Architectural Balance & Tactile Depth (`scripts/jlc_workbench_bridge.py`)**: Added a mirrored top-right emerald aurora wash on `.queue-card` balancing `.composer-card`'s top-left discipline glow; upgraded all 4 segmented trays (`.seg-group`, `.filter-pills`, `.queue-actions`, `.prio-group`) with CNC-recessed inset depth (calibrated for Blueprint Light); locked `.search-input` to an exact `36px` height with an expanding cyan-to-emerald bottom focus rail (`.search-wrap::after`); added an emerald left status rail and breathing LED pulse on `.console-toggle`; elevated `.chip.scope-match` and active `.tsw.active` theme swatches with tinted halos; and finished `.empty-state` with a metallic studio-gradient `.empty-title` plus whisper-subtle PCB silkscreen corner markers (`ORIGIN · 0,0` / `JLCEDA · READY`) (**workbench regression suite + `doctor --strict` + full `self_test.py` PASS**).

## [v10.34.0] - 2026-12-14
### Offline draft recovery
- Added `trial-draft` to restore exports on a private copy, replay verified schematic and placement edits, rebuild and independently check the saved files. Its offline review page shows decisions, conflicts, evidence and pending checks. User firmware and bench readings are set aside for review.
- Added `draft-check` and a versioned SHA-256 inventory of design files, exports, previews, reports and handoff files. Older reviews retain their narrower scope. Coverage and project audits report inventory drift.
- Pipeline rebuilds retain board quantity, required network pin counts and strict review settings. Use `--require-net` to add or tighten pin-count checks.
- Reuse prior coordinates only when the original preview and the entire restored placement match their recorded digests. `draft-check --trial` checks the received candidate, reports, bench log and separately preserved files.
- Count recovery of a missing specified function in schematic trials. Honor explicit single-side assembly, use the specified crystal frequency in sheet titles, and flag older inconsistent labels and face assignments for review.

## [v10.33.0] - 2026-12-14
### Offline assembly handoff
- Added `trial-release`. It snapshots inputs, checks the board exports, reads back converted parts and placements, and reruns the offline audits on the actual ZIP before keeping a candidate. The local review page can compare a received file to the original archive digest.
- Added `gate --fab-bundle` and `--write-json`, explicit DRC and ratline evidence, snapshot-to-placement checks, and Protel supplier-part comparisons. Manufacturing conversion requires explicit placement sides and rotations.
- Compare two bound ZIPs by reference using `release compare` or review `trial-release --baseline` in the browser. Part, footprint, comment, side, position and rotation deltas are separate from changes to the Gerber archive.
- Bound gated releases to one audited assembly set. Added recipient-side `--recheck`, `--gate-json` and `--expected-sha256`. Legacy archives remain readable as inventories. Old gate summaries need a fresh review for a bound release.
- Checked individual 2/4/6-layer exports and CSV records in `fab-audit`. PCB sign-off includes the reviewed Gerber and reports omitted checks. Failed sign-off keeps diagnostics. Choose fresh output directories for sign-off and JLC conversion.
- Replaced all-pairs placement scans with a same-side spatial grid. Duplicate positions are counted together and reported collisions keep their original order.
- Reject conflicting supplier columns before conversion or stock lookup. Stock checks now infer missing quantities from grouped designators and combine repeated part numbers before assessing shortages. The JSON report retains the input row count in `sourceRows` and lists one item per part number.

## [v10.32.0] - 2026-12-14
### Verified handoff repair
- Added `trial-handoff` with before/after evidence, a local change preview, and an independently rechecked draft. Failed candidates are discarded. Source files, custom code and bench readings remain in place.
- Reconcile generated drawings, cable tables, bus addresses, bench plans and firmware with the editable design. Surface unresolved items in JSON, reports and the portal. Enforce them with `--require-handoff`.
- Preserve port letters in STM32 smoke tests and select a compatible PlatformIO target. Verify locked connector poses, board outline and mounting holes during coverage and replay. Record raw and normalized netlist hashes separately.
- Match ESP32-S3-WROOM-1-N16R8 flash, partition and PSRAM settings to the module. Flag unmatched variants before generating a substitute design.

## [v10.31.0] - 2026-12-13
### Beautified (Discipline-Tinted Editor Header Rail, Calibrated Inner Dial Progress Gauge, CAD Crosshair Empty-State Stage & Blueprint Light Elevation Polish)
- **Avionics & Drafting Precision (`scripts/jlc_workbench_bridge.py`)**: Added a dynamic `2px` discipline-colored top rail and subtle ambient header wash to `.editor-bar` that shifts live across `SCH` / `PCB` / `ECO` / `BOM`; upgraded `.prog-ring` with an inner dashed calibration dial (`r=11.2`) and higher-contrast segmented tick track; added bottom hover accent rails and colored icon halos to all 5 KPI cards; added a top-edge status hairline (`::after`) to populated `.sug-item` cards; added centered CAD coordinate crosshair axes and a counter-rotating dashed outer calibration ring (`.empty-orbit`) in `.empty-state`; upgraded `<kbd>` keycaps to tactile 3D specular caps, added an emerald rim glow on connected `.status-pill.ok`, and refined `净白图纸` (Blueprint Light) card/tray depth (**171 Python tools / 171 CLI subcommands / 45 JS scripts / 7/7 workbench regression tests + full self-test PASS**).

## [v10.30.0] - 2026-12-13
### Beautified (Twin Topbar Gradient Light Rails, Machined Console Bar Module, Exact 36px Target/Priority Row & Dual-Orbit CAD Alignment Reticle)
- **Studio Craft Milestone (`scripts/jlc_workbench_bridge.py`)**: Framed `.topbar` between twin horizontal cyan-to-emerald luminous gradient rails (top + bottom), upgraded `.console-toggle` into a recessed machined status-bar module with subtle hover surface elevation, locked `.target-input` (with machined inset shadow) and `.prio-group` (`28px` internal pills) to an exact `36px` matching height, and added an outer `106×106px` concentric CAD orbit ring framing the `88×88px` rotating reticle in `.empty-state` (**171 Python tools / 171 CLI subcommands / 45 JS scripts / 7/7 workbench regression tests + full self-test PASS**).

## [v10.29.0] - 2026-12-13
### Beautified (Swiss-Grid 38px Split-Pane Baseline Unity, Typographic `Aa` Font Pill, Machined Search Inset & Live Empty-State Kicker LED)
- **Cross-Column Architectural Alignment (`scripts/jlc_workbench_bridge.py`)**: Unified `.seg-group`, `.filter-pills`, and `.queue-actions` onto an exact `38px` height (`29px` inner controls, `0.0px` top AND bottom delta across the split pane), upgraded `#btn-font` with a crisp monospace `Aa` typographic badge (`Aa 标准` / `Aa 大字`), added subtle machined inset depth on `.search-input` (with dedicated Light-theme shadow calibration), and embedded a live pulsing emerald micro-LED inside the `.empty-kicker` pill (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.28.0] - 2026-12-13
### Workbench performance and reliability
- Search the full queue before paging. Batch incoming events into one render per frame, reuse visible cards and keep priority badges and counters in sync after edits and deletions.
- Reuse serialized suggestion rows and snapshots, compress JSON on demand and stream single CLI changes. Slow clients recover from a fresh snapshot. Failed writes leave the published queue unchanged.

## [v10.27.0] - 2026-12-13
### Beautified (Zero-Offset 36px Right Toolbar Trays, Context-Matched Quick Chips, Brand RX Pulse Ring & Rim-Framed ID Badges)
- **Sub-Pixel Toolbar & Live Activity Polish (`scripts/jlc_workbench_bridge.py`)**: Locked `.filter-pills` and `.queue-actions` onto exact `36px` matching heights (`0.0px` vertical step, `27px` internal controls); added dynamic `.scope-match` highlighting on quick-prompt chips so presets matching the active discipline (`SCH` / `PCB` / `ECO` / `BOM`) gently illuminate automatically; added a 420ms `.rx-pulse` glow ring on `.brand-icon` whenever live SSE deltas arrive; added hover aura on `.theme-dock` and crisp `1px` border rims on card `.badge.id` tags (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.26.0] - 2026-12-13
### Beautified (Recessed Queue Action Tray, 3-3-3 Empty-State Symmetry, Anodized Composer Footer & Sync Spin Feedback)
- **Full-Row Toolbar & Empty-State Symmetry (`scripts/jlc_workbench_bridge.py`)**: Enclosed `.queue-actions` (`导出 MD` / `清已办` / `↻`) inside a matching recessed `36px` toolbar tray flush with `.filter-pills` and `.seg-group`; expanded the empty-state quick-fill starters into a discipline-colored trio (`PCB 差分等长` violet, `4L 分割铺铜` cyan, `BOM 现货换料` emerald) creating balanced 3-3-3 symmetry across workflow steps, starters, and engine capability pills; added subtle anodized specular sheen on `.editor-foot` and smooth `360°` spin feedback when triggering sync or queue refresh (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.25.0] - 2026-12-13
### Beautified (Symmetrical Recessed Filter Tray, Luminous Progress Pod Hairline, Active Rotating Settings Gear & Interactive Hero Chip)
- **Split-Pane Architectural Symmetry (`scripts/jlc_workbench_bridge.py`)**: Enclosed `.filter-pills` (`全部` / `待处理` / `已应用` / `已驳回`) inside a matching recessed segmented tray mirroring `.seg-group` on the left panel; added a `2px` cyan-to-emerald luminous top hairline and ring ambient glow to the `Agent 进度` pod so all 9 `60px` telemetry bays share identical industrial-design DNA; added active accent highlight + `45°` smooth gear rotation on `#btn-settings` when the settings drawer is open (resetting cleanly on `Esc`), hover illumination on `.queue-card`, and click-to-focus interactive glow on the empty-state PCB chip emblem (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.24.0] - 2026-12-13
### Beautified (Discipline-Unified Focus Glow, Matched Twin Header Emblems, Framed Kicker Pill & Live Delta Pulse Badge)
- **Cohesive Visual Unity (`scripts/jlc_workbench_bridge.py`)**: Unified `.title-ico` framing across both main panels with matching tinted `1px` borders, synchronized `.target-input` focus ring & crosshair icon with the active discipline color (`--scope-c`), framed the empty-state coordinate kicker (`SCH · PCB · ECO · BOM · SSE Δ-SYNC`) as a crisp micro-pill alongside a breathing Pin-1 LED inside the empty-state IC emblem, tinted the `导出 MD` / `清已办` action icons, added hover highlights on `.espec` capability pills, and added a 650ms emerald `.delta-flash` pulse on `#rev-badge` whenever real `O(1)` DOM delta updates arrive (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.23.0] - 2026-12-13
### Beautified (Dynamic Discipline Blueprint Watermark, Live SSE Oscilloscope Wave, Telemetry Specular Ribbon & 4-Way PCB Empty Emblem)
- **Live Hardware Visuals (`scripts/jlc_workbench_bridge.py`)**: Embedded a whisper-subtle dynamic vector blueprint watermark (`82×82px`) inside `.editor-canvas` that morphs seamlessly across `原理图 SCH` (waveform), `PCB 布线` (IC traces), `锁约束 ECO` (precision lock), and `BOM 换料` (3D component cube) in the active discipline color; added a live animated `20×11px` oscilloscope heartbeat wave inside the `SSE Δ实时` status pill; added a luminous top specular ribbon across `.telemetry-bar`, 4-way vertical+horizontal PCB trace vias around the empty-state chip emblem, and glowing left status-rail hover illumination on queue cards (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.22.0] - 2026-12-13
### Beautified (Calibrated KPI Units, Rotating Project-Sync Icon, Symmetrical Priority Dots & Editorial Empty-State Accent Bar)
- **Calibrated Instrument Details (`scripts/jlc_workbench_bridge.py`)**: Added calibrated Chinese hardware units beside all 5 KPI values (`页` / `颗` / `块` / `条` / `项`, subtly dimmed in standby `-` state), added a subtle rotating sync icon inside the clickable topbar project capsule, unified all 3 priority segmented buttons (`普通` / `P1 高优` / `P0 紧急`) with matching color dots, added launch micro-motion on the primary CTA send icon and accent highlight on the search magnifying glass when focused, and added a glowing `46px` cyan-to-emerald editorial divider bar beneath the empty-state heading (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.21.0] - 2026-12-13
### Beautified (6th Titanium Graphite Theme, 45° PCB Trace Vector Backdrop, Color-Coded Discipline Icons & Empty-State Engine Telemetry Strip)
- **Flagship Hardware Aesthetics (`scripts/jlc_workbench_bridge.py`)**: Added **钛金岩灰 (`titanium` — Neutral Matte Space-Gray + Precision Mint)** as the 6th curated studio theme in `.theme-dock`; embedded a whisper-subtle fixed 45° PCB copper-trace & via vector SVG backdrop behind the cockpit; color-coded all 4 discipline tab icons (`原理图 SCH` cyan, `PCB 布线` violet, `锁约束 ECO` amber, `BOM 换料` emerald) even in inactive states for instant scannability; upgraded the primary CTA with a 3-stop luminous gradient; and anchored the right empty state with a 3-pill engine telemetry strip (`TCP_NODELAY` / `SSE Δ 增量推送` / `O(1) 局部渲染`) (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.20.0] - 2026-12-13
### Beautified (Studio Milestone Edition — Structured Card Footer Rail, Dual-End Studio Lighting, Gradient Agent Reply & Tactile Press Physics)
- **Studio Milestone Finish (`scripts/jlc_workbench_bridge.py`)**: Upgraded populated queue cards with a dashed `.sug-foot` telemetry footer bar pairing the clock timestamp with a tracked monospace channel tag (`SSE LIVE QUEUE` / `AGENT APPLIED` / `AGENT REJECTED`), directional gradient `.sug-reply` callouts, subtle bottom-edge studio rim lighting harmonizing with the top aurora, and tactile `scale(0.97)` active push-button physics across scope tabs, quick chips, filter pills, and empty-state starters (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.19.0] - 2026-12-13
### Beautified (Zero-Flash Atomic 5-Theme Switching, Vector Workflow Chevrons, Pulsing Pin-1/P0 LEDs & Tactile Hover Micro-Interactions)
- **Synchronized Visual Polish (`scripts/jlc_workbench_bridge.py`)**: Implemented single-frame atomic theme switching (`html.theme-instant`) so switching across all 5 studio themes (`深邃电路` / `焊盘黑金` / `极光紫晶` / `铜箔琥珀` / `净白图纸`) repaints every surface and button in unison with zero staggered contrast flash; added subtle Pin-1 breathing LED inside the brand IC icon, pulsing rose alert dot inside `P0 紧急` badges, tactile scale/glow hover micro-interactions on KPI squircles and action tile icons, editor highlight flash when applying quick templates, crisp vector chevron arrows between the 3 empty-state workflow steps, and specular `.ver-tag` gradient (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.18.0] - 2026-12-13
### Beautified (Rotating CAD Precision Reticle, Metallic Brand Sheen, Studio Settings/Terminal Drawers & Live Typing Hairline)
- **Complete Surface Craft (`scripts/jlc_workbench_bridge.py`)**: Upgraded `.brand-icon` (`36×36` double-ring bevel) and brand title with metallic specular text gradient, added dynamic discipline-tinted ambient spotlight inside `.composer-card`, a live `2px` discipline-colored typing progress hairline along `.editor-bar`, a slowly rotating `88×88` dashed CAD reticle ring around the empty-state PCB emblem, elevated `.settings-drawer` (beveled header, protocol pill & one-click `默认` reset), upgraded `.console-drawer` with a studio terminal titlebar (`JLCEDA IPC CONSOLE` LED dots + `复制日志` button), theme-matched `::selection` highlight, and deeper card hover elevation (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.17.0] - 2026-12-13
### Beautified (Semantic Filter Pill States, Full 4-Corner PCB Silkscreen Frame, Vector Card Actions & KPI Value Hierarchy)
- **Micro-Craft & Visual Hierarchy Polish (`scripts/jlc_workbench_bridge.py`)**: Added semantic active states to queue filter tabs (`待处理` amber, `已应用` emerald, `已驳回` rose with matching `.fcnt` badges), completed all 4 symmetric PCB silkscreen corner brackets (`┌ ┐ └ ┘`) on the empty-state test bench, added crisp 11px vector SVG icons to every queue card action (`复用` / `复制` / `撤回·删除`) and `.editor-clear` (smartly dimmed when empty and highlighted when content is present), distinguished standby `-` KPI dashes (`.is-dash`) from live numeric values with subtle `.bump` update transitions, added a hairline separator inside the SSE live latency pill, and highlighted `A+ 大字` when active (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.16.0] - 2026-12-13
### Beautified (Zero-Offset 60px Telemetry Console, Color-Topped Action Tiles, Framed Panel Headers & PCB Silkscreen Empty State)
- **Sub-Pixel Architectural Alignment (`scripts/jlc_workbench_bridge.py`)**: Unified all 9 telemetry bays — 5 KPI tiles, `Agent 进度` radial gauge pod, and 3 In-EDA action tiles (`同步工程` / `快速 DRC` / `重建铺铜`) — to an exact `60px` height (`0.0px` vertical step); added color-matched top hairlines and corner radial glows on each action tile; added crisp hairline header dividers inside both main panels, priority color dots (`P1 高优` / `P0 紧急`), an active readiness halo on the primary CTA when text is entered, `:focus-visible` keyboard rings, and PCB silkscreen corner brackets + tracked monospace coordinate kicker (`SCH · PCB · ECO · BOM · SSE Δ-SYNC`) in the queue empty state (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.15.0] - 2026-12-13
### Beautified (Flush 55px Studio Action Tiles, Dual-Stop Gradient Progress Ring, Twin Panel Hairlines & Crisp Vector Micro-Icons)
- **Architectural Telemetry Alignment (`scripts/jlc_workbench_bridge.py`)**: Upgraded the 3 In-EDA actions (`同步工程` / `快速 DRC` / `重建铺铜`) into **flush `55px`-tall dual-line Studio Action Tiles** (`实时拉取` / `规则体检` / `全板重铺`) matching the exact height and beveled finish of the 5 KPI cards and `Agent 进度` pod; added a dual-stop `<linearGradient>` SVG progress ring and oscilloscope-tick progress bar track; made the topbar project capsule clickable to sync; added a twin luminous top hairline on the right Queue Card, crisp vector SVG icons on `导出 MD`, `清已办`, and empty-state starters (replacing emoji), active typing glow on `#char-count`, and streamlined bottom console log text (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.14.0] - 2026-12-13
### Beautified (Frosted Topbar, Unified Telemetry Progress Pod, Color-Matched Action Icons & Interactive Empty-State Starters)
- **Unified Studio Aesthetics (`scripts/jlc_workbench_bridge.py`)**: Upgraded `.topbar` with translucent frosted glass (`backdrop-filter: blur(12px)`) and jewel-cut theme swatches separated by a hairline divider; enclosed the `42×42` SVG radial progress gauge in a matching beveled `.progress-wrap` instrument pod; color-coded the 3 In-EDA action button icons (`同步工程` cyan / `快速 DRC` emerald / `重建铺铜` violet) and per-chip hover glows (`--chip-c`); upgraded `.editor-bar` with live discipline & priority status pills; added a pill-styled `展开日志 ▾` / `收起日志 ▴` terminal toggle, status-dot `.st-chip` & clock-icon `.sug-time` on queue cards, and subtle CAD dot-grid depth + 2 one-click quick-fill starter pills (`⚡ 试填：PCB 差分等长` / `⚡ 试填：4L 分割铺铜`) in the empty state (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.13.0] - 2026-12-13
### Beautified (5-Theme Hardware Palette, CAD Drafting Editor Header, Animated PCB Signal Traces & Search Keycap)
- **5th Hardware Theme & Specificity Hardening (`scripts/jlc_workbench_bridge.py`)**: Added **铜箔琥珀 (`copper` — Matte Carbon + FR4 Copper/Amber)** as the 5th direct swatch in `.theme-dock` and upgraded all theme selectors to `html[data-theme="..."]` with explicit `color-scheme` declarations for rock-solid light/dark fidelity across Electron & Chromium webviews.
- **Studio Drafting Composer & Search Polish (`scripts/jlc_workbench_bridge.py`)**: Added a sleek live context bar inside `.editor-shell` (`原理图 SCH · 普通 · 草稿自动保存` + one-click `清空`), a subtle `18px` CAD drafting dot-grid watermark inside the editor surface, an enlarged `42×42` high-legibility SVG radial gauge ring, an inline `/` keycap hint + one-click `×` clear button inside the queue search bar, and animated luminous signal pulses travelling along the 45° PCB copper traces in the empty state (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.12.0] - 2026-12-13
### Beautified (Precision CAD Instrument Cockpit — Radial Progress Gauge, Flush 5-Chip Grid, Backlit Scope Tabs & Frosted Glass Toast)
- **Architectural & Telemetry Polish (`scripts/jlc_workbench_bridge.py`)**: Upgraded the telemetry `Agent 进度` block with an inline **SVG radial ring meter (`38×38` glowing circular progress ring + centered `%`)** alongside the horizontal bar; aligned all 5 quick-prompt chips into a **flush full-width 5-column micro-grid** matching the composer column edges; added backlit luminous bottom indicators on active discipline tabs, diagonal specular hover sheen on the primary CTA button, precision PCB fiducial corner marks on main panels, pill-embedded tabular count badges (`.fcnt`) on queue filter tabs, a breathing signal halo + circular numeric step badges (`1` / `2` / `3`) in the radiating-trace empty state, and a theme-aware frosted-glass (`backdrop-filter: blur(10px)`) toast pill (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.11.0] - 2026-12-13
### Beautified (Flagship Hardware Instrument UI — Direct 4-Swatch Theme Dock, Discipline Glow, Micro-Tag Cards & Circuit Empty State)
- **Visual Craft & Interaction Polish (`scripts/jlc_workbench_bridge.py`)**: Replaced blind single-button theme cycling with an inline **4-swatch direct theme dock** (`深邃电路` / `焊盘黑金` / `极光紫晶` / `净白图纸`) plus click-to-cycle label; upgraded KPI tiles with `color-mix()` corner ambient radial glows, tinted squircle icon badges, and recessed progress track with vertical telemetry dividers; added dynamic discipline-tinted top accent rail & header icon on the Composer card; fixed target input placeholder truncation with a crosshair pin icon prefix; upgraded queue cards with split multi-target micro-tags (up to 4 refdes/net pills), priority radial aura (`P0 紧急` / `P1 高优`), left-accented Agent reply callouts, tactile 3D `<kbd>` keycaps, terminal status LED, radiating PCB copper-trace empty state with clickable `① 选择范围 / 模板` quick-focus pill, and `prefers-reduced-motion` support (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.10.0] - 2026-12-13
### Beautified (Studio Visual Craft Polish — 4 Themes, Single-Row Chips, KPI Squircles & Guided Empty State)
- **Visual Craft Refinement (`scripts/jlc_workbench_bridge.py`)**: Added a 4th curated studio theme (**极光紫晶 Cyber Violet**) alongside Obsidian Cyan, ENIG Solder-Mask Gold, and Blueprint Light; added a luminous PCB hairline gradient beneath the sticky topbar; streamlined the centered live project capsule; upgraded all 5 KPI tiles with subtle surface gradients and `30×30` tinted squircle icon badges; tightened all 5 quick-prompt chips onto a single symmetrical row (eliminating orphan wrap); added top-light card sheen + discipline-matched active composer glow + refined scrollbars; and redesigned the queue empty state with an illuminated PCB chip emblem and 3-step visual workflow rail (**171 Python tools / 171 CLI subcommands / 45 JS scripts / PASS**).

## [v10.9.0] - 2026-12-13
### Upgraded (Closed-Loop Studio Workbench: Live Ratlines KPI, Priority, Draft Auto-Save, Delete/Clear & Markdown Export)
- **Interactive Closed-Loop Queue & Draft Persistence (`scripts/jlc_workbench_bridge.py`)**: Added live PCB unrouted ratlines KPI (`未连飞线`, concurrently queried via `eda.pcb_Drc.getRatlines()` with emerald/rose status border), 3-tier suggestion priority pills (`普通` / `P1 高优` / `P0 紧急`), `localStorage` composer draft auto-save/restore, updated quick-prompt templates covering `v10.8.0` obstacle-aware routing + 45° multi-bump diff-pair tuning & 4L split power planes, per-card `复用` / `复制` / `撤回·删除` buttons, one-click offline Markdown ECO log export (`导出 MD`), and one-click `清已办` cleanup.
- **Bridge API & Monotonic IDs (`scripts/jlc_workbench_bridge.py`)**: Added `POST /api/delete` (with `O(1)` SSE `event: delta` `op: "delete"` push), `POST /api/clear`, `priority` field support on HTTP & CLI `add`, and monotonic `_next_sug_id()` generation preventing duplicate IDs after deletions (**168 Python tools / 167 CLI subcommands / 45 JS scripts / 659+ PASS**).

## [v10.8.0] - 2026-12-09
### Upgraded (Obstacle-Aware PCB Real Copper Routing, 2L/4L/6L Split-Plane Copper Pours & Closed-Loop Audit)
- **`scripts/eda/pcb_route_critical_nets.js`**: Added live obstacle extraction (pads, vias, copper tracks, board outline), multi-topology candidate scoring (`45deg-A/B`, `HV/VH`, offset `HVH`/`VHV` detours), clearance-checked `GND` return stitching vias (`addReturnVia: true`), multi-bump 45°-chamfered differential-pair serpentine tuning with automatic obstacle-safe side selection, and `dryRun: true` planning output.
- **`scripts/eda/pcb_pour_planes.js` & `scripts/eda/pcb_autoroute_clean.js`**: Added 2L/4L/6L real copper pour support (`In1`–`In4`), separate outer/inner edge insets (`outerInsetMm`/`innerInsetMm`), split power planes (`splitPlanes`) with board-inset clamping & `splitGapMm` short-prevention validation, multi-keepout disjoint rectangle clipping (`keepouts` + `rfKeepout`), exact JLCEDA Pro v4.1.x `pcb_PrimitivePour.create(..., 'solid', false, name)` / `pcb_PrimitivePolyline.getAll(undefined, 11)` API alignment, plus RF pullback and optional `autoStitchRatlines` inside `pcb_autoroute_clean.js`.
- **`scripts/eda/snapshot_pcb.js` & `scripts/pcb_pour_and_conn_audit.py`**: Exported full `board`, `ratlines`, `tracks[]`, `vias[]`, `pours[]` (with `bbox_mm` & `inset_mm`), and `expected_nets[]` directly from `snapshot_pcb.js` into `pcb_pour_and_conn_audit.py`, and added minimum trace width (`--min-trace-mm 0.127`), same-layer different-net split-plane overlap/gap (`--split-gap-mm`), RF keepout track intrusion, and per-plane copper coverage percentage audits (+8 mocked JS & Python audit self-tests: **167 Python tools / 166 CLI subcommands / 45 JS scripts / 659 PASS**).

## [v10.7.0] - 2026-12-07
### Upgraded (Widescreen Landscape Split Cockpit Layout & Keyboard Shortcuts)
- **Landscape Widescreen Cockpit (`scripts/jlc_workbench_bridge.py`)**: Converted the embedded JLCEDA Pro workbench into a zero-page-scroll landscape layout (`openIFrame` default upgraded from `480×780` to `1120×660`): compact top studio bar with centered live project badge, single-row horizontal KPI + progress + In-EDA action telemetry strip, and a side-by-side 2-column split workspace (Left: discipline-colored Suggestion Composer + pinned terminal drawer; Right: full-height scrollable Live Suggestion Queue with `/` quick-search & `Esc` clear) with responsive vertical fallback below `860px` (**167 Python tools / 166 CLI subcommands / 45 JS scripts / 651 PASS**).

## [v10.6.0] - 2026-12-07
### Refined (Razor-Sharp Windows ClearType Typography, High-Contrast AAA Legibility & Font-Size Toggle)
- **Crystal-Clear Typography (`scripts/jlc_workbench_bridge.py`)**: Replaced soft `-webkit-font-smoothing: antialiased` with Windows DirectWrite ClearType-optimized rendering (`-webkit-font-smoothing: auto; text-rendering: optimizeLegibility`) and a `'Microsoft YaHei UI'` CJK-first font stack, lifted all micro-text floors from `10px–11px` up to crisp `12px–14px` (base `14px`, titles `15–16px`, KPI `22px`), elevated WCAG contrast (`#ffffff` / `#e2e8f0` / `#a8bbd3` / crisp `#8ca3bf` placeholders), added a top luminous accent rail, and introduced a persistent **Standard / Large (`A 标准` / `A+ 大字`)** one-click font-size toggle (**167 Python tools / 166 CLI subcommands / 45 JS scripts / 651 PASS**).

## [v10.5.0] - 2026-12-07
### Beautified (Precision Hardware Studio UI — 3 Curated Themes, Progress Bar, Search & Copy)
- **3 Hardware Studio Themes (`scripts/jlc_workbench_bridge.py`)**: Upgraded the embedded JLCEDA Pro IFrame UI with a one-click 3-theme studio switcher persisted in `localStorage` — **深邃电路 (Obsidian Cyan)**, **焊盘黑金 (ENIG Solder-Mask Gold)**, and **净白图纸 (Blueprint Light)** — over a dual-scale CAD blueprint engineering grid with ambient aurora depth and beveled top-specular instrument cards.
- **Studio Cockpit & Workflow Polish**: Added per-metric SVG KPI tiles with `tabular-nums`, live Agent execution progress bar (`Applied / Total %`), discipline-colored composer scope pills with micro-icons & dynamic border glow, unified textarea footer shell, instant client-side queue search (`#sug-search`), one-click card copy button, and smooth SSE delta card entry animation while preserving the full `v10.4.0` `TCP_NODELAY` + SSE delta + gzip + `O(1)` DOM engine (**167 Python tools / 166 CLI subcommands / 45 JS scripts / 651 PASS**).

## [v10.4.0] - 2026-12-07
### Optimized (Ultra-Low-Latency Workbench Engine: TCP_NODELAY, SSE Delta Push, Gzipped JSON & O(1) DOM Patching)
- **Server Engine (`scripts/jlc_workbench_bridge.py`)**: Added `FastBridgeServer` with `TCP_NODELAY` (`disable_nagle_algorithm=True`, eliminating Windows 40ms loopback Nagle stalls), incremental SSE **`event: delta`** (~220 B single-item push vs full queue payload, >98% bandwidth cut on 100+ items), single lazy shared external-file watcher thread (30× fewer idle SSE wakeups), O(1) suggestion ID lookup index, stat-coalesced cache, pre-gzipped JSON responses on `GET /api/suggestions` (>90% compression) with `X-Cache`/`X-Rev` headers and `?limit=<N>` pagination, and `@lru_cache` + bounding-box-culled PNG logo rendering.
- **IFrame Renderer (`scripts/jlc_workbench_bridge.py`)**: Upgraded frontend queue updates from full list rebuilds to **O(1) keyed incremental DOM patching (`cardMap`)**, CSS viewport virtualization (`content-visibility: auto; contain: layout style paint`), 50-item incremental windowing with on-demand `Load More`, GPU-light sticky header (removed Electron blur jank), live `DOM Δ` telemetry badge, and 3.5s `withTimeout()` IPC stall protection (**167 Python tools / 166 CLI subcommands / 45 JS scripts / 651 PASS**).

## [v10.3.0] - 2026-12-07
### Upgraded (JLCEDA Pro Embedded Workbench UI Redesign & High-Performance SSE/Cache Engine)
- **Visual & UX Beautification (`scripts/jlc_workbench_bridge.py`)**: Redesigned the embedded JLCEDA Pro IFrame panel into an industrial EDA Precision Cockpit with persistent Dark/Light theme switcher, sticky translucent header with animated live connection & latency indicator, 4 KPI metric cards (Sheets / PCB Parts / Copper Pours / Pending Suggestions), segmented scope selector, one-click quick-prompt chips, `Ctrl+Enter` fast submit, status filter pills (`All`/`Pending`/`Applied`/`Rejected`), collapsible activity console, toast feedback, strict `escHtml` XSS sanitization, and an upgraded anti-aliased 128×128 pure-stdlib PCB IC emblem (`images/logo.png`).
- **Performance Optimization (`scripts/jlc_workbench_bridge.py`)**: Upgraded the local suggestion bridge to HTTP/1.1 Keep-Alive + real-time **Server-Sent Events (`GET /api/events`)** push (<5 ms delivery with out-of-band CLI edit detection), thread-safe in-memory `_QueueStore` JSON cache with atomic writes, `ETag`/`If-None-Match` (`304 Not Modified`), `?since_rev=<N>` delta queries, pre-compressed `gzip` HTML delivery, `Promise.allSettled()` parallel In-EDA IPC fetching, `document.visibilityState` awareness, and zero-thrash `DocumentFragment` diff-guarded DOM updates (**167 Python tools / 166 CLI subcommands / 45 JS scripts / 651 PASS**).

## [v10.2.0] - 2026-12-07
### Added (Native JLCEDA Pro Embedded `.eext` Workbench & Real-Time Suggestion Bridge)
- `scripts/jlc_workbench_bridge.py` (`eda_skill.py jlc-bridge`): Packs a native JLCEDA Pro extension (`pack --out jlc_agent_workbench.eext` with `extension.json`, `dist/index.js`, `iframe/index.html`) that embeds directly inside JLCEDA Pro via `sys_IFrame.openIFrame`, reads live `window.eda` project context, and pairs with a CORS-enabled real-time local suggestion bridge (`serve`, `add`, `list --pending`, `resolve`) so the AI Agent can read and apply user modification suggestions in real time (**167 Python tools / 166 CLI subcommands / 45 JS scripts / 651 PASS**).

## [v10.1.0] - 2026-12-07
### Added (`.eprj3` Direct Entrypoint & JLCEDA Pro CLI Bootstrap)
- `scripts/eprj3_inspector.py` (`eda_skill.py eprj3`): Pure-stdlib JLCEDA Pro `.eprj3`/`.epro` ZIP archive inspector (`inspect`), direct workspace bootstrapper (`bootstrap` -> `eprj3_manifest.json`, `eprj3_bom.csv`, `design_spec.json`, `START_CLI_WORKFLOW.md`), and before/after ECO archive comparator (`diff`).
- `scripts/eda/eprj3_project_bootstrap.js` (**45th EasyEDA Pro JS script**): Live `lceda-pro invoke` opened-project status reader enumerating project metadata, schematic sheets, PCB docs, and live component/track/via/pour counts (**166 Python tools / 165 CLI subcommands / 45 JS scripts / 646 PASS**).

## [v10.0.0] - 2026-12-07
### Major Milestone — Autonomous Self-Healing Agent, Smart Routing, SPICE Bridge & Golden Showcases
- **Self-Healing Live Orchestrator**: `scripts/live_eda_orchestrator.py` (`eda_skill.py live-run`) chains schematic build/auto-wire/ERC-fix and PCB outline/place/crit-route/autoroute/pour/stitch/clean-DRC with bounded retry loops and `--dry-run` DAG planning.
- **Bilingual Smart Router & Audit Macros**: `scripts/skill_router.py` (`eda_skill.py find` & `suite`) maps Chinese/English hardware symptoms to exact subcommands and runs scenario-level `power`/`sch`/`board` audit packs.
- **Pin-Compatible BOM Auto-Swap**: `scripts/bom_auto_swap.py` (`eda_skill.py auto-swap`) verifies package & pinout compatibility (KB or `--parts-geom`) before replacing out-of-stock LCSC parts in `sch_page_plan.json`.
- **SPICE Bridge & High-Speed Diff-Pair Trombone Tuning**: `scripts/spice_sim_runner.py` (`eda_skill.py spice-sim`) bridges `.cir` netlists & RC testbenches to `ngspice` (with pure-Python analytical fallback), and `scripts/eda/pcb_route_critical_nets.js` now supports differential pairs with automatic serpentine length-tuning meanders.
- **Solidified Golden Showcases**: Added `examples/industrial-2l-rs485-opto/` (2L STM32 RS-485 IO board, 40/40 stages, 100/100 A+) and `examples/eco-v1-to-v1_1/` (complete Mode B ECO diff pack: `design_lock.json`, `sch_eco.json`, `BOM_DIFF.md`, `eco_diff.html`) (**165 Python tools / 164 CLI subcommands / 44 JS scripts / 640 PASS**).

## [v9.0.0] - 2026-12-07
### Documentation & Showcase Milestone
- Upgraded `README.md` with a complete, runnable end-to-end Agent engineering workflow (Concept decomposition → EasyEDA Pro CLI/API live execution for real schematic wiring & PCB routing/pours → Netlist/Gerber/SMT/SHA-256 outputs → Mode B ECO lock constraints).
- Added concrete, verified **Normal (Mode A PASS)**, **Incremental ECO (Mode B)**, and **Infeasible/Failure (Hard-Reject Exit 1)** cases with exact runnable commands, real outputs, and a unified **Quantitative Pass/Fail Criteria Matrix** (**161 Python tools / 160 CLI subcommands / 44 JS scripts / 626 PASS**).

## [v8.9.0] - 2026-12-07
### Added & Upgraded (PCB Real Copper Trace Routing & Real Copper Pour Milestone)
- `scripts/pcb_pour_and_conn_audit.py` (`eda_skill.py pcb-pour`): Audits `pcb_snapshot.json` for `0` unrouted ratlines, 2L/4L solid copper pour presence & edge inset (`>= 0.25`/`0.30 mm`), `0` illegal signal tracks on 4L inner planes, GND stitching via presence, and RF antenna keepout purity.
- `scripts/eda/pcb_pour_planes.js` (**43rd EasyEDA Pro JS script**): Universal idempotent 2L (`Top`/`Bottom` GND) & 4L (`In1` GND / `In2` Power + optional outer GND) real copper pour builder with automatic RF antenna keepout pullback and `rebuildAllCopperRegions()`.
- `scripts/eda/pcb_route_critical_nets.js` (**44th EasyEDA Pro JS script**): Deterministic pre-router for critical PCB nets (crystal, decoupling, power trunks) drawing locked 45°/orthogonal copper tracks + 12/24mil transition vias before `ULTRA_FAST KEEP` autorouting.
- `scripts/eda/pcb_autoroute_clean.js` & `scripts/eda/audit_pcb_rules.js`: Fixed `'L'` polygon opcode, added automatic 2L `Top`/`Bottom` GND pours when `targetLayers === 2`, and added live `poursByLayer` verification to pre-export PCB rule audit (**161 Python tools / 160 CLI subcommands / 44 JS scripts / 626 PASS**).

## [v8.8.0] - 2026-12-07
### Added & Upgraded (Obstacle-Aware Real-Wire Routing, Viewers & Live EasyEDA Auto-Repair)
- `scripts/sch_module_wire_router.py` & `scripts/sch_subcircuit_gen.py`: Added component-obstacle-aware `HV`/`VH`/`HVH`/`VHV` detour selection (avoids routing straight through intermediate component bodies), automatic upright `Power`/`Ground` flag attachment on promoted 3+ pin rail buses, and automatic post-pass wiring inside `sch_subcircuit_gen.py` `compose`/`spec-to-plan`.
- `scripts/sch_plan_lint.py` & `scripts/sch_interactive_viewer.py`: Upgraded offline SVG blueprint previewer and zero-CDN HTML5 interactive viewer to render 3-segment `HVH`/`VHV` detour polylines and solid bus tap drop-lines with T-junction dots.
- `scripts/eda/sch_auto_wire_intra_module.js` (**42nd EasyEDA Pro JS script**): Live EasyEDA Pro auto-repairer that finds disconnected same-block same-net pin islands and connects them with unified T-junction-split orthogonal `WIRE` groups (**160 Python tools / 159 CLI subcommands / 42 JS scripts / 619 PASS**).

## [v8.7.0] - 2026-12-07
### Added & Upgraded (Intra-Module Real-Wire Schematic Routing)
- `scripts/sch_module_wire_router.py` (`eda_skill.py sch-wire`): Intra-module real-wire connectivity auditor (`audit`, enforces 100% physical wiring inside every functional block, wired into `sch_signoff_pack.py` Stage `4f`) and automatic router (`route`, promotes 2-pin/3+ pin floating intra-module `sideStubs`/`staircases` into real orthogonal `connections[]` and T-junction-split `buses[]` while preserving cross-block labels).
- `scripts/eda/sch_geometry_lib.js` & `scripts/eda/build_sch_sheet.js`: Added 3-segment `HVH`/`VHV` detour routing (`buildOrthogonalWire`), automatic same-net T-junction segment splitting (`splitTjunctionSegments` -> zero `SHOWFLOATING`), and `autoWireIntraBlock` live promotion of any remaining same-block stubs into real wires.
- `scripts/eda/sch_intra_module_wire_audit.js` (**41st EasyEDA Pro JS script**): Live read-only EasyEDA Pro schematic BFS continuity auditor verifying all same-block same-net pins are joined by continuous physical `WIRE` geometry (**160 Python tools / 159 CLI subcommands / 41 JS scripts / 615 PASS**).

## [v8.6.0] - 2026-12-06
### Added
- `scripts/pcb_testpoint_density_audit.py` (`eda_skill.py tp-dfm`): ICT bed-of-nails & flying-probe test-point pad diameter, center pitch, tall-component probe-barrel shadow keepout, and board-edge clamp DFM auditor.
- `scripts/hall_sensor_magnet_calc.py` (`eda_skill.py hall-calc`): Hall-effect sensor cylindrical NdFeB (`N35`/`N42`/`N48`/`N52`) exact axial magnetic flux `B(z)`, thermal demagnetization derating, and `>= 1.5x B_op_max` trigger margin auditor (**159 Python tools / 158 CLI subcommands / 40 JS scripts / 609 PASS**).

## [v8.5.0] - 2026-12-06
### Added
- `scripts/pcb_mounting_hole_audit.py` (`eda_skill.py mount-hole`): Metric `M2`/`M2.5`/`M3`/`M4` PCB mounting-hole ISO drill fit, screw-head/standoff keepout diameter, and FR-4 edge-web strength auditor.
- `scripts/adc_vref_noise_calc.py` (`eda_skill.py adc-noise`): ADC effective bits (`ENOB`), `LSB` resolution, `VREF`/front-end RMS noise degradation, and Nyquist anti-aliasing filter (`f_c < f_s / 2`) auditor.
- **600+ Verified Self-Tests Milestone**: Reached **601 / 601 PASS** automated tests across **157 Python tools / 156 CLI subcommands / 40 EasyEDA Pro JS scripts** with `doctor --strict` 0 errors / 0 warnings.

## [v8.4.0] - 2026-12-06
### Added
- `scripts/crystal_load_cap_tuning.py` (`eda_skill.py xtal-tune`): Lab bring-up crystal measured-PPM pullability (`TS ppm/pF`) & symmetric E12 `C1`/`C2` trim-capacitor solver.
- `scripts/pcb_slot_milling_audit.py` (`eda_skill.py slot-dfm`): PCB plated (`>= 0.50 mm`) & non-plated (`>= 0.80 mm`) milling slot width, internal CNC router corner radius (`>= 0.40 mm`), and copper clearance DFM auditor (**155 Python tools / 154 CLI subcommands / 40 JS scripts / 591 PASS**).

## [v8.3.0] - 2026-12-06
### Added
- `scripts/pcb_bga_escape_audit.py` (`eda_skill.py bga-esc`): BGA diagonal dog-bone via clearance, Via-in-Pad (POFV) detection, inter-pad channel capacity, and minimum escape signal-layer estimator.
- `scripts/thermocouple_rtd_calc.py` (`eda_skill.py rtd-calc`): PT100/PT1000 Callendar-Van Dusen resistance, excitation self-heating error (`dT_self`), 2-wire vs 3/4-wire Kelvin lead error, and ratiometric `R_ref` ADC saturation auditor (**153 Python tools / 152 CLI subcommands / 40 JS scripts / 583 PASS**).

## [v8.2.0] - 2026-12-06
### Added
- `scripts/led_matrix_mux_calc.py` (`eda_skill.py mux-led`): Time-multiplexed R×C LED matrix & 7-segment display peak/average current, all-ON common/row driver overload guard, and flicker-free refresh-rate auditor.
- `scripts/pcb_castellated_hole_audit.py` (`eda_skill.py stamp-hole`): Castellated sub-module (stamp-hole) half-hole drill (`>= 0.60 mm`), copper annular ring (`>= 0.25 mm`), pad-to-pad burr gap (`>= 0.30 mm`), and ENIG finish DFM auditor.
- **150 CLI Subcommands Milestone**: Reached **151 Python tools / 150 CLI subcommands / 40 EasyEDA Pro JS scripts / 575 PASS**.

## [v8.1.0] - 2026-12-06
### Added
- `scripts/pcb_gold_finger_audit.py` (`eda_skill.py gold-finger`): Card-edge gold-finger bevel setback (`>= 0.40 mm`), slot thickness tolerance, pad gap, and `ENIG` / `hard-gold` finish DFM auditor.
- `scripts/supercap_backup_calc.py` (`eda_skill.py scap-calc`): RTC/SRAM supercapacitor backup runtime (including leakage self-discharge), voltage derating, and charge-limiter resistor peak-current auditor.
- `scripts/eda/pcb_drc_summary.js`: Read-only live EasyEDA Pro PCB DRC rule-category aggregator & top-offender summary exporter (**149 Python tools / 148 CLI subcommands / 40 JS scripts / 567 PASS / 306 tracked files**).

## [v8.0.0] - 2026-12-06
### Added
- `scripts/pcb_return_path_audit.py` (`eda_skill.py ret-path`): High-speed signal return-path split-plane detour, stitching-via loop inductance (`nH`), and `λ/20` EMI slot-radiator auditor.
- `scripts/buzzer_piezo_calc.py` (`eda_skill.py buzz-calc`): Piezo & magnetic buzzer driver (parallel bleed resistor, GPIO over-current guard, flyback diode) and inverse-square acoustic SPL distance auditor.
- `scripts/eda/pcb_net_length_report.js`: Read-only live EasyEDA Pro PCB per-net copper track length (`mm`) & via-count profiler (**147 Python tools / 146 CLI subcommands / 39 JS scripts / 558 PASS / 303 tracked files**).

## [v7.9.0] - 2026-12-06
### Added
- `scripts/pcb_trace_crosstalk_calc.py` (`eda_skill.py xtalk-calc`): Microstrip parallel-trace near-end crosstalk (`NEXT %`), `3W` spacing, `S/H` reference-plane ratio, and rise-time coupled-length saturation auditor.
- `scripts/watchdog_brownout_calc.py` (`eda_skill.py wdt-calc`): Power-loss holdup capacitor (`C_hold`) derating and emergency Flash/EEPROM/SD-card write-time survival auditor (`buck` constant-power & `ldo` constant-current) (**145 Python tools / 144 CLI subcommands / 38 JS scripts / 549 PASS / 300 tracked files**).

## [v7.8.0] - 2026-12-06
### Added
- `scripts/pcb_stencil_aperture_calc.py` (`eda_skill.py stencil-calc`): IPC-7525 SMT stencil aperture Area Ratio (`>= 0.66`), Aspect Ratio (`>= 1.5`), and solder-paste volume auditor for fine-pitch 0201/0402/QFN/BGA pads.
- `scripts/relay_coil_driver_calc.py` (`eda_skill.py relay-calc`): Relay/solenoid coil driver (`bjt` forced-beta saturation / `mosfet` logic-level headroom), flyback diode `V_rrm`/`I_f`, and resistive/inductive contact derating auditor (**143 Python tools / 142 CLI subcommands / 38 JS scripts / 541 PASS**).

## [v7.7.0] - 2026-12-06
### Added
- `scripts/pcb_solder_mask_bridge_audit.py` (`eda_skill.py sm-bridge`): Fine-pitch QFN/LQFP/USB-C copper gap (`>= 0.127 mm`) and color-specific JLCPCB soldermask dam (`green=0.10mm`, `red/blue=0.125mm`, `black/white=0.15mm`) DFM auditor.
- `scripts/reset_supervisor_calc.py` (`eda_skill.py rst-calc`): MCU Power-On Reset (POR) RC hold-time delay, power-rail ramp margin (`>= 2x`), external voltage supervisor threshold `V_th` window, and fast-discharge diode auditor.
- **140 CLI Subcommands Milestone**: Reached **141 Python tools / 140 CLI subcommands / 38 JS scripts / 533 PASS**.

## [v7.6.0] - 2026-12-06
### Added
- `scripts/usb_pd_sink_calc.py` (`eda_skill.py usb-pd`): USB-C PD 3.0 sink PDO wattage, `> 3A` E-Marker cable guard, VBUS MLCC voltage derating, USB-IF `<= 10 uF` hot-plug inrush ceiling, and TVS standoff `V_rwm` auditor.
- `scripts/pcb_silkscreen_dfm_audit.py` (`eda_skill.py silk-dfm`): JLCPCB silkscreen stroke width (`>= 0.15 mm`), character height (`>= 1.0 mm`), stroke-to-height ratio, and pad-clipping clearance DFM auditor (**139 Python tools / 138 CLI subcommands / 38 JS scripts / 525 PASS**).

## [v7.5.0] - 2026-12-06
### Added
- `scripts/current_sense_amp_calc.py` (`eda_skill.py csa-calc`): Current-sense amplifier (`INA180`/`INA240`/`INA219`) common-mode voltage limit, ADC full-scale clipping, shunt power derating, and low-current `V_os` accuracy auditor.
- `scripts/pcb_teardrop_annular_audit.py` (`eda_skill.py annular-calc`): PCB via/PTH copper annular ring (`AR`), plating aspect ratio (`<= 10:1`), inner-plane antipad clearance, and teardrop recommendation auditor (**137 Python tools / 136 CLI subcommands / 38 JS scripts / 517 PASS**).

## [v7.4.0] - 2026-12-06
### Added
- `scripts/buck_inductor_sat_audit.py` (`eda_skill.py ind-sat`): Buck/Boost power inductor peak & RMS current, elevated-ambient ferrite `I_sat` thermal derating (`>= 15%` margin), ripple ratio, and hot copper DCR dissipation auditor.
- `scripts/level_shifter_calc.py` (`eda_skill.py lvl-shift`): Bidirectional MOSFET (`BSS138`/`2N7002`) `V_gs(th)` overdrive, RC rise-time `t_r` & combined `I_ol` sink-current auditor (`mosfet`), plus unidirectional resistor-divider `V_ih`/ESD-clamp & `-3dB` RC bandwidth auditor (`divider`) (**135 Python tools / 134 CLI subcommands / 38 JS scripts / 509 PASS**).

## [v7.3.0] - 2026-12-06
### Added
- `scripts/opto_isolator_calc.py` (`eda_skill.py opto-calc`): Industrial optocoupler (`PC817`/`EL357N`/`TLP291`) LED forward current, input resistor wattage, 50% End-of-Life (EOL) CTR aging derating, and collector saturation overdrive (`>= 1.5x` / `2.0x`) solver.
- `scripts/pcb_fiducial_panel_audit.py` (`eda_skill.py smt-fid`): SMT optical fiducial count (`>= 3`), non-collinear triangle area (`>= 25 mm²`), copper/soldermask ratio (`>= 2.0x`), and `>= 3.8 mm` conveyor-rail clamp clearance auditor.
- **500+ Verified Self-Tests Milestone**: Reached **500+ PASS** end-to-end automated tests across **133 Python tools / 132 CLI subcommands / 38 EasyEDA Pro JS scripts** with zero external dependencies and `doctor --strict` clean.

## [v7.2.0] - 2026-12-06
### Added
- `scripts/snubber_rc_calc.py` (`eda_skill.py snubber-calc`): Buck switching-node & relay contact RC snubber (`f_ring`, `Z_0`, E24 `R_snub`, `C_snub`, resistor dissipation & SMD package) solver.
- `scripts/decoupling_pdn_calc.py` (`eda_skill.py pdn-cap`): Multi-decade decoupling capacitor `Z_target`, MLCC package ESL/SRF parallel impedance, and >100x anti-resonance gap auditor (**131 Python tools / 130 CLI subcommands / 38 JS scripts**).

## [v7.1.0] - 2026-12-06
### Added
- `scripts/pcb_stiffness_calc.py` (`eda_skill.py mech-flex`): FR-4 PCB beam deflection, unsupported standoff span, and outer-fiber microstrain (`<= 500 uE`) MLCC flex-crack risk auditor.
- `scripts/crystal_rtc_drift_calc.py` (`eda_skill.py rtc-drift`): 32.768 kHz tuning-fork crystal parabolic temperature drift (`-0.035 ppm/°C²`), `C_L` mismatch, and seconds/month calendar clock-error solver (**129 Python tools / 128 CLI subcommands / 38 JS scripts**).

## [v7.0.0] - 2026-12-06
### Added
- `scripts/pcb_stackup_planner.py` (`eda_skill.py stackup`): JLCPCB 2L/4L/6L stackup preset planner (`JLC02161H`, `JLC04161H-7628`, `JLC04161H-3313`, `JLC06161H-3313`) emitting 50Ω/90Ω impedance reference widths, `PCB_STACKUP_SPEC.md`, and a vector cross-section diagram `pcb_stackup.svg` (wired into `concept_pipeline.py` Stage `8u`).
- `scripts/connector_derating_calc.py` (`eda_skill.py conn-calc`): Multi-pin connector thermal derating (`JST-SH`/`PH`/`XH`, `2.54mm Header`, `USB-C`, `KF301`, `XT30`/`XT60`) and wire-gauge AWG harness solver.
- `scripts/eda/pcb_bom_pnp_sync.js`: Read-only live EasyEDA Pro PCB footprint outline-bounds & designator integrity auditor (**127 Python tools / 126 CLI subcommands / 38 JS scripts**).

## [v6.9.0] - 2026-12-06
### Added
- `scripts/rf_matching_calc.py` (`eda_skill.py rf-match`): RF 50Ω low-pass L-network impedance matching (`L_nH`, `C_pF`, loaded `Q`, `-3dB` bandwidth) and free-space/FR-4 quarter-wave (`λ/4`) stub solver.
- `scripts/dac_pwm_filter_calc.py` (`eda_skill.py pwm-dac`): MCU PWM-to-Analog DAC 1st/2nd-order RC low-pass filter ripple (`mVpp` & `LSB` ceiling) and 1% settling-time solver (**125 Python tools / 124 CLI subcommands / 37 JS scripts**).

## [v6.8.0] - 2026-12-06
### Added
- `scripts/solar_mppt_calc.py` (`eda_skill.py solar-calc`): Off-grid IoT solar panel wattage (with 1.45x MPPT/dust margin), cold-weather `V_oc` over-voltage guard, and zero-sun overcast autonomy battery (`mAh`) solver.
- `scripts/pcb_copper_weight_calc.py` (`eda_skill.py cu-calc`): Side-by-side 1oz vs 2oz PCB copper trace hot resistance, IR-drop (`<= 2%` rail audit), and ohmic heat dissipation comparator (**123 Python tools / 122 CLI subcommands / 37 JS scripts**).

## [v6.7.0] - 2026-12-06
### Added
- `scripts/power_budget_table.py` (`eda_skill.py pwr-table`): Compiles `design_spec.json` into an executive `POWER_BUDGET_MATRIX.md` with per-rail typical/peak mW, cascaded input current vs PPTC protection hold, and optional battery runtime estimate.
- `scripts/emi_filter_calc.py` (`eda_skill.py emi-calc`): Power-rail C-L-C Pi-filter cutoff, switching-ripple attenuation (dB), and LC Q-factor ringing audit (`pi`), plus common-mode choke 100 MHz insertion loss & DC current derating solver (`cm`) (**121 Python tools / 120 CLI subcommands / 37 JS scripts**).

## [v6.6.0] - 2026-12-06
### Added
- `scripts/pcb_trace_impedance_audit.py` (`eda_skill.py diff-calc`): Edge-coupled differential microstrip impedance (`90Ω USB` / `100Ω ETH` / `120Ω CAN` ±10%) and intra-pair length skew-to-UI (`ps` & `% UI`) phase-error auditor.
- `scripts/heatsink_fan_calc.py` (`eda_skill.py cool-calc`): SMD 1oz/2oz PCB copper-pour thermal area (`cm²`) solver (`copper`) and forced-air cooling fan CFM / m³/h airflow solver (`airflow`) (**119 Python tools / 118 CLI subcommands / 37 JS scripts**).

## [v6.5.0] - 2026-12-06
### Added
- `scripts/pcb_via_current_calc.py` (`eda_skill.py via-calc`): IPC-2152 plated-through-hole via current capacity, parallel via count (`1.25x` safety margin), DC voltage drop, aspect ratio, and parasitic inductance (`nH`) solver.
- `scripts/regulator_eff_calc.py` (`eda_skill.py reg-calc`): Side-by-side LDO vs Synchronous Buck efficiency, thermal `T_j`, dropout headroom, and power-saved architecture selector (`LDO_OK` vs `BUCK_REQUIRED`, `--force-ldo`) (**117 Python tools / 116 CLI subcommands / 37 JS scripts**).

## [v6.4.0] - 2026-12-06
### Added
- `scripts/touch_cap_calc.py` (`eda_skill.py touch-calc`): Capacitive touch pad overlay dielectric (`acrylic`/`glass`/`abs`/`polycarbonate`/`fr4`), finger coupling delta (`pF`), and base parasitic SNR auditor.
- `scripts/display_if_calc.py` (`eda_skill.py disp-calc`): Display interface (`i2c`/`spi`/`qspi`/`rgb565`) pixel bandwidth, max achievable FPS, framebuffer SRAM footprint, and series-LED backlight boost driver auditor (**115 Python tools / 114 CLI subcommands / 37 JS scripts**).

## [v6.3.0] - 2026-12-06
### Added
- `scripts/audio_dac_amp_calc.py` (`eda_skill.py audio-calc`): Class-D/AB BTL/SE audio amplifier clean RMS power, speaker overload, supply rail brownout, thermal `T_j`, and 2nd-order Butterworth EMI LC filter solver.
- `scripts/stepper_driver_calc.py` (`eda_skill.py stepper-calc`): TMC2209/A4988/DRV8825 stepper motor driver `V_ref` setpoint, microstep pulse-frequency ceiling, dual-coil thermal `T_j`, and `1.5x V_M` back-EMF bulk capacitor auditor (**113 Python tools / 112 CLI subcommands / 37 JS scripts**).

## [v6.2.0] - 2026-12-06
### Added
- `scripts/pcb_creepage_calc.py` (`eda_skill.py creepage`): IPC-2221B Table 6-1 clearance & IEC 60664-1 creepage distance auditor across Pollution Degrees (PD1–PD3), CTI groups (I–IIIb), and Basic/Reinforced insulation with JLCPCB routed air-slot sizing.
- `scripts/battery_bms_calc.py` (`eda_skill.py bms-calc`): Multi-cell (1S–6S) Li-Ion/LiFePO4 pack voltage/energy (UN38.3 > 100 Wh), C-rate stress, passive balancing bleed resistor thermal dissipation, and JEITA sub-zero charging safety auditor (**111 Python tools / 110 CLI subcommands / 37 JS scripts**).

## [v6.1.0] - 2026-12-06
### Added
- `scripts/fab_package_audit.py` (`eda_skill.py fab-audit`): Final factory handover folder pre-upload self-check gate verifying 2L/4L Gerber ZIP layer completeness, rejecting zero-byte/corrupt files, checking BOM/CPL required headers, and validating `RELEASE_MANIFEST.json` SHA-256 checksums (`FAB_PACKAGE_AUDIT.md`).
- `scripts/self_test_report.py` (`eda_skill.py test-report`): Emits standard CI **JUnit XML** (`self_test_junit.xml`) and domain-categorized **Markdown QA Report** (`SELF_TEST_REPORT.md`) from `self_test.py` runs (**109 Python tools / 108 CLI subcommands / 37 JS scripts**).

## [v6.0.0] - 2026-12-06
### Added
- `scripts/sch_interactive_viewer.py` (`eda_skill.py sch-viewer`): Zero-CDN single-file interactive multi-page HTML5 schematic viewer (`sch_viewer.html`) with sheet switching, mouse-wheel zoom/pan, live RefDes/LCSC/Net glow-highlighting, and click-to-inspect side panel.
- `scripts/eda/sch_erc_auto_fix.js`: Safe EasyEDA Pro live schematic 10-mil grid snapper, zero-length degenerate wire cleaner, and before/after `SCH_Drc` verifier.
- Wired `sch-viewer` into `sch_signoff_pack.py` (**17-stage** one-shot sign-off), `concept_pipeline.py` (Stage `8t`), and `project_portal.py` header navigation (`Schematic Viewer ↗`) (**107 Python tools / 106 CLI subcommands / 37 JS scripts**).

## [v5.9.0] - 2026-12-06
### Added
- `scripts/sch_net_naming_audit.py` (`eda_skill.py sch-naming`): Pre-EDA schematic net-naming auditor catching case-only net collisions (`I2C1_SDA` vs `i2c1_sda`), netlist-breaking whitespace/non-ASCII characters, and ambiguous same-voltage power-rail aliases (`3V3` vs `VCC_3V3`) (`SCH_NAMING_AUDIT.md`).
- `scripts/eda/sch_mirror_and_orient_audit.js`: Read-only live EasyEDA Pro schematic stacked-NetFlag and upside-down 180° IC orientation auditor.
- Upgraded `scripts/sch_signoff_pack.py` to a **16-stage** one-shot schematic sign-off pipeline (**106 Python tools / 105 CLI subcommands / 36 JS scripts**).

## [v5.8.0] - 2026-12-06
### Added
- `scripts/sch_pin_fanout_audit.py` (`eda_skill.py sch-fanout`): Pre-EDA schematic net fanout, single-pin dangling signal net, floating `NRST`/`BOOT0`/`SPI*_CS` control-pin pull-resistor, and high-fanout clock advisory auditor (`SCH_FANOUT_AUDIT.md`).
- `scripts/eda/sch_export_pdf_and_bom.js`: One-shot EasyEDA Pro schematic vector PDF, BOM CSV, and Protel 2.0 netlist base64 handover exporter (`eda_invoke.py --unpack-to`).
- Upgraded `scripts/sch_signoff_pack.py` to a **15-stage** one-shot schematic sign-off pipeline (**105 Python tools / 104 CLI subcommands / 35 JS scripts**).

## [v5.7.0] - 2026-12-06
### Added
- `scripts/bom_cross_audit.py` (`eda_skill.py cross-check`): 4-way Schematic ↔ BOM ↔ Pick-and-Place ↔ Netlist synchronization self-check gate catching missing designators, BOM quantity-vs-designator mismatches, duplicate designators, and Schematic-vs-BOM LCSC ID conflicts (`CROSS_ARTIFACT_AUDIT.md`).
- Upgraded `scripts/run_gate.py` to a **14-gate** closed-loop verification engine (automatically running Gate #14 `power_seq_audit` when `--spec` defines `power_budget`) and added `--strict-warnings` production sign-off mode.

### Improved
- Hardened `scripts/skill_doctor.py` (`eda_skill.py doctor --strict`): added live `node --check` JS syntax verification across all 34 `scripts/eda/*.js` scripts and CLI dispatch target-file existence validation (**104 Python tools / 103 CLI subcommands / 34 JS scripts**).

## [v5.6.0] - 2026-12-06
### Added
- `scripts/sch_pin_compat_audit.py` (`eda_skill.py sch-compat`): Pre-EDA schematic interface compatibility auditor catching USB-C shared-CC1/CC2 single-resistor failures (E-marked PD cable trap), missing open-drain I2C pull-up resistors, and missing GND pins on I2C headers (`SCH_COMPAT_AUDIT.md`).
- Added the **30th golden 10-grid schematic sub-circuit block** (`usb_pd_sink` — CH224K 5V–20V USB-C PD sink trigger) to `scripts/sch_subcircuit_gen.py` and upgraded `scripts/sch_signoff_pack.py` to a **14-stage** one-shot schematic sign-off pipeline (**103 Python tools / 102 CLI subcommands / 34 JS scripts**, **400+ verified self-tests**).

## [v5.5.0] - 2026-12-06
### Added
- `scripts/sch_notes_gen.py` (`eda_skill.py sch-notes`): Generates board-tailored schematic engineering callout notes (stackup, power rails, SI/impedance, ESD, DNP) into `SCH_DESIGN_NOTES.md` and optionally `--inject`s `titleBlock` + `notes` directly into `sch_plans/*_plan.json` for native rendering by `build_sch_sheet.js`.
- `scripts/eda/sch_net_highlight_map.js`: Live multi-page EasyEDA Pro schematic coordinate net-map extractor and zero-length degenerate wire auditor.
- Expanded `scripts/sch_subcircuit_gen.py` from 26 to **29 golden 10-grid sub-circuit blocks** (`lora_rf_module`, `relay_driver`, `rotary_encoder`) and upgraded `scripts/sch_signoff_pack.py` to a **13-stage** one-shot schematic sign-off pipeline (**102 Python tools / 101 CLI subcommands / 34 JS scripts**).

## [v5.4.0] - 2026-12-06
### Added
- `scripts/sch_power_integrity.py` (`eda_skill.py sch-pwr`): Pre-EDA schematic active-IC local decoupling auditor, over-voltage pull-up trap detector (e.g. 5V I2C pull-up on a 3.3V MCU), and same-net shorted passive checker (`SCH_POWER_INTEGRITY.md`).
- `scripts/eda/sch_erc_fix_hints.js`: Live multi-page EasyEDA Pro schematic DRC/ERC categorizer returning deterministic fix hints for duplicate RefDes, off-grid parts, and DRC blockers.
- Expanded `scripts/sch_subcircuit_gen.py` from 23 to **26 golden 10-grid sub-circuit blocks** (`eth_rmii_phy`, `isolated_opto_in`, `current_sense_ina`) and upgraded `scripts/sch_signoff_pack.py` to a **12-stage** one-shot schematic sign-off pipeline (**101 Python tools / 100 CLI subcommands / 33 JS scripts**).

## [v5.3.0] - 2026-12-06
### Added
- `scripts/sch_hierarchy_audit.py` (`eda_skill.py sch-hier`): Multi-page schematic hierarchy, cross-sheet signal interconnect map, orphan `PORT_*` detection, split I2C bus audit, and `sch_hierarchy.svg` block diagram generator.
- `scripts/sch_diff_pair_audit.py` (`eda_skill.py sch-diffpair`): Schematic differential-pair (`USB`/`CAN`/`RS485`/`LVDS`) completeness, leg-to-leg passive symmetry, and accidental passive-bridge short auditor (`SCH_DIFF_PAIR_AUDIT.md`).
- `scripts/eda/sch_bom_sync.js`: Live multi-page EasyEDA Pro schematic LCSC/Footprint/RefDes completeness auditor and safe `updateAttribute` BOM attribute syncer.
- Expanded `scripts/sch_subcircuit_gen.py` from 20 to **23 golden 10-grid sub-circuit blocks** (`sd_card_slot`, `rtc_battery`, `sensor_i2c_env`) and upgraded `scripts/sch_signoff_pack.py` to an **11-stage** one-shot schematic sign-off pipeline (reaching **100 Python tools / 99 CLI subcommands / 32 JS scripts**).

## [v5.2.0] - 2026-12-06
### Added
- `scripts/uart_spi_timing_calc.py` (`eda_skill.py serial-calc`): UART integer/fractional BRG + clock ppm framing-error auditor (`<= 2.0%`) and SPI MISO round-trip setup-margin timing solver accounting for PCB propagation, slave `t_CO`, MCU `t_SU`, and digital isolator round-trip delay.
- `scripts/led_driver_calc.py` (`eda_skill.py led-calc`): LED series headroom + E24 current-limiting resistor wattage/package solver (`string`) and addressable WS2812B/SK6812 RGB array peak current + `3.3V -> 5V (0.7*VDD=3.5V)` DIN logic-threshold trap auditor (`rgb`).

## [v5.1.0] - 2026-12-06
### Added
- `scripts/can_rs485_calc.py` (`eda_skill.py bus-phy`): ISO 11898-2 CAN / CAN-FD cable-length, unterminated stub ceiling, split-termination corner & resistor wattage auditor (`can`), plus TIA/EIA-485 32-UL fanout & `>= 200 mV` failsafe idle bias solver (`rs485`).
- `scripts/adc_sensor_calc.py` (`eda_skill.py adc-calc`): SAR ADC sample-and-hold `< 0.5 LSB` RC acquisition settling auditor (`acq`, catching high-Z battery divider droop) and NTC Beta-equation thermistor sensitivity (`counts/C`) solver (`ntc`).

## [v5.0.0] - 2026-12-06
### Added
- `scripts/power_seq_audit.py` (`eda_skill.py seq-audit`): Multi-rail power-on sequencing, parent-before-child monotonicity, IO-to-core back-powering (latch-up) hazard, and NRST reset hold-margin auditor emitting `POWER_SEQ_AUDIT.md` and `power_seq_timing.svg`.
- `scripts/motor_driver_calc.py` (`eda_skill.py motor-calc`): H-bridge / solenoid driver hot conduction + PWM switching thermal (`T_j`), stall-current headroom, inductive flyback diode (`V_rrm >= 1.5x V_bus`), and `R_shunt` SMD wattage package solver.
- Wired `seq-audit` into `concept_pipeline.py` (Stage `8s` -> `POWER_SEQ_AUDIT.md` & `power_seq_timing.svg`, automatically surfaced in `hardware_portal.html` Visual Blueprints).

## [v4.9.0] - 2026-12-06
### Added
- `scripts/crystal_osc_audit.py` (`eda_skill.py xtal-calc`): ST AN2867 quartz crystal startup gain margin (`GM = g_m / g_m_crit >= 5x`), drive level (`DL <= DL_max`) with `R_ext` damping recommendation, E12 external load capacitor (`C1/C2`) matching, and protocol PPM tolerance audit (`wifi-ble`, `usb-hs`, `usb-fs`, `can-fd`, `rtc`, `ethernet`).
- `scripts/fuse_inrush_calc.py` (`eda_skill.py fuse-calc`): PPTC polyfuse high-ambient thermal derating (`I_hold(T_amb)` nuisance-trip check) and USB-IF `<= 10 uF` VBUS / hot-plug bulk-cap peak inrush energy auditor.

## [v4.8.0] - 2026-12-06
### Added
- `scripts/esd_tvs_selector.py` (`eda_skill.py tvs-calc`): Dedicated TVS/ESD standoff (`V_rwm >= V_work`), clamping headroom (`V_clamp <= V_ic_abs_max`), interface capacitance ceiling (`USB2 <= 3.5 pF`, `CAN-FD <= 15 pF`, `I2C/UART <= 30 pF`) & JLCPCB golden-part selector (`tvs`), plus Schottky vs high-side P-MOSFET reverse-polarity protection loss/thermal/gate-Zener solver (`rpp`).
- Wired `test_fixture_gen.py` (`jig-plan`) into `concept_pipeline.py` (Stage `8r` -> `pogo_jig.scad` & `POGO_JIG_SPEC.md`).

### Improved
- Hardened `scripts/test_fixture_gen.py`: reads real `power_budget.rails` (`net`) and `pin_allocation.pins` (`NRST`/`SWD`/`UART`/`I2C`/`CAN`) from `design_spec.json`, and audits + automatically avoids Bottom-side component courtyards (`BOTTOM_PART_COLLISION`) and mounting-hole keepouts (`HOLE_COLLISION`).

## [v4.7.0] - 2026-12-06
### Added
- `scripts/pcb_3d_preview.py` (`eda_skill.py pcb-3d`): Zero-CDN pure-HTML5-Canvas interactive 3D extruded PCB visualizer (`pcb_3d_preview.html`) with mouse-drag orbit, scroll/button zoom, Isometric/Top/Bottom/Edge camera presets, realistic Z-heights/materials, and JLCPCB soldermask themes.
- `scripts/test_fixture_gen.py` (`eda_skill.py jig-plan`): Production Pogo-Pin bed-of-nails ICT/FCT test fixture planner auditing `>= 2.54 mm` probe pitch (`P50-B1`/`P75-E2`/`P100-E2`) & board-edge keepouts, emitting a parametric 3D-printable OpenSCAD cradle (`pogo_jig.scad`) and probe BOM spec (`POGO_JIG_SPEC.md`).
- Wired `pcb-3d` into `concept_pipeline.py` (Stage `8q`) and `project_portal.py` header navigation (`3D PCB Preview ↗`).

## [v4.6.0] - 2026-12-06
### Added
- `scripts/mosfet_calc.py` (`eda_skill.py mosfet`): MOSFET hot conduction + PWM switching thermal loss (`T_j`), logic-level gate-drive headroom (`V_drv` vs `V_gs(th)`), and MCU GPIO peak gate-current / minimum `R_gate` solver.
- `scripts/review_checklist_gen.py` (`eda_skill.py review-ui`): Board-tailored zero-CDN Interactive Pre-Tapeout Hardware Design Review workbench (`design_review_checklist.html`) dynamically adapting sections to USB-C, LiPo, Wireless RF, Motor/Inductive & CAN/RS-485 subsystems with `localStorage` state and one-click signed `DESIGN_REVIEW_SIGNOFF.md` export.
- Wired `review-ui` into `concept_pipeline.py` (Stage `8p`) and `project_portal.py` header navigation.

## [v4.5.0] - 2026-12-06
### Added
- `scripts/jlc_order_prep.py` (`eda_skill.py jlc-prep`): JLCPCB SMT BOM/CPL preflight sanitizer normalizing column headers, `Top`/`Bottom` layer labels, `mm` coordinates, `[0, 360)` rotations (with optional `--fix-rotations` offsets), BOM↔CPL designator cross-checking, and generating `JLC_BOM_READY.csv`, `JLC_CPL_READY.csv`, and `JLC_UPLOAD_CHECKLIST.md`.
- `scripts/spec_compare.py` (`eda_skill.py compare`): Side-by-side hardware architecture & revision trade-off comparator contrasting board area/stackup, MCU/pins, cascaded peak current, worst `T_j`, 5/50/500-pcs turnkey COGS, MTBF, and functional block diffs (`SPEC_COMPARE.md`).
- Wired `bus_addr_audit.py` into `concept_pipeline.py` (Stage `8o` -> `BUS_ADDRESS_MAP.md`).

## [v4.4.0] - 2026-12-06
### Added
- `scripts/bus_addr_audit.py` (`eda_skill.py bus-audit`): I2C 7-bit address-collision auditor (32-chip database distinguishing hard fixed-address conflicts requiring `TCA9548A` from ADDR-pin strappable conflicts like `DS3231`+`MPU6050`), SPI CS verifier, and firmware-ready `BUS_ADDRESS_MAP.md` generator.
- `scripts/opamp_filter_calc.py` (`eda_skill.py opamp`): Op-Amp E24 gain & minimum GBWP calculator (`non-inv`, `inv`) and series-resistor + Zener diode input clamp (`zener-clamp`) wattage/package solver.
- Added explicit `eda_skill.py doctor --strict` gate and `PYTHONDONTWRITEBYTECODE: "1"` to `.github/workflows/ci.yml` & `.github/workflows/release.yml`.

### Fixed
- Fixed `scripts/skill_doctor.py` so runtime `__pycache__` directories created during standard `python scripts/self_test.py` runs no longer trigger false-positive `--strict` CI failures (reporting `pycacheCount` as telemetry instead).

## [v4.3.0] - 2026-12-06
### Added
- `scripts/skill_doctor.py` (`eda_skill.py doctor [--strict]`): Fast meta-integrity & environment health auditor performing Python `ast` stdlib-only verification across all 81 scripts, CLI/doc registry sync checking, relative Markdown link validation, Windows `cp1252` `subprocess.run` encoding checks, and privacy/token leak scanning.
- `examples/stm32-can-motor-ctrl/`: Second full end-to-end industrial reference showcase (2-page 46-part STM32 + CAN-FD TJA1051 + DRV8833 H-bridge + W25Q64 Flash + XTAL, 80×60 mm 4-layer board) compiled in one shot by `concept_pipeline.py` (33/33 stages PASS, `100/100 Grade A+`).

## [v4.2.0] - 2026-12-06
### Added
- `scripts/fw_scaffold_gen.py` (`eda_skill.py fw-scaffold`): Silicon-specific MCU boot-strapping/flash/Octal-PSRAM/input-only pin safety guard (`ESP32-S3`, `ESP32`, `STM32`, `RP2040`) plus ready-to-compile `platformio.ini` & `pins_map.json` scaffolder.
- `scripts/compliance_audit.py` (`eda_skill.py compliance`): Regulatory & shipping compliance pre-checker screening RoHS 3 lead-free surface finish, FCC Part 15C / CE RED modular RF approval, UN38.3 / IEC 62133 lithium battery shipping rules, and IEC 62368-1 SELV 60V DC boundary (`COMPLIANCE_PRECHECK.md`).
- Wired `fw-scaffold`, `compliance`, `calc-ui`, and `release-notes` into `concept_pipeline.py` (Stages `8b2`, `8m`, `8n`, `11b`) and surfaced `platformio.ini` in `project_portal.py`; passed **305+ verified self-tests**.

## [v4.1.0] - 2026-12-06
### Added
- `scripts/footprint_calc.py` (`eda_skill.py footprint`): IPC-7351B SMD land-pattern & courtyard calculator (`chip` 0402–1206, `soic`/`tssop`, `qfn` with 65% stencil paste window-pane split & thermal-via guidance) plus scaled 2D CAD SVG drawing exporter.
- `scripts/hw_release_notes.py` (`eda_skill.py release-notes`): Executive Hardware Revision Release Notes & Factory PCBA Order Cover Letter generator (`HW_RELEASE_NOTES.md`) aggregating stackup, power rails, audit certificates, optional ECO BOM diff & JLCPCB upload checklist.
- `scripts/calc_workbench.py` (`eda_skill.py calc-ui`): Zero-CDN single-file 8-in-1 offline Interactive Hardware Engineering Calculator HTML suite (`hw_calculators.html`), now linked directly in `hardware_portal.html`!

## [v4.0.0] - 2026-12-06
### Added
- `scripts/sch_signoff_pack.py` (`eda_skill.py sch-signoff`): One-shot 9-stage Schematic Sign-Off & Handover Packager uniting per-sheet lint + color-coded SVG preview, multi-page cross-sheet audit, Golden IC pinout verification, Pin-Direction ERC matrix, offline Protel 2.0/SPICE compilation, circuit-topology ERC, PCB Net-Class directives, BOM extraction, peer-review architecture pack, and interactive signal explorer into `SCH_SIGNOFF_REPORT.md`.
- `scripts/sch_part_check.py` (`eda_skill.py sch-parts`): Golden JLCPCB IC Pinout & VIN/GND Polarity Auditor (18 verified active ICs) catching swapped LDO/charger supply-GND pins and out-of-range package pin indices before opening EasyEDA Pro (`SCH_PINOUT_AUDIT.md`, wired into `concept_pipeline.py` Stage `4f`).
- `scripts/eda/sch_wire_audit.js`: Read-only live EasyEDA Pro multi-page wire orthogonality, 10-grid endpoint & zero-length stub auditor.

## [v3.9.0] - 2026-12-06
### Added
- `scripts/sch_refdes_renumber.py` (`eda_skill.py sch-renum`): Geographical Top-to-Bottom / Left-to-Right multi-page schematic reference-designator annotator preserving `--lock` ECO designators, atomically rewriting every wire/bus/stub/staircase/noConnect reference, and emitting `refdes_remap.json`.
- `scripts/sch_variant_gen.py` (`eda_skill.py sch-variant`): Schematic assembly variant & DNP (`Do Not Populate`) manager generating variant-specific `BOM_<variant>.csv`, `dnp_config_<variant>.json`, and side-by-side `SCH_VARIANTS_MATRIX.md`.
- `scripts/eda/sch_dnp_and_bom_attrs.js`: Safe EasyEDA Pro live DNP (`Add into BOM = No`, `Convert to PCB = Yes`) & variant `Value` attribute syncer via `updateAttribute`.
- Upgraded `scripts/sch_plan_lint.py` SVG blueprint renderer with family color-coded component glyphs (`U*`/`J*`/`R*`/`C*`/`D*`/`Q*`/`L*`), LCSC sub-labels, `DNP` red slash markers, and structured Title Block summary; refreshed `examples/esp32-s3-epaper/sch_plans/P1_preview.svg` & `hardware_portal.html`.

## [v3.8.0] - 2026-12-06
### Added
- `scripts/sch_netclass_gen.py` (`eda_skill.py sch-netclass`): Automatic Schematic-to-PCB Net-Class & routing constraint generator (`GND`, `POWER_HIGH`, `POWER_LOGIC`, `DIFF_90R_USB`, `DIFF_120R_FIELD`, `RF_50R`, `CLK_XTAL`, `ANALOG_SENSITIVE`, `I2C_OD`, `SIGNAL_STD`) using IPC-2221 widths from `design_spec.json`, emitting `sch_net_classes.json` & `SCH_NET_CLASSES.md`.
- `scripts/sch_netlist_gen.py` (`eda_skill.py sch-netlist`): Offline declarative schematic-to-Protel 2.0 (`.net`) & SPICE (`.cir`) netlist compiler enabling `netlist_audit.py` and `erc_topology_audit.py` execution BEFORE launching `lceda-pro`.
- `scripts/eda/sch_netlabel_hygiene.js`: Live EasyEDA Pro multi-page NetFlag 10-grid alignment, Power/GND flag orientation & cross-sheet signal port auditor.
- Wired Stages `4d`–`4e` into `concept_pipeline.py`, updated `references/02-schematic-rules.md`, and refreshed `examples/esp32-s3-epaper/`.

## [v3.7.0] - 2026-12-06
### Added
- `scripts/sch_erc_matrix.py` (`eda_skill.py sch-erc`): Pin-direction ERC compatibility matrix (catches `OUTPUT`↔`OUTPUT` driver contention, `POWER_OUT`↔`POWER_OUT` rail fights, undriven `INPUT`s), mixed-voltage domain crossing audit (`bus_v` vs `mcu_vdd_v` without `ft_5v`/`level_shifter`), and differential-pair leg completeness/symmetry audit (`SCH_ERC_MATRIX_REPORT.md`), wired into `concept_pipeline.py` Stage `4c`.
- Expanded `scripts/sch_subcircuit_gen.py` from 15 to **20 production schematic sub-circuits**, adding `oled_i2c_fpc`, `motor_hbridge` (DRV8833), `audio_i2s_amp` (MAX98357A Class-D), `opamp_buffer` (LMV358 + RC), and `can_transceiver` (TJA1051T/3 + split 120 Ω termination + TVS).
- Upgraded `scripts/eda/build_sch_sheet.js` to stamp optional `titleBlock` metadata and `notes[]` engineering callout boxes, and added `scripts/eda/sch_title_block.js` to uniformly stamp `Title`/`Revision`/`Author`/`Date`/`Sheet i / N` across all EasyEDA Pro schematic pages.

## [v3.6.0] - 2026-12-06
### Added
- Expanded `scripts/sch_subcircuit_gen.py` from 10 to **15 production schematic sub-circuits**, adding `uart_usb_bridge` (CH340C + dual S8050 DTR/RTS auto-reset), `spi_flash_sd` (W25Q64 + 33Ω SCK damping + CS/WP/HOLD pull-ups), `adc_battery_sense` (100k/100k VBAT divider + 100nF), `level_shifter` (2-ch bidirectional 3V3↔5V BSS138), and `status_leds_keys` (Power/User LEDs + RC-debounced tactile switch), all auto-wired into `spec-to-plan`.
- `scripts/sch_net_tracer.py` (`eda_skill.py sch-trace`): Multi-page schematic signal fanout tracer (`trace`), BFS component-to-component signal path finder (`path`), and zero-CDN Interactive Schematic Signal Explorer (`sch_explorer.html`), now emitted automatically by `concept_pipeline.py` (Stage `6b`) and linked in `hardware_portal.html`.
- `scripts/eda/sch_auto_annotate_and_clean.js`: Live EasyEDA Pro multi-page schematic hygiene script performing unannotated/duplicate designator checks, safe passive MPN `Name` decluttering via `updateAttribute`, zero-length wire detection, and immediate `SCH_Drc.check`.
- Enhanced `scripts/sch_plan_lint.py` with shorted 2-pin passive detection (pins 1 & 2 tied to the same net) and a `0–100` Schematic Readability Score.

## [v3.5.0] - 2026-12-06
### Added
- `scripts/bom_diff.py` (`eda_skill.py bom-diff`): BOM revision diff (`diff`: added/removed/qty-changed SKUs & designator-level substitutions -> `BOM_DIFF_REPORT.md`) and multi-board procurement consolidator (`merge`: deduplicates SKUs across boards with configurable SMT feeder attrition buffer).
- `scripts/thermal_enclosure_calc.py` (`eda_skill.py thermal`): System-level enclosure steady-state temperature rise calculator (`enclosure`: plastic/aluminum, sealed/vented, JEITA 45 °C LiPo ceiling guard) and heatsink sizing solver (`heatsink`: computes max `R_th_sa` & flags impossible thermal budgets).
- `scripts/eda/pcb_pre_fab_checklist.js`: Read-only final pre-Gerber `lceda-pro` manufacturing readiness gate auditing board outline closure, designator annotation/uniqueness, optical fiducials, silkscreen DFM, copper pours, ratlines, and PCB DRC violations.

## [v3.4.0] - 2026-12-06
### Added
- `scripts/pcba_quote_est.py` (`eda_skill.py quote`): Turnkey JLCPCB-style PCBA batch cost & unit landed COGS estimator across `5 / 10 / 50 / 100 / 500` units (bare PCB, SMT setup/stencil/joints/extended feeders, volume BOM, shipping) with `PCBA_QUOTE_ESTIMATE.md` and stacked-bar `pcba_cost_curve.svg`.
- `scripts/rf_hs_calc.py` (`eda_skill.py rf-calc`): RF `antenna` wavelength/quarter-wave/keepout/EMI via-pitch solver, high-speed `timing` critical-length & skew calculator, and Friis wireless `link-budget` LOS/indoor range validator.
- `scripts/project_audit.py` (`eda_skill.py audit-project`): Unified single-command pre-fab completeness (13 core deliverables) & 5-gate live engineering sign-off auditor emitting a `0–100` Maturity Score (`A+`–`F`) and `PROJECT_AUDIT_CERTIFICATE.md`.
- Wired `quote` (Stage `8l`) and `audit-project` (Stage `11`) into `concept_pipeline.py` and refreshed `examples/esp32-s3-epaper/` (`100/100 Grade A+`) + `hardware_portal.html`.

## [v3.3.0] - 2026-12-06
### Added
- `scripts/harness_gen.py` (`eda_skill.py harness`): External connector pinout, color-coded wire-harness spec & LiPo JST-PH polarity-hazard generator emitting `HARNESS_SPEC.md` and `harness_pinout.svg`.
- `scripts/reliability_audit.py` (`eda_skill.py reliability`): Component voltage/thermal derating auditor (IPC-9592 MLCC voltage headroom + worst-case `T_j`) and Telcordia SR-332 parts-count FIT/MTBF & 1-yr/3-yr field survival estimator (`RELIABILITY_REPORT.md`).
- Upgraded `scripts/project_portal.py` with one-click `Copy` buttons on every Firmware/3D CAD code block, embedded `enclosure.scad` & `bench_test_log.csv` inspection, `Open Interactive iBOM` quick-launch button, and `Print / PDF` export.
- Wired Stages `8j`–`8k` into `concept_pipeline.py` and refreshed `examples/esp32-s3-epaper/` + `hardware_portal.html`.

## [v3.2.0] - 2026-12-06
### Added
- `scripts/ibom_gen.py` (`eda_skill.py ibom`): Zero-CDN Interactive BOM & hand-soldering PCB workbench (`ibom.html`) supporting both Pre-EDA (`pcb_placement_plan.json`) and Post-EDA (`PickAndPlace.csv`), with grouped BOM search, click-to-highlight neon footprints, Pin-1 dots, mirrored Bottom bench flip, and `localStorage` placement progress.
- `scripts/dcdc_calc.py` (`eda_skill.py dcdc`): Switching `buck` and `boost` DC-DC power-stage solver computing standard E6 power inductors, peak/saturation current (`I_sat >= 1.3× I_peak`), RMS current, MLCC DC-bias derated output capacitance, Schottky/MOSFET ratings, and boost `D > 85%` instability guards.
- `scripts/enclosure_scad_gen.py` (`eda_skill.py enclosure`): Parametric 3D-printable two-piece OpenSCAD enclosure generator (`enclosure.scad`) with aligned PCB standoffs, auto-detected edge-connector port cutouts, lid snap lip, display viewing window, and buzzer acoustic vents.
- Wired `ibom.html` & `enclosure.scad` into `concept_pipeline.py` (Stages `8h`–`8i`) and refreshed `examples/esp32-s3-epaper/`.

## [v3.1.0] - 2026-12-06
### Added
- `scripts/power_tree_audit.py` (`eda_skill.py power-tree`): Hierarchical power-rail DAG auditor with bottom-up cascaded converter current propagation (`LDO`/`BUCK`/`BOOST`), LDO dropout violation detection, peak `T_j` thermal margin checking, `POWER_TREE_REPORT.md`, and vector `power_tree.svg`.
- `scripts/emc_esd_audit.py` (`eda_skill.py emc-audit`): External-port ESD/TVS, input PPTC/fuse, inductive flyback diode, RF keepout & stackup return-path auditor (`EMC_ESD_AUDIT.md`) plus exact IPC-2221B Table 6-1 clearance & IEC-60664-1 Pollution Degree 1/2/3 creepage calculator.
- `scripts/bringup_testplan.py` (`eda_skill.py testplan`): Tailored Day-1 lab bench bring-up & production QC sheet generator (`BRINGUP_TEST_PLAN.md` + `bench_test_log.csv`) covering cold-board short checks, auto-sized bench PSU current limits, rail voltage windows, expected 7-bit I2C sensor address map, and thermal soak acceptance.
- Wired all three stages (`8e`–`8g`) into `concept_pipeline.py` and refreshed `examples/esp32-s3-epaper/` + its unified `hardware_portal.html`.

## [v3.0.0] - 2026-12-06
### Added
- `scripts/project_portal.py` (`eda_skill.py portal`): Single-file, zero-CDN Interactive Hardware Engineering Portal (`hardware_portal.html`) aggregating power rails, MCU pin-mux, inline SVG blueprints, searchable BOM, copyable firmware headers & bring-up smoke tests, and all Markdown engineering reports in one tabbed browser workbench.
- `scripts/analog_calc.py` (`eda_skill.py analog`): Everyday embedded analog circuit solver covering `rc-filter` (`fc`/`tau`/E24), `adc-sense` battery/rail voltage dividers, `shunt` current-sense resistor & INA gain sizing, and NXP UM10204 `i2c-pullup` bounds.
- Upgraded `scripts/concept_pipeline.py` to a 10-stage full-stack Pre-EDA compiler now automatically emitting `board_mech.dxf`, `FAB_SPEC_NOTES.md`, `firmware/bringup_smoke.py`/`.ino`, and `hardware_portal.html` in a single command; refreshed `examples/esp32-s3-epaper/hardware_portal.html`.

## [v2.9.0] - 2026-12-06
### Added
- `scripts/eco_pipeline.py` (`eda_skill.py eco-run`): One-shot Mode B ECO orchestrator with `plan` (compiles `sch_eco.json`, enforces lock conflict exit 2, emits `pcb_unlock.json`, finds freezone slots, writes `ECO_EXECUTION_PLAN.md`) and `verify` (runs UID guard, netlist diff, lock diff guard, visual PCB displacement diff, Gerber visual diff, budget delta & `ECO_SIGNOFF_REPORT.md`).
- `scripts/battery_power_calc.py` (`eda_skill.py batt-calc`): Portable IoT 1S LiPo duty-cycle runtime calculator (with LDO high-`I_q` trap detector & target-days validation) and TP4056 safe `<= 0.5C` `R_PROG` E24/JLC Basic resistor + worst-case `T_j` thermal solver.

## [v2.8.0] - 2026-12-05
### Added
- `scripts/bom_risk_audit.py` (`eda_skill.py bom-risk`): Production supply-chain & assembly DFA risk auditor scoring stock buffers (`5×`), single-SKU cost concentration, blind-joint BGA/LGA/0201 packages, and mixed THT+SMD wave/hand-solder surcharges.
- `scripts/bringup_fw_gen.py` (`eda_skill.py fw-smoke`): Tailored MicroPython (`bringup_smoke.py`) & Arduino C++ (`bringup_smoke.ino`) first-power-on smoke-test generator automatically exercising every declared I2C bus scan, SPI CS idle-high state, buzzer PWM chime, and serial heartbeat.
- Enriched `examples/esp32-s3-epaper/` with live-generated `board_mech.dxf`, `FAB_SPEC_NOTES.md`, `panel_preview.svg`, `BOM_RISK_REPORT.md`, `bringup_smoke.py`, and `bringup_smoke.ino` (17 end-to-end showcase artifacts).

## [v2.7.1] - 2026-12-05
### Fixed
- Enforced UTF-8 subprocess decoding (`encoding="utf-8"`, `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`) in `self_test.py`, `run_gate.py`, `concept_pipeline.py`, and `pcb_signoff_pack.py` so `windows-latest` runners with non-UTF-8 `cp1252` default locales never hit `UnicodeDecodeError`.

## [v2.7.0] - 2026-12-05
### Added
- `scripts/pcb_signoff_pack.py` (`eda_skill.py pcb-signoff`): One-shot PCB Manufacturing Sign-Off & Handover Packager running Gerber/Layer DFM, Physical Layout, Copper SI/PI, PDN IR-Drop/Thermal, 3D Z-Height, and Panelization checks while generating `jlc_smt/`, `gerber_viewer.html`, `assembly_map.html`, `board_mech.dxf`, `FAB_SPEC_NOTES.md`, `panel_preview.svg`, and `PCB_SIGNOFF_REPORT.md` in one shot.
- `scripts/eda/pcb_stamp_banner.js`: Collision-checked silkscreen title/revision/date banner stamper (`>= 42/7 mil`) placing factory-grade board markings in the clearest pad-free silkscreen area.

## [v2.6.0] - 2026-12-05
### Added
- `scripts/gerber_diff.py` (`eda_skill.py gerber-diff`): Before-vs-After Gerber ZIP copper, pad-flash, drill & `.GKO` board-outline visual diff comparator generating zero-CDN interactive gray/green/red HTML5 diff viewers for Mode B ECO sign-off.
- `scripts/pcb_dxf_export.py` (`eda_skill.py pcb-dxf`): Zero-dependency AutoCAD R12 (`AC1009`) ASCII `.DXF` mechanical interface exporter emitting `BOARD_OUTLINE`, `MOUNTING_HOLES`, `EDGE_CONNECTORS`, and `COMPONENTS_TOP`/`BOT` layers for SolidWorks/Fusion 360/FreeCAD enclosure design.
- `scripts/eda/pcb_set_rules.js`: Declarative JLCPCB 2L/4L PCB DRC rule preset injector (`JLC_4L_STD` / `JLC_2L_STD`) configuring trace, clearance, via, and board-edge rules before autorouting.

## [v2.5.0] - 2026-12-05
### Added
- `scripts/pcb_fab_rules.py` (`eda_skill.py pcb-fab`): IPC-2221B Table 6-1 voltage clearance calculator (`5V`–`500V+`), via annular-ring & drill aspect-ratio DFM checker against JLCPCB tiers, and factory-ready `FAB_SPEC_NOTES.md` generator.
- `scripts/pcb_mech_check.py` (`eda_skill.py pcb-mech`): 3D PCB Z-height envelope & mechanical enclosure clearance auditor computing per-side and total stack heights and flagging tall governing components.
- `scripts/eda/pcb_gnd_via_fence.js`: Clearance-verified EMI perimeter `GND` via-fence stitcher (`pitch = 5.0mm < λ/20 @ 2.4GHz`) automatically avoiding pads, tracks, holes, and RF antenna keepouts.

## [v2.4.0] - 2026-12-05
### Added
- `scripts/gerber_svg_preview.py` (`eda_skill.py gerber-view`): Zero-CDN offline RS-274X Gerber (`D01`/`D03`/`G36`) & Excellon `.DRL` multi-layer visual viewer outputting interactive HTML5 layer-toggle inspectors and composite SVGs directly from real manufacturing Gerber ZIPs.
- `scripts/pcb_assembly_map.py` (`eda_skill.py pcb-asm`): Interactive Top & Mirrored-Bottom SMT Assembly Drawing & Pin-1/Cathode polarity inspection sheet with live designator/LCSC filtering and rotated orientation arrows.
- `scripts/eda/pcb_clean_drc.js`: Safe residual DRC auto-cleaner removing degenerate micro-stubs (`< 1 mil`), duplicate overlapping copper tracks, and redundant outer-layer `Slot Region` bridges on inner-plane nets while preserving locked copper.

## [v2.3.0] - 2026-12-05
### Added
- `scripts/eda/pcb_thermal_and_keepout.js`: Automated thermal via-array stitcher (`2×2`/`3×3` `GND` vias under hot power ICs) and RF antenna keepout zone copper/via intrusion auditor (protecting ESP32-S3 / BLE PCB antennas).
- `scripts/eda/pcb_add_testpoints.js`: Collision-checked bottom-side DFT SMD test-point (`TP*`) auto-placer for power rails, `NRST`, `SWDIO`/`SWCLK`, and `I2C` bring-up probing.
- `scripts/pcb_pdn_thermal.py` (`eda_skill.py pcb-pdn`): PCB PDN DC IR-drop (`<= 2%`), copper trace resistance, and parallel thermal via-array `T_j` reduction calculator & `pcb_snapshot.json` auditor.

## [v2.2.0] - 2026-12-05
### Added
- `scripts/eda/pcb_preroute_matrix.js`: Deterministic R×C LED/keypad matrix pre-router creating locked L1 horizontal rows + clearance-offset `12/24mil` fanout vias + locked L4 vertical columns prior to `KEEP` autorouting.
- `scripts/eda/pcb_add_fiducials.js`: Collision-checked 3-point asymmetric SMT optical fiducial placer (`1.0mm` bare copper pad, `>= 4.2mm` inside outline) per JLCPCB SMT guidelines.
- `scripts/pcb_panel_calc.py` (`eda_skill.py pcb-panel`): JLCPCB V-Cut vs Tab-Route panelization calculator checking `100×100mm` promo eligibility, panel area utilization, overhanging connector & brittle MLCC V-cut depaneling hazards, and emitting 2D SVG panel drawings.
- Wired `pcb_route_audit.py` automatically into `scripts/run_gate.py` (14th closed-loop gate when `pcb_snapshot.json` includes `netTrackStats`) plus targeted PI/SI remediation rules in `scripts/remediation_advisor.py`.

## [v2.1.0] - 2026-12-05
### Added
- `scripts/eda/pcb_autoroute_clean.js`: Turnkey 2L/4L `ULTRA_FAST` autorouting orchestrator automating the EasyEDA Pro v4.1.x 4-layer workaround (clear inner layers -> temporary 2L drop -> L1/L4 `KEEP` routing + polling -> 4L restore + solid inset `In1`/`In2` copper pours + ratline/DRC summary).
- `scripts/eda/pcb_silk_and_orient.js`: Live PCB verifier catching backwards edge connectors (`J*` SMD pads facing outward instead of inward) and auditing/auto-fixing JLCPCB minimum silkscreen stroke/height (`>= 6 / 32 mil`) and out-of-board clipping.
- `scripts/pcb_route_audit.py` (`eda_skill.py pcb-route`) + upgraded `scripts/eda/snapshot_pcb.js` (`netTrackStats`): Per-net routed copper SI/PI auditor verifying IPC-2221 power-rail width & via count, differential pair length-matching skew (`USB_DP`/`USB_DM`, `RS485_A`/`B`, `CAN_H`/`L`), crystal `OSC_IN`/`OSC_OUT` track length & via budget, SPI skew, and 4L inner-plane purity.

## [v2.0.0] - 2026-12-05
### Added
- `scripts/concept_pipeline.py` (`eda_skill.py pipeline`): One-shot end-to-end Pre-EDA Hardware Compiler turning a single Chinese/English product concept (or `design_spec.json`) into a complete verified hardware workspace (`design_spec.json`, audited multi-page `sch_plans/*_plan.json` + rich SVGs, `sch_net_index.md`, `sch_review_pack.md`, `pre_eda_bom.csv`, collision-free `pcb_placement_plan.json` + SVG floorplan, synced `firmware/board_pins.h`/`.py`, and `PIPELINE_SUMMARY.md`).
- `scripts/eda/create_pcb_outline.js`: Declarative EasyEDA Pro PCB board-outline (`layerId = 11`, optional chamfered corners), copper-layer count (`2`/`4`), and mounting-hole initializer consuming `design_spec.json` directly.

## [v1.12.0] - 2026-12-05
### Added
- `scripts/pcb_place_planner.py` (`eda_skill.py pcb-place`): Collision-free 2D PCB placement solver honoring `edge_connectors` (`lock: true`), mounting-hole keepouts, MCU core placement, XTAL/USB-frontend/decoupling proximity clustering, and `>= 2.0 mm` MLCC board-edge clearance, plus instant 2D SVG floorplan previews.
- `scripts/eda/apply_pcb_placement.js`: Lock-safe declarative EasyEDA Pro PCB placement bridge (`mm -> mil`, respects existing `primitiveLock: true`, auto-locks mechanical connectors).
- Enriched `examples/esp32-s3-epaper/` with live-generated `sch_plans/` (`P1`/`P2`), `sch_net_index.md`, `sch_review_pack.md`, `pre_eda_bom.csv`, `pcb_placement_plan.json`, and `pcb_plan_preview.svg`.
- Refined `sch_multipg_audit.py` and `erc_topology_audit.py` typo heuristics to whitelist intentional derived series-R / gate / drain node suffixes (`_G`, `_DRN`, `_FILT`, `_FB`, `_SW`).

## [v1.11.0] - 2026-12-05
### Added
- `scripts/sch_plan_diff.py` (`eda_skill.py sch-diff`): Declarative schematic GitOps diff engine comparing `before_plan.json` vs `after_plan.json`, enforcing `design_lock.json` protection (exit 2 on locked replace/remove), and compiling exact `Unique ID`-preserving `__SCH_ECO__` JSON directly for `scripts/eda/apply_sch_eco.js`.
- `scripts/sch_doc_gen.py` (`eda_skill.py sch-doc`): Automated Schematic Architecture & Peer-Review Pack generator emitting Power Distribution Tree Mermaid diagrams, Functional Block Signal-Interconnect Mermaid diagrams, full multi-sheet signal connectivity matrices, and block-tailored peer-review sign-off checklists.
- Enhanced `scripts/sch_plan_lint.py --preview-svg`: Now renders orthogonal pin-to-pin `connections`, Power/GND `NetFlag` dots/labels, and `sideStubs`/`staircases` fanout markers directly in offline blueprint SVGs.

## [v1.10.0] - 2026-12-05
### Added
- **MCU Core & Geometry-Aware Auto-Fanout Compiler** in `scripts/sch_subcircuit_gen.py` (`spec-to-plan --parts-geom`): Automatically places the MCU (`U1`) with exact `odd5`/`even10` parity, routes allocated left/right pins to horizontal `sideStubs`, top/bottom pins to horizontal-first `staircases`, merges `VDD`/`3V3` & `GND` pins into single-flag buses, and marks every unallocated pin in `noConnects`.
- **Safe Multi-Page Creation & `sideStubs` Rendering** in `scripts/eda/build_sch_sheet.js`: Automatically creates missing target pages (`P2+`) instead of clobbering `P1`, draws crisp horizontal `sideStubs`, and reports full placement/wiring/NC metrics.
- **Pin-Short & NoConnect Conflict Detection** in `scripts/sch_plan_lint.py`: Catches same `DESIGNATOR.PIN` driven by multiple distinct nets or simultaneously wired and marked `noConnect` offline before calling `lceda-pro`.
- `scripts/sch_bom_extract.py` (`eda_skill.py sch-bom`): Pre-EDA schematic BOM CSV extractor (`jlc_stock_check.py` / `bom_optimizer.py` ready) and reference-designator hygiene/numbering-gap auditor across multi-page schematic blueprints.

## [v1.9.0] - 2026-12-05
### Added
- `scripts/sch_multipg_audit.py` (`eda_skill.py sch-multipg`): Multi-page schematic cross-sheet consistency auditor catching duplicate designators across pages, split power-rail aliases (`3V3` vs `3.3V`), near-miss cross-sheet signal typos (`L_COM0` vs `L_CMO0`), and incomplete cross-sheet indexed buses, plus Markdown + Mermaid sheet-interconnect index generation (`--write-index`).
- Expanded `scripts/sch_subcircuit_gen.py` from 6 to **10 verified hardware sub-circuits** (adding `lipo_charger` TP4056 + P-MOS/SS34 power-path, `buck_dcdc` SY8089AAAC synchronous buck, `mosfet_driver` AO3400A + flyback + 10k gate PD, and `rs485_can` SP3485EN + 120R + SM712 TVS), with automatic multi-sheet 2D shelf packing and a new `spec-to-plan` compiler turning `design_spec.json` directly into conflict-free multi-page `sch_page_plan.json` files.
- Upgraded `scripts/erc_topology_audit.py` with 4 deeper netlist checks (Checks 8–11): split power-rail alias detection, near-miss net-name typo detection, MOSFET (`Q*`) gate pulldown/bias hygiene, and USB differential pair ESD/series-protection verification.

## [v1.8.0] - 2026-12-05
### Added
- `scripts/sch_subcircuit_gen.py` (`eda_skill.py sch-gen`): Parametric schematic sub-circuit compiler auto-generating 6 standard blocks (`usbc_power`, `xtal_hse`, `decoupling_bank`, `swd_reset_boot`, `i2c_pullups`, and full A3 `led-matrix` pages) ready for `sch_plan_lint.py` and `build_sch_sheet.js`.
- `scripts/sch_plan_lint.py --parts-geom`: Offline cross-check of every `DESIGNATOR.PIN` reference and `odd5`/`even10` anchor parity against real EasyEDA symbol geometry from `inspect_parts_geometry.js`.
- `scripts/eda/apply_sch_eco.js`: Surgical Mode B schematic ECO executor (`replace` preserving `Unique ID` + 1.5s async settle + incremental add/remove + inline UID drift check).

## [v1.7.0] - 2026-12-05
### Added
- `resources/sch_page_plan.template.json` & `scripts/sch_plan_lint.py` (`eda_skill.py sch-lint`): Declarative schematic page-plan contract, offline linter (10-grid, overlaps, title-block intrusion, NetFlag collisions, pin ref integrity), and instant SVG blueprint previewer.
- `scripts/eda/build_sch_sheet.js`: Data-driven EasyEDA Pro schematic page builder executing chunked placement, parity alignment, pin readback, orthogonal wiring, T-junction-split buses, horizontal staircases, `hideName`, and `setNoConnect`.
- `scripts/eda/audit_sch_aesthetics.js`: Live schematic readability & aesthetic self-checker catching stacked flags, symbol overlaps, title-block intrusion, vertical label rotation risks, and stub-only island ratios.
- Expanded `references/02-schematic-rules.md` with the 4-step declarative schematic pipeline and Anti-Pattern vs Golden-Pattern gallery.

## [v1.6.0] - 2026-12-05
### Added
- `scripts/impedance_calc.py` (`eda_skill.py imp`): Hammerstad-Jensen / edge-coupled microstrip controlled-impedance calculator preloaded with official JLCPCB 2L/4L stackups (`JLC3313`, `JLC2116`, `JLC7628`, `JLC2L`) for 50 Ω RF, 90 Ω USB 2.0, and 100 Ω differential pairs.
- `scripts/eda/audit_pcb_rules.js`: Read-only pre-export live PCB auditor checking copper layer track distribution, inner-plane track hygiene, min via/trace rules, remaining ratlines, and categorized DRC violations.

## [v1.5.0] - 2026-12-05
### Added
- `scripts/eco_visual_diff.py` (`eda_skill.py eco-diff`): Before-vs-After PCB ECO placement displacement comparator generating an interactive HTML5 SVG overlay map with amber displacement vector arrows, green added markers, red removed markers, and gold locked-part verification rings.

## [v1.4.0] - 2026-12-05
### Added
- `scripts/design_review_score.py`: Transparent 0–100 5-pillar Hardware Readiness & Design-Margin Scorecard (`A+`..`F`), integrated into `run_gate.py`, Markdown reports, HTML5 review dashboard, and `eda_skill.py score`.
- `.github/workflows/release.yml`: Automatic GitHub Release creation with downloadable skill ZIP + `.sha256` checksum on every `v*.*.*` tag push.
- `examples/esp32-s3-epaper/`: Browsable end-to-end generated reference outputs (`design_spec.json`, `sch_floorplan.json`, `board_pins.h`, `board_pins.py`).

## [v1.3.0] - 2026-12-05
### Added
- `scripts/gen_board_header.py`: Hardware-to-Firmware pinout generator (`board_pins.h` C/C++ header + `board_pins.py` MicroPython module) with `--verify-net` cross-checking against real exported Protel 2.0 `.net` netlists to eliminate hardware/firmware pin drift across ECO revisions.
- `scripts/eda_skill.py`: Unified single-entrypoint CLI dispatcher (`list` + 26 short subcommands forwarding to every underlying script).

## [v1.2.0] - 2026-12-05
### Added
- `scripts/concept_to_spec.py`: One-sentence Chinese/English hardware concept compiler generating `spec_budget_audit`-, `pinmux_audit`-, and `sch_layout_planner`-ready `design_spec.json` files + Markdown decomposition summaries.
- `.gitattributes`: Enforces consistent LF line endings across Windows, macOS, and Linux checkouts.
- `CHANGELOG.md`: Structured semantic version history.

## [v1.1.0] - 2026-12-05
### Added
- `scripts/pcb_freezone_finder.py`: 2D occupancy-grid collision-free placement slot finder for Mode B ECO additions (supports `--near <anchor>` proximity sorting).
- `scripts/eda/pcb_stitch_islands.js`: Clearance-verified (`>= 23 mil` L1+L4) inner-plane stitching via helper for disconnected power/GND islands.

## [v1.0.0] - 2026-12-05
### Added
- Complete Mode A (Concept-to-Fab) & Mode B (Surgical Incremental ECO) Agent Skill orchestrator (`SKILL.md`), 7 reference guides, 1 worked walkthrough, and 3 JSON/Markdown contract templates.
- 13-dimensional closed-loop self-check & self-healing engine (`run_gate.py`, `remediation_advisor.py`, `erc_topology_audit.py`, `pcb_layout_audit.py`, `gerber_dfm_audit.py`, `gerber_layer_audit.py`, `dft_bringup_audit.py`, `visual_png_audit.py`, `netlist_audit.py`, `lock_diff_guard.py`, `spec_budget_audit.py`, `pinmux_audit.py`, `eco_planner.py`).
- Construction-time schematic helpers (`inspect_parts_geometry.js`, `sch_geometry_lib.js`, `sch_layout_planner.py`), cross-platform `eda_invoke.py`, interactive HTML5 SVG dashboard (`render_dashboard.py`), BOM cost-at-scale optimizer (`bom_optimizer.py`), and SHA-256 factory release packager (`release_pack.py`).
- Cross-platform GitHub Actions CI matrix (`ubuntu-latest` + `windows-latest`, Python `3.10` & `3.12`) with zero external Python dependencies.
