# ORBIT / 60 LAB Rev.C · 采购与首件装配

**一块板共 255 个位置，对应立创商城 49 个商品编号。** 单板零损耗时，41 种的普通库存标记、整组数和分仓合计均可覆盖，按整组约 1,609 粒。另有 7 种普通渠道不足，1 种整批单位异常，合计 15 粒需要询料。实际装板仍按 255 个位置。库存采集于 **2026-12-28 北京时间 09:29–09:35 和 13:01–13:15**。未锁库、询价或下单。

[采购与首件工作台](index.html)能按板数和损耗重算。先筛“待复核”，按订单型号及包装逐项确认，再比对来料标签、生产批次和器件方向。采购表带工程与商城两列封装，详情保留原库字段。

[备料参考表](procurement.csv) · [商城与工程对照](catalog.csv) · [完整商品记录](catalog.json) · [来源字段](source-fields.json) · [原生 BOM](../Fab/Orbit60_BOM.csv) · [新增七种料的尺寸核对](lab.md)

## 先处理七项缺料和一个大包装

下表把立创商城普通料库存与同页贴片库存字段分开。后者可用于询问贴片产线，两栏不能相加。贴片字段留空表示页面未给数值。下面的渠道链接仅供核型号、批次和交期。分销商与原厂商店的页面状态均需重新确认。

| 位号 | 立创商品与制造商型号 | 普通库存原数 | 贴片字段 | 下一步 |
|---|---|---:|---:|---|
| J2 | [C20619471](https://item.szlcsc.com/22006304.html) · Würth 61300411821 | 0 | 0 | [同型方孔排母](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300411821/16608539)。按[原厂图](https://www.we-online.com/components/products/datasheet/61300411821.pdf#page=1)核 1×4、脚距 2.54、首末 7.62、孔径 1.02、壳高 8.5±0.15 mm |
| SW1–SW3 | [C221874](https://item.szlcsc.com/222304.html) · C&K PTS645SL43-2LFS | 0 | 0 | [同型按钮](https://www.digikey.com/en/products/detail/c-k/PTS645SL43-2-LFS/1146755)。含空格的 `-2 LFS` 是另一种排版，仍需核对直插四脚、6×6、自由高度 4.3 mm 和操作力 |
| U8 | [C15134](https://item.szlcsc.com/15808.html) · ST LIS3DHTR | 0 | 0 | [ST 商店](https://estore.st.com/en/lis3dhtr-cpn.html)的旧快照显示缺货，向[同型渠道](https://www.mouser.com/en/ProductDetail/STMicroelectronics/LIS3DHTR?qs=6la6oa3D8xzhXYax3cEo4w%3D%3D)核批次及交期。不得凭 0x33 ID 代换 LIS2DH12、LIS3DE 或其他型号 |
| U6 | [C2909890](https://item.szlcsc.com/3188621.html) · Sensirion SHT40-AD1B-R2 | 0 | 5,893 | 先询贴片库存，或查[同型渠道](https://www.digikey.com/en/products/detail/sensirion-ag/SHT40-AD1B-R2/13532084)。核 0x44 与四外脚钢网，禁用原库中心开窗 |
| C1、C10、C15、C40 | [C15849](https://item.szlcsc.com/16531.html) · Samsung CL10A105KB8NNNC | 0 | 11,783,046 | 先询贴片库存，或查[同型渠道](https://www.digikey.com/en/products/detail/samsung-electro-mechanics/CL10A105KB8NNNC/3887518)。0603 英制、1 µF、50 V、X5R、±10%，要核偏压后的容量 |
| R19 | [C520869](https://item.szlcsc.com/537864.html) · JCHL GL5528(10-20) | 6 | 6 | `sold_out`，10 粒一组，可用整组为 0。保留原号，候选 C10081 按下栏审签 |
| R30、R31、R45 | [C22859](https://item.szlcsc.com/23586.html) · 0603WAF100JT5E | 0 | 4,368,388 | 询同码贴片或[同码小批](https://www.lcsc.com/product-detail/C22859.html)。**10 Ω，禁用 C22775 的 100 Ω**。取样输入及模拟电源滤波均受影响 |
| U14 | [C97521](https://item.szlcsc.com/98729.html) · W25Q128JVSIQ | 30,000 | 未列 | 单板 1 颗，原始记录只有 1 组，组粒数与最少购买字段均为 30,000。单独询[同码小批](https://www.lcsc.com/product-image/C97521.html)，核 S 型 208 mil 与交付包装，暂不计入可采购数量 |

**U13 仅够一块无损耗样板。** [C49851](https://item.szlcsc.com/50860.html) 的普通与贴片字段各为 1，不能据此承诺 2 颗。多做一块或计入任何正损耗率都要优先确认同订货号 INA226AIDGSR。选型复查用 [TI 原厂手册](https://www.ti.com/lit/ds/symlink/ina226.pdf)。

另留意 U4 [DS3231SN#](https://item.szlcsc.com/766567.html) 普通与贴片字段均为 25，分仓列表合计仅 6，按批备料前需向商城复核。U1 [STM32F103C8T6](https://item.szlcsc.com/9243.html) 普通字段为 87。U7 已采用 [BMP581](https://item.szlcsc.com/6186766.html)，普通字段为 24,841。不要把旧款 [BMP280](https://item.szlcsc.com/84455.html) 装到 U7，两者的焊盘、地址与协议不同。

## R19 候选须单独签核

[原码 C520869](https://item.szlcsc.com/537864.html)和[候选 C10081](https://item.szlcsc.com/10620.html)均列晶创和立 GL5528(10-20)。两页指向同一[厂家尺寸图与分档表](https://atta.szlcsc.com/upload/public/pdf/source/20200417/C515010_C10502EF7F431E893A7F20DB83F527F0.pdf#page=1)。文件内容逐字节相同。两份离线器件的封装源标识、3D 模型标识、孔位和铜盘尺寸相同。候选页原数 74,737，未写入备料清单。

- 外形 5.1±0.2 × 4.3±0.2，高 ≤2.4 mm，脚径 0.50 mm、脚距 3.4 mm。工程孔径 0.762 mm，标称单侧间隙 0.131 mm，需留意成品孔、弯脚和装配偏差。
- **10 lx 亮阻下限有差异。** 两个国内商品页中，C520869 写 10–20 kΩ，C10081 写 8–20 kΩ。共用厂家图为 8–20 kΩ，不能把后缀 10-20 当成精密分档。3.3 V 下，经 R13 标称 10 kΩ，PA0 在这一光照条件下约 1.10–1.83 V，理想 12 位码约 1365–2275。按到货批次复测，遮挡 LED 自照。产品只作相对亮度控制。
- **环保信息冲突。** C10081 的离线器件名称带“不环保”字样，两个国内商品页的 `isEnvironment` 都为 true。[海外原码](https://www.lcsc.com/product-detail/C520869.html)与[海外候选](https://www.lcsc.com/product-detail/C10081.html)的 RoHS 证书相关字段都为空。现有信息不足以证明任一批次符合环保要求。向制造商或供方索取对应批次的材料声明、适用法规和检验记录，经项目质量负责人签核后再决定是否变更。不能只凭同一张手册或同孔位放行。

[两种代码的对照记录](R19-review.json)包含国内外页面、核查时间、手册 SHA-256、物料说明、封装源、模型与焊盘。海外数据独立记录于 12 月 27 日至 28 日，未并入上表。[候选商品参数](R19-C10081.json)单列供审查。

## 从清单到工序

1. **区分料号、封装名和本项目落地焊盘。** [两份网表和坐标核对](crosscheck.json)把位号逐一对应到立创码、制造商、型号及供应商封装字段。48 款有封装文字，BT1 的字段为 `-`。它在[立创规格页](https://item.szlcsc.com/datasheet/BS-12-B2AA002/1049687.html)和[结构图](https://atta.szlcsc.com/upload/public/pdf/source/20201231/C964721_199C6EC0B9FA2987F2BCCA5E127C88A0.pdf)有明确的卧式 SMT 外形。U6、U7、J4 须按工程实装焊盘审核，详见[接线与局部封装](selection.md)。同名 R0603 与 SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL 各有两个不同工程封装 ID，复查须按工程 ID 及原库 UUID 区分。35 个封装名对应 37 个嵌入定义。
2. **核对工艺。** [贴片坐标表](../Fab/Orbit60_PickAndPlace.csv)中 244 位为 `SMD=Yes`，11 位为 `No`。其中 J1、J4 同时有表贴焊端与通孔壳脚，必须在钢网、贴装及补焊工序中明确安排。其余 9 个直插件为 BZ1、J2、J3、J5、R19、SW1–SW3、U10。核回流曲线、开袋时长、烘烤条件和载带方向，特别留意灯珠、湿敏器件及通气孔。

   **钢网方案只选一套。** 本版原生 Gerber 的 805 个器件焊盘在阻焊层均有对应开口，763 个表贴盘在锡膏层都有开口。J1、J4 各四个通孔壳脚也有锡膏图形，原生合计 771 处。若装配厂确认通孔后焊，改用去除这八处的 763 开口钢网，保留信号和电源焊端。采用原生版前请厂方确认通孔回流工艺、孔槽容积、锡量及回流曲线。勿叠加两套文件或同时启用自动补窗。开口计数不能替代成品槽填锡与机械强度检查。

3. **核对封装变体。** D65 的[器件手册](https://atta.szlcsc.com/upload/public/pdf/source/20161024/1477288446905.pdf#page=3)标 SOD-123，库名含 SOD-123F。先量实际脚跨度、端头和焊盘覆盖，带色带的 K 端接 V3V3。D61 红色故障灯的 1 脚为阳极。D62–64、D67–72 为 [TI DYA](https://www.ti.com/lit/ds/symlink/tpd1e10b06.pdf#page=1) 双脚，SOT-5X3 与 SOD-523 均见于该订货号的资料，不能换成 DPY。U10 的库名含 TSOP38236，装配按 **TSOP38238、38 kHz** 和[折脚详图](../Mechanical/README.md)。
4. **先装通用件，再验关键工序。** 抽看一颗灯的 1 脚与 D1–D60 的旋转表，核对首尾链路。U6 下方无中心铜盘或锡膏，U7 下方整体阻焊退开并保留 10 个独立锡膏窗。U8 查方向和焊接质量。U13 先按 TI DGS 图核脚距和趾端覆盖。U14 宽体和 U15 窄体分盘上料。J5 干插后首脚对方盘。插接电池、屏幕和调试线之前执行[断电检查](bench.md)。
5. **分清交付边界。** 原生 BOM 中 BT1 是座子，J2 是排母。另选一次性 CR1220、3.3 V 四线 SSD1306、配套 5 V 适配器与线缆、SWD 工具和两根母对母回环跳线。J5 六针排针已在 BOM 内，跳线另备。若做桌面支架，另按[五金清单](../Stand/README.md)备料。请同时向装配厂确认损耗、最小上机量、混装收费、加收开模项及分板方式。

## 留档与复算

[来源字段](source-fields.json)按商品编号保存商品页型号、封装、参数、来源网址、页面摘要和采集时间。48 种取国内商品详情页，BT1 取同站点规格书内的商品记录。44 个手册地址来自商城，5 个指向 TI 或 Würth 原厂。U13 的商城手册原值为空，核对资料单列 TI 链接。新增 7 份资料另附文件 SHA-256 和原始包装字段。外部站点与厂家图纸可能修订，记录中的摘要不证明当前网页内容。

普通库存原数取 `productRecord.stockNumber`，贴片字段取 `webData.smtStockNumber`，产品状态看 `productCycle`。C97521 的 `productStockStatus` 为空，`hasStockNow` 为 yes，`validStockNumber` 为 1，`theRatio` 与 `minBuyNumber` 均为 30,000，`minWholeNumber` 为 2,000。不同包装字段含义不同，须由供方确认实际拆零与最小起订。

采购表“单板整组参考”仅作数学复核，按需求向上取整到 `theRatio` 的倍数，普通可估采购列只统计可覆盖的行。询料列保留未解决的实际片数。多板时先按物料汇总用量，加损耗再向上取整，最后计算整组。分仓合计不足时需人工复核。贴片库存不抵普通采购缺口。

在本目录使用 Python 3.10 或更高版本复验。脚本只读，离线运行，不访问商城或调用 EDA。

```text
python crosscheck.py
python crosscheck.py --catalog-only
python crosscheck.py --project ../Project/Orbit60Lab
```

默认核两份 Protel 网表、原生 BOM、坐标表、商品来源、备料表及参考网络。`--catalog-only` 供无导出件时复查快照，结果会单独标记。`--project` 接收含 10 页 .esch2 的工程目录或 ZIP，按嵌入器件和封装 ID 核对原库来源及新增 7 种焊盘定义。`--snapshot` 可另加设计时的 `routed.json`，检查全板 805 个焊盘、NC、实际位置、孔槽和背面测点。[随包结果](crosscheck.json)保留复核摘要，详细脚位与新增焊盘尺寸见 [reference.json](reference.json)。检查不能证明当前可售量、来料真伪、实物功能或量产合格。
