#!/usr/bin/env python3
"""
skill_router.py - Bilingual Smart Tool Discovery (`find`) & Scenario Audit Macro Suite (`suite`) (`eda_skill.py find`).

Solves Agent tool-selection overhead across 160+ subcommands:
  - `find <query>`: Maps Chinese/English hardware symptoms & keywords (e.g. "LDO发烫", "BGA", "铺铜", "光耦", "ECO", "串扰")
                    to the top-N most relevant `eda_skill.py` subcommands with ready-to-run command hints.
  - `suite --profile <power|sch|board>`: Runs a curated scenario-level multi-tool audit pack
                    in one command and prints a unified PASS/FAIL scorecard.

Usage:
  python scripts/skill_router.py find "LDO发烫"
  python scripts/skill_router.py suite --profile power --spec examples/esp32-s3-epaper/design_spec.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent

CN_SYNONYMS: dict[str, list[str]] = {
    "发烫": ["thermal", "ldo", "tj", "heatsink", "cool", "reg-calc"],
    "发热": ["thermal", "ldo", "tj", "heatsink", "cool", "reg-calc"],
    "散热": ["thermal", "cool", "heatsink", "copper", "fan"],
    "铺铜": ["pour", "pcb-pour", "plane", "copper", "gnd"],
    "飞线": ["ratline", "pcb-pour", "route", "stitch"],
    "真线": ["sch-wire", "intra-module", "wire", "router"],
    "导线": ["sch-wire", "wire", "route", "trace"],
    "光耦": ["opto", "opto-calc", "ctr", "isolator"],
    "继电器": ["relay", "relay-calc", "flyback", "coil"],
    "蜂鸣器": ["buzzer", "buzz-calc", "piezo", "spl"],
    "晶振": ["xtal", "crystal", "rtc", "ppm", "xtal-calc", "xtal-tune"],
    "串扰": ["xtalk", "crosstalk", "3w", "next"],
    "回流": ["ret-path", "return-path", "emi", "split-plane"],
    "钢网": ["stencil", "stencil-calc", "paste", "aperture"],
    "阻焊": ["sm-bridge", "soldermask", "dam", "bridge"],
    "丝印": ["silk", "silk-dfm", "silkscreen"],
    "邮票孔": ["stamp-hole", "castellated", "half-hole"],
    "金手指": ["gold-finger", "bevel", "enig"],
    "安装孔": ["mount-hole", "screw", "m3", "keepout"],
    "槽孔": ["slot-dfm", "slot", "milling"],
    "孔环": ["annular", "annular-calc", "via", "aspect"],
    "测试点": ["tp-dfm", "testpoint", "ict", "pogo", "jig"],
    "霍尔": ["hall", "hall-calc", "magnet", "ndfeb"],
    "超级电容": ["scap-calc", "supercap", "backup", "rtc"],
    "掉电": ["wdt-calc", "holdup", "brownout", "flash"],
    "复位": ["rst-calc", "reset", "supervisor", "por"],
    "电平转换": ["lvl-shift", "bss138", "shifter", "divider"],
    "电感": ["ind-sat", "inductor", "saturation", "buck", "dcdc"],
    "采样": ["csa-calc", "shunt", "ina", "adc", "adc-noise"],
    "噪声": ["adc-noise", "enob", "vref", "emi", "snubber"],
    "改版": ["eco", "eco-run", "eco-plan", "lock", "diff"],
    "缺料": ["stock", "auto-swap", "swap", "bom", "jlc"],
    "换料": ["auto-swap", "swap", "bom", "pinout"],
    "仿真": ["spice", "spice-sim", "ngspice", "netlist"],
    "自愈": ["live-run", "orchestrator", "remediate"],
    "草案": ["draft-check", "trial-draft", "coverage", "pipeline"],
    "草案完整性": ["draft-check"],
    "草案验收": ["draft-check", "coverage"],
    "草案清单": ["draft-check"],
    "draft integrity": ["draft-check"],
    "draft manifest": ["draft-check"],
    "试修": ["trial-netlist", "trial-placement", "trial-schematic", "trial-handoff"],
    "修复": ["trial-netlist", "trial-placement", "trial-schematic", "trial-handoff", "remediate"],
    "交付文件": ["trial-handoff", "coverage"],
    "交付包": ["trial-release", "release"],
    "制造包": ["trial-release", "release"],
    "打包": ["trial-release", "release"],
    "验包": ["release"],
    "贴片包": ["trial-release", "release"],
    "发厂包": ["trial-release", "release"],
    "收件": ["release"],
    "发厂": ["trial-release", "release", "fab-audit"],
    "贴片交付": ["trial-release", "release", "fab-audit"],
    "投板包": ["trial-release", "release"],
    "交给工厂": ["trial-release", "release"],
    "给工厂贴片": ["trial-release", "release"],
    "发给工厂": ["trial-release", "release"],
    "发给板厂": ["trial-release", "release"],
    "代工厂": ["trial-release", "release"],
    "贴片文件": ["jlc-prep", "fab-audit", "cpl"],
    "gerber交付": ["trial-release", "release"],
    "smt delivery": ["trial-release", "release"],
    "delivery zip": ["trial-release", "release"],
    "验收压缩包": ["release"],
    "核对压缩包": ["release"],
    "交接复验": ["trial-handoff", "coverage"],
    "线束": ["harness", "trial-handoff", "coverage"],
    "固件漂移": ["trial-handoff", "fw-scaffold"],
    "网表": ["netlist", "trial-netlist", "erc"],
    "补线": ["trial-netlist", "trial-schematic", "sch-wire"],
    "布局": ["pcb-place", "layout", "trial-placement"],
    "碰撞": ["trial-placement", "layout"],
    "重叠": ["trial-placement", "layout"],
    "贴片坐标": ["eco-diff", "layout", "jlc-prep"],
    "物料清单": ["bom-diff", "bom-risk", "cross-check"],
    "差异": ["bom-diff", "eco-diff"],
    "锁定": ["lock-check", "lock", "eco-diff"],
    "投板": ["gate", "fab-audit", "pcb-signoff"],
    "打样": ["gate", "fab-audit", "jlc-prep"],
    "原理图": ["sch-signoff", "sch-multipg", "trial-schematic"],
    "漏接": ["sch-parts", "trial-schematic", "netlist"],
    "电源脚": ["sch-parts", "sch-erc"],
    "回填": ["trial-schematic", "pipeline"],
    "重建草案": ["pipeline"],
    "漏画": ["coverage"],
    "需求核对": ["coverage"],
    "功能缺失": ["coverage"],
    "需求覆盖": ["coverage"],
    "一键": ["pipeline"],
}


def _load_commands() -> dict[str, tuple[str, str]]:
    sys.path.insert(0, str(SCRIPTS_DIR))
    import eda_skill  # type: ignore
    return dict(eda_skill.COMMANDS)


def _bypass_query(compact: str, compare_layouts: bool) -> bool:
    text = compact.replace("-", "").replace("_", "")
    if any(term in text for term in ("bypasstrial", "looplab", "去耦双线", "旁路双线")):
        return True
    if any(term in text for term in ("丝印", "silkscreen", "gerber", "顶层文字")) and any(
        term in text for term in ("字高", "文字高度", "文字太小", "笔画", "字太小", "字形",
                                  "textheight", "letterheight", "strokewidth")
    ):
        return True
    if any(term in text for term in ("gerber", "gto", "gts", "出图")) and any(
        term in text for term in ("丝印压", "文字间距", "丝印间距", "丝印与阻焊", "丝印重叠",
                                  "丝印文字", "silkscreenoverlap", "legendclearance")
    ):
        return True
    if any(term in text for term in ("去耦", "退耦", "旁路电容", "bypasscap", "decoupl")):
        if any(term in text for term in ("回流", "平移", "位置", "摆放", "试修", "摆位", "靠近", "移动",
                                          "放多近", "焊盘间距", "placement", "return", "move", "pinspacing")):
            return True
        return not compare_layouts and any(term in text for term in (
            "走线", "线长", "缩线", "布线", "布局", "挪", "间距", "绕远", "布置", "复验", "layout", "rout", "length"))
    return False


def _pair_query(compact: str) -> bool:
    text = compact.replace("-", "").replace("_", "")
    if any(term in text for term in (
        "pairlab", "pairtrial", "differentialpairrouting", "pairskew", "uncoupledlength",
        "differentialpairgap", "diffpairgap", "沿途线长差", "局部线长差", "差分走线复验",
        "差分对邻线", "邻线并行长度", "pairparallel", "parallelwatch",
    )):
        return True
    return (any(word in text for word in ("差分对", "差分线", "差分走线", "differentialpair", "diffpair"))
            and any(word in text for word in ("长度", "线长", "等长", "间距", "布线", "极性", "分开",
                "偏斜", "对内", "试修", "检查", "比对", "复验", "耦合段", "走线", "间隙",
                "平行", "并行", "伴行", "parallel", "length", "route", "spacing", "uncoupled", "check", "skew", "compare")))


def _plane_query(compact: str) -> bool:
    text = compact.replace("-", "").replace("_", "")
    if any(term in text for term in (
        "地铜缺口", "参考面缺口", "参考面覆盖", "参考平面覆盖", "跨分割", "走线跨缝", "参考面中断",
        "回流中断", "回流断点", "信号跨缝", "地平面开槽", "等长移线", "等长挪线", "移拐点",
        "planetrial", "groundplaneoverlap", "returnpathdiscontinuity", "referencesplit",
        "planecoverage", "interruptedreturnpath", "crossingaplanesplit",
    )):
        return True
    return (any(term in text for term in ("走线","信号","时钟","地铜","铺铜","参考面","地平面","参考平面"))
            and any(term in text for term in ("下面有没有地", "下方有地", "下方有没有地", "断开", "跨缝",
                "跨过缝","跨槽","跨过槽","跨越分割","跨过分割","缺口","连续性","连续吗","覆盖不足","跨空洞")))


def _series_query(compact: str) -> bool:
    q = compact.replace("-", "").replace("_", "")
    if any(k in q for k in ("seriestrial", "serieslab", "源端串阻", "串阻试位", "串阻摆位", "线宽越界长度",
                             "ipcd356", "ipc网表核对", "ipc走线", "ipc线段", "同板路径筛选", "同板筛选",
                             "线宽超限长度", "widthspan", "seriesresistorplacement", "sourcetermination")):
        return True
    link = any(k in q for k in ("串联电阻", "串阻", "串联端接", "串联终端", "seriesresistor", "xnet"))
    if link and any(k in q for k in ("源端", "驱动端", "放哪", "靠近", "位置", "挪", "平移", "移到", "负载侧",
                                     "支路", "两段", "输出端", "离输出", "多远", "source", "driver",
                                     "位置优化", "placement", "move", "distance", "howfar")):
        return True
    pcb = any(k in q for k in ("pcb", "电路板", "焊盘", "走线", "网络", "线宽", "测试点", "铜线", "引脚",
                                "driver", "trace", "route", "xnet", "串阻", "信号", "jlceda"))
    return pcb and any(k in q for k in ("支线", "残线", "支桩", "支路长度", "岔点", "stub", "窄段", "颈缩长度",
                                         "线宽出窗", "线宽越界", "线宽异常段", "neckdown", "narrowsection",
                                         "窄线加宽", "越界线宽", "分支长度", "多条路径同时", "同时满足多条路径"))


def _trace_query(compact: str) -> bool:
    if compact == "路径长度" or any(word in compact for word in (
        "局部重布", "走线试修", "旁路路径", "去耦走线", "两脚之间", "焊盘对", "引脚间距与走线", "换层次数",
        "引脚路径", "点到点走线", "串阻路径", "tracetrial", "tracelength", "tracepath", "pinpair",
        "shortentrace", "shortenroute", "bypasspath",
    )):
        return True

    # Allow either word order. Length and end-to-end paths alone can refer to software.
    if any(word in compact for word in ("端到端测试", "端到端延迟", "多长时间", "脉冲宽度")):
        return False
    pins = re.findall(r"[a-z]{1,5}\d+(?:\.[a-z]?\d+|(?:的第?|第)\d+号?脚)", compact)
    trace = any(word in compact for word in (
        "走线", "信号线", "复位线", "时钟线", "这条线", "这段线", "这根线", "xnet", "串阻", "串联电阻",
    )) or len(pins) >= 2
    board_path = any(word in compact for word in (
        "pcb", "板上", "全板", "电路板", "焊盘", "引脚", "mcu", "单片机", "芯片", "连接器",
    )) and any(word in compact for word in ("端到端", "路径", "条线", "线长", "布线", "网络"))
    return (trace or board_path) and any(word in compact for word in (
        "缩短", "改短", "拉直", "走短", "短一点", "更短", "绕路", "绕远", "绕了远路", "绕弯", "绕行",
        "最绕", "太绕", "太长", "多长", "长度", "线长", "多少毫米", "多少mm", "换层",
    ))


def find_tools(query: str, limit: int = 6) -> list[dict]:
    cmds = _load_commands()
    q_low = query.strip().lower()
    if not q_low:
        return []
    package_query = any(term in q_low for term in (
        "交付包", "制造包", "投板包", "贴片包", "发厂包", "release", "delivery zip", "factory zip",
    ))
    action = ""
    if package_query and any(term in q_low for term in ("比较", "对比", "比对", "差异", "区别", "compare", "diff")):
        action = " compare"
    elif "验包" in q_low or (package_query and any(term in q_low for term in ("验收", "收件", "验真", "verify"))):
        action = " verify"
    compact = re.sub(r"\s+", "", q_low)
    plan_query = any(term in compact for term in (
        "测试计划", "上电计划", "实测计划", "上电检查表", "生成上电测试表", "benchplan", "testplan", "bringupplan",
    ))
    bench_query = any(term in compact for term in (
        "实测记录", "实测工作台", "实测表", "实测数据", "实测结果", "上电记录", "上电测试表", "测试读数", "台架记录",
        "实测csv", "测量记录", "测试日志", "测试记录", "扫描结果", "多板核对", "批量实测", "批次实测",
        "板号清单", "板号重复", "重复板号", "核对板号", "板号串了", "benchlog", "bench_test_log", "benchrecord",
        "benchreading", "benchresult", "measurementlog", "measurementrecord", "benchworksheet", "boardserial",
    )) or ("实测" in compact and not plan_query)
    retest_query = any(term in compact for term in (
        "初测对比", "对比实测", "比较实测", "比较两次测试", "对比两次测试", "comparebench", "comparereadings",
        "comparemeasurements", "compareboardmeasurements", "复验实测副本",
    )) or (("复测" in compact or "retest" in compact) and (bench_query or not any(
        t in compact for t in ("网表", "交付包", "布局", "netlist", "placement", "gerber"))))
    draft_query = "草案" in q_low or "draft" in q_low
    review_query = any(term in compact for term in (
        "评审清单", "评审记录", "评审工作台", "评审进度", "评审表", "审查清单", "审查记录", "设计检查表",
        "设计评审", "评审依据", "评审缺依据", "评审人", "reviewevidence", "missingreviewnotes",
        "reviewchecklist", "reviewrecord", "reviewworkbench", "reviewprogress", "designreview",
    )) or compact == "评审"
    # Requests about both the review and physical boards need the combined
    # check. Keep factory ZIPs and stand-alone trial receipts on their own routes.
    joint = (review_query or "评审" in compact) and (
        bench_query or retest_query or "板号" in compact or "bench" in compact or "measurements" in compact)
    manufacturing = package_query or any(t in compact for t in ("发厂", "贴片", "工厂", "gerber", "pcba"))
    handoff_query = "handoff.json" in compact or (not manufacturing and (
        joint or compact in ("交接", "收件复验", "handover") or any(term in compact for term in (
            "工程交接", "交接工程", "工程移交", "设计交接", "草案交接", "收件重建", "交接档案", "交接文件",
            "交接包", "交接单", "交接核对", "交接前核对", "团队交接", "严格交接", "一键交接", "交接总览",
            "交接给同事", "发给同事", "同事打包的工程", "projecthandoff", "designhandoff", "projecthandover",
            "designhandover", "engineeringhandoff", "senddrafttoteammate",
        ))))
    trial_review = any(term in compact for term in ("试修报告", "试修目录", "重放试修", "复核试修", "复验试修", "replaytrial"))
    trial_review |= draft_query and any(term in compact for term in ("收件", "复验", "重放", "recheck", "replay"))
    lost_wiring = (draft_query or not any(term in compact for term in ("网表", ".net", "netlist"))) and any(term in compact for term in (
        "断线", "漏接", "漏连", "缺页", "丢页", "恢复图页", "找回图页", "图页丢失", "恢复引脚", "还原引脚",
        "恢复端点", "还原端点", "restorepins", "restorepages", "lostsheet", "missingpins", "missingpage",
    ))
    inspect_wiring = lost_wiring and any(term in compact for term in (
        "定位", "诊断", "检查", "哪里", "哪些", "只读", "diagnos", "locate", "inspect", "check",
    ))
    recover_exports = any(term in compact for term in (
        "恢复网表", "网表丢失", "网表损坏", "恢复bom", "bom丢失", "bom损坏", "recovernetlist", "recoverbom",
    ))
    repair_draft = recover_exports or (draft_query and any(term in q_low for term in (
        "试修", "修复", "恢复", "抢救", "丢失", "损坏", "repair", "recover", "fix",
    )))
    fit_query = any(term in compact for term in (
        "fit.json", "机械改版", "板框改版", "调整板框", "更改板框", "板框尺寸", "孔位", "改安装孔", "安装孔位置",
        "接口换边", "接口位置", "板边接口", "usb换边", "usb-c换边", "外壳适配", "机械工作台", "定位模板",
        "打印模板", "实尺寸", "1:1打印", "boardfit", "mountingpattern", "fitcheck", "printtoscale",
    ))
    fit_edit = fit_query and any(v in compact for v in ("试修", "试改", "改版", "修改", "移动", "换边", "调整", "apply", "trial"))
    expanded_tokens = re.findall(r"[a-z0-9]+", q_low)
    compare_layouts = any(word in compact for word in ("布线", "布局", "ai画板", "快照")) and any(
        word in compact for word in ("比较", "对比", "比选", "比对", "选版", "多版", "两版", "几版", "哪版", "哪一版"))
    trace_trial = not compare_layouts and _trace_query(compact)
    via_trial = any(s in compact for s in (
        "回流过孔", "换层回流", "回流孔", "伴随地孔", "vialab", "returnvia", "return-via", "stitchingvia"
    )) or (any(s in compact for s in ("换层", "四层", "过孔", "via")) and
           any(s in compact for s in ("地孔", "缝合孔", "过孔回流", "跨层回流", "returnpath")))
    series_trial = _series_query(compact)
    plane_trial = _plane_query(compact)
    pair_trial = _pair_query(compact)
    bypass_trial = _bypass_query(compact, compare_layouts)
    reexport = any(k in compact for k in ("gerber", "制造层", "光圈", "两次出图")) and any(
        k in compact for k in ("重导", "重复导出", "重新导出", "再次导出", "两次出图", "光圈编号",
                               "reexport", "re-export", "repeatedexport")
    )
    compare_saved = (any(term in compact for term in ("保存后", "保存重开", "重新打开", "重开", "reopen")) and
                     any(term in compact for term in ("丢线", "少线", "掉线", "少了", "丢失", "飞线", "走线",
                                                       "线段", "铜线", "布线", "快照", "trace", "track", "ratline")))
    layout_proposals = compare_layouts or any(word in compact for word in (
        "ai画板", "ai布局", "智能布线", "ai布线", "多版布线", "布线对比", "候选布局", "对比布局", "比较布局",
        "选版", "多版比较", "布线比选", "对比布线", "过孔上限", "比较走线", "走线对比", "快照对比",
        "布线方案", "布局比选", "候选板", "layoutcompare", "comparelayout", "comparepcb", "aipcb",
    ))
    lanqiao_query = any(word in compact for word in (
        "蓝桥杯", "蓝桥嵌入式", "lanqiao", "ct117e", "嵌入式竞赛", "嵌入式真题", "嵌入式省赛", "嵌入式国赛",
    ))
    for cn, syns in CN_SYNONYMS.items():
        if cn in q_low:
            expanded_tokens.extend(syns)

    scored: list[tuple[int, str, str, str]] = []
    for name, (script, desc) in cmds.items():
        hay = f"{name} {script} {desc}".lower()
        score = 0
        if name == q_low:
            score += 100
        if name == "trace-trial" and trace_trial:
            score += 235
        if name == "return-via" and via_trial:
            score += 355
        if name == "series-trial" and series_trial:
            score += 300
        if name == "plane-trial" and plane_trial:
            score += 270
        if name == "pair-trial" and pair_trial:
            score += 290
        if name == "bypass-trial" and bypass_trial:
            score += 310
        if name == "gerber-diff" and reexport:
            score += 330
        if name == "layout-compare" and (layout_proposals or compact in ("快照", "过孔", "pcb快照", "自动布线")):
            score += 180
        if name == "layout-compare" and compare_saved:
            score += 260
        if name == "lanqiao" and lanqiao_query:
            score += 200
        if name == "release" and action:
            score += 45
        if name == "handoff" and handoff_query:
            score += 220
        if name == "review-ui" and review_query:
            score += 110
        if name == "bench-check" and (bench_query or retest_query):
            score += 125 if bench_query else 20
        if name == "testplan" and plan_query:
            score += 140 if not bench_query or "生成" in compact else 35
        if name == "trial-retest" and retest_query:
            score += 160
        if name == "trial-draft" and repair_draft:
            score += 55
        if fit_query and not (trial_review or lost_wiring):
            if name == "fit":
                score += 110
            if name == "trial-draft" and fit_edit:
                score += 135
        if name == "draft-check" and trial_review and not (repair_draft or lost_wiring):
            score += 80
        if lost_wiring and name in ("trial-draft", "draft-check"):
            score += 105 if (name == "draft-check") == inspect_wiring else 24
        if name == "draft-check" and draft_query and not repair_draft and any(
                word in q_low for word in ("验收", "校验", "核对", "混版", "检查", "verify", "check")):
            score += 30
        if name.startswith("trial-") and name in expanded_tokens and any(word in q_low for word in ("修复", "试修", "补线", "repair", "fix", "碰撞", "重叠")):
            score += 18
        if q_low in name.lower():
            score += 20
        if q_low in hay:
            score += 10
        for tok in expanded_tokens:
            if tok == name.lower():
                score += 15
            elif tok in name.lower():
                score += 8
            elif tok in hay:
                score += 4
        if score > 0:
            scored.append((score, name, script, desc))

    scored.sort(key=lambda x: (-x[0], x[1]))
    return [
        {
            "subcommand": name,
            "script": script,
            "score": sc,
            "description": desc,
            "usage": f"python scripts/eda_skill.py {name}{action if name == 'release' else ''} --help",
        }
        for sc, name, script, desc in scored[:limit]
    ]


def run_suite(profile: str, spec_path: Path | None, plans: list[Path]) -> dict:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    checks: list[tuple[str, list[str]]] = []

    if profile == "power":
        if not spec_path or not spec_path.exists():
            return {"passed": False, "error": "--spec is required for --profile power", "results": []}
        checks = [
            ("spec_budget_audit", ["spec_budget_audit.py", "--spec", str(spec_path)]),
            ("power_tree_audit", ["power_tree_audit.py", "--spec", str(spec_path)]),
            ("power_seq_audit", ["power_seq_audit.py", "--spec", str(spec_path)]),
        ]
    elif profile == "sch":
        if not plans:
            return {"passed": False, "error": "--plans is required for --profile sch", "results": []}
        p_strs = [str(p) for p in plans]
        checks = [
            ("sch_module_wire_router", ["sch_module_wire_router.py", "audit", "--plans", *p_strs]),
            ("sch_multipg_audit", ["sch_multipg_audit.py", "--plans", *p_strs]),
            ("sch_net_naming_audit", ["sch_net_naming_audit.py", "--plans", *p_strs]),
        ]
    else:  # compliance / board readiness
        if not spec_path or not spec_path.exists():
            return {"passed": False, "error": "--spec is required for --profile board", "results": []}
        checks = [
            ("pinmux_audit", ["pinmux_audit.py", "--spec", str(spec_path)]),
            ("emc_esd_audit", ["emc_esd_audit.py", "--spec", str(spec_path)]),
            ("compliance_audit", ["compliance_audit.py", "--spec", str(spec_path)]),
        ]

    results = []
    for name, argv in checks:
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / argv[0]), *argv[1:]],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
        )
        lines = [ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
        results.append({"check": name, "passed": proc.returncode == 0, "summary": lines[-1] if lines else f"rc={proc.returncode}"})

    all_ok = all(r["passed"] for r in results)
    return {"passed": all_ok, "profile": profile, "results": results}


def main() -> int:
    ap = argparse.ArgumentParser(description="Bilingual smart tool router & scenario-level audit suite runner")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_f = sub.add_parser("find", help="Find the best eda_skill.py subcommand(s) by Chinese/English symptom or keyword")
    p_f.add_argument("query", help="Symptom or keyword (e.g. 'LDO发烫', 'BGA', '铺铜', 'ECO')")
    p_f.add_argument("--limit", type=int, default=6)
    p_f.add_argument("--json", action="store_true")

    p_s = sub.add_parser("suite", help="Run a curated scenario-level multi-tool audit pack")
    p_s.add_argument("--profile", choices=("power", "sch", "board"), required=True)
    p_s.add_argument("--spec", type=Path, default=None)
    p_s.add_argument("--plans", nargs="*", type=Path, default=[])
    p_s.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
        except Exception:
            pass
    if args.cmd == "find":
        hits = find_tools(args.query, limit=args.limit)
        if args.json:
            print(json.dumps({"query": args.query, "matches": hits}, indent=2, ensure_ascii=False))
        else:
            if not hits:
                print(f"[find] No matching subcommands for '{args.query}'. Run `python scripts/eda_skill.py list`.")
                return 1
            print(f"[find] Top {len(hits)} matches for '{args.query}':")
            for h in hits:
                print(f"  - {h['subcommand']:<14} ({h['script']}) : {h['description']}")
            print(f"\n  {hits[0]['usage']}")
        return 0 if hits else 1

    res = run_suite(args.profile, args.spec, args.plans)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"[suite:{args.profile}] {'PASS' if res['passed'] else 'FAIL'} ({sum(1 for r in res['results'] if r['passed'])}/{len(res['results'])})")
        if res.get("error"):
            print(res["error"], file=sys.stderr)
        for r in res["results"]:
            print(f"  [{'PASS' if r['passed'] else 'FAIL'}] {r['check']}: {r['summary']}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
