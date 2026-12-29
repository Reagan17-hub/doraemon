# AI 画板方法与工程判断

用户要“AI 画板”“优化布线”“选一版”时，先看手里有什么。只有需求，先分解功能并核对器件。已有板，留下副本再试布局或走线。已有多份快照，直接按[嘉立创实作与选版](./23-jlceda-layout.md)复验。用户只要方法时，给一条能复现的检查和一个会改变结论的反例。

## 先写一张能被推翻的方案表

逐项记录来源。用户约束、数据手册建议、实测值、暂定目标分开写。例子来自 [PulseLab](../examples/pulselab/P1-plan.json)，更换芯片或层叠时重新判断。

| 要确认的事 | 本例如何落到工程 | 什么情况要回到上一步 |
| --- | --- | --- |
| 输入、输出、负载和失效状态 | J1.1 输入 3.3 V，J1.2 地，J1.3 给高阻输入，U1.4 复位脚接电源 | 外接负载、供电范围或接口脚序改变，重查电平、驱动和保护 |
| 功能块之间的连接 | 用 7 个网络和 25 个引脚写成[端点表](../examples/pulselab/PulseLab.net)，再画图 | 任一脚跨网、编号错、没有指定回流，先纠正原理图 |
| 不允许改变的部分 | 板框、两层叠层、规则、地铺铜边界、接口 J1 坐标及锁、已有锁线 | 板号或锁变化，单独评审 ECO，不把两版放进同一次排名 |
| 允许试验的变量 | 只允许平移 C3。比较自动布线与手工关键线，始终从同一已保存工程复制 | 要旋转、换面、换料、换层或移动另一器件，先另立试验条件 |
| 硬条件 | 逐脚对网，DRC 通过且总数为零，飞线为零，铺铜已生成，另加本例的距离、过孔、线宽和参考层要求 | 关键证据缺失或条件未满足就不选，记录第一项阻断和复验方式 |
| 合格以后如何选 | 本例先缩短 TIME，再看 DRV、总直线长、过孔。报告电源变长、孔数增加等代价 | 制造、信号或成本优先级改变，换策略重算，不改原快照 |

## 从公开工具中借鉴的具体做法

这些来源说明工具提供了哪些思路。下面的核对、比较和取舍由本 Skill 与嘉立创 EDA 完成。无需把工程发给这些服务。厂商展示的成功率、成本和交付时间不能当成本板的实测值。

| 公开资料 | 在本 Skill 中怎么用 | 留下的证据 |
| --- | --- | --- |
| [CELUS 功能块](https://www.celus.io/knowledge/what-are-functional-blocks)与[实现选择](https://www.celus.io/knowledge/explore-cubos) | 每块列电源、接口方向、范围、启动状态和相邻块。先从输入沿信号走到输出，再从负载沿回流走回电源 | 需求原句、块图、引脚表、未覆盖项。用 `coverage` 检查草案 |
| [Circuit Mind 方案权衡](https://www.circuitmind.io/platform) | 先淘汰超规格方案，分别列面积、功耗、可采购性和成本。价格写清日期、数量、币种，缺值留空 | 方案差异和淘汰理由。换料进入 [ECO](./08-eco-verification.md)，与同板走线比较分开 |
| [Flux 设计复核](https://docs.flux.ai/reference/design-verification) | 用独立于生成过程的数据手册、封装图和原理图网表，逐个核对 MPN、后缀、引脚号、焊盘号与极性。更改后复核变化和邻接网络 | 手册版本与页码、料号、引脚对照。查出错配时保留原件，在副本修正再导出 |
| [Quilter 物理约束](https://docs.quilter.ai/physics-constraints/overview)与[预布线](https://docs.quilter.ai/design-parameters/pre-routed-traces) | 把“尽量靠近”写到成对焊盘，把环路落实到供电、负载及返回路径。标记模型识别不出的敏感网，先放、先布、锁住再交给自动工具。核对内层铜是否明确保留，完成后逐层查差异 | 关键网表、焊盘对、层号、预布线与回流截图。距离只是筛查指标 |
| [Flux 限定布线范围](https://docs.flux.ai/reference/route-with-flux)与[嘉立创自动布线](https://prodocs.lceda.cn/cn/pcb/route-auto-routing/index.html) | 每轮只放开选定范围，显式指定层、线宽、优先级及旧走线保留方式。备份和记录参数后再运行 | 前后快照、变更位号、被保留的铜线和孔、失败网络。逐条飞线记网络、引脚对、阻挡和下轮变量，用飞线数复核布通情况 |
| [Quilter 方案排序](https://docs.quilter.ai/candidate-review/sorting)与[Cadence 约束下的多方案探索](https://www.cadence.com/en_US/home/resources/datasheets/orcad-x-pcb-design-platform-ds.html) | 用 `layout-compare` 先筛硬条件再按用户优先级逐项比较。增加一条相反偏好的复验，说明什么条件会改选 | 策略文件、每版指标、淘汰原因、首次拉开差距的指标、原始文件摘要 |
| [Zuken AI-PR](https://www.zuken.com/en/blog/ai-pr-cr-8000-ai-pcb-placement-routing/) | 复用成功案例的相对位置、扇出次序和失效原因。新封装先重读焊盘和原点，再决定能否套用 | 可复跑的样例与反例。沿用前检查封装版本、走线层、参考面及外壳条件 |
| [昭新 EDA](https://www.aipcbpro.com/)与 [PCB-Bench 论文](https://proceedings.iclr.cc/paper_files/paper/2026/hash/051f3997af1dd65da8e14397b6a72f8e-Abstract-Conference.html) | 同时看图、看原生数据、看工程检查。把观察转成可验证的问题，例如“J1 的 1 脚朝向是否与丝印和接线表一致” | 2D/3D 检视、原生 DRC、独立网表和制造层复核。缺少某种证据就写清未做 |

### 分开验证信号意图、铜线和制造输出

[SeriesLab 实画与复验](./28-series-trials.md)把下列做法落实为几个可复跑的对照。研究在各自平台上进行。下表右列来自本地嘉立创工程，没有向第三方上传板文件。

| 方法与出处 | 在嘉立创副本中的操作与证据 |
| --- | --- |
| [PCBRouteAgent 预印本 第 3.3.2 节](https://arxiv.org/html/2611.08175v2) 在 KiCad 中分开规划和局部执行，执行失败时返回结构化原因 | 先写清两对焊盘、允许的偏移和不可变部分。`plan` 只比较有限候选，`run` 分别试画前两项。记录是间距、参考地、原生检查、出图还是保存重开不符。新一轮从未动过的基线开始 |
| [OmniRouting 预印本](https://arxiv.org/html/2608.04434v1) 将连通、设计规则、电气意图、几何质量分别评价 | 逐脚核对原理图后再沿线量长度。`far`、`near`、`middle` 总长相等，但驱动脚到串阻的长度不同。若目标改为均衡两段，重新声明限值和排序依据 |
| [Quilter 的线宽越界检查](https://docs.quilter.ai/physics-rule-checks-prcs/invalid-width-span)看不合格部分的比例。[Altium 的 Routing Neck-Down](https://www.altium.com/documentation/altium-designer/pcb/design-rule-types/routing)限制收窄连续长度 | `path --window` 同时报最窄、最宽、最长连续越界、累计、占比和坐标。本地窗口的上下越界都计入，不照搬厂商默认阈值。两份 8 mil 样板只有长窄段需要改宽 |
| [Quilter 的候选排序](https://docs.quilter.ai/candidate-review/sorting)按工艺和物理约束筛选。[嘉立创约束区域](https://prodocs.lceda.cn/cn/pcb/place-constraint-region/)可能覆盖一般网络规则 | 先排除不符合间距、分组、地铜和丝印条件的版本，再选择改善最大的候选。区域或原生 xNet 无法完整复现时停止自动改动。移动前后的焊盘净距和实际走线都保留 |
| [Flux 的制造检查](https://docs.flux.ai/flux/reference/design-for-manufacturing)在出图后交叉核对 BOM、坐标和 Gerber | 除复查布局，还要把[贴片坐标](https://prodocs.lceda.cn/cn/pcb/export-pick-and-place-file/)和位号、网络、面别、角度对应起来。`path --ipc` 把独立导出的 [IPC-D-356A](https://prodocs.lceda.cn/cn/pcb/export-ipcd356a/) 展开到焊盘、过孔和每条显式铜线，避免只对行数 |
| [Quilter 的候选筛选](https://docs.quilter.ai/candidate-review/filtering)支持随筛选条件更新候选并重置查看全部 | 用 `screen` 检查每一版能否同时满足所有路径要求。报告可只看符合或待查的板，再切回全部。只给 `inline`、`near` 时两列各有一项通过，交集为空。加入 `combined` 后才有同时符合的工程 |

**给局部修复设计反例。** 距离指标用器件不动、铜线绕弯的版本验证。支线指标用主路等长、岔路不同的版本验证。保存用关闭重开的原生工程和重新出图验证。这次编辑器曾在内存把三段同宽铜合并，当前 DRC 和飞线均为零，重开却恢复旧窄段。保留失败记录，在新副本按核准端点重建直线，再经文件和出图复查，才保留后者。

### 给去耦电容指定一对芯片引脚

**把完成度和工程目标分开验收。** [Ashfield 与 Rupawalla 的 DeepPCB 评测预印本](https://arxiv.org/abs/2612.22897)报告，在其 14 个 KiCad 任务的 672 次布局中，652 次连通且通过 DRC，206 次满足全部适用的工程要求。文中记录了去耦电容远离目标引脚的失败样本。这组统计局限于该评测，与同名商业产品及嘉立创 EDA 的表现无关。参照 [Quilter 的候选审阅](https://docs.quilter.ai/using-quilter/review-layout-candidates)和[排序说明](https://docs.quilter.ai/candidate-review/sorting)，为每个候选分别保留连通与 DRC、工程约束、制造层证据、失败原因。先剔除不合格者，再按项目目标选优。


1. [Quilter 的旁路电容约束](https://docs.quilter.ai/physics-constraints/bypass-capacitors)把电容关联到具体器件和电源脚，用焊盘最近边缘量距离，也允许人工修正归属。先用 `bypass-trial list` 对原理图网表，列出同电源域的器件与电容。多颗芯片共网时，离得近不能证明归属。按原理图、数据手册和设计意图写清供电脚、地脚与电容两脚。
2. [DeepPCB 的布线前检查](https://docs.deeppcb.com/concepts/cooper)关注网络、已有规则问题和器件周围空间。先让真实工程通过 DRC 和连通性检查，锁定固定件。候选平移量由工程约束给出。用焊盘包围框、走线和板边间距剔除明显不可用的位置，实际器件高度和装配庭院仍要单查。
3. [Flux 的 EMC 复查](https://docs.flux.ai/flux/reference/emc-design-review)提示把信号参考路径和开关电流回路单独检查。对[本例逻辑缓冲器](./27-bypass-trials.md)，分别量供电与回流铜线，核对两条线下方的地铜连续性。用两个上限和一个总长上限限制绕行。没有可追踪的回流线时，不能把铺铜内未知路径计为零。
4. [Quilter 的适用边界](https://docs.quilter.ai/about-quilter/what-quilter-isnt)也要求保留工程判断。电容靠近、走线缩短、丝印能读和电源噪声达标分别取证。LoopLab 的五份对照中，供电最短和两线总长最短是不同位置。只改优先级就能换选，收紧回流上限又会淘汰其中一块。

以上是对公开方法的本地实现。记录中的建图、改线和导出均在嘉立创 EDA 专业版完成，未把工程交给第三方 AI 布线服务。

### 从选布局到改一段走线

- 参考 [Quilter 的旁路引脚分配](https://docs.quilter.ai/physics-constraints/bypass-capacitors)，先指定电容要服务的管脚。把中心距、显式路径长度和换层分开检查。移动器件前先判断是否只需消除一处绕线。
- 参考 [Altium 已选走线优化](https://www.altium.com/documentation/altium-designer/pcb/routing/interactive)，把可变范围收窄到指定支路。保留线宽、锁、层、过孔、焊盘和已接分支。用 [嘉立创实试记录](./24-trace-trials.md)核对重开后的原生线段和独立网表。
- 按 [Flux 的 EMC 检查思路](https://docs.flux.ai/flux/reference/emc-design-review)回看跨缝、回流过孔和高频电流环路。几何短、DRC 干净仍不能排除这些风险。

### 把回流问题落实到可复查的坐标

1. [Quilter 的回流中断检查](https://docs.quilter.ai/physics-rule-checks-prcs/interrupted-return-path)会区分走线投影与焊盘、过孔附近的避空。[Flux 的 EMC 复核](https://docs.flux.ai/flux/reference/emc-design-review)把跨越分割与缺少换层回流通道分别检查。先认清实际层叠和参考网络。走线换层时逐段查相邻的参考面和回流通道，不能把同一张地铜投影用到底。
2. 在受支持的双层板上按[嘉立创参考面试验](./25-reference-planes.md)采集铜区和制造层。把“中心有没有铜”和“全线宽还有多少边缘余量”分开，保留每个避空区间的坐标与长度。端点规则须按本板确认。不能把缺口宽度直接当作 `ret-path` 所需的回流绕行长度。
3. 参考 [Quilter 候选过滤](https://docs.quilter.ai/candidate-review/filtering)和[逐版核对](https://docs.quilter.ai/candidate-review/candidate-details)，先排除触碰硬条件的位置，再对同长度方案检查邻线间距、拐点数和重开证据。记录没选的方案。若只是消掉同一端点的多条提示，先比较所有受影响支路的线长，再决定是否接纳。

### 四层板怎样证明一次换层有就近回流

[ViaLab](./30-return-vias.md)把 2026-12-29 复查的中英文资料转成两组本地对照。以下产品文档说明设计思路，论文是预印本。实画、保存、重开和制造文件均来自嘉立创 EDA 专业版 4.1.126。没有把工程发给第三方 AI 服务。

| 公开方法 | 在本 Skill 中执行的动作 | 可复验的失败条件 |
| --- | --- | --- |
| [华秋的需求与模块设计](https://doc.eda.cn/agents/designGeneration)和[嘉立创原生工程工作流](https://github.com/easyeda/easyeda-eprj3-skill/blob/main/SKILL.md) | 把「做一块回流示范板」拆成两条共用输入、分别缓冲的路径，先写[端点表](../examples/vialab/ViaLab.net)，再由原理图独立导出网表，逐脚核对板上连接 | 两个 NC 脚、接口方向或料号不符就停止。固定的输入表不替代原理图导出 |
| [Flux 的 EMC 检查](https://docs.flux.ai/flux/reference/emc-design-review)和 [Altium 的回流孔距离约束](https://www.altium.com/documentation/altium-designer/pcb/high-speed-design) | 逐个找出物理换层点。按走线层切换相邻参考层，分别记录最近距离、完整孔环接触、径向地铜和沿线避空。距离上限写入本项目的策略 | `single` 仅满足第一处。`notch` 两处都很近，第一处仍缺 L3 接触 |
| [Quilter 内层铜保留选项](https://docs.quilter.ai/design-parameters/pre-routed-traces)与 [DeepPCB 线路保护](https://docs.deeppcb.com/guides/routing) | 在副本保护器件、走线、层叠、规则和铺铜边界。只允许移动白名单中的空闲地孔。移动后重新铺铜并回读 | 跨组比较会因 L3 边界不同而停止。试移波及第二个图元时不交付 |
| [PCBWorld](https://arxiv.org/abs/2607.05915) 的编辑器反馈和 [PCBRouteAgent](https://arxiv.org/abs/2611.08175) 的分步执行 | 把选点和画板分开。`plan` 用制造层排除不合适位置，`trial` 调用编辑器试移。重开后再运行 DRC、飞线检查、网表与制造层核对 | 回读中断、会话错板、孔径变化、结果缺组都不能计为成功 |
| [OmniRouting](https://arxiv.org/abs/2608.04434) 和 [DeepPCB 评测预印本](https://arxiv.org/abs/2612.22897) 的多项评估 | 把能否布通、局部参考铜、几何裕量、装配资料与实物验证分开汇报。保留可重复的反例 | 五版 DRC 和飞线全为零，只有两版满足各自实验组的逐孔条件。换层延迟、串扰及实物信号质量仍未知 |

在嘉立创使用[草图自动布线](https://prodocs.lceda.cn/cn/pcb/route-sketch-auto-routing/)或[缝合孔](https://prodocs.lceda.cn/cn/pcb/place-suture-vias/)时也可以沿用这些验收步骤。区域缝合能自动避让部分 DRC 冲突，仍需按信号逐孔复核。ViaLab 用脚本指定走线和过孔，未把这一结果归给自动布线器。

### 差分对先配对，再查局部，再查邻网

一个可执行的任务可以写成“只在副本改 PAIR_A。正端从 J1.2 到 J2.2，负端从 J1.3 到 J2.3。保留 B 通道、排针、板框和地铜。按已确认的间距和线长条件比较，交付重开前后的差异”。按[PairLab 的实画样例](./26-pair-trials.md)把数值写进策略，保留失败的原始输入。

| 从公开资料学到的检查 | 在嘉立创里的落点 |
| --- | --- |
| [DeepPCB Cooper](https://docs.deeppcb.com/concepts/cooper) 把配对与约束问题提前暴露。[Quilter](https://docs.quilter.ai/physics-constraints/differential-pairs) 要求核对识别出的正负网络 | `list` 将原生配对和独立网表逐脚核对，`run` 另核原生 NET 记录。两线只有相似后缀时先回查原理图 |
| [Flux 局部改线](https://docs.flux.ai/reference/route-with-flux)和[长度与偏斜调节](https://docs.flux.ai/reference/length-and-skew-tuning)区分可改范围、长度、时间 | 固定非目标走线，只联动改一对。把 mm 和 ps 分开。没有传播模型时只报几何差，不把铜长换算为时延 |
| [Quilter 的间距检查](https://docs.quilter.ai/physics-rule-checks-prcs/uncoupled-spacing)以投影距离筛查失配区间 | 本工具自行定义同向平行直线的有限覆盖，逐根列最长、累计和中间分离段，阈值由板级策略给出。投影仅为筛查近似 |
| [TI 高速布局指南第 2.3、2.4 节](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf#page=6)讨论失配端附近的补偿和连续参考平面 | 同时报告终点和沿途最大差，回到最大差附近核对走线与地铜。中段错开时在末端补蛇形可能仍留下局部不对称 |
| [Altium Parallel Segment](https://www.altium.com/documentation/altium-designer/pcb/design-rule-types/high-speed)同时考虑相邻走线的距离和并行长度 | `parallelWatch` 对同层、同一邻网的重叠区间去重，查最长连续、累计及坐标。位置告警只说明需要进一步检查 |

[DeepPCB 评测预印本](https://arxiv.org/abs/2612.22897)把自动设计规则检查和具体工程目标分别评估。这里引用的是研究基准，和上表的商业产品分开看。PairLab 也保留了 DRC 与飞线均为零，仍因局部线长差、间距或邻线并行长度而淘汰的案例。

## 选对指标

| 现象或目标 | 先看哪里 | 复验和限制 |
| --- | --- | --- |
| 旁路电容看起来很近 | 从芯片电源焊盘到电容供电脚，再从电容地脚沿过孔、参考面和地脚闭合 | `span:U1.8/C3.1` 量中心距，`path:U1.8/C3.1` 和 `hops:U1.8/C3.1` 查绕行和换层。另看颈缩、地铜割裂和返回路径。必要时测电源纹波 |
| 采样、定时节点受干扰 | 分出高阻敏感节点和开关沿快的输出，检查穿越、平行段、测试点与回流 | `length:TIME` 累加整网直线段，分支多时另量关键两脚的实际路径。无波形就不声称噪声或抖动已改善 |
| 大电流供电 | 查最坏电流、铜厚、温升、压降、连接器额定值、最窄处及换层孔 | `minWidthMm` 只检查直线段。对焊盘颈缩、热焊盘和过孔另算，不用全网平均宽度代替 |
| 高速总线或差分对 | 查实际层叠、参考面、阻抗目标、回流切换、对内偏斜和接口极性 | 支持的双层几何先用 [pair-trial](./26-pair-trials.md)。保留原约束，用原生等长组、阻抗计算、仿真或实测复验。整网线长排名不能证明时序和阻抗 |
| 丝印、装配或结构 | 标出 1 脚、正负、接口方向、外壳和装配工具空间。检查板边和底面镜像 | 导出原生视图，按实物方向比对。用 [fit](./17-board-fit.md) 核对机械尺寸，另查高度与插拔 |

混合信号板先按电流路径理解分区，复核跨缝、参考面和回流。参阅 [ADI 混合信号布局指南](https://www.analog.com/en/resources/analog-dialogue/articles/what-are-the-basic-guidelines-for-layout-design-of-mixed-signal-pcbs.html)。不要直接沿用样板的两层、地层、2 mm 或 5 孔设定。

## 交代取舍

先给“按哪份约束，保留哪份副本，是否已回写”。紧跟一个改善量、一个代价和一个能改选的条件。再给工程及报告路径、仍要人工核对的项和最小实测方法。未通过时给出失败位号或网络、需补的证据和下一次只改变的变量。只读比较不会改写用户工程。
