# 机械核对与试修

用 `fit` 检查流水线草案的矩形板框、圆孔、接口和 DXF。已有 EDA 工程且没有离线草案时，使用[改版与复验](./08-eco-verification.md)。只有螺钉参数用 `mount-hole`，只有器件高度用 `pcb-mech`。

## 从需求开始

多行原文保存为 UTF-8 文本，可先只编译规格。以下是演示输入，数值应按实际板子替换。

```text
做十块双层板，板框 60mm × 35mm。STM32F103，USB-C 仅供电，左边居中。
四角各一个安装孔，直径 3.2mm，孔心距板边 4mm，禁布直径 7mm。
SHT40，外接 SSD1306 地址 0x3C。不要蜂鸣器和按键。
```

```sh
python scripts/eda_skill.py concept --concept-file requirements.txt --markdown
python scripts/eda_skill.py pipeline --concept-file requirements.txt --rev "Rev A" --out-dir draft --require-coverage --json
python scripts/eda_skill.py fit --draft draft --json
```

- 数量、层数与装配面相互独立。板框示例包括 `60 × 35 mm`、`6cm × 35mm`、`6 × 3.5 cm`。显示分辨率、机壳外形和铜层数不能代替板框。未指定板框时按假设出草案。
- 坐标按顶视图，左下角为原点，X 向右，Y 向上。接口可写“USB-C 在左侧，Y=14mm”或“USB-C 在下边，距左边 25mm”。指定板边但未给沿边坐标时默认居中。上边、下边表示板框位置，顶面、底面表示装配面。
- 四角等距圆孔需有孔径和孔心边距。不得从 M3 等螺钉名称推定实际孔径。孔径 `diameter_mm` 是直径，`keepout_mm` 是禁布半径。请用紧固件、垫圈和外壳资料核实半径。非对称孔用机械工作台逐孔录入或在规格的 `mechanical_and_stackup.mounting_holes` 中逐项给出。
- 规格保留需求原文。核对 `project.assumptions`、`excluded_features` 和 `unresolved_requirements`。对未落实的功能，`--require-coverage` 保留诊断并返回 1。明确排除全部按键时，模板也会去掉复位、启动按键，保留复位阻容和启动配置电阻。仅要求去掉用户按键时需区分调试按键。
- 板框和孔位能对上，仍需逐项比对用户原话。自然语言只能识别部分表达。引脚、器件、安装孔和板边尺寸需核对实物或有依据的图纸。不能为通过检查删掉未满足的需求。

已识别安装孔但缺少参数时，`project.pending_mounting` 保留已知孔数、孔径、孔心边距和禁布半径。工作台会预填已知值。补齐后仍需满足原有参数，四角布孔需每个角各有一孔。仅添加任意一孔不能消除缺项。原文已被正式修改且与待补要求冲突时，保留原稿，依据获准的新规格用 `pipeline --spec` 在新目录重建。

## 只核对或制作目标

打开工程首页的“机械工作台”或 `draft/mechanical_fit.html`。旧版可在草案外生成页面。没有浏览器时用 `--export` 输出当前参数，保留原文件，在副本里编辑。

```sh
python scripts/eda_skill.py fit --draft draft --out-html check.html --export original-fit.json --json
python scripts/eda_skill.py fit --draft draft --target fit.json --json
```

1. 点选两个孔或器件中心，读取中心距和坐标差。两面共用顶视图坐标。切换显示不改变核对范围。打印时选 100% 原始尺寸、关闭适应页面和页眉页脚，先实测 50 mm 校准线。虚线圈是禁布提示，不能当钻孔。
2. 修改目标板框时，保留原有孔的绝对坐标。要求保持四角边距时，填写孔心边距、孔径和禁布半径，点“应用四角孔”替换整张孔表。删除孔行会改变孔数。接口的“居中”按当前板框重算沿边坐标。右边和上边的接口会跟随对应板边移动，需明确授权。
3. 使用实际新修订号，如 `Rev B`。导出 `fit.json`，在另一台机器上可导回同一原稿。文件含机械参数和两份源文件的 SHA-256，分享前检查设计信息。输入目标与当前原稿不同时，`fit` 返回 1，检查 `proposal.changes`、`movedPorts`、`conflicts`、`protected` 和原稿 `issues`。输出参数错误、来源或目标无效返回 2。未带目标时只审查当前机械文件。
4. 手工编辑导出的 JSON 时保持 `source`、格式和接口位号顺序。仅改 `newRevision`、`board.width_mm`、`board.height_mm`、`mounting_holes` 以及 `ports` 中的 `edge` 和 `offset_mm`。尺寸最多两位小数，孔表最多 256 行。每个孔都要写出全部四个数值字段，如 `{"x_mm":4,"y_mm":4,"diameter_mm":3.2,"keepout_mm":3.5}`。`edge` 用 `top`、`bottom`、`left`、`right`。上下边的 `offset_mm` 是 X 坐标，左右边是 Y 坐标。

“＋”和“−”可缩放图面，放大后可滚动查看细节。“全图”复位视图，打印比例独立于图面缩放。通过 Tab 聚焦孔或位号，用空格或回车测距。点击“接口关联器件”中的网络可直接比较中心距。这里只列出连接两个器件的网络，不能从中心距推断实际布线长度。

## 在副本采用目标

仅调整孔位或板框且不动器件时用第一条。第二条演示已获授权时移动 J1 并允许 C9 同面避让，使用实际位号，删除不适用的参数。每次试修选择新目录。

```sh
python scripts/eda_skill.py trial-draft --draft draft --fit fit.json --out-dir trial-fit --json
python scripts/eda_skill.py trial-draft --draft draft --fit fit.json --move-port J1 --only C9 --max-move-mm 4 --out-dir trial-adjusted --json
```

- 从带原始清单的草案开始。缺页、断线或导出损坏时先按[草案试修](./13-draft-repair.md)处理。机械改版单独进行，沿用原有网络要求、板数和严格选项。另有设计锁时传 `--lock design_lock.json`。程序不会解除设计锁或图元锁。
- `--move-port` 只允许指定的规格锚点按目标重定位，必须与实际要移动的接口一致。换边限内置标准 USB-C 模板。自定义接口需核对原始方向和法向偏移。其他器件默认固定，指定 `--only` 才允许列出的未锁定器件在同面避让，默认半径 10 mm。该半径只用于避让，端口移动由目标决定。
- `discard` 只保留诊断。先看 `reason`、`fit.conflicts`、`fit.holeConflicts` 与 `placement.before`。`unchanged` 表示无需采用副本。`keep` 时核对 `changes.html`、`trial.json` 和 `candidate/mechanical_fit.html`，特别核实试修前后坐标、旋转角、非目标器件和手工文件。存在手写固件、实测记录时查 `preserved/`，不得把旧评审或实测结论带到新修订。
- `fit.portSpans` 列出接口移动前后的关联网络和器件中心距。对照新版评审清单逐项检查供电、保护与回流路径。`fit.verifiedDxf.componentEnvelopes` 包含板边接口和顶底面上的器件。若接口移到了另一边，其附近的保险丝和电阻仍可能在原处。
- 用下列命令核对已保留的候选。没有原稿时用 `--recheck` 替换 `--original draft`，不能声称复现了初始改动。独立保存了报告摘要时加 `--expected-trial-sha256`。保留 `fit.json` 和完整试修目录以便重放。

```sh
python scripts/eda_skill.py fit --draft trial-fit/candidate --target fit.json --json
python scripts/eda_skill.py draft-check --trial trial-fit --original draft --json
```

`fit.verifiedDxf` 表示程序回读了本地生成的 DXF。图层 `BOARD_OUTLINE` 是板框，`MOUNTING_HOLES` 只有钻孔，`HOLE_KEEPOUT` 单独标示禁布圈，`EDGE_CONNECTORS` 是接口包围盒。旧版 DXF 若把钻孔与禁布圈放在同一层，先在副本重新生成再比较。新版不再为空孔表生成支柱或定位销。外壳、夹具和 3D 预览仍为估算草案。真实接口开窗、旋向、铜皮、沉头孔、材料强度、器件高度、装配干涉和制造放行均需另行验证。
