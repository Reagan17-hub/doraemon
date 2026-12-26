# 在嘉立创副本里缩短一段走线

需要定位绕线时先用 `scan`。已经知道端点就用 `measure` 或 `plan`。用户要改板、原生工程已保存并关闭、网表已确认、目标允许调整时，才用 `run`。收到试验包先用 `verify`。只比较布局时看[多版选板](./23-jlceda-layout.md)。

## 用样板离线复现

在 Skill 根目录运行，Python 3.10+，无需 EDA 或网络。每次换一个新的输出文件名。

```sh
python scripts/eda_skill.py trace-trial scan --snapshot examples/pulselab/B-auto-near.json --net examples/pulselab/PulseLab.net
python scripts/eda_skill.py trace-trial measure --snapshot examples/pulselab/B-auto-near.json --net examples/pulselab/PulseLab.net --pair U1.3/R3.1/R3.2/J1.3
python scripts/eda_skill.py trace-trial plan --snapshot examples/pulselab/B-auto-near.json --net examples/pulselab/PulseLab.net --pair U1.8/C3.1 --out-json plan.json
python scripts/eda_skill.py layout-compare compare --baseline examples/pulselab/B-auto-near.json --candidate examples/pulselab/D-diagonal-first.json examples/pulselab/E-diagonal-last.json --net examples/pulselab/PulseLab.net --policy examples/pulselab/shorten-policy.json --out-html paths.html --out-json paths.json
```

打开 `paths.html`。先看 U1.8 到 C3.1 的亮线。点「显示全板」沿浅色分支追到 U1.4 RESET。保持左 B 右 D，观察指标选「V3V3 线长」，看降幅从 50.3% 变到 2.0%。再看从 U1.3 经过 R3 到 J1.3 的路径。左右图可交换，铜层筛选只改变绘图。JSON 差值始终相对基线。「显示全板」只改变缩放。

B 有 42 对同网焊盘。排除铺铜网等受保护网络、通孔及不同面焊盘组合后，21 对进入路径筛查，5 对存在更短的走法。其中 V3V3 与 CV 上各有一对未见异网中心线相交。其余 3 对的直连都会穿过异网。先按有没有可避开交点的走法分组，再按预计节省的支路长度排序。**没有交点仍可能侵犯焊盘和线距**。扫描不会开板或决定哪个引脚最重要。用 `--signal V3V3` 限定网络，用 `--json` 查看跳过原因。大网超出计算预算时改用指定焊盘对。省略 `--net` 时没有独立的原理图对照。

## 先指定电气目标，再解释数字

在[Quilter 旁路电容约束](https://docs.quilter.ai/physics-constraints/bypass-capacitors)里，电容和具体供电脚关联，间距、[走线长度](https://docs.quilter.ai/physics-rule-checks-prcs/signal-path-length)和[换层](https://docs.quilter.ai/physics-rule-checks-prcs/layer-switch-count)分开检查。借鉴这个做法，先查数据手册和原理图，写清供电端、器件和回流端。在本板上将 100 nF 的 C3.1 与 U1.8 配对。U1.4 同在 V3V3，不能把它当作旁路目标。供电端缩短后另查 C3.2 到 U1.1 的返回路径。

| 想知道什么 | 示例键 | 测量边界 |
| --- | --- | --- |
| 位置是否足够近 | `span:U1.8/C3.1` | 焊盘中心直线距离。Quilter 的邻近检查采用最近边缘，两个数不能套用同一限值 |
| 是否绕行 | `path:U1.8/C3.1` | 同一网络中两焊盘间可见直线段中心线的最短投影路径，单位 mm |
| 路径上是否换层 | `hops:U1.8/C3.1` | 沿上述路径跨铜层的次数，包含识别到的通孔焊盘转换。与全板过孔个数分列 |
| 整网用了多少线 | `length:V3V3` | 该网络所有已采集直线段的总长度，含其他分支 |
| 信号经过串联器件有多长 | `path:U1.3/R3.1/R3.2/J1.3` | 逐对量 DRV 和 FOUT 后相加。中间两脚必须是同一双焊盘器件、分属不同网络。由设计者确认它是信号串接路径 |

跨器件链只用于 `measure` 和比较策略。`plan`、`run` 只对一对同网焊盘规划改线。这些指标可以放入 `max` 或 `minimize`。换层和过孔上限用非负整数。示例[策略](../examples/pulselab/shorten-policy.json)要求 L2 保持实心 GND 铺铜并限制其他网络走线，V3V3 直线段至少 0.24 mm，旁路中心距至多 2 mm、换层 0 次，串阻两侧累计至多 23 mm。合格后依次比较旁路走线、全板直线总长、过孔数。数值是本例的试验条件，不能直接当作厂规或其他芯片的要求。

程序按同网同层切分相交点、T 接点和重叠区间。通过支持的贯穿孔连接铜层。只给焊盘或过孔中心留 0.0011 mm 定位容差，遇到多个落点就停。两根相近的断线不会因这个容差自动接通。路径不含孔深、器件内部、焊盘内任意横移和铜面内流动。中心线无法还原时返回未知，缺项的版不能靠填零获胜。即使能量出路径，同网铺铜也可能提供并行通路。B 的 C3.2 到 U1.1 可沿显式走线量出约 22.134 mm 和两次换层，C 版依赖地铜，单靠显式走线无法给出数值。不能据此判断哪一版地回流更短。

## 成功例和失败例都要看

嘉立创 EDA 专业版 4.1.126，Windows 文件工程，PulseLab 两层板。基线和两份重开快照均为 9 个器件、25 个焊盘、7 个网、62 段直线、1 个过孔。仅尝试 U1.8 到 C3.1。保留 U1.4 的支路接点，原有 3 段路径中保留 1 段，移除其余 2 段，新建 2 段，保持 0.254 mm 线宽。

| 同一块板 | 中心距 mm | 目标走线 mm | V3V3 总长 mm | 全板直线 mm | 换层 | DRC 问题 / 飞线 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [B 原始](../examples/pulselab/B-auto-near.json) | 1.652 | 3.373 | 23.087 | 122.939 | 0 | 0 / 0 |
| [D 先斜](../examples/pulselab/D-diagonal-first.json) | 1.652 | 1.677 | 22.626 | 122.479 | 0 | 0 / 0 |
| [E 后斜](../examples/pulselab/E-diagonal-last.json) | 1.652 | 1.677 | 22.626 | 122.479 | 0 | 0 / 0 |

表格取自 `paths.json` 的 `metrics`，先按端点重算各段，汇总后取整。原始快照 `netTrackStats` 的逐段取整会带来微小差异。以取整前长度计算，目标走线少 **1.697 mm，约 50.3%**。留给 RESET 的铜仍在，整网只少 **0.461 mm，约 2.0%**。两版 DRV + FOUT 都是 22.749 mm。D 和 E 在策略指标上并列，按输入顺序保留 D。若想优先比较接地方式和整板重布，请回到 [A、B、C 试验](./23-jlceda-layout.md)，两次试验允许修改的范围不同。

另看一条更诱人的走法。

```sh
python scripts/eda_skill.py trace-trial plan --snapshot examples/pulselab/B-auto-near.json --pair U1.3/R3.1 --net examples/pulselab/PulseLab.net
```

DRV 从 10.175 mm 到预计 2.886 mm，两种方向都穿过 L1 的 TIME。交点约为 (14.8503, 4.1559) 和 (14.8590, 4.1559) mm。嘉立创实试两次，各报告 1 条 `Safe Spacing`，最小间距 0。两次飞线和 `failedItems` 都为 0，`state` 为 `failed` 且 `totalCount` 为 1。两份都淘汰。此时回到原始副本，重新考虑 TIME、RESET 的通道和回流。若只获准处理 DRV，不能挪动邻网。不要用改网名、挪焊盘或放宽规则换取通过。

## 自己的板怎样试

1. 先在原理图做完器件、引脚、未连接脚和 ERC 复核。导出同一修订的 Protel 2.0 网表，保存并关闭本地文件工程。保持 `.eprj3` 与 `sch/`、`pcb/`、`panel/` 一起。只支持一个已关联的板、一个 PCB 和可核对的原理图 UID。含其他资源、模拟工程、分块或特殊约束时先在客户端人工检查。不复制根目录下的其他附件。
2. 在[左侧网络面板](https://prodocs.lceda.cn/cn/pcb/side-panel-left-net/index.html)高亮信号，检查焊盘对和位置。整网统计不能代替一条分支。跨串阻时在 [设计 → xNet → 创建 xNet](https://prodocs.lceda.cn/cn/pcb/design-xsignals/) 选源头和目标，分析后点击结果行预览通路。脚本只量明确给出的链，不自动创建或修改 xNet 规则。
3. 先用 `layout-compare capture` 在工作副本采集快照，或用下面的 `run` 在新副本自动采集。确认目标没有天线、采样、阻抗、爬电、长度、热设计等额外约束。已知有差分对或等长组时停止自动试修。选定两端同层表贴焊盘、等宽、未锁、无换层且无目标网铺铜的一小段。
4. 手工操作时另建副本，先保留分支接点，再布直线与 45° 转角。借鉴 [Altium 局部走线优化](https://www.altium.com/documentation/altium-designer/pcb/routing/interactive) 的选择范围。使用嘉立创[布线 → 移除回路](https://prodocs.lceda.cn/cn/pcb/route-remove-loop/index.html)前看清新旧路径。成环时旧回路可能被自动移除，完成后检查相关过孔和每一条分支，重铺、跑 DRC、查飞线、保存关闭再打开。不能仅凭画面上没有旧线就认定修改正确。

下列命令中的文件名和焊盘编号替换成自己的工程。输出目录必须全新且在源工程目录外。运行期间不要打开试验工程，试验和重开可能需要几分钟。

```sh
python scripts/eda_skill.py trace-trial run --project board/board.eprj3 --net approved.net --pair U1.8/C3.1 --policy limits.json --out-dir trial --json
python scripts/eda_skill.py trace-trial verify --dir trial --project board/board.eprj3 --net approved.net --policy limits.json --json
```

没有自定义策略可省略两条命令的 `--policy limits.json`。默认先比指定路径再比总长。有自定义策略时 `path:指定焊盘对` 必须出现在 `minimize` 或 `max`。本命令不移动元件，即便对比策略里列了可动器件也保持位置不变。

## 把试验做成可浏览的记录

```sh
python scripts/eda_skill.py trace-trial report --dir trial --out-html review.html
```

可在 `--dir` 后并列多个已完成的试验目录，成功与失败案例可以一起看。每个目录都先离线复验。报告生成成功只代表记录可读并且通过一致性检查，最终决定看每个案例的标签。切换案例和方向，核对实线、拟移除的虚线和交叉网络。当前查看的方向不一定是已选中的方向。

当原生违规对象均为导线、层号匹配、报告坐标与预测点相距不到 0.0001 mm 时，显示报错位置吻合。此处按客户端的 mil 坐标转成 mm，阈值只用于对齐本例导出精度，不是线距规则。仅有交叉预测时不把它标为 DRC 证据。未通过的走线只画规划，不保存问题工程。打印按钮只打印当前案例。

## 如何判断保留

- 每个方向从相同源文件单独建立临时工程。先确认客户端进程、工程路径、项目和 PCB 身份。重读目标网全部直线段，按组修改。只尝试能节省至少 0.001 mm 全板铜线的方案。有一个内部分支时保留它的一侧，多分支、线段中间需要切割或原始检查不干净就停。
- 比较修改前后 DRC 状态、总数、失败项、违规和飞线。重新填充铺铜。客户端可能在未调用保存时自动写盘，因此试验仅在临时目录发生。通过才显式保存、关闭和重开。读回后按网络、层、锁、宽和双端点逐条核对，复查过孔、UID、封装、原理图、板框、规则与原生文件。已验证的普通贯穿孔在原生文件之间须精确保持。读回时孔径和外径允许 0.02 mil 的文件与 API 表示差异，这不是制造公差。原生铺铜区须有关联的非空填充路径，仍需另查实际连通。保留基线供复验，候选中只有通过核对且满足策略的工程才进入交付目录。写入超时不自动重试，若无法确认临时会话已关闭，查看报错提供的目录。
- 查看 `trial.json` 的 `decision` 和 `selectedProject`，按相对路径打开**另存的副本**。每个方向有 `*-audit.json`，其中 `temporaryFilesChanged` 是临时目录文件是否发生过可观察变化。无合格走法时不提供错误工程。至少有一份保存重开的候选时生成 `compare.html` 和 `compare.json`。无法形成走法时，保留基线、理由和无候选回执。输入或启动失败时可能没有回执，不能宣称已完成复验。
- `verify --dir trial` 离线重算并核对记录、原生工程和比较报告。可加外部原件、网表和策略独立比对。请用打包时同版 Skill，先复验后复制再开板。哈希能发现不一致，不能代替签名。离线复算不会重新执行 EDA 的 DRC。
- `run` 和 `verify` 退出 0 表示 `keep`，1 表示未选中新版，包括 `unchanged`、`reject`、`no-trial` 或 `unknown`，2 表示输入、客户端或证据异常。离线 `scan`、`measure`、`plan` 成功返回 0，只代表筛查、测量或规划完成。不可测路径不进入排名。
- 在原生视图查地铜缺口、换层回流、焊盘出线和相邻敏感信号。参考 [Flux EMC 复核项目](https://docs.flux.ai/flux/reference/emc-design-review)。最终复核丝印、孔、装配和制造输出。走线缩短只证明几何变化，纹波、环路阻抗、EMI、时序与实物工作情况仍须另验。 双层单地铜板还可用 [plane-trial](./25-reference-planes.md) 对照制造层，等长挪动折点避开缺口。缩短版若新增跨缝，保留原版再查。
