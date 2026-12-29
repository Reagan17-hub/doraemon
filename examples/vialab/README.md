# ViaLab Rev A · 为什么很近的地孔仍然可能接不上

[下载完整工程与交互报告](https://raw.githubusercontent.com/Reagan17-hub/doraemon/main/examples/vialab/ViaLab.zip) · [原理图 PNG](./ViaLab-P1.png) · [逐步复画和试移](../../references/30-return-vias.md) · [AI 方法来源](../../references/22-ai-pcb.md)

这块 3.3 V 双路施密特缓冲板用两颗 SN74LVC1G17DBVR 驱动两个独立的高阻负载。通道 A 在 L1 直达，通道 B 从 L1 换到 L4，再回到 L1。两条输出网从串阻到排针的平面线长均为 27.94762 mm。B 路另有两个垂直过孔，不能据此推断两路延时相等。

**推荐打开 `paired`。** 完整解压后，打开 `ViaLab/index.html` 查看五个副本的局部铜层。要在嘉立创 EDA 专业版编辑，先复制整个 `ViaLab/project/`，再打开其中的 `ViaLab.eprj3`。保留相对目录 `sch/Schematic2/` 和 `pcb/`。原理图位于 Board2 → Schematic2 → P1，PCB 位于 Board2 → PCB2。源码检出时对应 [paired/project](./paired/project/)。直接在证据目录里保存改动会使原来的清单失效。

![ViaLab 客户端三维预览](./ViaLab-3D.png)

## 看清引脚方向

以器件引脚号和顶层丝印为准。按上图摆放时，左侧排针从上到下为 3V3、IN、G，右侧两个排针各为 G、输出、G。电源只接 J1.3，J2、J3 中脚为各自独立的推挽输出，不要并接。实验目标为同一低压输入、共地和高阻测量，两路没有片上可编程逻辑。

| 端口 | 1 脚 | 2 脚 | 3 脚 |
| --- | --- | --- | --- |
| J1 输入 | GND | IN，0 至 3.3 V 逻辑 | V3V3，稳压 3.3 V 输入 |
| J2 上路 | GND | OUT_A | GND |
| J3 下路 | GND | OUT_B | GND |

| 位号 | 数量与功能 | 选用器件 |
| --- | --- | --- |
| U1、U2 | 2 个同相施密特缓冲器 | [C7836](https://www.lcsc.com/product-detail/C7836.html)，TI SN74LVC1G17DBVR，SOT-23-5 |
| C1、C2 | 每个 VCC 脚就近放 100 nF | [C14663](https://www.lcsc.com/product-detail/C14663.html)，0603 |
| R1 | 10 kΩ 输入下拉 | [C25804](https://www.lcsc.com/product-detail/C25804.html)，0603 |
| R2、R3 | 每路源端串联 33 Ω，供试验调整 | [C23140](https://www.lcsc.com/product-detail/C23140.html)，0603 |
| J1、J2、J3 | 3 个 2.54 mm 直插排针 | [C49257](https://www.lcsc.com/product-detail/C49257.html)，单排三针 |

按 [TI 数据手册 Rev Y 第 3 页](https://www.ti.com/lit/ds/symlink/sn74lvc1g17.pdf#page=3) 的 DBV 引脚核对两颗器件。1 脚 NC，2 脚 A，3 脚 GND，4 脚 Y，5 脚 VCC。去耦参见[第 12 页](https://www.ti.com/lit/ds/symlink/sn74lvc1g17.pdf#page=12)。33 Ω 是起始选值，尚无阻抗或波形实测依据。`HI-Z` 标注描述预期负载。

## 真实工程与结果

在嘉立创 EDA 专业版 4.1.126.e878aa07 中，用同一份原理图转板、放置、画线、铺铜、保存并重新打开。板框为 50.80 × 33.02 mm。10 个器件、29 个物理焊盘、2 个未使用脚、7 个网络、26 段走线、11 个普通过孔、两层实心 GND。11 孔中 2 个为 OUT_B、2 个为 V3V3、7 个为 GND。加上排针的 9 个孔，整板有 20 个金属化通孔中心。

| 实际副本 | 实验变量 | 重开 DRC | 飞线 | 按本例策略通过的换层点 |
| --- | --- | ---: | ---: | ---: |
| [far](./far/) | 两颗回流孔均远置 6.096 mm | 0 | 0 | 0/2 |
| [single](./single/) | 只将第一颗靠近至 1.016 mm | 0 | 0 | 1/2 |
| [paired](./paired/) | 两颗均靠近至 1.016 mm，L2/L3 完整 | 0 | 0 | **2/2** |
| [notch](./notch/) | L3 留缺口，第一颗孔环只与 L2 主铜接触 | 0 | 0 | 1/2 |
| [rescue](./rescue/) | 保留缺口，把第一颗孔移到另一侧 | 0 | 0 | **2/2** |

以板框左下角为原点，坐标单位为 mm。`OUT_B` 路径为 R3.2 → V1 (26.416, 10.160) → V2 (40.640, 10.160) → J3.2。最终两颗回流地孔分别在 (26.416, 11.176)、(40.640, 11.176)。`notch` 中 V1 地孔的 y 为 9.144。相同中心距下仅改变孔在缺口附近的位置就能改变结果。检查上限 1.2 mm 由[本例策略](./policy.json)定义，不是通用设计规范。

每个已布线副本提供原生文件工程、`before.json`、`after.json`、独立原理图 `schematic.net`、重开后的 `export.json`、`layers.zip`、`witness.ipc` 以及 `manifest.json`。`starter` 为预置规则、四层叠层和 A4 图框的空白工程。`placed` 已完成放件，尚有 20 条飞线。`reexport.zip` 是最终版再次出图的 Gerber，保留不同导出时钟及未用光圈供复核。教学用 `ViaLab.net` 只定义预期连接。

## 从仓库根目录复验

```sh
python scripts/eda_skill.py return-via lab --html vias.html
python scripts/eda_skill.py return-via audit examples/vialab/paired --json
python scripts/eda_skill.py eprj3 inspect --file examples/vialab/paired/project/ViaLab.eprj3 --placements --netlist examples/vialab/paired/schematic.net --json
python scripts/eda_skill.py gerber-diff --jlceda-reexport --before examples/vialab/paired/layers.zip --after examples/vialab/reexport.zip
```

本机有客户端时可以用 `python scripts/eda_skill.py return-via demo --out my-copy --html my-copy.html` 从已放件副本重新画板。要从空白页复画、验证已有设计或试移指定过孔，见[操作说明与支持范围](../../references/30-return-vias.md)。

## 使用边界

- 可下载包含客户端原生制造导出、BOM、坐标、引脚网表、预览及检查记录。交付检查执行 15 项，保留了一条「无编程或调试接口」提示。此电路无 MCU。交付包重新解包后对随包资料另验 4 项。
- 位置表包含 7 个贴片器件及 3 个直插排针。装配前单独确认 J1 至 J3 的插件方式、方向、采购与焊接。`Gerber_CustomLayer1.GCL` 是排针的引脚外形辅助层。`Drill_PTH_Through_Via.DRL` 是主钻孔文件的子集，不能重复钻。
- 已验证的是编辑器保存重开和指定几何条件。没有下单、打样、实物上电、示波器测量或 SI / EMC 验证。投产前仍需复核工厂实际层叠、器件库存、装配方向与本机负载条件。
