# 需求核对与修复

先逐条对照用户原话和 `design_spec.json`。如果原话有蓝牙、传感器型号、模块接口或电源限制，规格却没有记录，先修订规格并明确假设。自动核对只能检查已进入规格且有对应规则的内容。

多行需求可用 `concept --concept-file requirements.txt --markdown` 先看解析结果。将板框尺寸、安装孔径、沿边坐标、数量和排除项与原文逐个对齐。查看 `project.unresolved_requirements` 中尚未落实的功能。涉及机壳或板边位置时，按[机械核对与试修](./17-board-fit.md)核实板框、钻孔、禁布圈、接口朝向及 DXF。

## 我该运行哪条命令？

```sh
python scripts/eda_skill.py coverage --draft draft
python scripts/eda_skill.py pipeline --from-draft draft --out-dir rechecked --require-coverage --json
```

第一条只读当前文件，在终端列出位号、物理引脚、预期网络和缺口。退出码 0 表示已列出的核对项全部符合，1 表示存在缺口，2 表示无法读取或解析输入。第二条从可编辑页重建，在新目录生成最新的网页和报告。若要更新规格并重新套用模板，改用 `--spec corrected.json` 并保留原版供比对。

| 观察结果 | 处理方法 |
| --- | --- |
| 草案文件丢失、混版或同时有布局冲突 | 用 `draft-check --draft draft --require-manifest` 确认差异，再按[草案试修与复验](./13-draft-repair.md)尝试恢复，保留原版本。 |
| 连通性通过，`missingFunctions` 有内容 | 找到缺少的器件或接错的引脚。例如指定 BME280，不能用 SHT40 顶替。补齐对应型号的符号、封装和接线后复查。 |
| `unverifiedFunctions` 有内容 | 只有料号或部分网络的证据。对照实际符号和数据手册，不要删掉需求以消除提示。 |
| 单面装配或板面分配 | 明确写“仅顶面贴装”或“仅底面贴装”，也可在 `mechanical_and_stackup.assembly_side` 指定 `Top` 或 `Bottom`。单面贴装与铜层数独立。没有空间时保留未放置器件，不自动翻面。旧规格里按器件类别描述的分配需按实际位号复核。 |
| 有 `design_lock.json` | 检查锁定位置、板框、铜层数和锁定网络，复查预算上限。内层走线需看 PCB 快照。估算值不能替代实测和采购记录。 |
| `artifactIssues` 有内容 | 核对位号、料号和网络端点。导出的 `pre_eda.net` 必须可从这些页逐字重建，手工改过的网表应先与源页对账。第三方网表用 `gate --net board.net` 检查。 |
| 新旧文件混用 | 报告以输入文件的 SHA-256 绑定版本。改过输入后重新运行，避免沿用旧报告。 |
| `mismatchedDeliverables` 有内容 | 对照生成文件与现有文件。原理图与实物定义可信时，用下方的 `trial-handoff` 在副本里重建。 |
| `coveragePassed` 为真，`handoffPassed` 为假 | 先看 `reviewItems` 和 `connectivityWarnings`。接口接线可核对，模块型号或保护电路仍可能缺少证据。 |

对自定义外设，可以在对应的 `functional_blocks` 元素中提供经核实的 `lcsc_id` 和 `expected_pins`，例如 `{"1":"SDA","2":"SCL"}`。键必须是该符号的实际脚号，值是该设计的网络名。这里只核对列出的连接，内置专用规则优先。

## 交付文件怎么试修？

```sh
python scripts/eda_skill.py trial-handoff --draft draft --out-dir trial-delivery --json
```

输入是由 `pipeline` 生成的草案。输出目录必须是原目录之外的新路径。命令先在内存里生成预期文件，比较线束、地址表、上电计划、EMC 报告、布局预览、DXF 和固件。发现差异时，调用 `pipeline --from-draft` 从原理图页和布局重建。重新读回候选，检查复验记录与文件哈希，核对规格、原理图、BOM、网表和布局，拒绝新增问题。不会改写原件或自动迁移用户代码和实测日志。

| `trial.json` 中的决定 | 如何处理 |
| --- | --- |
| `keep` | 对照 `changes.html` 和 `correctedFiles`。检查 `recheck.reviewItems`，再打开 `candidate/hardware_portal.html`。识别到的手写固件和已填测试表另存到 `preserved/`，按 `manualReview` 逐份核对后再决定如何合并。 |
| `discard` | 只保留报告。查看 `reason`、`before` 和可用的 `recheck`，先解决源文件矛盾或缺失的约束。 |
| `unchanged` | 生成文件已匹配，无需副本。默认路径只做只读比对。完整复验可用 `pipeline --from-draft draft --out-dir checked --require-handoff --json`。 |

`--strict-warnings` 阻断连通性警告。`--require-handoff` 还要求需求和文件核对通过、总线与固件映射明确、EMC 检查没有待确认项。`keep` 表示可保留这份试修结果。`handoffPassed` 仅描述离线检查。编译、上电、实物验收、DRC 和制造签核都要单独取证。试修的差异页可能含有原固件片段，向外分享前请检查内容。

收到完整试修目录时，运行 `draft-check --trial trial-delivery --recheck`。有试修前的原稿时改用 `--original draft` 重放并比对。旧版 `trial-handoff` 缺少完整收件清单时，用 `draft-check --draft trial-delivery/candidate --recheck` 复核候选，另行核对原始手工文件。测试表另存成功后可用 [`bench-check --trial trial-delivery`](./15-bench.md) 核对读数。

### 例子 · OLED 模块地址

“外接 I²C OLED”只确定了接口类型。若已确认模块地址，需求中可写 `SSD1306 OLED 地址 0x3D`。使用现有规格时，可在 `design_spec.json` 顶层增加 `i2c_devices`，用 `block` 指向原有功能块。

```json
{
  "i2c_devices": [
    {"block": "OLED Display", "part": "SSD1306", "bus": "I2C1", "addr7": "0x3D"}
  ]
}
```

地址使用 7 位十六进制字符串或整数。只覆盖匹配的功能块，其他传感器继续参加同一总线的冲突检查。有多个候选器件、未指定控制器或地址冲突时，先核对实物与数据手册。需要改变原理图时，回到可编辑页处理。切勿为通过复验而填写未经确认的地址。

### 固件验证

支持的目标会生成 `firmware/platformio.ini` 和 `firmware/src/main.cpp`。例如 STM32F103C8T6 草案使用 [PlatformIO genericSTM32F103C8](https://docs.platformio.org/en/latest/boards/ststm32/genericSTM32F103C8.html)。已单独安装 PlatformIO 时，可在草案目录执行 `pio run --project-dir firmware` 只做编译。核对实际时钟、内存、串口与上传方式。仅供电的 USB-C 不能用作串口观察通道。

[STM32duino Wire](https://github.com/stm32duino/Arduino_Core_STM32/blob/main/libraries/Wire/src/Wire.h#L125-L165) 在 `begin()` 前配置数据和时钟引脚。[MicroPython STM32 端口](https://github.com/micropython/micropython/blob/master/ports/stm32/pin.c#L45-L48) 保留端口字母。运行前先确认实际固件提供 `Pin.cpu.B6`、`Pin.cpu.B7` 及 `SoftI2C`。[引脚标识随移植端而异](https://docs.micropython.org/en/latest/library/machine.Pin.html)。遇到 `REVIEW`、`#error` 或无法确认目标板时先停下，不能直接烧录。

ESP32-S3 模板选用 [C2913202](https://jlcpcb.com/partdetail/C2913202)。[乐鑫模组手册](https://www.espressif.com/sites/default/files/documentation/esp32-s3-wroom-1_wroom-1u_datasheet_en.pdf#page=3)将 N16R8 列为 16 MB Quad SPI Flash 与 8 MB Octal SPI PSRAM。该型号使用 [PlatformIO Espressif 32 6.12.0](https://github.com/platformio/platform-espressif32/releases/tag/v6.12.0)，显式设置容量、分区与 `qio_opi`。[通用 DevKitC-1](https://docs.platformio.org/en/latest/boards/espressif32/esp32-s3-devkitc-1.html) 的默认内存配置不同。RP2040 工程按 [Pico 默认 Wire 引脚](https://github.com/arduino/ArduinoCore-mbed/blob/main/variants/RASPBERRY_PI_PICO/pins_arduino.h#L52-L53)检查映射。其他模块或定制板须按实际硬件复核。

## 原理图副本怎么验收？

按[原理图试修与重建](./10-rebuild.md)提供已核实的补线和真实几何。检查 `trial.json` 中的 `beforeRequirements` 和 `afterRequirements`。新引脚与已知接线冲突，或已核对功能退化时，候选页会被丢弃。局部补线成功后可能仍有其他缺口。用 `--from-draft`、`--schematic-trial` 和 `--require-coverage` 一起复验整体，必要时加 `--strict-warnings` 阻断连通性警告。

## 参考设计的依据和边界

| 核对对象 | 采用的范围 |
| --- | --- |
| [STM32F103C8T6](https://jlcpcb.com/partdetail/Stmicroelectronics-STM32F103C8T6/C8734) | 只套用 [ST 手册图 8](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=26) 的 LQFP48 引脚。只有单电源、无独立后备电源时才按 [AN2586](https://www.st.com/resource/en/application_note/an2586-getting-started-with-stm32f10xxx-hardware-development-stmicroelectronics.pdf#page=8) 将 VBAT 接主电源。 |
| [SHT40-AD1B-R2](https://jlcpcb.com/partdetail/Sensirion-SHT40_AD1BR2/C2909890) | 按 [Sensirion SHT4x 手册](https://sensirion.com/media/documents/33FD6951/6A7C10A0/HT_DS_Datasheet_SHT4x_V7.3.pdf#page=22) 核对 SDA、SCL、电源和地。订购表中 AD1B-R2 的地址为 `0x44`，BD1B-R2 为 `0x45`，CD1B-R3 为 `0x46`。更换订购码须重新核对料号与封装。 |
| OLED | 默认 [四针排针](https://jlcpcb.com/partdetail/125653-B_2100S04PA110/C124378) 外接 I²C 模块。假设顺序为 GND、3V3、SCL、SDA。屏幕本体需另行选购，核实接口电压、脚序和地址。 |
| USB-C | 仅供电时不生成数据通道。需要通信时用 `--parts-geom` 提供 [接口](https://jlcpcb.com/partdetail/Korean_HropartsElec-TYPE_C_31_M12/C165948) 和保护芯片真实符号。核对正反面触点、[两个独立下拉电阻](https://jlcpcb.com/partdetail/C25905) 及 [USBLC6-2SC6 两通道与供电](https://atta.szlcsc.com/upload/public/pdf/source/20210810/FBD75DE717D6D97BAC6DD7F2B5C09DCD.pdf#page=1)。还需按主控要求检查上拉、时钟、阻抗、回流路径和实际枚举。 |
| 晶振与输入保护 | 依据规格选择 [8 MHz](https://jlcpcb.com/partdetail/YangxingTech-X32258MSB4SI/C2682774) 或 [12 MHz](https://jlcpcb.com/partdetail/C9002) 的 20 pF 晶振、[500 mA](https://jlcpcb.com/partdetail/BHFUSE-BSMD0805_05012V/C2977522) 或 [750 mA](https://jlcpcb.com/partdetail/BHFUSE-BSMD0805_07512V/C883111) 的自恢复保险丝。另行复核寄生电容、起振裕量、工作温度和降额。 |

这些检查仅针对离线草案。打开实际工程后仍需核实名义引脚与焊盘的对应、ERC、PCB DRC、器件高度、EMC、物料可用性与生产导出。
