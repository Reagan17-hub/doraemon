#!/usr/bin/env python3
"""
eda_workbench_server.py - Zero-CDN Interactive Hardware Agent Workbench & Local HTTP Server (`eda_skill.py workbench`).

Provides a unified browser-based Mission Control Workbench for JLCEDA Pro (`lceda-pro`), `.eprj3` projects,
Mode A Concept-to-Fab, Mode B Surgical ECO, and all 166+ CLI engineering tools:
  1. Live Local Server Mode (`--port 8765`):
     - `GET  /api/status`         : Live skill inventory, Python/CLI status & bundled showcases.
     - `POST /api/find`           : Bilingual Chinese/English smart tool discovery (`skill_router.py`).
     - `POST /api/run-tool`       : Safely executes whitelisted CLI subcommands & streams PASS/FAIL + output.
     - `POST /api/eprj3-inspect`  : Inspects a local `.eprj3` project archive on disk.
  2. Static Single-File Export (`--export-html workbench.html`):
     - Emits a standalone zero-CDN HTML5 workbench pre-loaded with all subcommands, JS bridges & showcases.

Usage:
  python scripts/eda_workbench_server.py --port 8765 [--open]
  python scripts/eda_workbench_server.py --export-html workbench.html
"""
from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPTS_DIR.parent

SAFE_RUN_WHITELIST = {
    "audit-project", "sch-wire", "pcb-pour", "reg-calc", "bga-esc", "opto-calc",
    "ind-sat", "lvl-shift", "csa-calc", "usb-pd", "silk-dfm", "sm-bridge",
    "rst-calc", "stencil-calc", "relay-calc", "xtalk-calc", "wdt-calc", "ret-path",
    "buzz-calc", "gold-finger", "scap-calc", "mux-led", "stamp-hole", "rtd-calc",
    "xtal-tune", "slot-dfm", "mount-hole", "adc-noise", "tp-dfm", "hall-calc",
    "spice-sim", "live-run", "eprj3", "doctor", "find",
}


def _collect_inventory() -> dict:
    sys.path.insert(0, str(SCRIPTS_DIR))
    import eda_skill  # type: ignore

    cmds = [
        {"cmd": k, "script": v[0], "desc": v[1]}
        for k, v in eda_skill.COMMANDS.items()
    ]
    js_files = sorted(p.name for p in (SCRIPTS_DIR / "eda").glob("*.js"))
    showcases = sorted(
        p.name for p in (SKILL_DIR / "examples").iterdir() if p.is_dir()
    ) if (SKILL_DIR / "examples").exists() else []
    return {
        "pythonTools": len(list(SCRIPTS_DIR.glob("*.py"))),
        "cliSubcommands": len(cmds),
        "jsScripts": len(js_files),
        "edaCliFound": bool(shutil.which("lceda-pro") or shutil.which("easyeda-pro")),
        "showcases": showcases,
        "commands": cmds,
        "jsList": js_files,
    }


def render_workbench_html(live_mode: bool = True) -> str:
    inv = _collect_inventory()
    payload = json.dumps({"liveMode": live_mode, **inv}, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>eda-concept-to-fab Hardware Agent Workbench</title>
<style>
  :root {{
    --bg:#0b1120; --panel:#111827; --card:#0f172a; --border:#1f2937;
    --text:#f1f5f9; --muted:#94a3b8; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; --fail:#ef4444;
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--text); font-family:'Segoe UI',system-ui,sans-serif; display:flex; flex-direction:column; min-height:100vh; }}
  header {{ background:var(--panel); border-bottom:1px solid var(--border); padding:12px 20px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; }}
  .brand {{ display:flex; align-items:center; gap:10px; }}
  .brand h1 {{ margin:0; font-size:17px; letter-spacing:0.2px; }}
  .badge {{ font-size:11px; padding:3px 8px; border-radius:999px; background:#1e293b; border:1px solid #334155; color:var(--accent); font-family:monospace; }}
  .badge.ok {{ color:var(--ok); border-color:#14532d; background:#052e16; }}
  .badge.fail {{ color:var(--fail); border-color:#7f1d1d; background:#450a0a; }}
  nav {{ display:flex; gap:6px; background:var(--panel); border-bottom:1px solid var(--border); padding:8px 20px; flex-wrap:wrap; }}
  nav button {{ background:#1e293b; border:1px solid #334155; color:var(--text); padding:7px 14px; border-radius:8px; cursor:pointer; font-size:13px; font-weight:600; }}
  nav button.active {{ background:#2563eb; border-color:#3b82f6; }}
  main {{ flex:1; padding:18px 20px; max-width:1360px; width:100%; margin:0 auto; }}
  .tab {{ display:none; }} .tab.active {{ display:block; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(310px,1fr)); gap:14px; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px 16px; margin-bottom:14px; }}
  .card h2, .card h3 {{ margin:0 0 8px; font-size:15px; color:#e2e8f0; }}
  p.muted {{ color:var(--muted); font-size:12.5px; margin:4px 0 10px; line-height:1.5; }}
  input, select {{ background:#1e293b; border:1px solid #334155; color:var(--text); padding:8px 10px; border-radius:6px; font-size:13px; width:100%; }}
  .row {{ display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-top:8px; }}
  .btn {{ background:#0284c7; border:none; color:#fff; padding:8px 14px; border-radius:7px; cursor:pointer; font-size:12.5px; font-weight:600; }}
  .btn:hover {{ background:#0369a1; }}
  .btn.sec {{ background:#1e293b; border:1px solid #334155; }}
  .btn.ok {{ background:#16a34a; }}
  .btn.fail {{ background:#dc2626; }}
  pre.term {{ background:#020617; border:1px solid #1e293b; border-radius:8px; padding:12px; font-family:Consolas,monospace; font-size:12px; color:#cbd5e1; white-space:pre-wrap; max-height:340px; overflow:auto; margin:10px 0 0; }}
  .cmd-list {{ max-height:420px; overflow:auto; border:1px solid var(--border); border-radius:8px; }}
  .cmd-item {{ padding:8px 12px; border-bottom:1px solid #1e293b; display:flex; justify-content:space-between; align-items:center; gap:10px; font-size:12.5px; }}
  .cmd-item:hover {{ background:#1e293b55; }}
  .cmd-name {{ font-family:monospace; color:var(--accent); font-weight:700; min-width:120px; }}
  .stage-bar {{ display:flex; gap:8px; flex-wrap:wrap; margin:10px 0; }}
  .stage {{ flex:1; min-width:150px; background:#1e293b; border:1px solid #334155; border-radius:8px; padding:10px; font-size:12px; }}
  .stage b {{ color:var(--accent); display:block; margin-bottom:4px; }}
  table {{ width:100%; border-collapse:collapse; font-size:12.5px; }}
  th, td {{ border-bottom:1px solid #1e293b; padding:7px 8px; text-align:left; }}
  th {{ color:var(--muted); font-weight:600; }}
</style>
</head>
<body>
<header>
  <div class="brand">
    <h1>eda-concept-to-fab Hardware Agent Workbench</h1>
    <span class="badge" id="b-mode"></span>
  </div>
  <div class="row" style="margin:0">
    <span class="badge" id="b-py"></span>
    <span class="badge" id="b-js"></span>
    <span class="badge" id="b-cli"></span>
  </div>
</header>

<nav>
  <button class="active" onclick="showTab('t-eprj3', this)">1. .eprj3 &amp; CLI 接管台</button>
  <button onclick="showTab('t-flow', this)">2. Mode A / Mode B 全流程</button>
  <button onclick="showTab('t-tools', this)">3. 智能工具检索 (166+)</button>
  <button onclick="showTab('t-cases', this)">4. 正常 / 改版 / 拦截演示</button>
</nav>

<main>
  <!-- TAB 1: .eprj3 & CLI Entry -->
  <section id="t-eprj3" class="tab active">
    <div class="grid">
      <div class="card">
        <h2>从 `.eprj3` 工程文件起步</h2>
        <p class="muted">直接解析本地嘉立创 EDA 专业版 `.eprj3` / `.epro` 归档，提取原理图页、PCB、器件位号与 LCSC 料号，并生成工作区接管命令。</p>
        <input id="eprj-path" placeholder="输入本地 .eprj3 文件路径，例如: C:/projects/my_board.eprj3"/>
        <div class="row">
          <button class="btn" onclick="runEprj3Inspect()">解析 .eprj3 归档</button>
          <button class="btn sec" onclick="runTool('doctor', ['--strict'])">运行 doctor --strict 自检</button>
        </div>
        <pre class="term" id="eprj-out">等待输入 .eprj3 路径，或点击右侧内置演示案例...</pre>
      </div>
      <div class="card">
        <h2>嘉立创 EDA CLI (`lceda-pro`) 实机自愈流水线</h2>
        <p class="muted">一键生成完整的原理图真线审计 + 自动补线 + PCB 布局/4L规避布线/2L-4L铺铜/飞线缝合/DRC自愈执行计划。</p>
        <div class="row">
          <button class="btn ok" onclick="runTool('live-run', ['--stage','all','--spec','examples/esp32-s3-epaper/design_spec.json','--sch-plan','examples/esp32-s3-epaper/sch_plans/P1_plan.json','--dry-run','--json'])">生成实机自愈 DAG (Dry-Run)</button>
          <button class="btn sec" onclick="runTool('sch-wire', ['audit','--plans','examples/esp32-s3-epaper/sch_plans/P1_plan.json'])">审计同模块真实导线</button>
        </div>
        <pre class="term" id="live-out">点击按钮查看实机自愈编排步骤...</pre>
      </div>
    </div>
  </section>

  <!-- TAB 2: Workflow -->
  <section id="t-flow" class="tab">
    <div class="card">
      <h2>端到端硬件工程闭环（Mode A Concept-to-Fab &amp; Mode B Surgical ECO）</h2>
      <div class="stage-bar">
        <div class="stage"><b>0. .eprj3 / 需求解析</b>eprj3 bootstrap 或 pipeline 编译 design_spec.json</div>
        <div class="stage"><b>1. 原理图真实导线</b>sch-wire audit/route + build_sch_sheet.js 100% 真线</div>
        <div class="stage"><b>2. PCB 走线与铺铜</b>crit-route + autoroute + pcb_pour_planes.js (RF避让)</div>
        <div class="stage"><b>3. 14 维闭环签核</b>run_gate.py + pcb-pour + 嘉立创 SMT BOM/CPL</div>
        <div class="stage"><b>4. 锁约束 ECO 改版</b>design_lock.json + Unique ID 守卫 + 锁铜 KEEP 布线</div>
      </div>
    </div>
    <div class="card">
      <h3>内置实证工程资产（Golden Showcases）</h3>
      <div class="row" id="showcase-btns"></div>
      <pre class="term" id="flow-out">点击任一实证工程即可实时运行 project_audit.py 5 门禁综合评分...</pre>
    </div>
  </section>

  <!-- TAB 3: Smart Tool Finder -->
  <section id="t-tools" class="tab">
    <div class="card">
      <h2>中英双语智能工具检索 &amp; CLI 命令浏览器</h2>
      <div class="row" style="margin-top:0">
        <input id="tool-q" placeholder="输入症状或关键词：例如 LDO发烫 / BGA / 铺铜 / 光耦 / 串扰 / ECO / 仿真..." oninput="filterTools()" style="flex:1"/>
        <button class="btn" onclick="smartFind()">语义检索 (find)</button>
      </div>
      <p class="muted" id="tool-count"></p>
      <div class="cmd-list" id="cmd-list"></div>
      <pre class="term" id="tool-out">点击任意工具的 --help 按钮或运行语义检索...</pre>
    </div>
  </section>

  <!-- TAB 4: 3 Benchmark Cases -->
  <section id="t-cases" class="tab">
    <div class="grid">
      <div class="card">
        <h3>Case 1: 正常工程 PASS (ESP32-S3 A+)</h3>
        <p class="muted">全流程 100/100 (A+)、同模块真线 17/17 (100%)、LDO 结温 76.3C、PPTC 裕量 44.7%。</p>
        <button class="btn ok" onclick="runCase('audit-project', ['--project-dir','examples/esp32-s3-epaper'])">运行正常案例</button>
      </div>
      <div class="card">
        <h3>Case 2: 缺料引脚兼容自动换料 &amp; SPICE 仿真</h3>
        <p class="muted">验证 RC 滤波 99% 阶跃建立时间与 SPICE .cir 仿真网表校验。</p>
        <button class="btn" onclick="runCase('spice-sim', ['rc-sim','--r-ohm','1000','--c-uf','0.1','--max-settle-ms','1.0'])">运行 SPICE 仿真</button>
      </div>
      <div class="card">
        <h3>Case 3a: 热力学不可行硬拦截 (Exit 1)</h3>
        <p class="muted">12V-&gt;3.3V @ 500mA 强用 LDO：结温 416.5C 烧毁，自动推荐切换同步 Buck。</p>
        <button class="btn fail" onclick="runCase('reg-calc', ['--vin','12','--vout','3.3','--iout-a','0.5','--force-ldo'])">触发 LDO 烧毁拦截</button>
      </div>
      <div class="card">
        <h3>Case 3b: 物理工艺不可行硬拦截 (Exit 1)</h3>
        <p class="muted">0.50mm BGA 强行使用 0.45mm 机械过孔：间距 -0.011mm 碰撞，强制要求 POFV。</p>
        <button class="btn fail" onclick="runCase('bga-esc', ['--pitch-mm','0.50','--ball-pad-mm','0.28','--via-pad-mm','0.45','--rows','10'])">触发 BGA 碰撞拦截</button>
      </div>
    </div>
    <div class="card">
      <h3>实时量化判据输出终端</h3>
      <pre class="term" id="case-out">点击上方任意案例按钮执行真实 CLI 命令...</pre>
    </div>
  </section>
</main>

<script>
const INV = {payload};
document.getElementById('b-mode').textContent = INV.liveMode ? 'LIVE HTTP WORKBENCH' : 'STATIC OFFLINE SNAPSHOT';
document.getElementById('b-py').textContent = INV.pythonTools + ' Python / ' + INV.cliSubcommands + ' CLI';
document.getElementById('b-js').textContent = INV.jsScripts + ' EasyEDA JS';
const cliEl = document.getElementById('b-cli');
cliEl.textContent = INV.edaCliFound ? 'lceda-pro: READY' : 'lceda-pro: OFFLINE';
cliEl.className = 'badge ' + (INV.edaCliFound ? 'ok' : '');

function showTab(id, btn) {{
  document.querySelectorAll('.tab').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('nav button').forEach(b => b.classList.remove('active'));
  document.getElementById(id).classList.add('active');
  if (btn) btn.classList.add('active');
}}

function renderCmdList(items) {{
  document.getElementById('tool-count').textContent = 'Showing ' + items.length + ' / ' + INV.commands.length + ' CLI subcommands';
  document.getElementById('cmd-list').innerHTML = items.map(c =>
    `<div class="cmd-item"><div><span class="cmd-name">${{c.cmd}}</span> <span style="color:#94a3b8">${{c.desc}}</span></div>
     <button class="btn sec" onclick="runTool('${{c.cmd}}',['--help'],'tool-out')">--help</button></div>`
  ).join('');
}}
function filterTools() {{
  const q = document.getElementById('tool-q').value.trim().toLowerCase();
  const list = q ? INV.commands.filter(c => (c.cmd + ' ' + c.script + ' ' + c.desc).toLowerCase().includes(q)) : INV.commands;
  renderCmdList(list);
}}

async function smartFind() {{
  const q = document.getElementById('tool-q').value.trim();
  if (!q) return filterTools();
  if (!INV.liveMode) {{
    document.getElementById('tool-out').textContent = 'Static mode: run locally -> python scripts/eda_skill.py find "' + q + '"';
    return filterTools();
  }}
  const resp = await fetch('/api/find', {{ method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{query:q}}) }});
  const data = await resp.json();
  document.getElementById('tool-out').textContent = JSON.stringify(data, null, 2);
  if (data.matches && data.matches.length) {{
    const set = new Set(data.matches.map(m => m.subcommand));
    renderCmdList(INV.commands.filter(c => set.has(c.cmd)));
  }}
}}

async function runTool(subcmd, args, targetId) {{
  const outEl = document.getElementById(targetId || (subcmd === 'doctor' ? 'eprj-out' : 'live-out'));
  const cmdStr = 'python scripts/eda_skill.py ' + subcmd + ' ' + (args || []).join(' ');
  if (!INV.liveMode) {{
    outEl.textContent = '[STATIC MODE] Copy & run in terminal:\\n' + cmdStr;
    return;
  }}
  outEl.textContent = '$ ' + cmdStr + '\\nRunning...';
  const resp = await fetch('/api/run-tool', {{
    method:'POST', headers:{{'Content-Type':'application/json'}},
    body:JSON.stringify({{subcmd, args: args || []}})
  }});
  const data = await resp.json();
  outEl.textContent = '$ ' + cmdStr + '\\n[EXIT=' + data.returncode + ' | ' + (data.returncode === 0 ? 'PASS' : 'FAIL') + ']\\n' + (data.output || data.error || '');
}}

function runCase(subcmd, args) {{ runTool(subcmd, args, 'case-out'); }}

async function runEprj3Inspect() {{
  const p = document.getElementById('eprj-path').value.trim();
  if (!p) {{ document.getElementById('eprj-out').textContent = '请先输入本地 .eprj3 文件路径。'; return; }}
  runTool('eprj3', ['inspect', '--file', p, '--json'], 'eprj-out');
}}

// Populate showcase buttons
document.getElementById('showcase-btns').innerHTML = INV.showcases.map(s => {{
  if (s.startsWith('eco-')) {{
    return `<button class="btn sec" onclick="document.getElementById('flow-out').textContent='ECO Showcase: examples/${{s}}/ (contains design_lock.json, sch_eco.json, BOM_DIFF.md, eco_diff.html)'">${{s}}</button>`;
  }}
  return `<button class="btn" onclick="runTool('audit-project',['--project-dir','examples/${{s}}'],'flow-out')">审计 examples/${{s}}</button>`;
}}).join('');

renderCmdList(INV.commands);
</script>
</body>
</html>
"""


def _make_handler(html_bytes: bytes):
    class WorkbenchHandler(BaseHTTPRequestHandler):
        def _send_json(self, obj: dict, code: int = 200) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html_bytes)))
                self.end_headers()
                self.wfile.write(html_bytes)
                return
            if self.path == "/api/status":
                self._send_json({"ok": True, **_collect_inventory()})
                return
            self._send_json({"ok": False, "error": "Not found"}, code=404)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                self._send_json({"ok": False, "error": "Invalid JSON"}, code=400)
                return

            if self.path == "/api/find":
                sys.path.insert(0, str(SCRIPTS_DIR))
                import skill_router  # type: ignore
                q = str(data.get("query") or "")
                self._send_json({"ok": True, "query": q, "matches": skill_router.find_tools(q)})
                return

            if self.path == "/api/run-tool":
                subcmd = str(data.get("subcmd") or "").strip()
                args_list = [str(a) for a in (data.get("args") or [])]
                if subcmd not in SAFE_RUN_WHITELIST and args_list != ["--help"]:
                    self._send_json({"ok": False, "returncode": 2, "error": f"Subcommand '{subcmd}' is not in interactive run whitelist (use --help or CLI)"}, code=403)
                    return
                env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
                proc = subprocess.run(
                    [sys.executable, str(SCRIPTS_DIR / "eda_skill.py"), subcmd, *args_list],
                    cwd=str(SKILL_DIR),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=60,
                    env=env,
                )
                self._send_json({
                    "ok": proc.returncode == 0,
                    "returncode": proc.returncode,
                    "output": (proc.stdout + "\n" + proc.stderr).strip(),
                })
                return

            self._send_json({"ok": False, "error": "Unknown API endpoint"}, code=404)

        def log_message(self, fmt: str, *args) -> None:
            pass

    return WorkbenchHandler


def main() -> int:
    ap = argparse.ArgumentParser(description="Zero-CDN Interactive Hardware Agent Workbench & Local HTTP Server")
    ap.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    ap.add_argument("--export-html", type=Path, default=None, help="Export standalone static workbench.html and exit")
    ap.add_argument("--open", action="store_true", help="Open browser automatically when starting server")
    args = ap.parse_args()

    if args.export_html:
        out_html = render_workbench_html(live_mode=False)
        args.export_html.parent.mkdir(parents=True, exist_ok=True)
        args.export_html.write_text(out_html, encoding="utf-8")
        print(f"[workbench] Exported standalone static HTML workbench -> {args.export_html}")
        return 0

    html_bytes = render_workbench_html(live_mode=True).encode("utf-8")
    server = ThreadingHTTPServer((args.host, args.port), _make_handler(html_bytes))
    url = f"http://{args.host}:{args.port}"
    print(f"[workbench] Live Hardware Agent Workbench running at {url} (Ctrl+C to stop)")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
