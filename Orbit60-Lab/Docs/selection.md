# ORBIT / 60 LAB Rev.C · 六层板器件与接线

核对基准为 2026-12-28 的六层版电路。以下记录用 7 位地址、原厂数字脚号和板上网名。器件链接标识选型，国内 49 个商品条目逐一复核，缺料及环保标记见[采购说明](purchasing.md)。库存、价格和供货批次需在下单时重查。实物调试见[台架验收](bench.md)，两路输入与限流计算见[供电复核](budget.md)。

## 核对范围

本版把[原理图网表](../Schematic/Orbit60_NET.net)、[PCB 网表](../Fab/Orbit60_PCB.net)与[设计参考](reference.json)逐脚对照。共 10 页、255 个位号、49 个立创编号、123 个网络和 766 个已接引脚。J1 的 7 号壳脚分成四个铜盘，因此 769 个有网焊盘对应 766 个原理图引脚。另有 36 个无网焊盘，合计 805 个。其中表贴 763 个，带孔或槽 42 个。[复查结果](crosscheck.json)保留导出件摘要。六处设备名称尾部带自身立创码，匹配时只允许去掉相同编号的后缀。

**新增功能先查 [P9 / P10 料号、封装与回环](lab.md)。** 主供电现在从 U2.6 进入 V5_SW，经 R29 才到 V5P。U1 新接 PA2–PA7、PB1 共七脚。J5 无供电脚。复查实装焊盘时同时使用[封装工作台](../Footprints/index.html)、[制造包](../Fab/Orbit60_Gerber.zip)和首件。

| 局部封装，元件面 0° | 已读到的几何 | 制板前复查 |
|---|---|---|
| U6 | 已移除库中第 5 个中心焊盘。1–4 脚中心为 X = ±0.70、Y = ±0.40 mm，左上为 1 脚 | 查顶层铜面、阻焊与锡膏层，防止复用原封装或自动覆铜恢复中心金属 |
| U7 | 10 个端子各用 0.325 × 0.300 或旋转 90° 的矩形盘。1 脚在左上侧，中心 (−0.7625, +0.25) mm | [Bosch 图 32](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf#page=69)为底视图。实际元件面旋转 90°，1 脚落在左下。核查整片无阻焊区域，锡膏仅开 10 个独立窗 |
| J4 | 外侧四个电源及地焊盘宽 0.60 mm，内侧八个焊盘宽 0.30 mm，均长 1.30 mm | 原厂图给出的长度基准为 1.64 − 0.50 = 1.14 mm。当前焊盘比该基准长 0.16 mm，装配前复核焊端覆盖、钢网和连锡风险 |

## 独立测量总线

[STM32F103C8T6 引脚表](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=30)中，U1.21 是 PB10，U1.22 是 PB11。[固件](../Firmware/ENGINEERING.md)把它们复用为第二组硬件 I²C，R21、R20 分别将 SCL2、SDA2 以 2.0 kΩ ±1% 上拉到 V3V3。正常时 PCLK1 = 24 MHz，快速模式占空比 2:1，CCR = 48，TRISE = 8。理论周期取 (2 + 1) × 48 / 24 MHz = 6 µs，约 166.67 kHz。PLL 未锁定时，8 MHz 配 CCR = 16、TRISE = 3。两种情况都要测实钟、有效低电平与上升时间。BMP581 的 I²C 频率下限为 [100 kHz](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf#page=11)。

U4 时钟和 J2 屏幕共用独立的 I²C1，U1 的 PB6、PB7，R12、R11 各 4.7 kΩ。正常时按 24 MHz / (2 × 124) 得 96.77 kHz。使用 3.3 V SSD1306，先核 GND、VCC、SCL、SDA 排列以及模块上的并联上拉。地址先试 0x3C，再试 0x3D。U4 固定为 0x68。不要跨总线合并上拉或向未知器件写寄存器。

| 位号与实际料号 | 地址 | 供电和选址 | 数据与时钟 | 旁路与未用脚 |
|---|---|---|---|---|
| U6 · Sensirion [SHT40-AD1B-R2 · C2909890](https://item.szlcsc.com/3188621.html) | 0x44 | 3 VDD 接 V3V3，4 VSS 接地。订货号 AD1B 决定地址 | 1 SDA2，2 SCL2 | C29 100 nF。中心底片无电气连接。元件面旋转 180°，1 脚在右下 |
| U7 · Bosch [BMP581 · C5362283](https://item.szlcsc.com/6186766.html) | 0x46 | 1 VDDIO、6 CSB、10 VDD 接 V3V3。3、8、9 VSS 和 5 SDO、7 INT 接地 | 2 SCK 接 SCL2，4 SDI 接 SDA2 | C30 100 nF 接 10 脚，C31 100 nF 接 1 脚。7 脚输出必须禁用 |
| U8 · ST [LIS3DHTR · C15134](https://item.szlcsc.com/15808.html) | 0x18 | 1 VDD_IO、8 CS、14 VDD 接 V3V3。5、7 SA0、10 RES、12 接地 | 6 SDA2，4 SCL2 | C32 100 nF 对应 1 脚，C33 100 nF 与 C34 10 µF 对应 14 脚。2、3、9、11、13、15、16 悬空 |
| U9 · Microchip [AT24C256C-SSHL-T · C6482](https://item.szlcsc.com/6947.html) | 0x50 | 1–3 地址脚、4 GND、7 WP 接地，8 VCC 接 V3V3 | 5 SDA2，6 SCL2 | C35 100 nF。SOIC-8，WP 低允许写入全片 |
| U13 · TI [INA226AIDGSR · C49851](https://item.szlcsc.com/50860.html) | 0x40 | 6 接 V3V3，7、1、2 接地。8 读 V5P，10、9 分别读 IS_P、IS_N | 4 SDA2，5 SCL2 | C44 100 nF，3 ALERT 悬空，C43 只跨差分取样端 |

**温湿度。** [Sensirion SHT4x V7.3 第 16–17 页](https://sensirion.com/media/documents/33FD6951/6A7C10A0/HT_DS_Datasheet_SHT4x_V7.3.pdf#page=16)的图 17 只有四个外侧焊盘，参考尺寸每个 0.50 × 0.30 mm，列距 1.40 mm，行距 0.80 mm。原生库另列 5 号 EP。即使网表把它标为未接，也要检查元件面铜、阻焊与钢网，中心底片下不应有铜盘、开窗或锡膏。第一脚按激光圆点定位。[厂商热设计指南](https://sensirion.com/media/documents/FC5BED84/662A065D/Sensirion_Temperature_Sensors_Design_Guide_V1.pdf#page=8)建议缩短到通风口的空气路径、减小不必要的导热铜并远离 LDO、灯珠和显示屏。六层板连续内平面仍会导热，先测温漂再决定是否调整结构。避免清洗液、胶和涂覆物进入感测孔。

**气压。** [Bosch 脚位表和接线图](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf#page=46)允许不用的 INT 接地，前提是 `INT_CONFIG.int_en` 始终为 0。禁用外部引脚与读取内部数据就绪位是两个独立操作。更换驱动程序前先查复位和初始化序列，不得主动驱动接地的输出。CSB 与 SDO 均固定到已知电位，地址 0x46。不可按相近型号直接替代。

U7 顶孔要与外界静压相通，测试中比对照明、气流和结构应力的影响。按[第 69 页要求](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf#page=69)，封装下不穿表层线，不放过孔，避免阻焊顶到本体。名义 2.0 mm 封装两侧各让出 0.02 mm，形成 2.04 × 2.04 mm 阻焊窗。厂家列出本体极限宽 2.10 mm，开窗不能据此宣称覆盖所有装配偏差。应与板厂复核阻焊对位、成品阻焊台阶、钢网和焊接高度，查看首件 X 光或截面。VDD 与 VDDIO 上电时间另见[供电复核](budget.md)。

**倾角。** [ST 引脚表](https://www.st.com/resource/en/datasheet/lis3dh.pdf#page=9)把 U8.10 标为保留脚，仍必须接地。7 脚内部有上拉，外接地选 0x18。INT2、INT1 是输出，采用轮询时保持悬空。[ST 应用电路](https://www.st.com/resource/en/datasheet/lis3dh.pdf#page=20)推荐在 14 脚附近放 100 nF 陶瓷和 10 µF 铝电容。本设计 C34 为多层陶瓷，需核直流偏压后的有效容量和瞬态。按 [TN1383 第 7–10 页](https://www.st.com/resource/en/technical_note/tn1383-pcb-design-guidelines-for-mems-sensors-stmicroelectronics.pdf#page=7)，焊盘沿长边向外对称引出，地脚以短线接地，避免在封装下的元件层布线或放过孔。元件面旋转 180°，1 脚在右下。朝元件面看，+X 向右、+Y 指向 J1、+Z 指向观察者。装配后核对敏感轴，特别检查蜂鸣、按键和紧固力引入的振动。

**存储。** [Microchip SOIC 引脚表](https://onlinedocs.microchip.com/oxy/GUID-FEEC2B39-7B05-43C4-AB92-C76A6F28FB70-en-US-2/GUID-3AFB85F0-F3EF-4610-A03D-CBA1A6348E19.html)建议把地址与 WP 固定到已知电平。容量为 32 KiB，字节地址 0x0000–0x7FFF。写入前检查范围与 64 字节页边界。WP 接地后，防误写、断电恢复和磨损控制由程序承担。

## 红外接收

U10 采用 Vishay [TSOP38238 · C141632](https://www.lcsc.com/product-detail/C141632.html)。[原厂引脚和应用图](https://www.vishay.com/docs/82491/tsop382.pdf#page=2)中，朝接收窗观察、引腿向下，从左往右为 1 OUT、2 GND、3 VS，脚距 2.54 mm。OUT 为解调后的低有效信号，接 IR_IN 至 U1.11 PA1，正常无需再接 5 V 上拉。38 kHz 是遥控载频，PA1 看到的是包络。[协议兼容表](https://www.vishay.com/docs/82491/tsop382.pdf#page=6)列出 NEC 支持，不能据此假设所有遥控键码或扩展地址都相同。

R22 33 Ω 从 V3V3 供 IR_3V，接收器侧 C36 100 nF 与 C37 4.7 µF 并联。阻容值是本板的抗干扰选择。按两者标称值估算时间常数约 158 µs。按[成形图](../Mechanical/README.md)先预弯再入板，接收窗朝前。装壳后在环境光和灯环刷新情况下复测遥控距离及误触发，确认窗口与光轴对齐。

## 双 USB-C 与串口

J1 为主板的 5 V 输入。J4 为 USB 串口，主机通过它给桥接电路的 HOST5 供电。两口共地，不得把 HOST5 并到 VBUS、V5P 或 V3V3。串口采用 115200、8N1。J3 为 SWD 调试口。

| 器件 | 实际引脚与连接 |
|---|---|
| J4 · HRO [TYPE-C-31-M-12 · C165948](https://www.lcsc.com/product-detail/C165948.html) | A4/B9 与 B4/A9 接 HOST5。A1/B12、B1/A12 和四个壳脚接地。A6 与 B6 合并为 USB_P，A7 与 B7 合并为 USB_N。A5、B5 各走独立 CC3、CC4，A8、B8 悬空 |
| R23、R24 与 D67、D68 | 两个 CC 各有 5.1 kΩ 对地下拉和一颗 [TPD1E10B06DYAR · C3712135](https://www.lcsc.com/product-detail/C3712135.html)。不要把 CC3 与 CC4 短接，也不要与 J1 的 CC1、CC2 相连 |
| D66 · ST [USBLC6-2SC6 · C7519](https://www.lcsc.com/product-detail/C7519.html) | [原厂顶视图](https://www.st.com/resource/en/datasheet/usblc6-2.pdf#page=1)中的 1、6 对应 USB_N，3、4 对应 USB_P，2 接地，5 接 HOST5。沿连接器到芯片的方向穿过保护焊盘，缩短回流路径 |
| U11 · WCH [CH340N · C2977777](https://www.lcsc.com/product-detail/C2977777.html) | 1 UD+ 接 USB_P，2 UD- 接 USB_N，3 GND，4 RTS# 悬空，5 VCC 接 HOST5，6 TXD 接 HOST_TX，7 RXD 接 HOST_RX，8 V3 仅接 C38 100 nF 至地。C39 100 nF 和 C40 1 µF 就近跨 HOST5 与地 |
| U12 · TI [TXU0202DCUR · C5186957](https://www.lcsc.com/product-detail/C5186957.html) | 1 B2 接 HOST_TX，2 GND，3 VCCA 接 V3V3，4 A2Y 接 MCU_RX，5 A1 接 MCU_TX，6 OE 接 V3V3，7 VCCB 接 HOST5，8 B1Y 接 HOST_RX。C41、C42 各 100 nF，分别随 3、7 脚 |

依据 [WCH CH340 手册 3D 第 2–3 页](https://datasheet.lcsc.com/datasheet/pdf/a3b2ca2c7638da2635df3f5b1d90bcc0.pdf?productCode=C2977777#page=2)，CH340N 内置时钟与 USB 上拉，数据脚直连，不额外串阻。8 脚 USB_V3 为内部电源去耦节点，不带主板负载。依据 [TI 表 6-1](https://www.ti.com/lit/ds/symlink/txu0202.pdf#page=4)，这是固定方向电平转换器，两条通道相反。下表按实际发送方排布。

| 发送端 | U12 | 接收端 | 各线的 10 kΩ 空闲上拉 |
|---|---|---|---|
| U1.30 PA9，MCU_TX | 5 A1 → 8 B1Y | U11.7 HOST_RX | R25 到 V3V3，R27 到 HOST5 |
| U11.6 HOST_TX | 1 B2 → 4 A2Y | U1.31 PA10，MCU_RX | R28 到 HOST5，R26 到 V3V3 |

J4 的两组正反插焊盘在连接器侧按同名数据线分别合并，避免形成长支路。USB 数据线连续成对，邻层参考完整地，跨层时检查回流和过孔对称性。按[高速接口布局指南第 16 页](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf#page=16)以 USB 2.0 差分 90 Ω 为走线目标，结合板厂实际叠层重新核算。仅依据线宽、层数或等长结果不能确认阻抗。

### 两个插口的机械基准

[HRO 原厂 16P 图纸](https://datasheet.lcsc.com/datasheet/pdf/9e56b777c022540fcce7c7f67825f55e.pdf?productCode=C165948)标出 J4 的 PCB EDGE 至两定位孔中心线 5.79 mm，到靠信号排的后槽中心线 6.29 mm，到前槽中心线约 2.11 mm。插口边缘到前后槽分别为 2.60、6.77 mm，标称外伸约 0.48–0.49 mm。J1 的 [6P 图纸](https://jlcpcb.com/api/file/downloadByFileSystemAccessId/8588894155666313216#page=1)以口沿为基准，前后槽距口沿分别为 2.60、6.40 mm。两种座子须分别核位。

圆板需按开口处的局部切线和插拔方向量取，不能把两侧壳脚当作位于圆的切点。150 mm 圆板在离中轴 4.325 mm 处相对切线内缩约 0.125 mm。[机械对位图](../Mechanical/README.md)中 J1 向上外伸约 0.30 mm，J4 向右外伸约 0.47 mm。装壳前还要核插头包胶、焊点、壳壁厚度与制造公差，双插头和首弯空间参考[桌架复算](../Stand/CHECKS.md#双线弯曲空间)。
