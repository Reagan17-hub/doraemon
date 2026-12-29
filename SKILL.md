---
name: eda-concept-to-fab
description: >-
  嘉立创 EDA 专业版 / EasyEDA Pro 电路板设计、审查与改版。从中英文需求生成原理图、PCB 和固件草案，
  支持 AI 画板、自动布线、多版比较、四层板换层回流过孔检查与试移、源端串阻试位、支线与连续窄段测量、局部改宽、IPC-D-356A 核对、去耦电容摆位与供电回流复验、丝印避让、重开丢线定位、差分对沿途线长差、焊盘路径测量、局部缩线和参考面缺口检测，核对板框、安装孔和接口，按设计锁在副本试修并复验。用于恢复断线、缺页、网表和 BOM，执行 ECO，
  核对评审依据、板号、实测与复测，离线重建 handoff.json，审查 Gerber 和贴片交付包。
  支持蓝桥杯嵌入式真题、跨卷解题技巧、CT117E / CT117E-M4 引脚核对、STM32 竞赛固件调试与边界复验。
  Use for EasyEDA Pro / JLCEDA Pro board design, AI PCB layout comparison, four-layer return vias, series resistor placement, stubs, width excursions, bypass capacitor placement, supply and return routing, mechanical fit, repair trials, bench logs, design handoffs and manufacturing ZIP review.
---

# 电路板设计、复验与交付

先确定本次交付物、输入文件及版本。沿用用户的语言、工程约束和输出格式。按需读取下面的参考文件。仅当缺失的信息会改变电路、机械尺寸、锁定范围或交付结果时再询问。

## 按任务选择入口

使用 Python 3.10+。下文的命令从技能根目录运行。在用户工程中执行时，将 `scripts/eda_skill.py` 和 JS 路径替换为技能目录下的绝对路径，数据路径相对工程解析。引号包住含空格的路径。

- **蓝桥杯嵌入式 / Lanqiao**　讲知识点或解陌生题时，从[关键技巧](./references/21-lanqiao-techniques.md)按现象选方法，或运行 `python scripts/eda_skill.py lanqiao --tips 长按`。先指出题目中改变写法的词，再给最小实现和一组能区分对错的输入与预期。换卷重读等号、触发时机和生效条件。查指定真题用[选卷与复验](./references/18-lanqiao.md)，上板按[板型和跳线](./references/19-ct117e.md)与[实作排障](./references/20-stm32-lab.md)核对。已有板卡练习仅在明确要求新板时进入制板流程。

- **AI 画板、自动布线或比较 PCB / Layout candidates**　从[公开方法与判断依据](./references/22-ai-pcb.md)提取功能块、关键焊盘、回流和不可变项。已有板先在同源副本试画，按[嘉立创实作与选版](./references/23-jlceda-layout.md)用 `layout-compare capture` 采集原生证据。有快照就直接 `layout-compare compare`，优先带原理图网表 `--net` 筛除失败版，再按用户优先级逐项比较。未提供网表时明确只核对了快照之间的连接。给出改善、代价和什么条件会改选。仅凭报告不回写工程。
- **四层板、换层回流过孔 / Return vias**　按[ViaLab 实画与复验](./references/30-return-vias.md)确认层序、两侧参考网与信号起止脚。用 `return-via capture` 在副本采集重开证据，`audit` 逐孔对照两层实际铜、钻孔及 IPC。即使 DRC 和飞线均为零，也要报告未覆盖换层点、中心距与缺失接触的层号。只移动获准的独立地孔，先 `plan` 再 `trial`，重开复查。用 `return-via lab --html vias.html` 离线重放五版。示例距离只适用于该试验，几何通过不代表信号完整性或 EMC 合格。
- **源端串阻、支线、窄段与 IPC**　按[SeriesLab 实画与复验](./references/28-series-trials.md)确认驱动方向。`series-trial path` 逐脚量主路与分支，`--window` 查连续和累计越界，`--ipc` 核对实际导出的铜线。多条路径用 `screen` 查同一版能否全部符合。只允许串阻平移时用 `compare`。需要移串阻或单独加宽时先 `plan`，再按允许范围在独立副本 `run`。重开核网表、线宽、邻线、地铜和出图，交付 `verify` 通过的副本。不要从几何改善推断阻抗或波形。
- **去耦摆位、供电和回流 / Bypass capacitors**　按[LoopLab 实画与复验](./references/27-bypass-trials.md)先对独立网表，点名芯片供电脚、电容两脚和芯片地脚。用 `bypass-trial plan` 比较焊盘净距和两段实际路径，只在已确认的范围 `run`。重开后核对地铜、邻线和丝印，以 `verify` 的决定交付。没有明确回流线时报告未知。需要重做教学板时可从空白文件工程副本 `demo`。
- **保存后少线、丝印压框或字太小**　用 `layout-compare reopen` 核对保存前与重开后两份快照，按网络和坐标定位缺段。用 `bypass-trial legend` 查顶层文字与阻焊开窗、图形间距。横排单连通字形可加 `--print-profile` 量出图字高和笔画，参照[丢线与丝印反例](./references/27-bypass-trials.md)修正后再导出。
- **同版两次出图**　嘉立创专业版 4.1.126 可用 `gerber-diff --jlceda-reexport` [逐层核对实际指令](./references/27-bypass-trials.md)。保留两份原始摘要，快照始终绑定同次归档。
- **差分对、对内等长或邻线并行 / Differential pairs**　按[双线联动试修](./references/26-pair-trials.md)用 `pair-trial list` 核对原生配对、极性和独立网表，再看终点差、沿途累计线长差、间距窗外段及参考地。检查邻线时指定 `parallelWatch`，分别看连续长度和累计长度。只在支持的副本同步试修两线，保存重开后再选。阻抗、串扰及实际时延需另验。
- **单段绕线、串阻路径或 xNet 线长 / Trace trials**　按[走线试修与复验](./references/24-trace-trials.md)用 `trace-trial scan` 找绕行，`measure` 量指定焊盘之间的直线段路径和换层，`plan` 标出预期交叉点。只在需要改板且端点与保护范围明确时，用 `run` 对已关闭的文件工程逐份试修，带独立网表。按 `verify` 的结果交付通过的副本和取舍。铜面回流、电气性能另查。
- **信号跨缝、参考面覆盖或等长移线 / Reference planes**　按[地铜筛查与等长试修](./references/25-reference-planes.md)用 `plane-trial capture` 从已关闭的嘉立创工程副本取得配对快照和 Gerber。已有配对文件时用 `scan` 找坐标，把同一段上的多对告警合并，单列端点和未判定项。用 `plan` 比较折点。需要改板时只对符合条件的两端网 `run`，重开后 `verify`。共用支路逐对核对，不为消警加长电源线。
- **从想法到方案 / New board**　`python scripts/eda_skill.py pipeline --concept "双层板，USB-C 仅供电，STM32F103 温湿度计，带外接 OLED" --out-dir draft`。多行需求用 `--concept-file requirements.txt`，已有规格用 `--spec design_spec.json`。先核对原话中的必需项、排除项、数量和尺寸，再核对引脚与预算。需要可编辑工程或生产文件时，继续按[从需求到制板](./references/07-creation-and-fab.md)执行。
- **板框、安装孔和接口 / Board fit**　`python scripts/eda_skill.py fit --draft draft --json` 只读核对。打开 `mechanical_fit.html` 测距、打印或导出机械目标。按[机械核对与试修](./references/17-board-fit.md)处理单位、坐标、缺项和改版。外壳高度另用 `pcb-mech`。
- **已有工程改版 / ECO**　先保存基线，按[改版与复验](./references/08-eco-verification.md)评估影响。比对原理图 Unique ID、锁定网络原有引脚、机械位置、铜层及成本变化。若要变更锁定项，按用户已授权的范围记录具体例外。
- **审查或对比文件 / Focused review**　直接执行下表中的单项命令。用导出文件即可完成的任务可离线处理。只做审查时报告发现和证据，用户要求修复时进入下方试修流程。
- **设计评审 / Review checklist**　打开草案内的 `design_review_checklist.html`。按[评审记录与交接](./references/14-design-review.md)核对本版待确认项、依据和评审人。新概念已指定硬件版本时加 `--rev "Rev B"`，已有规格沿用 `project.revision`，未知时留空。
- **项目交接 / Design handoff**　按[工程交接与收件重建](./references/16-handoff.md)用 `python scripts/eda_skill.py handoff --draft draft --out-dir send --json` 核对工程。收到 `handoff.json` 时用 `handoff --verify handoff.json --out-dir received --json`，有独立摘要加 `--expected-sha256`。只核对时省略 `--out-dir`。允许设计通过后继续协作时加 `--require-handoff`，同时报告 `strictPassed` 和 `strictFailures`。要求设计、评审依据和实物声明都通过才保留时用 `--strict`。
- **实测记录 / Bench results**　按[实测与复测](./references/15-bench.md)运行 `python scripts/eda_skill.py bench-check --draft draft --record initial.json --json`。多块板用 `--records records --expected-serials B01 B02` 替换 `--record initial.json`。要求实物测量时加 `--require-measured`。核实来源声明、板号、异常和缺项。只需空表时打开 `draft/bench_workbench.html`。不得代填读数、判定或确认来源。
- **核对已放器件、立创封装和多层板**　按[多层工程复核](./references/29-multilayer-delivery.md)用 `eprj3 inspect --file board.eprj3 --placements --json` 对照原理图、PCB 实例与嵌入焊盘。商城订货号和原厂封装图另查。按实际层序核相邻地铜、钻孔子集与 USB 正反插路径。
- **贴片交付或收件复核**　要发厂时用 `trial-release`，已收到 ZIP 时用 `release verify`。按[贴片交付与验包](./references/12-release.md)区分整包一致、审核文件匹配、包内复验和实际投板条件。裸板只查 Gerber 时走单项检查。
- **术语、计算或工具检索**　`python scripts/eda_skill.py find "LDO发烫"` 按中英文症状检索。用 `list` 查看当前命令，`命令名 --help` 查询参数。查找底层脚本、模板或示例时查阅[工具索引](./references/09-tool-index.md)或[命令示例](./references/00-command-cheatsheet.md)。

每个版本使用独立目录。生成后先对照用户原话和 `design_spec.json`，列出漏识别的需求和默认假设。再读 `REQUIREMENTS_REVIEW.md`、`CONNECTIVITY_REVIEW.md` 和 `PIPELINE_SUMMARY.md`，或打开 `hardware_portal.html`。根据[需求核对与修复](./references/11-requirements.md)区分缺少器件、引脚接错、缺少依据和文件版本不一致。

自动验收用 `pipeline --require-coverage` 同时要求需求、文件一致性与连通性通过。只验连通性用 `--require-connectivity`。`--strict-warnings` 额外阻断连通性警告。交接前用 `--require-handoff` 同时要求上述检查通过且总线、固件和 EMC 检查无待确认项。分别说明草案生成、连通性、需求核对与离线交接结果。把 `reviewItems` 和 `assumptions` 逐项交代清楚。

投板前逐项核对 `SCH_PINOUT_AUDIT.md` 中的 `REVIEW` 和 `UNVERIFIED`。主控电源或地线缺失、保护芯片只接一脚等问题需要核对真实符号与数据手册。仅凭草案完整度分数或网表检查通过，不能推断这些接线已验证。

区分 USB 供电和数据通信。用户明确说“USB-C 仅供电”时不分配数据线。需要 USB 数据时用 `--parts-geom parts_geom.json` 传入实际符号引脚，核对 D+、D− 两组触点。资料不全时保留未解决项，禁止为消除警告擅自更改接口需求。

### 单项命令

在下表命令前加 `python scripts/eda_skill.py`。用实际文件名替换示例，先旧版后新版。

| 目标 | 命令与输入 |
| --- | --- |
| 检查电源预算、供电树与上电时序 | `suite --profile power --spec design_spec.json --json` |
| 审查多页原理图计划 | `suite --profile sch --plans P1.json P2.json --json` |
| 查看工程目录或归档 | `eprj3 inspect --file board.eprj3 --json` |
| 核对 BOM 的料号、数量、替换与增删位号 | `bom-diff diff --before old.csv --after new.csv --out-md BOM_DIFF.md --json` |
| 对比贴片位置、角度和翻面 | `eco-diff --before-pnp old.csv --after-pnp new.csv --out-html placement.html --json` |
| 检查 Protel 网表、拓扑与测试接口 | `gate --net board.net --write-report connectivity.md --json` |
| 定位草案缺页、断线或混版 | `draft-check --draft draft --diagnose --json`。对照 `recovery.pins` 中的原记录与当前接线。文件有差异时退出码为 1 |
| 在临时目录复验收到的草案或试修目录 | `draft-check --trial repair --recheck --json`。有故障原稿时加 `--original draft` 重放。只收到候选时改用 `--draft repair/candidate --recheck` |
| 复查草案中的需求、引脚、网表、BOM、机械锁、线束和固件 | `coverage --draft draft --json` |
| 核对从评审页导出的记录 | `review-ui --draft draft --record review.json --json`。查看 `remaining` 和 `missingNotes`，要求评完用 `--require-complete`，还需逐项填写依据用 `--require-evidence` |
| 检查原理图中芯片供电缺口、极性和引脚范围 | `gate --plans P1_plan.json P2_plan.json --strict-warnings --json` |
| 检查 PCB 快照是否违反设计锁 | `lock-check --lock design_lock.json --snapshot pcb_snapshot.json --json` |
| 对比 Gerber 铜层、板框及钻孔 | `gerber-diff --before V1.zip --after V2.zip --out-html gerber.html --json` |
| 核对收到的贴片包并离线复验 | `release verify --archive release.zip --recheck --json` |
| 对比两个带审核记录的贴片包，逐位号列出换料、翻面和移位 | `release compare --before old.zip --after new.zip --json` |

输入解析失败时指出文件、位号、行号或字段，核实导出格式后重跑。比较前确认产品版本、装配变体、坐标原点、板面和单位。逐项说明差异，区分预期改动、越界变更与证据缺口。

## 副本试修 / Trial repairs

先用原文件复现故障并保存失败项、锁定项和校验参数。每次试修使用独立目录，原件留作基线。仅允许原样重打包时，给 `trial-release` 同时加 `--baseline old.zip --require-same`。优先使用以下可复验命令。

- **机械改版**　先用 `fit --draft draft --target fit.json --json` 比对原稿。按明确要求运行 `trial-draft --draft draft --fit fit.json --out-dir trial-fit --json`。用 `--move-port J1` 列明获准移动的接口，`--only C9` 单列可避让器件。核对 `fit.verifiedDxf`、`fit.movedPorts`、`fit.portSpans` 和 `placement.moves`，用 `draft-check --trial trial-fit --original draft` 重放。新修订需重新评审和测量。
- **草案断线或图页丢失**　先读[草案试修与复验](./references/13-draft-repair.md)，运行上述 `--diagnose`。`recovery.status=ready` 且缺失项在授权范围内时，按实际清单运行 `python scripts/eda_skill.py trial-draft --draft draft --restore-pins U3-1 --out-dir repair --json`。整页丢失时用 `--restore-pages P2_plan.json`。默认禁止移位。`review` 时先核实其他编辑和符号引脚，`blocked` 时先解决阻断原因。禁止为消除差异直接用模板覆盖用户图页。
- **草案导出损坏或有多处问题**　运行 `python scripts/eda_skill.py trial-draft --draft draft --out-dir repair --no-move --json` 恢复网表、BOM 和交付文件。允许移动指定器件时用 `--only R1 C1` 替换 `--no-move`。打开 `repair/changes.html`，只采纳 `keep` 的 `candidate/`。报告 `pendingManualFiles` 和 `handoffPassed`。未经实际核对和用户确认，禁止代填 `--manual-reviewed`。
- **生成文件过期或缺失**　若 `coverage` 列出 `mismatchedDeliverables`，运行 `python scripts/eda_skill.py trial-handoff --draft draft --out-dir trial-delivery --json`。仅在 `keep` 时查看 `changes.html` 和 `candidate/hardware_portal.html`。用 `draft-check --trial trial-delivery --original draft` 重放。核对 `preserved/` 内的实测表和用户代码，合并后重新验证。见[交接复验说明](./references/11-requirements.md)。
- **有初测和复测记录**　运行 `python scripts/eda_skill.py trial-retest --draft draft --baseline initial.json --record retest.json --out-dir comparison --json`。限定范围时加 `--only T06 T09`，用实际编号。要求完整通过用 `--require-complete`，要求实物测量用 `--require-measured`。收件时用 `--verify comparison` 替换 `--out-dir comparison`。按 `decision` 决定能否保留 `candidate.json`，分别报告改善项和整板 `complete`，保留原件。
- **贴片包损坏或需要重新生成**　确认板名、修订号、层数与装配变体。运行 `python scripts/eda_skill.py trial-release --name board --rev V1 --layers 4 --gerber V1_Gerber.zip --bom V1_BOM.csv --pnp V1_PickAndPlace.csv --out-dir trial-fab --json`。有原始导出 JSON 时优先用 `--fab-bundle fab_bundle.json` 替代三份文件，保留 DRC 和飞线记录。补齐已有的网表、快照和设计锁。修复同版旧包时加 `--baseline old.zip`，只在 `keep` 时取用 `candidate/release.zip`。说明警告、跳过项和投板前待确认事项。
- **可编辑原理图页**　有流水线草案且须保留修改时优先使用 `trial-schematic`。用已核实的物理引脚编号和符号几何在副本补线，重编译后逐端点对比。具体命令、拒绝条件与重建方法见[原理图试修与重建](./references/10-rebuild.md)。
- **网表端点**　用原理图或已核实的引脚表生成 `additions.json`，例如 `{"SDA":["J1-3"]}`。运行 `python scripts/eda_skill.py trial-netlist --net board.net --connections additions.json --out-dir trial-net`。保留基线的 `--require-net` 要求。对照网表、ERC 和 DFT 前后结果，核对新增端点。`--strict-warnings` 将警告也计为阻断项。通过后得到 `candidate.net`。
- **布局冲突**　运行 `python scripts/eda_skill.py trial-placement --plan pcb_placement_plan.json --out-dir trial-pcb`。有设计锁、网表或限定范围时分别加 `--lock design_lock.json`、`--net pre_eda.net`、`--only R1 C1`。检查同层包围盒重叠、越界及安装孔禁布区，移动允许调整的未锁定器件。通过后得到可编辑的 `candidate.json`。

布局试修以 0.5 mm 步长在同一板面搜索，默认移动半径 10 mm，矩形间距 0.6 mm。可按工程要求设置 `--max-move-mm` 与 `--clearance-mm`。基线合格时返回 `unchanged`。有改动时核对 `changes.html` 和 `trial.json` 中的位号、位移、机械锁和新增风险。该检查使用计划中的矩形尺寸，精确封装、走线、铜皮与电气规则需在 EDA 工程中复验。

读取各自的 `trial.json`，说明基线问题、实际改动、复验结果及取舍。`trial-draft` 已重建，收到结果时有独立的 `trial.json` 摘要就用 `--expected-trial-sha256 摘要`。检查 `recheck.originalCompared` 和 `recheck.handoffPassed`。单独试修原理图或布局后，用 `pipeline --from-draft draft --schematic-trial trial-sch --parts-geom parts_geom.json --placement-trial trial-pcb --out-dir revised` 重建，省略未采用的试修参数。核对 `rebuild.json` 和连通性报告。后续从 `--from-draft revised` 继续，单独用 `--spec` 会重新套用模板。

针对其他问题，在独立工程副本做最小改动，重新导出受影响文件，用相同规则复验目标和相关检查。仅在原问题解决、无新增失败和意外变化时保留候选。失败则保留诊断，丢弃本次生成的候选。如需交付原理图或 PCB，将通过的改动应用到可编辑工程副本并重新导出复验。

## 桌面操作与交付

1. **连接与会话**　访问工程前运行 `python scripts/eda_skill.py invoke preflight --save-evidence evidence/preflight.json --json`，核对 `connected`、模式和会话。通过已安装客户端的 `--help` 与 `invoke doc` 确认 API。仅关闭本次创建的 CLI 会话，使用 `session close --session ID --destroy`。保留用户会话。客户端离线时先处理可用文件。
2. **故障恢复**　核对退出码、顶层 `ok`、`value` 内的执行结果和文件内容。写操作超时后先回读状态，避免重复放置、布线或导入。参考[客户端故障处理](./references/06-troubleshooting-and-recovery.md)。
3. **交付证据**　`gate` 根据实际输入选择检查，核对 `gatesExecuted` 和 `gatesSkipped`，逐项检查跳过原因。报告已检范围、未验证项、关键差异和交付位置。可编辑工程还需核验实际 DRC、PCB 飞线和逐页渲染图。生产交付还需核查 Gerber、BOM、贴片坐标及制造约束。仅在用户要求时提供订单链接，按明确授权打开或下单。
