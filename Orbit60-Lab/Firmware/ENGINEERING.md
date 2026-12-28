# ORBIT / 60 LAB Rev.C 固件工程与复验

[使用说明](README.md) · [串口](SERIAL.md) · [存储格式](STORAGE.md) · [BIN](release/orbit-lab.bin) · [ELF](release/orbit-lab.elf) · [实跑日志](release/test.log)

目标是 STM32F103C8T6，LQFP48，片内 64 KiB Flash 与 20 KiB SRAM。发布镜像为独立启动的裸机程序。它已在主机和 ARM 指令模型中运行，真实板卡的电气、温升、精度、读写耐久和实物交互仍要通过首板测试。

## 接线与资源

引脚按 [ST DS5319，第 3 节表 5](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=29) 默认复用，不重映射。J1 独立供主板 5 V。J4 的 HOST5 供电脑侧串口桥，两端由 TXU0202 做电平转换，共地。调试器不得同时向同一电源轨强制供电。

| 芯片脚 | MCU 功能 | 板级用途 |
| --- | --- | --- |
| 10 | PA0 / ADC1_IN0 | 3.3 V → GL5528 → PA0 → 10 kΩ → GND，越亮读数越大 |
| 11 | PA1 / EXTI1 | U10 TSOP38238，空闲高，两边沿触发 |
| 12 / 13 | PA2 / PA3 | ADC1_IN2 / IN3，J5 的 A / B 分压与 U15 缓冲，TIM4_CC4 内部触发，DMA1 通道 1 |
| 14 / 15 / 16 / 17 | PA4 / PA5 / PA6 / PA7 | U14 软件片选、SPI1 SCK、MISO、MOSI |
| 18 | PB0 | 通过驱动级控制有源蜂鸣器，高有效，启动默认低 |
| 19 | PB1 | TIM3_CH4，方波与 RC 滤波共用同一路输出，未启用时为低电平 |
| 21 / 22 | PB10 / PB11 | 硬件 I²C2，SCL / SDA。复用开漏，R20、R21 各 2 kΩ 上拉到 3.3 V |
| 25 / 26 / 27 | PB12 / PB13 / PB14 | MODE、−、+，内部上拉、按下接地。按键物理从左到右为 PB13、PB12、PB14 |
| 29 | PA8 / TIM1_CH1 | 经 5 V AHCT 缓冲与首灯串阻到 DIN。复位时由板级下拉保持输入稳定 |
| 30 / 31 | PA9 / PA10 | USART1 TX / RX，经过 U12 TXU0202、U11 CH340N 到 J4 |
| 34 / 37 | PA13 / PA14 | 保留默认 SWDIO / SWCLK |
| 42 / 43 | PB6 / PB7 | I²C1 SCL / SDA，3.3 V，板端各 4.7 kΩ 上拉，连接 RTC 和 OLED |

### 代码路径

| 路径 | 作用 |
| --- | --- |
| [startup.c](src/startup.c) 与 [链接脚本](stm32f103c8.ld) | 复位向量、初始化、异常静音复位、存储边界。向量表从 `0x08000000` 开始 |
| [board.c](src/board.c) 与 [main.c](src/main.c) | 时钟、寄存器驱动、中断和非抢占式主循环。闲时 WFI。独立看门狗按典型 40 kHz LSI 计约 2 秒 |
| [logic.c](src/logic.c) 与 [calendar.c](src/calendar.c) | 页面、按键、日历、计时、夜间限制与角度 |
| [devices.c](src/devices.c) 和 [sensors.c](src/sensors.c) | 两条总线上的设备协议、校验、补偿与重试 |
| [lab.c](src/lab.c) 和 [archive.c](src/archive.c) | INA226 量测、能耗累计、短窗口采样和 SPI NOR 恢复与记录。见[实验说明](LAB.md) |
| [journal.c](src/journal.c) | 分区、隔离页、校验、分步提交和恢复 |
| [console.c](src/console.c) 和 [infrared.c](src/infrared.c) | 本地命令、CSV 导出与经典 NEC 帧解析 |
| [display.c](src/display.c)、[ring.c](src/ring.c)、[outputs.c](src/outputs.c) | 原创 5×7 字形、21×29 分段字、行星图案、环形指示、GRB 编码、灯声联锁 |

未引入 HAL、RTOS、第三方字体或 LED 库。固件不使用堆分配，不将设置写入 MCU Flash。传感器转换、EEPROM 与 SPI NOR 内部编程等待由状态机跨循环完成。I²C 事务在主循环内同步执行。单字节接收清除 ADDR 至安排 STOP、串口接收异常处理和红外取码使用短临界区，期间没有任何等待循环。主循环对多条总线与 DMA 都设有故障退出路径。

## 时钟与传输

- HSI 标称 8 MHz，先除 2 再经 PLL ×12 获得 48 MHz。AHB 和 APB2 为 48 MHz，APB1 为 24 MHz，ADC 为 12 MHz，Flash 设两个等待周期。SysTick 标称 1 ms。启动 PLL 失败时回到 8 MHz HSI，改用对应分频，灯环和蜂鸣停用。运行中若检测到失锁会静音和中止发送，需复位后重试。
- PA0 用 239.5 周期采样，短采样窗口之外约每 50 ms 读一次。低通滤波取前值的 7/8 与新值的 1/8。自动换档阈值为 400、1150、2050、3100，双向各 64 码回差。五档按 10%、22%、40%、65%、100% 缩放已经限幅的颜色，SSD1306 对比度依次为 8、20、48、82、126。外壳遮挡、器件批次和灯环自照需在实板调整。
- USART1 使用 8N1，BRR 正常为 417，标称约 115108 bit/s，8 MHz 备用时为 69。主机选择 115200。没有外部晶体和硬件流控，温度、电源及两端时钟偏差会影响通信裕量。中断驱动收发队列，接收区 256 字节、发送区 1024 字节，各空出一格区分满与空。主循环每轮最多消费 48 字节，每条应答保留 512 字节发送空间。接收溢出和帧错误使当前行失效。寄存器见 [ST RM0008 Rev 21 的 USART 章节](https://www.st.com/resource/en/reference_manual/rm0008-stm32f103xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=799)。
- TIM2 在两种时钟下均按 2 MHz 运行，16 位计数，用于红外边沿测量。EXTI1 用双边沿，捕获中断只处理解码与单码邮箱，不写 EEPROM。两沿相隔超过 20 ms 时舍弃过期差值。按经典 NEC 的低电平引导、间隔、32 位数据与尾脉冲判断，地址对和命令对均做反码检查。参见 [Vishay TSOP38238 资料](https://www.vishay.com/docs/82491/tsop382.pdf#page=2) 和 [Vishay 红外编码应用说明，第 2–3 页](https://www.vishay.com/docs/80071/dataform.pdf#page=2)。

### I²C1 与 RTC

I²C1 使用标准模式。24 MHz PCLK1 下 CCR=124，标称约 96.8 kHz，TRISE=25。DMA1 通道 6 发送、通道 7 接收，硬件 LAST 负责末字节 NACK。单次传输超时约 9 ms。缺件 NACK 正常发 STOP，超时或总线错误时复位外设并进行最多 9 个恢复时钟及 GPIO START / STOP。依据见 [RM0008 的 I²C 主接收与 DMA 章节](https://www.st.com/resource/en/reference_manual/rm0008-stm32f103xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=768)和 [ES096 第 2.8.7 节](https://www.st.com/resource/en/errata_sheet/es096-stm32f101x8b-stm32f102x8b-and-stm32f103x8b-mediumdensity-device-limitations-stmicroelectronics.pdf#page=20)。

DS3231 使用 7 位地址 `0x68`，设置指针后整段读 `00h–0Fh`。兼容 12/24 小时制 BCD，写回统一 24 小时制。检查 OSF、EOSC、时间和日历编码。OSF 是停振历史告警，单凭它无法判定备电故障原因。寄存器定义和写入窗口参见 [Analog Devices DS3231，第 11–17 页](https://www.analog.com/media/en/technical-documentation/data-sheets/DS3231.pdf#page=11)。

- 只在明确确认校时时写 RTC。必要时清 EOSC，随后一次写入 `00h–06h`。日期范围 2000–2099，ISO 星期一为 1、星期日为 7。世纪位未设、日历合法且星期匹配时才给日志填日期。这个检查能剔除占位日期，无法校验外部写入的日期是否符合现实。
- 缺少可信日历时若只校时分秒，使用 2000-01-01 和星期值 7。该日期实际为星期六，故星期偏移会在后续日期递增时保留，日期字段继续留空。完整 `TIME` 命令重新建立有效日历。时分秒和日历回读一致后才清 OSF，保留 EN32kHz 和闹钟标志，最后再读一次。
- 部分写入失败时进入 `SOFT`。本次开机保留本地时间，直至再次保存或复位。RTC 芯片已接收的字节无法由软件保证回滚。
- 有效状态每约 125 ms 读一次，失联或需要校时时每约 1 秒重试。秒值连续约 1.8 秒停滞也会触发重新校时。连续的 RTC 跳秒在 32 秒窗口内估计每秒 SysTick 数，只接受 960–1040 的结果。倒计时和日志间隔共同使用校正后的单调时间，校时和跨午夜不会直接改变剩余时长。软件不改 HSI 修调寄存器，轮询误差、上电前几十秒及 RTC 失效仍会带来漂移。时间差按无符号数处理约 49.7 天的回绕。

### OLED

先探测 7 位地址 `0x3C`，再试 `0x3D`。驱动为 128×64、内部电荷泵、页寻址及 A1/C8 扫描方向。首屏先写满显存再打开。后续按 32 字节块刷新变化区域。无变化时每约 1 秒用对比度命令探测应答，失联后每约 3 秒重试。屏幕关闭时发 `AEh`，重新开启时先完整刷新，再发 `AFh`。请断电装卸模块。I²C 地址应答无法识别实际控制器或保证正常发光，SH1106 等外形相似的器件需另核列偏移和初始化。参见 [Solomon Systech SSD1306 第 8、10 章](https://cdn-shop.adafruit.com/datasheets/SSD1306.pdf#page=19)。

## 辅助 I²C 与传感器

PB10 和 PB11 复用为硬件 I²C2，单主机、快速模式，外接 2 kΩ ±1% 上拉。BMP581 要求至少 100 kHz。标称 PCLK1 为 24 MHz 时，CCR=0x8030，DUTY=0，TRISE=8，高电平 2 µs，低电平 4 µs，理论频率 166.67 kHz。若启动时 PLL 未能锁定，PCLK1 回落至 8 MHz，CCR=0x8010，TRISE=3，标称频率不变。相关依据见 [ST DS5319 表 41](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=68) 和 [RM0008 第 26.6.8–9 节](https://www.st.com/resource/en/reference_manual/rm0008-stm32f103xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=782)。

同一次事务中先写地址后读数据时使用重复 START。DMA1 通道 4 和 5 分别服务发送和多字节接收。写完等待 BTF，接收 2 字节以上时用 LAST 生成末字节 NACK。读单字节时按 [ES096 第 2.8.1 节](https://www.st.com/resource/en/errata_sheet/es096-stm32f101x8b-stm32f102x8b-and-stm32f103x8b-mediumdensity-device-limitations-stmicroelectronics.pdf#page=17) 在清除 ADDR 至安排 STOP 的过程中用开漏 GPIO 临时拉低 SCL。一个事务共用约 9 ms 超时，含寄存器地址写入和重复 START。发生正常地址 NACK 时发 STOP，超时、BERR 或 DMA 失效时只复位相应控制器并尝试恢复总线。最长的 EEPROM 随机读包含两个地址字节、两次器件地址和 40 字节负载，按 396 个时钟估算约 2.38 ms，另计 START、STOP 及软件开销。

按 3.3 V 和 1.98 kΩ 估算，每根线拉至 0 V 时约 1.67 mA。上升时间采用 30% 到 70% 阈值，以 300 ns 和最大电阻 2.02 kΩ 估算，总线电容宜不超过约 175 pF。该值是 RC 模型结果。请在最远器件处核对 SCL/SDA 的上升、下降时间、每个从机 ACK 低电平和重复 START，计入探头负载。

每轮最多一次辅助总线事务。先推进到期的传感器状态，然后处理到期的 INA226 事务，最后在空闲轮次处理 EEPROM 或 CSV。故障设备独立降级。传感器约 2 秒重试，存储启动扫描、提交和保护见[存储说明](STORAGE.md)。下列均为 7 位地址。

| 器件 | 驱动与失效策略 |
| --- | --- |
| U6 SHT40，`0x44` | 每约 2 秒发 `FDh`，至少隔 12 个调度毫秒再读 6 字节。两组数据各校验 CRC-8，多项式 `0x31`、初值 `0xFF`。按资料换算并保留百分之一单位，湿度限于 0–100%。温度越界或验证失败时暂停新增样本。[Sensirion SHT4x，第 3、11–12 页](https://sensirion.com/media/documents/33FD6951/6A7C10A0/HT_DS_Datasheet_SHT4x_V7.3.pdf#page=3) |
| U7 BMP581，`0x46` | 见下方测量顺序。CSB 接高，SDO 接地，INT 第 7 脚接地。气压来自器件内部补偿后的数据，范围 30,000–125,000 Pa。缺测留空。[Bosch BMP581 Rev 1.13，第 4.3、4.5、6.1、7 章](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf#page=16) |
| U8 LIS3DH，`0x18` | ID `0x33`，CTRL_REG4=`0x88`，CTRL_REG1=`0x57`，BDU、±2 g、高分辨率、100 Hz。等待启动后轮询状态和 XYZ，读左对齐 12 位有符号值，约 1 mg/码。超过 150 ms 无新样本时失效并重试。[ST LIS3DH，灵敏度与寄存器表](https://www.st.com/resource/en/datasheet/lis3dh.pdf#page=35) |
| U9 AT24C256C，`0x50` | 两字节地址，64 字节物理页，分步写入和逐阶段回读。开机扫描没有全部成功时不发写命令。[Microchip 数据表](https://ww1.microchip.com/downloads/en/DeviceDoc/AT24C128C-AT24C256C-Data-Sheet-DS20006270B.pdf#page=18) |
| U13 INA226，`0x40` | 轮询制造商与器件 ID，分流与总线采用单次成对测量。失联等待约 1 秒后重新识别。详见[实验说明](LAB.md) |

### U7 复位和测量顺序

1. 待电源稳定后，调度器首次等待约 20 ms，核对 0x01 的 ID 为 0x50，0x28 的 NVM 已就绪且无错误。向 0x7E 写 0xB6 软复位，等待至少 5 个调度节拍，读 0x27、0x28 检查 POR 及 NVM。MCU 单独复位或掉线重连均执行此流程。
2. 向 0x37 写入 0xF0 进入待机，停用深度待机，等待至少 5 个节拍。0x15 写 0x01 只启用内部数据就绪状态，读取 0x14、0x15 确认引脚输出始终禁用。第 7 脚接地，禁止使能 INT 输出。参见 [Bosch 接线要求](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf#page=46)。
3. 0x36 写 0x58，压力 8 倍过采样、温度 1 倍。约每 2 秒向 0x37 写 0xF2 触发一次强制测量。约 16 ms 后开始读清 0x27 并检查 0x28。尚未就绪时间隔约 3 ms 重试，达到约 35 ms 后仍无结果则报告失效。
4. 从 0x20 连读三个小端字节，先在原始计数域排除越界值，再除 64 并四舍五入到整 Pa。若连接中断、检测到额外复位或数据失效，串口显示 `PA=-`，日志对应字段留空。传感器给出的站点气压随海拔变化，精度还取决于温度、焊接和安装应力。

### U8 方向与轻敲

U8 封装 1 脚在正面图右下，1→5 脚向上。按 X 向右、Y 朝 12 点、Z 朝观察者处理。X/Y/Z 用前值 3/4 和新值 1/4 平滑，滚转为 `atan2(X,Y)`，俯仰为 `atan2(Z,√(X²+Y²))`。使用整数插值，显示 0.1°，未做工厂六面补偿。绝对加速度 0.9–1.1 g 且 XY 投影至少 0.2 g 才显示角度。相邻原始读数各轴变化不超过 35 mg 连续约 300 ms 可置零。零点为两个角度的差值参考，不能代替三轴标定或精密水平仪。

双击检测使用原始轮询读数。任一轴单步变化至少 450 mg，且模长偏离 0.8–1.2 g 范围，记一次冲击。变化回到 150 mg 以下才重新待命。两次冲击间隔 160–550 ms 触发翻页，随后锁定约 800 ms。编辑、物理按键、启动、鸣响和遥控学习时抑制。无运动中断或 FIFO 捕获，短冲击可能漏检，外界振动可能误触。

## 灯环时序与功耗

### 默认时序

TIM1 将 CR2.CCDS 设为 1，启用 DIER.CC1DE，在更新事件上由 TIM1_CH1 通过 DMA1 通道 2 向 CCR1 预装载寄存器连续写半字。UDE 保持关闭，防止 TIM1_UP 与 I²C2_RX 同时占用通道 5。参见 [RM0008 第 14.4.2 节](https://www.st.com/resource/en/reference_manual/rm0008-stm32f103xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=340)。PWM 模式 1，PSC=0，ARR=61，TIM1_CH1 从 PA8 输出。每颗灯发 GRB 高位在先的 24 位数据。每帧包含 1,440 个数据槽和 300 个全低复位槽。末尾 CCR1 持续保持 0。存储区共 1,740 个半字，即 3,480 字节。依据见 [RM0008 DMA1 请求分配，第 281–282 页](https://www.st.com/resource/en/reference_manual/rm0008-stm32f103xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=281)。

| 项目 | 默认计数 | 标称值 | 所选 V6 资料的范围 |
| --- | ---: | ---: | --- |
| 数据位周期 | 62 | 1.2917 µs | 至少 1.25 µs |
| 0 码高电平 | 16 | 333 ns | 220–380 ns |
| 0 码低电平 | 46 | 958 ns | 580–1000 ns |
| 1 码高电平 | 31 | 646 ns | 580–1000 ns |
| 1 码低电平 | 31 | 646 ns | 580–1000 ns |
| 复位低电平 | 300 个位周期 | 387.5 µs | 大于 280 µs |

默认约 **774.2 kbit/s**。标称 800 kbit/s 的 60 计数恰好位于最短周期边界。默认配置按 [ST DS5319 表 24 的 HSI 偏差](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=54)在 −2% 与 +2.5% 两端复算过数据脉宽和复位余量。选用 [Worldsemi WS2812B-MINI-V6，资料页脚 V1.3，第 3–5 页](https://www.world-semi.com/downloads/datasheets/en/ws2812b-mini-v6-1.0.pdf#page=4)，对应本板 C52941386。其他灯珠批次或型号务必用对应资料复核。

### 亮度与峰值分开约束

1. 主循环约每 4 ms 处理一组，按灯号除以 4 的余数分四组。每次只修改这一组的目标，传输仍包含全部 60 颗。没有新内容时约每秒重发一次。每组码值总和最多 150，单色最多 40/255。
2. 同时亮起的红、绿、蓝通道总共最多 8 个。一个琥珀点占两个通道。计算前后帧的通道并集，刚关闭的通道下一帧才可重用。这样能覆盖数据沿灯链传播时旧、新画面并存的情况。正常显示、无屏编辑和开机检查均使用同一限制。
3. 最终编码前再检查一次。超过 8 个非零通道、有任一通道超过 40，或出现非零的等值 RGB 白点时，编码器改发完整黑场。DMA 故障后也先重发黑场。
4. 在**每颗逻辑电路预留 1 mA、每个颜色满档 20 mA、PWM 与码值近似线性**的工程假设下，整圈码值最多 320，平均模型上界为 `60 × 1 + 20 × 320 / 255 ≈ 85.1 mA`，低于 120 mA 目标。假设所有允许通道同时导通，峰值预算为 `60 × 1 + 8 × 20 = 220 mA`。这两项仅覆盖灯环，不含 MCU、反馈驱动、稳压损耗、蜂鸣器、OLED 和储能电容浪涌。
5. 所选灯珠资料中的 12 mA 为光学参数测试条件，静态数据也有无信号、灭灯等前提。上面的 1 mA 与 20 mA 是留余量的设计假设，无法作为厂家保证的总电流上界。内部 PWM 相位、复位前状态、异常数据、上电浪涌和故障仍需实测。软件保护不能代替供电限流和去耦。

### 蜂鸣器联锁

日间到点时，固件先保持 PB0 为低，发送一帧只保留新旧画面共有通道的数据。第二帧才点亮下一段完整的就绪画面，最多 6 个色通道。两帧各自要求 DMA1 通道 2 的 TC 置位、TE 未置位、CNDTR 归零，并在检测完成后各等 3 个 SysTick 节拍。这样在最不利的采样相位下仍有两个完整节拍，另有帧内 300 个全低槽。[ST RM0008 第 13 章](https://www.st.com/resource/en/reference_manual/rm0008-stm32f103xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=282)列出了 DMA 映射与状态寄存器。

两声和中间停顿期间不再提交新帧，每次拉高 PB0 前复核时钟、DMA 空闲和通道数。结束、取消或故障时先关声，至少再过 3 个节拍才允许恢复普通画面。DMA 超时、传输错误和检测到的 PLL 异常都会取消本次提示。**灯珠无回读通道。** 锁存条件通过发送完成与时序余量判断，不能检测断链、掉电或损坏的灯珠。

| 压力假设 | 灯环 | 其余外围 | 蜂鸣器 | 整机 |
| --- | ---: | ---: | ---: | ---: |
| 普通显示和切换前沿，最多 8 个色通道 | 220 mA | 152 mA | 0 mA | 372 mA |
| 两次鸣响，最多 6 个色通道 | 180 mA | 152 mA | 40 mA | 372 mA |

按 [TI TPS2553 Rev G 第 17 页式 (3)](https://www.ti.com/lit/ds/symlink/tps2553.pdf#page=17)，R3 为 56.0 kΩ、容差 ±1% 时，取电阻上偏计算限流下沿，得到 `25230 / (56.0 × 1.01)^1.016 ≈ 418.18 mA`。上述两种状态的模型余量同为约 46.18 mA。该值未包含上电浪涌，需用实板电流波形验证。

J1 主板侧外围小计 152 mA。在 Rev.B 的 116 mA 估算上，新增 36 mA，包含 [U14 数据表第 64 页](https://atta.szlcsc.com/upload/public/pdf/source/20260408/B620936905D454AABCDCC26887628FFB.pdf#page=64) 编程或擦除的 25 mA，另留 11 mA 供功率计、双运放、上拉及高阻测试输出。固件将 U9 与 U14 的写入阶段错开，正常流程覆盖两者内部忙时间。故障、掉电和外部负载须另做实测。J4 主机电源侧的串口桥电流另计。该预算仅用于设计审查，未给出每只器件在全温度、全批次下的保证上界。实际应同时观察电源开关故障输出、5 V 和 3.3 V 轨、USB 双口插拔及背光、传感器、写存储与鸣响的最不利组合。

## 构建与复核

在本目录执行。`python -B build.py --verify` 只用 Python 3.10+ 标准库，校验六份产物、源文件和测试摘要，并从 ELF 可加载段重新组成 BIN、检查 Flash/SRAM 与 SysTick、USART1、EXTI1 等向量。

重新构建需要 [Zig 0.14.1](https://ziglang.org/download/) 的 C 编译器和 objcopy，主机优先选择 GCC 或 Clang。缺少本机编译器时会尝试 Zig 的宿主 C 编译器。本次主机使用 GCC 8.1.0。附加 ARM 指令执行测试使用 Node.js 和 [Unicorn.js 2.1.4](https://github.com/AlexAltea/unicorn.js)。本次运行的 Node.js 版本为 26.14.0。

如果本机尚无相应工具，可先在项目的 `build` 目录准备依赖。下面前两条命令需要联网，只安装构建工具，不接触目标板。在 Windows PowerShell 中可用 `npm.cmd`。

```sh
python -m pip install --target build/tools ziglang==0.14.1
npm install --prefix build --no-save --no-audit --no-fund @alexaltea/unicorn-js@2.1.4
python -B build.py --arm-test
python -B build.py --verify --out build/rebuilt
```

只编译和跑主机测试可去掉 `--arm-test`。默认结果写入 `build/rebuilt`，保留交付版 `release`。可用 `--zig` 和 `--cc` 指定可执行文件，`--work` 指定包含本地工具和缓存的构建目录，`--out` 指定结果目录。已安装的 Zig 若在 PATH 也可直接找到。调试路径会规范化，便于跨目录比较。

可选 `python -B build.py --arm-test --calibrated-800` 将 TIM1 周期改为 60 计数，结果另存为 `build/calibrated-800`。该配置已运行数字回归，但需要实测或修调后的 HSI，时钟偏快会令位周期低于所选灯珠要求。普通首板使用交付版 62 计数。

[Zig 的 Python 分发](https://pypi.org/project/ziglang/0.14.1/)和[上游许可证](https://github.com/ziglang/zig/blob/0.14.1/LICENSE)说明其工具及依赖条款。Unicorn.js 用作独立主机仿真工具。两者和可选的 pyserial 均未打入 MCU 镜像。`build.py` 不联网，不改全局设置，也不执行烧录。

### 已运行的检查

| 结果 | 实际覆盖 |
| --- | --- |
| [编译记录](release/build.json) | ARM Cortex-M3，Flash 50,332 / 65,536 字节，静态 RAM 12,968 / 20,480 字节，剩余 7,512 字节供栈等运行时使用。链接器至少保留 4 KiB。余量来自静态布局，未测实机栈峰值 |
| [原功能回归](tests/test.c) | 172,800 次 BCD 解码，全天 86,400 个时刻，7,200 个计时秒值，14,007 次新增页面目标，2,000 次故意过载或异常切换及 20 幅 [OLED 原始帧](release/oled.png) |
| [新功能回归](tests/test_pro.c) | 2000–2099 全部 36,525 天，温湿度双 CRC，气压 100,653 Pa 样例、全部 16,777,216 种 24 位编码、8 类故障和 11 处传输失败，重力方向、判稳、轻敲、256 种 NEC 命令、串口错误与状态切换 |
| [存储回归](tests/test_pro.c) | 配置和满日志环各 43 个写入中断边界，损坏页、未知版本、整片只读保护、写前变化、失联重扫、序号回绕、500 次自动采样和 496 条 CSV 顺序。额外模拟仅剩 1 条合法记录，验证仍可只读导出 |
| [串口客户端](tests/test_client.py) | [固件生成的串口样例](release/serial.txt)、分片响应、缺少字段、错误日期、乱序、数值范围、行数、时间写回确认和拒绝覆盖旧文件。使用模拟串口，未连接实物 |
| [灯声联锁](tests/test_power.c) | 21 组主机场景。正常和鸣响阶段的压力模型均不超过 372 mA。旧新帧并集不超过 8，鸣响前的第二次传输及静音帧不超过 6 |
| [ARM 机器码](tests/arm_smoke.cjs) | 28 组场景，通过向量表调用中断。覆盖校时、缺件、总线停滞、时钟异常、DMA 错误、长度不符、超时、延后错误、辅助 SDA/SCL 卡低、重复 START、单字节读超时、只缺气压计、掉线重扫和全功能联调 |
| [第二总线数字模型](tests/aux_model.cjs) | 检查 PB10/PB11 复用、I²C2 和 DMA1 的寄存器操作。全功能用例发 725 次、收 707 次 DMA，单字节读 3 次，重复 START 707 次。灯环 DMA 未完成期间观察到 424 次辅助 DMA 操作。EEPROM 读 522 次、写 6 次，并通过 USART1 回传完整 CSV |
| [现场记录与波形](tests/test_lab.c) | INA226 的 65,536 个分流码、4 种组率、PWM 边界、258,112 次追加、521,181 次记录读回、130 个编程断电边界、10 种擦除中断、扇区链中断、32 位回绕和未知内容保护 |
| [实验外设 ARM 模型](tests/lab_model.cjs) | 记录片选与 SPI 字节、四种组率、DMA 传输错误、短传输、超时和光敏恢复。核对 PWM 定时器、LED 并行、双存储编程避峰及复位恢复 3 条记录，复位后两片存储均无重写 |
| [ARM 满环重启回读](tests/arm_smoke.cjs) | 主控机器码写满日志环并绕回，保留 EEPROM 内容，重新从向量表启动。降低电脑端读取频率，确认接收 496 行 CSV、序号 5–500 且结束标记完整 |

完整结果见 [test.log](release/test.log)。主机测试统计的是断言执行次数，不能等同于相互独立的测试案例。另以 GCC 的未定义行为陷阱选项执行主机测试并通过。使用相同工具链将源码复制到另一目录后重建，BIN、ELF、预览、构建记录、测试日志和校验清单逐字节一致。

ARM 测试执行实际链接后的 Thumb 指令，模拟器主动推进 SysTick，按 3 个节拍完成灯环 DMA，两条 I²C 的 DMA 以同步模型应答。为覆盖到期场景，测试会跳过空闲时间。正常联锁相对时间为 0、6 ms 提交两帧，3、9 ms 检测完成，12、192 ms 拉高 PB0，92、272 ms 拉低，276 ms 恢复显示。上述时刻属于模型。中断竞争、真实 SCL 速率、ADC 电压、脉冲宽度、电流和可听音量均需在硬件验证。

## 首板验收清单

- [ ] 核对[实验接口与回环步骤](LAB.md)，以独立仪表验证 U13 正负方向、PA2/3 采样时序、PB1 上电低、滤波端加载和 U14 写入恢复。

- [ ] 断电核对 J1、J4、SWD、OLED 针序与各电源轨对地阻值。使用可限流的实验电源。分别接入主板电源、主机数据线和两者同时接入，确认没有通过 I/O 或桥接器反向给另一侧供电。
- [ ] 校验烧录地址和程序读回。检查 3.3 V 稳压、5 V 纹波、NRST、BOOT0 及看门狗复位。检查 USB 串口枚举、空闲电平、115200 波特率误差和连续 496 行导出。
- [ ] 示波器观察 PA8、首灯和末灯 DIN。量出两种码型的高低电平、位周期和复位间隔，在冷热及低电压条件复测。核对第 0 颗位于 12 点且编号顺时针。
- [ ] 测上电浪涌、全暗电流、正常全亮度、最坏帧切换和两次鸣响。同步观察 PB0、灯链、5 V 与 TPS2553 限流状态。特别检查 USB 插拔、OLED 刷新及 EEPROM 写入重叠时的电源余量。
- [ ] 检查两条 I²C 的上拉、上升时间、ACK、速度和地址。分别验证 OLED 缺失、辅助总线单器件缺失、两种总线异常后的重试。故障夹具应限制电流，避免带电拆装元件。
- [ ] 对照可靠时钟设置含日期的时间，验证跨午夜、备电保持与 OSF。对照温湿度计和同高度气压参考评估板上自热。用六面静置核对 XYZ 正负方向，复测置零、敲击灵敏度、按键冲突与红外角度。
- [ ] 使用可牺牲的测试 EEPROM，先备份历史再做断电注入。覆盖配置、满环追加、写中断、降压和重新启动。确认 `SKIP`、`CAP`、`DIRTY` 与 CSV 缺失字段符合预期。不要在唯一历史副本上做破坏性测试。
