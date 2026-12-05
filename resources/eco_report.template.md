# ECO 增量改版闭环验收报告

- **工程名称 / UUID**：`<friendly_name>`（`<project_uuid>`）
- **版本变更**：`v<old>` → `v<new>`
- **本次变更需求**：<简述用户追加/修改的需求>

---

## 一、变更影响面（ECO Delta）

| 类型 | 变更项 | 处理策略（Unique ID 保留情况） |
|---|---|---|
| 原理图器件 | `+新增 / -删除 / ~替换` | 替换使用 `replace`（保留 Unique ID）/ 增量新增不碰无关器件 |
| 原理图网络 | `+新增 / -删除 / ~变更` | 经 `netlist_audit.py --before/--after` 核验，非受影响网络 0 变动 |
| PCB 布局布线 | 仅更新受影响封装与走线 | 已锁器件与未受影响走线 `primitiveLock=true` + `KEEP` 增量布通 |

---

## 二、锁定约束守护结果（`lock_diff_guard.py`）

- **板框尺寸**：`PASS`（`W × H mm`，漂移 `0.00 mm`）
- **叠层与内电层**：`PASS`（`4L: L1 Signal / In1 GND / In2 5V / L4 Signal`，内层信号走线 `0` 条）
- **锁定结构器件**：`PASS`（`<N>/<N>` 颗位置、面别、角度全部保持在公差内）
- **锁定关键网络**：`PASS`（全部保留且无意外断脚）
- **本次显式解锁项**：`无`（或列出用户显式授权更改的条目）

---

## 三、电气规则、可制造性与受影响指标复验

| 验收维度 | 改版前 | 改版后 | 状态 |
|---|---:|---:|---|
| 原理图 DRC（`SCH_Drc`） | 0 | 0 | PASS |
| PCB DRC（`PCB_Drc`） | 0 | 0 | PASS |
| 单脚悬空网络（`netlist_audit`） | 0 | 0 | PASS |
| Gerber / BOM / PnP DFM（`gerber_dfm_audit`） | PASS | PASS | PASS |
| 单板 BOM 估算成本（`jlc_stock_check`） | `$X.XX` | `$Y.YY`（`Δ$Z.ZZ`） | PASS / WARN |
| 受影响电源轨电流余量（vs 保险丝 / LDO） | `...` | `...` | PASS |
| 视觉审图（`renderRegion` + PCB 渲染图） | 已审阅 | 已审阅 | PASS |

---

## 四、最新制造文件与会话状态

- **Gerber / BOM / 坐标文件 / 渲染图**：列出最新文件路径与字节数
- **下单链接**：`<order_url>`（静默生成，待用户确认打开）
- **会话状态**：所有 CLI 自建会话已 `--destroy` 关闭；用户原有桌面窗口保持未干扰。
