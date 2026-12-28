"""Self-contained Chinese report. All collected strings are text nodes only."""
from __future__ import annotations

import base64
import hashlib
import html
import re
from urllib.parse import quote

from board import HOME, PAGES
from evidence import BOARD, LEVELS, WAVE_NOTES

TITLES = {"attention":"先核实","review":"需复查","note":"读数提示"}
GROUPS = {"PRO":"STATUS","LAB":"LAB","IR":"IR","WAVE":"双路短窗","HISTORY":"现场记录","CSV":"环境日志"}
MISSING = {"sht":"温湿度","pa":"气压","xyz":"三轴","light":"光敏","meter":"电压、电流、功率","energy":"能量","pair":"A/B"}
CATEGORIES = {"rtc":"时间","i2c1":"总线","i2c2":"总线","display":"显示","panel":"显示","air":"环境","pose":"姿态",
              "eeprom":"存储","nor":"存储","log":"记录","wave":"波形","scope":"采样","probe":"模拟输入","meter":"能源",
              "uart":"串口","format":"数据","config":"配置","ir":"红外","light":"亮度","pwm":"输出","block":"导出","input":"输入"}


def e(value):
    return html.escape(str(value),quote=True)


def link(url, title, css=""):
    if not url:
        return f'<span class="{css}">{e(title)}</span>'
    return f'<a class="{css}" href="{e(url)}">{e(title)}</a>'


def relative(base, tail):
    return quote(base,safe="./")+"/"+tail if base else None


def nav(root, home, sample=False):
    title = link(relative(root,"index.html"),"ORBIT / 60 LAB","brand")
    right = [link(relative(root,folder+"/index.html"),name) for folder,name in
             [("Console","串口工作台"),("Viewer","板上定位"),("Footprints","封装图谱"),
              ("Fixture","探针治具"),("Manual","使用手册")]]
    if home and home!=".":
        right.insert(0,link(relative(home,'index.html'),'复核入口'))
    if not root:
        right = ["报告位于交付包外 · 工程跳转已停用"]
    return f'<header><div>{title}<i>REV.C</i></div><nav>{"".join(right)}</nav></header>'


def labels(root,refs,nets):
    items=[]
    for r in refs:
        item=BOARD["refs"][r]
        code=item["code"]
        href=relative(root,"Viewer/index.html#"+r)
        items.append(f'<a href="{e(href)}" title="{e(code+" · "+BOARD["items"][code]["mpn"])}">{r}</a>'
                     if href else f"<span>{r}</span>")
    sigs="".join(f"<code>{e(n)}</code>" for n in nets)
    return f'<div class="targets">{"".join(items)}{sigs}</div>' if refs or nets else ""


def part_table(root):
    body=[]
    def order(ref):
        letter,num=re.fullmatch(r"([A-Z]+)([0-9]+)",ref).groups()
        return ({"U":0,"J":1}.get(letter,2),letter,int(num))
    for ref,r in sorted(BOARD["refs"].items(),key=lambda p:order(p[0])):
        code=r["code"]
        item=BOARD["items"][code]
        nets=" · ".join(dict.fromkeys(n for _,n in r["pins"] if n))
        page=r["page"]
        anchor=link(relative(root,"Viewer/index.html#"+ref),ref,"part")
        land=link(relative(root,"Footprints/index.html#"+ref),code,"stock")
        sheet=link(relative(root,"Schematic/Orbit60Lab-Schematic.pdf#page="+str(page)),"P"+str(page))
        body.append(f'<tr><th scope="row">{anchor}</th><td>{land}<small>{e(item["mpn"])}</small></td>'
                    f'<td>{e(item["fp"])}<small>商城标注 {e(item["pkg"])}</small></td>'
                    f'<td>{e(nets)}</td><td>{sheet}</td></tr>')
    return f"""<section id="parts"><div class="block-title"><div><p class="over">BOARD INDEX</p>
    <h2>从位号找到封装与网络</h2></div><span class="quiet">255 个位号 · 49 个料号 · 123 个网络</span></div>
    <p class="intro">点位号看板上位置，点商城编号查封装，点页码看原理图。索引来自设计文件，实际焊装与替代料须核对实物。</p>
    <div class="search" hidden><label for="query">查找</label><input id="query" type="search"
    placeholder="U13、INA226、C49851 或 IS_P" autocomplete="off"><output id="matches" aria-live="polite">255 / 255</output></div>
    <div class="sheet" tabindex="0" aria-label="物料与网络索引"><table><thead><tr><th>位号</th><th>立创编号 / 型号</th>
    <th>工程封装 / 商城封装</th><th>连接网络</th><th>图页</th></tr></thead><tbody id="inventory">{"".join(body)}</tbody></table></div></section>"""


def svg(data):
    high=max(max(data["a_mv"]),max(data["b_mv"]))
    top=5000 if high<=5000 else 6600
    def coords(i,mv):
        return f"{i*760/127:.2f},{190-174*mv/top:.2f}"
    traces=[]
    for key,stroke in [("a_mv","#ffb15b"),("b_mv","#55ddcc")]:
        points=" ".join(coords(i,v) for i,v in enumerate(data[key]))
        traces.append(f'<polyline stroke="{stroke}" fill="none" stroke-width="2" vector-effect="non-scaling-stroke" points="{points}" />')
    background="".join(f'<path d="M{i*95} 8V190"/>' for i in range(9))
    background+="".join(f'<path d="M0 {16+i*43.5}H760"/>' for i in range(5))
    desc="A 为橙色，B 为青色，按固件额定组间隔连接。"+f"共 128 组，纵轴 0 至 {top/1000:g} V。"
    return f"""<div class="scope"><div class="scopeLabels"><span class="cha">A　橙</span><span class="chb">B　青</span>
    <span>{top/1000:g} V 满刻度</span><span>{data['rate_hz']:,} 组/秒</span></div>
    <svg viewBox="-2 0 764 200" preserveAspectRatio="none" role="img" aria-label="{e(desc)}">
    <g stroke="#2b504e" stroke-width="1">{background}</g>{"".join(traces)}</svg>
    <div class="scopeLabels ends"><span>0 ms</span><span>组起点 · A 先于 B</span><span>{data['last_us']/1000:g} ms</span></div></div>"""


def wave_panel(data, name):
    key=data["interpretation"]
    level,title,remark=WAVE_NOTES[key]
    chips=[]
    for c,d in data["channels"].items():
        chips.append(f'<div><small>{c} 输入 · 幅度范围</small><strong>{d["min_mv"]/1000:.3f} – {d["max_mv"]/1000:.3f} V</strong>'
                     f'<span>均值 {d["mean_mv"]/1000:.3f} V</span></div>')
    if "direct_mae_mv" in data:
        chips.append(f'<div><small>两路平均绝对差</small><strong>正接 {data["direct_mae_mv"]:.1f} mV</strong>'
                     f'<span>反接 {data["swapped_mae_mv"]:.1f} mV</span></div>')
    elif "fold_hz" in data:
        chips.append(f'<div><small>模型折叠频率</small><strong>{data["fold_hz"]:.3f} Hz</strong>'
                     f'<span>标称 {data["nominal_hz"]:.3f} Hz</span></div>')
    if "expected_hz" in data:
        tag=f'声明 {data["expected_hz"]:,} Hz · {data["expected_duty_pct"]}%'
    elif key=="clock_uncertain":
        tag="时钟异常 · 暂不拟合"
    else:
        tag="未给出当时激励"
    return f"""<article class="wave"><div class="block-title"><h3>{e(title)}</h3>
    <small>{e(name)}　{tag}</small></div>{svg(data)}<div class="metrics">{"".join(chips)}</div>
    <p class="intro">{e(remark)}</p></article>"""


def finding(m, root, file_no):
    level=m["level"]
    at=str(m["first_line"])
    if m["occurrences"]>1:
        at+=f'–{m["last_line"]} · {m["occurrences"]} 次'
    category=CATEGORIES.get(m["code"].split(".")[0],"记录")
    notes=""
    if m.get("last_fact") and m["last_fact"]!=m["fact"]:
        notes=f'<p class="fact">末次　{e(m["last_fact"])}</p>'
    refs=m["refs"]
    pinlines = ''.join('<div><dt>'+e(net)+'</dt><dd>'+e(' · '.join(pins))+'</dd></div>' for net,pins in m['pins'].items())
    detail = '<details class="pin-detail"><summary>相关网络与引脚</summary><dl>'+pinlines+'</dl></details>' if pinlines else ''
    anchor=link(relative(root,"Footprints/index.html#"+refs[0]),"查看 "+refs[0]+" 封装 ↗","jump") if refs and root else ""
    return f"""<article class="finding {level}" data-level="{level}">
    <div class="meta"><span class="dot">{TITLES[level]}</span><span>{category}</span>
    <a href="#file-{file_no}">记录 {file_no} · 行 {at}</a></div>
    <h3>{e(m["title"])}</h3><p class="fact">{e(m["fact"])}</p>{notes}
    <p>{e(m["action"])}</p>{labels(root,refs,m["nets"])}{detail}{anchor}</article>"""


def log_card(block):
    b=block
    detail="串口 END 已核对" if b["framing"]=="verified_end" else "独立 CSV · 无 END 证据"
    facts=[]
    if b["kind"]!="WAVE" and b["rows"]:
        facts.append(f'序号 {b["first_seq"]} 至 {b["last_seq"]} · 断点 {b["sequence_gaps"]} · 回绕 {b["sequence_wraps"]}')
        if b.get("power_mw"):
            p=b["power_mw"]
            if p["available"]:
                facts.append(f'有效功率 {p["available"]:,} 条 · {p["minimum"]} 至 {p["maximum"]} mW · 样本均值 {p["mean"]:g} mW')
            else:
                facts.append("无有效功率读数")
        if b.get("missing"):
            facts.append("缺测　"+" · ".join(f"{MISSING[k]} {v:,}" for k,v in b["missing"].items() if v)
                         if any(b["missing"].values()) else "已解析字段未见空白采样值")
    lines="".join(f'<p>{e(x)}</p>' for x in facts)
    return f"""<div class="log-entry"><b>{GROUPS[b['kind']]}　{b['rows']:,} 行</b>
    <small>原文行 {b['start_line']}–{b['last_line']} · {detail}</small>{lines}</div>"""


def observations(f):
    summary=[]
    pro=f["latest"].get("PRO",{}).get("fields")
    lab=f["latest"].get("LAB",{}).get("fields")
    def row(title,value,suffix=""):
        val="缺测" if value=="-" else value+suffix
        summary.append(f'<div><dt>{e(title)}</dt><dd>{e(val)}</dd></div>')
    if pro:
        row("末次页面",PAGES[pro["PAGE"]][0])
        row("RTC",pro["RTC"])
        row("温度",pro["TEMP_C"]," °C")
        row("湿度",pro["RH_PCT"]," %")
        row("站点气压",pro["PA"]," Pa")
        row("EEPROM",pro["MEM"])
    if lab:
        row("电流监测",lab["INA"])
        row("负载电压",lab["MV"]," mV")
        row("电流",lab["UA"]," µA")
        row("功率",lab["MW"]," mW")
        row("PWM 请求",lab["PWM"])
        row("现场存储",lab["NOR"])
        row("JEDEC",lab["ID"])
        row("现场条数",lab["COUNT"]+" / "+lab["CAP"])
    latest='<dl class="snapshot">'+"".join(summary)+'</dl>' if summary else ""
    if not f["transitions"]:
        return latest
    num=f["counts"]["transitions"]
    lines="".join(f'<li><code>{e(t["field"])}</code><span>{e(t["previous"])} → {e(t["current"])}</span>'
                  f'<small>行 {t["previous_line"]} → {t["line"]}</small></li>' for t in f["transitions"])
    return latest+f"""<details class="transitions"><summary>状态变化 · {num} 次</summary>
    <p>按同类应答在文件中的先后顺序比较，最多列前 48 次变化。SEEN 指读数存在，MISSING 指字段缺测。
    记录间隔未知，无法仅凭原文行号计算故障持续时间。</p><ol>{lines}</ol></details>"""


def file_card(f, i):
    states=[]
    for k in ("PRO","LAB","IR"):
        if k in f["latest"]:
            record=f["latest"][k]
            pairs="".join(f'<div><dt>{e(a)}</dt><dd>{e(b)}</dd></div>' for a,b in record["fields"].items())
            states.append(f'<details><summary>末次 {GROUPS[k]} · 原文行 {record["line"]}</summary><dl>{pairs}</dl></details>')
    blocks="".join(log_card(b) for b in f["blocks"])
    total=" · ".join(f"{GROUPS[k]} {f['counts'].get(k,0)}" for k in ("PRO","LAB","IR"))
    omitted=f["counts"].get("invalid",0)
    rejected=f["counts"].get("rejected_blocks",0)
    ignored=f["counts"].get("ignored",0)
    return f"""<article class="file" id="file-{i}"><div class="block-title">
    <h3>{i:02d}　{e(f['name'])}</h3><small>{f['bytes']:,} 字节 / {f['lines']:,} 行</small></div>
    <p>{total} · 异常文本行 {omitted:,} · 丢弃 {rejected} 个数据块 · 跳过 {ignored:,} 行</p>
    {observations(f)}{blocks}{"".join(states)}<p class="digest">SHA-256　{f['sha256']}</p></article>"""


def page_card(key,p,root):
    n=p["status_snapshots"]
    status=f'状态行 {n} 条' if n else '未见页面状态'
    return f"""<article><div class="block-title"><h3>{p["title"]} <code>{key}</code></h3>
    <span class="{'seen' if n else 'quiet'}">{status}</span></div>
    <p>{p['manual_check']}</p>{labels(root,p['refs'],p['nets'])}</article>"""


def document(title,body):
    styles=(HOME/"style.css").read_text("utf-8")
    script=(HOME/"local.js").read_text("utf-8")
    h=base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    return f"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{h}'; base-uri 'none'; form-action 'none'">
<title>{e(title)} · ORBIT / 60 LAB</title><style>{styles}</style></head>
<body><main>{body}</main><script>{script}</script></body></html>
"""


def render(d,root,home):
    sample=d["provenance"]=="simulation"
    source="固件模拟 · 不含实测" if sample else "外部记录 · 来源未核实"
    severity=d["findings_by_level"]
    counts=d["counts"]
    files=d["files"]
    declared=d["declared_loopback"]
    observations=[(i,m) for i,f in enumerate(files,1) for m in f["findings"]]
    observations.sort(key=lambda item:LEVELS.index(item[1]["level"]))
    title="首件诊断记录"
    note=("数据来自模拟或被标为样例，请与实物记录分开保存。" if sample else
          "文件来源由操作人核实。本页不识别设备身份，不将外部文件标为实测。")
    links=[link("#findings","诊断"),link("#evidence","输入"),link("#pages","九页复核"),link("#parts","位号")]
    if counts["WAVE"]:
        links.insert(0,link("#waves","波形"))
    links.append(link("report.json","JSON ↗"))
    metrics=[(str(len(files)),"输入文件"),(f"{counts['usable_rows']:,}","有效数据行"),
             (str(severity["attention"]),"先核实"),(str(severity["review"]),"需复查")]
    counter="".join(f"<div><strong>{n}</strong><small>{name}</small></div>" for n,name in metrics)
    body=nav(root,home)+f"""<article class="mast"><div><p class="over">FIRST ARTICLE　/　{d["report_id"]}</p>
    <h1>{title}</h1><p><b class="badge {'simulation' if sample else ''}">{source}</b></p></div>
    <div class="counters">{counter}</div></article>
    <p class="disclosure">{note} 仅提供排查线索，不作为首件放行、校准或器件真伪结论。</p>
    <nav class="sections">{"".join(links)}</nav>"""
    if counts["WAVE"]:
        cards="".join(wave_panel(b["wave"],f"记录 {i} · 行 {b['start_line']}")
                      for i,f in enumerate(files,1) for b in f["blocks"] if b["kind"]=="WAVE")
        body+=f'<section id="waves"><div class="block-title"><h2>双路短窗</h2><small>按名义组间隔绘制 · 128 组</small></div>{cards}'
        if declared:
            body+="""
            <details><summary>查看回环比较依据与限度</summary>
            <p>本批波形共用操作者声明的频率与占空比。状态行只表示当时的请求值，不能证明捕获发生时的接线或参数。
            采用 48 MHz 标称定时器、约 7 µs 通道间隔和每路 10 µs 输入滤波。约定 A 端接 J5 第 5 脚，
            B 端接第 6 脚，计入 200 kΩ 分压负载与滤波端约 952 µs 时间常数。分别搜索两种接法的起始相位，比较 256 个电压值的平均绝对差。</p>
            <p>至少两周期，每周期至少 8 组，且高低两段各约两组才做形状比较。差值较小的一侧须不超过 190 mV，
            另一侧须至少高出 220 mV 且不低于前者的 1.8 倍，才提示方向倾向。两侧均超过 300 mV 提示复测。
            这些是筛查规则，不能作为生产公差。基频达到采样组率一半时不判方向，低于一半也可能发生高次谐波折叠。</p></details>"""
        body+="</section>"
    filtered="".join(f'<button type="button" data-filter="{k}" aria-pressed="false">{TITLES[k]} {severity[k]}</button>' for k in LEVELS)
    listing="".join(finding(m,root,i) for i,m in observations)
    if not listing:
        listing='<p class="empty">这批输入没有触发具体规则。没有记录的功能仍需人工核实。</p>'
    body+=f"""<section id="findings"><div class="block-title"><div><p class="over">OBSERVATIONS</p><h2>从现象定位</h2></div>
    <div class="filters" hidden><button type="button" data-filter="all" aria-pressed="true">全部 {len(observations)}</button>{filtered}</div></div>
    <p class="intro">按文件分别分析。同类提示合并，标注首末发生行与次数。历史异常可能已经恢复，末次状态见输入记录。</p>
    <div class="findings">{listing}</div><p class="empty" id="none" hidden>当前筛选下没有对应提示。</p></section>
    <section id="evidence"><div class="block-title"><div><p class="over">SOURCE RECORDS</p><h2>输入与证据</h2></div>
    <span class="quiet">逐文件 SHA-256</span></div>
    <p class="intro">摘要按每类最后一条可解析的应答显示，各类状态可能来自不同时间。状态行不计入有效数据行。跳过内容、被丢弃的数据块及缺测字段均不参与数值计算。独立导出文件不能证明原串口传输完整。</p>
    {"".join(file_card(f,i) for i,f in enumerate(files,1))}</section>
    <section id="pages"><div class="block-title"><div><p class="over">MANUAL CHECKS</p><h2>九页人工复核</h2></div>
    <span class="quiet">出现过 {counts["status_pages"]} / 9 个页面名</span></div>
    <p class="intro">仅按 STATUS 中的 PAGE 统计，表示抓到了对应页面的状态行。切页记录不代表该功能已通过实物测试。</p>
    <div class="pages">{"".join(page_card(k,p,root) for k,p in d["page_map"].items())}</div></section>
    {part_table(root)}
    <footer><span>ORBIT / 60 LAB　·　Rev.C　·　{source}</span>{link(relative(home,"index.html"),"使用说明")}
    {link(relative(root,'Fixture/Orbit60Lab-Probe-A4.pdf'),'A4 探针卡') if root else ''}
    {link("report.json","查看 JSON")}{link("#","回到顶部 ↑")}</footer>"""
    return document(title+" · "+source,body)
