# 嘉立创 EDA 实画、采集与选版

适用于已有工程、AI 画板候选、局部重布和复现 PulseLab 样板。先读与当前任务相符的小节。设计判断和工具来源见[AI 画板方法](./22-ai-pcb.md)。命令从 Skill 根目录运行，Python 3.10+。离线比较不需要 EDA 或网络。

## 1. 有快照，直接选版

用仓库内真实导出的 A、B、C 和独立的原理图端点表重放。每次使用新的报告文件名。下列命令为单行，PowerShell 和常用 shell 均可执行。

```sh
python scripts/eda_skill.py layout-compare compare --baseline examples/pulselab/A-auto-far.json --candidate examples/pulselab/B-auto-near.json examples/pulselab/C-critical.json --policy examples/pulselab/policy.json --net examples/pulselab/PulseLab.net --out-html compare.html --out-json compare.json
```

打开 `compare.html`，切换两侧文件、指标和铜层。默认突出显示排名影响最大的网络，交换两侧后差值方向也随之改变。图按焊盘中心和直线段简化绘制，检查铺铜、丝印、异形板框时回到原生视图。JSON 的 `selectedFile` 和每行 `sha256` 共同标识候选，`delta` 始终相对基线，`selected` 从 0 开始。

| 文件与唯一试验变量 | U1.8 到 C3.1 中心距 | TIME | DRV | V3V3 | 全板直线 | 过孔 | 原策略 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| A · 远置 C3，原生自动走线 | 10.123 | 10.314 | 2.886 | 38.592 | 131.889 | 0 | 旁路距离超限 |
| B · C3 靠近，原生自动走线 | 1.652 | 16.011 | 10.175 | 23.087 | 122.939 | 1 | 合格 |
| C · 沿用 B 位置，规划关键线和回流 | 1.652 | 10.312 | 2.886 | 31.953 | 71.158 | 5 | 保留副本 |

距离和长度单位均为 mm。三版原生 PCB DRC 均通过、飞线均为 0、底层均铺 GND。C 相对 B 的 TIME 缩短约 35.6%，DRV 缩短约 71.6%，但电源线增加 8.867 mm，多 4 个过孔。C 的地线经孔进入地铜，统计不计入铜面内路径和孔深。总直线缩短不能推导出相同比例的回路、电阻、成本或噪声改善。

**只改偏好**　将[原策略](../examples/pulselab/policy.json)另存为 `vias-first.json`。保留过孔上限 5，只把 `minimize` 改为 `["vias", "length:TIME", "length:DRV", "total"]`。用该策略和新输出文件名重跑。B 与 C 都合格，B 以 1 孔优先于 5 孔的 C。即使 A 没有过孔，也过不了 2 mm 的门槛。改变排序只会改变报告中的推荐，继续编辑时打开对应的工程副本。

**只改硬条件**　从原策略重新另存为 `tight.json`，只将 `max.vias` 从 5 改成 1，替换上条命令中的策略与输出文件名。原始数据不变，B 胜出。再把上限改为 0，A 仍然超过 2 mm，三版全部淘汰。不得为得到推荐而自动放宽约束。

- 退出 0 时，`keep` 选中候选，`unchanged` 保留基线。退出 1 的 `reject` 表示没有合格版，仍可查看报告。退出 2 表示输入、几何、策略或输出路径有问题，先处理错误。比较工具不会回写 EDA。
- 用 `--net` 指定同一修订原理图的 Protel 2.0 网表。本例的 [PulseLab.net](../examples/pulselab/PulseLab.net) 仅保留网络与引脚，已对照实际导出。省略时只能比较快照之间的连接，必须标注原理图未独立核对。
- 没有干净的原始方案时也可把可读的已布线版本当基线。它仍接受相同的硬条件检查。缺原始证据时重新采集。不要改 UUID、删告警、给漏线填 0，或把不同工程、原料变更、重新生成的原理图混入同一组。

## 2. 自己的板如何设条件

按[输入要求](./22-ai-pcb.md)先登记限制。用板号、修订、变体命名快照。比较**同一已布线 PCB 的工程副本**，先固定布线前的母本再分支，逐份核对 PCB UUID、原理图和规则。

| [policy.json](../examples/pulselab/policy.json) 字段 | 解释 |
| --- | --- |
| `allowMove` | 仅允许列出的未锁定位号平移。其余器件位置、锁、朝向、板面、器件身份、焊盘相对位置、形状、孔与网络保持。基线已锁的直线和过孔必须保留 |
| `plane` | 可选，指定一层和一个网络。本例 `layer=2` 指 Bottom，要求该层存在同网实心铺铜，禁止其他网络的走线。不同层叠先用原生层 ID 核对。仍要目检开窗、窄颈、孤岛和返回路径 |
| `minWidthMm` | 指定各网全部直线段的最小线宽，缺少被检查的线段不能算合格 |
| `max` | `span:U1.8/C3.1` 限中心距，`length:网络` 限整网直线长度，`total` 限全板直线总长，`vias` 限过孔总数。硬上限按显示取整前的几何值检查，等于上限可通过。请勿把表格显示值直接当作精确上限 |
| `path:` 与 `hops:` | 可放入 `max` 或 `minimize`，如 `path:U1.8/C3.1` 和 `hops:U1.8/C3.1`。沿同网直线段量最短路径与换层次数。见[串阻分段、不可测路径和 B、D、E 比较](./24-trace-trials.md) |
| `minimize` | 必填。对合格者按数组顺序逐项比小，显示到 0.001 mm 的长度相同才比较下一项。完全相同按输入顺序保留，基线优先 |

先检查同板标识、板框、层叠、规则、铺铜、自由焊盘、网络和器件不变量，再检查 DRC、飞线、铺铜填充及策略。已知不合格的版列出原因。缺少必要的测量、版本标记、可识别焊盘或规则，遇到重复脚号、未支持的铜弧线或区域几何等情况，停止自动排名，在原生工具复核。比较只反映所采集字段。锁文件中的额外限制另用 [ECO 检查](./08-eco-verification.md)。

要处理一条具体绕线时先用 [trace-trial](./24-trace-trials.md)。同一份 B 版不移 C3 就能把旁路支路缩短约一半。已识别但无法沿显式直线段还原的路径会在该版显示缺少数据，其他证据完整的版仍可比较。

## 3. 在嘉立创里做可比的副本

本例实测 Windows 嘉立创 EDA 专业版 4.1.126。用已安装版本的 `lceda-pro --help` 和 `lceda-pro doc api` 核对接口。带 `@eda-invoke` 的脚本通过 `invoke run` 注入共用函数，直接传原始 JS 会缺少上下文。EasyEDA Pro 可用对应客户端的 CLI。

1. 先保存并关闭待复制的工程，或用客户端另存。按[官方 CLI 文档](https://prodocs.lceda.cn/cn/api/guide/cli.html)，文件式工程的 `.eprj3` 是索引。复制整个目录，保留 `sch/`、`pcb/`、`panel/` 及相关配置，再打开副本。工作中的目录会同步，避免在编辑器外改写活动工程。不要对已有项目运行初始化模板。
2. 用下列只读命令核对工程。PowerShell 中把 `$sid` 换成预检得到的目标会话 ID，不能凭第一个窗口判断。CLI 会话可能先于工程树就绪。下方脚本等待当前工程加载，读取期间切换工程或活动标签页会导致本次清点失败。遇到超时先确认工程加载完成，再重新读取。核对工程名、当前页、PCB 名称和 UUID。只有自己新建的临时 CLI 会话才可清理。
3. 保留设计锁。用[交叉选择](https://prodocs.lceda.cn/cn/schematic/design-cross-probe/)从接口到源端核对脚号，按[设计规则](https://prodocs.lceda.cn/cn/pcb/design-design-rule/index.html)检查区域和层级覆盖。先固定连接器、安装孔、禁布区和必须保留的铜线。试验前写清本轮只改什么。
4. 确认已有正确板框，才在副本上试[自动布局](https://prodocs.lceda.cn/cn/pcb/layout-auto-layout/)或手动定位。预览版自动布局会实际移动器件，缺板框时还可能建框。布线时先处理定时、旁路、回流等关键路径，其余交给[自动布线](https://prodocs.lceda.cn/cn/pcb/route-auto-routing/index.html)。用 `pcb_autoroute_clean.js` 时先传 `{"targetLayers":2,"routeLayers":[1,2],"dryRun":true}` 检查范围，换成实际层数。指定 `nets` 或 `ignoreNets` 可限定网络。确认后将 `dryRun` 改为 `false`。原生模式保留已有铜线，不会替你新建电源面。局部任务完成还要看 `complete`、剩余飞线与 DRC。不要默认降层或清空内层。
5. 在客户端重建铜区，执行全板检查，不能只看实时提示。核对[DRC](https://prodocs.lceda.cn/cn/pcb/design-check-drc/)，保存并重开，激活对应 PCB 标签。运行 `capture`，输入本次工程 ID 和 PCB UUID。每份副本重新查工程 ID，同一 PCB 的 UUID 应保持。先存基线，再存候选，每份用新文件名。离线比较按第 1 节执行。

```powershell
python scripts/eda_skill.py eprj3 inspect --file "副本/项目.eprj3" --json
python scripts/eda_skill.py invoke preflight --json
python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/eprj3_project_bootstrap.js --save-value live.json
$live = Get-Content -Raw -Encoding UTF8 live.json | ConvertFrom-Json
python scripts/eda_skill.py layout-compare capture --session $sid --project-id $live.project.uuid --pcb-uuid $live.activeDocumentUuid --out baseline.json
```

也可先运行 `python scripts/eda_skill.py live-run --stage pcb --layers 2 --dry-run --json` 查看编排，将层数换为目标板实际值。`--dry-run` 不接触客户端。执行时选好工程副本和 PCB 标签，改传 `--session $sid --evidence-dir evidence`。原生预检确认没有飞线时跳过布线，继续规则审核、快照和导出。`--repair-pcb` 仅处理后续审核中可识别的失败项，原生布线本身失败会先停止。`--create-outline`、`--replace-outline`、`--pour-planes`、`--legacy-rebuild` 仅按已核定的需要分别启用。

最后一行前确认 `activeDocumentUuid` 是目标 `pcbDocuments` 条目。采集不切换标签、不保存、不修板。旧版单纯 `snapshot_pcb.js` 的库存快照缺少逐焊盘、规则和层叠证据，应在目标板上重新采集。

### 保存重开后少线，先找缺失的位置

[嘉立创 DRC 指南](https://prodocs.lceda.cn/cn/pcb/design-check-drc/)说明了连接性检查。在 4.1.126 的 LoopLab 文件工程中，同一组操作里同时创建直主干和中间支线，保存前 DRC 通过，重开后却有 4 条飞线。将主干手动拆成两段也复现了。先完成并保存主干，再用新的命令组接支线，重建地铜、保存、关闭、重开，两次均保留了 23 段走线。此结果限定在该版本和实测几何。

- 调用 `layout-compare capture` 各取一份保存前和重开后的快照，再用 `layout-compare reopen --before before.json --after after.json --net approved.net`。只在没有计划改动的两次读取之间使用。先看飞线、锁和网表，再按 `missing` 或 `added` 中的网络、层和坐标定位。线段合并与缺少一整段铜线要分开报告。快照比较无法自行证明曾关闭编辑器。
- 已有反例见[LoopLab 的重开记录](./27-bypass-trials.md)。生产文件按[嘉立创 Gerber 指南](https://prodocs.lceda.cn/cn/pcb/export-pcb-fabrication-file-gerber/)从同一版导出，保留顶层丝印与阻焊。文字压住封装轮廓时，即使 DRC 为零也先复查。`bypass-trial legend` 可以在离线出图上定位最接近的一对包围框。

### 布完后确认参考面

在嘉立创显示实际铺铜，确认层叠、屏蔽区、通孔避空与地网连接。若要核对顶层信号下方的地铜，用[配对导出与等长移线](./25-reference-planes.md)。`layout-compare capture` 留下的普通快照缺少同次导出的实际铜区与钻孔，不能直接拿来判定跨缝。两份候选长度相同也要检查避空位置，试修后关闭再开，重新核对制造层。

### 差分对与自动布线的实试记录

先在[网络面板](https://prodocs.lceda.cn/cn/pcb/side-panel-left-net/index.html)核对配对和极性，再按[双线试修](./26-pair-trials.md)采集。客户端的[差分对等长调节](https://prodocs.lceda.cn/cn/pcb/route-differential-pair-equal-length-tuning/index.html)可以同时增加两线长度，原有对内差可能保留。若只是一侧过短，先定位失配端。若两端等长而中间不同，查看同一截面的累计长度和回流，不能只往终点加线。

本机 4.1.126 在 PairLab 的 `prepare` 副本保留 B 通道 10 段锁线、两个原生配对和底层 GND，A 剩 2 条飞线。每次从同一份副本开始，只改变下列变量。结果与该版本、工程和参数有关。

- **常规**　`pcb_autoroute_clean.js` 的 `__ROUTE_CFG__` 用 `{"targetLayers":2,"routeLayers":[1],"nets":["A_P","A_N"],"optimization":0,"dryRun":true}`，再补本副本 `projectId` 和 `pcbUuid`。先预览，确认后显式设为 `false`。分别以 0 和 1 调用，重开后的最小对内边距约 0.152 和 0.160 mm。1 的终点差为零，沿途仍差 0.13835 mm。两种设置都未达到本例的间距要求。
- **极速**　实试直接把 2 交给常规 `autoRouting` 返回参数错误。常规桥接脚本现会在写入前拦下此值。确需极速时参照[作业 API](https://prodocs.lceda.cn/cn/api/reference/pro-api.pcb_document.startautorouting.html)和[引擎配置](https://prodocs.lceda.cn/cn/api/reference/pro-api.ipcb_autorouteengineconfig.html)。先激活本副本 PCB，核对本机 `doc api`。使用 `startAutoRouting`、`optimization:2` 和 `existingPrimitiveMode:"keep"`。该模式不使用常规顶层参数 `RoutingNets`、`ignoreNets`、`cornerStyle`、`layers`。仅用 `skipPairs` 排除配对时，两网仍可能按单端处理，需同时核对 `skipNets`。

本例的 `engineConfig` 如下。[差分对类](https://prodocs.lceda.cn/cn/api/reference/pro-api.ipcb_autoroutepairclass.html)的长度字段以 **mil** 填写。先核对本板的层、网名和已有铜，换板时不要照搬排除列表。

```json
{
  "layers": [{"id": 1, "dir": "H"}],
  "skipNets": ["GND", "B_P", "B_N"],
  "skipPairs": ["PAIR_B"],
  "pairClasses": [{"name": "LANE", "pairs": ["PAIR_A"], "layers": [1], "width": 10, "gap": 10, "guard": 8}]
}
```

按同一 `jobId` 查询 `getAutoJobStatus`，确认 `completed`、无错误且 `partial=false`。本板先用上述设置，再加入 `pair.maxTermDist=125`，第三次在第二次基础上加 `grid.pitch=2`。三次作业都完成，重铺、保存重开后飞线和 DRC 为零。前两次有小回折，第三次为直线，最近边距均约 2.286 mm。配置传入的 10 mil 不能替代实际走线测量。只有重开后通过独立网表、非目标铜和逐项条件的副本才进入评审。

另从第二次的输入各复制一份，每份只改一项。一份在 `engineConfig` 加 `"extraPairs":[{"name":"PAIR_A","p":"A_P","n":"A_N"}]`，另一份把 `pairClasses[0].pairs` 改成 `["A_P"]`，按正网名匹配。两份均完成，保存重开后飞线和 DRC 为零。逐条对比网络、图层、线宽、端点和锁，14 段与第二次完全一致。本例已经声明原生差分对，重复指定配对或换匹配名称均未缩小间距。该结论仅适用于这块板和这组参数。

## 4. 从空白工程复画 PulseLab

这是教学用的 3.3 V TLC555 脉冲源。以[TI TLC555 Rev. K 数据手册](https://www.ti.com/lit/ds/symlink/tlc555.pdf)第 6.3.2、7.3、7.4 节为依据。U1 为 [TLC555CDR](https://www.lcsc.com/product-detail/C6986.html)，J1 为[三针接口](https://www.lcsc.com/product-detail/C49257.html)。核实库版本、封装和引脚后再画。不要仅按“555”从其他型号套用参数。

| 网络 | 核实的功能和引脚 |
| --- | --- |
| V3V3、GND | J1.1 到 U1.8，U1.4 不用复位时上拉到电源，本例直连。J1.2 到 U1.1。C3 为 100 nF 陶瓷，C4 为 [1 µF 电解](https://www.lcsc.com/product-detail/C4747972.html)，并联靠近供电端。C4.1 接正，C4.2 接地 |
| DIS、TIME | R1 为 10 kΩ，从电源接 U1.7。R2 为 68 kΩ，从 U1.7 到 U1.2、U1.6 的公共节点。[C1 为 10 nF](https://www.lcsc.com/product-detail/C54119025.html)，接公共节点与地。保持短路径，不能把 C1 直接短到 U1.7 |
| CV | C2 为 10 nF，从 U1.5 到地。与定时电容数值相同，功能和选料各自核对 |
| DRV、FOUT | U1.3 经 R3 的 1 kΩ 到 J1.3，接高阻输入。DRV 是电阻前一段，评估整个输出还要看 FOUT 和负载 |

名义高电平时长为 `ln(2) × (R1 + R2) × C1`，低电平为 `ln(2) × R2 × C1`。约 0.541 ms 高、0.471 ms 低，约 988 Hz、53.4% 高电平占比。丝印 988 Hz 是计算目标。留出元件偏差与芯片阈值的影响。实际验证需先确认电源极性和导通，再用限流供电、示波器高阻输入测 J1.3 对 J1.2 的周期、占空比和电平，并在 U1 电源脚附近检查纹波。没有台架数据时保留“未实测”。

**怎样识别测量造成的假故障**　先核实通道为高阻。若误用 50 Ω 端接，R3 与负载将理想的 3.3 V 高电平分压到约 0.157 V。用高阻探头同时看 J1.3 与 C1.1，两通道参考 GND。按 [TI 第 15–16 页](https://www.ti.com/lit/ds/symlink/tlc555.pdf#page=15)的理想模型，稳态输出高时 TIME 约从 1.1 V 充到 2.2 V，输出低时放回，C2.1 约为 2.2 V。若芯片端振荡而 J1.3 幅度很小，先查端接、外部负载及 R3。

### 先画原理图

在**全新本地工程**保留一个空白 P1 页面和关联的空白 PCB。按上节核对会话和工程。用[原理图计划](../examples/pulselab/P1-plan.json)的 9 个 LCSC 编号解析实物符号与封装，缺项先补，不用相似料代替。下列命令里的 `$sid` 指向该练习工程。

```powershell
python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/build_sch_sheet.js --config-var __SCH_PLAN__ --config-file examples/pulselab/P1-plan.json --timeout 120 --save-evidence practice/build.json
python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/verify_sch_grid.js --save-value practice/grid.json
python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/audit_sch_aesthetics.js --save-value practice/view.json
@{prefix='PulseLab'; widthPx=1650} | ConvertTo-Json | Set-Content -Encoding UTF8 practice/audit-config.json
python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/export_sch_audit.js --config-var __SCH_CFG__ --config-file practice/audit-config.json --save-evidence practice/audit.json --unpack-to practice/sch
```

检查清单应有 9 个器件、25 个引脚、7 个网络。ERC/DRC、栅格、清单完整性、PNG 和网表分别核对。将导出的原理图网表逐网比对[预期端点](../examples/pulselab/PulseLab.net)。确认芯片 1 脚、J1 朝向和电解极性后，再通过客户端将此原理图更新到同板关联的空 PCB。核对导入预览只含这 9 个器件。实测用 `pcb_Document.importChanges(board.schematic.uuid,true)`，必须先确认关联关系和空板。普通 ECO 不可沿用空板导入假设。

### 再按计划放置、布线、复验

激活练习 PCB，确认板框为空。下面前两条命令写入副本。单位以文件名内字段为准，板框与[放置计划](../examples/pulselab/place-C.json)用 mm，[样板路径](../examples/pulselab/route-C.js)用 mil。练习板尺寸 25.4 × 17.78 mm，固定 J1，顶层放件，底层铺地。只在放置前使用新建板框命令。

```powershell
python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/create_pcb_outline.js --config-var __BOARD_SPEC__ --config-file examples/pulselab/outline.json --save-value practice/outline.json
python scripts/eda_skill.py invoke run --session $sid --script scripts/eda/apply_pcb_placement.js --config-var __PCB_PLACE__ --config-file examples/pulselab/place-C.json --save-value practice/placed.json
python scripts/eda_skill.py invoke run --session $sid --script examples/pulselab/route-C.js --save-value practice/preview.json
```

第三条只预览。核对文件中的 `projectId`、`pcbUuid`、25 脚、42 段指令和 5 孔，确认仍是空走线副本。脚本会检查板框、实际层、位号、锁、器件、焊盘网络及折点。放置结果不符时，回查封装版本、旋转和锚点，不要删检查或强行套坐标。确认后只在该练习副本执行下列命令。

```powershell
$p = Get-Content -Raw -Encoding UTF8 practice/preview.json | ConvertFrom-Json
@{action="apply"; projectId=$p.projectId; pcbUuid=$p.pcbUuid} | ConvertTo-Json | Set-Content -Encoding UTF8 practice/apply.json
python scripts/eda_skill.py invoke run --session $sid --script examples/pulselab/route-C.js --config-var __PULSELAB__ --config-file practice/apply.json --save-evidence practice/routed.json
python scripts/eda_skill.py layout-compare capture --session $sid --project-id $p.projectId --pcb-uuid $p.pcbUuid --out practice/result.json
```

新画板的文档 ID 由客户端产生，不会等于仓库示例。比较时给自己的板建同源副本。C 版的折点显式连接到实际焊盘中心。五条 GND 支路各落一个过孔，J1.2 是直接接地铜的通孔。客户端合并后实测 41 条铜线、5 孔、1 块已填充地铜，所有直线段合计 71.158 mm。对照网络、端点、位置和实际几何，不能仅按指令条数判断漏线。

### 在副本里排障

| 实画现象 | 处理与复验 |
| --- | --- |
| 供货号搜到却被判缺料 | 库返回的 `otherProperty["Supplier Part"]` 和画布器件的 `supplierId` 所在层次不同。用供应商料号绑定，再核对 MPN、符号、封装。多重命中先提示歧义 |
| 脚位错开半格 | 逆向从实际引脚到锚点计算奇偶格。例中 U1 的 Y 为 395，`odd5` 应保持 395。放下后用 `getGeometry` 核脚号和坐标，连线采用真实引脚。T 接点拆段 |
| 放到一半超时 | 只在尚无导线、旗标的单页副本续画。先新导出 manifest，核对页 UUID 和已有器件，给计划加入 `resumeFrom`，其中 `pageUuid` 取该页 UUID，`components` 取清单中该页的完整行。已有图框、文字另核对，防止重复。位号、UID、图元、器件、封装、位置或姿态不符就停。已开始布线时改用增量 ECO 或上一份完好副本 |
| 电容报 ATTRMATCHCODE | 本例 C2/C3 的 Name 变成厂商型号。核对[属性](https://prodocs.lceda.cn/cn/schematic/side-panel-right-property/)和库默认值。计划启用 `restoreValueNames`，仅在新放置且库默认按值显示时写入 `={Value}`，再读 Device、Footprint、Unique ID、Value 和料号。不要对刚放下的器件混用画布修改来覆盖源属性 |
| 图层列表已变，物理层叠仍未变 | 实测 4.1.126 在空板从 2 层改为 4 层后，图层列表先增加 15、16，物理 `getStackup()` 重开才更新。若返回 `reopenRequired`，先查 `saved`，只重开该副本并核对层序。确认无既有板框才继续。圆角矩形使用左上锚点，正高度延伸到较小 Y，导出 GKO 查四段圆弧 |
| 自动工具报告完成 | 同时查原生 `state`、失败项、总数和飞线分页。总数为零但违规明细非空时，保留冲突证据并重新检查。计算器未启用、结果缺页或总数变化均不能认定为 0。局部完成还需核全板 |
| DRC 为零，板子仍不好读 | 本例原始标号压在器件和焊盘附近。保留铜线，将位号移开，增加 3V3、GND、OUT 和板号。重看顶层实际方向、底层、丝印与阻焊，再复验 DRC 和网表 |
| 文件格式检查有警告 | 分别保留客户端格式检查、索引关联、DRC 和制造层检查。样板 P1 与空 Panel1 单文件校验各有一条默认画布伴随记录提示，单文件检查还可能无法独立解析跨文件引用。逐个复核关联，不擅自填造绑定 |

### 用制造文件解读差异

- 同为 0603、10 nF 的 C1 和 C2 在本例分别是 [C0G ±5%](https://www.lcsc.com/product-detail/C54119025.html) 和 [X7R ±10%](https://www.lcsc.com/product-detail/C57112.html)，料号 C54119025 与 C57112 不可合并。CSV 扩展名下实际用制表符，读表前先辨分隔符。C3、J1 的 270° 和 −90° 表示相同旋转，贴片机零角另核。
- 本例 IPC 的 U1 长圆焊盘写作 `X0224Y0544R000`。若将 54.4 mil 当成外形总长，就会误报。顶层铜 Gerber 的 O 光圈是 0.56840 × 1.95021 mm，锡膏和飞针记录也吻合。长边减去短边得到 1.38181 mm，与 54.4 mil 直段近似。本例仅说明应看实际光圈和方向，不能据此给其他导出器硬套换算公式。
- 过孔数可用于方案排序，孔径临界值要查相同版本的钻孔与铜层文件。B 重开后快照显示钻孔 12 mil、外径 24 mil，原生文件记录 12.01 和 24.0199 mil，对应钻孔文件 0.30505 mm 和顶层铜光圈 0.61011 mm。C 的钻孔文件则为 0.30480 mm。不能把显示值相同当作加工尺寸相同。区分普通通孔与过孔，合并钻孔总表和过孔子表前按坐标、孔径、镀孔类型去重。
- 复核地铜时看底层实际填充和钻孔叠加。此板扣除 8 个贯穿孔后，J1.2 经四根 0.254 mm 辐条连接到五个地过孔所在的地铜，J1.1、J1.3 各自隔离。5 µm 栅格、两次偏移所得几何连通一致。仍需排查最窄处、实物孔壁和电气表现。

最后按[制造与交付](./12-release.md)导出同一修订的原理图网表、PCB 网表、IPC-D-356A、Gerber、钻孔、BOM 和贴片坐标。对齐位号、封装、极性、网络和单位，另看铺铜、丝印、板框与孔。DRC 与脚本结果不足以证明工程可量产。
