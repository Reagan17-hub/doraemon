# 草案试修与复验

适用于 `pipeline` 生成的草案目录。只有单个网表、布局或生产 ZIP 时，按 [SKILL.md](../SKILL.md) 使用对应的单项命令。下面从技能目录运行，替换实际路径，每次换一个未使用的输出目录。

外壳改版用[机械核对与试修](./17-board-fit.md)的 `trial-draft --fit fit.json`。先恢复丢失的文件或图页，再从恢复好的候选导出目标。机械试修保留原电路，除明确指定的接口和避让位号外，其余器件固定。

## 先核对交来的版本

准备与他人分享新草案时，生成命令加 `pipeline` 的 `--portable` 选项。它让 `PIPELINE_SUMMARY.md` 中的 PowerShell 示例使用相对路径。试修副本默认使用相对路径。发送前仍要检查规格、固件、测试记录等项目内容的分享范围。

```sh
python scripts/eda_skill.py draft-check --draft draft --diagnose --json
```

- 诊断只读文件。`missing`、`changed`、`added` 列出文件差异。需要完整清单时加 `--require-manifest`。输入有差异时 `ok=false`，退出码为 1。此时仍可查看 `recovery`，判断哪些问题可以在副本中修复。
- 网表、BOM 和图页齐备时，用 `coverage --draft draft --json` 核对需求。`pinIssues` 列出能唯一定位的端点、图页、预期网络和实际网络。规格规则只能用于诊断，先从原始文件或已确认的引脚资料核实接线。
- 若对方另行提供 `draft_manifest.json` 的 SHA-256，给 `draft-check` 或 `trial-draft` 加 `--expected-sha256 摘要`，每次使用对应版本的值。清单与文件放在一起只能检查一致性。不要拿刚计算的摘要充当事先确认过的版本。
- 旧稿只有 `connectivity_review.json` 时，去掉 `--require-manifest` 可核对已记录的子集。`inventory=legacy` 表示仅部分可追溯。两份记录都没有时，先找原始规格、图页、设计锁和验收条件。只做审查时到这里停止。

## 恢复有原始记录的断线和缺页

查看 `recovery.pins` 的 `sheet`、`endpoint`、`actual` 和 `net`。例如 `P2_plan.json` 的 `U3-1` 目前未接，故障前接在 `I2C1_SDA`。先核实这次确实要恢复该连接，按下表选择操作。示例中的位号和图页名均应换成实际值。

| `recovery.status` | 处理方式 |
| --- | --- |
| `intact` | 图页与原记录相符。若缺少导出或有布局冲突，转到下节。 |
| `ready` | 可以重现原页每个字节和原网表。对现存页还要证明变化仅为删除接线。用 `--restore-pins` 指定 `restorePins` 里的端点，缺失整页用 `--restore-pages` 指定 `restorePages` 中的文件名。 |
| `review` | 图页可能含有其他编辑。先核实这些改动以及实际符号几何。确认保留当前图页后，给 `--restore-pins` 加 `--use-sheets --parts-geom parts_geom.json`。工具从历史接线生成补线方案，回放原理图试修，要求整份网表与原记录吻合。 |
| `blocked` | 先查 `blockers`。改接、额外接线、设计锁、禁止连接、规格变化或原始证据不足都会阻止自动还原。另行确认实际改版，保留原验收条件。 |

```sh
python scripts/eda_skill.py trial-draft --draft draft --restore-pins U3-1 --out-dir repair-pins --json
python scripts/eda_skill.py trial-draft --draft draft --restore-pages P2_plan.json --out-dir repair-page --json
```

- 断线与缺页并存时可同时传两组参数。给出的集合必须和待恢复项完全一致。若授权范围只覆盖一部分，列出差异并停止。两种恢复默认禁止移动器件，允许修复布局时另加 `--only R1` 等。
- 有原始手工页备份时，给诊断和试修都加 `--reference backup`，目录结构应为 `backup/sch_plans/P2_plan.json`。仅使用摘要与原记录相符的图页。未给备份时，工具尝试用原规格和已记录的符号资料复现原页。重现失败时不会用近似模板填补缺页。
- `--restore-pages` 仅用于**缺失**的整页。现有图页即使损坏也要保留。如果确定是增加新端点，使用下节的 `--connections`，另开一次试修。
- 确认 `verified.originalNetlistMatched`。`exactSheets` 统计按原摘要复原的图页，`restoredEndpoints` 包含恢复的整页上的端点。查看 `changes.html` 对照试修前、故障前记录和保留结果。恢复历史记录不能证明原设计本身接线正确。

## 在原目录外试修

先确认 `design_spec.json`、`sch_plans/*_plan.json` 和 `pcb_placement_plan.json` 属于同一修订版。保留原工程。下面两条命令按授权范围选一条。

```sh
python scripts/eda_skill.py trial-draft --draft draft --no-move --out-dir repair --json
python scripts/eda_skill.py trial-draft --draft draft --only R1 C1 --max-move-mm 4 --out-dir repair-layout --json
```

| 具体情况 | 处理方法 |
| --- | --- |
| 网表或 BOM 丢失、与图页不同 | 先从可编辑页重编，核对原记录摘要。无法验证时先查阅原理图和修订记录。仅当确认以当前规格和页为准时，加 `--use-sheets`。缺少原有图页时恢复源文件再试。 |
| 需要补接已确认的网络端点 | 加 `--connections additions.json --parts-geom parts_geom.json`。草案自带已核实的符号几何时可省略后者。按[原理图试修](10-rebuild.md)核实物理引脚、页名和网络。不要猜测端点。 |
| 允许修复重叠、越界或安装孔冲突 | 用 `--only` 限定位号，同面搜索，默认半径 10 mm，间距 0.6 mm。普通试修省略移动选项时会尝试移动需要调整的未锁定器件。恢复断线或缺页时默认 `--no-move`，仍会检查布局。 |
| 希望恢复原坐标 | 有可信的原预览时，优先尝试恢复涉及冲突的允许位号。只有布局文件与原 SHA-256 完全相同且位移、设计锁和复验通过，才记录 `placement.restoredFromPreview`。否则按限定半径寻找可用位置。 |
| 需要增补约束 | 加 `--lock design_lock.json`、`--require-net GND:8 3V3:5` 等。保留原有设计锁和符号几何。缺少已记录的约束时补回同一版本。重复网络使用最高的引脚数要求。 |
| 需要更严格的验收 | 试修要求需求核对与连通性同时通过。`--strict-warnings` 还会阻断连通性警告。`--require-handoff` 还要求离线交接无待核实项，无需合并手工文件。新稿继承原来的数量和严格检查设置，旧稿应补入已知门槛。 |

工具从副本独立重建，再从磁盘复读，核对原理图、网表、BOM、SPICE、预览、布局和交付文件。原件在此期间发生变化时重新选择输出目录，按当前版本重跑。

## 读结果并决定是否采用

打开试修目录里的 `changes.html`。自动化读取 `trial.json` 的 `decision`、`reason`、`verified`、`manualReview` 和顶层 `handoffPassed`。输入路径无效、输出目录不安全时只返回命令错误。

| 结果 | 下一步 |
| --- | --- |
| `keep`，退出码 0 | 只取用 `candidate/`，先看 `candidate/hardware_portal.html`。核对移动位号和端点。`inventoryUpgraded` 表示还为旧版补建了完整清单。 |
| `unchanged`，退出码 0 | 原稿已通过本次复验，无需新副本。仍要检查待核实项。 |
| `discard`，退出码非零 | 没有候选可用。按失败阶段核对源文件、锁定项或验收门槛，修正后再试。 |

`keep` 时，工具将识别到的手工固件和有改动的 `bench_test_log.csv` 单独存入 `preserved/`，记录每份文件的 SHA-256。文件可能含有私有代码或实测数据。传递前核对范围，合并后重新编译和验证。工具不会执行这些文件。受管清单不含测试日志、自定义文件、构建缓存和在线库存结果。额外保存的源文件范围见 [user_files](../scripts/draft_support/manual_files.py)，其余自定义文件从原工程取用。

只有手工改动时，`trial-draft --no-move` 也能给出 `manualOnly=true` 的副本，设计文件无需改动。`--require-handoff` 会阻断仍需核对手工文件的交接。直接使用 `pipeline --from-draft` 时，原始手工文件仍在原工程，`localManualFiles` 列出本次检测到的项目。要交付另存的副本时使用试修命令。核对测量值见[实测与复测](./15-bench.md)。

## 收件时独立复验

有独立保存的 `trial.json` 摘要时加 `--expected-trial-sha256 摘要`，候选 `draft_manifest.json` 的摘要用 `--expected-sha256 摘要`。这两个选项对应不同文件。收到的清单本身不能证明来源。按手头文件选一条命令。

```sh
python scripts/eda_skill.py draft-check --trial repair --original draft --json
python scripts/eda_skill.py draft-check --trial repair --recheck --json
python scripts/eda_skill.py draft-check --draft repair/candidate --recheck --json
```

- `--original` 指向**当时用于试修的受损原稿**。工具核对源文件与手工文件，按原范围重放补线、图页恢复和器件移动。核对 `recheck.originalCompared=true`。手写补线方案按报告里的有序端点重放，原 JSON 的空格与缩进不在复验范围内。
- 没有受损原稿时，`--recheck` 会在临时目录重建收到的候选，核对可编辑源文件、网表、BOM、SPICE、图页预览、布局和交接文件。收到完整试修目录时还会检查报告和单独保存的文件。此时无法证明原稿与候选之间的完整改动范围。
- 省略上述两个选项时默认只查文件一致性。选择复验后分别看 `integrityPassed`、`recheck.ok` 和 `recheck.handoffPassed`。`--require-handoff` 会启用复验，并在仍有待核实项或手工文件时返回非零。`recheck.wouldChange` 提示仍需修复的文件。复验不执行收到的固件，不评估 HTML 内容安全性。

若试修时用过 `--reference backup` 并通过 `--use-sheets` 保留了图页上的其他编辑，重放时也要提供 `--original draft --reference backup`。程序只读取原记录指定且摘要匹配的备份页。整页精确恢复时，可直接用候选页重放。

后续改版从 `pipeline --from-draft repair/candidate --out-dir revised` 继续。`pendingManualFiles` 随候选和后续重建保留。旧版试修可能只在父目录的 `trial.json` 记录另存的手工文件，优先核对完整试修目录。参阅[评审记录与交接](./14-design-review.md)处理手工文件和版本确认。

报告中分别说明修复了什么、哪些检查通过、还需谁确认什么。`keep` 允许保留有待核实项的草案。即使 `handoffPassed=true`，也要在真实 EDA 工程中检查封装、实际走线、DRC、飞线和投板资料。
