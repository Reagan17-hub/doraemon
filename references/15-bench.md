# 实测、批次与复测

将本版设计、人工评审和每块板的记录一起移交时，使用[工程交接与收件重建](./16-handoff.md)。只核对实测或比较初测与复测时，按本页操作。

适用于 `pipeline` 生成的工程。命令从技能根目录执行。替换示例中的工程、文件名、板号和测试编号。数据应来自用户提供的记录或实际测量。没有读数时，交付待填表和缺项清单，不能把目标值、示例值或模型估计当成实测。

## 单板记录

1. 核对 `design_spec.json`、硬件修订版、`BRINGUP_TEST_PLAN.md` 和真实板号。计划给出的是草案范围，使用前要核实器件、工况和验收依据。用户只给了规格时，可用 `testplan --spec design_spec.json --out-md plan.md --out-csv empty.csv` 生成待填表。请另选空白文件名，已有实测内容受保护。
2. 打开 `draft/bench_workbench.html` 或工程首页的“实测工作台”。填写实物板号和记录人，由记录人选择数据来源。按阶段录入读数和人工结论。标记通过后若再改读数，须重新确认。筛选“异常”查失败与格式错误，筛选“待确认”查缺少判据的项目。打印包括全部测试项。
3. 点“暂存到本机”能在同一浏览器恢复对应设计和板号的进度，复测时也保留初测对照。浏览器可能禁用或清理本地存储。用“导出 JSON”独立归档，检查下载文件。导入、暂存或导出已填板号的记录后板号锁定。用“换板”开始空表。使用共用设备时，导出后按需点击“清除此板暂存”，其他板号不受影响。
4. 保留记录原件。不要改动已封存的候选工程或试修目录。单份 HTML 含录入内容，JSON 还含记录人。对外分享前检查范围。

```sh
python scripts/eda_skill.py bench-check --draft draft --record initial.json --expected-serials B01 --json
python scripts/eda_skill.py bench-check --draft draft --record initial.json --out-html review.html
python scripts/eda_skill.py bench-check --trial repair --out-html recovered.html --json
```

- `--draft` 需要本版完整清单。省略 `--record` 时读取草案的 `bench_test_log.csv`。旧版工程可用 `--out-html` 在草案外新建工作台。正式比较前应先用 `draft-check --draft draft --recheck` 核实工程。
- `--trial` 接受保留了完整清单的 `trial-draft` 或 `trial-handoff` 结果。程序先核对试修目录，再用候选计划读取 `preserved/bench_test_log.csv`。也可传入独立的 `--record`。如有独立摘要，传 `--expected-sha256` 核对候选的 `draft_manifest.json`，传 `--expected-trial-sha256` 核对 `trial.json`，传 `--expected-record-sha256` 核对实测文件。
- JSON 绑定项目、修订版、受检设计文件和测试计划。匹配表明其设计范围一致，无法单凭文件证明测量来源或操作者身份。即使项目名称和版本号相同，设计内容改变也需重新核对。
- 导入旧表时使用 UTF-8 编码，可带 BOM。支持逗号、分号、制表符和带引号的多行备注。保留 `testplan` 原有九列和每个测试项，允许调换行列顺序。填写 `Measured_Value`、`Pass_Fail` 和 `Technician_Notes`。目标、项目或单位不符时会拒绝导入。自定义表先保留原件，按真实项目逐一对应，不能猜填缺失数据。
- CSV 缺少设计摘要与板号，即使所有项目都通过也会显示 `scopeBound=false`。由记录人核对实际工程、修订版和板号后，在工作台确认来源并导出 JSON。未核对的 CSV 不参与批次或复测决策。

### 如何读结果

| 情况 | 读数示例与判定 |
| --- | --- |
| 电压和电流 | `3.3 V` 与 `3300 mV` 等值。电流支持 mA、A、uA 和 µA。纯数字沿用计划单位，使用小数点。错误的单位、公式、非有限值会被拒绝。 |
| 计数和功能 | 缺陷数、枚举设备数为非负整数。功能测试的读数填 `PASS` 或 `FAIL`，也接受“通过”或“失败”。单独填写人工结论不能替代读数。 |
| 人工判据 | 对目标为 `REVIEW` 的电阻和温度，记录实测值、实际判据与核对依据，再由记录人判定。模板中的原说明不能作为实测依据。 |
| I²C | 如 `3.31 V @ 0x3D 0x44`。确认没有应答时填 `3.31 V @ NONE`。少了应答为失败，多了地址或未提供扫描结果需确认。重复或超出 7 位的地址无效。具体预期地址以各总线本版计划为准。 |
| 标记与范围矛盾 | 即便人工选择通过，越界读数仍为 `FAIL`。读数格式错误或缺失时不能判为通过。人工失败不会被范围内的读数覆盖。 |

`rows` 列出逐项读数、判定和理由，`remaining` 是未通过的编号，`reviewItems` 可能还包含总线、来源或身份问题。退出码 0 默认允许 `OPEN` 和 `REVIEW`。有 `FAIL`、`INVALID` 或批次异常时返回 1。格式、摘要或文件访问错误通常返回 2。即使存在异常，能解析的记录也会生成指定的 `--out-html`。

要求完整记录时使用 `--require-complete`。只有绑定设计、填妥板号和记录人、逐项通过且无剩余核对事项时才会有 `complete=true`。这不清除设计交接中的 `pendingManualFiles`，也不能代替固件编译、实物测试或投板签核。

### 数据来源与验收

`origin` 有三种取值，`unknown` 为未声明，`simulated` 为模拟，`measured` 为记录人声明的实物测量。旧记录未填写来源时按未声明处理。不要根据文件名、备注或测量值自行推断来源。已经导出、暂存或导入的明确来源在工作台锁定。来源不同的初测和复测不能互相沿用，批次混入不同来源也会被阻断。

当用户要求核对实物测量结果时，给 `bench-check` 或 `trial-retest` 加 `--require-measured`。它包含 `--require-complete`，复测时还要求两份记录均声明实物测量。`complete=true` 可以出现在填完的模拟表中，仍要看 `ok`、`policyFailures` 或试修的 `decision`。即便来源声明通过，也应另外核对原始记录、板号、实际工况及人工判据。备注是否真实、是否足以支撑通过需要人工判断。

## 复测后是否保留

打开初测记录，点击“开始复测”下载初测 JSON 并锁定板号。只修改实际复测过的项目和依据，另行导出复测 JSON。有两份现成记录时直接比较。对用户指定的目标使用 `--only`。步骤编号随设计而变，先读本版 `rows`。

```sh
python scripts/eda_skill.py trial-retest --draft draft --baseline initial.json --record retest.json --expected-serial B01 --only T06 T09 --out-dir comparison --json
python scripts/eda_skill.py bench-check --draft draft --record comparison/candidate.json --expected-serials B01 --require-complete --json
```

- 使用新目录。可加 `--expected-baseline-sha256` 和 `--expected-record-sha256` 绑定两份输入。核对同一设计、相同实物板号和两次记录人。第二条命令只在 `keep` 后执行，用 `--expected-record-sha256` 加上独立保存的 `candidateSha256` 可再验副本。
- `keep` 要求至少一项从未通过变为通过，所有变更项复测通过，且未越过指定范围。原来失败的项目只改标签或换算等值单位不能证明改善。相同读数时需补充实际复测依据。程序在临时目录复制复测文件，重读并重算对比，核对原件和副本摘要后才发布 `candidate.json`。
- `unchanged` 表示测试项未变，沿用初测。`discard` 表示不采纳本次复测副本。两者都不发布候选。查看 `changes.html` 与 `trial.json` 中的前后读数、`resolved`、`failures` 和 `decision`。即使个别项改善，其他项退步时也要放弃。
- 默认允许尚未复测的项目原样保留，必须说明 `remaining` 与 `reviewItems`。要求整板全部通过时，**在试修命令上**加 `--require-complete`。仅通过限定的复测不代表整板核对完成。

### 收到复测副本和对比报告

```sh
python scripts/eda_skill.py trial-retest --draft draft --baseline initial.json --verify comparison --record retest.json --expected-serial B01 --only T06 T09 --require-complete --json
```

该命令只读收件，在临时目录重新计算。需要独立保存的初测原件和完整的 `comparison/` 目录。若还拿到复测原件，传入 `--record` 并核对 `recordCompared`，否则省略。已知指定板号时用 `--expected-serial`，避免两份记录都属于另一块板。若有独立保存的 `trial.json` 摘要，加 `--expected-trial-sha256`。收件内的摘要本身不能证明来源。

先看 `verified`。它要求按原条件重现 `keep`，并核对候选内容、测量摘要、报告中的每个结论和 `changes.html`。再看 `ok` 与 `decision`，它们还会考虑收件人本次指定的 `--only`、`--require-complete` 或 `--require-measured`。即使能重现原结果，超出当前授权范围也要放弃。失败时读 `failures`，命令不会删除或改写收到的文件。

## 多板核对

```sh
python scripts/eda_skill.py bench-check --draft draft --records selected --expected-serials B01 B02 B03 --out-html batch.html --require-complete --json
```

每块板复制一份已选定的 JSON 到专用目录，原件另存。也可显式列出 `--records B01.json B02.json B03.json`。目录只检查第一层 JSON 和 CSV。使用 `--expected-serials` 提供应交板号，省略时仅统计收到的记录。按区分大小写、去掉首尾空白后的板号比较。

`excluded` 列出未纳入的文件。重复板号的全部记录均排除，不能把同一块板的初测和复测当成两块。其他版本、缺板号、CSV、格式错误和清单外记录也会阻断批次通过。核对 `missingSerials`、`unexpectedSerials` 和 `duplicateSerials`。`hotspots` 先按异常板数，再按待确认板数排序。报告中点击板号可跳到具体读数、原因和记录摘要。按项目汇总时，仅统计同版且唯一的有效板号。
