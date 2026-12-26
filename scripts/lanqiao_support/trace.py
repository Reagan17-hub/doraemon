"""Sampled reference model for 17P. Integers in mV, Hz, half-bars and 100 ms ticks."""
from __future__ import annotations

import math
from dataclasses import dataclass, field


ASSUMPTIONS = [
    "每个 tick 为 100 ms，首样本时刻 100 ms。每段输入恒定，按键在首样本松开，heldMs 只描述已消抖按压，不额外推进时间。",
    "先积分刚结束的周期，再处理松键、控制和灯。清零同时清余量。长按按 ≥2000 ms 解释，告警按首次观测后严格 >2000 ms。",
    "参数到界限停，满量程校零拒绝计算。改当前模式目标或切模式后重新计满 1 s 才步进。仅提交当前模式的新目标启动 LD4，切模式清除。",
    "按精确比例比较，P 和 F 输出四舍五入到一位小数。轨迹只验证给出的离散状态，不推断时钟精度、波形、消抖或实物合格。",
]
PAGES = {"MAIN": (), "OUTP": ("TarD", "TarP"), "PARA": ("FH", "FL", "PL", "DH")}
# (initial, min, max, step). TarP and PL use half-bars internally.
FIELDS = {
    "TarD": (5, 5, 95, 5), "TarP": (10, 2, 19, 1),
    "FH": (20, 4, 40, 1), "FL": (10, 4, 40, 1),
    "PL": (2, 2, 19, 1), "DH": (65, 5, 95, 10),
}


def _tenths(numerator: int, denominator: int) -> float:
    return ((20 * numerator + denominator) // (2 * denominator)) / 10


def _external(params: dict) -> dict:
    return {k: v / 2 if k in ("TarP", "PL") else v for k, v in params.items()}


@dataclass
class Monitor:
    page: str = "MAIN"
    mode: str = "MAN"
    active: dict = field(default_factory=lambda: {k: t[0] for k, t in FIELDS.items()})
    edit: dict = field(default_factory=dict)
    focus: int = 0
    duty: int = 5
    offset: int = 0
    litres: int = 0
    residual: int = 0
    ms: int = 0
    last_control: int = 0
    pending: bool = False
    since: dict = field(default_factory=dict)

    def release(self, key: str, held_ms: int, mv: int) -> None:
        items = PAGES[self.page]
        if key == "B1":
            target = "TarD" if self.mode == "MAN" else "TarP"
            if target in self.edit and self.active[target] != self.edit[target]:
                self.pending = True
                self.last_control = self.ms
            self.active.update(self.edit)
            self.page = {"MAIN": "OUTP", "OUTP": "PARA", "PARA": "MAIN"}[self.page]
            self.focus = 0
            self.edit = {k: self.active[k] for k in PAGES[self.page]}
        elif key == "B2":
            if items:
                self.focus = (self.focus + 1) % len(items)
            else:
                self.mode = "AUTO" if self.mode == "MAN" else "MAN"
                self.last_control = self.ms
                self.pending = False
        elif items:
            name = items[self.focus]
            _, low, high, step = FIELDS[name]
            value = self.edit[name] + (step if key == "B3" else -step)
            self.edit[name] = min(high, max(low, value))
        elif held_ms >= 2000:
            if key == "B3":
                if mv == 3300:
                    raise ValueError("Voffset=3300 mV 时压力斜率未定义，请确定校零策略")
                self.offset = mv
            else:
                self.litres = self.residual = 0

    def alarm(self, name: str, condition: bool) -> bool:
        if not condition:
            self.since.pop(name, None)
            return False
        start = self.since.setdefault(name, self.ms)
        return self.ms - start > 2000

    def sample(self, mv: int, hz: int, key: str | None = None, held_ms: int = 0) -> dict:
        self.ms += 100
        effective = 0 if hz < 800 else min(8000, hz)
        # (Hz / 200) L/min * (0.1 / 60) min. Keep all fractional litres.
        whole, self.residual = divmod(self.residual + effective, 120000)
        self.litres += whole
        if key is not None:
            self.release(key, held_ms, mv)
        a = self.active
        # P in half-bars is an exact rational p / span. Never control from LCD text.
        span = 3300 - self.offset
        p = 20 * max(0, mv - self.offset)
        if self.mode == "AUTO":
            error = a["TarP"] * span - p
            direction = (error > span) - (error < -span)
        else:
            direction = (a["TarD"] > self.duty) - (a["TarD"] < self.duty)
        if self.ms - self.last_control >= 1000:
            self.duty = min(95, max(5, self.duty + direction))
            self.last_control = self.ms
        reached = direction == 0 if self.mode == "AUTO" else self.duty == a["TarD"]
        self.pending &= not reached
        blocked = self.alarm("LD2", effective < 200 * a["FL"] and self.duty > a["DH"])
        leaking = self.alarm("LD3", effective > 200 * a["FH"] and p < a["PL"] * span)
        return {
            "P": _tenths(p, 2 * span), "F": _tenths(effective, 200), "Q": self.litres,
            "D": self.duty, "VoffsetMv": self.offset, "page": self.page, "mode": self.mode,
            "LD1": hz > 8000, "LD2": blocked, "LD3": leaking, "LD4": self.pending,
            **_external(a),
        }


def _integer(step: dict, name: str, low: int, high: int, default=None) -> int:
    value = step.get(name, default)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} 必须是 {low}～{high} 的整数")
    return value


def _differences(state: dict, observed: dict) -> list[dict]:
    if not isinstance(observed, dict) or not observed:
        raise ValueError("observed 应为至少包含一个观测字段的对象")
    differences = []
    for k, v in observed.items():
        if k not in state:
            raise ValueError(f"不支持的观测字段 {k}")
        expected = state[k]
        if type(expected) is float:
            valid = type(v) is int or (type(v) is float and math.isfinite(v))
        else:
            valid = type(v) is type(expected)
        if not valid:
            raise ValueError(f"{k} 的类型有误，请按模型输出的类型填写")
        if v != expected:
            differences.append({"field": k, "expected": expected, "observed": v})
    return differences


def replay(trace: dict) -> dict:
    if not isinstance(trace, dict) or set(trace) != {"paper", "steps"} or trace["paper"] != "17P":
        raise ValueError("轨迹顶层只含 paper 和 steps，当前支持 paper=17P")
    steps = trace["steps"]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 2000:
        raise ValueError("steps 必须含 1～2000 个片段")
    model = Monitor()
    rows, compared, failed = [], 0, 0
    for i, step in enumerate(steps, 1):
        try:
            if not isinstance(step, dict) or set(step) - {"mv", "hz", "key", "heldMs", "ticks", "observed"}:
                raise ValueError("片段仅支持 mv、hz、key、heldMs、ticks、observed")
            mv = _integer(step, "mv", 0, 3300)
            hz = _integer(step, "hz", 0, 2**32 - 1)
            ticks = _integer(step, "ticks", 1, 100000, 1)
            if model.ms // 100 + ticks > 100000:
                raise ValueError("总 tick 数不能超过 100000")
            key = step.get("key")
            if "key" in step and key not in ("B1", "B2", "B3", "B4"):
                raise ValueError("key 只支持 B1、B2、B3、B4")
            if "heldMs" in step and not key:
                raise ValueError("heldMs 需要 key")
            held = _integer(step, "heldMs", 0, 2**32 - 1, 0)
            state = model.sample(mv, hz, key, held)
            for _ in range(ticks - 1):
                state = model.sample(mv, hz)
            row = {"step": i, "ms": model.ms, "state": state,
                   "edit": _external(model.edit), "focus": PAGES[model.page][model.focus] if model.edit else None,
                   "remainder120000": model.residual}
            if "observed" in step:
                diff = _differences(state, step["observed"])
                compared += len(step["observed"])
                failed += len(diff)
                row.update(observed=step["observed"], differences=diff)
            rows.append(row)
        except ValueError as exc:
            raise ValueError(f"第 {i} 段 · {exc}") from exc
    return {"paper": "17P", "assumptions": ASSUMPTIONS, "rows": rows, "compared": compared,
            "mismatches": failed, "matched": failed == 0 if compared else None}
