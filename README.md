# ORBIT / 60 LAB · Rev.C

嘉立创 EDA 专业版六层桌面实验仪，直径 150 mm。STM32F103C8T6 控制 60 颗可寻址灯、环境传感器和实时时钟，并提供双路低频采样、方波与滤波回环、INA226 电流功率测量和 16 MiB 循环日志。

[下载完整工程](https://github.com/Reagan17-hub/doraemon/archive/refs/heads/orbit60-lab-revc.zip) · [只下载嘉立创原生工程](https://raw.githubusercontent.com/Reagan17-hub/doraemon/orbit60-lab-revc/Orbit60-Lab/Orbit60Lab-JLCEDA-RevC.zip) · [下载配套 Skill](https://raw.githubusercontent.com/Reagan17-hub/doraemon/orbit60-lab-revc/Doraemon-RevC-Local.zip) · [返回 Skill 主分支](https://github.com/Reagan17-hub/doraemon/tree/main)

![六层板与双弧桌架的工程渲染](Orbit60-Lab/Assets/desk.webp)

## 开始使用

- 下载完整工程后解压，进入 `Orbit60-Lab`，用桌面浏览器打开 `index.html`。保留目录结构，三维查看器、固件仿真、波形实验、采购核对及 25 章手册均可离线使用。GitHub 的文件预览不运行本地工作台。
- 用嘉立创 EDA 专业版打开 `Project/Orbit60Lab/Orbit60Lab.eprj3`。只下载了原生 ZIP 时，解压并打开 `Orbit60Lab/Orbit60Lab.eprj3`。编辑前复制完整工程文件夹。原生 ZIP 供编辑器使用。
- 打印 [A4 双面实验卡](Orbit60-Lab/Docs/Orbit60Lab-Quickstart-A4.pdf)，按 100% 比例输出，先量 50 mm 校准尺。正面定位器件，背面给出回环接线、串口命令、模拟波形和实测栏。

| 资料 | 内容 |
| --- | --- |
| [快速上手](Orbit60-Lab/README.md) · [原理图](Orbit60-Lab/Schematic/Orbit60Lab-Schematic.pdf) | 10 页原理图，双电源接口、采样、计量与存储 |
| [可编辑工程](Orbit60-Lab/Project/Orbit60Lab) · [制造资料](Orbit60-Lab/Fab) | 原生工程、Gerber、IPC、BOM 与贴片坐标 |
| [逐位号贴装图](Orbit60-Lab/Footprints/Orbit60Lab-Placement.pdf) · [采购记录](Orbit60-Lab/Docs/purchasing.md) | 255 个位置、49 个立创商品编号、37 个工程封装、805 枚物理焊盘 |
| [固件源码与编译](Orbit60-Lab/Firmware/README.md) · [实验步骤](Orbit60-Lab/Firmware/LAB.md) | STM32、USB 串口、现场记录与断电恢复 |
| [复验与试修](Orbit60-Lab/Checks/README.md) · [铜面压降](Orbit60-Lab/Power/README.md) | 两次独立试修的判据、地铜投影与直流数值模型 |
| [机械模型](Orbit60-Lab/Mechanical/CAD) · [桌架](Orbit60-Lab/Stand) · [定位台座](Orbit60-Lab/Fixture) | STEP、打印文件、定位卡和装配复核 |

## 复验范围

原生工程已在专业版 4.1.126 中重开。原理图和 PCB 的 DRC 均为 0，飞线为 0。按实际六层铜、钻孔和 1,200 个 IPC 检查点复核，未发现开路和短路。尚未制板或上电，渲染与模拟数据仅供数字复核。

打样前请重查供货。2026-12-28 的单板零损耗备料快照有 7 种常规库存不足，U14 另有起订量问题。J4、U6、U7 使用局部修订的工程焊盘，BT1 按专用尺寸图核对。输入限共地 0–5 V 低频信号，J5 无隔离，断电接线。

在解压的 `Orbit60-Lab` 目录内用 Python 3.10 或更新版本核验 [SHA256SUMS](Orbit60-Lab/SHA256SUMS) 及设计记录。

```sh
python -B -X utf8 Checks/verify.py
```

GitHub 下载包有外层目录。用内部清单核对 364 个数据文件和代码文件，另有清单自身，共 365 个。独立 Skill 的[校验文件](Doraemon-RevC-Local.zip.sha256)位于本分支根目录。对应的 [Skill 源码快照](https://github.com/Reagan17-hub/doraemon/tree/bb180d908758ad8b5f17dc8b10c5d929a97eae3d)包含器件与封装核对工具及多层板复验方法。
