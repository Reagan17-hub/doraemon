# 按修订版评审与交接

## 先确定评审对象

新板已给出硬件修订号时，生成草案用 `pipeline --concept "…" --rev "Rev B" --out-dir draft`。已有规格从 `project.revision` 读取，兼容 `project.rev`。未指定时保持未知。改变硬件时保留原稿并重新生成、复验，避免只改版本标签。

| 收到的内容 | 先做什么 |
| --- | --- |
| 完整试修目录和受损原稿 | `draft-check --trial repair --original draft --json` 重放试修，查看 `recheck.originalCompared` |
| 完整试修目录 | `draft-check --trial repair --recheck --json` 核对候选、试修说明和另存的文件 |
| 只有草案 | `draft-check --draft draft --recheck --json` 重建并比对设计文件 |
| 只有规格 | `review-ui --spec design_spec.json --out review.html` 生成仅针对规格的清单，保留实物和实际工程待验项 |

表中各命令前加 `python scripts/eda_skill.py`。有独立保存的摘要时按[草案试修与复验](./13-draft-repair.md)绑定版本。从外部收到文件时，可先在本机从已核对的设计生成新评审页，避免打开来源不明的 HTML。

在 `hardware_portal.html` 里点击需求表中的位号可以直达 BOM。普通搜索检查所有行，输入 `=R1` 精确匹配独立位号或合并行内的位号。打印会包含所有命中的行。用“报告”选项卡查看本版汇总和硬件交接说明。

## 保存、移交和恢复进度

1. 打开本机生成的 `draft/design_review_checklist.html`。试修结果为 `keep` 时改用 `repair/candidate/` 里的评审页。需要另外生成一份时用下面的 `--out` 命令，选择新文件名，放在已归档目录外。
2. 先查“本版待核对项与假设”，再按分类、状态或关键词筛选。记录检查依据，如版号、位号、数据手册页码、测量条件和结果。点击相同状态可退回待检查。缺资料时保留待检查或标记问题。
3. 填写评审人，导出 JSON 用于恢复和复核。Markdown 便于阅读。浏览器本地存储受设备、路径和隐私设置影响，换环境前主动导出。记录中可能有姓名或内部备注，分享前先核对范围。
4. 在目标评审页导入同版 JSON。需要从命令行读回时，用实际下载的文件名替换 `review.json`。`--spec` 和 `--draft` 的核对范围不同，读回时沿用生成方式。

```sh
python scripts/eda_skill.py review-ui --draft draft --out review.html
python scripts/eda_skill.py review-ui --draft draft --record review.json --json
python scripts/eda_skill.py review-ui --draft draft --record review.json --require-complete --json
python scripts/eda_skill.py review-ui --draft draft --record review.json --require-evidence --json
```

`scopeSha256` 绑定项目、硬件修订、对应输入文件摘要、检查项和本版发现。设计、文件字节或清单变化都可能导致拒绝导入。检查原始版本后，重新评审变更部分，不要手改摘要或批量代签。

| 结果 | 判断 |
| --- | --- |
| `ok=true` | 记录与本版相符。默认允许尚未评完，继续看 `remaining` 和 `counts` |
| `complete=true` | 评审人已填写，每项标为通过（`PASS`）或不适用（`NA`）。有待检查（`OPEN`）或问题（`FLAG`）时，`--require-complete` 返回 1 |
| `documented=true` | 除了满足 `complete`，每个通过或不适用项都写有非空依据。`--require-evidence` 使用此条件。在评审页点击“缺依据”，按 `missingNotes` 补写实际依据，核实内容有效性 |
| `recheck.handoffPassed=true` | 独立离线复验通过交接条件。实物验证、真实工程 DRC、飞线与生产资料仍需单独核实 |

评审页只记录人工结论，不会改写设计、替人消除自动检查项或验证签名身份。先确认 `recheck.ok`，再读交接状态。需要连同本版设计和逐板记录交接时，按[工程交接与收件重建](./16-handoff.md)操作。

## 处理单独保留的手工文件

`trial.json` 的 `manualReview` 列出本次另存文件及其摘要。交接前核对 `preserved/`、原稿及授权分享范围。候选的 `pendingManualFiles` 也包含上次遗留的待核对数量。只收到候选时，联系原工程持有人取得这些记录。后续 `pipeline --from-draft` 默认保留提醒。

先在独立副本审查手写固件，验证合并内容及相关测试，保留原始实测数据。仅在负责人**明确确认已处理**且当前草案完整时，使用已核对的 `draft_manifest.json` 的 SHA-256 将确认记录写入新目录。

```sh
python scripts/eda_skill.py pipeline --from-draft repair/candidate --manual-reviewed MANIFEST_SHA256 --out-dir acknowledged --json
```

新目录中的 `rebuild.json` 保存 `manualReviewAcknowledged` 的源摘要和数量。该参数只记录人工确认，不自动拷贝、合并或执行手工代码。另行核对实际交付的固件和测试记录。源文件发生变化时重新复核，不能沿用旧摘要。

候选中的 `pendingManualIds` 按相对路径和文件内容生成摘要，用于区分待核对的不同版本。上次已登记的同一份文件只计一次。旧稿只记数量时，保留旧数量并加上新发现的项目。`--manual-reviewed` 只确认已登记的待核对项，本次新发现的改动仍需复核。换了手工内容后应重新核对评审记录。核实测量值时另用[实测工作台](./15-bench.md)，不能凭评审表勾选通过。
