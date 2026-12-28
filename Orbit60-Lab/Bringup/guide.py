"""Build the entry page in memory. The three demonstrations use real WASM replies."""
from __future__ import annotations
from report import document, nav, part_table, link, svg
from diagnose import collect, files
from board import HOME

CASES = {
    "reference":(125,50,"常规回环","9 页状态、两套日志与同板回环。查看 128 组采样及两种接法的差值。"),
    "faults":(125,50,"缺测与接反","模拟多个器件缺测、INA 饱和与采样失败。交换虚拟缓冲区的 A/B，再让固件输出波形。"),
    "alias":(9750,50,"看似低频的信号","激励 9,750 Hz，每秒 10,000 组。观察基频折回，检查为何无法仅凭短窗判断接线。"),
}


def examples():
    data={}
    for key,(hz,duty,title,description) in CASES.items():
        d=collect([HOME/"samples"/(key+".txt")], (hz,duty))
        assert d["provenance"]=="simulation" and d["hardware_verdict"] is None
        data[key]=d
    return data


def guide(cases):
    demos=[]
    for key,(_,_,title,description) in CASES.items():
        wave=next(b["wave"] for b in cases[key]["files"][0]["blocks"] if b["kind"]=="WAVE")
        # The line in each compact preview comes from its own 128-row reply.
        preview="<svg "+svg(wave).split("<svg ")[1].split("</svg>")[0]+"</svg>"
        demos.append(f"""<article class="example">{preview}<h3>{title}</h3><p>{description}</p>
        <a href="reports/{key}/index.html">查看模拟报告 ↗</a></article>""")
    body=nav("..",".")+"""
    <article class="mast landing">
    <div><p class="over">FIRST ARTICLE　/　OFFLINE</p><h1>首件复核</h1>
    <p class="lead">把串口记录和 CSV 变成一份能查到焊盘的报告。</p></div>
    <div class="counters"><div><strong>9</strong><small>功能页</small></div><div><strong>255</strong><small>位号</small></div>
    <div><strong>49</strong><small>立创料号</small></div><div><strong>123</strong><small>网络</small></div></div>
    </article><p class="disclosure">本页不接触硬件。诊断程序只读取指定文件，在新目录内生成离线网页和 JSON。报告提供排查线索，实物仍需人工复验。</p>
    <nav class="sections"><a href="#demo">看示例</a><a href="#start">生成报告</a><a href="#parts">查位号</a>
    <a href="README.md">完整说明 ↗</a></nav>
    <section id="demo"><div class="block-title"><div><p class="over">FIRMWARE REPLAY</p><h2>三份模拟记录</h2></div>
    <b class="badge simulation">固件模拟 · 不含实测</b></div>
    <div class="examples">"""+"".join(demos)+"""</div></section>
    <section id="start"><div class="block-title"><div><p class="over">START HERE</p><h2>复核自己的记录</h2></div>
    <span class="quiet">Python 3.10 及以上 · 仅标准库</span></div><div class="quick">
    <article class="introcard"><h3>1　保存原始记录</h3>
    <p>在 <a href="../Console/index.html#scope">串口工作台</a> 里保存波形、现场日志或环境记录 CSV，保留原表头。
    也可以单独用终端保存 STATUS、LAB、IR 的完整应答。将下方示例文件名替换为自己的记录。</p>
    <p>终端使用 115200、8N1。纯文本中的 WAVE、HISTORY 和 CSV 应保留表头、全部数据与 END 行。
    <a href="../Firmware/PROTO-LAB.md">查看协议</a>。</p></article>
    <article class="introcard"><h3>2　用新目录生成报告</h3>
    <p>在 Bringup 目录打开终端。只需要一个输入文件，也可分开保存多个文件后一次读取。</p>
    <pre>python -B diagnose.py status.txt history.csv -o first-run</pre>
    <p>打开新目录内的 index.html。要核对字段或逐项跟踪问题，可读取同目录的 report.json。</p></article>
    <article class="introcard"><h3>3　仅在已知激励时比较回环</h3>
    <p>如果这份波形确实在给定接线和参数下采集，可明确填写当时的频率与占空比。例如 125 Hz、50%。</p>
    <pre>python -B diagnose.py wave.csv --loop 125 50 -o loop-review</pre>
    <p>不知道当时的参数就省略 --loop。程序不会拿当前 PWM 状态替代原始采样条件。</p></article>
    <article class="introcard"><h3>4　回到实板确认</h3>
    <p>从对应提示展开引脚清单。点位号看板上位置，点商城编号看封装。以 U13 为例，先区分 <a href="../Viewer/index.html#U13">板上位置</a>、
    <a href="../Footprints/index.html#U13">1 脚与封装</a>、<a href="../Schematic/Orbit60Lab-Schematic.pdf#page=9">R29 两端的取样网络</a>。</p>
    <p>可使用 <a href="../Fixture/Orbit60Lab-Probe-A4.pdf">A4 探针卡</a> 复核实物位置。采样前核对 <a href="../Firmware/LAB.md">J5 接线与实验边界</a>。结束后手动停止测试输出，并重新查询状态。诊断工具不会给设备发送命令。</p></article>
    </div></section>"""+part_table("..")+"""
    <footer><span>ORBIT / 60 LAB　·　离线首件复核</span><a href="README.md">操作说明</a>
    <a href="samples/digests.json">样例摘要</a><a href="#">回到顶部 ↑</a></footer>"""
    return document("首件复核",body)


def assets():
    cases=examples()
    records={"index.html":guide(cases).encode("utf-8")}
    for key,data in cases.items():
        folder=HOME/"reports"/key
        for name,body in files(data,folder).items():
            records["reports/"+key+"/"+name]=body
    return records
