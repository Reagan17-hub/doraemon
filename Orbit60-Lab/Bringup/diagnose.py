"""ORBIT / 60 LAB Rev.C offline first-article review. Python 3.10+."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from board import HOME, ROOT, PAGES, sha256
from evidence import BOARD, NETS, LEVELS, WIRE_SHA, MAX_ALL, read_capture, require
from report import render


def collect(paths, loop=None, sample=False, encoding="auto"):
    """Files stay independent. Never match one file's current state to another's trace."""
    require(1<=len(paths)<=12, "每次接受 1 至 12 个本地文件")
    if loop:
        require(len(loop)==2 and 1<=loop[0]<=20000 and 0<=loop[1]<=100,
                "回环条件为 1 至 20000 Hz、0 至 100 的整数百分比")
    require(encoding in ("auto","gb18030"),"编码选项无效")
    known = set(json.loads((HOME/"samples"/"digests.json").read_text("utf-8")).values())
    total = 0
    results = []
    for path in paths:
        p = Path(path)
        require(not str(p).startswith(("//","\\\\")), "请先把记录保存在本地")
        require(p.is_file(), "请选择存在的本地普通文件")
        total += p.stat().st_size
        require(total<=MAX_ALL,"总大小超过 128 MiB，请分批复验")
        entry = read_capture(p,loop,sample=sample,known_samples=known,encoding=encoding)
        require(not any(t["sha256"]==entry["sha256"] for t in results),"同一批记录里有重复文件")
        results.append(entry)
    kinds = {r["sample"] for r in results}
    require(len(kinds)==1,"识别到模拟样例和来源未核实的记录混用。请分成独立报告，勿混作实测。")
    has_sample = kinds.pop()
    counts = {k:sum(m["level"]==k for r in results for m in r["findings"]) for k in LEVELS}
    totals = {k:sum(r["counts"].get(k,0) for r in results) for k in
              ("PRO","LAB","IR","CSV","WAVE","HISTORY","invalid","rejected_blocks","ignored")}
    totals["usable_rows"] = sum(b["rows"] for r in results for b in r["blocks"])
    totals["status_pages"] = sum(any(k in r["pages"] for r in results) for k in PAGES)
    p_digest = sha256(HOME/"parts.json")
    rules_digest = hashlib.sha256("".join(sha256(HOME/name) for name in
        ("board.py","evidence.py","waveform.py","diagnose.py","report.py")).encode()).hexdigest()
    identifier = hashlib.sha256(json.dumps([rules_digest,WIRE_SHA,p_digest,has_sample,loop,
       [[r["name"],r["sha256"]] for r in results]],ensure_ascii=False).encode()).hexdigest()
    page_map = {key:dict(title=v[0],status_snapshots=sum(s["pages"].get(key,0) for s in results),
                         refs=v[1].split(),nets=v[2].split(),manual_check=v[3]) for key,v in PAGES.items()}
    return dict(schema="orbit60lab.bringup/1",product="ORBIT / 60 LAB Rev.C",
                provenance="simulation" if has_sample else "external_unverified",
                non_certifying=True,hardware_verdict=None,report_id=identifier[:12].upper(),
                declared_loopback={"hz":loop[0],"duty_pct":loop[1]} if loop else None,
                design={"ref_count":len(BOARD["refs"]),"item_count":len(BOARD["items"]),
                        "net_count":len(NETS),"map_sha256":p_digest},
                validator_sha256=WIRE_SHA,analysis_sha256=rules_digest,
                findings_by_level=counts,counts=totals,page_map=page_map,files=results)


def serialise(data):
    return (json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode("utf-8")


def relative(output: Path, to: Path):
    """Only link within a shared delivery tree, never emit private absolute paths."""
    resolved = output.resolve()
    if not resolved.is_relative_to(ROOT.resolve()):
        return None
    return Path(os.path.relpath(to.resolve(),resolved)).as_posix()


def files(result, destination):
    return {"index.html":render(result, relative(destination,ROOT), relative(destination,HOME)).encode("utf-8"),
            "report.json":serialise(result)}


def publish(result, destination):
    # Existing files and directories are never overwritten, even on a repeated run.
    require(not str(destination).startswith(("//","\\\\")),"请输出到本地新目录")
    require(destination.parent.is_dir(),"请先选择已存在的父目录")
    require(not destination.exists() and not destination.is_symlink(),"输出路径已存在，请改用新的目录名")
    output = files(result,destination)
    destination.mkdir()
    for name,body in output.items():
        with (destination/name).open("xb") as f:
            f.write(body)


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读分析 Rev.C 串口文本与 CSV，写入新报告目录。不会连接设备。")
    parser.add_argument("records",type=Path,nargs="+",metavar="记录",help="串口应答 .txt / .log 或独立 .csv")
    parser.add_argument("-o","--out",required=True,type=Path,metavar="新目录",help="必须为尚不存在的本地目录")
    parser.add_argument("--sample",action="store_true",help="本批全部来自模拟。不能把它作为实测报告")
    parser.add_argument("--encoding",choices=["auto","gb18030"],default="auto",help="默认识别 UTF-8 与带 BOM 的 UTF-16")
    parser.add_argument("--loop",type=int,nargs=2,metavar=("频率Hz","占空比"),
                        help="明确声明每份 WAVE 的同板回环参数。未给时只统计信号，不猜测接线")
    args = parser.parse_args(argv)
    try:
        result = collect(args.records,args.loop,args.sample,args.encoding)
        publish(result,args.out)
    except (OSError, ValueError) as exc:
        if isinstance(exc, UnicodeError):
            message = "文本解码失败，请导出 UTF-8、带 BOM 的 UTF-16，或指定 --encoding gb18030"
        elif isinstance(exc,OSError):
            message = "读取或写入失败，请检查路径、权限和磁盘空间。已有文件保持原样"
        else:
            message = str(exc)
        print("未完成报告。"+message,file=sys.stderr)
        return 2
    counts = result["findings_by_level"]
    source = "模拟记录" if result["provenance"]=="simulation" else "外部记录，来源未核实"
    print(f"{source} · 报告 {result['report_id']} · 先核实 {counts['attention']} 项，需复查 {counts['review']} 项。")
    print("新目录内已生成 index.html 与 report.json。此报告不判定实物合格。")
    return 1 if counts["attention"] or counts["review"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
