# Connector Pinout & Wire-Harness Specification — ESP32-S3 E-Paper Desk Widget

- **Total Connectors / Headers**: `4`
- **Wire Gauge Guidance**: `22–24 AWG` for power rails (`VBUS`/`VBAT`/`5V`/`GND`), `26–28 AWG` for signal buses (`I2C`/`SPI`/`UART`).

## `HDR_DBG` — DBG Interface Header (from design_spec) (`LCSC: -`)

| Pin | Net / Signal | Recommended Wire Color |
| --- | --- | --- |
| `1` | `3V3` | Orange |
| `2` | `UART_TX (TXD0)` | Green |
| `3` | `UART_RX (RXD0)` | Purple |
| `4` | `GND` | Black |

## `HDR_I2C1` — I2C1 Interface Header (from design_spec) (`LCSC: -`)

| Pin | Net / Signal | Recommended Wire Color |
| --- | --- | --- |
| `1` | `3V3` | Orange |
| `2` | `I2C1_SDA (GPIO8)` | Blue |
| `3` | `I2C1_SCL (GPIO9)` | Yellow |
| `4` | `GND` | Black |

## `HDR_SPI1` — SPI1 Interface Header (from design_spec) (`LCSC: -`)

| Pin | Net / Signal | Recommended Wire Color |
| --- | --- | --- |
| `1` | `3V3` | Orange |
| `2` | `SPI1_CS (GPIO10)` | Purple |
| `3` | `SPI1_SCK (GPIO12)` | Yellow |
| `4` | `SPI1_MOSI (GPIO11)` | Blue |
| `5` | `SPI1_MISO (GPIO13)` | Green |
| `6` | `GND` | Black |

## `J_BAT` — 1S LiPo Battery JST-PH 2.0mm (2-Pin) (`LCSC: C131337`)

| Pin | Net / Signal | Recommended Wire Color |
| --- | --- | --- |
| `1` | `VBAT (+3.0..4.2V)` | Red |
| `2` | `GND (-)` | Black |

> **WARNING**: CRITICAL: Verify JST-PH 2.0mm Red(+)/Black(-) polarity with DMM before plugging LiPo! Off-the-shelf battery packs vary by vendor.
