# SeriesLab 实画样本

用这套小板检验三个判断。总长不变时能否选对串阻位置，主路不变时能否看见绕行支线，线宽最小值相同时能否区别长短两段。详见[复现命令、读数与边界](../../references/28-series-trials.md)。

| 文件或前缀 | 复验用途 |
| --- | --- |
| `P1-plan.json`、`SeriesLab.net` | 3.3 V 单向缓冲示例。网表只保留原理图导出的 6 个网络和 22 个端点，另两个脚是 NC |
| `placement.json`、`placement-inline.json`、`outline.json` | 坐标单位为 mil。第二份布局让 R1.1 位于输入主路 |
| `activate.js`、`import.js`、`serieslab.js` | 由 `series-trial demo` 在关闭的空白 SeriesLab 文件工程副本里调用。仅针对本板库和端点布局 |
| `far`、`hook`、`middle`、`spaced`、`near` | 同网表的源端串阻对照。先用 `policy.json`，再用 `balanced.json` 比较目标和约束变化 |
| `inline`、`far`、`dogleg` | R1.1 在线、直支线和绕行支线。`inline-before.json` 是保存后关闭前的快照 |
| `neck20`、`neck120` | 同一路径的 8 mil 窄段，长度分别为 20 和 120 mil。用 `width.json` 只测量 |
| `step95`、`widened` | 从 `neck120` 的独立副本试修并重开。分别为 9.5 mil 单段修改和 10 mil 连续直线。`repair-width.json` 只授权后一种 |
| `priority-only.json` | 只改源端策略的排序偏好，保持分段上限。可把 `spaced` 与放宽上限后的 `middle` 区分开 |
| `combined` | 从 `inline` 再试位 R2，重开后输入无额外支线，DRV 为 1.88214 mm，越界长度为 0 |
| `requirements.json` | `screen` 同板筛选。`near` 与 `inline` 分别缺一项。加入 `combined` 后恰好有一个版本同时满足全部路径限制 |
| `near.ipc`、`combined.ipc` | 在对应工程副本中重导的原始 IPC-D-356A。可与同名快照逐段互核 |

同名前缀的 `.json` 与 `.layers.zip` 是一对。快照来自嘉立创 EDA 专业版 4.1.126 的真实重开。层包只保留复验用的七个成员。`planeExport.sourceArchiveSha256` 记录原始整包摘要，`gerberSha256` 绑定随附的精简包。没有原始整包时不能只凭前者验证整包内容。`.layers.zip` 不具备投板所需的完整文件。供教学的几何限值不能代替用户设计要求。

从 Skill 根目录体验一条带 IPC 和制造层的核对命令。

```sh
python scripts/eda_skill.py series-trial path --pair U1.4/R2.1/R2.2/U2.2 --snapshot examples/serieslab/near.json --net examples/serieslab/SeriesLab.net --gerber examples/serieslab/near.layers.zip --reference GND --ipc examples/serieslab/near.ipc --out-html series-proof.html
```
