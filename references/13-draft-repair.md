# 草案试修与复验

适用于 `pipeline` 生成的草案目录。只有单个网表、布局或生产 ZIP 时，按 [SKILL.md](../SKILL.md) 使用对应的单项命令。下面从技能目录运行，替换实际路径，每次换一个未使用的输出目录。

## 先核对交来的版本

准备与他人分享新草案时，生成命令加 `pipeline` 的 `--portable` 选项。它让 `PIPELINE_SUMMARY.md` 中的 PowerShell 示例使用相对路径。试修副本默认使用相对路径。发送前仍要检查规格、固件、测试记录等项目内容的分享范围。

```sh
python scripts/eda_skill.py draft-check --draft draft --require-manifest --json
python scripts/eda_skill.py coverage --draft draft --json
```

- `draft-check` 只读文件。`missing`、`changed`、`added` 分别列出缺失、变化、新增的受管文件。`fullInventory` 指已有完整清单，查看 `ok` 才能判断是否一致。`coverage` 还会从当前规格、可编辑页、布局和导出文件复查设计。
- 若对方另行提供 `draft_manifest.json` 的 SHA-256，给 `draft-check` 或 `trial-draft` 加 `--expected-sha256 摘要`，每次使用对应版本的值。清单与文件放在一起只能检查一致性。不要拿刚计算的摘要充当事先确认过的版本。
- 旧稿只有 `connectivity_review.json` 时，去掉 `--require-manifest` 可核对已记录的子集。`inventory=legacy` 表示仅部分可追溯。两份记录都没有时，先找原始规格、图页、设计锁和验收条件。只做审查时到这里停止。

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
| 允许修复重叠、越界或安装孔冲突 | 用 `--only` 限定位号，同面搜索，默认半径 10 mm，间距 0.6 mm。不传 `--only` 和 `--no-move` 会尝试移动所有需要调整的未锁定器件。`--no-move` 仍检查布局。 |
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

`keep` 时，工具将识别到的手工固件和有改动的 `bench_test_log.csv` 单独存入 `preserved/`，记录每份文件的 SHA-256。文件可能含有私有代码或实测数据。传递前核对范围，合并后重新编译和验证。工具不会执行这些文件。受管清单不含测试日志、自定义文件、构建缓存和在线库存结果。额外保存的源文件范围见 [user_files](../scripts/draft_trial.py)，其余自定义文件从原工程取用。

如果收到完整的 `keep` 目录，同时复核报告、手工文件和候选。将首次核对时的 `trialSha256` 另行保存，收件时用 `--expected-trial-sha256 摘要` 验证 `trial.json`。只收到 `candidate/` 时，用 `draft-check --draft repair/candidate --require-manifest` 加事先保存的候选 `--expected-sha256`。后续改版从 `pipeline --from-draft repair/candidate --out-dir revised` 继续。

```sh
python scripts/eda_skill.py draft-check --trial repair --json
python scripts/eda_skill.py coverage --draft repair/candidate --json
```

报告中分别说明修复了什么、哪些检查通过、还需谁确认什么。`keep` 允许保留有待核实项的草案。即使 `handoffPassed=true`，也要在真实 EDA 工程中检查封装、实际走线、DRC、飞线和投板资料。
