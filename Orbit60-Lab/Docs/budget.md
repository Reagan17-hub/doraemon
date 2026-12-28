# ORBIT / 60 LAB Rev.C · 双口供电与电流预算

**J1 接配套稳压 5 V、额定至少 1 A 的电源，J4 接电脑的数据线。** 主板与 USB 串口桥共地，正电源分开。J4 单独接电脑时，预期只有串口桥枚举，灯环和 MCU 不启动。这里给出电路估算，样板判据见[台架验收](bench.md)。不得把限流器、保护管或仿真结果视作 USB 合规证明。数量关系已经由[本地复查程序](crosscheck.py)从封装、网表和 BOM 复算，随附[数字记录](crosscheck.json)。

## 主板的限流余量

J1 输入 VBUS 经 U2 [TPS2553DBVR · C55266](https://www.lcsc.com/product-detail/C55266.html) 到 V5_SW，再经 [R29 100 mΩ](https://item.szlcsc.com/338717.html) 到 V5P。U3 [AP2112K-3.3TRG1 · C51118](https://www.lcsc.com/product-detail/C51118.html) 再将 V5P 降至 3.3 V。U2.1 与高有效使能脚 3 接 VBUS，2 接地，4 为开漏故障脚，5 通过 [R3 56 kΩ ±1% · C23206](https://www.lcsc.com/product-detail/C23206.html) 到地，6 接 V5_SW，与 C2.1、R29.1 和 R30.1 相连。ILIM 回路短接安静地，远离数据和开关电流。

按 [TI 限流公式及公差示例，第 16–17 页](https://www.ti.com/lit/ds/symlink/tps2553.pdf#page=17)，R 取 kΩ，电流为 mA。计算已计入电阻初始公差，未另计温漂与老化。

| 门限 | 公式 | R = 56 |
|---|---|---:|
| 下沿 | 25230 / (1.01 × R)^1.016 | 418.18 mA |
| 典型 | 23950 / R^0.977 | 469.17 mA |
| 上沿 | 22980 / (0.99 × R)^0.94 | 527.42 mA |

**限流上沿可能超过 500 mA。** 计算下沿用于筛查正常负载余量，上沿用于核对电源及故障发热。限流器不能约束已充电电容的瞬时放电，故障灯 D61 也不能捕获所有短脉冲。选择电源时还要单独计入 U2 自耗、输入保护器件漏电及故障灯电流。

### 3.3 V 支路和新增预留

| 项目 | 预算 | 取值说明 |
|---|---:|---|
| U1 MCU | 45 mA | [ST 48 MHz 条件](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=41)留有余量，HSI + PLL、外设开关及 6 层实物温升需测 |
| U4 时钟 | 1 mA | [DS3231 电气表](https://www.analog.com/media/en/technical-documentation/data-sheets/ds3231.pdf#page=2)含温度转换 |
| J2 OLED | 40 mA | 按外接屏暂分配，屏幕型号、电荷泵启动和图案需实测 |
| 按键、分压、I²C1 上拉等 | 6 mA | 包含外接屏上拉的预留，检查模块有无 5 V 上拉 |
| U6–U10、总线上拉与串口主板侧 | **20 mA** | 包含下表各项。严禁重复计入 |
| U13–U15、SPI1 与低压台架 | **36 mA** | 其中 25 mA 留给 NOR 动态峰值，其余 11 mA 合计覆盖电流计、运放、上拉、PWM 输出和其他动态偏差。按 J5 高阻观测或规定回环估算 |
| BZ1 响铃时另加 | 40 mA | [3 V 有源蜂鸣器](https://atta.szlcsc.com/upload/public/pdf/source/20200925/C781847_A50BA0C189E3E52F6E474989C5FCC3AC.pdf#page=2)额定条件的 30 mA 不能代替 3.3 V 实物启动电流 |
| **V3V3 合计** | **148 / 188 mA** | 静音 / 鸣响 |
| U3 自耗与 U5 逻辑缓冲 | 1 + 3 mA | 线性稳压器输入电流按输出加自耗估算，另计 AHCT 独立供电 |
| **V5P 非灯环合计** | **152 / 192 mA** | 静音 / 鸣响 |

| 20 mA 内的负载 | 复核量 | 条件和限制 |
|---|---:|---|
| U6 温湿度 | 0.50 mA | [高精度测量，加热关闭](https://sensirion.com/media/documents/33FD6951/6A7C10A0/HT_DS_Datasheet_SHT4x_V7.3.pdf#page=9)。最高档加热典型 60 mA，最大 100 mA，默认禁止加热 |
| U7 气压 | 0.26 mA | [BMP581 表 4](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf#page=12)的 260 µA 最大直流值。上电浪涌需另测 |
| U8 加速度 | 0.50 mA | 工程分配，含 [SA0 内部上拉](https://www.st.com/resource/en/datasheet/lis3dh.pdf#page=9)与转换。使用 0x18 时 SA0 接地仍有静态消耗 |
| U9 写入 | 3.00 mA | [Microchip 直流参数](https://onlinedocs.microchip.com/oxy/GUID-FEEC2B39-7B05-43C4-AB92-C76A6F28FB70-en-US-2/GUID-AADCB707-CCAB-4817-9900-0A1111A495C6.html)给出 5 V、400 kHz 写入值。实装 3.3 V、约 166.7 kHz 需复测 |
| U10 红外 | 1.00 mA | [3.3 V 暗态上限 0.45 mA](https://www.vishay.com/docs/82491/tsop382.pdf#page=3)，按环境光及 OUT 预留 |
| R20、R21 | 3.34 mA | 按 2.0 kΩ −1% 及两线同时为低，2 × 3.3 V / 1.98 kΩ，向上取整 |
| R25、R26 与 U12 的 A 侧 | 1.00 mA | 两只 10 kΩ 同时低约 0.66 mA，另留转换器消耗 |
| **上述筛查量合计** | **约 9.60 mA** | 各项试验条件不同。20 mA 分配尚余约 10.40 mA，留给动态耗流及偏差 |

### 采样、存储和台架的 36 mA 分配

[W25Q128JV 电气表](https://atta.szlcsc.com/upload/public/pdf/source/20260408/B620936905D454AABCDCC26887628FFB.pdf#page=64)的读写、擦除与静态电流按模式区分。这里把 25 mA 与其他负载直接叠加做压力筛查。U13 取 [INA226 电气特性](https://www.ti.com/lit/ds/symlink/ina226.pdf)复核供电和输入偏流，U15 按 [MCP6002](https://atta.szlcsc.com/upload/public/pdf/source/20211007/C2652308_16CD27EF1CBBCC5C76CD15A9E54E0A60.pdf)两路和输出负载复核。示例回环时 R42 高电平稳态电流约 16.4 µA，R43 刚开始充电时约 0.33 mA。J5 无外部供电能力，禁止借输出脚带载。11 mA 为整组分配，不能逐项重复使用。

### 灯环与蜂鸣切换

D1–D60 为 [WS2812B-MINI-V6](https://www.world-semi.com/downloads/datasheets/en/ws2812b-mini-v6-1.0.pdf#page=3)，逐灯配置 100 nF。厂商每色 12 mA 的光学试验条件不能直接代表实际峰值。以下压力模型按每颗芯片 1 mA、每个亮色通道 20 mA 假设。一个像素有三个颜色通道，瞬时按所有活动通道同时导通计算。S 是单帧 180 个颜色字节之和，按线性 PWM 模型，灯环平均为 60 + 20 × S / 255 mA。

| 验收工况 | 灯环平均模型 | 灯环瞬时 | 其余 V5P | V5P 瞬时 |
|---|---:|---:|---:|---:|
| 普通画面，最多 8 通道，每通道 ≤40，S ≤320 | ≤85.10 mA | 220 mA | 152 mA | **372 mA** |
| 蜂鸣锁定，最多 6 通道，每通道 ≤40，S ≤240 | ≤78.83 mA | 180 mA | 192 mA | **372 mA** |
| 两次鸣响之间继续保持 6 通道以内 | ≤78.83 mA | 180 mA | 152 mA | 332 mA |

相邻帧须用新旧活动通道的**并集**检查切换。[固件联锁](../Firmware/ENGINEERING.md)先发新旧通道的交集帧，再发最多 6 个通道的就绪帧。两次均核对 DMA 完成条件并各等 3 个系统节拍，满足时钟、空闲和计数条件后才拉高 PB0。蜂鸣及间隔期间不再发帧，停声后至少再等 3 个节拍才恢复。若在 8 通道时提前发声，估算达 412 mA，距下沿仅约 6.18 mA。正常 372 mA 的模型余量为 **46.18 mA**。若再误开 U6 最高档加热，额外约 60–100 mA 可能使限流动作。

灯环平均目标 ≤120 mA，按该目标的 V5P 持续分配为 272 / 312 mA。平均、峰值、刷新误码及掉电时灯珠保持状态均须单独验证。主机上的画面计数无法替代灯珠锁存、电流探头或热试验。禁止直接注入全白大电流帧。

## 两个 USB 口的边界

| 电源域 | 直接并联的标称电容 | 约束 |
|---|---:|---|
| J1 VBUS | C1 共 1 µF | U2 的 EN 接 VBUS，不检测主机的供电能力 |
| V5_SW | C2 共 10 µF | 位于 R29 之前，充放电电流不经过 R29 |
| V5P | C3、C13、C21–C28、C101–C160 共 186.8 µF | 含 8 × 22 µF 和 60 × 100 nF，位于 R29 之后。偏压会降低有效容量 |
| V3V3 | 直接并联 37.51 µF | 另有 IR_3V 经 33 Ω 后 4.8 µF、控制支路和外接屏 |
| VBUF | 经 R45 10 Ω 之后并联 4.8 µF | U15 独立滤波。ADC_A 与 ADC_B 各 10 nF，SMOOTH 100 nF，均属信号支路 |
| J4 HOST5 | C39、C40、C42 共 1.2 µF | U11、U12 的 B 侧及其上拉。U11.8 的 C38 100 nF 在 USB_V3，不能并入 HOST5 或主板 |

[TI Type-C 指南第 54–55 页](https://www.ti.com/lit/eb/slyy228/slyy228.pdf#page=54)讨论了超过 10 µF 的 VBUS 负载以及连接建立后的额外电容接入。两口的 CC 下拉仅声明受电端。J1 后级储能较大，按 418.18 mA 理想恒流充 V5_SW 与 V5P 合计 196.8 µF 至 5 V 约需 2.35 ms，实际还受软启动、并联负载及电容偏压影响。必须实测插拔波形，不能仅凭 C1 和串接限流芯片判定通用 USB-C 合规。

[WCH 第 5 页](https://datasheet.lcsc.com/datasheet/pdf/a3b2ca2c7638da2635df3f5b1d90bcc0.pdf?productCode=C2977777#page=5)给出 U11 在 5 V、25°C 的工作电流典型 7 mA、最大 20 mA，挂起最大 0.15 mA。R27、R28 都低时另有约 1 mA，另计 U12 B 侧动态电流及其他损耗。J4 暂按 25 mA 作为工作检查点，挂起另测。它不占用 J1 的 20 mA 新增预留。CH340N 5 V 模式的 VCC 范围为 4.0–5.3 V，要求实测 HOST5，不得依赖 D66 代替稳压或持续过压保护。

[TI TXU0202 第 8、21、25 页](https://www.ti.com/lit/ds/symlink/txu0202.pdf#page=21)说明另一电源在正常工作范围时，任一电源低于 100 mV 或断开可使输出呈高阻。断开前厂商建议输入保持低，UART 空闲却为高，须实测异步拔线和缓慢掉电，特别检查 100 mV 到正常供电之间的过渡。A 侧 OE 接 V3V3。两侧本地 10 kΩ 上拉用于保持空闲高，不能据此声称反灌为零。电平转换器两侧共地，无电气隔离。

**反向电流要分成两项。** 先核 J4 与主板之间，参照网表，HOST5 只连 J4、D66、U11.5、U12.7、C39/C40/C42 和 R27/R28，USB_V3 仅连 U11.8、C38。MCU_RX 的本地上拉 R26 不得送至 HOST5。再核 J1 自身。[TPS2553 的反向电压保护](https://www.ti.com/lit/ds/symlink/tps2553.pdf#page=15)具有典型 135 mV 的压差门限和 4 ms 滤波。拔掉 J1 后 V5P 电容仍储能，开关动作前可能回流至 VBUS。请用安全的限流转接治具测瞬态电流方向、幅度、持续时间和最终稳态。不能把板内滤波过渡与两个插口长期并联混为一谈。

## 传感器电源与总线

在 C30、C31 信号端分别测 U7 的两路电源，用各自稳定电压的 10% 和 90% 作门限。[BMP581 表 4](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf#page=10)要求 10 µs 至 10 ms。J1、U2、U3 的爬升波形各不相同，测量须靠近 U7。若快于 10 µs，暂停反复上电，并按[图 28](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf#page=49)评估 10 Ω 串阻和本地去耦的改版方案。本版未加该电阻。慢于 10 ms、明显非单调、反复重启或掉压时也应先排查。

R20、R21 是 2.0 kΩ ±1%。按低阻端 1.98 kΩ、3.3 V 计算，单线钳至 0 V 时约 1.667 mA，若低电平为 0.4 V 则约 1.465 mA。两根线均为开漏，实际拉低能力由当前发送方决定。下表是资料条件，不构成实物的全温限值承诺。

| 节点 | 查到的依据 | 台架复核 |
|---|---|---|
| U6 | [SHT4x 表 4](https://sensirion.com/media/documents/33FD6951/6A7C10A0/HT_DS_Datasheet_SHT4x_V7.3.pdf#page=9)给出 VDD > 2 V 且 Rp > 390 Ω 时低电平 ≤0.4 V | 发起读数，抓设备 ACK、数据中连续低电平及最后的 NACK |
| U7 | [BMP581 输出电平](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf#page=13)按 VDDIO 比例给出，[驱动表](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf#page=35)另列驱动条件 | 不能仅凭其驱动电流数字断言所有 ACK 在 0.4 V 以下。核实默认驱动档与总线电平 |
| U8 | [LIS3DH 直流表](https://www.st.com/resource/en/datasheet/lis3dh.pdf#page=12)列 VOL 上限为 0.1 × VDD_IO，未在该行给出 IOL 测试值 | 3.3 V 名义条件下，实测器件输出低电平应 ≤0.33 V |
| U9 | [AT24C256C 电气表](https://ww1.microchip.com/downloads/en/DeviceDoc/AT24C128C-AT24C256C-Data-Sheet-DS20006270B.pdf#page=10)列 IOL = 2.1 mA 时 VOL ≤0.4 V | 逐字节读写核 ACK。在同一台样机上分别测主机输出及各器件输出 |
| U13 | [INA226 数据表](https://www.ti.com/lit/ds/symlink/ina226.pdf)的 SDA 开漏与 I²C 时序 | 将 0x40 的 ACK 与其余四路分别测量。确认 A0、A1 接地，不能误用 8 位地址 |

[TI 公式 5](https://www.ti.com/lit/an/slva689a/slva689a.pdf#page=3)中，30% 到 70% 的上升时间约为 0.8473 × Rp × Cb。取上拉高阻端 2020 Ω，300 ns 对应总电容约 175.3 pF。100 pF 时约 171.2 ns。上限已包含输入、电路板、接插件及探头。实际下降沿取决于当前驱动器，必须分开测。详细判据见[台架验收](bench.md)。

## 降压和发热

U2 DBV 导通电阻按 [135 mΩ 上限](https://www.ti.com/lit/ds/symlink/tps2553.pdf#page=6)筛查，372 mA 时约降 50.2 mV。R29 标称 0.100 Ω，另降 37.2 mV，耗散约 13.84 mW。取 R29 正偏 1% 时两者共降 87.79 mV。输入脚若为 4.75 V，距离 [AHCT 4.5 V 工作下限](https://www.ti.com/lit/ds/symlink/sn74ahct1g125.pdf#page=4)约余 162 mV，供线路、回流和动态跌落使用。按实际 VBUS、V5_SW 与 V5P 同步实测。U13 读负载侧 V5P，不能覆盖 C2 充电、U2 自耗、输入支路和 J4 串口侧。

U3 按 5.25 V 输入、188 mA 输出、自耗 1 mA 筛查，损耗约 0.372 W。[参考热阻 184°C/W](https://datasheet.lcsc.com/datasheet/pdf/5b29baebdc4332b382a530ff21092301.pdf?productCode=C51118#page=3)对应约 68.4°C 温升。板层、覆铜和外壳都会改变温升。不要以这个估值作为允许运行温度，实测 U6 温漂、U2 故障热循环及 U3 最坏负载下的温度。长期负载与瞬态峰值分别记录。

[工作台估算器](index.html#calc)可改变亮灯通道、蜂鸣状态和额外负载。以设计值为基准，记录实测峰值、测量带宽、仪器误差、环境温度与复测条件。
