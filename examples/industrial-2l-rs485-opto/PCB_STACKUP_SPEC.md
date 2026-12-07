# PCB Stackup & Impedance Specification — STM32F103 Hardware Board

- **Fab Preset**: `JLC02161H` (2-Layer, `1.6 mm`, `Er=4.5`)
- **50Ω Single-Ended RF Width**: `2.95 mm`
- **90Ω USB Differential Pair**: `N/A (use 4L)`

| # | Layer | Type | Thickness (mm) |
| ---: | :--- | :--- | ---: |
| 1 | Top Soldermask | `mask` | 0.0150 |
| 2 | L1 Top Signal (1oz) | `copper` | 0.0350 |
| 3 | FR-4 Core (1.50mm) | `core` | 1.5000 |
| 4 | L2 Bottom GND/Signal (1oz) | `copper` | 0.0350 |
| 5 | Bottom Soldermask | `mask` | 0.0150 |

## Engineering Advisories

- **[WARN]** 2-layer stackup lacks continuous reference plane for USB/RF/CAN controlled impedance: strongly recommend 4-layer JLC04161H-7628
