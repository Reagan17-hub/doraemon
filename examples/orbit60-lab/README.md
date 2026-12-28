# ORBIT / 60 LAB · 六层桌面实验仪

[完整工程下载](https://github.com/Reagan17-hub/doraemon/archive/refs/heads/orbit60-lab-revc.zip) · [浏览工程源码](https://github.com/Reagan17-hub/doraemon/tree/orbit60-lab-revc/Orbit60-Lab) · [原理图 PDF](https://github.com/Reagan17-hub/doraemon/blob/orbit60-lab-revc/Orbit60-Lab/Schematic/Orbit60Lab-Schematic.pdf) · [A4 双面实验卡](https://github.com/Reagan17-hub/doraemon/blob/orbit60-lab-revc/Orbit60-Lab/Docs/Orbit60Lab-Quickstart-A4.pdf)

![ORBIT / 60 LAB 装配渲染](https://raw.githubusercontent.com/Reagan17-hub/doraemon/orbit60-lab-revc/Orbit60-Lab/Assets/desk.webp)

Rev.C 是一块直径 150 mm 的 STM32F103C8T6 六层板。双路低频采样可用两根跳线比较 PWM 方波与低通输出。INA226 监测负载支路，16 MiB NOR 用作循环日志。工程还包含 60 颗可寻址灯、实时时钟、温湿度、气压、三轴加速度、红外和 USB 串口。

## 用本目录的原生工程复验

[原生 ZIP](./Orbit60Lab-JLCEDA-RevC.zip) 内有 14 个文件。解压后用嘉立创 EDA 专业版打开 `Orbit60Lab/Orbit60Lab.eprj3`，修改前请复制整个工程目录。原生包的 [SHA-256](./Orbit60Lab-JLCEDA-RevC.zip.sha256) 可用于核对下载。

直接在 Skill 根目录运行下面两行。第一行把原生 ZIP 解压到新的工作目录，第二行用独立导出的 [Protel 2.0 网表](./Orbit60_NET.net) 检查器件身份、焊盘编号与网络连接。仅需 Python 3.10 或更新版本。

```sh
python -m zipfile -e examples/orbit60-lab/Orbit60Lab-JLCEDA-RevC.zip orbit-revc
python -B -X utf8 scripts/eda_skill.py eprj3 inspect --file orbit-revc/Orbit60Lab/Orbit60Lab.eprj3 --require-catalogue --netlist examples/orbit60-lab/Orbit60_NET.net --out-md orbit-revc/placements.md --out-csv orbit-revc/placements.csv
```

期望结果为 255 个器件、49 个立创编号、37 个工程封装 ID 和 805 枚物理焊盘。独立网表的已连接端点应一致。252 处匹配原库，J4、U6、U7 按复核过的工程改盘匹配。打开 `placements.md` 可按位号进入商品页并查看三处改盘说明。该命令读取本地文件，不会联网查价或核验库存。判断焊盘与原厂尺寸、铜层连通性和备料状况还需查看完整工程的核验记录。

## 查看完整工程

下载上方完整工程 ZIP，解压后在 `Orbit60-Lab` 目录中打开 `index.html`。在固件模拟器里打开波形页，点击“方波回环”，或者打开地平面分析，在原走线与两版微调之间切换。选择依据见[多层板复验方法](../../references/29-multilayer-delivery.md)。

| 项目 | 数字复验结果 |
| --- | --- |
| 原生重开 | 嘉立创专业版 4.1.126，10 页原理图和 PCB 的 DRC 均为 0，飞线为 0 |
| 制造图形 | 从六层铜、镀孔及 1,200 个 IPC 检查点复核，未发现开路和短路 |
| SDA2 试修 | 转角 X、Y 各移约 12 µm 后，局部最小邻距从 0.23649 提高到 0.24633 mm。40 µm 方案因间距减小而舍弃 |
| 装配 | J4、U6、U7 有工程焊盘修订。BT1 根据专用尺寸图复核，更新器件库前先对照项目焊盘 |

**实物验证仍待完成。** 2026-12-28 的单板零损耗备料快照显示，7 种常规库存不足，U14 另需确认小批量供货。未锁库或下单。[采购与首件说明](https://github.com/Reagan17-hub/doraemon/blob/orbit60-lab-revc/Orbit60-Lab/Docs/purchasing.md)中列出了对应料号。打样前重新核对库存、供货包装、钢网和厂商 CAM。
