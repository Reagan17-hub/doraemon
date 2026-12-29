# `eda-concept-to-fab` — End-to-End Hardware Engineering & Incremental ECO Agent Skill

[![Skill Self-Test CI](https://github.com/Reagan17-hub/doraemon/actions/workflows/ci.yml/badge.svg)](https://github.com/Reagan17-hub/doraemon/actions/workflows/ci.yml)
[![Dependencies](https://img.shields.io/badge/python-stdlib%20only%20(3.10%2B)-blue)](#requirements)
[![EDA](https://img.shields.io/badge/EDA-JLCEDA%20Pro%20%2F%20EasyEDA%20Pro%20CLI-orange)](#requirements)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)

这个 Skill 可以从中文或英文需求生成硬件设计草案，审查已有的网表、布局和制造文件，也能在副本里试修并复验。连接嘉立创 EDA 专业版或 EasyEDA Pro 后，可在可编辑工程副本上继续绘制、改版、检查和导出。使用说明见 [SKILL.md](./SKILL.md)。

## ViaLab Rev A · 四层板换层回流实验

[下载可编辑工程与离线报告](https://raw.githubusercontent.com/Reagan17-hub/doraemon/main/examples/vialab/ViaLab.zip) · [五版工程及接线表](./examples/vialab/README.md) · [嘉立创复画、移孔与验证方法](./references/30-return-vias.md)

在嘉立创 EDA 专业版 4.1.126 里画了一块 50.80 × 33.02 mm 双路缓冲板。A 路走顶层，B 路换层两次。最终版 `paired` 保存重开后，原理图和 PCB 的 DRC 都是 0，飞线 0。两处换层旁各有一颗地孔，中心距均为 1.016 mm，孔环同时接入 L2、L3 地铜。

![嘉立创 EDA 导出的 ViaLab 三维预览](./examples/vialab/ViaLab-3D.png)

**为什么保留五版？** 五版的 DRC 和飞线都为零，逐孔覆盖却有 0/2、1/2、2/2 三种结果。用下面的命令生成离线报告，选中「缺口下方」并放大 V1。切换 L2 和 L3，看看同样近的地孔为何没接上第二层地铜。

```sh
python scripts/eda_skill.py return-via lab --html vias.html
python scripts/eda_skill.py return-via audit examples/vialab/paired --json
```

下载后完整解压，打开 `ViaLab/index.html` 或复制整个 `ViaLab/project/` 再打开其中的 `ViaLab.eprj3`。已核对数字工程和制造输出，尚未打样、上电或验证信号完整性。1.2 mm 是本次实验选定的筛查上限。

## ORBIT / 60 LAB · 六层板实例

[嘉立创原生工程与复验命令](./examples/orbit60-lab/README.md) · [完整工程 ZIP](https://github.com/Reagan17-hub/doraemon/archive/refs/heads/orbit60-lab-revc.zip) · [配套 Skill ZIP](https://raw.githubusercontent.com/Reagan17-hub/doraemon/orbit60-lab-revc/Doraemon-RevC-Local.zip) · [浏览全部工程文件](https://github.com/Reagan17-hub/doraemon/tree/orbit60-lab-revc)

Rev.C 包含 10 页原理图、255 个器件、49 个立创编号和 805 枚物理焊盘。用 [多层板复核方法](./references/29-multilayer-delivery.md)检查独立网表、实际内层铜和两次 SDA2 转角试修。解压完整包后打开 `Orbit60-Lab/index.html`，可以离线查看六层铜形、试运行固件、查器件或复算波形。已完成数字复验，待实物打样。

## 离线快速体验

在仓库根目录用 Python 3.10 或更高版本运行。每次生成草案、试修时都使用新的输出目录。

```sh
python scripts/eda_skill.py find "布局重叠"
python scripts/eda_skill.py pipeline --concept "做5块双层板，USB-C 仅供电的 STM32F103 温湿度计，带 OLED 显示屏" --rev "Rev B" --out-dir draft --require-coverage --json
python scripts/eda_skill.py draft-check --draft draft --require-manifest
python scripts/eda_skill.py coverage --draft draft
python scripts/eda_skill.py trial-placement --plan draft/pcb_placement_plan.json --net draft/pre_eda.net --out-dir trial-pcb
```

1. 打开 `draft/hardware_portal.html`。先看需求核对表中的假设、实际位号、接线，再看连通性结果。`--require-coverage` 同时检查这两项。有功能缺失、接线待确认或文件不一致时，命令返回非零退出码，仍保留草案和报告。上例用 SHT40 和外接 OLED 的四针接口。需要 USB 通信时，请提供经核实的符号引脚资料。详见[需求核对与修复](./references/11-requirements.md)。
2. 查看 `trial-pcb/trial.json`。若结果为 `keep`，可用 `changes.html` 核对位移，再检查 `candidate.json`。若为 `unchanged`，无需移动。若为 `discard`，报告会说明阻断原因。原计划保持不变。
3. 在工程首页展开“查看原理图接口脚序与 I²C 地址”。上例未指定 OLED 控制器和地址，`reviewItems` 会列出待确认项。检查 `handoffPassed` 判断离线交接是否通过。实际工程仍需复核网络、DRC、飞线和生产文件。

工程首页支持从需求表点击位号定位物料。BOM 默认搜索全部行，输入 `=R1` 可精确定位位号，包括 `R1,R2` 这样的合并行。每页显示 100 行，打印涵盖全部筛选结果。切换到“报告”可按位号、网络或文件名查找最终交接说明和复验结果。

## AI 画板与嘉立创实画

从[设计方法](./references/22-ai-pcb.md)把功能、关键引脚、可动范围和回流写成可检查的约束。用[嘉立创实作指南](./references/23-jlceda-layout.md)走完副本试画、重开采集、三版比较、丝印和制造层复核。离线体验直接使用 3 份实画快照。

```sh
python scripts/eda_skill.py layout-compare compare --baseline examples/pulselab/A-auto-far.json --candidate examples/pulselab/B-auto-near.json examples/pulselab/C-critical.json --policy examples/pulselab/policy.json --net examples/pulselab/PulseLab.net --out-html compare.html --out-json compare.json
```

打开 `compare.html` 切换网络和铜层。示例板用 TLC555 产生标称 988 Hz 的脉冲。三版 DRC 和飞线均为零，按样板约束选 C。把[策略副本](./examples/pulselab/policy.json)中过孔上限从 5 改为 1，改选 B。工具比较的是已采集的几何和检查结果，仍需复核回流、结构和实测电气性能。

### 总长相同，串联电阻放哪一端？

[SeriesLab 实画教程](./references/28-series-trials.md)从 8 个器件的原理图开始，在嘉立创 EDA 专业版画出 50.8 × 20.32 mm 双层板。将 R2 移近已确认的驱动端，源侧走线从 **16.48714 mm** 缩至 **1.88214 mm**。负载侧相应增加，两段合计仍为 **18.75028 mm**。`series-trial screen` 还能同时检查输入支线和输出路径。12 份实画对照中，只有 `combined` 同时满足[本例的限制](./examples/serieslab/requirements.json)。

```sh
python scripts/eda_skill.py series-trial compare --snapshot examples/serieslab/far.json --gerber examples/serieslab/far.layers.zip --candidate examples/serieslab/middle.json examples/serieslab/middle.layers.zip --candidate examples/serieslab/near.json examples/serieslab/near.layers.zip --net examples/serieslab/SeriesLab.net --policy examples/serieslab/policy.json --out-html sites.html
```

打开 `sites.html` 点选不同位置，叠加原板或查看参考地。按源端策略选 `near`，改用放宽分段上限的 `balanced.json` 会选 `middle`。`compare` 只读已有结果。对真实工程可先 `plan` 再 `run`，按 `verify` 复验通过的副本交付。

[更多实画对照](./examples/serieslab/README.md)还覆盖在线焊盘与 T 形支线、同一最小线宽的长短窄段、单段改宽和 IPC-D-356A 逐段核对。一次 8 → 10 mil 修改在编辑器内显示成功，重开后仍是 8 mil。试修流程拦截了这份副本，重新按原端点画线并复验后，连续越界长度从 3.048 mm 降为 0。限值属于示例，信号完整性需另验。

### 电容离芯片很近，走线也短吗？

[LoopLab 实画教程](./references/27-bypass-trials.md)用嘉立创 EDA 专业版绘制一块 30.48 × 20.32 mm 的双层缓冲板。两份板的电容位置完全相同，供电线却分别长 **2.098 mm** 和 **8.334 mm**，两份都通过编辑器 DRC。打开离线报告，选择 `near` 和 `hook` 看两条实际路径。

```sh
p=examples/looplab
python scripts/eda_skill.py bypass-trial compare --snapshot "$p/far.json" --gerber "$p/far.layers.zip" --candidate "$p/hook.json" "$p/hook.layers.zip" --candidate "$p/near.json" "$p/near.layers.zip" --candidate "$p/right.json" "$p/right.layers.zip" --candidate "$p/left.json" "$p/left.layers.zip" --net "$p/LoopLab.net" --policy "$p/policy.json" --out-html looplab.html
```

试修时先指定供电和回流引脚、允许的电容平移量与间距。`bypass-trial run` 只在独立副本上移动一个电容并重连两段线，保存重开后复查网表、地铜、邻线和丝印。本例按两段总长选到 **6.714 mm**，原板为 **12.196 mm**。这项几何改善需要另做电气验证。教程还提供从空白工程重建、定位保存后缺线、因丝印不足改选和拒绝全部候选的步骤。

重画时可选 `bypass-trial demo --large-type`。按[嘉立创字符设计规范](https://www.jlc.com/portal/server_guide_10417.html)检查横排矢量字，普通版的最小出图高度为 0.584 mm，大字版为 1.077 mm。`legend --print-profile` 的[逐字复验](./references/27-bypass-trials.md)从顶层丝印层量取高度、笔画与数量，可以在离线报告里点选放大。

### 在副本里试修一条线

只想知道哪里绕远了，先离线扫描。指定两个焊盘后查看走法、保留分支和潜在的异网交叉点。

```sh
python scripts/eda_skill.py trace-trial scan --snapshot examples/pulselab/B-auto-near.json --net examples/pulselab/PulseLab.net
python scripts/eda_skill.py trace-trial plan --snapshot examples/pulselab/B-auto-near.json --pair U1.8/C3.1 --net examples/pulselab/PulseLab.net
```

[走线试修指南](./references/24-trace-trials.md)含可重放的 B、D、E 三份快照、交互报告和本地工程命令。在嘉立创实画时，U1.8 到 C3.1 的中心距一直是 1.652 mm，走线却能从 3.373 mm 缩到 1.677 mm。另两条看似更短的 DRV 走法都与 TIME 交叉，飞线为零仍被 DRC 淘汰。用 `trace-trial run` 分开试、保存重开复查，再用 `verify` 核对原生铜线与最终推荐。失败工程不会作为交付候选。用 `trace-trial report --dir trial --out-html review.html` 查看各走法及 DRC 交点。

### DRC 通过后，信号下方还有地铜吗？

[跟着嘉立创样板做一次复验](./references/25-reference-planes.md)。从 Skill 根目录运行下面两条命令，打开 `coverage.html` 看整板位置，打开 `bends.html` 比较 17 种走法。无需安装 EDA 或上传工程，输出请用新文件名。

```powershell
python scripts/eda_skill.py plane-trial scan --snapshot examples/pulselab/plane/notch.json --gerber examples/pulselab/plane/notch.layers.zip --net examples/pulselab/PulseLab.net --reference GND --margin-mm 0.10 --terminal-mm 1.50 --out-html coverage.html
python scripts/eda_skill.py plane-trial plan --snapshot examples/pulselab/plane/notch.json --gerber examples/pulselab/plane/notch.layers.zip --net examples/pulselab/PulseLab.net --policy examples/pulselab/plane/policy.json --out-html bends.html
```

在教学副本的底层地铜刻意留出一处缺口，顶层 FOUT 仍能通过 DRC。移动折点后，板上走线长度保持 12.5741 mm，中段缺铜从 1.9812 mm 降到 0。位置 06 虽然中心线已避开缺口，仍有 0.4497 mm 的路径不满足边缘要求。另一次改电源出线消除了 5 条提示，却让每条相关路径多走 1.3323 mm，没有选它。实际回流和 EMI 仍需独立验证。

### 差分对等长了，为什么还要复查

[PairLab 差分对实画教程](./references/26-pair-trials.md)从同一份嘉立创工程做两组对照。第一组在终点完全等长，沿途最大累计线长差仍有 **0.73647 mm**。第二组连总长和最近邻线间距都相同，但与邻线并行了 **6.858 mm** 和 **2.032 mm**。打开下列离线报告，切换定位最大差、看终点和放大最长并行段。

```powershell
$p = "examples/pairlab"
python scripts/eda_skill.py pair-trial compare --snapshot "$p/stagger.json" --gerber "$p/stagger.layers.zip" --candidate "$p/auto1.json" "$p/auto1.layers.zip" --candidate "$p/joined.json" "$p/joined.layers.zip" --net "$p/PairLab.net" --policy "$p/policy.json" --out-html pairs.html
python scripts/eda_skill.py pair-trial compare --snapshot "$p/nearLong.json" --gerber "$p/nearLong.layers.zip" --candidate "$p/nearShort.json" "$p/nearShort.layers.zip" --candidate "$p/nearSplit.json" "$p/nearSplit.layers.zip" --net "$p/PairLab.net" --policy "$p/watch.json" --out-html neighbours.html
```

要尝试改线，先按自己的层叠和设计要求填写条件。`pair-trial run` 仅在符合条件的本地双层板副本联动改线，重建地铜、检查飞线与 DRC、保存重开，再复算原生文件和制造层。达标就保留原版，无合格候选就拒绝替换。示例数值仅供复现实验。阻抗、串扰和实际时延还需另验。

## 蓝桥杯嵌入式研习

用 `lanqiao` 按届次、赛别、组别或主题查题。第 6～17 届资料中有 27 个实作版本和 22 份客观卷，共 49 份试卷。技能收录自编摘要、原文件名、PDF 页码和 81 道自测。原卷、工具链及厂商代码均未打包。

从[32 条关键技巧](./references/21-lanqiao-techniques.md)查知识点、实现方法和复验输入。135 个例子按原卷与页码定位。比如把电压恰好调到默认下限 1.2 V，第十届省赛两只提醒灯都灭，第十五届省赛第二场的 LD3 则亮。用 `--tips 09` 对照五个边界输入，再到其他题目上用同样的方法检查等号。

```sh
python scripts/eda_skill.py lanqiao --paper 11P2 --detail
python scripts/eda_skill.py lanqiao --tips
python scripts/eda_skill.py lanqiao --tips "LED 乱闪"
python scripts/eda_skill.py lanqiao --paper 15P --tips 09 --tips 10 --tips 12 --out-html alarms.html
python scripts/eda_skill.py lanqiao --topic 测频 --topic ADC
python scripts/eda_skill.py lanqiao --out-html study.html
python scripts/eda_skill.py lanqiao --replay examples/lanqiao/17P.json --json
```

打开 `study.html`，选卷后切到“闭卷自测”。先独立推算，再查看预期、标记待复习或导出自评。做第十七届时可以复制示例轨迹，填入自己的观测，检查哪一段从哪一个字段开始偏离。示例是离散逻辑练习，硬件波形和响应时间仍需上板验证。详见[学习顺序、收录范围与复验方法](./references/18-lanqiao.md)和[CT117E 新旧板对照](./references/19-ct117e.md)。

在“关键技巧”中按编号、症状或数值查方法，点“全部技巧”比较其他试卷。多卷 `--tips` 导出页自动进入跨卷视图。查询 `1.2 V` 也能匹配 `1200 mV`。选中一卷后可用本卷的例子和自测继续练习。

[STM32 排障索引](./references/20-stm32-lab.md)按现象列出手册页码和 BSP 源码位置。[测量例程](./examples/lanqiao/measurement.h)演示第十六届分档和第十七届控制边界。[时序例程](./examples/lanqiao/timing.h)演示输入捕获、PWM、定时调度、按键松手和三秒极差。可选用 GCC 在电脑上运行 C99 断言，不依赖厂商驱动。

## 按新外壳试改一版

下面的练习从一份新草案开始，无需连接 EDA。也可以把需求原文保存为 UTF-8 文本，用 `--concept-file requirements.txt` 替换 `--concept` 和后面的整段文字。

```sh
python scripts/eda_skill.py pipeline --concept "做十块双层板，板框 60 × 35 mm，STM32F103，USB-C 仅供电，左边居中。四角安装孔直径 3.2mm，孔心距板边 4mm，禁布直径 7mm。SHT40，外接 SSD1306 地址 0x3C。不要蜂鸣器和按键。" --rev "Rev A" --out-dir shell-a --require-coverage --require-net I2C1_SDA:3 --portable --json
```

1. 打开 `shell-a/mechanical_fit.html`，依次点 H1 和 H2，原孔距应为 **52 mm**。板框改成 **64 × 38 mm**，修订号填 `Rev B`。
2. 展开“按边距生成四角孔”，填孔心边距 4.5、孔径 2.7、禁布半径 3.2，点击“应用四角孔”。将 J1 改到右边，点击“居中”。点选 VBUS 核对 J1 到 F1 的中心距。
3. 导出 `fit.json` 到技能目录。第一条命令只读比较，预期返回 1，表示原稿与目标有差异。确认差异符合要求后，第二条命令只允许 J1 移动。结果为 `keep` 时再运行最后两条命令。

```sh
python scripts/eda_skill.py fit --draft shell-a --target fit.json --json
python scripts/eda_skill.py trial-draft --draft shell-a --fit fit.json --move-port J1 --out-dir shell-b --json
python scripts/eda_skill.py fit --draft shell-b/candidate --target fit.json --json
python scripts/eda_skill.py draft-check --trial shell-b --original shell-a --json
```

打开 `shell-b/changes.html` 核对板框、孔表、接口和避让。此例中，新孔距为 **55 mm**，J1 位于右边 Y=19 mm。若不允许换边，省略 `--move-port J1` 会得到 `discard`，只保留诊断。改版后要重新核实保护器件布局、走线、开窗和实物，原版评审与实测不能沿用。详见[机械核对与试修](./references/17-board-fit.md)。

## 用一个文件交接工程

有完整草案时，用下面的命令在本机演练交接。`send/index.html` 会列出设计结果、评审缺项和逐板异常。检查通过后，只需传递 `send/handoff.json`。收件人可在独立目录用本地技能重建工程。

```sh
python scripts/eda_skill.py handoff --draft draft --out-dir send --json
python scripts/eda_skill.py handoff --verify send/handoff.json --out-dir received --json
```

跨设备时，通过独立渠道核对 `handoffSha256`，收件时加 `--expected-sha256` 和该值。要合并核对评审和实测，在第一条命令加 `--review review.json --records selected --expected-serials B01 B02`。有复测时可加 `--baseline initial.json`。交接文件含所选原文，分享前核对敏感信息。`ok` 只反映本次要求，`--strict` 才同时要求离线设计交接、逐项有依据的评审和完整的实物测量声明。具体见[工程交接与收件重建](./references/16-handoff.md)。

## 记录实测，比较初测和复测

打开工程首页的“实测工作台”或 `draft/bench_workbench.html`。填写实物板号和记录人，按本版测试计划录入读数。点“开始复测”会先导出初测 JSON，再显示原始读数。完成后单独导出复测 JSON。以下命令中的文件名和测试编号换成实际值。

```sh
python scripts/eda_skill.py bench-check --draft draft --record initial.json --out-html initial.html
python scripts/eda_skill.py trial-retest --draft draft --baseline initial.json --record retest.json --only T06 T09 --out-dir comparison --json
python scripts/eda_skill.py bench-check --draft draft --records records --expected-serials B01 B02 B03 --out-html batch.html --require-complete
```

对照 `comparison/changes.html` 查看前后读数。仅 `keep` 产生复测副本，局部改善时还要看 `remaining` 和 `reviewItems`。多板核对时，每块板只放一份选定的 JSON 到 `records/`。批次报告会列出重复、清单外和缺交板号，按项目汇总异常。加 `--require-measured` 可要求记录完整并且由记录人声明实物测量。来源和判据仍需另行核实。详见[实测、批次与复测](./references/15-bench.md)。

## 按版本评审草案

打开 `draft/design_review_checklist.html`，先核对这一版的待确认项和假设，再按分类或状态筛选。填写评审人，记录依据，导出 JSON 留作恢复进度和交接。硬件修订号沿用规格里的 `project.revision`。新概念可以传 `--rev`，未知时省略。

```sh
python scripts/eda_skill.py review-ui --draft draft --record review.json --json
```

用下载的文件名替换 `review.json`。`remaining` 返回待处理项目和备注。加 `--require-complete` 会在缺少评审人、仍有未检查项或已标记的问题时返回 1。切换设计或清单后旧记录不能直接套用。人工标记不会改变自动检查结果。详见[评审记录与交接](./references/14-design-review.md)。

## 拿到一份有问题的草案

先只读定位文件差异、断线和缺页。有差异时退出码为 1，查看 `recovery.status` 和 `blockers`。保留原目录，在新目录里试修。

```sh
python scripts/eda_skill.py draft-check --draft draft --diagnose --json
```

例如 `ready` 且仅缺 `U3-1` 时，确认要恢复该端点后使用下列命令。若丢失整页则按 `restorePages` 传入 `--restore-pages P2_plan.json`。用 `repair-pins/changes.html` 对照原记录、当前接线和复验结果。若图页还有其他改动，先核对它们及实际引脚资料。

```sh
python scripts/eda_skill.py trial-draft --draft draft --restore-pins U3-1 --out-dir repair-pins --json
```

图页完好、仅需恢复导出文件时使用下面的命令。

```sh
python scripts/eda_skill.py trial-draft --draft draft --out-dir repair --no-move --json
```

仅允许移动 R1 时，用 `--only R1` 替换 `--no-move`。命令先核对旧记录，尝试从可编辑页恢复网表、BOM 和预览，再回放允许的改动并独立重建。`keep` 时取用 `repair/candidate/`，核实 `repair/preserved/` 中另存的手工文件。`unchanged` 表示原稿通过复验且无需改动。`discard` 只保留诊断。离线交接还要看 `handoffPassed`。详见[草案试修与复验](./references/13-draft-repair.md)。

收到完整试修目录时，用 `draft-check --trial repair --recheck` 在临时目录重建并比对。拿到当时的受损原稿时加 `--original draft` 重放试修。只收到候选时用 `--draft repair/candidate --recheck`。核对独立保留的摘要，分别看 `integrityPassed`、`recheck.ok` 和 `recheck.handoffPassed`。`pendingManualFiles` 随后续重建保留，待负责人核对后再按[交接步骤](./references/14-design-review.md)记录确认。

## 贴片资料交付与收件复验

有同一版的 Gerber、BOM、贴片表时，按实际层数和修订号试打包。示例使用四层板。

```sh
python scripts/eda_skill.py trial-release --name board --rev V1 --layers 4 --gerber V1_Gerber.zip --bom V1_BOM.csv --pnp V1_PickAndPlace.csv --out-dir trial-fab --json
```

打开 `trial-fab/changes.html` 查看警告、跳过项和两轮复验结果。仅当结果为 `keep` 时才生成 `candidate/release.zip`。修复同版旧包可加 `--baseline old.zip`。导出记录、快照比对与手动打包见[贴片交付与验包](./references/12-release.md)。

收件方可以在可信的复验页选择收到的 ZIP 比对整包 SHA-256，也可直接对包内的 Gerber、BOM、贴片表重跑离线检查。

```sh
python scripts/eda_skill.py release verify --archive release.zip --recheck --json
```

对比两个带审核记录的交付包时，用 `python scripts/eda_skill.py release compare --before old.zip --after new.zip --json` 查看增删位号、换料、翻面、坐标及角度变化。要在制造数据变化时返回非零退出码，加 `--require-same`。

## 线束、图纸或固件与设计不一致时

```sh
python scripts/eda_skill.py trial-handoff --draft draft --out-dir trial-delivery --json
```

命令在新目录重建交付文件，核对原稿、连通性和生成结果，再从磁盘重新读回。`keep` 时打开 `trial-delivery/changes.html`，查看文件差异、剩余事项和候选工程。`discard` 只留下失败记录，`unchanged` 表示没有需要重建的差异。需要阻断全部离线交接待确认项时加 `--require-handoff`。原目录的自定义固件和实测日志保持原样。补线或移动器件另见[原理图试修与重建](./references/10-rebuild.md)。

---

## AI 硬件工作台

在 Skill 目录中生成扩展并启动本地桥接。升级时请使用原有队列的路径，避免打开一份空队列。

```sh
python scripts/eda_skill.py jlc-bridge pack --out jlc_agent_workbench.eext
python scripts/eda_skill.py jlc-bridge serve --port 8766 --queue eda_workbench_queue.json
```

可在浏览器访问 `http://127.0.0.1:8766/` 预览，或在嘉立创 EDA 专业版的扩展管理中导入新生成的 `.eext`。升级已有工作台时，请同时更新扩展和桥接服务。按 `/` 搜索编号、位号、建议或回执，按 `Esc` 清空搜索。筛选覆盖全部历史，每次显示 50 条，加载更多时保留现有卡片。

同一帧内的连续更新会合并渲染。单条提交和回执只推送变动项，批量替换文件或客户端积压时会自动同步完整队列。队列沿用 v1 JSON 格式。首次加载和写盘仍涉及完整文件，大量历史记录会增加内存和磁盘开销。

## Core Capabilities

- **Mode A — Concept-to-Fab (Phases 0–5)**
  - One-sentence Chinese/English concept decomposition → budgeted, pin-muxed `design_spec.json` & workspace scaffolding (`concept_to_spec.py`, `init_project.py`)
  - IPC-2221 trace/via sizing, crystal load-cap E12 matching, Buck/LDO feedback dividers & LED resistor sizing (`pcb_calc.py`)
  - MCU pin-mux collision, 5V-tolerance & bus-completeness audit (`pinmux_audit.py`)
  - Concurrent real-time JLCPCB SMT stock, Basic/Extended cost, alternative search & 1–100 pcs landed cost curves (`jlc_stock_check.py`, `bom_optimizer.py`)
  - Clean A3/A4 editable schematic generation, 10-grid parity check (`verify_sch_grid.js`), high-res `renderRegion` PNG visual audit (`export_sch_audit.js`, `visual_png_audit.py`)
  - PCB placement and native route previews on the existing stackup (`pcb_autoroute_clean.js`), Gerber/BOM/PnP export (`export_fab_bundle.js`)
  - Verified `JLC_BOM.csv` and `JLC_CPL.csv` conversions, `SMT_POLARITY_CHECKLIST.md`, a tailored `bringup_checklist.md`, an interactive SVG dashboard (`render_dashboard.py`), SHA-256 inventories and offline recipient checks (`release_pack.py`)

- **Mode B — Surgical Incremental ECO (Phases E1–E5)**
  - Persistent `design_lock.json` lifecycle (`lock_manager.py init` & audited `override`)
  - Netlist blast-radius planner, lock-conflict detector & `apply_pcb_locks.js` config generator (`eco_planner.py plan`)
  - Pre-`importChanges` schematic `Unique ID` guard preventing accidental PCB footprint deletion (`eco_planner.py check-uids`)
  - Locked-copper incremental routing (`apply_pcb_locks.js` + `KEEP` mode)
  - Full 13-gate before/after regression + automated remediation advice (`remediation_advisor.py`) + Markdown/HTML ECO report

---

## 13-Dimensional Closed-Loop Self-Check Engine (`scripts/run_gate.py`)

| # | Gate | What It Catches |
| ---: | --- | --- |
| 1 | `jlc_stock_check` | Real-time JLC SMT stockout, pseudo `C99*` IDs, BOM budget overrun, ECO BOM cost delta |
| 2 | `gerber_dfm_audit` | Missing Gerber layers, `.GKO` board dimension drift, `.DRL` micro-drill `< 0.15 mm`, stacked PnP overlaps, JLCPCB BOM/CPL emission |
| 3 | `gerber_layer_audit` | RS-274X copper min aperture width, empty 4L `.G1`/`.G2` inner planes (`G36`), missing `.GTP`/`.GBP` paste flashes |
| 4 | `netlist_audit` | Single-pin dangling nets, required bus pin counts, ECO locked-net pin loss |
| 5 | `erc_topology_audit` | Shorted 2-pin passives, unbuffered power→GND LEDs, missing IC decoupling, missing I2C/SPI-CS/BOOT/NRST pullups, XTAL caps, USB-C dual-CC |
| 6 | `dft_bringup_audit` | Trapped SWD/debug pins (unflashable board!), rail probeability, generates tailored `bringup_checklist.md` |
| 7 | `pcb_layout_audit` | Decoupling cap-to-IC distance, XTAL-to-MCU distance, MLCC edge clearance, courtyard collisions, dual-side IC reflow |
| 8 | `visual_png_audit` | Pure-stdlib PNG scanline inspector catching all-black/blank/low-res schematic & PCB renders |
| 9 | `lock_diff_guard` | Unauthorized outline/stackup/inner-plane/locked-component `(x,y,layer,rot)`/net/budget drift |
| 10 | `spec_budget_audit` | Power tree vs PPTC hold, regulator derating, LDO junction temp `T_j`, crystal `C_L`, 5V tolerance, ECO metric delta |
| 11 | `pinmux_audit` | Duplicate MCU pin assignments, voltage-domain violations, incomplete I2C/SPI/USB/SWD buses |
| 12 | `unique_id_guard` | Accidental schematic `Unique ID` mutation before `importChanges` (ECO mode) |
| 13 | `cross_artifact_sync` | Stale/mixed-revision mismatches across `.net` ↔ `BOM.csv` ↔ `PnP.csv` |

Every failure or warning automatically triggers deterministic CLI/API fix suggestions via `scripts/remediation_advisor.py`.

---

## Repository Structure

```text
eda-concept-to-fab/
├── SKILL.md                             # Master Agent Skill orchestrator (Mode A & Mode B)
├── references/
│   ├── 00-command-cheatsheet.md         # Phase-indexed CLI quick-reference matrix
│   ├── 01-spec-and-sourcing.md          # Concept decomposition & live JLC SMT sourcing
│   ├── 02-schematic-rules.md            # A3/A4 clean schematic & 10-grid parity rules
│   ├── 03-pcb-dfm-and-fab.md            # 2/4-layer PCB routing, native previews & fab export
│   ├── 04-incremental-eco.md            # Surgical ECO & Unique ID / lock regression workflow
│   ├── 05-circuit-patterns.md           # Sub-circuit checklists & live-verified JLC golden parts
│   └── 06-troubleshooting-and-recovery.md # Deterministic lceda-pro v4.1.x troubleshooting runbook
├── scripts/
│   ├── eda_skill.py                     # Unified CLI dispatcher (use list or find)
│   ├── placement_trial.py               # Copy, relocate eligible parts and recheck geometry
│   ├── draft_inventory.py               # Verify draft and accepted-trial file inventories
│   ├── draft_trial.py                   # Recover mixed failures and verify a full offline rebuild
│   ├── schematic_trial.py               # Recompile repaired sheets and verify every endpoint
│   ├── netlist_trial.py                 # Copy, add verified endpoints and rerun audits
│   ├── concept_pipeline.py              # One-shot Concept -> Spec, Sch Plans, Pre-BOM, Review Pack, PCB Plan & FW
│   ├── eda_invoke.py                    # Cross-platform lceda-pro CLI runner & bundle unpacker
│   ├── init_project.py                  # Standardized Mode A/B workspace scaffolder
│   ├── concept_to_spec.py               # One-sentence Chinese/English concept -> design_spec.json compiler
│   ├── run_gate.py                      # Unified 14-gate closed-loop runner (+ --strict-warnings), 0-100 score & reports
│   ├── design_review_score.py           # 5-pillar 0-100 Hardware Readiness & Design-Margin Scorecard
│   ├── remediation_advisor.py           # Failure/warning-to-action self-healing engine
│   ├── render_dashboard.py              # Zero-CDN interactive HTML5 + SVG placement dashboard
│   ├── project_portal.py                # Single-file zero-CDN Interactive Hardware Engineering Portal
│   ├── review_checklist_gen.py          # Revision-specific offline review with JSON and Markdown export
│   ├── spec_budget_audit.py             # Power, LDO thermal Tj, crystal CL & ECO metric delta
│   ├── spec_compare.py                  # Side-by-side hardware architecture & revision trade-off matrix comparator
│   ├── power_tree_audit.py              # Hierarchical power-rail DAG, cascaded current, dropout & SVG diagram
│   ├── power_seq_audit.py               # Multi-rail power sequencing, IO back-powering & NRST timing waveform SVG auditor
│   ├── motor_driver_calc.py             # H-bridge motor/solenoid thermal Tj, flyback diode & shunt resistor package solver
│   ├── can_rs485_calc.py                # CAN-FD & RS-485 termination, stub length, Unit-Load & failsafe bias auditor
│   ├── adc_sensor_calc.py               # SAR ADC S&H <0.5 LSB acquisition settling & NTC thermistor divider solver
│   ├── uart_spi_timing_calc.py          # UART baud-rate error & SPI MISO round-trip setup timing budget auditor
│   ├── led_driver_calc.py               # LED string E24 limiter & WS2812B/RGB power + 3.3V->5V DIN threshold solver
│   ├── pcb_creepage_calc.py             # IPC-2221B clearance & IEC 60664-1 high-voltage creepage/air-slot auditor
│   ├── battery_bms_calc.py              # Multi-cell Li-Ion/LiFePO4 pack, balancing resistor thermal & UN38.3 auditor
│   ├── audio_dac_amp_calc.py            # Class-D/AB audio amp RMS power, speaker headroom & EMI LC filter solver
│   ├── stepper_driver_calc.py           # Stepper driver (TMC2209/A4988/DRV8825) Vref, step freq & thermal solver
│   ├── touch_cap_calc.py                # Capacitive touch pad overlay dielectric, coupling delta & SNR auditor
│   ├── display_if_calc.py               # Display SPI/QSPI/I2C/RGB bandwidth, max FPS, SRAM & backlight boost solver
│   ├── pcb_via_current_calc.py          # IPC-2152 via ampacity, parallel via count, DC drop & inductance solver
│   ├── regulator_eff_calc.py            # LDO vs Synchronous Buck efficiency, thermal Tj & dropout architecture selector
│   ├── pcb_trace_impedance_audit.py     # Differential microstrip impedance (90/100/120R) & skew-to-UI phase auditor
│   ├── heatsink_fan_calc.py             # PCB copper-pour thermal area (cm^2) & forced-air cooling fan CFM solver
│   ├── power_budget_table.py            # Multi-mode power budget matrix, PPTC headroom & battery runtime report
│   ├── emi_filter_calc.py               # Power Pi-filter damping/attenuation & common-mode choke EMI solver
│   ├── solar_mppt_calc.py               # Off-grid IoT solar panel wattage, MPPT V_oc & overcast battery solver
│   ├── pcb_copper_weight_calc.py        # 1oz vs 2oz PCB copper trace IR-drop (%) & ohmic thermal loss comparator
│   ├── rf_matching_calc.py              # RF 50-Ohm L-network impedance matching (L/C/Q) & quarter-wave stub solver
│   ├── dac_pwm_filter_calc.py           # MCU PWM-to-Analog DAC 1st/2nd-order RC ripple (<1 LSB) & settling solver
│   ├── pcb_stackup_planner.py           # JLCPCB 2L/4L/6L PCB stackup planner, impedance widths & cross-section SVG
│   ├── connector_derating_calc.py       # Connector multi-pin thermal derating & wire-gauge AWG harness solver
│   ├── pcb_stiffness_calc.py            # PCB flex deflection, standoff span & MLCC microstrain (<=500uE) auditor
│   ├── crystal_rtc_drift_calc.py        # 32.768 kHz RTC parabolic temperature drift & sec/month clock-error solver
│   ├── snubber_rc_calc.py               # Switching-node & relay RC snubber damping, E24 R/C & wattage solver
│   ├── decoupling_pdn_calc.py           # PDN target impedance (Z_target), MLCC SRF & anti-resonance gap auditor
│   ├── opto_isolator_calc.py            # Optocoupler 50% EOL CTR aging derating & collector saturation overdrive solver
│   ├── pcb_fiducial_panel_audit.py      # SMT optical fiducial geometry, non-collinear area & conveyor-rail clearance auditor
│   ├── buck_inductor_sat_audit.py       # Buck/Boost power inductor hot saturation derating, ripple & DCR loss auditor
│   ├── level_shifter_calc.py            # MOSFET (BSS138) bidirectional & resistor-divider logic level-shifter auditor
│   ├── current_sense_amp_calc.py        # Current-sense amp (INA180/240) shunt wattage, ADC clipping & Vos error auditor
│   ├── pcb_teardrop_annular_audit.py    # PCB via/PTH annular ring, plating aspect ratio, antipad & teardrop auditor
│   ├── usb_pd_sink_calc.py              # USB-C PD 3.0 sink PDO, 5A E-Marker guard, VBUS cap derating & TVS auditor
│   ├── pcb_silkscreen_dfm_audit.py      # JLCPCB silkscreen stroke width, text height, ratio & pad-clearance DFM auditor
│   ├── pcb_solder_mask_bridge_audit.py  # Fine-pitch QFN/LQFP/USB-C soldermask dam (bridge) & copper-gap DFM auditor
│   ├── reset_supervisor_calc.py         # MCU power-on reset RC delay, rail-ramp margin & supervisor V_th auditor
│   ├── pcb_stencil_aperture_calc.py     # IPC-7525 SMT stencil aperture area ratio (>=0.66), aspect ratio & paste auditor
│   ├── relay_coil_driver_calc.py        # Relay/solenoid coil driver (BJT beta/MOSFET), flyback diode & contact auditor
│   ├── pcb_trace_crosstalk_calc.py      # Microstrip parallel-trace crosstalk (NEXT %), 3W rule & S/H auditor
│   ├── watchdog_brownout_calc.py        # Power-loss holdup capacitor (C_hold) & Flash/SD write-survival auditor
│   ├── pcb_return_path_audit.py         # High-speed signal return-path split-plane detour, loop nH & EMI auditor
│   ├── buzzer_piezo_calc.py             # Piezo & magnetic buzzer driver, bleed resistor, flyback & SPL auditor
│   ├── pcb_gold_finger_audit.py         # Card-edge gold-finger bevel setback, slot thickness & ENIG/Hard-Gold DFM auditor
│   ├── supercap_backup_calc.py          # RTC/SRAM supercapacitor backup runtime, leakage & charge-limiter auditor
│   ├── led_matrix_mux_calc.py           # Multiplexed R x C LED matrix peak/avg current, row driver & flicker auditor
│   ├── pcb_castellated_hole_audit.py    # Castellated module (stamp-hole) drill, annular ring & pad-gap DFM auditor
│   ├── pcb_bga_escape_audit.py          # BGA dog-bone escape routing, POFV microvia need & signal-layer estimator
│   ├── thermocouple_rtd_calc.py         # PT100/PT1000 RTD self-heating, 2/3/4-wire lead error & R_ref ADC auditor
│   ├── crystal_load_cap_tuning.py       # Crystal measured-PPM pullability & C1/C2 E12 trim capacitor solver
│   ├── pcb_slot_milling_audit.py        # PCB plated/non-plated milling slot width, corner radius & copper clearance DFM
│   ├── pcb_mounting_hole_audit.py       # Metric M2/M2.5/M3/M4 mounting-hole drill, screw-head keepout & edge-web auditor
│   ├── adc_vref_noise_calc.py           # ADC ENOB, LSB size, VREF ripple noise floor & Nyquist anti-aliasing auditor
│   ├── pcb_testpoint_density_audit.py   # ICT/flying-probe test-point pad, pitch, tall-part shadow & edge DFM auditor
│   ├── hall_sensor_magnet_calc.py       # Hall-effect sensor cylindrical NdFeB axial flux B(z) & trigger margin auditor
│   ├── emc_esd_audit.py                 # External-port ESD/TVS, flyback & IPC-2221B/IEC-60664 clearance auditor
│   ├── esd_tvs_selector.py              # TVS/ESD clamping margin, interface Cj ceiling & Schottky vs P-MOS RPP solver
│   ├── crystal_osc_audit.py             # Quartz crystal ST AN2867 startup gain margin, drive level & PPM auditor
│   ├── fuse_inrush_calc.py              # PPTC polyfuse thermal derating & USB-IF/hot-plug bulk-cap inrush auditor
│   ├── reliability_audit.py             # Component voltage/thermal derating & Telcordia FIT/MTBF reliability auditor
│   ├── harness_gen.py                   # Connector pinout, wire-color & polarity-hazard Markdown/SVG spec generator
│   ├── pcba_quote_est.py                # Turnkey 5–500 pcs PCBA batch cost & unit landed COGS estimator + SVG
│   ├── project_audit.py                 # Unified pre-fab project completeness & 5-gate 0–100 maturity sign-off auditor
│   ├── pinmux_audit.py                  # MCU pin-mux & bus completeness verifier
│   ├── bus_addr_audit.py                # I2C 7-bit address-collision (32-chip DB), SPI CS & bus-map auditor
│   ├── sch_layout_planner.py            # Non-overlapping A4/A3 multi-page schematic floorplanner
│   ├── sch_subcircuit_gen.py            # MCU auto-fanout + 30-block sub-circuit, LED matrix & spec-to-plan compiler
│   ├── sch_plan_lint.py                 # Offline schematic linter (pin-short/NC/shorted-passive/readability) & SVG previewer
│   ├── sch_multipg_audit.py             # Multi-page cross-sheet consistency, rail-split, typo & net-index auditor
│   ├── sch_hierarchy_audit.py           # Multi-page schematic hierarchy, sheet-port & cross-sheet bus SVG auditor
│   ├── sch_diff_pair_audit.py           # Schematic differential-pair completeness, passive-symmetry & short auditor
│   ├── sch_power_integrity.py           # Pre-EDA schematic IC decoupling, pull-up voltage & shorted-passive auditor
│   ├── sch_pin_compat_audit.py          # Schematic interface pinout, USB-C dual-CC & open-drain I2C pull-up auditor
│   ├── sch_pin_fanout_audit.py          # Schematic net fanout, single-pin dangling & floating control-pin auditor
│   ├── sch_module_wire_router.py        # Intra-module real-wire connectivity auditor & floating-stub-to-wire auto-router
│   ├── sch_net_naming_audit.py          # Schematic net-naming ASCII, case-collision & power-alias auditor
│   ├── sch_interactive_viewer.py        # Zero-CDN interactive multi-page schematic pan/zoom & net cross-prober HTML
│   ├── sch_notes_gen.py                 # Automated schematic engineering notes, SI callouts & title-block injector
│   ├── sch_bom_extract.py               # Pre-EDA schematic BOM CSV extractor & refdes hygiene/gap auditor
│   ├── sch_plan_diff.py                 # Declarative schematic diff -> apply_sch_eco.js patch compiler
│   ├── sch_doc_gen.py                   # Schematic Power Tree, Block Interconnect Mermaid & review pack gen
│   ├── sch_net_tracer.py                # Multi-page schematic signal tracer, BFS path finder & interactive explorer
│   ├── sch_erc_matrix.py                # Pin-direction ERC matrix, voltage-domain crossing & diff-pair symmetry auditor
│   ├── sch_netclass_gen.py              # Schematic-to-PCB Net-Class & IPC-2221 routing constraint generator
│   ├── sch_netlist_gen.py               # Offline declarative schematic -> Protel 2.0 (.net) & SPICE (.cir) compiler
│   ├── sch_refdes_renumber.py           # Geographical multi-page schematic RefDes annotator & back-annotation map
│   ├── sch_variant_gen.py               # Schematic assembly variant & DNP (Do Not Populate) BOM manager
│   ├── sch_part_check.py                # Golden JLCPCB IC pinout, VIN/GND polarity & pin-range auditor
│   ├── sch_signoff_pack.py              # One-shot 9-stage Schematic Sign-Off auditor & handover packager
│   ├── pcb_calc.py                      # IPC-2221 trace/via, crystal, divider & LED calculator
│   ├── battery_power_calc.py            # LiPo duty-cycle runtime & TP4056 safe R_PROG/thermal solver
│   ├── analog_calc.py                   # RC filter, ADC divider, current shunt & NXP I2C pull-up solver
│   ├── opamp_filter_calc.py             # Op-Amp E24 gain/GBWP & Zener over-voltage clamp solver
│   ├── mosfet_calc.py                   # MOSFET conduction/PWM switching thermal loss & MCU gate-drive solver
│   ├── dcdc_calc.py                     # Switching Buck & Boost DC-DC inductor, Isat & MLCC power-stage solver
│   ├── rf_hs_calc.py                    # RF antenna keepout/pitch, high-speed timing & Friis link-budget solver
│   ├── thermal_enclosure_calc.py        # System enclosure steady-state temperature rise & heatsink R_th_sa solver
│   ├── footprint_calc.py                # IPC-7351B SMD land-pattern, courtyard & QFN stencil window-pane + SVG calc
│   ├── calc_workbench.py                # Zero-CDN 8-in-1 offline Interactive Hardware Engineering Calculator HTML suite
│   ├── impedance_calc.py                # JLCPCB 2L/4L 50R RF & 90R USB differential impedance calculator
│   ├── jlc_stock_check.py               # Concurrent JLC SMT stock/price/search & BOM delta
│   ├── bom_optimizer.py                 # 1–100 pcs cost curve, feeder-fee & substitute advisor
│   ├── bom_risk_audit.py                # Supply-chain concentration, package-DFA & THT-cost auditor
│   ├── bom_diff.py                      # BOM revision diff (V1->V2 ECO) & multi-board procurement merger with attrition
│   ├── bom_cross_audit.py               # 4-way Schematic <-> BOM <-> PnP <-> Netlist designator & LCSC sync auditor
│   ├── fab_package_audit.py             # Final factory release folder Gerber/BOM/CPL/SHA-256 pre-upload self-check
│   ├── jlc_order_prep.py                # JLCPCB SMT BOM/CPL preflight sanitizer, rotation normalizer & polarity checklist
│   ├── netlist_audit.py                 # Protel 2.0 netlist auditor & ECO diff guard
│   ├── erc_topology_audit.py            # Real netlist circuit-topology ERC auditor
│   ├── dft_bringup_audit.py             # DFT flashability auditor & bringup_checklist generator
│   ├── gerber_dfm_audit.py              # Gerber GKO/DRL, BOM/PnP DFM & JLCPCB SMT exporter
│   ├── gerber_layer_audit.py            # RS-274X copper aperture, inner-plane & paste auditor
│   ├── gerber_svg_preview.py            # Zero-CDN offline RS-274X Gerber & Excellon HTML5/SVG layer viewer
│   ├── gerber_diff.py                   # Before-vs-After Gerber ZIP copper, outline & drill visual diff viewer
│   ├── pcb_layout_audit.py              # Physical decoupling/XTAL proximity & DFA auditor
│   ├── pcb_place_planner.py             # Collision-free PCB placement solver & SVG floorplan previewer
│   ├── pcb_route_audit.py               # Routed copper SI/PI auditor (IPC-2221 rails, diff skew, XTAL)
│   ├── pcb_pour_and_conn_audit.py       # PCB real copper connectivity, 2L/4L pour completeness & stitching-via auditor
│   ├── pcb_pdn_thermal.py               # PDN DC IR-drop & thermal via-array Tj reduction solver/auditor
│   ├── pcb_panel_calc.py                # JLCPCB V-Cut/Tab-Route panelizer & depaneling edge-risk analyzer
│   ├── pcb_fab_rules.py                 # IPC-2221B voltage spacing, via AR/aspect & FAB_SPEC_NOTES.md generator
│   ├── pcb_mech_check.py                # 3D PCB Z-height envelope & enclosure clearance auditor
│   ├── pcb_dxf_export.py                # CAD-ready AutoCAD R12 DXF mechanical outline & cutout exporter
│   ├── enclosure_scad_gen.py            # Parametric 3D-printable OpenSCAD (.scad) two-piece enclosure generator
│   ├── test_fixture_gen.py              # Pogo-pin bed-of-nails production test fixture pitch auditor & OpenSCAD cradle gen
│   ├── ibom_gen.py                      # Zero-CDN Interactive BOM & hand-soldering PCB workbench (Pre/Post-EDA)
│   ├── pcb_3d_preview.py                # Zero-CDN pure-HTML5-Canvas interactive 3D extruded PCB orbit & soldermask viewer
│   ├── pcb_assembly_map.py              # Interactive Top & Mirrored-Bottom SMT assembly & Pin-1 polarity map
│   ├── pcb_signoff_pack.py              # One-shot PCB Sign-Off auditor & factory handover packager
│   ├── pcb_freezone_finder.py           # 2D occupancy-grid free-zone ECO placement finder
│   ├── visual_png_audit.py              # Pure-stdlib PNG render integrity & blank detector
│   ├── lock_manager.py                  # design_lock.json bootstrap & audited ECO override
│   ├── lock_diff_guard.py               # Enforces design_lock.json invariants
│   ├── eco_planner.py                   # ECO blast-radius planner & Unique ID guard
│   ├── eco_pipeline.py                  # One-shot Mode B ECO plan & closed-loop verify orchestrator
│   ├── eco_visual_diff.py               # Before/after PCB ECO SVG displacement overlay comparator
│   ├── release_pack.py                  # SHA-256 inventory, gate binding and offline ZIP recheck
│   ├── release_trial.py                 # Verified offline assembly handoff from copies
│   ├── hw_release_notes.py              # Hardware revision release notes & factory PCBA cover letter generator
│   ├── gen_board_header.py              # Firmware board_pins.h / board_pins.py generator & netlist sync guard
│   ├── bringup_fw_gen.py                # MicroPython & Arduino first-power-on bring-up smoke-test firmware gen
│   ├── fw_scaffold_gen.py               # MCU boot-strap/PSRAM pin guard & ready-to-build PlatformIO scaffolder
│   ├── compliance_audit.py              # RoHS 3, FCC/CE RED modular RF, UN38.3 LiPo & SELV/LVD compliance pre-check
│   ├── bringup_testplan.py              # Day-1 lab bench cold-check, rail tolerance & factory QC CSV generator
│   ├── self_test.py                     # Standalone zero-dependency regression test suite
│   ├── self_test_report.py              # CI JUnit XML & categorized Markdown QA report generator from self_test.py
│   ├── skill_doctor.py                  # Meta-integrity AST stdlib-only, CLI/doc sync, link & privacy auditor
│   ├── skill_router.py                  # Bilingual smart tool finder (find) & scenario audit suite (suite)
│   ├── live_eda_orchestrator.py         # Self-healing end-to-end EasyEDA Pro live orchestrator & dry-run planner
│   ├── bom_auto_swap.py                 # Pin-compatible LCSC part swapper for out-of-stock BOM replacements
│   ├── spice_sim_runner.py              # SPICE .cir verifier & ngspice + analytical RC/analog simulation bridge
│   ├── eprj3_inspector.py               # JLCEDA Pro .eprj3 project and archive inspector, workspace bootstrapper & revision diff
│   ├── jlc_workbench_bridge.py          # Native JLCEDA Pro .eext embedded workbench packager & real-time suggestion bridge
│   └── eda/                             # JS bridges, load with eda_skill.py invoke run
│       ├── inspect_parts_geometry.js
│       ├── sch_geometry_lib.js
│       ├── build_sch_sheet.js
│       ├── apply_sch_eco.js
│       ├── verify_sch_grid.js
│       ├── audit_sch_aesthetics.js
│       ├── sch_auto_annotate_and_clean.js
│       ├── sch_title_block.js
│       ├── sch_netlabel_hygiene.js
│       ├── sch_dnp_and_bom_attrs.js
│       ├── sch_wire_audit.js
│       ├── sch_intra_module_wire_audit.js
│       ├── sch_auto_wire_intra_module.js
│       ├── sch_bom_sync.js
│       ├── sch_erc_fix_hints.js
│       ├── sch_net_highlight_map.js
│       ├── sch_export_pdf_and_bom.js
│       ├── sch_mirror_and_orient_audit.js
│       ├── sch_erc_auto_fix.js
│       ├── export_sch_audit.js
│       ├── snapshot_pcb.js
│       ├── create_pcb_outline.js
│       ├── pcb_set_rules.js
│       ├── apply_pcb_placement.js
│       ├── pcb_silk_and_orient.js
│       ├── pcb_autoroute_clean.js
│       ├── pcb_preroute_matrix.js
│       ├── pcb_route_critical_nets.js
│       ├── pcb_pour_planes.js
│       ├── pcb_add_fiducials.js
│       ├── pcb_thermal_and_keepout.js
│       ├── pcb_add_testpoints.js
│       ├── pcb_clean_drc.js
│       ├── pcb_gnd_via_fence.js
│       ├── pcb_stamp_banner.js
│       ├── apply_pcb_locks.js
│       ├── pcb_4layer_finalize.js
│       ├── pcb_stitch_islands.js
│       ├── audit_pcb_rules.js
│       ├── pcb_pre_fab_checklist.js
│       ├── pcb_bom_pnp_sync.js
│       ├── pcb_net_length_report.js
│       ├── pcb_drc_summary.js
│       ├── eprj3_project_bootstrap.js
│       └── export_fab_bundle.js
├── resources/
│   ├── design_spec.template.json
│   ├── design_lock.template.json
│   ├── sch_page_plan.template.json
│   └── eco_report.template.md
└── examples/
    ├── prompt-badge-walkthrough.md      # Real 4L 296-part Mode A + V2->V2.1 ECO walkthrough
    ├── esp32-s3-epaper/                 # IoT wireless showcase: 100/100 A+ Portal, iBOM, 3D SCAD & 16 reports
    ├── stm32-can-motor-ctrl/            # Industrial 2-page 46-part STM32 + CAN-FD + DRV8833 showcase (33/33 stages, A+)
    ├── industrial-2l-rs485-opto/        # 2-Layer Industrial STM32 RS-485 & Relay IO board (40/40 stages, 100/100 A+)
    └── eco-v1-to-v1_1/                  # Complete Mode B ECO diff showcase (design_lock, sch_eco, BOM_DIFF, eco_diff.html)
```

---

## End-to-End Runnable Agent Workflow（真实工程任务可运行流程）

以仓库内置真实工程 **[examples/esp32-s3-epaper](./examples/esp32-s3-epaper/)**（`ESP32-S3-WROOM-1-N16R8` 温湿度墨水屏桌搭：`70×50 mm` 4 层板、USB-C + 锂电池充电 + SHT40 + 蜂鸣器、BOM ≤ \$15）为例，完整闭环包含以下 4 个阶段：

### 0. 接手已有嘉立创 EDA 工程

文件式工程的 `.eprj3` 是索引。保存并关闭源工程后复制整个目录，保留 `sch/`、`pcb/`、`panel/` 和配置文件，也可在客户端另存。以下命令针对副本。先按[嘉立创实作指南](./references/23-jlceda-layout.md)核对会话。示例中的 `$sid` 取自预检结果。
```bash
# 1. 检查索引及关联文件或归档，在新目录生成工作区骨架。
python scripts/eda_skill.py eprj3 inspect --file board.eprj3 --out-md EPRJ3_INSPECT.md
python scripts/eda_skill.py eprj3 bootstrap --file board.eprj3 --out-dir ./workdir

# 2. 打开副本并激活目标 PCB。预检后设置 sid，核对工程 ID、PCB 列表及活动文档 UUID。
python scripts/eda_skill.py invoke preflight
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/eprj3_project_bootstrap.js --save-value ./workdir/eprj3_live_status.json
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/snapshot_pcb.js --save-value ./workdir/pcb_snapshot.json
# 先按实板补全规格和锁定项。已有设计锁应保留并核对。
python scripts/eda_skill.py lock init --snapshot ./workdir/pcb_snapshot.json --spec ./workdir/design_spec.json --out ./workdir/design_lock.json
```

### 1. 需求解析（Concept → `design_spec.json` + 预检蓝图）
```bash
# 从一句自然语言需求自动拆解电源树、MCU 引脚复用、LCSC 选型、原理图/PCB 规划与工程自评
python scripts/eda_skill.py pipeline \
  --concept "做一块USB-C供电的ESP32-S3温湿度墨水屏桌搭，带锂电池充电和蜂鸣器，尺寸70x50mm，4层板，BOM控制在15美元内" \
  --out-dir ./epaper-desk-widget

# 校验同模块 100% 真实正交导线连通率 & 运行 18 阶段原理图签核
python scripts/eda_skill.py sch-wire audit --plans ./epaper-desk-widget/sch_plans/P1_plan.json
python scripts/eda_skill.py sch-signoff --spec ./epaper-desk-widget/design_spec.json \
  --plans ./epaper-desk-widget/sch_plans/*_plan.json --out-dir ./epaper-desk-widget/sch_signoff
```

### 2. 在嘉立创 EDA 专业版副本上试画

以下分步示例用于新工程。已有板跳过建图和板框初始化，按[增量改版](./references/08-eco-verification.md)核对锁和变更范围。新建板框需要明确填写 `outline.json` 的 `width_mm`、`height_mm`、`copper_layers`、原点与安装孔。脚本会写入并保存第 11 层闭合板框，默认拒绝已有板框。详见[板框与布线](./references/03-pcb-dfm-and-fab.md)。
```bash
# (a) CLI 连通性预检与器件符号 10-grid 奇偶性探查 (LIB_Device.getByLcscIds + LIB_Symbol.getGeometry)
python scripts/eda_skill.py invoke preflight
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/inspect_parts_geometry.js \
  --config-var __LCSC_IDS__ --config-json '["C2913202","C165948","C82942"]' --save-value parts_geom.json

# (b) 声明式实机构建原理图（同模块真实正交导线 / HVH-VHV 绕行 / T 型拆段合并 WIRE 组）+ 实机 BFS 连通审计
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/build_sch_sheet.js \
  --config-var __SCH_PLAN__ --config-file ./epaper-desk-widget/sch_plans/P1_plan.json
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/verify_sch_grid.js
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/export_sch_audit.js --config-var __SCH_CFG__ --config-json '{"prefix":"V1"}' --unpack-to outputs/

# (c) 核对原理图网表和检查结果，在客户端预览并更新关联的空 PCB。激活该 PCB 后再操作。
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/create_pcb_outline.js --config-var __BOARD_SPEC__ --config-file outline.json
# 先在放置计划中设 dryRun 为 true。复核 proposed、missing 和 conflicts 后改为 false 再执行。
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/apply_pcb_placement.js --config-var __PCB_PLACE__ --config-file ./epaper-desk-widget/pcb_placement_plan.json

# (d) 先布并锁定关键线。此例为四层板，仅允许外层布线。按实际层数和层 ID 调整。
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/pcb_autoroute_clean.js --config-var __ROUTE_CFG__ --config-json '{"mode":"native","targetLayers":4,"routeLayers":[1,2],"dryRun":true}' --save-value route-preview.json

# 核对工程、PCB、层叠和网络范围后再将 dryRun 改为 false 执行。新铺铜单独规划。
# 重建铜区，保存重开，检查 complete、剩余飞线、DRC、回流与天线净空。
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/audit_pcb_rules.js --save-value pcb_rules_audit.json
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/snapshot_pcb.js --save-value pcb_snapshot.json
```

### 3. 网表与制造资料输出（Netlist / Gerber / SMT BOM+CPL / SHA-256 发布包）
```bash
# 保存 Gerber、BOM、贴片表与 DRC 记录。另行准备同一版本的 Protel 网表。
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/export_fab_bundle.js \
  --config-var __FAB_CFG__ --config-json '{"prefix":"V1","includeOrderUrl":false,"includeConnectivity":true}' --save-value fab_bundle.json --unpack-to outputs/

# 先核对原理图网表、PCB 网表与 IPC-D-356A。使用本修订已经评审的 design_lock.json。
python scripts/eda_skill.py pcb-pour --snapshot pcb_snapshot.json --spec ./epaper-desk-widget/design_spec.json
python scripts/run_gate.py --mode fab --spec ./epaper-desk-widget/design_spec.json \
  --lock design_lock.json --snapshot pcb_snapshot.json --net outputs/V1_NET.net \
  --fab-bundle fab_bundle.json --skip-online-stock --write-json outputs/gate.json \
  --emit-jlc-dir outputs/jlc_smt --write-report outputs/fab_report.md --write-html outputs/dashboard.html

# 审核通过后只打包一套制造文件。收件复验可在离线环境运行。
python scripts/eda_skill.py release pack --name esp32-epaper --rev 1.0.0 --out release_v1.0.0.zip \
  --files outputs/V1_Gerber.zip --dirs outputs/jlc_smt --gate-json outputs/gate.json --require-gate-pass
python scripts/eda_skill.py release verify --archive release_v1.0.0.zip --gate-json outputs/gate.json --recheck --json
```

### 4. 改版约束与锁定机制（Mode B Surgical ECO Constraints）
- **基线锁定（`design_lock.json`）**：V1 签核后运行 `lock_manager.py init` 持久化锁定板框尺寸、层叠结构（4L `In1=GND/In2=5V`）、接口器件物理坐标（如 USB-C `J1`、安装孔 `H1..H4`）、关键网络与 BOM 预算。
- **爆炸半径与 `Unique ID` 守卫**：改版前运行 `eco_planner.py plan` 精确界定受影响网络与器件，仅对改动部分下发 `__ECO_UNLOCK__`；导入 PCB 前运行 `eco_planner.py check-uids` 确保未改动器件 `Unique ID` 0 漂移（防止 `importChanges` 误删已有封装）。
- **锁铜增量布线与回归**：通过 `apply_pcb_locks.js` 锁定所有未受影响走线/过孔，再以 `existingPrimitiveMode: KEEP` 增量布线，最后运行 `run_gate.py --mode eco` 闭环复验所有锁定不变量与指标增量。

---

## Verification Cases & Quantitative Pass/Fail Criteria（正常 / 增量变更 / 不可行案例及量化判据）

### Case 1 — 正常工程案例（Mode A: Concept-to-Fab PASS）
```bash
python scripts/eda_skill.py audit-project --project-dir examples/esp32-s3-epaper
python scripts/eda_skill.py sch-wire audit --plans examples/esp32-s3-epaper/sch_plans/P1_plan.json
```
- **实测输出**：`[PROJECT-AUDIT] PASS | Score=100/100 (A+) | Artifacts=13/13 | Gates=5/5`；`[sch-wire:audit] PASS | IntraModuleNets=17/17 (100.0% real-wired)`；峰值输入电流 `415.0 mA` vs PPTC `750 mA`（裕量 `44.7%`）、最大 LDO 结温 `76.3°C < 115°C`、EMC/ESD `6/6 PASS`。

### Case 2 — 增量变更案例（Mode B: Surgical ECO，V1 → V1.1 追加模块）
```bash
# 一键生成原理图补丁 sch_eco.json、PCB 解锁清单 pcb_unlock.json 与无碰撞空位推荐
python scripts/eda_skill.py eco-run plan --before-plan P1_v1.json --after-plan P1_v1_1.json \
  --before-net outputs/V1_NET.net --lock design_lock.json --snapshot pcb_snapshot.json --out-dir eco_plan/

# 实机执行局部替换（保留 Unique ID）+ 锁定未改铜皮 + 14 维 ECO 回归验证
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/apply_sch_eco.js --config-var __SCH_ECO__ --config-file eco_plan/sch_eco.json
python scripts/eda_skill.py invoke run --session "$sid" --script scripts/eda/apply_pcb_locks.js --config-var __ECO_UNLOCK__ --config-file eco_plan/pcb_unlock.json
python scripts/run_gate.py --mode eco --spec spec_v1_1.json --before-spec spec_v1.json \
  --lock design_lock.json --snapshot after_snap.json --net V1_1.net --before-net V1.net \
  --before-manifest before_uid.json --after-manifest after_uid.json --gerber V1_1_Gerber.zip --bom V1_1_BOM.csv --before-bom V1_BOM.csv --pnp V1_1_PnP.csv
```
- **判定结果（PASS）**：锁定连接器 `J1` 位移 `0.00 mm / 0°`、板框与 4L 层叠 `0` 变更、未改器件 `Unique ID` 变更 `= 0`、锁定网络引脚缺失 `= 0`、新增 BOM 成本增量在预算阈值内、全板 DRC `= 0`。

### Case 3 — 不可行 / 失败拦截案例（Infeasible / Failure Hard-Reject，Exit Code = 1）
```bash
# 3a. 电气热力学不可行：12V->3.3V @ 500mA 强制使用 LDO（结温 416.5°C 烧毁，自动给出切换同步 Buck 方案）
python scripts/eda_skill.py reg-calc --vin 12 --vout 3.3 --iout-a 0.5 --force-ldo
# -> [reg-calc] FAIL | Rec=BUCK_REQUIRED | LDO: 27.5% (4.35W, Tj=416.5C) vs Buck: 90.0% (0.183W, Tj=36.9C, saves 4.167W)  (Exit=1)

# 3b. 物理工艺不可行：0.50mm 细间距 BGA 强行使用 0.45mm 机械狗骨过孔（间距 -0.011mm 碰撞，强制要求 POFV 盘中孔）
python scripts/eda_skill.py bga-esc --pitch-mm 0.50 --ball-pad-mm 0.28 --via-pad-mm 0.45 --rows 10
# -> [bga-esc] FAIL | dogbone_clr=-0.011mm | traces/ch=0 | est_sig_layers>=5  (Exit=1)

# 3c. 锁约束/制造违例：ECO 擅自移动锁定器件 (>0.05mm)、4L 缺失内电层铺铜或篡改出厂 ZIP -> lock_diff_guard / pcb-pour / release verify 均返回 Exit=1
```

### 量化判据总表（Quantitative Gate Criteria）

| 评估维度 | 量化指标 | PASS 阈值 | 硬失败条件（Exit 1） | 执行工具 |
| --- | --- | --- | --- | --- |
| **原理图连通与可读性** | 同模块真实导线率 / SCH DRC | `100.0%` 真实导线、`DRC = 0`、0 悬空单引脚网 | 存在同框悬空标号孤岛或 `DRC > 0` | `sch-wire`, `sch-signoff`, `netlist_audit.py` |
| **电热与器件安全** | LDO 结温 `T_j` / PPTC 裕量 / 电感热饱和 | `T_j < 115°C`、PPTC 裕量 `>= 20%`、`I_peak <= 0.85 * I_sat_hot` | `T_j > 115°C`、过流或磁芯饱和 | `spec_budget_audit.py`, `reg-calc`, `ind-sat` |
| **PCB 走线与真实铺铜** | 未连飞线 / 铺铜内缩 / 内层纯度 / RF 净空 | `ratlines = 0`、内缩 `>= 0.30 mm` (4L) / `0.25 mm` (2L)、内层 `0` 信号线 | `ratlines > 0`、缺铺铜、内层走线或侵入 RF 净空 | `pcb-pour`, `pcb_pour_planes.js`, `audit_pcb_rules.js` |
| **制造 DFM 与工艺** | 最小线宽 / 钻孔 / 孔环 / 阻焊桥 / 丝印 | 线宽 `>= 0.127 mm`、孔 `>= 0.15 mm`、绿油桥 `>= 0.10 mm`、丝印 `>= 0.15/1.0 mm` | 任一项低于 JLCPCB 工艺下限或 Gerber 缺层 | `gerber_dfm_audit.py`, `annular-calc`, `sm-bridge`, `silk-dfm` |
| **ECO 改版约束守卫** | 锁定器件位移 / `Unique ID` / 网表保真 | 位移 `<= 0.05 mm`、旋转 `0°`、`Unique ID` 变更 `= 0`、锁定网络引脚损失 `= 0` | 越权移动锁定器件/板框/层叠或破坏 `Unique ID` | `lock_diff_guard.py`, `eco_planner.py`, `run_gate.py --mode eco` |
| **交付完整性与自检** | 工程评分 / 发布包哈希 / 回归测试 | 综合分 `>= 95/100 (A+)`、SHA-256 `100%` 匹配、`doctor --strict` 0 错 0 警 | 哈希篡改、缺件、存在隐私泄露或任一自测失败 | `project_audit.py`, `release_pack.py`, `skill_doctor.py` |

---

## Installation

### Antigravity (Global Auto-Discovery)
```bash
git clone https://github.com/Reagan17-hub/doraemon.git ~/.gemini/config/skills/eda-concept-to-fab
```

### Windows PowerShell
```powershell
git clone https://github.com/Reagan17-hub/doraemon.git "$env:USERPROFILE\.gemini\config\skills\eda-concept-to-fab"
```

### Claude Code / Codex / Cursor
Clone into your agent's skills directory (e.g. `~/.claude/skills/eda-concept-to-fab` or `.agents/skills/eda-concept-to-fab`). Keep the full tree, including `scripts/eda_support/`, `resources/` and `examples/`. The Python tools need only the standard library. Run the EDA bridges with `python scripts/eda_skill.py invoke run` so the required helpers are loaded. Pre-packaged release archives with SHA-256 checksums are also published under [GitHub Releases](https://github.com/Reagan17-hub/doraemon/releases).

---

## Requirements

- **Python 3.10+** (100% Python standard library — zero `pip install` needed)
- **JLCEDA Pro / EasyEDA Pro Desktop Client** with `lceda-pro` / `easyeda-pro` CLI enabled (for live EDA execution)
- Optional: **Node.js** (used by `self_test.py` to syntax-check `scripts/eda/*.js` via `node --check`)

---

## Verification

Run the built-in self-test harness (runs completely offline in ~3 seconds; pass `--online` to also verify live JLCPCB SMT API lookups):

```bash
python scripts/self_test.py
python scripts/self_test.py --online
```

---

## License

[MIT](./LICENSE)
