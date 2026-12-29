"""Check a second JLCEDA Pro 4.1.126 export of the same saved board.

This is a conservative command comparison, separate from the visual differ. Keep all selected
apertures, the actual macro bodies, unit/format statements, draw order, duplicates and comments.
Only the exporter clock, unused definitions, aperture numbers and line endings may differ.
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from pathlib import Path

from layout_compare import digest, require, write

from . import plane_gerber as gb
from .bypass_legend import read as read_legend

PRIMARY = {gb.TOP: "TopLayer", gb.BOTTOM: "BottomLayer", gb.OUTLINE: "BoardOutlineLayer"}
INNER = {gb.INNER[15]: "InnerLayer1", gb.INNER[16]: "InnerLayer2"}
OPTIONAL = {
    "Gerber_BottomSilkscreenLayer.GBO",
    "Gerber_BottomSolderMaskLayer.GBS",
    "Gerber_TopPasteMaskLayer.GTP",
    "Gerber_BottomPasteMaskLayer.GBP",
    "Gerber_DocumentLayer.GDL",
    "Gerber_DrillDrawingLayer.GDD",
}
STAMP = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}"
INK = {
    "Gerber_TopSilkscreenLayer.GTO": "TopSilkscreenLayer",
    "Gerber_TopSolderMaskLayer.GTS": "TopSolderMaskLayer",
}
OTHER = {"FlyingProbeTesting.json", "PCB下单必读.txt"}
REQUIRED = set(PRIMARY) | set(INK) | {gb.PTH, gb.VIA}


def resolve(name, raw):
    if name in OTHER:
        return raw, 0
    text = raw.decode("ascii")
    require(not re.search(r"[^\x20-\x7e\r\n]", text), "Unexpected Gerber control character")
    lines = text.replace("\r\n", "\n").split("\n")
    require(len(lines) < 120000 and "\r" not in "\n".join(lines), "Unexpected line format or count")
    if name in {gb.PTH, gb.VIA}:
        gb.drills(text)
        require(
            re.fullmatch(r";EasyEDA Pro Client v4\.1\.126, " + STAMP, lines[2]),
            "Need the original Pro drill export",
        )
        lines[2] = ";EasyEDA Pro Client v4.1.126"
        return "\n".join(lines).encode("ascii"), 0
    layer = Path(name).stem.removeprefix("Gerber_")
    require(
        len(lines) > 5
        and lines[0] == f"G04 Layer: {layer}*"
        and re.fullmatch(r"G04 EasyEDA Pro v4\.1\.126, " + STAMP + r"\*", lines[1])
        and text.rstrip().endswith("M02*")
        and gb.FORMAT in lines
        and "%MOMM*%" in lines,
        "Unsupported Pro layer or exporter version: " + name,
    )
    if name in PRIMARY:
        gb.artwork(text, PRIMARY[name])
    elif name in INNER:
        gb.artwork(text, INNER[name])
    elif name in INK:
        read_legend(text, INK[name])
    lines[1] = "G04 EasyEDA Pro v4.1.126*"
    uses, definitions, commands = set(), {}, []
    started = region = selected = False
    for line in lines:
        if m := re.fullmatch(r"%ADD([1-9]\d{1,4})([A-Za-z][A-Za-z0-9_.,X+-]{0,130})\*%", line):
            require(not started and m[1] not in definitions, "Late or duplicate aperture")
            definitions[m[1]] = m[2]
        elif m := re.fullmatch(r"G54D([1-9]\d{1,4})\*", line):
            started = selected = True
            key = m[1]
            require(key in definitions, "Undefined selected aperture")
            uses.add(key)
            commands.append("USE " + definitions[key])
        else:
            # Only this exporter subset. No implicit selections, aperture blocks,
            # repeated images, standalone D-codes or unrecognised operations.
            pen = re.fullmatch(r"G0[123]X-?\d+Y-?\d+(?:I-?\d+J-?\d+)?D0[123]\*", line)
            require(
                line in ("", gb.FORMAT, "%MOMM*%", "G75*", "G36*", "G37*", "M02*")
                or re.fullmatch(r"G04 [^*%]*\*", line)
                or pen
                or re.fullmatch(r"%AM(?:RoundRect|IconRect)\*[^%]{1,2048}\*%", line),
                "Unsupported command in " + name,
            )
            if line == "G36*":
                require(not region, "Nested Gerber region")
                started = region = True
            elif line == "G37*":
                require(region, "Unexpected end of Gerber region")
                region = False
            elif pen:
                require(
                    (region and not line.endswith("D03*")) or (not region and selected),
                    "Unbound drawing command",
                )
            commands.append(line)
    require(uses and not region, "Missing selected aperture or unclosed region on " + name)
    return "\n".join(commands).encode("ascii"), len(definitions) - len(uses)


def inventory(path):
    require(path.stat().st_size <= gb.MAX_ZIP, "Supply two Pro ZIPs of up to 32 MiB")
    blob = path.read_bytes()
    entries = {}
    with zipfile.ZipFile(io.BytesIO(blob)) as pack:
        names = set(pack.namelist())
        four = bool(names.intersection(INNER))
        gb.files(blob, legend=True, four_layer=four)  # bounds, member paths and required plotting layers
        required = REQUIRED | set(INNER) if four else REQUIRED
        auxiliary = {gb.CUSTOM} if four else set()
        require(
            required <= names <= required | OPTIONAL | OTHER | auxiliary,
            "Use Pro two- or four-layer archives with drills, silk and mask",
        )
        for obj in pack.infolist():
            require(
                obj.file_size <= 8 << 20
                and not obj.flag_bits & 1
                and obj.compress_type in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED),
                "Unsupported member",
            )
            raw = pack.read(obj)
            normalized, unused = resolve(obj.filename, raw)
            entries[obj.filename] = dict(
                sha256=digest(raw), resolvedSha256=digest(normalized), unused=unused
            )
    return digest(blob), entries


def compare(before, after):
    first, a = inventory(before)
    second, b = inventory(after)
    require(a.keys() & INNER.keys() == b.keys() & INNER.keys(), "Different layer counts")
    changes = []
    rows = []
    for key in sorted(set(a) | set(b)):
        x, y = a.get(key), b.get(key)
        if x is None or y is None:
            state = "added" if x is None else "missing"
        elif x["sha256"] == y["sha256"]:
            state = "identical"
        elif x["resolvedSha256"] == y["resolvedSha256"]:
            state = "sameCommands"
        else:
            state = "changed"
        if state not in ("identical", "sameCommands"):
            changes.append(key)
        rows.append(dict(file=key, status=state, before=x, after=y))
    return dict(
        ok=not changes,
        decision="review" if changes else "match",
        mode="jlceda-reexport",
        beforeSha256=first,
        afterSha256=second,
        identicalBytes=first == second,
        changed=changes,
        members=rows,
    )


def render(result):
    cells = []
    labels = dict(
        identical="内容相同", sameCommands="指令一致", changed="需复核", added="新增", missing="缺失"
    )
    for r in result["members"]:

        def field(k):
            return str(r[k]["unused"]) if r[k] else "—"

        bad = r["file"] in result["changed"]
        cells.append(
            f'<tr class="{"bad" if bad else ""}"><td>{html.escape(r["file"])}</td>'
            f"<td>{labels[r['status']]}</td><td>{field('before')} / {field('after')}</td></tr>"
        )
    status = "复核差异" if not result["ok"] else "重导指令一致"
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Gerber 重导核对</title><style>
body{{margin:auto;max-width:900px;padding:22px;color:#173e39;font:15px/1.6 system-ui,sans-serif}}
table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;padding:9px;border-bottom:1px solid #dae4df}}
th{{background:#e3f2ec}}code,td{{overflow-wrap:anywhere}}.bad{{color:#983206;background:#fff4e5}}
small{{color:#587569}} @media(max-width:500px){{td,th{{padding:6px;font-size:13px}}}}
</style><main><small>嘉立创 EDA 专业版 4.1.126 · 同一版工程重复出图</small>
<h1>{status}</h1><p>原始 ZIP 字节{"一致" if result["identicalBytes"] else "不同"}。共 {len(cells)} 个文件，需复核 {len(result["changed"])} 个。</p>
<table><thead><tr><th>文件</th><th>核对</th><th>未用光圈数（前 / 后）</th></tr></thead>
<tbody>{"".join(cells)}</tbody></table>
<p>展开实际选用的光圈，忽略未使用的光圈定义、导出时刻及换行差异。保留指令顺序、重复绘制与宏正文。附带的非图层文件逐字节比较。此结果不验证电路或制造合规性。</p>
<p>原始 ZIP 的 SHA-256</p><code>{result["beforeSha256"]}<br>{result["afterSha256"]}</code></main></html>""".encode()


def check(args):
    result = compare(args.before, args.after)
    if args.out_html:
        write(args.out_html, render(result))
    return result
