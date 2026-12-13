# 需求核对与修复

先逐条对照用户原话和 `design_spec.json`。如果原话有蓝牙、传感器型号、模块接口或电源限制，规格却没有记录，先修订规格并明确假设。自动核对只能检查已进入规格且有对应规则的内容。

## 我该运行哪条命令？

```sh
python scripts/eda_skill.py coverage --draft draft
python scripts/eda_skill.py pipeline --from-draft draft --out-dir rechecked --require-coverage --json
```

第一条只读当前文件，在终端列出位号、物理引脚、预期网络和缺口。退出码 0 表示已列出的核对项全部符合，1 表示存在缺口，2 表示无法读取或解析输入。第二条从可编辑页重建，在新目录生成最新的网页和报告。若要更新规格并重新套用模板，改用 `--spec corrected.json` 并保留原版供比对。

| 观察结果 | 处理方法 |
| --- | --- |
| 连通性通过，`missingFunctions` 有内容 | 找到缺少的器件或接错的引脚。例如指定 BME280，不能用 SHT40 顶替。补齐对应型号的符号、封装和接线后复查。 |
| `unverifiedFunctions` 有内容 | 只有料号或部分网络的证据。对照实际符号和数据手册，不要删掉需求以消除提示。 |
| `artifactIssues` 有内容 | 核对位号、料号和网络端点。导出的 `pre_eda.net` 必须可从这些页逐字重建，手工改过的网表应先与源页对账。第三方网表用 `gate --net board.net` 检查。 |
| 新旧文件混用 | 报告以输入文件的 SHA-256 绑定版本。改过输入后重新运行，避免沿用旧报告。 |

对自定义外设，可以在对应的 `functional_blocks` 元素中提供经核实的 `lcsc_id` 和 `expected_pins`，例如 `{"1":"SDA","2":"SCL"}`。键必须是该符号的实际脚号，值是该设计的网络名。这里只核对列出的连接，内置专用规则优先。

## 副本试修怎么验收？

按[原理图试修与重建](./10-rebuild.md)提供已核实的补线和真实几何。检查 `trial.json` 中的 `beforeRequirements` 和 `afterRequirements`。新引脚与已知接线冲突，或已核对功能退化时，候选页会被丢弃。局部补线成功后可能仍有其他缺口。用 `--from-draft`、`--schematic-trial` 和 `--require-coverage` 一起复验整体，必要时加 `--strict-warnings` 阻断连通性警告。

## 参考设计的依据和边界

| 核对对象 | 采用的范围 |
| --- | --- |
| [STM32F103C8T6](https://jlcpcb.com/partdetail/Stmicroelectronics-STM32F103C8T6/C8734) | 只套用 [ST 手册图 8](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=26) 的 LQFP48 引脚。只有单电源、无独立后备电源时才按 [AN2586](https://www.st.com/resource/en/application_note/an2586-getting-started-with-stm32f10xxx-hardware-development-stmicroelectronics.pdf#page=8) 将 VBAT 接主电源。 |
| [SHT40-AD1B-R2](https://jlcpcb.com/partdetail/Sensirion-SHT40_AD1BR2/C2909890) | 按 [Sensirion SHT4x 手册](https://sensirion.com/media/documents/33FD6951/662A593A/HT_DS_Datasheet_SHT4x.pdf#page=16) 核对 SDA、SCL、电源和地，确认两条总线都接到同一主控。 |
| OLED | 默认 [四针排针](https://jlcpcb.com/partdetail/125653-B_2100S04PA110/C124378) 外接 I²C 模块。假设顺序为 GND、3V3、SCL、SDA。屏幕本体需另行选购，核实接口电压、脚序和地址。 |
| USB-C | 仅供电时不生成数据通道。需要通信时用 `--parts-geom` 提供 [接口](https://jlcpcb.com/partdetail/Korean_HropartsElec-TYPE_C_31_M12/C165948) 和保护芯片真实符号。核对正反面触点、[两个独立下拉电阻](https://jlcpcb.com/partdetail/C25905) 及 [USBLC6-2SC6 两通道与供电](https://atta.szlcsc.com/upload/public/pdf/source/20210810/FBD75DE717D6D97BAC6DD7F2B5C09DCD.pdf#page=1)。还需按主控要求检查上拉、时钟、阻抗、回流路径和实际枚举。 |
| 晶振与输入保护 | 依据规格选择 [8 MHz](https://jlcpcb.com/partdetail/YangxingTech-X32258MSB4SI/C2682774) 或 [12 MHz](https://jlcpcb.com/partdetail/C9002) 的 20 pF 晶振、[500 mA](https://jlcpcb.com/partdetail/BHFUSE-BSMD0805_05012V/C2977522) 或 [750 mA](https://jlcpcb.com/partdetail/BHFUSE-BSMD0805_07512V/C883111) 的自恢复保险丝。另行复核寄生电容、起振裕量、工作温度和降额。 |

这些检查仅针对离线草案。打开实际工程后仍需核实名义引脚与焊盘的对应、ERC、PCB DRC、器件高度、EMC、物料可用性与生产导出。
