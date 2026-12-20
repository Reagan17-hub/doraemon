"""Parse explicit board constraints. Preserve the original text in the caller's specification."""
from __future__ import annotations

import math
import re
import unicodedata

from draft_support.mechanics import checked_holes

NUMBER = r"(?:\d+(?:\.\d+)?|\.\d+)"
UNIT = r"(?:mm|毫米|cm|厘米|公分|inches|inch|英寸|[\"″]|mil(?:s)?)(?![a-z])"
USB = r"(?:usb\s*[- ]?\s*(?:type\s*[- ]?\s*)?c|type\s*[- ]?\s*c|usb(?![a-z]))"
HOLE = r"(?:安装孔|固定孔|螺丝孔|螺钉孔|定位孔|四角孔|mounting\s+holes?|screw\s+holes?|(?:M\d(?:\.\d)?|corner)\s+holes?)"
CORNERS = r"(?:四角|4\s*(?:个)?角|(?:four|4)[- ]corners?|(?:each|every)\s+corner|corner\s+(?:mounting\s+)?holes?)"
NO = r"(?:不需要|不使用|不支持|不允许|不配备|不用|不要|去掉|取消|不带|无需|不含|不加|不装|不接|禁用|禁止|不留|无(?!线)|\bwithout\b|\bno\b|\bomit\b|\bexclude\b)"
EXTRAS = {
    "microSD / TF": r"micro[- ]?sd(?:卡)?|sd\s*卡|tf\s*卡|\bsd\s+card\b",
    "蓝牙 / Bluetooth": r"蓝牙|bluetooth|(?<![a-z0-9])ble(?![a-z])",
    "无线网络 / Wi-Fi": r"wi-?fi|无线局域网",
    "CAN": r"CAN(?:[- ]?FD)?(?![a-z0-9])(?=\s*(?:总线|通讯|通信|收发|接口|模块|transceiver|bus|interface|[，,、。；]|$))",
    "RS-485": r"rs[- ]?485|485(?:总线|收发器|接口)",
    "以太网 / Ethernet": r"以太网|ethernet|rj[- ]?45",
    "USB PD": r"usb[- ]?(?:c[- ]?)?pd\b|pd(?:诱骗|快充|协商)",
}
_OPTION = (
    r"\s*(?:(?:外接|板载|配备|添加|使用|安装|预留|保留|搭载|任何|an?\s+|the\s+|onboard\s+|external\s+|\d+\s*(?:个|颗)?)\s*){0,3}"
    r"(?:锂电池?(?:充电)?|电池(?:充电)?|充电|(?:有源|无源)?蜂鸣器|(?:用户)?(?:按键|按钮)|温湿度(?:传感器)?|墨水屏|屏幕|显示屏?|"
    r"(?:ssd1306|sh1106)\s*(?:oled)?|oled(?:显示屏|\s+display)?|sht(?:30|40)|aht20|bme280|qwiic|"
    r"(?:(?:active|passive)\s+)?buzzers?|beepers?|batter(?:y|ies)(?:\s+charger)?|charg(?:ing|er)|lipo|(?:user[- ]+)?(?:push[- ]?)?buttons?|keys?|display|e-?paper|e-?ink|"
    r"ws2812b?|neopixels?|rgb(?:\s*leds?|灯)?|彩灯|imu|六轴|陀螺仪|tp4056|点阵|led\s*matrix|leds?|指示灯|switch(?:es)?|开关|"
    + HOLE + "|" + "|".join(EXTRAS.values()) + r")\s*(?:模块|电路|功能|接口|module)?"
)
# A comma list belongs to the exclusion only through its own final conjunction.
# In "no OLED, buzzer or buttons, SHT40, no BLE or microSD", SHT40 is requested.
_CONJUNCTION = r"\s*(?:,\s*)?(?:\band\b|\bor\b)"
_JOIN = r"\s*(?:以及|和|及|与|、|或|/)"
_EXCLUDED = re.compile(NO + _OPTION + r"(?:\s*," + _OPTION + r")*(?:" + _CONJUNCTION + _OPTION + r")"
                       + r"(?:" + _CONJUNCTION + _OPTION + r")*"
                       + "|" + NO + _OPTION + r"(?:" + _JOIN + _OPTION + r")*", re.I)


def normalized(text):
    return unicodedata.normalize("NFKC", text).replace("‑", "-").replace("‐", "-").replace("–", "-")


def requested_features(text):
    text = normalized(text)
    if not text.strip():
        raise ValueError("请提供非空的设计需求")
    return _EXCLUDED.sub(" ", text)


def excluded_features(text, active):
    excluded = " ".join(m[0] for m in _EXCLUDED.finditer(normalized(text)))
    result = []
    button = r"按键|按钮|buttons?|开关|\bswitch(?:es)?\b|\bkeys?\b"
    if re.search(button, excluded, re.I):
        specific = r"用户(?:按键|按钮)|user[- ]+(?:push[- ]?)?buttons?"
        key = "buttons" if re.search(button, re.sub(specific, "", excluded, flags=re.I), re.I) else "user_buttons"
        if re.search(button, without_debug_buttons(active) if key == "user_buttons" else active, re.I):
            raise ValueError("同时要求加入和排除按键，请明确所需功能")
        result.append(key)
    for key, pattern in (("buzzer", r"蜂鸣器|buzzer|beeper"),
                         ("oled", r"oled|ssd1306|sh1106"), ("charger", r"锂电|电池|充电|tp4056|batter|lipo|charger")):
        if re.search(pattern, excluded, re.I):
            if re.search(pattern, active, re.I):
                raise ValueError(f"同时要求加入和排除 {key}，请明确所需功能")
            result.append(key)
    return result


def without_debug_buttons(text):
    return re.sub(r"(?:复位|启动|reset|boot0?)\s*(?:按键|按钮|buttons?)", " ", text, flags=re.I)


def millimetres(n, unit):
    unit = (unit or "mm").lower()
    factor = 10 if unit in ("cm", "公分", "厘米") else 0.0254 if unit.startswith("mil") else (
        1 if unit in ("mm", "毫米") else 25.4)
    result = round(float(n) * factor, 6)
    if not math.isfinite(result) or result <= 0:
        raise ValueError("板框、孔径和孔心边距必须为有限正数")
    return result


def single(values, label, default=None):
    if len(values) > 1:
        raise ValueError(f"{label} 存在多个取值，请指定唯一要求或用 --spec 明确约束")
    return next(iter(values), default)


def board_size(text):
    pattern = rf"(?<![\d.])([+-]?{NUMBER})\s*({UNIT})?\s*[x×*✕]\s*([+-]?{NUMBER})(?![\d.])\s*({UNIT})?"
    ranked = {0: set(), 1: set(), 2: set()}
    for match in re.finditer(pattern, text, re.I):
        x, u, y, v = match.groups()
        before, after = text[:match.start()].rstrip(), text[match.end():].lstrip()
        if re.match(r"0x[0-9a-f]+", match[0], re.I) and not v:
            continue
        board = re.search(r"(?:板框|板子|板尺寸|板大小|外形|pcb|board)(?:\s*(?:size|dimensions?|尺寸|为|是))?\s*[:=]?$", before, re.I)
        if re.match(r"px\b|像素|pixels?|分辨率|排针|排母|针脚|pins?\b|header\b|SWD\b", after, re.I) or re.search(r"(?:resolution|分辨率)\s*[:=]?$", before, re.I):
            continue
        if not board and (re.search(r"(?:屏幕|显示区|外壳|开孔|窗口|孔距|机壳|enclosure|cutout|window|display|oled|matrix|点阵)(?:尺寸| size)?\s*[:=]?$", before, re.I)
                          or re.match(r"(?:oled|lcd|点阵|led\s*matrix|pixels?)", after, re.I)):
            continue
        if not board and not (u or v) and re.search(r"oled|ssd1306|sh1106|lcd|墨水屏|e-paper", text, re.I) and (
                (x, y) in {("128", "64"), ("128", "32"), ("240", "135"), ("320", "240"), ("240", "240")}):
            continue
        if not v and re.match(r"(?:in\b|m\b|um\b|μm|米|英尺)", after, re.I):
            raise ValueError("板框单位不明确，请用 mm、cm、inch 或 mil")
        ranked[2 if board else int(bool(u or v))].add((millimetres(x, u or v), millimetres(y, v or u)))
    # A shared trailing unit is common in “板框宽 64、高 38 毫米”.
    pair = (rf"(?:板(?:子|框)?|pcb|board)?\s*(?:宽度?|width)\s*(?:为|[:=])?\s*({NUMBER})\s*({UNIT})?"
            rf"\s*(?:[、,;/]|和|and)?\s*(?:板)?(?:高度?|height)\s*(?:为|[:=])?\s*({NUMBER})\s*({UNIT})")
    for m in re.finditer(pair, text, re.I):
        if not re.search(r"(?:壳|窗口|开孔|线|屏|enclosure|cutout|trace|display)\s*$", text[:m.start()], re.I):
            ranked[2].add((millimetres(m[1], m[2] or m[4]), millimetres(m[3], m[4])))
    dims = []
    for component in ("宽(?:度)?|width", "高(?:度)?|height"):
        explicit = set()
        for m in re.finditer(rf"(?:板(?:子|框)?|pcb|board)?\s*(?:{component})\s*(?:为|[:=])?\s*({NUMBER})\s*({UNIT})", text, re.I):
            if not re.search(r"(?:壳|窗口|开孔|线|enclosure|cutout|trace|display)\s*$", text[:m.start()], re.I):
                explicit.add(millimetres(m[1], m[2]))
        dims.append(single(explicit, "板框宽高"))
    if all(dims):
        ranked[2].add(tuple(dims))
    for rank in (2, 1, 0):
        if ranked[rank]:
            return single(ranked[rank], "板框尺寸")
    return None


def quantity(text):
    values = set()
    digits = {s: i for i, s in enumerate("零一二三四五六七八九")}
    digits["两"] = 2
    for m in re.finditer(r"(?:打样|制作|生产|做|数量|首批|订购|需要|共计)\s*[:为]?\s*(\d+|[一二两三四五六七八九十]+)\s*(?:块(?!钱)|片|套|张)", text):
        n = m[1]
        if n.isdigit():
            values.add(int(n))
        elif "十" in n:
            a, _, b = n.partition("十")
            if len(a) > 1 or len(b) > 1 or "十" in b:
                raise ValueError("请用阿拉伯数字指定制板数量")
            values.add(digits.get(a, 1) * 10 + digits.get(b, 0))
        else:
            if n not in digits:
                raise ValueError("请用阿拉伯数字指定制板数量")
            values.add(digits[n])
    for m in re.finditer(r"(?<![\w.])(\d+)\s*(?:boards?|pcbs?|pcs\b|块板|片板)(?![a-z])|\b(?:qty|quantity)\s*[:=]?\s*(\d+)", text, re.I):
        values.add(int(m[1] or m[2]))
    if 0 in values:
        raise ValueError("制板数量必须大于零")
    return single(values, "制板数量")


def usb_mode(text, assumptions):
    no_data = rf"{NO}\s*(?:{USB}\s*)?(?:数据(?:线|通信|通讯|传输)?|通信|通讯|data(?:\s+lines?)?\b)"
    positive = re.sub(no_data, "", text, flags=re.I)
    if re.search(rf"{NO}\s*{USB}", positive, re.I):
        raise ValueError("内置板型使用 USB-C 输入，无法按排除 USB 的要求自动生成。请在 --spec 中提供已核实的电源设计。")
    edge = (r"(?:(?:位于|放在|在|靠)?[上下左右顶底](?:边|侧|端)(?:居中)?|"
            r"(?:(?:centered|centred)\s+)?(?:on\s+)?(?:the\s+)?(?:left|right|top|bottom)\s+(?:edge|side))")
    power = bool(re.search(
        rf"{USB}\s*(?:接口|端口)?\s*(?:{edge})?\s*,?\s*(?:(?:仅|只)(?:用于|作|用作)?(?:供电|充电|电源)|纯供电|(?:for\s+)?power[- ]only|charge[- ]only|only (?:for )?power)"
        rf"|(?:power[- ]only|charge[- ]only|仅供电的?|纯供电的?)\s*{USB}"
        rf"|{no_data}", text, re.I))
    data = bool(re.search(rf"{USB}\s*(?:接口|端口)?\s*(?:供电(?:和|与|并|及|兼)?\s*)?(?:数据|通信|通讯|传输|data|2\.0)", positive, re.I))
    if data and power:
        raise ValueError("USB 同时要求仅供电与数据通信，请核对")
    if not data and not power:
        assumptions.append("未明确 USB 用途，暂按 USB-C 供电与数据处理。如只需电源，请明确写“USB-C 仅供电”。")
    return "power_only" if power else "data"


def connector_edge(text):
    found = set()
    for edge, words in (("left", "左|left"), ("right", "右|right"), ("top", "上|顶|top|upper"), ("bottom", "下|底|bottom|lower")):
        location = rf"(?:(?:{words})(?:侧|方|端|部|边(?:沿|缘)?|沿|缘|\s*[- ]?(?:side|edge|wall|cent(?:er|re))\b)|(?:{words})(?=居中|中间)|\b{edge}\b)"
        if re.search(rf"(?:{USB}|J1)\s*(?:接口|端口|插座|连接器|connector|port)?\s*(?:仅供电|供电|power[- ]only)?\s*"
                     rf"[,，:]?\s*(?:(?:要|改到|移到|换到|放|布置|设置|位|靠|朝|在|于|板|板子|居中|centered |centred |on |at |the |along |board |pcb )\s*){{0,7}}{location}"
                     rf"|{location}\s*(?:居中|中间|的|centered|centred)?\s*(?:{USB}|J1)", text, re.I):
            found.add(edge)
    return single(found, "USB-C 板边", "top")


def connector_anchor(text, width, height):
    """Use explicit along-edge coordinates, including distances from either end."""
    edge = connector_edge(text)
    horizontal = edge in ("bottom", "top")
    axis = "x" if horizontal else "y"
    span = width if horizontal else height
    offsets = set()
    ends = {"左": "left", "右": "right", "上": "top", "顶": "top", "下": "bottom", "底": "bottom"}
    for m in re.finditer(rf"(?:{USB}|J1)([^;。；\n]{{0,72}})", text, re.I):
        # Stop before other constraints so a hole inset cannot move the USB connector.
        phrase = re.split(rf"{HOLE}|{CORNERS}|孔心|孔径|[，,]\s*(?:板框|尺寸|宽|高|PCB|board|OLED|SHT)", m[1], 1, flags=re.I)[0]
        def add(v):
            if v <= 0 or v >= span or abs(v - round(v, 2)) > 1e-8:
                raise ValueError("接口中心需在对应板边范围内，精确到 0.01 mm")
            offsets.add(round(v, 2))
        for match in re.finditer(rf"(?<![a-z0-9])([xy])\s*[:=]\s*({NUMBER})\s*({UNIT})?", phrase, re.I):
            if match[1].lower() != axis:
                raise ValueError(f"接口沿边位置应明确 {axis.upper()} 坐标，请用 --spec 指定自定义中心")
            add(millimetres(match[2], match[3]))
        for match in re.finditer(
                rf"(?:距离?|离)\s*([左右上下顶底])(?:边缘?|侧|端)?\s*({NUMBER})\s*({UNIT})"
                rf"|({NUMBER})\s*({UNIT})\s*from\s+(?:the\s+)?(left|right|bottom|top)\b", phrase, re.I):
            end = ends[match[1]] if match[1] else match[6].lower()
            if horizontal != (end in ("left", "right")):
                raise ValueError("接口沿边距离与所选板边不符，请明确接口所在边和坐标")
            offset = millimetres(match[2] or match[4], match[3] or match[5])
            add(offset if end in ("left", "bottom") else span - offset)
        for match in re.finditer(rf"(?:偏|中[心点]?[向往]|向)([左右上下])(?:偏移|移)?\s*({NUMBER})\s*({UNIT})", phrase):
            end = ends[match[1]]
            if horizontal != (end in ("left", "right")):
                raise ValueError("接口偏移方向与所选板边不符，请明确接口所在边和坐标")
            add(span / 2 + (-1 if end in ("left", "bottom") else 1) * millimetres(match[2], match[3]))
    value = single(offsets, "USB-C 接口位置")
    return {"edge": edge, **({axis + "_mm": value} if value is not None else {})}


def mounting_pattern(text, width, height, assumptions, gaps, pending):
    if not re.search(HOLE, text, re.I):
        return []
    corners = re.search(CORNERS, text, re.I)
    counts = set()
    digits = {s: i for i, s in enumerate("零一二三四五六七八九")}
    digits["两"] = 2
    prefix = rf"(?:(?:M\d(?:\.\d)?)|(?:(?:孔径|直径|[φø⌀])\s*)?{NUMBER}\s*{UNIT})?"
    for m in re.finditer(rf"(?<![a-z0-9.])(\d+|[一二两三四五六七八九])(?![\d.])\s*(?:个|处)?\s*{prefix}\s*{HOLE}", text, re.I):
        each = re.search(r"(?:各|每角|每个角)\s*(?:留|设|装|开|布置|预留)?\s*$", text[:m.start()])
        counts.add(int(digits.get(m[1], m[1])) * (4 if each else 1))
    if 0 in counts or len(counts) > 1 or (corners and counts - {4}):
        raise ValueError("四角孔与安装孔数量不一致，请用 --spec 给出每个孔的坐标")
    sizes = set()
    for m in re.finditer(rf"(?:直径(?:为)?|孔径(?:为)?|[φø⌀]|(?:drill|hole)?\s*\b(?:diameter|dia\.?))\s*[:=]?\s*({NUMBER})\s*({UNIT})?", text, re.I):
        if not re.search(r"(?:禁布(?:区)?|keep[- ]?out)\s*$", text[:m.start()], re.I):
            sizes.add(millimetres(m[1], m[2]))
    for m in re.finditer(rf"({NUMBER})\s*({UNIT})\s*(?:的)?{HOLE}", text, re.I):
        sizes.add(millimetres(m[1], m[2]))
    offsets = set()
    for m in re.finditer(
            rf"(?:(?:孔心|孔中心|孔位|中心|距|离)\s*(?:距离|距|离|到)?\s*(?:各|两条?|每条)?(?:相邻)?(?:板边|边缘|边|外框)(?:距离|距)?(?:各为?|为|均为)?"
            rf"|(?:edge\s+offset|inset|edge\s+distance|距边|边距))\s*[:=]?\s*({NUMBER})\s*({UNIT})?"
            rf"|({NUMBER})\s*({UNIT})\s*(?:inset|from\s+(?:the\s+)?(?:(?:each|both|all|board|adjacent)\s+)*edges?)", text, re.I):
        offsets.add(millimetres(m[1] or m[3], m[2] or m[4]))
    dia = single(sizes, "安装孔直径")
    inset = single(offsets, "安装孔边距")
    if corners and inset and 2 * inset >= min(width, height):
        raise ValueError("四角孔边距必须小于板框短边的一半")
    keepouts = set()
    for m in re.finditer(rf"(?:禁布(?:区)?|keep[- ]?out)\s*(半径|直径|radius|diameter|r|[φø⌀])\s*[:=]?\s*({NUMBER})\s*({UNIT})?", text, re.I):
        keepouts.add(millimetres(m[2], m[3]) / (1 if m[1].lower() in {"半径", "radius", "r"} else 2))
    if not keepouts and re.search(r"(?:禁布(?:区)?|keep[- ]?out)\s*[:=]?\s*\d", text, re.I):
        raise ValueError("请注明安装孔禁布尺寸是半径还是直径")
    if not (corners and dia and inset):
        missing = [label for value, label in ((corners, "孔位分布"), (dia, "孔径"), (inset, "孔心到板边的距离")) if not value]
        gap = "安装孔 · 缺少" + "、".join(missing) + "。请在机械工作台或 --spec 中补齐并复核各孔参数。"
        gaps.append(gap)
        pending.update(requirement=gap, corners=bool(corners), count=4 if corners else single(counts, "安装孔数量"),
                       diameter_mm=dia, inset_mm=inset, keepout_mm=single(keepouts, "安装孔禁布半径"))
        return []
    radius = single(keepouts, "安装孔禁布半径", max(3.0, dia / 2))
    if not keepouts:
        assumptions.append(f"安装孔禁布半径暂用 {radius:g} mm，需核对紧固件和垫圈外径。")
    return checked_holes([{"x_mm": round(x, 6), "y_mm": round(y, 6), "diameter_mm": dia, "keepout_mm": radius}
                          for y in (inset, height - inset) for x in (inset, width - inset)], width, height)


def unimplemented(text):
    """Visible requirements without an automatic circuit or interface check."""
    return [f"{label} · 已识别需求，需核对具体器件、接口和原理图实现。"
            for label, pattern in EXTRAS.items() if re.search(pattern, text, re.I)]
