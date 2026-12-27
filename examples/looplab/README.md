# LoopLab 实验文件

[操作与数据解释](../../references/27-bypass-trials.md) · [资料来源](../../references/22-ai-pcb.md)

在 Skill 根目录运行。只读复算使用 Python 3.10+ 标准库。以下文件来自嘉立创 EDA 专业版 4.1.126 的同一教学设计。`LoopLab.net` 从原理图独立导出的 Protel2 网表提取四个网络的引脚表，按网络和脚名排序。1 脚 NC 见 `P1-plan.json` 中的 U1。

| 用途 | 文件 |
|---|---|
| 比较摆位和实际铜线 | `far`、`near`、`hook`、`right`、`left`，每组都使用同名的 `.json` 和 `.layers.zip` |
| 检查顶层文字 | `early.layers.zip` 是单独的 OUT 压框样本，只用于 `legend`。加印 100N 的组有 `marked`、`marked-right`、`marked-left` |
| 复核字高 | `print-small.json` 用于 `far`。`large`、`large-left` 搭配 `print-large.json` 和 `large-type.json`，另由 `demo --large-type` 重画，不能混入小字组 |
| 选择优先级 | `policy.json` 按两线总长，`power-first.json` 按供电线，`in-place.json` 仅原地改线。`silk-repair.json` 的唯一平移量相对 `marked-right` |
| 复建原理图、摆位、布线 | `activate.js`、`P1-plan.json`、`import.js`、`outline.json`、`placement.json`、`looplab.js` 由 `bypass-trial demo` 在空白教学工程的临时副本中调度 |
| 定位保存后发生的变化 | `junction-results.json` 有五组记录。每一项的 `before.file` 和 `after.file` 可直接传给 `layout-compare reopen` |

## 复算一次保存

```sh
python scripts/eda_skill.py layout-compare reopen --before examples/looplab/continuous-before.json --after examples/looplab/continuous-after.json --net examples/looplab/LoopLab.net
```

预期退出 1，IN 和 V3V3 共少了 32.98952 mm。改用 `trunks-before.json` 和 `trunks-after.json`，分步保存的对照应退出 0。分别保留原始读取的 `sourceSha256`、随包快照的 `before.sha256` 和 `after.sha256`。打包时统一 JSON 字段顺序和换行，仅比较走线的文件去除了无配套归档的 `planeExport`。

## 核对出图

`large-reexport.layers.zip` 来自选中大字版副本的另一次独立导出。配合 `large-left.layers.zip` 检查重导，或配合 `large.layers.zip` 检查真实的器件移动。只用于 `gerber-diff --jlceda-reexport`，不与原快照混配。完整重导归档 SHA-256 为 `a012766199f926c58bafa93ba48812b33427d8991743c008b5a85c183cea9172`。

同名归档只保留配准需要的七个图层或钻孔文件。`planeExport.sourceArchiveSha256` 对应原始完整归档，`planeExport.gerberSha256` 对应此处的精简归档。两者不可混用。`early.layers.zip` 的原始归档 SHA-256 为 `8154eef09a88c1bba00ee5676f21e2a842d7f2ebe4eae6aa1fc4780236e83be1`，精简归档为 `ee5540beedc189d915de20fb5c29095128c8d7c11407a37c44baab56eac3cecd`。

**仅供教学与复核。** 精简层不能投产。长度、铜面覆盖和文字间距不能代替器件选型核对、实际负载检查、信号完整性仿真和样机测试。
