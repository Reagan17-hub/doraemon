# 差分对布线与双线联动试修

先确认哪两个网络配成一对、哪四个引脚是两端，再谈等长。已经有多版时用 `compare`，有原生文件且确需改线时用 `run`。前者推荐现存方案，后者在临时副本改线、保存、重开，复验通过才交付副本。

[离线看案例](#离线看案例) · [在工程中使用](#在工程中使用) · [如何填写限制](#如何填写限制) · [实画数据与取舍](#实画数据与取舍) · [从空板复画](#从空板复画)

## 离线看案例

从 Skill 根目录运行，输出使用新文件名。输入是嘉立创 EDA 专业版 4.1.126 保存并重开的真实板图快照。同名 `.layers.zip` 只收录顶层、底层、板框和镀通孔钻孔。层文件保留原始字节，快照同时记录原归档和精简包的校验值。不可拿来下单。

```powershell
$p = "examples/pairlab"
python scripts/eda_skill.py pair-trial list --snapshot "$p/wide.json" --net "$p/PairLab.net"
python scripts/eda_skill.py pair-trial compare --snapshot "$p/stagger.json" --gerber "$p/stagger.layers.zip" --candidate "$p/auto1.json" "$p/auto1.layers.zip" --candidate "$p/joined.json" "$p/joined.layers.zip" --net "$p/PairLab.net" --policy "$p/policy.json" --out-html pairs.html
python scripts/eda_skill.py pair-trial plan --snapshot "$p/wide.json" --gerber "$p/wide.layers.zip" --net "$p/PairLab.net" --policy "$p/policy.json" --out-html launches.html
python scripts/eda_skill.py pair-trial compare --snapshot "$p/nearLong.json" --gerber "$p/nearLong.layers.zip" --candidate "$p/nearShort.json" "$p/nearShort.layers.zip" --candidate "$p/nearSplit.json" "$p/nearSplit.layers.zip" --net "$p/PairLab.net" --policy "$p/watch.json" --out-html neighbours.html
```

1. 打开 `pairs.html`，先看终点，再定位最大差。`stagger` 的两根线各绕一次，绕行位置错开。到终点差为零，中途最多差 0.73647 mm。切换右侧的 `auto1` 和 `joined`，看哪一版同时满足间距与长度要求。
2. 打开 `launches.html`，放大起点。`pair-00` 和 `pair-01` 在焊盘内就转弯。`pair-05` 和 `pair-06` 直出过长。预筛 7 版，有 3 版合格，最多试修前两版。
3. 打开 `neighbours.html`，放大紫色并行段。`nearLong` 和 `nearShort` 总长和最近距离相同。切换 `nearSplit`，查看两段各自合格、合计超限的坐标。此例只改变 A，B 和地铜固定。

## 在工程中使用

先保存并关闭本地文件工程，使用完整的 `.eprj3` 目录和独立导出的原理图 Protel2 网表。按[嘉立创网络面板](https://prodocs.lceda.cn/cn/pcb/side-panel-left-net/index.html)确认[差分对](https://prodocs.lceda.cn/cn/pcb/route-differential-pair-routing/)名称及正负端。不从 `_P`、`_N` 后缀猜连接。检查驱动端、接收端和元件朝向。两条路径的起点应在同一侧。

```powershell
python scripts/eda_skill.py pair-trial capture --project Board/Board.eprj3 --net approved.net --reference GND --out-dir captured
python scripts/eda_skill.py pair-trial list --snapshot captured/baseline.json --net approved.net --json
python scripts/eda_skill.py pair-trial check --snapshot captured/baseline.json --gerber captured/baseline.zip --net approved.net --policy my-pair.json --out-html before.html
python scripts/eda_skill.py pair-trial plan --snapshot captured/baseline.json --gerber captured/baseline.zip --net approved.net --policy my-pair.json --out-json plan.json --out-html preview.html
python scripts/eda_skill.py pair-trial run --project Board/Board.eprj3 --net approved.net --policy my-pair.json --out-dir trial
python scripts/eda_skill.py pair-trial verify --dir trial --project Board/Board.eprj3 --net approved.net --policy my-pair.json
python scripts/eda_skill.py pair-trial report --dir trial --out-html replay.html
```

- `list` 只清点声明、引脚、线宽、图层、锁和过孔。`capture` 另从关闭的源工程复制后采集同次快照、铜区和制造层，不改板。`check` 不通过时看 `blocked` 再决定是否 `plan`。不要为了消警自行放宽限值。
- `compare` 要求同一板、同一网表、相同规则、位置、过孔、非目标走线和参考铜。每版使用不同的快照文件名，重复传 `--candidate 快照 制造层`，最多 16 版。先排除不合格项，再依次比较沿途差、终点差、较大的单根窗外累计、较长的单根长度。各项越小越优，按 0.000001 mm 排序，同分保留输入顺序。`recommend` 不会写回。
- `run` 先查原件指纹。原版已达标就返回 `unchanged`。需要试修时，按较大的单根窗外累计从小到大、最小邻线边距从大到小选出至多两版。从原件分别复制，核对两网原铜线、极性和锁，一次编辑两根，重铺、查 DRC 和飞线。保存后**关闭重开**，再核网表、原生图元、实际走线、底层铜与钻孔。重算结果必须匹配预案。
- `keep` 选预筛顺序中首个通过重开的副本。`trial/trial.json` 的 `selectedProject` 是相对路径。整目录另复制后再编辑，不要改证据包。`reject` 表示无合格候选，`stop` 表示证据或适用条件不足。两种情况都保留原件。
- `verify` 在离线环境重建预案、结果和 HTML。附上外部 `--project`、`--net`、`--policy` 才能确认与指定原件和输入文件逐字节一致。`report` 复核后导出网页，导出成功不代表选中了副本。退出码 0 表示命令达成目的，1 表示检查未通过或未选中，2 表示输入或运行受阻。`plan` 成功时仍需查看 `shortlist` 和 `stop`。

## 如何填写限制

复制[基础策略](../examples/pairlab/policy.json)并按项目重填。所有长度单位均为 **mm**。下面是教学几何条件，没有针对某一种接口或具体层叠认证。需要阻抗、时延、串扰或眼图时，另核板厂实际层叠、铜厚、材料、连接器和端接，再仿真或实测。

| 字段 | 何时挡住候选 |
| --- | --- |
| `pair`、`positive`、`negative`、`reference` | 例为 `PAIR_A`、`J1.2/J2.2`、`J1.3/J2.3`、`GND`。原生配对、网表或焊盘对不一致就停。方向由填写的端点顺序决定 |
| `widthMm`、`gapMm`、`gapToleranceMm` | 线宽不符、任意两段最近铜边距小于下限，或找不到符合间距的同向并行段。边距为中心距扣除两线各半宽。此例 0.254 ± 0.0254，目标中心距 0.508 |
| `maxLengthMm`、`maxSkewMm`、`maxLocalMm` | 分别限制单根总长、终点差、两根线在同一 X 或 Y 截面处的最大累计线长差。对每根取全部折点的投影并集，在相邻截面间线性插值。回折、零进度或两端不齐无法建立共同坐标时标为未判定，绝不填 0 |
| `maxRunMm`、`maxTotalMm`、`maxInteriorMm` | 逐根限制间距窗外的最长连续、累计、中部最长。将另一根线上同向平行且边距合格的有限线段投影到本线，取并集后求补集。两端也计入前两项。中部只看不接触任一端点的独立区间 |
| `minOtherGapMm` | 独立检查到其他顶层直线的最近铜边距。相交或重合也会被拦下。焊盘、禁布与其他对象继续由原生 DRC 和人工复核 |
| 可选 `parallelWatch` | 见[邻线策略](../examples/pairlab/watch.json)。`withinMm` 内的同层平行走线按本线和邻网分组，正反方向都计。先合并重叠投影，再限制同一邻网 `maxRunMm` 和 `maxTotalMm`。不计斜交和其他层，未配置时不判此项 |
| `marginMm`、`terminalMm` | 按[地铜投影](./25-reference-planes.md)检查线宽及两侧余量。只有触及通孔端点的完整区间且未超限才可单列。远离端点的缺口必须复查。这项不豁免差分间距或邻线长度 |
| `launchMm`、可选 `straightExit` | 不超过 16 个正的直出长度。`[]` 仅复核。设 `true` 时从每个焊盘实际端点起沿轴量到首弯，合并共线分段，须越过焊盘沿轴的半尺寸并计入端点偏移。已有走线和预案同样检查 |

仅适用[支持的双层参考面](./25-reference-planes.md)，要求原生 DRC 通过且总数为零、飞线为零。每网两焊盘、顶层 1 至 256 条直线、整条路径无过孔、分支、回路、自由焊盘或目标网铺铜。试修还需两端对齐、间隔大于目标中心距、同宽且未锁定，不处理等长组、焊盘对组。当前只尝试两端对称的 45° 收拢，不绕障、不挪器件、不换层。串联器件、多点总线、跨层或需要保留特殊蛇形补偿时，回原生工具逐段确认。

## 实画数据与取舍

同一工程的各份副本复用 4 个三针排针，12 脚、5 网，板框 40.64 × 25.4 mm。顶层布线，底层 GND。对照通道 B 全程锁定，底层 4 个地焊盘逐一核对四条热焊盘辐条。以下各版均保存重开，原生 DRC 和飞线均为 0。长度单位 mm，表中数值仅为显示而取整。

| 快照 | P / N 长度 | 终点差 | 沿途最大差 | 最小对内边距 | 复核结果 |
| --- | --- | --- | --- | --- | --- |
| `wide` | 34.290 / 34.290 | 0 | 0 | 2.286 | 两线平直，整段不在配对间距窗内 |
| `stagger` | 35.868 / 35.868 | 0 | 0.73647 | 0.254 | 绕行位置不同。只看终点会漏掉中段不对称 |
| `skew` | 35.342 / 35.132 | 0.21042 | 0.21042 | 0.254 | 仅 P 绕行，终点也超限 |
| `slot` | 35.342 / 35.342 | 0 | 0 | 0.254 | 最长连续 2.75042 小于 2.9，累计 8.16410 超过 5.8，中部也超限 |
| `auto0` | 35.174 / 35.174 | 0 | 0 | 0.15200 | 原生速度优先，间距不足 |
| `auto1` | 35.171 / 35.171 | 0 | 0.13835 | 0.16002 | 原生布通优先，首弯、间距和沿途差需复查 |
| `fast10` | 34.324 / 34.290 | 0.03402 | 未判定 | 2.28599 | 极速作业完成，存在小回折，不能可靠沿途比较 |
| `tight` | 35.132 / 35.132 | 0 | 0 | 0.254 | 对照版直出 1.270，单根窗外累计 5.41368 |
| `joined` | 35.132 / 35.132 | 0 | 0 | 0.254 | `wide` 的试修副本，单根增加 0.84168，窗外累计降至 4.90568 |
| `tuned` | 35.132 / 35.132 | 0 | 0 | 0.25400 | `auto1` 的试修副本，保留真实端点，沿途差降至 0 |

**哪些条件能改选**　从同一份 `wide` 出发，其他字段保持不变。`terminalMm` 为 1.50 时选 `pair-02`，直出 1.016，正线端点地铜边缘不足的连续区间约 1.47843。限值收紧至 1.46，改选 `pair-03`，直出 1.143，该区间约 1.45411。收紧至 1.40 无合格候选，返回 `reject`。把已选副本再次作为输入，返回 `unchanged`。这些结论都在客户端副本上执行并离线复验过。

### 最近距离一样时再看并行长度

为隔离邻线因素，另用 `watch.json`。下探的 A 通道比直线通道长，转折附近有约 0.419 的对内窗外段，**原策略会拦下四版**。实验单独将单根总长、中段窗外和窗外累计上限设为 45、0.45、7.5。只比较这个实验中开启与关闭 `parallelWatch` 的变化。请勿把放宽后的条件回填到原任务。

| 版本 | 每根长度 | A_N 到 B_P 最近距 | 边距 ≤ 0.40 的平行段 | 连续 ≤ 2.5，累计 ≤ 3.0 |
| --- | --- | --- | --- | --- |
| `nearShort` | 43.54850 | 0.254 | 2.032 | 通过，原生 `run` 返回 `unchanged` |
| `nearLong` | 43.54850 | 0.254 | 6.858 | 连续及累计均超限 |
| `nearSplit` | 44.07455 | 0.254 | 2.159 + 2.159 | 仅累计超限 |
| `nearFar` | 42.91724 | 1.016 | 0 | 拉开距离的对照 |

`nearLong` 和 `nearShort` 在关闭邻线检查时其余排序项持平，先输入的 `nearLong` 保留。加入邻线检查后选 `nearShort`。在 `nearLong` 的独立副本实际试修，`pair-02` 和 `pair-03` 都通过，选前者。每根缩至 35.13168，最近邻线距升至 8.382，观察范围内的并行段为零。另用[独立测试](../tests/test_pair_artwork.py)直接按顶层 Gerber 指令复算了四版水平段与 B 通道，无需快照。

终端输出把对内边距与邻线边距分开。以 `nearFar` 为例，0.24889 是 A_P 与 A_N 的最近边距。开启观察后，A_N 的最近邻线为 B_P，边距 1.01600。“观察范围内无并行段”表示在指定距离内未找到同层平行线段，不排除斜交、焊盘和跨层耦合。

## 从空板复画

**只在独立的本地教学副本中执行。** 建图、建板框和放置都会写入并保存。`dryRun` 只控制最后的布线脚本。新建 `PairLab`，只保留一个空白 P1 和一块关联空 PCB。检查会话的完整工程路径，尤其是打开过多个同名副本时。不能只靠工程名识别。

以下在同一个 PowerShell 窗口从 Skill 根目录分步执行。按[嘉立创实作指南](./23-jlceda-layout.md)选定会话并设置 `$sid`。失败时停下并检查副本和回执，避免重复写入。[只读绑定脚本](../examples/pairlab/bind.js)在写入前检查活动页和工程内容，给输入加上本次工程 ID，PCB 另加板页 UUID。原始模板不带这些 ID，勿直接送给写入脚本。

### 1. 建图并逐脚核对

确认选中空白 P1。解析[原理图计划](../examples/pairlab/P1-plan.json)的 [C49257 三针排针](https://www.lcsc.com/product-detail/C49257.html)。输出在 `$proof` 指向的新目录内。

```powershell
$p = "examples/pairlab"
$proof = (New-Item -ItemType Directory -Path "pairlab-$([guid]::NewGuid().ToString('N'))" -ErrorAction Stop).FullName
function Invoke-PairLabStep {
    if ([string]::IsNullOrWhiteSpace($sid)) { throw "Select the teaching session" }
    python scripts/eda_skill.py invoke run --session $sid @args
    if ($LASTEXITCODE -ne 0) { throw "Stop and inspect this copy" }
}
Invoke-PairLabStep --script "$p/bind.js" --config-var __PAIRLAB_INPUT__ --config-file "$p/P1-plan.json" --save-value "$proof/page.json"
Invoke-PairLabStep --script scripts/eda/build_sch_sheet.js --config-var __SCH_PLAN__ --config-file "$proof/page.json" --timeout 120 --save-value "$proof/built.json"
Invoke-PairLabStep --script scripts/eda/verify_sch_grid.js --save-value "$proof/grid.json"
Invoke-PairLabStep --script scripts/eda/audit_sch_aesthetics.js --save-value "$proof/view.json"
Invoke-PairLabStep --script scripts/eda/export_sch_audit.js --config-var __SCH_CFG__ --config-file "$p/sheet-export.json" --unpack-to "$proof/schematic" --save-evidence "$proof/sch.json"
```

确认放置 4 个器件、12 个引脚，原理图 DRC、离格引脚及排版问题均为零。将导出的网表与[预期端点](../examples/pairlab/PairLab.net)逐脚核对。J1/J2 为 A，J3/J4 为 B。各排针从 1 脚起依次为 GND、P、N，1 脚朝上。J1.2 与 J2.2 同属 A_P，J1.3 与 J2.3 同属 A_N。

### 2. 更新、建板框并放置

在客户端更新到关联空 PCB，预览应只导入 J1 至 J4。激活这块板再运行下列命令。定位坐标用 mm，教学脚本内部用 mil。

```powershell
Invoke-PairLabStep --script "$p/bind.js" --config-var __PAIRLAB_INPUT__ --config-file "$p/outline.json" --save-value "$proof/board.json"
Invoke-PairLabStep --script scripts/eda/create_pcb_outline.js --config-var __BOARD_SPEC__ --config-file "$proof/board.json" --save-value "$proof/outline-result.json"
Invoke-PairLabStep --script "$p/bind.js" --config-var __PAIRLAB_INPUT__ --config-file "$p/placement.json" --save-value "$proof/parts.json"
Invoke-PairLabStep --script scripts/eda/apply_pcb_placement.js --config-var __PCB_PLACE__ --config-file "$proof/parts.json" --save-value "$proof/placed.json"
```

核对双层板框为 40.64 × 25.4 mm，四个器件均锁定在顶层，270° 等价于读回的 −90°。此处应为 7 条飞线。**保存并关闭这份已放置、未布线的工程，再按方案整目录复制。** 各版从同一份放置结果出发，不反复导入。重新导入可能改变图元标识，影响同板对比。

### 3. 在独立副本上预览、布线和重开

重新核对副本路径和 `$sid`，激活 PCB，勿沿用原工程 ID。[教学脚本](../examples/pairlab/pairlab.js)默认预览。可选 `wide`、`tight`、`skew`、`slot`、`stagger`、`nearLong`、`nearShort`、`nearSplit`、`nearFar`。下方按 `nearLong` 核对。

```powershell
$trial = (New-Item -ItemType Directory -Path "trial-$([guid]::NewGuid().ToString('N'))" -ErrorAction Stop).FullName
@{ action="apply"; sample="nearLong"; dryRun=$true } | ConvertTo-Json | Set-Content -Encoding ascii "$trial/preview-input.json"
Invoke-PairLabStep --script "$p/pairlab.js" --config-var __PAIRLAB__ --config-file "$trial/preview-input.json" --save-value "$trial/preview.json"
```

检查预览的工程 ID 和 PCB UUID 与目标一致。确认 12 个焊盘、28 条走线、17 个文字标记。切换变体时根据预览另核线段数。执行后要求 `saved`、`complete` 均为真，DRC 与飞线均为零。关闭后用 `capture` 独立采集。

```powershell
$v = Get-Content -Raw -Encoding UTF8 "$trial/preview.json" | ConvertFrom-Json
if (!$v.ok -or !$v.preview -or $v.sample -ne "nearLong" -or $v.padCount -ne 12 -or $v.segments -ne 28 -or $v.markings -ne 17) { throw "Check the teaching copy" }
@{ action="apply"; sample=$v.sample; dryRun=$false; projectId=$v.projectId; pcbUuid=$v.pcbUuid } | ConvertTo-Json | Set-Content -Encoding ascii "$trial/apply-input.json"
Invoke-PairLabStep --script "$p/pairlab.js" --config-var __PAIRLAB__ --config-file "$trial/apply-input.json" --save-value "$trial/routed.json"
```

复现原生自动布线时另复制第 2 步的工程，改用 `action=prepare` 并省略 `sample`，仍先预览、核对 ID 再显式传 `dryRun=false`。该模式只完成 B 和地铜，预期 10 条锁线、A 尚有 2 条飞线，不能交付。用[原生布线记录](./23-jlceda-layout.md)中的参数分别试画，每份工程只试一个条件。
