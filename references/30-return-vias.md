# 四层板的换层回流过孔与保存重开复验

适用于嘉立创 EDA 专业版的四层本地文件工程。先确认目标网络、路径方向、相邻的两层参考网和允许改动的孔位。两层都是同一个参考网，才可以用这里的缝合孔方法。信号改换不同电位的参考面时停下来复核回流拓扑，禁止用过孔短接两个电源域。

- [可编辑工程、五版对照与接线表](../examples/vialab/README.md)
- [公开方法与取舍](./22-ai-pcb.md) · [多层工程与封装核对](./29-multilayer-delivery.md)
- [采集与复验](../scripts/layout_support/return_editor.py) · [制造层核对](../scripts/layout_support/return_artwork.py) · [逐段与逐孔算法](../scripts/layout_support/return_paths.py)

## 先重放，再决定是否要动板

从技能根目录执行。离线模式只用 Python 3.10+ 标准库。`--html` 指向未占用的文件。`lab` 逐组复验五个真实工程，默认在报告里打开完整地层的通过版 `paired`。

```sh
python scripts/eda_skill.py return-via lab --html vias.html
python scripts/eda_skill.py return-via audit examples/vialab/paired --json
python scripts/eda_skill.py return-via compare examples/vialab/far examples/vialab/single examples/vialab/paired
python scripts/eda_skill.py return-via compare examples/vialab/notch examples/vialab/rescue
```

在报告里选「缺口下方」并放大 V1，轮流点 L2、L3。检查完整地铜与孔环之间有没有空隙。再换到「移至完整铜内」。两版的中心距完全相同，只有后一版的孔环同时接入了两层主地铜。

| 实验组 | 工程 | V1 最近地孔 | V2 最近地孔 | L2 / L3 完整接入地孔数 | 换层覆盖 | 重开 DRC / 飞线 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 完整地层 | `far` | 6.096 mm | 6.096 mm | 7 / 7 | 0/2 | 0 / 0 |
| 完整地层 | `single` | 1.016 mm | 6.096 mm | 7 / 7 | 1/2 | 0 / 0 |
| 完整地层 | **`paired`** | 1.016 mm | 1.016 mm | 7 / 7 | **2/2** | **0 / 0** |
| L3 缺口 | `notch` | 1.016 mm | 1.016 mm | 7 / 6 | 1/2 | 0 / 0 |
| L3 缺口 | `rescue` | 1.016 mm | 1.016 mm | 7 / 7 | 2/2 | 0 / 0 |

五版的原理图相同。组内固定板框、器件、铜线和铺铜边界。`compare` 拒绝跨组排名。`rescue` 用来验证缺口附近的试移，正式示例选用两层完整地铜的 `paired`。记录来自 2026-12-29 的 Windows 客户端 4.1.126.e878aa07。

## 在嘉立创重新画一次

先查看[嘉立创 CLI 指南](https://prodocs.lceda.cn/cn/api/guide/cli.html)，运行预检，核实客户模式和本地文件会话。在线库或缓存可用时可从空白页重建。每条写操作使用新的输出目录。不要直接把底层 JS 贴进正在编辑的工程。

```sh
python scripts/eda_skill.py invoke preflight --json
python scripts/eda_skill.py return-via prepare --out rebuilt
python scripts/eda_skill.py return-via demo --seed rebuilt/ViaLab/ViaLab.eprj3 --case paired --out drawn --html drawn.html
python scripts/eda_skill.py return-via audit drawn --json
```

已有放好元件的教学副本时可省去建图和库检索，运行 `python scripts/eda_skill.py return-via demo --case paired --out fresh`。默认从 [placed](../examples/vialab/placed/ViaLab/ViaLab.eprj3) 开始，仍需本机专业版客户端。`--case` 也接受其余四个对照名。失败对照会保留有完整证据的工程并返回 1。它们不能作为最终通过版。

### 实际走通的顺序

1. **先固定原理图意图。** [starter](../examples/vialab/starter/ViaLab/ViaLab.eprj3) 只有关联的 P1、A4 图框和预设四层规则的空 PCB。用 [P1 计划](../examples/vialab/P1-plan.json) 在编辑器放置器件，检查 29 个引脚栅格、2 个 NC、封装、原理图 DRC 和整页渲染，独立导出 Protel 2.0 网表，和[预期端点](../examples/vialab/ViaLab.net)逐网比对。原生 `.eprj3` 必须和 `sch/`、`pcb/` 同行。新项目开页失败时先查图框关联及页面是否就绪。
2. **从物理层序判断相邻层。** 本板 `getStackup()` 的单位为 mil。按 `zIndex` 从上到下复核 `1 / 361 / 15 / 362 / 16 / 363 / 2`，其中 361、362、363 为介质。L2 与 L3 采用正片信号层 15、16 各铺一块实心 GND，关闭保留孤岛。L4 是编辑器 ID 2。不能按 ID 大小推断上下关系。核对保存文件中生效的 `LAYER` 和 `LAYER_PHYS`，并重读规则当前值。
3. **板框和转板先验空。** 画 2000 × 1300 mil 闭合板框。C49257 的封装引用非铜辅助层 `LeadShapeLayer`。本版本新板已列出禁用的 Custom1 槽，`layerStatus=0`。先确认该槽可用，调用 `addCustomLayer()` 得到 71，改名、保存、重开确认状态 1，再执行 `importChanges`。检查位号、封装、29 个物理焊盘与 7 个网络后，按[放置表](../examples/vialab/placement.json)预览、应用并锁定。此时实读 20 条飞线。换封装时重新检查其附加层，不占用用户已有的自定义层。
4. **再分组布线。** [ViaLab 绘制脚本](../examples/vialab/vialab.js)从焊盘读坐标。先建 11 个普通通孔过孔并保存，再画主干、内层铺铜和丝印并保存，最后接入 IN 与 V3V3 分支。重建两层铺铜，核对 26 个实际线段、11 个过孔、0 条飞线及详细 DRC 后保存。首次试验先建共线铜线再补孔，OUT_B 出现 3 条未连接报告、2 条飞线。上述分组方案在本版本复画通过，仍需靠回读确认每块板。
5. **分会话验证。** 在自己的 CLI 副本读 `before.json`，关闭该会话，再新开同一副本生成 `after.json`。比对 PCB UUID、规则、元件位置及锁、独立网表、焊盘、线段、过孔和铺铜边界。重开后同会话导出两层填充、Gerber、钻孔、IPC-D-356A 和详细 DRC，导出后复查填充。要求 DRC 状态通过、失败项及总数为零、实际分组为空错，飞线数明确为 0。读取失败、未就绪和字段缺失都不算零。
6. **最后看板面和制造文件。** 原生 DRC 通过后仍发现旧版位号与丝印拥挤。重排文字后复读 GTO、GTS 和板框，文字到顶层开窗、图形、板边的保守下界分别是 0.8772、0.3556、1.651 mm。查看原理图和 2D、3D 预览，再比对 BOM、贴片坐标、装配面、角度与通孔件。

### 这块板的参数来源

- 参考 [JLCPCB 四层表](https://jlcpcb.com/features/4-layer-pcb)，本例铜与介质从上到下为 0.035 / 0.2104 / 0.0152 / 1.065 / 0.0152 / 0.2104 / 0.035 mm。合计 1.5862 mm，编辑器另计上下两层阻焊各约 0.010 mm。下单前按选定工厂的实际层叠重新确认。
- 规则名为 `ViaLab 4L 6-6 (0.30 mm drills)`。工程自定义最小线宽与线间距 6 mil，过孔最小孔径约 0.30 mm、最小外径约 0.50 mm。布线采用信号 10 mil、GND 12 mil、V3V3 16 mil，实际过孔内外径为 12 / 24 mil。本例的距离、线宽、间距和参考面条件均为设计选择。
- 试过仅修改铜层数，读到的介质顺序及厚度仍有异常。套用模板名也没有证实规则生效。随附空白工程已在关闭的独立副本中校准层记录与规则，再由客户端重开核验。请使用这份已复验模板，或在自己的工程中通过层叠管理器设置后重读。不得把模板名称当成工厂承诺。
- 为兼容该版本格式检查器，已在关闭的样本副本补全客户端省略的属性默认值及图页坐标系。随后重新在客户端打开、读回及导出。单独校验文档可能提示 `REF_UNVERIFIABLE`，需再运行整目录 `eprj3 inspect --placements --netlist`。

## 换到自己的四层板

先另存并关闭文件项目，指定独立导出的原理图网表。参考 [policy.json](../examples/vialab/policy.json) 另写本板策略。`from`、`to` 使用「位号.焊盘号」，`signal` 必须只有这两个端点。`reference` 指定同一参考网。距离字段一律按 mm 填入。确认阈值依据来自实际层叠、边沿速率、设计规则或明确的试验假设。

```sh
python scripts/eda_skill.py return-via capture board/board.eprj3 --netlist board.net --policy limits.json --out baseline --html baseline.html
python scripts/eda_skill.py return-via audit baseline --json
```

1. 逐段沿实际走线恢复连续路径。L1 查 L2，L4 查 L3。在中心线和线宽加余量的范围内分别求与铜区、空洞及钻孔的连续交集。只允许紧连端点且没有覆盖整段的局部避空。示例的 `viaReliefMm`、`padReliefMm` 分别是 0.90、1.45，边缘余量 `marginMm` 是 0.05。走线中间的独立空隙始终保留。
2. 将内层 G1、G2 与实际保存的 `POUR/POURED`、API 填充、焊盘、孔位和走线配准。按 4.5 格式的整数坐标比较平方距离，先判定再显示舍入数值。示例的 `maxDistanceMm=1.2` 是本次筛查上限。`legendMarginMm=0.15` 是本次顶层文字避让目标。
3. 每个换层点要求一颗独立的同网通孔地孔。要求整圈孔环在两层主铜区内，从信号孔向地孔孔环的径向直线路径没有额外断口。孤立闪孔、单层接触、距离合格但两层之间有缝都不能通过。用一对一匹配防止同一地孔被重复计入。实际电流的传播路径仍需仿真或实测。
4. 读 `switches` 判断是超距 `too-far`、孔环接触不足 `plane-contact`、径向有阻挡 `blocked` 还是共享冲突 `shared`。同时检查 `runs[].clear` 和 `checks.legend.clear`。`covered` 只计换层点，最终看 `passed`。

### 只试移指定地孔

```sh
python scripts/eda_skill.py return-via plan examples/vialab/notch --allow examples/vialab/move-notch.json
python scripts/eda_skill.py return-via trial examples/vialab/notch --allow examples/vialab/move-notch.json --out shifted --html shifted.html
python scripts/eda_skill.py return-via trial examples/vialab/far --allow examples/vialab/move-far.json --out near --html near.html
```

- [白名单](../examples/vialab/move-notch.json)按制造层孔中心指定可移动地孔。排除锁定孔、碰到焊盘或走线的孔、已配对的孔。按换层先后选择最近的获准地孔，沿 +Y、−Y、+X、−X 查找固定偏移的可行位置。只给出局部候选，不保证全局最优。示例偏移 1.016 mm，孔环到其它铜的预筛间隙 0.254 mm。
- `trial` 先在新副本核实基线，按预览确认孔 ID，移动后重铺、运行 DRC、清点飞线、保存、关闭并重开。验证获准孔位外的原生记录没有意外变化，复核制造层和独立网表。本次 `notch` 只将 V1 地孔从 (26.416, 9.144) 移到 (26.416, 11.176) mm，保留原缺口，覆盖从 1/2 到 2/2。`far` 两颗地孔都从 y=16.256 移到 11.176 mm，覆盖从 0/2 到 2/2。
- 写操作超时后先查副本与会话，禁止在同一状态盲目重复写入。库检索超时可先用已放件副本验证布线。若必须重建原理图，待库恢复后从全新副本重跑 `prepare`。CLI 只销毁自己创建并确认身份的会话。

## 复查范围和退出码

`audit` 只读校验清单内文件摘要并重算几何。它不能离线重跑编辑器 DRC，也不能证明文件的作者或时间。需要当下状态时重新 `capture`。`compare` 至少一个候选通过时返回 0，查看 `accepted` 确定哪一版可用。`lab` 以两组预期结果都复现为成功。单版 `audit`、`demo` 或 `capture` 以该版检查通过为 0，证据齐全且需复核为 1。输入不支持、证据冲突、原生检查异常或试移未获验证返回 2，不能据此判断通过。

当前支持 4.1.126 已验证的窄格式。单板、非负坐标、矩形板框、顶面贴片及圆钻通孔、外层直线、普通通孔过孔、两块正片同网实心内层铜，IPC-D-356A 为 CUST 0，无网络别名。信号限无分支、无环的两端点路径，最多 64 个换层点。负片、电源与地互换、盲埋孔、热焊盘式地过孔、多岛、复杂开槽及不同方言转逐层人工或专用工具复核。几何未通过只表明缺乏所要求的局部通道，无法由此计算实际回流电感、阻抗、眼图或辐射。参阅 [TI 回流示例](https://www.ti.com/lit/an/slla414a/slla414a.pdf#page=8) 时也要保留其接口背景。
