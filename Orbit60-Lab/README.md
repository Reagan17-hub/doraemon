# ORBIT / 60 LAB　六层桌面实验仪

**Rev.C · Ø 150 mm · 六层 · STM32F103C8T6**

从 [离线首页](index.html) 进入。打开后可以旋转装配模型，拆看六层铜形，试运行九个固件页面，或从一个立创编号反查实板焊盘。无需安装网页依赖。浏览器需要支持 JavaScript，三维模型和固件模拟器分别使用 WebGL 2 和 WebAssembly。

这是可继续编辑的嘉立创 EDA 专业版文件工程。已完成工程、软件和数值复验，尚未制板上电。图集为工程渲染，示例波形和电流为模拟数据。没有提交生产订单。

![六层桌面实验仪的工程渲染，屏幕显示双路波形](Assets/desk.webp)

## 第一次打开

| 目标 | 从这里进入 | 接着做什么 |
| --- | --- | --- |
| 改板 | [嘉立创原生 ZIP](Orbit60Lab-JLCEDA-RevC.zip) | 解压到新的工作目录，保持目录结构，打开 Orbit60Lab.eprj3。数字复验使用专业版 4.1.126 |
| 看整机 | [三维整板](Viewer/index.html) · [图集](index.html#gallery) | 拖动旋转，切换已贴装、裸板和可选屏。用位号查原理图、网络和封装 |
| 看内层 | [六层分解](Viewer/index.html#stack) · [地铜与走线](Checks/index.html) | 查 L2、L5 地铜，L3 的 3.3 V 与 L4 的 V5P。展开单网，定位过孔 |
| 打印速查卡 | [A4 定位与回环](Docs/Orbit60Lab-Quickstart-A4.pdf) | 双面长边翻页、按 100% 打印，先量 50 mm 校准尺。背面有示例波形和 4 个可填写的实测栏 |
| 看电路 | [10 页原理图](Schematic/Orbit60Lab-Schematic.pdf) | P1 主控与供电，P2 时钟，P3–P6 灯环，P7 环境，P8 串口，P9 电流计和闪存，P10 实验接口 |
| 找元件 | [U13 逐盘核对](Footprints/index.html#U13) · [备料](Docs/index.html#parts) | 也能输入 C 号或订货号。逐项检查商城商品、库封装、焊盘与在板方向 |
| 查说明 | [可搜索工程手册](Manual/index.html) | 用位号、网名、命令或故障词查找章节。每章保留原始 Markdown 链接 |

**编辑时请使用工程副本。** 完整包中的 Project/Orbit60Lab 已解开，原生 ZIP 另存相同的 14 个文件。修改交付原件会使本版的校验记录失效。请勿将原生工程压缩包当作 Gerber 上传。

## 先做三个无需硬件的实验

### 看方波怎样变成平滑曲线

1. 打开[固件模拟器的波形页](Simulator/index.html?page=scope)，点“方波回环”。A 读取原始脉冲，B 读取 RC 支路，虚拟跳线只在模拟器内生效。
2. 打开[回环电路推演](Analysis/index.html)，调频率、采样组率和占空比。两路依次转换，不能把同组的两个值当成严格同一时刻。
3. 从[首页波形](index.html#start)导出 CSV，或者直接取[128 组样本](Analysis/ORBIT-synthetic-wave.csv)。在[串口工作台](Console/index.html#scope)导入文件，拖动读数游标。对比[首件诊断](Bringup/index.html)中的正常、反接和混叠样例。

### 找到分流电阻两边的差值

1. 在[电源路径](Viewer/index.html#path3)中沿 J1、U2、R29 和 U13 追踪。100 mΩ 的 R29 只测流向 V5P 的电流。J4 串口桥取自独立的 HOST5。
2. 在[能源模拟](Simulator/index.html?page=power)里改变负载，查看计量失联时能量累计的变化。再用[电流计模型](Analysis/index.html#meter)比较理想量与固件换算量。
3. 打开[直流铜面压降](Power/index.html#path)。观察 R29 后两颗过孔的分流，改变灯簇位置查看各点供电和地回流的差值。结果受温度、孔铜、焊点模型及负载分配影响。

### 模拟一段跨断电的记录

1. 打开[现场记录](Simulator/index.html?page=store)，待启动扫描完成后选择“12 秒实验”。
2. 先停止记录，导出模拟 CSV，再模拟断电重启、重新查看。U14 的 16 MiB NOR 用于现场循环日志，容量为 258,048 条。U9 的 32 KiB EEPROM 保存配置与短日志。
3. 在[日志工作台](Console/index.html#history)回放。用[存储与恢复说明](Firmware/STORAGE.md)了解扇区轮换、断电恢复和可能丢失的范围。

## 这一版增加了什么

| 功能 | 器件与连接 | 检查重点 |
| --- | --- | --- |
| 双路低频采样 | J5、U15、PA2 与 PA3，12 位 ADC 顺序采样 | 输入源阻抗、分压误差、RC 与采样间隔 |
| 输出与回环 | PB1、TIM3 CH4、直通与低通两路 | 断电接 5→2 和 6→3，实验后关 PWM |
| 母线功率与能耗 | U13 INA226、R29、R30、R31、C43 | 分流极性、取样点、负载变化与积分缺测 |
| 现场记录 | U14 W25Q128JVSIQ、SPI1、R35 | 宽体封装、器件 ID、读回、写入中断与恢复 |

相对上一版多 34 个板载位置和 7 种商品。保留 60 颗可寻址灯、DS3231、温湿度、气压、倾角、光照、红外接收、蜂鸣器、按键、选配显示、SWD 和 USB 串口。面板用 MODE 轮换时钟、计时、环境、水平仪、日志、显示、能源、波形、现场记录。长按与组合键见[固件手册](Firmware/README.md)。

## 打样前先读

**商城编号可核对，当前备料仍有缺口。** 255 个位置共 49 个编号，37 个工程封装 ID。2026 年 12 月 28 日的普通库存快照中，按 1 板零损耗估算，41 种可覆盖，7 种不足，U14 另需询小批。U13 仅 1 颗。8 个待询型号合计涉及 15 个位置。[备料明细](Docs/purchasing.md)保留商品链接和库存口径。未将任何候选替代料写进 PCB。

- J4、U6、U7 采用局部调整的焊盘。BT1 的商城封装栏为短横线，按专用图及工程封装核对。U13 核 DGS 十脚，U14 核 208 mil 宽体，U15 核 150 mil 窄体。见[新增器件](Docs/lab.md)和[封装对照](Docs/selection.md)。
- [钢网](Footprints/Stencil-Review.md)保留两套互斥选择。U7 的小窗口需与贴片厂复核厚度和脱模。J4 定位柱及 J5 与电池座附近空间需要试装。OLED 模块、CR1220、线缆、桌架紧固件和外接跳线不属于 255 个板载位置。
- [制板复核](Checks/README.md)含 [SDA2 两次试修](Checks/index.html#trial)，保留转角 X、Y 各移约 12 µm 的版本。原理图、PCB 的原生 DRC 和飞线均为 0。独立数字比对未发现制造图形开短路。信号完整性、USB、噪声、热性能和校准还需实板确认。
- J1 为配套稳压 5 V 主电源，J4 为电脑串口。禁止将两路正电源短接。按[电流预算](Docs/budget.md)与[首件清单](Docs/bench.md)限流上电，不要全环满白。J3 的 1 脚只检测目标电压。J5 仅限已上电、共地的 0–5 V 低频实验，断电改线，严禁向掉电板卡反向送电。
- [首件台座](Fixture/index.html)用于背面朝上的检查。J1 在上、J4 在左时，测点从左至右为 3V3、IN、0V、V5P。定位卡仅供断电定位，通电前取走。先读[台座使用说明](Fixture/README.md)。

## 文件与复算

[工程和制造文件](index.html#files) · [贴装图](Footprints/Orbit60Lab-Placement.pdf) · [机械图与装配](Mechanical/README.md) · [桌架](Stand/README.md) · [固件源码与编译](Firmware/ENGINEERING.md) · [串口说明](Console/README.md) · [离线诊断](Bringup/README.md)

从完整包根目录运行以下只读命令，需 Python 3.10 或更新版本。

~~~powershell
python -B -X utf8 Checks/verify.py
~~~

它会比对 SHA256SUMS，读取原生原理图、PCB 嵌入库、制造清单和已保存的检查记录。查验范围与反例复算见[验证说明](Checks/README.md)。改版应重新导出并用新结果验收。
