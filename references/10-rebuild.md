# 从原理图漏接到可重建的草案

命令从 Skill 根目录运行。这里的 `draft` 是 `pipeline` 生成的目录，包含同一版的 `design_spec.json`、`sch_plans/*_plan.json`、`pre_eda.net` 和 `pcb_placement_plan.json`。没有可编辑页时用 `trial-netlist` 验证补线方案。网表副本不会自动更新原理图。

## 1. 定位与核实

若有草案原记录，先用 `draft-check --draft draft --diagnose --json` 区分原来接通过的端点与从未接过的端点。恢复原有接线或缺页时优先按[草案试修与复验](./13-draft-repair.md)操作。新增设计连接时按下文提供独立依据。

先查看 `CONNECTIVITY_REVIEW.md` 和 `SCH_PINOUT_AUDIT.md`。结合原理图、数据手册和符号引脚表，确认目标网络、器件位号和物理引脚号。仅凭网络名称或同系列型号不能决定接线。保持原有锁定项和最低引脚数要求。

用客户端 `inspect_parts_geometry.js` 导出涉及器件的实际符号并保存 `value` 为 `parts_geom.json`。每个器件应有唯一的 `lcsc` 条目和完整的 `pins`。已有有效文件可直接使用。检查引脚编号、名称、方向和电气类型。若资料缺失，先列出具体缺口。

把已核实的新增端点写入 `additions.json`。例如已确认 J1 的 3 脚连接到已有的 SDA 网络，文件内容为 `{"SDA":["J1-3"]}`。这是格式示例，运行时替换为本工程的实际映射。

## 2. 在副本补线

```sh
python scripts/eda_skill.py trial-schematic --draft draft --connections additions.json --parts-geom parts_geom.json --out-dir trial-sch
```

- 自动读取草案里的 `design_lock.json`。使用外部锁时，各命令均传相同的 `--lock design_lock.json`。保留需要的 `--require-net SDA:2` 等要求。加 `--strict-warnings` 可阻断警告。
- 仅支持向已有网络补充已核实的物理端点，使用左右引出的短接线。符号方向不明、竖向引脚、镜像、已占用端点、禁止连接标记、锁定对象或冲突的 USB 极性都需另行核对。引脚存在本身无法证明接线意图。
- 程序先从原页重建基线，再分别验证网表补线和原理图页改动。检查 `trial.json` 中的 `beforeSheets`、`changes`、`afterSheets` 和 `resolvedSheetFindings`。复验失败只留报告。成功时 `candidate/sch_plans/` 是编辑页，`candidate/pre_eda.net` 是从这些页重新导出的网表。

## 3. 重建并检查结果

仅采用原理图改动时运行以下命令。

```sh
python scripts/eda_skill.py pipeline --from-draft draft --schematic-trial trial-sch --parts-geom parts_geom.json --out-dir revised --json
```

若同时采用布局试修，先在同一基线上运行 `trial-placement`，再给上面的重建命令追加 `--placement-trial trial-pcb`。仅采用布局改动时保留 `--from-draft` 与 `--placement-trial`，省略原理图试修参数。只接受 `keep` 结果，`unchanged` 无须传入。原件、锁文件、引脚资料或候选发生变化时，先在正确版本上重做试修。

重建会重新执行试修、核对文件、联合复查布局和网表，并刷新原理图预览、BOM、贴片计划、固件引脚定义与报告。查看 `rebuild.json`、`connectivity_review.json` 和 `hardware_portal.html`。`netlistSha256` 记录磁盘文件的实际字节，`canonicalNetlistSha256` 记录统一为 LF 换行的网表内容。若 `ok` 为假，保留诊断，停止交付。即使通过也要列明剩余警告。只需重建过期的线束、固件或图纸时，使用[交付文件试修](./11-requirements.md)。

下一轮沿用已验证的编辑页和器件位置。

```sh
python scripts/eda_skill.py pipeline --from-draft revised --out-dir checked --strict-warnings --json
```

上面的命令只验证离线草案。进入 EDA 前核对引脚映射、器件方向、供电与地线。在工程副本中完成绘制后，回读实际网络、检查逐页渲染图、飞线和 DRC，再按[交付流程](./07-creation-and-fab.md)继续。
