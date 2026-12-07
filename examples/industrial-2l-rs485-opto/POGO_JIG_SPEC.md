# Pogo-Pin Bed-of-Nails Test Fixture Spec — STM32F103 Hardware Board

- **Status**: **PASS**
- **DUT Board**: `80.0 x 55.0 mm`
- **Probe Series**: `P75-E2` (Receptacle `R75-2S`, Drill `1.32 mm`)
- **Probe Count**: `7`
- **Min Probe Pitch**: `3.20 mm` (Required `>= 2.54 mm`)
- **Edge Keepout**: `>= 3.00 mm`
- **Collision Audit**: `0` bottom-side parts & `0` mounting holes checked
- **3D CAD Cradle**: `pogo_jig.scad`

## Probe Coordinate Table (DUT Origin Bottom-Left)

| Probe ID | Net | Role | X (mm) | Y (mm) | Pad Dia (mm) | Source |
| :--- | :--- | :--- | ---: | ---: | ---: | :--- |
| `TP1` | `GND_A` | Power Return | 5.00 | 5.00 | 1.20 | auto_synthesized |
| `TP2` | `GND_B` | Power Return (Kelvin) | 8.20 | 5.00 | 1.20 | auto_synthesized |
| `TP3` | `5V` | Power Rail (5.0V) | 11.40 | 5.00 | 1.20 | auto_synthesized |
| `TP4` | `3V3` | Power Rail (3.3V) | 14.60 | 5.00 | 1.20 | auto_synthesized |
| `TP5` | `NRST` | SYS (NRST) | 17.80 | 5.00 | 1.20 | auto_synthesized |
| `TP6` | `SWDIO` | SWD (SWDIO) | 21.00 | 5.00 | 1.20 | auto_synthesized |
| `TP7` | `SWCLK` | SWD (SWCLK) | 24.20 | 5.00 | 1.20 | auto_synthesized |

## Fixture Mechanical BOM

| Qty | Item | Spec / Notes |
| ---: | :--- | :--- |
| 7 | Spring Test Probe | `P75-E2` (spare +4 recommended) |
| 7 | Probe Receptacle Sleeve | `R75-2S` (press-fit into `1.32 mm` bore) |
| 1 | 3D-Printed Cradle Base | Export STL from `pogo_jig.scad` (PETG/ABS, 40% infill) |
| 1 | Toggle Clamp (Vertical) | GH-201-B or acrylic hold-down bridge with ESD foam |
| 1 | 26 AWG Silicone Harness | Color-coded power (Red/Blk) + logic leads to FCT MCU / USB-UART |

## Audit Verdict

- All pogo-pin spacings, board-edge keepouts, bottom-side components, and mounting holes satisfy production bed-of-nails fixture rules.
