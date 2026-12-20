# 工程交接与收件重建

`handoff` 在临时副本中核对同一版设计、评审和逐板记录。适合移交给另一位工程师或换电脑继续工作。收到 `handoff.json` 时只需要本地技能和 Python 3.10+。不必打开对方的 HTML 或运行对方的固件。

| 手头的材料或目的 | 入口 |
| --- | --- |
| 本版工程或已保留的候选 | 下文 `--draft draft`，使用候选时改为 `--draft repair/candidate` |
| 同事发来的 `handoff.json` | 下文 `--verify handoff.json`。可使用更严格的要求 |
| 需要证明某次修复确实来自故障原稿 | [试修重放](./13-draft-repair.md)中的 `draft-check --trial repair --original damaged` |
| 只有评审或测试记录 | [评审记录](./14-design-review.md)或[实测与复测](./15-bench.md) |
| 贴片厂 ZIP、Gerber、BOM 和坐标 | [贴片交付与验包](./12-release.md) |

## 准备交接

以下命令在技能根目录执行。替换路径、板号和测试项。**只核对时省略 `--out-dir`**。只带工程时执行第一条，有授权分享的记录时可按第二条指定。不要自行填写评审结论、实测来源或板号。

```sh
python scripts/eda_skill.py handoff --draft draft --out-dir send --json
python scripts/eda_skill.py handoff --draft draft --review review.json --records current --baseline initial.json --only T06 T09 --expected-serials B01 B02 --out-dir send-with-records --json
```

- `--review` 接受本版评审页导出的 JSON。`FLAG` 会阻断交接。`OPEN`、缺评审人或缺依据列入待办。缺依据时在评审页点“缺依据”，按证据填写后重新导出。
- `--records` 接受当前 JSON 文件列表或专用目录，每块板只选定一份。目录只读本层的 JSON 和 CSV，CSV 需要先在工作台确认来源并导出同版 JSON。重复板号、错误版本、混合来源、异常读数或无效判定会阻断交接。
- `--baseline` 只放有复测的板的初测 JSON，按板号配对。当前记录放在 `--records`。初测与当前记录都要有板号、记录人且来源相同。程序按[复测保留条件](./15-bench.md)复算改变项、改善和回退。`--only` 限制允许变化的项目，不要求每个项目都发生变化。需要验证历史试修报告时另用 `trial-retest --verify`。
- `--expected-serials` 来自明确的应交清单。缺交、多交或重复均阻断。没有清单时只能报告已收到记录的情况。规格中的制板数量不能证明应交板号。
- 交接包仅含清单、设计源文件、交接条件和**明确选择的记录原文**。姓名、备注、读数和设计资料可能敏感。核对授权后再分享，命令本身不会发送文件。包上限 32 MiB，单个输入上限 8 MiB。请保留原件及完整试修目录。

## 在另一台电脑上收件

使用相同版本的技能。交接方只需提供 `handoff.json`，另经可信渠道交付 `handoffSha256`。将 `DIGEST` 换成该值。第二条演示额外要求，硬件版本和板号按实际情况替换。

```sh
python scripts/eda_skill.py handoff --verify handoff.json --expected-sha256 DIGEST --out-dir received --json
python scripts/eda_skill.py handoff --verify handoff.json --expected-sha256 DIGEST --expected-revision "Rev C" --expected-serials B01 B02 --strict --json
```

已独立保存原草案 `draft_manifest.json` 的 SHA-256 时，收发双方均可用 `--expected-manifest-sha256` 绑定它。这个摘要只覆盖原草案清单。未提供独立的包摘要时，仍会核对包内摘要并重建，但无法确认包的来源、是否整包被替换或是否遗漏外部记录。

**同时需要继续工作和判断能否严格交接时**，若委托允许保留通过离线设计检查的协作副本，用 `--require-handoff --out-dir received`，查看同一次报告的 `strictPassed` 和 `strictFailures`。只有三项都满足才允许保留时使用 `--strict`。已指定的严格要求不能为了得到副本而取消。复测的 `ok` 只判断同板改善能否重现，另看 `origin` 和实物测量要求。`operatorChanged` 提醒初测与复测的记录人字段有变化。

程序用本地工具重新编译图页，重建网表、BOM、SPICE、约束、预览和交接文件，再与原清单比对。它不携带原 HTML、外部工程目录、手写固件或已填的 CSV。原清单登记的手工文件待办会保留。若检测到新增手工文件或填写过的工作表，先用 [`trial-draft`](./13-draft-repair.md) 在副本里另存，确认内容和分享范围。

## 解读结果

| 条件 | 通过要求 |
| --- | --- |
| 默认 | 可独立重建设计。所选记录同版，未发现阻断项。可以保留待办，供同事继续工作 |
| `--require-handoff` | 离线设计交接通过，无相关警告、待确认项或未处理的手工文件 |
| `--require-review` | 同版评审人已填，每项均为通过或不适用且有非空依据。内容质量需人工核实 |
| `--require-measured` | 必须有逐板完整记录。记录人明确声明实物测量，初测和复测均适用 |
| `--strict` | 同时要求上述三项。若要求整批验收，还需传入应交板号清单 |

发件时选定的要求随包保存。收件人可以追加要求，双方都限定复测范围时只允许交集。`ok` 对应本次要求，`strictPassed` 表示三项都满足且没有阻断，`outstanding` 列出还缺哪些条件。模拟记录可有 `bench.complete=true`，不能据此声称实物已通过。`bench.supplied=false` 表示没有提交当前记录。额外检查 `design.assumptions`、`review.remaining`、`bench.hotspots` 和 `retests`。

指定新输出目录时，先打开本机生成的 `index.html`。可按板号、评审编号和测试项筛选。`report.json` 便于自动核对，含板号和部分读数。

- `keep` 表示保留。准备端生成 `handoff.json`。收件端生成 `candidate/` 和选定的 `evidence/` 原件，可在重建工作台导入对应记录。
- `discard` 只留诊断。按 `failures` 和 `stage` 核实后，在新目录重试。要求实物测量时，不得通过更改来源或降低要求让模拟数据过关。
- 未指定输出时，`checked` 或 `blocked` 表示只读结果。退出码 0 表示满足本次要求，1 表示核对未通过，2 表示参数或输出错误。

离线重建范围是设计草案，不含在线库存复查、实际 EDA 工程、硬件测量和制造放行。最终交接前还需核对真实符号、约束、固件、DRC、飞线和实际生产文件。
