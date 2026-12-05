# PCB Fabrication Specification Notes — ESP32-S3 E-Paper Desk Widget

Include this file inside the final Gerber release archive (`README_FAB.md`) for fabrication clarity.

| Parameter | Specification |
| --- | --- |
| **Board Dimensions** | `70.0 mm × 50.0 mm` (±0.2 mm routed outline on `.GKO`) |
| **Copper Layers** | `4` layers (`L1 Signal / In1 GND / In2 5V / L4 Signal`) |
| **Base Material** | FR-4 TG155 (RoHS / UL 94V-0) |
| **Finished Thickness** | `1.6 mm` (±10%) |
| **Copper Weight** | Outer `1 oz (35 µm)`, Inner `0.5 oz (17.5 µm)` (4L) |
| **Impedance Stackup** | JLC04161H-3313 controlled impedance (50Ω SE / 90Ω USB diff) |
| **Solder Mask / Silkscreen** | Green LPI Solder Mask / White Silkscreen (both sides) |
| **Surface Finish** | Lead-Free HASL (ENIG recommended for 0.4mm-pitch QFN/BGA) |
| **Min Trace / Space** | `>= 5 mil / 5 mil` (0.127 mm) |
| **Min Mechanical Via** | `0.30 mm` drill / `0.55–0.60 mm` pad (`12/24 mil`, tented) |
| **Workmanship Standard** | IPC-A-600 Class 2, 100% Flying-Probe Electrical Test (E-Test) |
