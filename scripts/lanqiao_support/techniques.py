"""Read the teaching guide once, preserving the provenance of each worked case."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

GUIDE = Path(__file__).resolve().parents[2] / "references" / "21-lanqiao-techniques.md"
FIELDS = {"题眼": "cue", "方法": "method", "复验": "check"}
CASE = re.compile(r"- (\S+) (实作|客观)第(\d+)(?:–(\d+))?页 · (.+)")
HEADING = re.compile(r"### ([0-9]{2}) (.+)")
# Also embedded in the offline viewer. Only aliases for selected tips travel.
ALIASES = {
    "01": ("引脚冲突", "引脚分配", "通道接反", "双路异频", "定时器冲突", "A/B"),
    "02": ("电压换算", "线性插值", "温湿度换算", "两点标定"),
    "03": ("阶梯函数", "电量分档", "整数截断", "下溢"),
    "04": ("浮点误差", "精度丢失", "显示相同", "零点校准"),
    "05": ("脉冲捕获", "计数器回绕", "测频溢出", "断信号", "频率跳变"),
    "06": ("PWM输入", "占空比测量", "丢边沿"),
    "07": ("PWM占空比", "PWM调频", "互补输出", "占空比漂移", "PWM频率"),
    "08": ("PWM调频", "占空比锁定", "模式切换", "渐变"),
    "09": ("等号归属", "边界值", "越限报警", "双阈值"),
    "10": ("上升沿计数", "重复报警", "超限计数", "频率报警", "异常快照", "超限和突变"),
    "11": ("延时报警", "持续报警", "告警计时", "持续超限"),
    "12": ("滑动窗口", "时间窗口", "频率报警", "频率突变", "超限和突变"),
    "13": ("非阻塞", "采样周期", "调度漂移", "卡顿", "计时器回绕"),
    "14": ("按键消抖", "按键去抖", "按键抖动", "按键穿透", "短按穿透", "按键状态机"),
    "15": ("参数回滚", "参数设置", "参数校验", "参数不生效"),
    "16": ("历史记录", "环形队列", "循环覆盖", "FIFO"),
    "17": ("累计流量", "定点数", "数值积分", "精度丢失"),
    "18": ("USART", "串口收发", "丢包", "串口解析", "串口无响应"),
    "19": ("路径规划", "跨日计费", "停车费"),
    "20": ("E2PROM", "I2C写入", "掉电保存", "跨页写"),
    "21": ("DMA丢数据", "ADC丢样", "双缓冲", "中断负载"),
    "22": ("总线时序", "通信耗时", "帧长", "串口带宽"),
    "23": ("LED乱闪", "LCD残影", "屏幕残字", "显示乱码", "LCD刷新"),
    "24": ("内存对齐", "指针退化", "数组退化", "原子操作"),
    "25": ("与非门", "真值表", "地址线", "模运算"),
    "26": ("虚短虚断", "运算放大器", "信号调理"),
    "27": ("截止频率", "增益换算", "低通滤波器"),
    "28": ("LDO发热", "功率计算", "戴维南"),
    "29": ("ADC不准", "采样误差", "ADC抖动", "量化精度"),
    "30": ("RS-485", "串口干扰", "差分通信"),
    "31": ("频率差一倍", "频率翻倍", "时钟配置", "定时器分频"),
    "32": ("中断优先级", "中断不进", "中断嵌套", "外部中断"),
}


def read_guide(catalog: list[dict], path: Path = GUIDE) -> list[dict]:
    """The examples are the join table. Do not match a sibling session by prefix."""
    files = {}
    for paper in catalog:
        files[paper["id"], "实作"] = paper["source"]
        if paper["objective"]:
            files[paper["id"], "客观"] = paper["objective"]["source"]

    group = ""
    tips = []
    ids = set()
    tip = None
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        where = f"{path.name} 第 {line_no} 行"
        if line.startswith("## "):
            group = line[3:]
            tip = None
        elif match := HEADING.fullmatch(line):
            number, title = match.groups()
            if not group or number in ids:
                raise ValueError(f"{where} · 缺少分组或技巧编号重复 {number}")
            ids.add(number)
            tip = {"id": number, "group": group, "title": title,
                   "aliases": list(ALIASES.get(number, ())), "examples": []}
            tips.append(tip)
        elif not group:
            continue  # Human-readable introduction and navigation.
        elif tip is None:
            raise ValueError(f"{where} · 缺少技巧标题")
        elif match := re.fullmatch(r"\*\*(题眼|方法|复验)\*\* (.+)", line):
            field = FIELDS[match[1]]
            if field in tip:
                raise ValueError(f"{where} · {match[1]}重复")
            tip[field] = match[2]
        elif match := CASE.fullmatch(line):
            code, part, start, end, example = match.groups()
            source = files.get((code, part))
            if not source or not (1 <= int(start) <= int(end or start) <= source["pages"]):
                raise ValueError(f"{where} · 卷别或页码无效 {code} {part}")
            pages = start + ("–" + end if end else "")
            tip["examples"].append({"paper": code, "part": part, "pages": pages, "text": example})
        else:
            raise ValueError(f"{where} · 无法识别的技巧条目")
    if not tips:
        raise ValueError(f"{path.name} · 未找到技巧")
    for item in tips:
        if not item["examples"] or not all(item.get(key) for key in FIELDS.values()):
            raise ValueError(f"{path.name} · 技巧 {item['id']} 缺少题眼、方法、复验或例子")
    return tips


def normalize(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).lower().split()).replace("−", "-")


# Keep decimal comparisons exact, including lists such as "1.2、2.4 V".
SCALES = {"mv": "mv", "v": "mv", "hz": "hz", "khz": "hz",
          "ms": "ms", "毫秒": "ms", "s": "ms", "秒": "ms"}
NUMBER = r"-?[0-9]+(?:\.[0-9]+)?"
UNIT = r"(mv|v|khz|hz|ms|s|毫秒|秒)"
VALUE = re.compile(f"({NUMBER}){UNIT}")
SERIES = re.compile(rf"(?<![0-9.])({NUMBER}(?:[、,~→至–]{NUMBER})*){UNIT}(?![a-z])")


def _quantity(number: str, unit: str) -> tuple[str, str]:
    whole, _, fraction = number.lstrip("-").partition(".")
    places = 3 if unit in ("v", "khz", "s", "秒") else 0
    integral = (whole + fraction[:places].ljust(places, "0")).lstrip("0") or "0"
    rest = fraction[places:].rstrip("0")
    sign = "-" if number.startswith("-") and (integral != "0" or rest) else ""
    return sign + integral + "." + rest, SCALES[unit]


def matches(text: str, term: str) -> bool:
    """Term is already normalized. Match values with units as whole quantities."""
    haystack = normalize(text)
    if not (wanted := VALUE.fullmatch(term)):
        return term in haystack
    key = _quantity(*wanted.groups())
    return any(_quantity(number, unit) == key for values, unit in SERIES.findall(haystack)
               for number in re.split("[、,~→至–]", values))


def select_tips(tips: list[dict], papers: list[dict], query: str | list[str] = "") -> list[dict]:
    """Union repeated requests, preserving guide order. Every request must match."""
    allowed = {p["id"] for p in papers}
    queries = [query] if isinstance(query, str) else query
    terms = list(dict.fromkeys(normalize(q) for q in queries))
    if any(q and not normalize(q) for q in queries) or (len(queries) > 1 and "" in terms):
        raise ValueError("重复使用 --tips 时每项都需要非空的关键词或编号")
    found = set()
    result = []
    for tip in tips:
        cases = [e for e in tip["examples"] if e["paper"] in allowed]
        if not cases:
            continue
        keep = set()
        for term in terms:
            if re.fullmatch("[0-9]{2}", term) and term != tip["id"]:
                continue
            shared = (not term or term == tip["id"]
                      or any(matches(tip[k], term) for k in ("title", "group", *FIELDS.values()))
                      or any(normalize(alias) in term for alias in tip["aliases"]))
            for i, e in enumerate(cases):
                if shared or term == normalize(e["paper"]) or matches(e["text"], term):
                    keep.add(i)
                    found.add(term)
        if keep:
            result.append({**tip, "examples": [e for i, e in enumerate(cases) if i in keep]})
    if not result or len(found) < len(terms):
        missing = "、".join(t for t in terms if t not in found)
        raise ValueError(f"所选试卷中没有匹配的技巧 {missing}。可用 --tips 查看目录。")
    return result
