# 差分对布线与双线联动试修

两线终点等长时，仍要沿途比较。嘉立创 EDA 专业版 4.1.126 的 [PairLab](../examples/pairlab/P1-plan.json) 用四个三针排针制作两条通道。A 用于试修，B 锁定为对照。两层板尺寸 40.64 × 25.4 mm，顶层走线，底层铺 GND。此处只验证几何、连通性和设计规则。

## 离线复现

从 Skill 根目录执行。输出文件请选择新路径。

```powershell
$p = "examples/pairlab"
python scripts/eda_skill.py pair-trial list --snapshot "$p/wide.json" --net "$p/PairLab.net"
python scripts/eda_skill.py pair-trial compare --snapshot "$p/stagger.json" --gerber "$p/stagger.layers.zip" --candidate "$p/auto1.json" "$p/auto1.layers.zip" --candidate "$p/joined.json" "$p/joined.layers.zip" --net "$p/PairLab.net" --policy "$p/policy.json" --out-html pairs.html
python scripts/eda_skill.py pair-trial plan --snapshot "$p/wide.json" --gerber "$p/wide.layers.zip" --net "$p/PairLab.net" --policy "$p/policy.json" --out-html launches.html
```

打开 `pairs.html`，切换“定位最大差”和“看终点”。两条绕行错开的 `stagger` 在终点差为零，沿途最大累计差却有 0.73647 mm。按[示例策略](../examples/pairlab/policy.json)复核后，`joined` 两线各 35.13168 mm，最近边距 0.254 mm，沿途差为零。该策略只用于这个教学样板，换板须重新确认限值、引脚顺序、层叠与参考地。

## 在真实工程使用

保存并关闭源工程。独立核对原理图 Protel2 网表和嘉立创差分对管理器中的正负端。两条网络各限两端、顶层直线且无换层。需要双层板、一个已重铺的底层实心参考地、原生 DRC 和飞线均为零。试修仅适用于两端对齐、同宽、无分支、未锁定且没有等长或焊盘对分组的通道。无共同单调截面时，沿途差标为未判定。

```powershell
python scripts/eda_skill.py pair-trial capture --project Board/Board.eprj3 --net approved.net --reference GND --out-dir captured
python scripts/eda_skill.py pair-trial check --snapshot captured/baseline.json --gerber captured/baseline.zip --net approved.net --policy my-pair.json --out-html before.html
python scripts/eda_skill.py pair-trial run --project Board/Board.eprj3 --net approved.net --policy my-pair.json --out-dir trial
python scripts/eda_skill.py pair-trial verify --dir trial --project Board/Board.eprj3 --net approved.net --policy my-pair.json
```

`run` 最多试两个独立副本。查看 `trial/review.html` 和 `trial/trial.json`。仅 `keep` 指向可进一步评审的副本。原版已经满足条件时返回 `unchanged`，无合格候选时返回 `reject`，证据不足时返回 `stop`。不自动替换原件。
