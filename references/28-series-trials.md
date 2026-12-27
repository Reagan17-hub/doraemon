# 源端串阻、支线和局部线宽的副本试修

**先指明要保护的信号。** 从原理图或器件资料确认发送脚、接收脚、串联器件两脚及信号方向。把源端、负载侧和总长分别列出。对多负载网，先声明哪两个点构成主路，再定位每个岔点和末端。没有驱动方向、改动权限或合格窗口时，只量现状。

| 想回答的问题 | 使用入口 |
| --- | --- |
| 哪些电阻可能串在信号线上 | `list` 列出两脚分属不同网络的电阻和所有其他接点。逐一确认上拉、下拉、分压和串联用途 |
| 主路经过哪里、哪一段超限 | `path` 核对网表、逐层走线和分支。可加 `--window`、配对 Gerber 和 `--ipc` |
| 想在几个允许的位置中试画 | `plan` 只预筛。需要真实改板再 `run`，用 `verify` 重放结果 |
| 手里已有几份导出 | `compare` 严格比较同一串阻的合法平移及两条引线。对照板还有其他变化时用 `path` 描述，不能据此批准替换 |
| 在同一块板上核对多条信号 | `screen` 对每版的快照和制造层只配对一次，列出同时满足所有路径限制的版本。不会把几份结果拼成一个合格版 |
| 想复现实验 | [实画样本清单](../examples/serieslab/README.md)可以离线使用。[重画教学板](#重画教学板)需要嘉立创 EDA 专业版 |

## 三个离线实验

在 Skill 根目录用 Python 3.10+ 运行，命令可直接复制。离线分析仅需标准库。输出文件选新路径。

### 一　总长相同，串阻该放哪一端

```sh
python scripts/eda_skill.py series-trial list --snapshot examples/serieslab/far.json --net examples/serieslab/SeriesLab.net
python scripts/eda_skill.py series-trial compare --snapshot examples/serieslab/far.json --gerber examples/serieslab/far.layers.zip --candidate examples/serieslab/hook.json examples/serieslab/hook.layers.zip --candidate examples/serieslab/middle.json examples/serieslab/middle.layers.zip --candidate examples/serieslab/spaced.json examples/serieslab/spaced.layers.zip --candidate examples/serieslab/near.json examples/serieslab/near.layers.zip --net examples/serieslab/SeriesLab.net --policy examples/serieslab/policy.json --out-html sites.html --out-json sites.json
```

打开 `sites.html`，点行切换，试用「放大源端」「叠加原板」「底层铜区」。`U1.4/R2.1/R2.2/U2.2` 按顺序给出两对端点。`DRV` 连接 `U1.4 → R2.1`，`LINK` 连接 `R2.2 → U2.2`。两段之间是器件，不能短接。`R1` 是输入下拉，不能因它也有两脚就当作源端串阻。

| 重开版 | R2 中心 x（mil） | 源侧焊盘净距（mm） | DRV（mm） | LINK（mm） | 两段合计（mm） |
| --- | ---: | ---: | ---: | ---: | ---: |
| far | 1280 | 15.53530 | 16.48714 | 2.26314 | 18.75028 |
| hook | 1280 | 15.53530 | 18.27571 | 2.26314 | 20.53885 |
| middle | 1000 | 8.42330 | 9.37514 | 9.37514 | 18.75028 |
| spaced | 760 | 2.32730 | 3.27914 | 15.47114 | 18.75028 |
| near | 705 | 0.93030 | 1.88214 | 16.86814 | 18.75028 |

- **只看总长会漏掉位置。** `far → near` 源端缩短 14.605 mm，负载侧增加相同长度。四个直线版本的合计完全相同。
- **只看焊盘净距会漏掉绕行。** `hook` 和 `far` 的器件位置相同，`hook` 的 DRV 多走约 1.789 mm。
- **比较时一次改一个条件。** [源端策略](../examples/serieslab/policy.json)要求源端 ≤ 4 mm、源侧焊盘净距 ≤ 3 mm、负载侧 ≤ 18 mm、合计 ≤ 19 mm，再按源端最短优先，选 `near`。换成 [priority-only.json](../examples/serieslab/priority-only.json) 并使用新输出名，只把排序改成最小化较长的一段，会选 `spaced`。此时 `middle` 仍超限。再换成 [balanced.json](../examples/serieslab/balanced.json)，将前三项上限均放宽到 20 mm，合计上限不动，才选 `middle`。
- **控制最近距离。** 在 `far` 上运行 `plan` 共预筛 21 种路径组合。`x=680 mil` 的源端只有 1.24714 mm，但焊盘外包框间距仅 0.2953 mm，低于本例 0.65 mm。该点只做几何预筛，没有试画。间距按焊盘包围框与周围图形保守估计，元件本体、庭院和高度另核。

本例预先指定 R2 服务单向输出。对直流耦合 LVCMOS，参考 [TI SNAA377 第 4.1.1 节](https://www.ti.com/lit/an/snaa377/snaa377.pdf#page=21)理解源端串联端接与 `RO + RS ≈ Z0`。阻值取决于驱动输出阻抗、叠层、传输线和边沿。33 Ω 是这块教学板上的元件值，不能把这次几何排序直接用于阻值选择或推断波形。双向总线、多驱动、阻容滤波、差分链路和负载端端接需要各自的目标。

### 二　同一主路，支线为什么不同

```sh
python scripts/eda_skill.py series-trial path --snapshot examples/serieslab/inline.json examples/serieslab/far.json examples/serieslab/dogleg.json --pair J1.2/U1.2 --net examples/serieslab/SeriesLab.net --max-stub-mm 2 --out-html taps.html --out-json taps.json
```

三版主路 `J1.2 → U1.2` 都是 **10.12952 mm**。点右侧的岔点坐标可放大对应支线。

| 版本 | R1.1 与主路关系 | 实量最长支线 | 示例上限 2 mm |
| --- | --- | ---: | --- |
| inline | 主路直接经过焊盘 | 0 mm | 符合 |
| far | 从 (7.620, 10.160) mm 直达 R1.1 | 1.78562 mm | 符合 |
| dogleg | 从 (9.271, 10.160) mm 转折到同一焊盘 | 2.91586 mm | 需复核 |

这是下拉电阻的三种接法。`inline` 连同 R1 的接地引线一起变动，所以只作路径对照。不要把 R1 称为已注册的测试点。检查测试点时，可依同一办法区分串在线内、支线末端和没有明确接通三种情况，再用[嘉立创测试点报告](https://prodocs.lceda.cn/cn/pcb/export-test-point-report/)另核测试属性和可达性。

从主路到每个叶节点计长，存在共用支线时，`branchMm` 对每段铜只算一次。`danglingCount` 记录没有焊盘的末端。单一树形网络可用 `[d(A,T) + d(T,B) − d(A,B)] / 2` 复核 T 到 A–B 主路的距离，其中 d 沿铜线计长。遇到环路、重叠、断开的铜段、同网铺铜、无法落实的过孔或缺失接点，停止判定。中心线投影不代表信号实际电流分布。

### 三　最窄线宽相同，为什么只修一版

```sh
python scripts/eda_skill.py series-trial path --snapshot examples/serieslab/neck20.json examples/serieslab/neck120.json examples/serieslab/step95.json examples/serieslab/widened.json --net examples/serieslab/SeriesLab.net --pair U1.4/R2.1/R2.2/U2.2 --window examples/serieslab/width.json --out-html width.html --out-json width.json
python scripts/eda_skill.py series-trial plan --snapshot examples/serieslab/neck120.json --gerber examples/serieslab/neck120.layers.zip --net examples/serieslab/SeriesLab.net --policy examples/serieslab/repair-width.json --out-html repair.html
```

[教学窗口](../examples/serieslab/width.json)规定 0.24–0.27 mm，两端数值都算合格。主路同层连续超出上下限的部分算一个区间，在合格段、换层或跨器件时断开。最长连续段和全部越界段合计分别受 1 mm、1.5 mm 上限约束。支线不计入分母。此处仅比较用户指定窗口，不计算载流量或阻抗。

| 重开版 | DRV 宽度（mil） | 累计越界 | 占两段主路 | 决定 |
| --- | --- | ---: | ---: | --- |
| neck20 | 10 / 8 / 10 | 0.508 mm | 2.71% | 已符合，保持原样 |
| neck120 | 10 / 8 / 10 | 3.048 mm | 16.26% | 超过两项上限 |
| step95 | 10 / 9.5 / 10 | 0 mm | 0% | 验证单段改宽，仍有三段 |
| widened | 10 | 0 mm | 0% | 验证三段重建为一段 |

四版主路径都是 **18.75028 mm**。在 `neck120` 的 DRV 上，超限区从 (20.447, 9.21004) 到 (23.495, 9.21004) mm。把[试修策略](../examples/serieslab/repair-width.json)里的 `maxChangeMm` 从 3.1 降到 3.0 即拒绝，不拆段规避长度上限。换成 9.5 mil 需要另一份明确指定 `toMil` 的策略。

**实画时发现的保存陷阱。** 在专业版 4.1.126 的一次新副本试验中，使用 [PrimitiveLine.modify](https://prodocs.lceda.cn/cn/api/reference/pro-api.pcb_primitiveline.modify.html) 将中段从 8 改为 10 mil。新线立刻替代三条旧线，保存后当前窗口显示 34 条线、DRC 0、飞线 0。关闭并重开却有 36 条，原 8 mil 中段仍在。该次结果被拒绝。不要把这个观察推广到所有版本和所有改宽场景。

- 两侧宽度不同时，按原 ID 改宽并核查两端、层、网络和全板其余走线。本例独立的 9.5 mil 对照重开通过。
- 如果目标网络由三根连续共线的未锁定走线组成，只有中段需加宽到两侧的宽度，先证明这三根线同层、同网、无缺口、重叠或折返。在**新副本**同一命令组仅移除这三根，再按原两端创建一根直线。原来两侧铜的宽度和范围均保持。核对删除三根、新建一根，其余图元不变。10 mil 实画重开保留了 34 条线。
- 其他意外合并、分裂、缺段、改锁、切页或无法解释的结果停止。不要在执行状态不明的副本重发修改命令。`layout-compare reopen` 可并排看保存前后是否丢铜。直线端点仅在距离网格点不超过一个浮点步长时消除表示差异，如 `4.810759999999999` 和 `4.81076` mm。无法无损表示的目标端点不做试修。

## 在自己的板上试修

1. 确认是已保存并关闭的本地 `.eprj3` 文件工程，保留原有目录与配套文件。准备同版本原理图导出的 Protel 2 网表。使用 `invoke preflight` 检查客户端，先运行只读采集。不要从 PCB 反推一份网表来充当独立依据。
2. 依据器件资料和设计意图写自己的策略。`source` 和 `load` 是两对有顺序的脚号，网络、料号与实板逐项一致。`offsetsMil` 最多 12 个允许的相对偏移，0.1 mil 步进，原地重布隐含。`chamferMil` 也是 mil。其余长度上限、净距、参考地余量都用 mm。`priority` 可取 `sourceMm`、`loadMm`、`totalMm`、`worstMm`。不要沿用教学板的丝印数量。
3. 筛查局部避让、焊盘净距、整条走线在底层地铜上的投影和余量，再看入围项。只读 `check` 看原板，`plan` 看预测。`run` 对入围的最多两个位置分别从同一基线复制，更新后重铺铜、跑原生 DRC 与飞线检查、保存、关闭、重开、重新出图。合格者按事先给定的顺序保留，原工程不回写。
4. 改线宽单独使用 `mode=widthOnly`，明确目标网、原宽、目标宽、最大改动长度和窗口。只加宽一个完整且未锁的超限线段。选中该模式时不能同时移件。先验证前一次改动，再用新工程作为下一次的输入。

```sh
python scripts/eda_skill.py invoke preflight
python scripts/eda_skill.py series-trial capture --project board/board.eprj3 --reference GND --net approved.net --out-dir capture
python scripts/eda_skill.py series-trial check --snapshot capture/baseline.json --gerber capture/baseline.zip --policy limits.json --net approved.net
python scripts/eda_skill.py series-trial plan --snapshot capture/baseline.json --gerber capture/baseline.zip --policy limits.json --net approved.net --out-html plan.html --out-json plan.json
python scripts/eda_skill.py series-trial run --project board/board.eprj3 --net approved.net --policy limits.json --out-dir trial
python scripts/eda_skill.py series-trial verify --dir trial --project board/board.eprj3 --net approved.net --policy limits.json --json
python scripts/eda_skill.py series-trial report --dir trial --out-html checked.html
```

**自动改动的边界。** 双层、顶层显式直线、对应底层完整参考地证据，路径无过孔、支路或额外接点。试位要求矩形板框、锁定驱动和负载、两端异网的顶层正交贴片电阻，两个网各两脚，电阻与两段等宽引线允许编辑，每侧最多 24 段。两侧宽度可以不同。局部试位最多 1000 根走线和 500 个焊盘加过孔。差分对、等长组、焊盘对规则、约束区、原生 xNet 或特殊分组等需要单独审查。未满足条件时给出证据和停止原因，不自动解除约束。

**读懂结果。** `plan` 运行成功只表示预筛完成。查看 `shortlist` 和 `stop`。`compare` 的 `recommend` 只推荐已有快照。`run` 的 `keep` 给出 `selectedProject`，`unchanged` 保持原板，`reject` 没有可交付候选。`review` 提示已测得超限或出图问题。输入不一致或证据不完整会 `stop`。常规成功退出 0，需要复核或拒绝退出 1，停止退出 2。上面的支线和线宽对照各有一份故意超限，生成报告后退出 1 属预期。`demo` 和 `report` 以生成是否成功作为退出码，另读 `pathDecision` 或复验决定。

**交付。** 保留完整 `trial` 目录和原始输入。`verify` 离线重算计划、可选工程、原生文件、制造层、报告和记录，校验提供的外部输入。省略外部参数只复核归档内部。它不会重新运行编辑器 DRC。使用相同版本的 Skill 重放，报告模板也受校验。改动已选工程前先复制整个工程子目录，避免破坏证据。

## 重画教学板

**实画环境**　嘉立创 EDA 专业版 4.1.126，本地文件工程，可查询器件库。先新建并关闭名为 `SeriesLab` 的空白文件工程，一张关联的 `P1` 和一块无板框的 PCB。若拿到配套工程包可直接用其中的空白模板。保持 `.eprj3` 以及 `sch`、`pcb`、`panel` 相对目录。每次输出到全新目录。

```sh
python scripts/eda_skill.py series-trial demo --project blank/SeriesLab/SeriesLab.eprj3 --variant straight --out-dir built
python scripts/eda_skill.py series-trial run --project built/SeriesLab/SeriesLab.eprj3 --net built/SeriesLab_NET.net --policy built/policy.json --out-dir source-test
python scripts/eda_skill.py series-trial verify --dir source-test --project built/SeriesLab/SeriesLab.eprj3 --net built/SeriesLab_NET.net --policy built/policy.json
```

| `--variant` | 可复现的对照 | 重开直线数 | 看哪里 |
| --- | --- | ---: | --- |
| `straight` | R2 偏负载端、R1 直支线 | 34 | `review.html` 中的两个优先试画位置 |
| `inline` | R1.1 在主路上 | 33 | `pathDecision=measured`，主路内途经 R1.1 |
| `dogleg` | R1.1 支线绕行 | 36 | `pathDecision=review`，2.91586 mm |
| `neck20` | 20 mil 长的 8 mil 导线 | 36 | `measured`，0.508 mm |
| `neck120` | 120 mil 长的 8 mil 导线 | 36 | `review`，3.048 mm，之后可用 `repair-width.json` 单独试修 |
| `hook` | R2 不动，源端绕行 | 38 | 预筛含原地缩线与移位方案 |

1. 按[原理图计划](../examples/serieslab/P1-plan.json)画 3.3 V 单向缓冲示例。J1/J2 均依次为地、输入或输出、V3V3。两片 [SN74LVC1G17DBVR](https://www.ti.com/lit/ds/symlink/sn74lvc1g17.pdf#page=3) 的 1 脚按封装标 NC，2 脚输入、3 脚接地、4 脚输出、5 脚供电。每片配 100 nF，R1 为 10 kΩ 下拉，R2 为 33 Ω 串阻。复核 8 个器件、24 个引脚，6 网共 22 个接网脚及 2 个 NC，导出独立原理图网表。
2. 导入联动 PCB，再按[教学布局](../examples/serieslab/placement.json)放置。板框 2000 × 800 mil，即 50.8 × 20.32 mm。首次导入后保存并重开，本轮客户端此时会规范化叠层与规则。先确认库、焊盘方向、坐标和板框，再做布线预览。换库或换版后重新核对，不能按示例硬套坐标。
3. 按[实画脚本](../examples/serieslab/serieslab.js)先画主干，再从已存在的准确节点接支线。顶层信号，底层 GND，两颗接地过孔。对分支、变宽点都保留坐标。先做原生检查，再重开读回和导出。`demo.json` 收录原理图网格、器件布局、PCB 重开和预筛结果。
4. 需要在客户端人工对照时，按[官方 xNet 流程](https://prodocs.lceda.cn/cn/pcb/design-xsignals/)在**另一个检查副本**进入「设计 → xNet → 创建 xNet」，选 U1、U2，从 DRV 分析通过一个元件的路径，逐脚确认经过 R2，检查左侧网络树显示的长度。这里是文档给出的人工复核途径。本轮没有创建原生 xNet 组，数值均来自显式铜线，不计器件内部和过孔孔壁长度。

## 把两项改进放到同一块板

从 `inline` 的文件工程副本出发，保持 R1 不动，再用源端策略试画 R2。两个候选都通过复验，选出 `res-01`，收录为 `combined`。复核时给两条路径分别设条件。不要用 `far → combined` 做只允许移动 R2 的 `compare`，这里连 R1 也变了。

```sh
python scripts/eda_skill.py series-trial path --snapshot examples/serieslab/combined.json --net examples/serieslab/SeriesLab.net --pair J1.2/U1.2 --max-stub-mm 0 --ipc examples/serieslab/combined.ipc --out-html input.html
python scripts/eda_skill.py series-trial path --snapshot examples/serieslab/combined.json --net examples/serieslab/SeriesLab.net --gerber examples/serieslab/combined.layers.zip --reference GND --ipc examples/serieslab/combined.ipc --pair U1.4/R2.1/R2.2/U2.2 --window examples/serieslab/width.json --max-source-mm 4 --out-html output.html
python scripts/eda_skill.py series-trial compare --snapshot examples/serieslab/inline.json --gerber examples/serieslab/inline.layers.zip --candidate examples/serieslab/combined.json examples/serieslab/combined.layers.zip --net examples/serieslab/SeriesLab.net --policy examples/serieslab/policy.json --out-html inline-to-combined.html
python scripts/eda_skill.py series-trial check --snapshot examples/serieslab/combined.json --gerber examples/serieslab/combined.layers.zip --net examples/serieslab/SeriesLab.net --policy examples/serieslab/policy.json --out-json check-combined.json
```

在 `check-combined.json` 查看 `registration`，本板 `topTracks=33`、`bottomTracks=0`、`pads=24`、`drillCount=8`、`groundAnchors=2`、`exportPassed=true`。`path` 配套制造层的结果在 `items[].registration`，它核对几何配准。`check` 还会按策略检查出图丝印。所有 `max` 上限均包含等号，要求严格小于时另查未取整的读数。

### 同一版能否同时满足两条路径

在 Skill 根目录运行下面的对照。先只给 `inline` 与 `near`，看清两列各有一项符合时为什么仍然没有入选。第二次加入 `combined`。

```sh
python scripts/eda_skill.py series-trial screen --snapshot examples/serieslab/inline.json examples/serieslab/near.json --gerber examples/serieslab/inline.layers.zip examples/serieslab/near.layers.zip --reference GND --net examples/serieslab/SeriesLab.net --requirements examples/serieslab/requirements.json --out-html split.html
python scripts/eda_skill.py series-trial screen --snapshot examples/serieslab/inline.json examples/serieslab/near.json examples/serieslab/combined.json --gerber examples/serieslab/inline.layers.zip examples/serieslab/near.layers.zip examples/serieslab/combined.layers.zip --reference GND --net examples/serieslab/SeriesLab.net --requirements examples/serieslab/requirements.json --out-html together.html --out-json together.json
```

| 同一份快照 | 输入最长支线 = 0 | 输出首段 ≤ 4 mm，负载段 ≤ 18 mm，合计 ≤ 19 mm，并符合线宽窗口 | 同时满足 |
| --- | --- | --- | --- |
| `inline` | 0，符合 | 首段 16.48714，待查 | 否 |
| `near` | 1.78562，待查 | 首段 1.88214，符合 | 否 |
| `combined` | 0，符合 | 首段 1.88214，符合 | 是 |

第一条命令预期生成报告并退出 1。第二条的 `matched` 只含 `combined`。把[样本目录](../examples/serieslab/README.md)的 12 份同源快照逐一配对后，交集仍只有这版。点击版本名看各段读数、超过了哪条限制、原始文件摘要。切换「符合 / 待查 / 全部」只改变显示。

- **准备输入**　给 1–16 份同源快照，每份配同次 Gerber。顺序一一对应。可选 `--ipc` 时同样逐一对应。原理图网表、器件及封装身份、规则、原生检查、制造层任一不符即停止，不丢弃失败行后继续宣称通过。
- **写明范围**　照[示例](../examples/serieslab/requirements.json)填 `paths`，含 1–16 条不重复的有向 `pair`，每项至少一条限制。可用 `maxSourceMm` 限首段，`maxLoadMm` 限两段式路径的第二段，`maxLengthMm` 限主路合计，`maxStubMm` 限最长支线。`window.maxTotalMm` 只限累计线宽越界长度。没有焊盘的悬空末端会使本项不符合。
- **读懂输出**　退出 0 表示至少有一版同时符合，各版次序保持输入顺序。退出 1 表示没有，退出 2 表示证据或参数不完整。不要用单列最优拼出虚拟版本。配准只确认制造层与快照对应，参考地还要另查。只允许改动 R2 时，仍须按 `compare` 或 `run` 的变更范围单独复核。

重开后，IN 主路 10.12952 mm，途经 R1.1，无额外支线。DRV 为 1.88214 mm，LINK 为 16.86814 mm，两段均为 10 mil。DRC 和飞线为 0，IPC 与 Gerber 分别核对到 33 段顶层走线。R1.1 的高精度出图中心 y 为 10.15898 mm，导线中心为 10.16 mm，铜线穿过焊盘，中心线读数只代表当前快照精度。

### 已选路径下方有地铜，全板也都连续吗

```sh
python scripts/eda_skill.py plane-trial scan --snapshot examples/serieslab/combined.json --gerber examples/serieslab/combined.layers.zip --net examples/serieslab/SeriesLab.net --reference GND --margin-mm 0.1 --terminal-mm 0 --out-html ground.html
```

`combined` 的 DRV 和 LINK 两段均未发现底层参考地缺口，按 0.1 mm 余量检查也通过。整板不豁免端点时，21 对中有 12 对需要查看，按共享区间合并为 4 处。位置是排针的 `J1.2`、`J2.2`、`J1.3`、`J2.3`，对应 IN、OUT、V3V3 的通孔周围，试位前后相同。每处从端点起有 1.05654 mm 的线路投影落在地铜避空内。应保留异网隔离，结合连接器地脚、线缆和实际返回路径复核。不能把 12 对当成 12 个缺口，也不能把局部通过写成全板无待查项。

## 交叉核对输出

```sh
python scripts/eda_skill.py series-trial path --snapshot examples/serieslab/near.json --net examples/serieslab/SeriesLab.net --gerber examples/serieslab/near.layers.zip --reference GND --ipc examples/serieslab/near.ipc --pair U1.4/R2.1/R2.2/U2.2 --max-source-mm 4 --out-html proof.html
```

从 PCB 导出 [IPC-D-356A](https://prodocs.lceda.cn/cn/pcb/export-ipcd356a/)、[BOM](https://prodocs.lceda.cn/cn/pcb/export-bill-of-materials-bom/)、[贴片坐标](https://prodocs.lceda.cn/cn/pcb/export-pick-and-place-file/)及 Gerber，保留文件名、单位、分隔符、层别和摘要。示例 IPC 来自 `near` 工程的独立重导。多份快照时，`--ipc` 和 `--gerber` 各按快照顺序逐个配对，数量相同。可只提供其中一种，Gerber 需同时给参考网。

- **自动核对范围**　IPC 按实测的嘉立创 UTF-8、`CUST 0` 子集，0.1 mil 即 0.00254 mm 为一步。逐条核对网络和 NC、24 个焊盘、2 个过孔、34 段顶层线。`378` 之后的 `078` 继承前文坐标，漏掉续行会少线。只支持该双层、正交矩形表贴焊盘、圆孔贯穿与顶层直线等已验证格式。遇到命名映射、其他层、未知单位或图元则停。此结果不能代替板框、阻焊、完整铺铜或可探性检查。
- **同版独立检查**　`near` 的 BOM 和坐标 CSV 实为制表符分隔，与各自 XLSX 的非空行逐项相符。5 行 BOM 展开为 8 个位号，坐标表含 6 个表贴件和 2 个通孔排针。先对位号、料号、封装和数量，再核坐标、转角、面别。`R2.1` 在飞针表为 675.34 mil，顶铜 x=17.15364 mm，贴片表 17.154 mm，IPC 为 6753 步，快照为 17.153 mm。按各自量化方式回算，不能给所有文件套一个固定误差。
- **别把文件行数当实物数量**　飞针表 30 行中，6 只排针通孔脚各有两条记录。先核对除行号外的内容，再得出 24 个独立器件焊盘。`U1.1` 和 `U2.1` 的自动网名要回到原理图 NC、快照空网和 IPC 的 `N/C` 确认。总钻孔文件 8 孔包含过孔子表中的 2 孔。顶层锡膏有 14 次闪光和 4 个异形封闭区，一共覆盖 18 个表贴焊盘中心。上述数字只属于这批文件。
- **保留原始精度**　`near` 的 IN 主路加直支线按端点合计 11.91514 mm，`netTrackStats` 中为 11.916 mm，和逐段先保留三位再加相符。比较限值用实际分段的端点。`path` 不会自动执行上述 BOM、飞针或锡膏检查，需另核。两次导出文件摘要不同时可按[同版重导核对](./27-bypass-trials.md)比较实际制造指令，不能互换绑定的 ZIP。

本例验证范围止于原理图、编辑器、保存重开、几何和导出一致性。尚未制板、贴装、上电或测量反射、时延、阻抗及 EMI。
