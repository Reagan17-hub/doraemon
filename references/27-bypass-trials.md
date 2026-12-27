# 去耦电容试位、两段铜线与重开复验

**先把四个焊盘点名。** 本例指定 `U1.5 → C1.1` 供电、`C1.2 → U1.3` 回流。分别量焊盘边缘净距和走线中心线长度，再检查局部避让、地铜与丝印。先筛硬条件，后按目标排序。需要实际改板时，仅在临时副本试修，选中后保留独立工程。

| 手里的材料 | 从这里开始 |
| --- | --- |
| 想先看效果 | [五份对照](#五份对照)可离线运行，使用 Python 3.10+ 标准库 |
| 已关闭的本地文件工程及独立原理图网表 | [在自己的板上试修](#在自己的板上试修) |
| 嘉立创 EDA 专业版和空白教学工程 | [重画教学板](#重画教学板) |
| 保存前正常，重开后有飞线 | [定位保存后少掉的铜线](#定位保存后少掉的铜线) |

## 五份对照

从 Skill 根目录运行。下面的命令不改工程。打开 `loop-compare.html`，点表格行切换，分别看局部、整板、原板叠加、底层地铜和离文字最近的图形。

```sh
python scripts/eda_skill.py bypass-trial compare --snapshot examples/looplab/far.json --gerber examples/looplab/far.layers.zip --candidate examples/looplab/near.json examples/looplab/near.layers.zip --candidate examples/looplab/hook.json examples/looplab/hook.layers.zip --candidate examples/looplab/right.json examples/looplab/right.layers.zip --candidate examples/looplab/left.json examples/looplab/left.layers.zip --net examples/looplab/LoopLab.net --policy examples/looplab/policy.json --out-html loop-compare.html --out-json loop-compare.json
```

本表来自嘉立创 EDA 专业版 4.1.126 的文件工程，均保存、关闭并重开后重新采集。五份均为 0 条飞线、DRC 0 项。下面的长度和距离单位均为 mm，显示到小数点后三位。

| 快照 | C1 中心相对原板平移，mil | 供电焊盘净距 | 供电线 | 回流线 | 两线合计 | 按示例条件判断 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [far](../examples/looplab/far.json) | 0, 0 | 3.888 | 4.638 | 7.558 | 12.196 | 两段均偏长 |
| [near](../examples/looplab/near.json) | 0, −100 | 1.348 | 2.098 | 5.018 | 7.116 | 直连，局部避让余量较大 |
| [hook](../examples/looplab/hook.json) | 0, −100 | 1.348 | 8.334 | 5.018 | 13.352 | 电容位置与 near 相同，供电绕行 |
| [right](../examples/looplab/right.json) | +18, −110 | 1.094 | 2.033 | 5.221 | 7.255 | 供电最短 |
| [left](../examples/looplab/left.json) | −10, −105 | 1.221 | 2.076 | 4.637 | 6.714 | 合计最短 |

**怎么取舍**　使用[总长优先](../examples/looplab/policy.json)时，left 比 far 缩短 5.483 mm，约 45%。将 `--policy` 换成[供电优先](../examples/looplab/power-first.json)，改选 right。若再将回流上限收紧至 5.1 mm，right 会先被淘汰。near 的局部最小避让约 0.496 mm，大于 left 的 0.242 mm，重视间距时可提高最低要求。所有阈值均为这组教学实验的选择，移植到其他器件和工艺时重新确认。

**为什么同时看两段**　[TI 数据手册第 8.3 节](https://www.ti.com/lit/ds/symlink/sn74lvc1g17.pdf#page=12)建议单电源引脚使用靠近该脚的 0.1 µF 旁路电容。[ADI MT-101 第 7 页](https://www.analog.com/media/en/training-seminars/tutorials/mt-101.pdf#page=7)说明供电和接地路径都应尽量短。这里测的是两段显式铜线。没有把芯片内部路径、平面中电流分布或器件封装寄生参数折算进线长，不据此推断电感、噪声或 EMC 达标。公开 AI 工具提供的思路见[方法来源](./22-ai-pcb.md)。

### 当供电最短的副本在复验时落选

在原板顶层增加 `100N` 标注。仍按供电优先，分别移动 C1 并重新出图。同一组里的快照和制造层必须配套。

```sh
python scripts/eda_skill.py bypass-trial compare --snapshot examples/looplab/marked.json --gerber examples/looplab/marked.layers.zip --candidate examples/looplab/marked-right.json examples/looplab/marked-right.layers.zip --candidate examples/looplab/marked-left.json examples/looplab/marked-left.layers.zip --net examples/looplab/LoopLab.net --policy examples/looplab/power-first.json --out-html marked.html
```

两版的编辑器检查都通过。点 `marked-right`，选择“定位文字”。文字与图形间距的保守下界为 0.06802 mm，低于本例 0.20 mm。`marked-left` 为 0.51288402 mm。实跑 `run` 时，首选 `cap-02` 进入 `review`，只留快照和制造层。`cap-03` 通过复验入选。文字变动是这一组实验的控制变量，不能混入上一组的快照。

只检查出图可以单独运行下面两条命令。第一条预期退出 1，原版 OUT 文字压到 J2 外框。第二条预期退出 0。

```sh
python scripts/eda_skill.py bypass-trial legend --gerber examples/looplab/early.layers.zip --min-text-gap-mm 0.2 --out-json early.json
python scripts/eda_skill.py bypass-trial legend --gerber examples/looplab/far.layers.zip --min-text-gap-mm 0.2 --out-json revised.json
```

`textBoxMm` 和 `otherBoxMm` 给出 `[左, 下, 右, 上]`。对照同次 GTO 与 GTS，文字笔画与图形或阻焊开窗分别以外包矩形计下界。弧用整圆的外包框，过近时应放大原图复核。下界为零不必然相交。本检查不分辨字与字重叠、可读方向、底层丝印、实物庭院或工厂裁切。

### 修复已有的丝印间距问题

将 `marked-right` 作为起点。它的供电线为 2.03341844 mm，实际顶层出图未满足 `minTextGapMm`。原板有一项硬条件失败，所以即使选择 `powerMm` 优先，也要考虑稍长的供电线。试用的 [silk-repair.json](../examples/looplab/silk-repair.json) 仅批准相对当前位置平移 (−28, +5) mil，保留原地改线作为对照。

```sh
python scripts/eda_skill.py bypass-trial plan --snapshot examples/looplab/marked-right.json --gerber examples/looplab/marked-right.layers.zip --net examples/looplab/LoopLab.net --policy examples/looplab/silk-repair.json --out-html repair-plan.html
```

预筛展示 `cap-01`、`cap-00`。在嘉立创另建同样起点，执行 `run` 并重新出图。移动版供电线增加约 0.043 mm，回流线从 5.221 降到 4.637 mm，丝印间距下界升至 0.513 mm。原地改线没有改变文字与图形的间距，仍需复核。候选编号按本次策略中的偏移顺序生成，比较不同实验时核对坐标与编号。


### 丝印离得开，还要看印出来有多高

本例的普通版文字间距通过，字高却不够。[嘉立创字符设计规范](https://www.jlc.com/portal/server_guide_10417.html)列出常规字体线宽至少 0.15 mm、高度至少 1 mm。下列实验按这两个值检查。生产工艺、字体类型不同，先核对所选工艺的现行要求。此处 0.20 mm 是自定文字间距目标。

```sh
python scripts/eda_skill.py bypass-trial legend --gerber examples/looplab/far.layers.zip --min-text-gap-mm 0.2 --print-profile examples/looplab/print-small.json --out-html small.html
python scripts/eda_skill.py bypass-trial legend --gerber examples/looplab/large-left.layers.zip --min-text-gap-mm 0.2 --print-profile examples/looplab/print-large.json --out-html large.html
```

| 复验项 | 原版 | 大字版 |
| --- | ---: | ---: |
| 预期相连图形 / 实际 | 56 / 56 | 54 / 54 |
| 最细笔画 | 0.1524 mm | 0.1778 mm |
| 最小实际字高 | 0.5842 mm | 1.07696 mm |
| 尺寸不足 | 56 | 0 |
| 预期退出码 | 1 | 0 |

**复现修正**　先记录每行要表达的内容，再分配空间。大字版将供电标为 3V3，两侧接地针由 GND 简写成 0V，网络名仍为 GND。位号、接口和型号使用 62 mil 字号、7 mil 笔画，方向提示用 70 mil 字号。重新调整位号、接口与封装外框的距离，保存后重开再出图。62 mil 是该字体的编辑器设置。在这次导出中最矮的成形字只有 1.07696 mm。编辑器字号不能直接代替出图尺寸。

**如何量**　[相连笔画检查](../scripts/layout_support/bypass_print.py)读取顶层 GTO 的 Text 分组。对每段圆头直线，计算中心线距离与两个半径之和，合并相交或相接的墨迹，含圆头量垂直高度。`expectedMarks` 应事先按文字内容和符号独立清点，避免把断笔或连字看成合格。报告可以选字、放大和显示坐标。检查只适用于横排、单个字符由一块连通墨迹构成的矢量文字。断笔、标点、中文、旋转字和粘连要人工判读，计数一致也无法证明文字内容正确。

**试修时保持检查**　把相同要求写入策略的 `printProfile`，如[大字版策略](../examples/looplab/large-type.json)。试位前、每次重开及离线复算都要重新检查。字高、笔画或数量不合格时先修改排版再出图，平移电容不能放大固定文字。未提供 `printProfile` 时只执行原有文字间距检查。封装图形、板边、工厂裁字与生产可读性还需独立确认。


### 单独定位整板参考地告警

用同次出图检查顶层非地网络下方的底层地铜。下面的 `scan` 完成后退出 0，检查结果看 `flaggedPairs`、`unresolvedPairs` 和 `groups`。换成 `far` 时同时替换快照与归档，输出另取新文件名。

```sh
python scripts/eda_skill.py plane-trial scan --snapshot examples/looplab/left.json --gerber examples/looplab/left.layers.zip --net examples/looplab/LoopLab.net --reference GND --margin-mm 0.1 --terminal-mm 0 --out-html ground.html
```

打开 `ground.html` 逐项点选，先找缺口是否接触排针孔，再看它属于几条路径。此板 IN、OUT 和 V3V3 的 4 处避空都接触排针端点，不在本次移动的局部供电与回流线下方。评估实际信号回流时，还要看相邻接地针、配线和负载。不得为了清空提示任意扩大端点豁免。更多输入与失败实验见[示例索引](../examples/looplab/README.md)。


## 在自己的板上试修

**适用范围**　仅支持一个已关联原理图的本地 `.eprj3` 文件工程及其同名配套目录。关闭待试工程，保留独立、可信的原理图 Protel2 网表。工程为双层矩形板，只有一个重建完成、去孤岛的底层实心地铺铜。四个目标焊盘是顶层轴对齐矩形贴片，芯片已锁定，二端电容未锁定。仅尝试平移和同层两段走线，每段保持原有宽度。已存在分支、共线搭接、过孔换层或铺铜代替回流时，先查真实路径。不要删除约束来强行通过。

1. 从副本采集。`capture` 不编辑源文件。`list` 按 C 和 U 位号列出同电源域的可能组合。多颗器件、多个同名电源脚或多个电容都需要对照原理图确认，不能靠最近距离猜配对。
2. 复制[条件文件](../examples/looplab/policy.json)并填写项目值。`power` 从芯片电源脚到电容正电源侧，`return` 从电容地侧到同一芯片地脚。`rail`、`reference` 写实际网络名，`capacitorPart` 填已确认的立创料号。核对容值、偏压、额定值及封装。
3. `offsetsMil` 是相对这一次原板的位移白名单。向右、向上为正，1 mil 等于 0.0254 mm，步进 0.1 mil，最多 12 个位置。`[]` 只试原地改线。原位默认加入。`chamferMil` 是斜切角在两轴上的投影量。其余几何限制使用 mm。移植示例坐标前先核对禁布、连接器、散热、器件高度和工艺空间。
4. 离线 `check` 检查现状，`plan` 枚举直线、45° 斜段在首尾和斜切转角。每个位置展示一个代表方案，优先满足间距和覆盖条件。按 `priority` 首选 `totalMm`、`powerMm`、`returnMm` 或 `worstMm`。其余指标按报告所列顺序打破平局，完全相同则优先保留原板。仅在用户需要改板且已明确允许移动的范围内执行 `run`。

```sh
python scripts/eda_skill.py bypass-trial capture --project board/board.eprj3 --net approved.net --reference GND --out-dir evidence
python scripts/eda_skill.py bypass-trial list --snapshot evidence/baseline.json --net approved.net --rail V3V3 --reference GND
python scripts/eda_skill.py bypass-trial check --snapshot evidence/baseline.json --gerber evidence/baseline.zip --net approved.net --policy limits.json
python scripts/eda_skill.py bypass-trial plan --snapshot evidence/baseline.json --gerber evidence/baseline.zip --net approved.net --policy limits.json --out-html preview.html
python scripts/eda_skill.py bypass-trial run --project board/board.eprj3 --net approved.net --policy limits.json --out-dir trial
python scripts/eda_skill.py bypass-trial verify --dir trial --project board/board.eprj3 --net approved.net --policy limits.json
python scripts/eda_skill.py bypass-trial report --dir trial --out-html checked.html
```

`run` 从原工程重新采集，独立试前两名。每次先查工程、标签页、四脚、网络和锁，再改副本、重建地铜、检查 DRC 和飞线、保存关闭、重开导出。比较原生记录、原理图、引脚网表、顶层焊盘和阻焊开窗、邻线、地铜及钻孔。只准 C1 及随动属性一起平移，其他器件原样保留。数据冲突时停止，不回写原工程。

- `keep` 只采用 `selectedProject` 指向的已验证副本。先另复制整份工程目录再打开，证据目录用于只读重放。`unchanged` 保留原板，`reject` 没有可采用方案。`recommend` 只是离线对比结果。
- `plan` 和 `report` 成功表示生成预筛或复核报告，仍要读 `decision`。`check`、`legend` 遇到超限返回 1，`run` 与 `verify` 拒绝选版也返回 1。输入或证据不完整时返回 2。文件输出须选新路径。
- 以 `trial.json` 的 `coverage` 分开交代整板情况。本板 10 对可见路径都能追踪，8 对共用 4 处接插件端点避空，涉及 J1.2、J1.3、J2.2、J2.3，试修前后相同。局部两段均满足 0.1 mm 的参考地投影余量。整板检查使用零端点豁免，不能把共享告警相加或抹去。

## 重画教学板

这是一个 3.3 V 逻辑缓冲器教学板。使用嘉立创 EDA 专业版 4.1.126 本地文件工程和已能读取的器件库。先在客户端新建名为 `LoopLab` 的空白文件工程，只有一张关联的 `P1` 和一块无板框的 PCB，保存并关闭。工程索引名为 `LoopLab.eprj3`。演示命令使用独立副本，不能用已有电路替代空白模板。

建议在下方 `demo` 命令末尾加 `--large-type` 生成带字高检查的新板。省略时生成小字对照。`--value-mark` 另建 100N 间距失败组，这两个参数互斥。三组的工程、网表和策略都从各自目录获取，不交叉使用。

```sh
python scripts/eda_skill.py bypass-trial demo --project blank/LoopLab/LoopLab.eprj3 --out-dir built
python scripts/eda_skill.py bypass-trial run --project built/LoopLab/LoopLab.eprj3 --net built/LoopLab_NET.net --policy built/policy.json --out-dir moved
python scripts/eda_skill.py bypass-trial verify --dir moved --project built/LoopLab/LoopLab.eprj3 --net built/LoopLab_NET.net --policy built/policy.json
```

要重做丝印改选，用另一新目录运行 `demo` 并加 `--value-mark`。它在 (704, 500) mil 放置顶层 `100N`，使用供电优先策略。打开 `moved/review.html` 对比被排除的位置与最后选中的位置。此教学板保留一条明确的顶层回流线，以便比较路径。实际电路若直接由地平面回流，应另行分析平面路径。

### 在编辑器里核对每一步

1. 用[原理图计划](../examples/looplab/P1-plan.json)及[独立端点表](../examples/looplab/LoopLab.net)对照。U1 为 [SN74LVC1G17DBVR](https://www.ti.com/lit/ds/symlink/sn74lvc1g17.pdf#page=3)，C7836。1 脚 NC，2 脚 A，3 脚 GND，4 脚 Y，5 脚 VCC。C1 为 [C14663](https://www.lcsc.com/product-detail/C14663.html) 100 nF，R1 为 C25804 10 kΩ 输入下拉。J1、J2 采用 C49257 三针排针。两端 1 脚同地，3 脚共用一条 3.3 V 电源，2 脚分别接 IN、OUT。仅使用一处电源，输出按高阻输入负载考虑。
2. 检查原理图 5 个器件、15 脚、14 个接网端点和 1 个明确 NC。导出独立 Protel2 网表，检查引脚离格、封装、排版和原理图 DRC。任何脚号或物料变化都先回到原理图。
3. 导入同一工程的 PCB，按[板框](../examples/looplab/outline.json)设置 30.48 × 20.32 mm 双层板。按[摆位](../examples/looplab/placement.json)放置，依照[锁定说明](https://prodocs.lceda.cn/cn/pcb/edit-lock-unlock/)固定接口、U1 和 R1。先保存关闭再重开。首次导入的层叠空值和规则精度可能在初次重开时变化，本例观察到 `hole2Hole` 从 0.3 变为 0.2999994 mm。使用持久化后的规则作为走线比较起点，不能直接忽略规则差异。
4. 从实际焊盘读位置。[教学走线脚本](../examples/looplab/looplab.js)使用 mil。顶层信号线 10 mil，板边供电 14 mil，局部两段各 12 mil。U1.3 旁设一个 12/24 mil 接地过孔。底层一块 GND 实心铺铜，重建后核对 15 个焊盘、6 个排针通孔和 1 个过孔。所有宽度均为此板的实验输入。
5. 按下一节先保存主干再接分支。重建地铜，检查 DRC 和飞线，记录保存前状态。关闭重开后再次检查并导出。只有两次读数一致才开始试位。原板保留偏远电容作为对照，首轮 `demo` 生成的是基线和离线预筛报告，`run` 才试修。

## 定位保存后少掉的铜线

在 4.1.126 文件工程里实测，先创建主干、再让支线碰到中点时，一条线可能被自动拆段。同一命令组内一次完成时出现过保存前正常、重开却丢线的现象。下表是这组实测的边界，不代表其他版本一定复现。记录见[五次保存对照](../examples/looplab/junction-results.json)。

| 操作 | 关闭前 → 重开后线段数 | 重开后飞线 / DRC 项 |
| --- | ---: | ---: |
| 手动拆成两段，和支线一起保存 | 23 → 19 | 4 / 7 |
| 整根直线，由同组分支触发拆分 | 23 → 19 | 4 / 7 |
| 调整路径，让分支终止在焊盘 | 25 → 25 | 0 / 0 |
| 先保存主干，再在新命令组接支线 | 23 → 23 | 0 / 0 |
| 调整 C1 及丝印后重复分阶段保存 | 23 → 23 | 0 / 0 |

```sh
python scripts/eda_skill.py layout-compare reopen --before examples/looplab/junction-before.json --after examples/looplab/junction-after.json --net examples/looplab/LoopLab.net --out-json missing.json
python scripts/eda_skill.py layout-compare reopen --before examples/looplab/staged-before.json --after examples/looplab/far.json --net examples/looplab/LoopLab.net --out-json stable.json
```

第一条预期退出 1。4 段缺线在顶层合并为两处，IN 从 (2.54, 10.16) 到 (13.93952, 10.16)，V3V3 从 (4.445, 18.288) 到 (26.035, 18.288)，合计 32.98952 mm。第二条预期退出 0。比较器按网名、层、线宽和锁区分线段，分段变化单列 `segmentationOnly`。属性改变会同时表现为原属性区间减少和新属性区间增加。该命令比较两次读取，不验证操作者是否真的关闭过客户端。

## 同一块板重导，为什么 ZIP 不同

大字版入选副本在试修后导出一次。将工程复制到另一个空目录，在嘉立创中重开，复查 DRC 和飞线，再次导出 Gerber、BOM、坐标、PCB 网表、IPC 与预览。两次原始 ZIP 的 SHA-256 不同。实际不同项包括导出时刻、未被使用的光圈定义，以及同一直径的光圈重编号。例如顶层 0.254 mm 光圈一次是 D18，另一次是 D17。

```sh
python scripts/eda_skill.py gerber-diff --jlceda-reexport --before examples/looplab/large-left.layers.zip --after examples/looplab/large-reexport.layers.zip --out-html repeat.html
python scripts/eda_skill.py gerber-diff --jlceda-reexport --before examples/looplab/large.layers.zip --after examples/looplab/large-reexport.layers.zip --out-html moved.html
```

- 第一条复算同一版，7 个精简成员的有效指令一致，退出 0。实画时另用完整归档核对全部 14 个成员。第二条的原板尚未移动 C1，GTL、GTO、GTS 改变，退出 1。换用 `left.layers.zip` 作为第一份时，电容和走线相同，仅 GTO 变化。
- [重导核对](../scripts/layout_support/reexport.py)逐次展开 G54D 选用的光圈。保留绘图顺序、宏、重复绘制、有效尺寸、单位和钻孔，略去导出时刻、换行格式和未调用的定义。附件按原字节比较。只用于此导出子集，要求双层、顶层丝印及阻焊、通孔和过孔两份钻孔文件。未知输入或缺少必需层退出 2。该模式单独使用，不设置外形公差。
- **不要拿重导结果代替原始证据。** 快照仍须绑定同次归档的精确摘要，不能把第二次出图塞回原来的 `verify` 文件夹。指令不一致时先看具体层名，再用普通 `gerber-diff` 看变化区域。普通模式的外形公差通过不能证明所有层相同。

### 坐标与网表也要复核

本例按位号、物料号和封装名对照原理图、内嵌封装、BOM 与贴片坐标。5 个器件、4 种物料，CSV 与 XLSX 内容一致。R1 在编辑器记录为约 −90°，贴片表写 270°，按同一面、同一原点和 360° 周期核对。接插件为通孔，不能把坐标表中的 5 项全部当成表贴件。

C1 中心在 (15.585, 13.081) mm。1 脚的 X 坐标在 GTL 为 16.28546 mm，贴片文件保留三位小数为 16.285 mm。编辑器按 0.1 mil 读取再取三位为 16.286 mm。先回算各自的量化方式，再核对 1 脚方向与真实焊盘，不能对所有对象统一放宽。此版另核对 14 个接网端点、U1.1 未接、1 个接地过孔和 24 段顶层走线。原板 23 段，移动后供电线由一段改成两段，数量变化符合本次编辑计划。此类有意改动应使用 `bypass-trial verify`，不能把原板与改板当成一次无修改重开。


## 证据和限制

- [入口](../scripts/bypass_trial.py)与[求解器](../scripts/layout_support/bypass_plan.py)使用 Python 标准库。[教学重建](../scripts/layout_support/looplab.py)调用[页面检查](../examples/looplab/activate.js)、[导入](../examples/looplab/import.js)和既有原理图、PCB 脚本。[移动桥接脚本](../scripts/eda/route_bypass_trial.js)仅在 `run` 所有的临时副本里调用。
- 焊盘坐标在本版 API 中按 0.1 mil 读取，快照再取到 0.001 mm。C1 的顶层矩形焊盘出现过 1.42 µm 差异。以配套 GTL 的真实矩形闪光计算边缘距离，按两级取整回算中心和尺寸，要求一一对应。孔、过孔、线与线之间不放宽。不同导出、同名不同板、不可识别的图形、端点共用、移动其他器件或改变受保护记录均停止。
- 仅支持脚本识别的正片、未镜像、4.5 公制 Gerber 子集。文字检查要求顶层焊盘与开窗一一对应及盖油过孔。示例 `.layers.zip` 仅含核对所需 GTL、GBL、GKO、GTO、GTS 和两份钻孔文件，不能用于下单。快照中的 `sourceArchiveSha256` 标识完整导出，`gerberSha256` 绑定精简层。验证摘要依赖可信的基线与独立网表。
- 升级客户端或库后，先在独立测试工程重做实验。对不支持的工程可改用[常规多版比较](./23-jlceda-layout.md)、[显式焊盘路径](./24-trace-trials.md)或[参考地检查](./25-reference-planes.md)，并明确列出无法确定的结论。
