# 贴片交付与验包

从技能根目录执行下列命令。将文件、项目名、修订号和层数换成实际值。示例假定已确认是四层板。所有离线步骤都无需连接 EDA。

## 选择入口

| 现有资料和目标 | 操作 |
| --- | --- |
| 已导出 Gerber、BOM、贴片坐标，准备生成一份装配包 | 下方 `trial-release`，优先提供完整导出记录 |
| 同一修订的 ZIP 损坏、发错版或怀疑内容有变化 | 从已经复核的源文件重新试打包，附加 `--baseline old.zip` |
| 只需核对他人发来的压缩包 | 直接跳至[收件复验](#收件复验)，保留原 ZIP |
| 手头只有两版贴片包，要逐项核实差异 | 使用[两包比对](#两包比对) |
| 只查已解压的目录或裸板 | 使用 `fab-audit`，裸板加 `--no-smt` |
| 已有 `gate.json`，需要自己选择附带的报告 | 使用[手动打包](#手动打包) |

## 从源文件生成候选

```sh
python scripts/eda_skill.py trial-release --name board --rev V1 --layers 4 --gerber V1_Gerber.zip --bom V1_BOM.csv --pnp V1_PickAndPlace.csv --out-dir trial-fab --json
```

有 [export_fab_bundle.js](../scripts/eda/export_fab_bundle.js) 的原始返回值或带 `value` 的调用记录时，用下面的命令保留 DRC 与飞线证据。若需要重新导出，先按[桌面操作](./07-creation-and-fab.md)确认工作副本和会话。调用脚本时使用 `--save-value fab_bundle.json`。默认关闭订单链接。

```sh
python scripts/eda_skill.py trial-release --name board --rev V1 --layers 4 --fab-bundle fab_bundle.json --net V1_NET.net --lock design_lock.json --snapshot pcb_snapshot.json --spec design_spec.json --out-dir trial-bundle --json
```

- 核实装配变体、坐标原点、封装中心、角度约定及上下板面。按已有证据添加 `--plans P1.json P2.json`、`--images P1.png PCB.png`、`--net V1_NET.net` 和 `--require-net GND 3V3`。设计锁与快照一起传。缺少原理图或网表料号时，位号一致无法证明选料正确。
- 若一行同时含 `Supplier Part`、`LCSC Part #` 或立创编号，所有非空值应指向同一料号。遇到冲突请对照选料记录，修正源 BOM 后重试。贴片 BOM 可将 `R1,R2` 放在同一单元格，CSV 中用双引号包住含逗号的单元格。
- 快照有器件清单时，贴片表的位号应存在于快照，且在同一板面。仅出现在快照中的器件见 `snapshot_placement.snapshotOnly`，核对不装件、测试点、定位标记与手焊件。确认两份文件的坐标基准和角度约定一致后加 `--same-placement-frame`。此时距离超过 0.05 mm 或角度差超过 0.5° 会阻断交付，否则此类差异先列为警告。
- `--strict-warnings` 会阻断任一轮的警告。缺失板面、角度或坐标时应回查导出设置，禁止猜测顶层或零度。普通 CSV 不带 DRC 记录。导出 JSON 必须包含通过的 DRC 和明确为零的总数。旧记录中没有飞线字段时会标注跳过，明确给出空值或非零数值时会失败。
- 要修复同一修订的包，加 `--baseline old.zip` 并使用新的输出目录。保留旧包自带的实测记录、手改文档和已勾选的极性表。新包只收录制造文件与新生成的检查表。原包有有效绑定时，沿用其严格警告和同坐标系策略，并检查原有的审核项及 `--require-net` 要求。已损坏的旧包可能无法证明原审核范围，需要人工对照原始交付记录。

若只获准原样重打包，使用 `--baseline old.zip --require-same`。原包必须完整且有审核绑定。只要位号数据、层数或 Gerber ZIP 字节改变，即使两轮审核都通过也会丢弃候选，保留差异供核对。已有可信的整包哈希时先用 `release verify --expected-sha256` 核对原包完整性。

打开 `trial-fab/changes.html`。根据 `trial.json` 的 `decision` 行动。

| 结果 | 下一步 |
| --- | --- |
| `keep` | 可取用 `candidate/release.zip`。先看两轮检查、转换核对、未查事项与警告。保存 `sha256` |
| `unchanged` | 原包匹配本次复验，沿用原 ZIP。不会再写出候选包 |
| `discard` | 查看 `reason`、`before.failures` 或 `after.failures`，修复源文件后换目录重试。不得把诊断目录当作交付包 |

`gate.json` 记录源文件审核，`recheck.json` 记录从 ZIP 中实际读出的文件复验。包内只有一套 Gerber、JLC BOM、JLC CPL、极性检查表与 `RELEASE_MANIFEST.json`。原始网表、设计锁、固件与完整审核报告留在本地。

## 收件复验

若收到可信的 `changes.html`，可在浏览器本地选择 ZIP 比对大小和整包哈希。较大的文件或不支持本地摘要的浏览器使用命令行。页面比对只检查传输一致性。

```sh
python scripts/eda_skill.py release verify --archive release.zip --recheck --json
```

- 从独立可信渠道收到整包哈希时附加 `--expected-sha256` 和该 64 位十六进制值。若拿到原始审核报告，可再加 `--gate-json gate.json`。请保留原始编码和换行，重新排版会改变哈希。
- 先看退出码和顶层 `ok`，再看 `integrityVerified`、`gateBound`、`externalDigestMatched`、`gateReportMatched` 与 `recheck.gates`。未提供外部凭据时对应的 `Matched` 字段为 `false`。`--recheck` 只对包内三份制造数据重跑离线 DFM、铜层与锡膏层、布局及位号一致性检查。`attachments` 所列文件仅比对清单。
- 旧版或纯清单包可用 `release verify --archive old.zip --json` 核实内部一致性。没有绑定时 `--recheck` 与 `--require-gate-pass` 会拒绝。SHA-256 清单无法认证发送者身份。若文件与清单一起被换掉，须用独立摘要或原始报告比对。
- 对已解压目录运行 `python scripts/eda_skill.py fab-audit --dir received --layers 4 --out-md folder-audit.md --json`。一个目录仅放一个修订。保留根清单，报告写到目录外。需要验证绑定时加 `--require-gate-pass`。若目录里有一份 Protel 网表，会自动检查位号和供应商料号。可用 `--net approved.net` 指定单独保存的已审核网表。`bomIdsUnconfirmed` 列出缺少独立料号依据的位号。

## 两包比对

手头只有两个带审核绑定的 ZIP 时，运行 `python scripts/eda_skill.py release compare --before old.zip --after new.zip --json`。修复同一修订时，`trial-release --baseline old.zip` 会自动执行相同比对，页面显示前 25 项，`trial.json` 中的 `baseline.comparison` 包含完整记录。

- `ok` 表示两包已通过清单和审核绑定校验且可以比较。需要复跑制造检查时，对两包分别执行 `release verify --recheck`。只想确保收到的 ZIP 逐字节相同时，请用独立取得的 `--expected-sha256`。
- `added`、`removed`、`modified` 按位号列出料号、标注、封装、板面、中心坐标与角度变化。坐标以毫米表示，整圈旋转、表格分组及行序变化不计入差异。核实坐标系一致后再判断实际移动。
- 加 `--require-same` 会在位号数据、层数或 Gerber ZIP 字节改变时返回失败。重新压缩 Gerber 也可能引起字节变化，需要再用 `gerber-diff` 核实图形。项目名、版本号、附件和审核范围另行对照，查看 `before`、`after`、`checksDropped` 和 `policyChanged`。

## 手动打包

```sh
python scripts/eda_skill.py gate --gerber V1_Gerber.zip --bom V1_BOM.csv --pnp V1_PickAndPlace.csv --layers 4 --skip-online-stock --emit-jlc-dir jlc_smt --write-json gate.json --json
python scripts/eda_skill.py release pack --name board --rev V1 --files V1_Gerber.zip --dirs jlc_smt --gate-json gate.json --require-gate-pass --out release.zip --json
python scripts/eda_skill.py release verify --archive release.zip --gate-json gate.json --recheck --json
```

每步通过后再继续。`--gate-json` 会匹配整套文件内容，源 BOM 与源坐标表可以成对替代 `jlc_smt`。避免混放第二份 CSV 或 Gerber。若修改了料号或角度，按最终交付的文件重新运行 `gate`。普通归档可省去 `--gate-json` 与 `--require-gate-pass`，结果只表示包内校验和一致。

发厂前核实当前工程的 DRC、飞线、层叠、板框、器件朝向和制造约束。离线结果不覆盖实时库存、价格、产线预览或实际下单。

用户要求联网核对用量时，使用 `stock --bom JLC_BOM.csv --boards 5 --strict-stock --json`，板数按实际批量填写。无数量列时按位号计数，相同料号合并计算。`sourceRows` 为输入行数，`lineItems` 为汇总行数，`items[].needed` 为该料号整批需求。例如 R1 和 R2 共用一行、R3 另占一行且三者同料，做 5 块板就需要 15 件。
