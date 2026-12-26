# 双层板参考面检查与等长试修

**适用问题**　DRC 通过、飞线为零，顶层信号下方的地铜是否连续？如果线长已经合适，能否只移一个折点避开缺口？

先用 `plane-trial scan` 定位整板问题，再用 `check` 或 `plan` 审查一个焊盘对。需要改板才对已关闭的本地文件工程运行 `run`。只保留通过原生检查、保存重开和几何复核的副本。改完再看全板有没有其他待查位置。

## 1. 三分钟复现

从 Skill 根目录运行，Python 3.10+，离线命令只用标准库。每次给输出取新名字。以下用 PowerShell。

```powershell
$p = "examples/pulselab/plane"
$n = "examples/pulselab/PulseLab.net"
python scripts/eda_skill.py plane-trial scan --snapshot "$p/notch.json" --gerber "$p/notch.layers.zip" --net $n --reference GND --margin-mm 0.10 --terminal-mm 1.50 --out-html coverage.html --out-json coverage.json
python scripts/eda_skill.py plane-trial plan --snapshot "$p/notch.json" --gerber "$p/notch.layers.zip" --net $n --policy "$p/policy.json" --out-html bends.html --out-json bends.json
python scripts/eda_skill.py plane-trial check --snapshot "$p/edge.json" --gerber "$p/edge.layers.zip" --net $n --policy "$p/policy.json"
python scripts/eda_skill.py plane-trial check --snapshot "$p/bridge.json" --gerber "$p/bridge.layers.zip" --net $n --policy "$p/policy.json"
```

1. 打开 `coverage.html`。27 对可判定，6 对有提示，按同网相同折线合并为 2 处。查看 FOUT 的中心缺口，再选 V3V3，关联的 5 行会一起高亮。可以放大选区、搜焊盘、筛选未判定项和打印。
2. 打开 `bends.html`。用鼠标或方向键依次看 16、06、00、03。16 是这份策略方向下的原走法。左右图同尺度、同坐标，展开底部可查每段的起止坐标。这里展示的是预筛，点击不会修改 PCB。
3. `edge` 返回 1，中心覆盖已经恢复，但线宽边缘仍需复查。`bridge` 返回 0，指定路径满足本次几何条件。把两份 ZIP 调换后应返回 2 并停止。

[示例目录](../examples/pulselab/plane/)中的 JSON 和同名 `.layers.zip` 必须成对使用。示例 ZIP 只保留原生导出的顶铜、底铜、板框、通孔钻孔和过孔钻孔子集，成员字节未改。整包和摘录包的摘要分别在 `sourceArchiveSha256` 与 `gerberSha256`。这些摘录缺少阻焊等层，不能用于生产。配套的 [PulseLab.net](../examples/pulselab/PulseLab.net) 用于核对原理图的 7 个网络和 25 个引脚。

## 2. 先在嘉立创 EDA 专业版确认事实

- 先认清层叠、参考网络和信号从哪里到哪里。高速设计要结合实际回流路径，尤其注意分割、开口与换层，参阅 [TI 高速接口布局指南第 2.4 节](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf#page=6)和 [Altium 高速设计规则](https://www.altium.com/documentation/altium-designer/pcb/high-speed-design)。多层板、差分、阻抗和换参考层问题转原生规则、场求解或台架复核。
- 在独立工作副本上查看底层 [铺铜区域](https://prodocs.lceda.cn/cn/pcb/place-copper-region/)。用[铺铜管理器](https://prodocs.lceda.cn/cn/pcb/tools-copper-manager/index.html)确认所属网络、优先级、保留孤岛设置和实际填充。重建全部铜区，显示填充，逐个检查过孔及热焊盘。显示边框或隐藏铜皮不改变制板铜形。
- 跑完整 [DRC](https://prodocs.lceda.cn/cn/pcb/design-check-drc/) 和飞线检查，保存、关闭。另从批准的原理图导出独立 Protel2 网表。别拿待检 PCB 自己导出的网表当成原理图依据。
- 对照[制板文件导出选项](https://prodocs.lceda.cn/cn/pcb/export-pcb-fabrication-file-gerber/)，检查完整板范围、原点、单位、是否镜像和钻孔。设备连接和文件工程要求见[嘉立创实作](./23-jlceda-layout.md)。命令会在新建的临时工程里打开指定 PCB，从同一会话取得实际填充和 Gerber。无需手工给普通快照拼接 ZIP。

```powershell
python scripts/eda_skill.py plane-trial capture --project "Board/Board.eprj3" --net approved.net --reference GND --out-dir paired
python scripts/eda_skill.py plane-trial scan --snapshot paired/baseline.json --gerber paired/baseline.zip --net approved.net --reference GND --out-html my-board.html --out-json my-board.json
```

`capture` 输出 `baseline.json`、`baseline.zip`、`verified.net` 与 `scan.json`。若暂不确定端点窗口或额外边缘余量，先用默认值 0，让全部端点进入检查，再按封装、过孔和板级要求定值。两条命令均可加 `--signal FOUT` 缩小范围。仅修改显示过滤条件不影响判定。

### 读数与边界

| 输出 | 判断方法 |
| --- | --- |
| `rawGapMm` | 中心线未被参考铺铜覆盖的总长度。包含通孔端点避空。 |
| `gapMm` | 逐条直线与实际填充、圆形光圈的轮廓笔画和热焊盘辐条相交，再扣掉钻孔。合并连续区间，单列符合条件的端点，所得为需复查的中心缺口长度。 |
| `riskMm` | 整个线宽加两侧指定余量不能落在实心填充主体内、或侵入扩展钻孔的路径长度。这里保守地不借助轮廓笔画。它和中心缺口可能重叠，禁止相加。 |
| `traceGapMm` | 单对复核时与顶层其他网直线的最近边到边距离。负数表示预计重叠。没有其他网直线时为空。焊盘、铜区及其余原生约束交给 DRC。 |
| `groups` | 同网相同区间按完整折线和缺口合并，含反向遍历。局部重叠不合并。先看坐标，再看关联焊盘，不能把多条路径长度相加当作改铜量。 |
| `unresolved` | 无中心线证据、换层、触及工作量上限等单独列出。未判定的路径既不能写成零，也不自动推断为断线。 |

`scan` 使用每段的真实线宽。走线按显式直线段的最短可还原路径计算，无法据此分配实际电流。通孔的端点窗口只用于整段接触该端点且不超过上限的连续区间。中心缺口与边缘不足分别判断。窗口不能超过这条路径的四分之一。没有通孔的贴片端不享受窗口。中途断开的缺口无论多近都要报告。端点单列仅便于复查，仍须核对焊盘避空及真实连接。

## 3. 先定条件，再决定是否改板

复制[示例策略](../examples/pulselab/plane/policy.json)为 `plane.json`，逐项替换为用户板上的值。以下数字只用于重现样例。方向决定位置编号，换端点顺序后用实际折点坐标比较。

```json
{
  "pair": "R3.2/J1.3",
  "reference": "GND",
  "marginMm": 0.10,
  "terminalMm": 1.50,
  "minTraceGapMm": 0.18,
  "maxLengthMm": 12.60
}
```

`marginMm` 为单侧额外余量，`terminalMm` 为单个通孔端点窗口，`minTraceGapMm` 为异网直线最小间距，`maxLengthMm` 为可选的整条路径长度上限。等长移线不能救回已经超长的路径。希望缩短走线时，先看[局部缩线与反例](./24-trace-trials.md)，再重查地铜。

```powershell
python scripts/eda_skill.py plane-trial plan --snapshot paired/baseline.json --gerber paired/baseline.zip --net approved.net --policy plane.json --out-html preview.html
python scripts/eda_skill.py plane-trial run --project "Board/Board.eprj3" --net approved.net --policy plane.json --out-dir trial
python scripts/eda_skill.py plane-trial verify --dir trial --project "Board/Board.eprj3" --net approved.net --policy plane.json
python scripts/eda_skill.py plane-trial report --dir trial --out-html replay.html
```

- `run` 会重新采集，不信任前一步的预览。在满足几何方向的网络上，把同一段 45° 斜线沿水平或竖直方向平移，在原生网格取最多 17 个位置。先排除缺铜、边缘不足、异网间距不足和超长，再依次优先考虑更大的异网直线间距、更少线段及更小编号。最多试两个不同位置，不声称找到了全局最优。
- 仅试改顶层、两脚、等宽、整网无支路、无过孔、未锁定并且可保持长度的走线。差分对、等长组、共享电源网络和混合线宽要人工复核。为保护原件，必须使用未打开的本地 v4 文件工程和工程外的新输出目录。修改只发生在独立副本。不要单独调用内部 JS，也不要直接改 `.epcb2`。
- 每次先核对会话、PCB 和原铜线，检查飞线和 DRC。改线后重铺再查。保存重开后比较实际端点、线宽、逐段走线、地铜、焊盘、过孔、器件及原生受保护记录，检查原件未变。未通过的副本不会作为候选交付。
- 读取 `trial.json` 的 `selectedProject`，按相对路径找到获选工程。先复验，再把包含索引的整个工程目录另复制一份用于打开或继续画板。只复制 `.eprj3` 会丢失同级原理图、PCB 和面板文件。原封保存 `trial`。
- `verify` 用同版 Skill 在本地从工程文件、配对证据、网表和策略重算。建议加三个独立输入，省略时只能核对包内一致性。离线回放不重跑 EDA 的 DRC，摘要也无法代替签名。若材质、叠层或网表有变，重新采集。
- `check` 返回 0 表示该对满足几何条件，1 表示仍需复查。`run` 和 `verify` 的 0 表示 `keep` 或 `unchanged`，1 为 `reject`。`capture`、`scan`、`plan`、`report` 的 0 表示完成该操作。查看结果里的未判定项、`stop` 和 `shortlist`。所有命令的 2 表示参数、证据或客户端异常。可加 `--json`。

## 4. 在嘉立创里实际做了什么

在嘉立创 EDA 专业版 4.1.126 的本地文件工程中，从 [PulseLab D 版](./24-trace-trials.md)另做教学副本。原版 FOUT 已满足本次条件。为验证筛查是否真能发现问题，**只在副本的底层 GND_RETURN 铺铜边界做一个凹口**，没有切板框、开机械槽或改原始工程。此板是 TLC555 教学板，不用它证明高速接口性能。

复画时按原始绝对坐标，板框为 1000 × 700 mil。地铜外框从 (20,20) 到 (980,680) mil。在下边缘从 (328,20) 依次走 (328,162)、(250,162)、(250,20) mil，再接回原边界。重建、保存、关闭并重开。确认实际铜层上凹口边沿处于 x = 6.3500 和 8.3312 mm。FOUT 原线经过 y ≈ 2.5400 mm，线宽 0.254 mm。测出的缺铜段恰为 78 mil，即 1.9812 mm。

| 实画对照 | 中心缺口 mm | 边缘不足 mm | DRC 问题 / 飞线 | 决定 |
| --- | ---: | ---: | ---: | --- |
| `notch` 原走线 | 1.9812 | 2.6384 | 0 / 0 | 仅靠 DRC 未能发现跨缝 |
| 00，另行强制对照 | 0 | 0 | 3 / 0 | 预计与 DRV 重叠 0.0527 mm，实画产生间距问题，淘汰 |
| 06，另行对照 `edge` | 0 | 0.4497 | 0 / 0 | 中心线已避开缺口，边缘仍不足 |
| 03，`bridge` | 0 | 0 | 0 / 0 | 选择。保存重开仍符合条件 |
| 04 | 0 | 0 | 0 / 0 | 独立副本通过，保留为备选 |

17 个位置中 10 个跨缝，1 个边缘不足，1 个间距不足，5 个进入排序。03、04、05 的异网直线间距同为约 0.8114 mm，线段数相同，按编号试前两版。00 和 06 是另做的对照试验，不属于自动放行结果。03 的两个新拐点为 (11.794175, 2.5399924) 与 (8.7461827, 5.5879848) mm。FOUT 从两段改为三段，线长前后均约 12.5741 mm。J1.3 附近约 1.0565 mm 的端点避空仍记录在案。把选中版作为新输入再运行一次会得到 `unchanged`。

### 一个告警更少却没有被选中的方案

将上述 `scan` 命令中的文件名同时换成 `bridge`、`detour` 或 `mixed`，输出改用新名字。

- `bridge` 的 5 对提示都经过 V3V3 的 J1.1 附近。中心缺口约 1.3490 mm，属于端点单列范围。边缘不足为 1.6776 mm，超过 1.50 mm 上限，必须保留提示。自动移线会保护这个共用电源网络。
- `detour` 是独立教学对照。仅把 J1.1 原先的两段出线手动改成五段，先向上离开焊盘，再经 45° 转向接回原有连接点。重开后仍为 DRC 0、飞线 0，27 对的投影都不再报警。代价是 J1.1 到 C4.1 从 7.1786 变为 8.5109 mm，共用支路的 5 条路径各增加 1.3323 mm。**只多改了一段共用线**。没有电气收益证据，本次不保留这份改线。
- `mixed` 来自另一版 C。5 个过孔，部分电源支路线宽从 0.4064 变为 0.254 mm。逐段按实际线宽复核了 22 对，还有 5 对与 R1.1 有关的路径无法还原。回到原生视图检查端点、落在焊盘内的连接和铺铜。

## 5. 什么时候停

- 此版只识别矩形双层板、单个重建的底层实心参考铺铜、无保留孤岛、顶层器件及圆形通孔。底层额外走线只能属于参考网。顶层混合线宽只读。共享支路、敷铜连接和层间回流请在原生视图复查。
- 先在实心填充体内找参考网通孔焊环。若没有，另支持[PairLab](./26-pair-trials.md)实测的狭窄情形。板上没有过孔，所有参考网通孔焊盘为矩形、孔与焊盘同心，四条正交直辐条从各自焊环连续跨过避空轮廓到达实心铜。逐个比对原生填充、轮廓宽度、钻孔和连续性。缺一方向、断开、孔切断路径或形式不明均停止。仅计入已证明的连接，`thermalAnchors` 在此分支返回数量，不能据此推断整个铜面或高速回流质量。
- 解析范围为实测的嘉立创 4.1 正片、无镜像、毫米 4 位整数和 5 位小数的 Gerber，支持单个 G36/G37 区域、精确折返的内孔切入、直线和圆弧轮廓、辐条及配套镀通孔钻孔。切入处理参阅 [Ucamco Gerber 规范 2026.05 第 4.10.3 节](https://www.ucamco.com/en/gerber/downloads)。原生文件本例的铺铜边界单位为 mil，填充坐标单位为 10 mil。遇到其他坐标体系停止，不猜倍率。
- ZIP 限 32 MiB，单层限 8 MiB，轮廓和描边各有 2048 项限制，整板筛查最多 4096 对，另有几何运算量限制。超限时先按信号网筛查，再指定焊盘对。内层、槽孔、多块铜、网格铜、异形板或未知指令走人工复核。
- 只凭几何可以回答哪些信号下方存在未覆盖区。实际回流、时序、压降、阻抗与辐射还取决于叠层、频谱、介质和连接方式。检查完原生网表和制造层，再按[设计评审](./14-design-review.md)记录待验证项。需要实际证据时安排仿真或实测。

## 6. 交接前另查丝印、阻焊和钻孔

这里是独立的嘉立创实作。上面的 `plane-trial` 不检查丝印。以 03 为起点另存展示版 PulseLab F，恢复教学凹口之前的矩形地铜，重排 9 个位号，增加 3V3、GND、OUT、板名、名义频率和版号 6 个标记。63 段铜线、器件位置、焊盘和过孔保持原样。未变的 V3V3 端点仍需复查。

**先区分文字和封装图形。** 从同次导出取顶层丝印 GTO、顶层阻焊开窗 GTS 和镀通孔 DRL。按实际光圈展开丝印笔画、圆弧和实心区域，按开窗形状和实际孔径叠图。分别检查文字、极性符号、芯片方向和器件外框。嘉立创[封装编辑器的自动裁剪](https://prodocs.lceda.cn/cn/footprint/route-auto-trim-silkscreen/index.html)只处理折线，矩形、圆形需另查。参照 [JLCPCB 丝印与开窗说明](https://jlcpcb.com/blog/character-design-specifications)，发厂前确认所选工艺的实际能力，避免依赖 CAM 自动删除标记。

| 实画情况 | 发现 | 处理 |
| --- | --- | --- |
| 默认导出 | 文字离开窗最近约 0.672 mm，封装图形仍和开窗相交，U1 附近还有笔画经过钻孔 | 复查全层，不能只测文字 |
| 只去除 `ComponentSilkscreen` | 位号仍在，C4 极性和 U1 的 1 脚标志消失 | 淘汰 |
| 专用丝印副本 | 在顶层丝印另画 62 段折线并重开，导出时保留板级图形、文字和元件属性，排除原封装丝印 | 复核全部新笔画、标记和未改层，独立留存 |

[示例坐标与导出选项](../examples/pulselab/plane/legend-plan.json)按板左下为原点，向右、向上为正，单位 mm。示例中的 `width` 为完整线宽。嘉立创这次使用的折线 API 以 mil 传参，先除以 0.0254。核对 C4.1 对应正极、C4.2 对应负极、U1.1 的定位点、J1 方角和接口标记。换板或改布局后都必须重新定位。

这次在临时工程上用 `pcb_PrimitivePolyline.create` 添加无网络的第 3 层折线。保存重开后按[制造数据 API](https://prodocs.lceda.cn/cn/api/reference/pro-api.pcb_manufacturedata.getgerberfile.html)的对象列表导出。示例的顶层丝印离开窗、钻孔最近分别约 0.190 mm 和 0.274 mm。归档中其余 13 个成员逐项核对，实际用到的光圈按形状和尺寸比较，忽略生成时间与编号差异。用独立几何库按轮廓近似复算的结果只说明这份样例的图形关系，不能充当通用工艺下限。

**专用导出有复现条件。** 默认导出会重新带上封装丝印。把专用对象选择、配套副本、制造档和摘要一起交接。对需要长期维护的设计，优先在可编辑的封装副本里修正源图并重新核对所有受影响器件。不要把专用导出当成默认导出的替换文件，也不要把旧 GTO 拼入新修订的制造包。
