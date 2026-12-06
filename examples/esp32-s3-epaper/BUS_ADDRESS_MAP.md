# I2C 7-Bit Address Map & Serial Bus Allocation Audit

- **Audit Status**: **PASS** (I2C Devices: `1`, Collisions: `0`, SPI Buses: `1`)

## I2C Address Map (Firmware-Ready)

| Bus | Device | 7-Bit Addr | 8-Bit Write | 8-Bit Read | Alternate Addrs | Strapping Note |
| --- | --- | :---: | :---: | :---: | --- | --- |
| `I2C1` | **SHT30** (SHT30 Temp/Hum) | `0x44` | `0x88` | `0x89` | 0x45 | Pull ADDR pin HIGH for 0x45 |

## SPI Bus Summary

- **`SPI1`**: 4 pins (CS, MISO, MOSI, SCK), CS lines=1
