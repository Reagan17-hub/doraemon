"""Offline parsing of Rev.C UART captures and exported CSV. No serial calls."""
from __future__ import annotations

import codecs
import collections
import hashlib
import io
import os
import re
import sys
from pathlib import Path

from board import FIRMWARE, PAGES, check_map, load_map, sha256, validate_target
from waveform import analyse

# Only the known, fixed sibling validator is imported. Supplied data paths are
# never searched for Python modules or used as templates, expressions or URLs.
sys.dont_write_bytecode = True
TOOLS = FIRMWARE / "tools"
if not (TOOLS / "orbit.py").is_file():
    raise RuntimeError("需要交付包同级 Firmware/tools/orbit.py 的行校验函数")
WIRE_SHA = sha256(TOOLS / "orbit.py")
if WIRE_SHA != "c5b745bdd91f870723ad0391afcebf62e921efb5174d95e4295da8e682931662":
    raise RuntimeError("配套的离线协议校验代码与本版 Rev.C 不一致")
sys.path.insert(0, str(TOOLS))
try:
    import orbit as wire
finally:
    sys.path.pop(0)
if Path(wire.__file__).resolve() != (TOOLS / "orbit.py").resolve():
    raise RuntimeError("无法确认使用的是随附固件校验代码")

BOARD = load_map()
NETS = check_map(BOARD)
PAGE_KEYS = list(PAGES)
HEADERS = {v:k for k, v in wire.HEADERS.items()}
LIMIT = {"CSV":496, "HISTORY":258048, "WAVE":128}
MAX_FILE = 64 << 20
MAX_ALL = 128 << 20
MAX_LINES = 400000
MAX_BLOCKS = 24
MAX_SNAPSHOTS = 50000
OSC_REFS = "J5 U15 R36 R37 R38 R39 R40 R41 R42 R43 C47 C48 C50"
OSC_NETS = "PROBE_A PROBE_B SQUARE SMOOTH ADC_A ADC_B"
METER_REFS = "U13 R29 R30 R31 C43"
METER_NETS = "IS_P IS_N V5_SW V5P"
NOR_REFS = "U14 R32 R33 R34 R35"
NOR_NETS = "MEM_CS MEM_CLK MEM_DI MEM_DO"
USB_REFS = "J1 J4 U11 U12 U1"
USB_NETS = "VBUS HOST5 MCU_RX MCU_TX USB_N USB_P"
IR_NAMES = "OFF MODE MINUS PLUS HOLD".split()
LEVELS = ("attention", "review", "note")
CHECKED = {
    "PRO": "PAGE RTC DATE TIME TIMER LIGHT LEVEL ADC RING OLED PANEL PLL DMA TEMP_C RH_PCT PA MG DEG10 STABLE ZERO TAP UNIT MEM LOG DIRTY LEARN SKIP CAP".split(),
    "LAB": "INA MV UA MW UWH OVF A_MV B_MV PWM SCOPE RATE N NOR ID STORE COUNT CAP LAST DROP BAD".split(),
    "IR": "LAST LEARN MODE MINUS PLUS HOLD".split(),
}
SAMPLE_TAG = "# ORBIT-SIMULATED"
SAMPLE_NAMES = re.compile(r"synthetic|(?:^|[-_.])(?:demo|simulated)(?:$|[-_.])|^orbit-60-lab-(?:wave|history)-|模拟|合成", re.I)
STATUS = re.compile(r"OK (PRO|LAB|IR)(?: |$)")
FIELD = re.compile(r"([A-Z][A-Z0-9_]{0,23})=([A-Za-z0-9,:./_+-]{1,60})")
END = re.compile(r"END (0|[1-9][0-9]{0,5})")
DATE_TAG = re.compile(r"^\[?(?:20[0-9]{2}-[0-9]{2}-[0-9]{2}[ T])?[0-9]{1,2}:[0-9]{2}:[0-9]{2}(?:[.,][0-9]{1,6})?\]?\s+")
RX_TAG = re.compile(r"^(?:\[RX\]\s*[:：]?|RX\s*[:>]|RX\b|<|←|接收[:：])\s*", re.I)
TX_TAG = re.compile(r"^(?:\[TX\]\s*[:：]?|TX\s*[:>]|TX\b|›|>|→|发送[:：])\s*", re.I)
ANSI = re.compile(r"\x1b\[[0-9;]{0,16}m")
COMMAND = re.compile(r"^(?:STATUS|LAB|IR|CSV|WAVE|HISTORY|PWM|CAPTURE|STORE|PAGE|ENERGY|LIGHT|LOG|TIMER|CANCEL|TIME|RING|OLED|START|NEXT|PAUSE|RESET|VIEW|TAP|UNIT|ZERO|UNZERO|INTERVAL|LEARN)(?:[ \t]+[A-Z0-9:,.-]+){0,3}$", re.I)
ERR = re.compile(r"ERR ([A-Z_]{1,20})")


def require(test: bool, what: str) -> None:
    if not test:
        raise ValueError(what)


def integer(value, minimum, maximum):
    return wire.integer(value, maximum, minimum)


def fields(kind: str, line: str):
    out = {}
    for token in line.split()[2:]:
        pair = FIELD.fullmatch(token)
        require(pair is not None, "字段格式有误")
        key, value = pair.groups()
        require(key not in out, "同一字段重复出现")
        out[key] = value
    require(all(k in out for k in CHECKED[kind]), "缺少 Rev.C 核心字段")
    # Unrecognised optional fields are ignored, never copied to reports.
    return {k:out[k] for k in CHECKED[kind]}


def toggle(value):
    require(value in ("ON", "OFF"), "开关字段异常")


def check_pro(d):
    require(d["PAGE"] in PAGES and d["MEM"] in ("SCAN","READY","LOST","ERROR","HOLD"), "状态名未知")
    require(d["UNIT"] in ("C","F") and d["LEARN"] in IR_NAMES, "未知单位或学习状态")
    for k in ("RING", "OLED", "TAP", "ZERO"):
        toggle(d[k])
    require(d["PANEL"] in ("OK","LOST"), "面板应答格式异常")
    for k in ("PLL", "DMA"):
        require(d[k] in ("OK", "FAIL"), "时钟或 DMA 字段异常")
    for k in ("DIRTY", "STABLE"):
        integer(d[k],0,1)
    integer(d["LEVEL"],1,5)
    if d["LIGHT"] != "AUTO":
        integer(d["LIGHT"],1,5)
    mode, state, seconds, focus, rest = d["TIMER"].split(",")
    require(mode in ("FOCUS","BREAK") and state in ("RUN","READY","PAUSED"), "未知计时状态")
    integer(focus,1,90)
    integer(rest,1,30)
    integer(seconds,0,5400)
    flag, period, count = d["LOG"].split(",")
    toggle(flag)
    require(period in ("1","5","15","30","60"), "日志间隔异常")
    integer(count,0,496)
    integer(d["SKIP"],0,512)
    integer(d["CAP"],0,496)
    if d["DEG10"] != "-":
        xy = d["DEG10"].split(",")
        require(len(xy)==2,"角度字段不为两项")
        for value in xy:
            integer(value,-1800,1800)
    part = ["" if d[k]=="-" else d[k] for k in ("DATE","TIME","RTC","TEMP_C","RH_PCT","PA")]
    xyz = ["","",""] if d["MG"]=="-" else d["MG"].split(",")
    require(len(xyz)==3,"加速度不为三轴")
    wire.validate(",".join(["0"]+part+xyz+["" if d["ADC"]=="-" else d["ADC"]]), allow_missing=True)


def check_lab(d):
    require(d["INA"] in ("OK","LOST","SAT") and d["NOR"] in ("SCAN","READY","FOREIGN","LOST","ERROR"),
            "INA 或 NOR 状态名未知")
    require(d["SCOPE"] in ("EMPTY","BUSY","READY","FAIL"), "波形状态名未知")
    require(re.fullmatch(r"[A-Fa-f0-9]{6}", d["ID"]) is not None, "JEDEC ID 格式异常")
    d["ID"] = d["ID"].upper()
    for key in ("COUNT","CAP","LAST","DROP"):
        integer(d[key],0,0xffffffff)
    integer(d["BAD"],0,4096)
    integer(d["OVF"],0,1)
    integer(d["N"],0,128)
    require(d["RATE"] in ("100","500","2000","10000"), "组率超出固件选项")
    flag, interval = d["STORE"].split(",")
    toggle(flag)
    integer(interval,1,3600)
    if d["PWM"] != "OFF":
        hz, duty = d["PWM"].split(",")
        integer(hz,1,20000)
        integer(duty,0,100)
    integer(d["UWH"],-2147483647,2147483647)
    for key in ("A_MV","B_MV"):
        if d[key] != "-":
            integer(d[key],0,6600)
    for key, lo, hi in (("MV",0,36000),("UA",-819175,819150),("MW",-29491,29491)):
        if d[key] != "-":
            integer(d[key],lo,hi)


def check_ir(d):
    require(d["LEARN"] in IR_NAMES, "未知学习目标")
    for key in ("LAST", *IR_NAMES[1:]):
        require(re.fullmatch("[0-9A-F]{8}", d[key]) is not None, "红外码格式异常")


def clean_name(s):
    # Hide terminal controls, newlines, and bidi overrides in filenames.
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", "·", s)[:160]


def digest(handle):
    h = hashlib.sha256()
    while data := handle.read(1 << 20):
        h.update(data)
        require(handle.tell() <= MAX_FILE, "单文件超过 64 MiB")
    handle.seek(0)
    return h.hexdigest()


class Evidence:
    def __init__(self, name, sha, size, sample, loop):
        self.name, self.sha, self.size, self.sample, self.loop = clean_name(name), sha, size, sample, loop
        self.messages = {}
        self.latest = {}
        self.transitions = []
        self.last_seen = {}
        self.count = collections.Counter()
        self.pages = collections.Counter()
        self.errors = collections.Counter()
        self.line = 0
        self.blocks = []
        self.block = None

    def add(self, code, level, title, fact, action, refs="", nets="", *, line=None):
        assert level in LEVELS
        n = self.line if line is None else line
        if code in self.messages:
            m = self.messages[code]
            m["occurrences"] += 1
            m.update(last_line=n, last_fact=fact)
            return
        r, ns = refs.split(), nets.split()
        validate_target(r, ns, BOARD, NETS)
        pins = {sig:list(dict.fromkeys(f"{ref}.{pin}" for ref in r
                         for pin,net in BOARD["refs"][ref]["pins"] if net==sig)) for sig in ns}
        self.messages[code] = dict(code=code, level=level, title=title, fact=fact, action=action,
                                   first_line=n, last_line=n, occurrences=1, refs=r, nets=ns, pins=pins)

    def protocol(self, reason, kind="record"):
        self.add("format."+kind, "attention", "记录结构不完整或与固件不符", reason,
                 "保留原件，重新复制完整应答。确认 Rev.C 固件和 115200、8N1，避免编辑器折行及表格软件改写。")

    def state(self, kind, line):
        try:
            data = fields(kind, line)
            {"PRO":check_pro, "LAB":check_lab, "IR":check_ir}[kind](data)
        except ValueError:
            self.count["invalid"] += 1
            self.protocol("无法按 Rev.C 字段、枚举或范围解析 OK "+kind+"。本行未用于后续推断。", kind)
            return
        self.count[kind] += 1
        # Do not merge files or infer elapsed time across missing snapshots.
        keys = {"PRO":("RTC","PANEL","PLL","DMA","MEM","DIRTY"),
                "LAB":("INA","SCOPE","NOR","OVF","PWM"),"IR":("LEARN",)}
        observed = {key:data[key] for key in keys[kind]}
        if kind=="PRO":
            for key in ("TEMP_C","PA","MG","ADC"):
                observed[key] = "MISSING" if data[key]=="-" else "SEEN"
        for key,value in observed.items():
            ident=kind+"."+key
            previous=self.last_seen.get(ident)
            if previous and previous[1]!=value:
                self.count["transitions"]+=1
                if len(self.transitions)<48:
                    self.transitions.append(dict(field=ident,previous=previous[1],current=value,
                                                 previous_line=previous[0],line=self.line))
            self.last_seen[ident]=(self.line,value)
        self.latest[kind] = {"line":self.line, "fields":data}
        if kind == "PRO":
            self.pages[data["PAGE"]] += 1
            self.pro(data)
        elif kind == "LAB":
            self.lab(data)
        else:
            self.ir(data)

    def pro(self, d):
        a = self.add
        rtc = d["RTC"]
        if rtc != "OK":
            a("rtc."+rtc, "review", {"LOST":"RTC 通信中断", "UNSET":"RTC 没有可信时间",
              "SOFT":"当前使用软件计时"}[rtc], "RTC="+rtc+"，TIME="+d["TIME"],
              "检查 U4 的供电、后备电池座极性和时钟状态。保留设置前后的 STATUS。软计时不证明掉电保时。",
              "U4 BT1 R11 R12", "SCL SDA RTC_BAT")
        elif d["DATE"] == "-":
            a("rtc.no_date","note","有时间，缺少可信日期","RTC=OK，DATE=-",
              "仅设置时分秒可能保留空日期，按需要对照完整日历。","U4","SCL SDA")
        if rtc == "LOST" and d["PANEL"] == "LOST":
            a("i2c1.lost","review","时钟与屏幕同时缺少应答","RTC=LOST，PANEL=LOST",
              "先确认可选屏幕是否安装，再核对 J2 针序、总线和 R11/R12。两者共用 I²C1。",
              "J2 U4 R11 R12 U1","SCL SDA V3V3")
        if d["PANEL"] == "LOST":
            a("panel.lost","note","没有收到屏幕应答","PANEL=LOST，OLED="+d["OLED"],
              "若未装屏幕可记录为未装。若已装，核对 J2 针序、3.3 V 与地址，偏好开关不代表屏幕可用。",
              "J2 R11 R12","SCL SDA V3V3")
        if d["RING"] == d["OLED"] == "OFF":
            self.protocol("OLED 和 RING 都报告 OFF，与固件至少保留一种显示偏好的约束冲突。","display")
        if d["PLL"] == "FAIL" or d["DMA"] == "FAIL":
            a("display.timing","attention","灯环输出时序需要排查",f"PLL={d['PLL']}，DMA={d['DMA']}",
              "先复核 U1 时钟与复位，再查 PA8、U5、首灯 DIN。这里的 DMA 属于灯环，不能据此认定 ADC 故障。",
              "U1 U5 R8 R10 D1","PIX_OUT PIX_IN PIX_BUF LED00")
        if d["ADC"] == "-":
            a("light.missing","review","环境光 ADC 缺测","ADC=-",
              "启动后复读。检查 R19 与 R13 分压及 PA0。该值与 J5 双通道采样字段独立。","U1 R19 R13","LUX")
        if d["TIME"] == "-" or not 7 <= int(d["TIME"][:2]) < 22:
            if d["LEVEL"] != "1":
                self.protocol("夜间或时间未知时 LEVEL 应被限制到 1。","level")
            else:
                a("light.limited","note","固件处于限亮和静音时段","TIME="+d["TIME"]+"，LEVEL=1",
                  "在时间可信的日间复验亮度和计时提示声，避免把软件限亮判断成断路。","U4 Q1 BZ1","BZ_GATE RTC_BAT")
        mode, state, remain, focus, rest = d["TIMER"].split(",")
        if int(remain) > 60*int(focus if mode=="FOCUS" else rest):
            self.protocol("TIMER 剩余秒数超过当前阶段设置。","timer")
        if d["TEMP_C"] == "-":
            a("air.sht","review","温湿度缺测","TEMP_C=-，RH_PCT=-，LOG="+d["LOG"],
              "先等转换完成后复读。U6 缺测会暂停新的 EEPROM 环境样本，现场日志可继续写入其他值。",
              "U6 R20 R21","SCL2 SDA2")
        if d["PA"] == "-":
            a("air.bmp","review","站点气压缺测","PA=-",
              "复查 U7 的 I²C 应答和 0x46 地址绑带，连续采样确认。","U7 R20 R21","SCL2 SDA2 V3V3")
        if d["MG"] == "-":
            a("pose.lis","review","三轴读数缺测","MG=-",
              "检查 U8 的供电、地址、方向和总线。待有加速度后再核对角度。","U8 R20 R21","SCL2 SDA2 V3V3")
        elif d["DEG10"] == "-":
            a("pose.angle","note","当前姿态未给出角度","MG="+d["MG"]+"，DEG10=-",
              "让板面接近竖直并静置。XY 投影不足或加速度异常时固件主动隐藏角度。","U8","SCL2 SDA2")
        missing = [label for key,label in (("TEMP_C","U6"),("PA","U7"),("MG","U8")) if d[key]=="-"]
        if d["MEM"] == "LOST":
            missing.append("U9")
        if len(missing) >= 2:
            a("i2c2.cluster","review","多个 I²C2 器件在同一条状态中缺测","、".join(missing)+" 同帧缺失",
              "先排除刚启动或扫描阶段。随后优先查共同的 3.3 V、PB10/PB11、R20/R21 和焊接，再逐个定位。",
              "U1 R20 R21 U6 U7 U8 U9 U13","SCL2 SDA2 V3V3")
        self.memory(d)

    def memory(self, d):
        mem = d["MEM"]
        count = int(d["LOG"].split(",")[2])
        cap, skip = int(d["CAP"]), int(d["SKIP"])
        if mem in ("READY", "HOLD"):
            bad_config = skip - (496-cap)
            if count > cap or not 0 <= bad_config <= 16 or (mem=="READY" and (cap<2 or bad_config>14)):
                self.protocol(f"MEM={mem}，LOG 条数 {count}，SKIP={skip}，CAP={cap}，与配置区和日志区容量不符。","memory")
            if skip:
                self.add("eeprom.skip","review","EEPROM 隔离了存储页",f"SKIP={skip}，可用日志容量 {cap} 条",
                         "配置与日志共用隔离统计，隔离页数不等于丢失记录数。先导出原数据，复核断电和存储格式。",
                         "U9","V3V3 SDA2 SCL2")
        if mem != "READY":
            self.add("eeprom."+mem, "note" if mem=="SCAN" else "review",
                     {"SCAN":"EEPROM 正在扫描","HOLD":"EEPROM 只读保护","ERROR":"EEPROM 读写异常",
                      "LOST":"未收到 EEPROM 应答"}[mem],f"MEM={mem}，DIRTY={d['DIRTY']}",
                     "扫描期间先等待并重读。检查 U9 的供电、写保护与 I²C2，保护原有内容，避免盲目覆写。",
                     "U9 R20 R21","V3V3 SCL2 SDA2")

    def lab(self, d):
        a = self.add
        valid = d["INA"] == "OK"
        values = [d[k] for k in ("MV","UA","MW")]
        if (valid and "-" in values) or (not valid and values != ["-"]*3):
            self.protocol("INA 状态与 MV、UA、MW 的可用性不一致。","ina_tuple")
        elif valid:
            mv, ua, mw = map(int,values)
            expected = (mv*abs(ua)+500000)//1000000
            if ua % 25 or mw != (-expected if ua<0 else expected):
                a("meter.scale","attention","INA226 换算不一致",f"{mv} mV，{ua} µA，{mw} mW",
                  "检查原始串口内容、固件和单位。该版按每码 25 µA 换算，功率按有符号值取整，不能仅凭这处矛盾更换分流电阻。",
                  METER_REFS,METER_NETS)
            if ua < 0:
                a("meter.reverse","review","观察到负向电流",f"UA={ua}，MW={mw}",
                  "区分模拟符号试验和实板数据。若应为正向负载，先用独立仪表确认零偏、R29 两端方向及 R30/R31 取样线。勿反向供电。",
                  METER_REFS,METER_NETS)
            if mv < 4500 or mv > 5250:
                a("meter.bus","review","V5P 读数偏离演示电压窗口",f"MV={mv}，复核提示区间 4500–5250 mV",
                  "提示区间只用于人工复核。在负载侧用独立仪表核对 J1、U2、R29 之后的电压。",
                  "J1 U2 R29 U13","VBUS V5_SW V5P")
            if ua > 372000:
                a("meter.budget","review","电流快照高于本版示例预算",f"UA={ua}，参考预算 372000 µA",
                  "对照实际负载、灯环和显示模块，用独立仪表复查。约 100 ms 的读数间隔不能用于排除短时峰值。",
                  "U13 U2 R29 D1","V5P V5_SW")
        elif d["INA"] == "SAT":
            a("meter.sat","attention","INA226 读数饱和","INA=SAT，缺失区间暂停积分",
              "先核对供电与负载，再由仪表复测分流两端压差。寄存器到达极端值或总线电压越界也会触发。",
              METER_REFS,METER_NETS)
        else:
            a("meter.lost","review","电流监视器缺少有效转换","INA=LOST，缺失区间暂停积分",
              "启动后再次查询。核对 U13 地址 0x40、I²C2 通信及 3.3 V 供电，检查同总线其它器件。",
              "U13 R20 R21","SCL2 SDA2 V3V3")
        if d["OVF"] == "1":
            a("meter.capped","review","净能耗已达到累计上限","OVF=1，UWH="+d["UWH"],
              "保留当前记录。饱和后的累计值不再反映变化，不能当作零功耗。","U13 U1","SCL2 SDA2")
            if abs(int(d["UWH"])) != 2147483647:
                self.protocol("OVF=1，UWH 却没有达到固件累计边界。","cap")
        if (d["A_MV"]=="-") != (d["B_MV"]=="-"):
            self.protocol("A_MV、B_MV 应成对上报。","pair")
        elif d["A_MV"] == "-":
            a("probe.missing","review","两路电压快照缺测","A_MV=-，B_MV=-",
              "短采样结束后再次查询。若仍缺测，检查 PA2、PA3 与 U15 缓冲供电。","U1 U15 R45","ADC_A ADC_B VBUF")
        elif max(int(d["A_MV"]), int(d["B_MV"])) > 5000:
            self.outside(f"A_MV={d['A_MV']}，B_MV={d['B_MV']}")
        if int(d["N"]) != (128 if d["SCOPE"]=="READY" else 0):
            self.protocol(f"SCOPE={d['SCOPE']} 与 N={d['N']} 不匹配。","scope")
        if d["SCOPE"] == "FAIL":
            a("scope.fail","review","双路采样失败","SCOPE=FAIL，RATE="+d["RATE"],
              "检查 U1 的 ADC1、DMA1 通道 1 和 TIM4_CC4 配置。等待空闲后重新取样，再检查 U15 供电与信号。",
              "U1 U15 R45","ADC_A ADC_B VBUF")
        self.nor(d)

    def outside(self, fact):
        self.add("probe.outside","attention","标称换算超过 J5 的 5 V 使用范围",fact,
                 "先停止外部激励，确认共地、输入电压和参考误差。ADC 仍有读数不代表允许扩大输入范围。",
                 OSC_REFS,OSC_NETS)

    def nor(self, d):
        media = d["NOR"]
        ident = d["ID"]
        count, cap, bad = int(d["COUNT"]), int(d["CAP"]), int(d["BAD"])
        a = self.add
        if cap != 258048 or count > min(cap,258048):
            a("nor.capacity","attention","现场容量与 Rev.C 约定冲突",f"CAP={cap}，COUNT={count}",
              "4,096 个扇区各有 63 条数据槽，理论容量 258,048 条。CAP 是编译常量，核对原始应答和固件版本。",
              NOR_REFS,NOR_NETS)
        if ident != "EF4018" and (media!="SCAN" or ident!="000000"):
            a("nor.id","attention","未读到目标 JEDEC 标识","ID="+ident+"，NOR="+media,
              "复核 U14 的 208 mil 外形、1 脚、供电与 SPI1 信号。全零或全一也可能是通信故障。EF4018 不能确认完整订货型号。",
              NOR_REFS,NOR_NETS)
        if media != "READY":
            title, action = {
                "SCAN":("现场存储仍在扫描","等扫描完成再记录状态。扫描中的容量与序号不可用于判断存量。"),
                "FOREIGN":("检测到非本程序格式","保留介质，核对原始数据与固件版本。不要格式化或自动擦除。"),
                "LOST":("现场存储未正常识别","先核对 U14 方向、3.3 V、片选、两路上拉及 R35 的时钟通路。"),
                "ERROR":("现场存储读写或校验异常","停止非必要写入。保留原日志，排查供电、SPI1、写保护和异常掉电。")
            }[media]
            a("nor."+media, "note" if media=="SCAN" else "attention", title,
              "NOR="+media+"，ID="+ident+"，STORE="+d["STORE"],action,NOR_REFS,NOR_NETS)
        if bad:
            a("nor.isolated","review","现场存储有隔离扇区",f"BAD={bad} / 4096",
              "隔离可能来自未知格式、写入中断或序号断开。保留日志，勿直接按 BAD 判芯片坏块，也不能简单扣减整扇区记录数。",
              NOR_REFS,NOR_NETS)
        if int(d["DROP"]):
            a("nor.drop","review","本次启动有漏记计数","DROP="+d["DROP"]+"，STORE="+d["STORE"],
              "先核对 WAVE、HISTORY 导出和记录间隔。导出期间暂停启动新写入，DROP 统计漏记次数，导出序号仍可能连续。",
              NOR_REFS,NOR_NETS)

    def ir(self, d):
        for k in ("LAST", *IR_NAMES[1:]):
            code = int(d[k],16)
            if code and ((code ^ (code>>8)) & 0x00ff00ff) != 0x00ff00ff:
                self.add("ir.code","review","红外码不符合经典 NEC 反码关系",k+"="+d[k],
                         "核对原始应答与协议版本。全零表示未记录或未绑定，不能证明接收器失效。","U10 R22 U1","IR_IN IR_3V")
                break

    def error(self, reason):
        self.errors[reason if reason in {"BUSY","SCOPE","NOR","EEPROM","FOREIGN","EXPORT","LINE","ARGS","RANGE","UNSTABLE"} else "OTHER"] += 1
        table = {
            "BUSY":("设备正在处理其它操作","等扫描、保存或采样结束，再按单条命令复读。","",""),
            "SCOPE":("当前没有可读取的波形","在控制台核对短窗是否已就绪。","J5 U1","ADC_A ADC_B"),
            "FOREIGN":("存储格式保护","保留现有数据，不自动擦除介质。",NOR_REFS,NOR_NETS),
            "NOR":("现场记录未完成","查 LAB 的 NOR、ID 和 BAD，勿使用未完整结束的数据。",NOR_REFS,NOR_NETS),
            "EEPROM":("环境记录读取失败","核对 MEM 与 SKIP，保留已有数据。","U9","SCL2 SDA2"),
            "EXPORT":("导出与其它命令冲突","等收到完整结束行再发送下一条命令。","",""),
            "LINE":("串口输入格式错误","核对端口、波特率、单行命令长度和行结束符。",USB_REFS,USB_NETS),
        }
        title, action, refs, nets = table.get(reason, ("固件返回命令错误","核对原始请求、命令参数与设备当时状态。","",""))
        self.add("uart."+(reason if reason in table else "command"), "review", title, "ERR "+reason,
                 action, refs, nets)

    def finish(self):
        a = self.add
        last_pro = self.latest.get("PRO")
        if last_pro and last_pro["fields"]["DIRTY"] == "1":
            a("config.pending","review","最后一条 STATUS 仍有配置待保存","DIRTY=1",
              "等待 MEM=READY、DIRTY=0 再重启。固件至少等待 2.5 秒，两次写配置尝试间隔至少 30 秒。",
              "U9 U1","SCL2 SDA2",line=last_pro["line"])
        last_lab = self.latest.get("LAB")
        if last_lab and last_lab["fields"]["PWM"] != "OFF":
            a("pwm.requested","review","最后一条 LAB 仍显示 PWM 请求","PWM="+last_lab["fields"]["PWM"],
              "这是一条历史快照。若连接实板，按控制台说明手动关断并重新读取，关闭网页或串口不会保证输出停止。",
              "U1 R42 R43 J5","LAB_PWM SQUARE SMOOTH",line=last_lab["line"])
        if not self.blocks and not self.latest:
            a("input.empty","attention","没有可用于诊断的完整记录","未找到有效状态行或完整数据块。",
              "确认保存的是收到的原始文本或标准 CSV。若串口没有应答，核对 J1、J4、U11、U12 和 115200、8N1。",
              USB_REFS,USB_NETS,line=1)
        if self.count["ignored"]:
            a("input.ignored","note","有未解析的文本行",f"共跳过 {self.count['ignored']} 行。",
              "检查终端前缀、换行和编码。跳过的内容不会被当成测量或用于结论。",line=self.count["first_ignored"])
        return dict(name=self.name, sha256=self.sha, bytes=self.size, lines=self.line, sample=self.sample,
                    counts=dict(self.count), errors=dict(self.errors), pages=dict(self.pages), latest=self.latest,
                    transitions=self.transitions,
                    blocks=self.blocks, findings=sorted(self.messages.values(),
                        key=lambda m:(LEVELS.index(m["level"]), m["first_line"], m["code"])))

MISSING = {
    "sht": ("温湿度", "U6 R20 R21", "SCL2 SDA2"),
    "pa": ("气压", "U7 R20 R21", "SCL2 SDA2"),
    "xyz": ("三轴", "U8 R20 R21", "SCL2 SDA2"),
    "light": ("光敏 ADC", "U1 R13 R19", "LUX"),
    "meter": ("总线电压、电流和功率", METER_REFS, METER_NETS),
    "energy": ("累计能耗", "U13 U1", "SCL2 SDA2"),
    "pair": ("A/B 电压", "J5 U1 U15", "ADC_A ADC_B"),
}
WAVE_NOTES = {
    "clock_uncertain": ("review", "缺少可用的时钟条件", "先前 STATUS 含 PLL=FAIL，不能沿用 48 MHz 标称定时器假设。请先核实时钟与实际组率。"),
    "not_declared": ("note", "未声明回环条件", "CSV 不含激励参数。仅在已知同板接线和当时的频率、占空比时使用 --loop。"),
    "constant": ("note", "所声明的 PWM 为恒定电平", "0% 或 100% 占空比没有周期边沿，不能由此判接线方向。"),
    "alias": ("review", "基频达到或越过奈奎斯特边界", "调整组率并对照另一次采样。低频折回或近似水平线都可能来自采样相位。"),
    "sparse": ("review", "采样窗口不足以判断方向", "至少覆盖两个周期，每周期至少 8 组，且高低段各约 2 组。优先用 125 Hz、50%、每秒 2,000 组复测。"),
    "outside": ("attention", "输入范围需要优先核实", "核对两路输入幅度与共地后再做回环对比。"),
    "swapped": ("review", "波形更接近反接的两条回环线", "断电后核对 J5 第 5 脚至第 2 脚、第 6 脚至第 3 脚。确认线序后再查 R42、R43、C50 与两路缓冲。"),
    "deviation": ("review", "正反两种回环模型偏差都较大", "先核对这次采样的频率与占空比，再检查回环线、R42/R43、C50、U15 供电和分压。使用另一组率交叉验证。"),
    "ambiguous": ("note", "波形区分度不足", "正反模型差异不够明确或偏差较大。改用 125 Hz、50%、每秒 2,000 组并复查跳线。"),
    "closer_to_direct": ("note", "波形更接近约定接法", "这只比较理想模型下的形状与幅度。实际频率、偏置、参考电压和模拟带宽仍需独立仪表核对。"),
}


class Block:
    """Keep only aggregates until the whole stream is validated."""
    def __init__(self, kind, at, csv):
        self.kind, self.start, self.csv = kind, at, csv
        self.problem = ""
        self.n = self.dt = self.gaps = self.wrap = self.back = 0
        self.prev = self.first = self.uptime = self.end_count = None
        self.wave = []
        self.misses, self.current, self.longest = {}, {}, {}
        self.rtc = collections.Counter()
        self.low = self.high = None
        self.power_count = self.power_sum = self.negative = self.over = 0

    def reject(self, line, explanation):
        if not self.problem:
            self.problem = f"第 {line} 行，{explanation}"

    def add_row(self, text, number):
        if self.problem:
            return
        if not text.isascii() or len(text)>512:
            self.reject(number, "数据行超长或含非 ASCII 字符")
            return
        if self.n >= LIMIT[self.kind]:
            self.reject(number, "数据量超过固件容量")
            return
        if self.end_count is not None:
            self.reject(number, "END 之后仍有数据")
            return
        try:
            if self.kind == "WAVE":
                self.dt = wire.wave_row(text,self.n,self.dt)
                self.wave.append(tuple(map(int,text.split(",")[4:6])))
            else:
                seq = wire.history_row(text) if self.kind=="HISTORY" else wire.validate(text)
                if self.prev is not None:
                    delta = (seq-self.prev) & 0xffffffff
                    require(0 < delta < 0x80000000, "sequence")
                    if delta > 1:
                        if not self.csv and self.kind=="HISTORY":
                            self.reject(number, "原始 HISTORY 中的序号不连续")
                            return
                        self.gaps += 1
                    if seq < self.prev:
                        self.wrap += 1
                if self.first is None:
                    self.first = seq
                self.prev = seq
                self.log(text.split(","))
        except ValueError as exc:
            explain = {
                "inconsistent ADC conversion":"ADC 原码与毫伏换算不一致",
                "unsupported WAVE period":"波形组率不受支持",
                "invalid WAVE time":"t_us 时间轴中断",
                "invalid WAVE row":"波形列数或下标错误",
                "inconsistent INA226 reading":"INA226 电流步长或功率换算不一致",
                "sequence":"序号重复、逆序或跳变过大",
                "partial acceleration":"三轴只填入了部分读数",
                "inconsistent RTC status":"时间与 RTC 状态不一致",
            }.get(str(exc), "列数、时间、成对字段或数值范围异常")
            self.reject(number, explain)
            return
        self.n += 1

    def missing(self, group, absent):
        self.current[group] = self.current.get(group,0) + 1 if absent else 0
        self.misses[group] = self.misses.get(group,0) + int(absent)
        self.longest[group] = max(self.current[group],self.longest.get(group,0))

    def log(self, f):
        hist = self.kind == "HISTORY"
        self.rtc[f[3]] += 1
        for group, i in (("sht",4),("pa",6),("xyz",7),("light",10)):
            self.missing(group, not f[i+hist])
        if not hist:
            return
        for group,i in (("meter",12),("energy",15),("pair",16)):
            self.missing(group, not f[i])
        now = int(f[4])
        if self.uptime is not None and self.uptime > now:
            self.back += 1
        self.uptime = now
        if f[14]:
            mw = int(f[14])
            self.low = mw if self.low is None else min(mw,self.low)
            self.high = mw if self.high is None else max(mw,self.high)
            self.power_count += 1
            self.power_sum += mw
            self.negative += int(int(f[13])<0)
        if f[16]:
            self.over += int(max(int(f[16]),int(f[17]))>5000)

    def finish(self, report, last):
        if not self.csv and self.end_count is None:
            self.reject(last, "缺少独立的 END 计数")
        if self.end_count is not None and self.end_count != self.n:
            self.reject(last, "END 计数与接收行数不一致")
        if self.kind=="WAVE" and self.n != 128:
            self.reject(last, "双路短窗必须有 128 组")
        if self.problem:
            report.count["rejected_blocks"] += 1
            report.add("block.rejected."+self.kind, "attention", self.kind+" 整块未用于计算", self.problem,
                       "保留原件并重新导出。串口文本须含 END 计数，完整的独立 CSV 可以不带 END。",line=self.start)
            return
        b = dict(kind=self.kind, start_line=self.start, last_line=last, rows=self.n,
                 framing="csv_without_end" if self.end_count is None else "verified_end")
        report.blocks.append(b)
        report.count[self.kind] += 1
        if self.kind == "WAVE":
            self.finish_wave(report,b)
            return
        if not self.n:
            report.add("log.empty."+self.kind,"note",self.kind+" 没有可用记录","数据格式完整，条数为零。",
                       "核对是否开启了该类型的记录，确认间隔已到且存储可用。",line=self.start)
        b.update(first_seq=self.first,last_seq=self.prev,sequence_gaps=self.gaps,sequence_wraps=self.wrap,
                 missing=self.misses,longest_missing=self.longest,rtc=dict(self.rtc))
        if self.gaps:
            report.add("log.gaps."+self.kind,"review",self.kind+" 序号存在断点",f"发现 {self.gaps} 个断点。已区分 32 位正常回绕。",
                       "检查是否经过筛选、拼接或跳过损坏页。缺口没有插值，不能直接换算成丢失时间。",line=self.start)
        if any(state!="OK" for state in self.rtc):
            report.add("log.rtc."+self.kind,"review",self.kind+" 的日历时间可信度不一致",
                       "，".join(f"{k} {v} 条" for k,v in self.rtc.items()),
                       "仅按写入顺序查看记录。软件时间和未知日期需要另行校核。","U4 BT1","RTC_BAT SCL SDA",line=self.start)
        for key,n in self.misses.items():
            if n:
                desc,refs,nets = MISSING[key]
                hint = ("累计能量到达边界时固件会将该列留空。" if key=="energy" else
                        "对照同一时段的状态应答，检查启动、采样和总线情况。")
                report.add("log.missing."+self.kind+"."+key,"review",self.kind+" 缺少"+desc,
                           f"{n} / {self.n} 条缺失，最长连续 {self.longest[key]} 条。",
                           hint+"空白不作为零值参与计算。",refs,nets,line=self.start)
        if self.kind=="HISTORY":
            b.update(uptime_decreases=self.back,negative_current_rows=self.negative,above_5v_rows=self.over,
                     power_mw=dict(available=self.power_count,minimum=self.low,maximum=self.high,
                                   mean=round(self.power_sum/self.power_count,3) if self.power_count else None))
            if self.back:
                report.add("log.time","note","开机毫秒数出现回退",f"出现 {self.back} 次回退。",
                           "可能跨重启或约 49.7 天的计数回绕，不据此断定掉电，也不跨断点估算能耗。","U1","V3V3",line=self.start)
            if self.negative:
                report.add("log.negative","review","现场日志含负向电流",f"{self.negative} 条负值。",
                           "确认是否来自符号模拟。实际单向负载请先对照零偏、极性和独立仪表。",METER_REFS,METER_NETS,line=self.start)
            if self.over:
                report.add("log.outside","attention","现场记录中有输入超出标称范围",f"{self.over} 条 A 或 B 超过 5000 mV。",
                           "停止外部激励并核对输入电压和共地。",OSC_REFS,OSC_NETS,line=self.start)

    def finish_wave(self, report, b):
        prior = report.latest.get("PRO",{}).get("fields",{})
        uncertain = report.loop and prior.get("PLL")=="FAIL"
        data = analyse(self.wave,self.dt,None if uncertain else report.loop)
        if uncertain:
            data["interpretation"] = "clock_uncertain"
        b["wave"] = data
        interpretation = data["interpretation"]
        level,title,action = WAVE_NOTES[interpretation]
        fact = f"{data['rate_hz']} 组/秒，128 组。"
        if interpretation=="alias":
            fact += f" 标称定时器频率 {data['nominal_hz']} Hz，基频折叠到约 {data['fold_hz']} Hz。"
        if "direct_mae_mv" in data:
            fact += f" 平均绝对差为正接 {data['direct_mae_mv']} mV，反接 {data['swapped_mae_mv']} mV。"
        report.add("wave."+interpretation,level,title,fact,action,OSC_REFS,OSC_NETS,line=self.start)
        if max(max(row) for row in self.wave)>5000:
            report.add("wave.outside","attention","波形输入超出标称范围","A 或 B 换算值超过 5000 mV。",
                       "先停止外部激励并核对共地和输入电压。",OSC_REFS,OSC_NETS,line=self.start)


def _terminal(r, text):
    # Strip only the explicit, anchored capture formats documented in README.
    s = DATE_TAG.sub("",ANSI.sub("",text).strip(),count=1)
    if TX_TAG.match(s) or COMMAND.fullmatch(s):
        r.count["sent"] += 1
        return
    s = RX_TAG.sub("",s,count=1).strip()
    if not s:
        return
    if s.startswith(SAMPLE_TAG):
        r.sample = True
        return
    state = STATUS.match(s)
    fault = ERR.fullmatch(s)
    end = END.fullmatch(s)
    if r.block:
        if end:
            r.block.end_count = int(end[1])
            r.block.finish(r,r.line)
            r.block = None
            return
        if state or fault or s in HEADERS or s.startswith("OK"):
            r.block.finish(r,r.line-1)
            r.block = None
        else:
            r.block.add_row(s,r.line)
            return
    if s in HEADERS:
        new_block(r,s,False)
    elif state and s.isascii():
        r.state(state[1],s)
    elif fault:
        r.error(fault[1])
    elif s in ("OK","OK PENDING","OK CANCEL"):
        r.count["ack"] += 1
    elif re.match(r"^[0-9]{1,10},",s) and s.count(",") in (5,10,19):
        r.count["invalid"] += 1
        r.protocol("发现没有受支持表头的数值行，不能确定序列或导出是否完整。","orphan")
    elif end or s.startswith(("END","OK PRO","OK LAB","OK IR","seq,","sample,")):
        r.count["invalid"] += 1
        r.protocol("孤立结束行、未知表头或不完整的状态行。")
    else:
        if not r.count["first_ignored"]:
            r.count["first_ignored"] = r.line
        r.count["ignored"] += 1


def new_block(r, text, csv):
    require(r.count["headers"] < MAX_BLOCKS, f"每份记录最多处理 {MAX_BLOCKS} 个导出块")
    r.block = Block(HEADERS[text],r.line,csv)
    r.count["headers"] += 1


def _csv(r, text):
    if r.block is None:
        if not text and not r.count["invalid"]:
            return
        if text not in HEADERS or r.count["invalid"]:
            r.count["invalid"] += 1
            if r.count["invalid"]==1:
                r.protocol("请保留标准 6、11 或 20 列 CSV 表头。串口录屏请使用 .txt 或 .log。","csv")
            return
        new_block(r,text,True)
        return
    end = END.fullmatch(text)
    if end and r.block.end_count is None:
        r.block.end_count = int(end[1])
    else:
        r.block.add_row(text,r.line)


def read_capture(path: Path, loop=None, *, sample=False, known_samples=(), encoding="auto"):
    """Read only local files. Any malformed block contributes zero observations."""
    require(path.is_file(), "只接受本地普通文件")
    with path.open("rb") as f:
        st = os.fstat(f.fileno())
        require(st.st_size <= MAX_FILE, "单文件超过 64 MiB")
        sha = digest(f)
        marked = sample or bool(SAMPLE_NAMES.search(path.name)) or sha in known_samples
        r = Evidence(path.name,sha,st.st_size,marked,loop)
        marker = f.read(4)
        f.seek(0)
        if marker.startswith((codecs.BOM_UTF16_LE,codecs.BOM_UTF16_BE)):
            enc = "utf-16"
        else:
            enc = "gb18030" if encoding=="gb18030" else "utf-8-sig"
        csv = path.suffix.lower()==".csv"
        reader = io.TextIOWrapper(f,encoding=enc,errors="strict",newline=None)
        # Also recognise samples after plain-text encoding or EOL conversion.
        normalized = hashlib.sha256()
        try:
            while row := reader.readline(4098):
                r.line += 1
                require(r.line <= MAX_LINES,"超过 40 万行，请按完整应答分批保存")
                require(len(row)<=4097 and len(row.rstrip("\n"))<=4096,"存在超过 4096 字符的行")
                require("\x00" not in row,"内容含 NUL，请导出为文本")
                if known_samples:
                    normalized.update((row.rstrip("\n")+"\r\n").encode("utf-8"))
                if SAMPLE_TAG in row:
                    r.sample=True
                if csv:
                    _csv(r,row.rstrip("\n"))
                else:
                    _terminal(r,row)
                require(sum(r.count[k] for k in CHECKED) <= MAX_SNAPSHOTS,"单文件状态行超过 5 万条")
        finally:
            reader.detach()
        if normalized.hexdigest() in known_samples:
            r.sample = True
        if r.block:
            r.block.finish(r,r.line)
        f.seek(0)
        require(digest(f)==sha,"解析期间文件已变化，请先停止记录并保存副本")
        return r.finish()
