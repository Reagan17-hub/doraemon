#!/usr/bin/env python3
"""
jlc_workbench_bridge.py - Native JLCEDA Pro Embedded Workbench Extension (`.eext`) Packager
& Real-Time User Suggestion Bridge (`eda_skill.py jlc-bridge`).

Enables a workbench embedded directly INSIDE JLCEDA Pro / EasyEDA Pro (`sys_IFrame.openIFrame`)
that reads live EDA project state AND streams user modification suggestions in real time to the AI Agent:
  - `pack --out jlc_agent_workbench.eext`:
      Builds a ready-to-import JLCEDA Pro `.eext` extension archive (`extension.json`, `dist/index.js`, `iframe/index.html`).
  - `serve --port 8766 --queue eda_workbench_queue.json`:
      Runs a CORS-enabled local HTTP bridge (`GET/POST /api/suggestions`, `POST /api/resolve`, `GET /api/health`)
      so the embedded JLCEDA Pro IFrame panel can submit user change requests and poll Agent execution replies in real time.
  - `add` / `list` / `resolve`:
      CLI/Agent interface to read pending user suggestions from JLCEDA Pro and push back applied status & diff notes.

Usage:
  python scripts/jlc_workbench_bridge.py pack --out jlc_agent_workbench.eext
  python scripts/jlc_workbench_bridge.py serve --port 8766 --queue eda_workbench_queue.json
  python scripts/jlc_workbench_bridge.py list --queue eda_workbench_queue.json --pending
  python scripts/jlc_workbench_bridge.py resolve --queue eda_workbench_queue.json --id SUG-1 --status applied --reply "Done"
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
import threading
import time
import zipfile
import zlib
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

EXTENSION_UUID = "d0a7e8b24c1f4a8e9b3d6f1a2c4e8b01"


def _make_logo_png(size: int = 64) -> bytes:
    """Generate a crisp 64x64 pure-stdlib PNG icon (PCB emerald + gold trace emblem) for JLCEDA Pro Extension Manager."""
    rows = []
    for y in range(size):
        row = bytearray([0])  # filter type 0
        for x in range(size):
            border = x < 4 or x >= size - 4 or y < 4 or y >= size - 4
            trace = (abs(x - y) <= 2 and 14 <= x <= 50) or (abs((size - 1 - x) - y) <= 2 and 14 <= x <= 50)
            pad = ((x - 16) ** 2 + (y - 16) ** 2 <= 25) or ((x - 48) ** 2 + (y - 48) ** 2 <= 25) or ((x - 48) ** 2 + (y - 16) ** 2 <= 25) or ((x - 16) ** 2 + (y - 48) ** 2 <= 25)
            if border:
                row.extend((15, 23, 42, 255))
            elif pad:
                row.extend((250, 204, 21, 255))
            elif trace:
                row.extend((56, 189, 248, 255))
            else:
                row.extend((6, 78, 59, 255))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw, 9)) + _chunk(b"IEND", b"")


_MENU_ITEMS = [
    {"id": "OpenWorkbench", "title": "打开 AI 硬件工作台…", "registerFn": "openWorkbench"},
    {"id": "AboutWorkbench", "title": "关于工作台…", "registerFn": "aboutWorkbench"},
]

EXTENSION_JSON = {
    "name": "eda-concept-to-fab-workbench",
    "uuid": EXTENSION_UUID,
    "displayName": "AI 硬件工作台 (eda-concept-to-fab)",
    "description": "Embedded JLCEDA Pro AI Hardware Workbench: live project inspector, in-EDA quick actions & real-time user modification suggestion queue.",
    "version": "10.2.1",
    "publisher": "eda-concept-to-fab",
    "categories": "Other",
    "keywords": ["EDA", "AI", "Workbench", "ECO"],
    "images": {"logo": "./images/logo.png"},
    "engines": {"eda": "^2.2.0"},
    "license": "MIT",
    "dependentExtensions": {},
    "activationEvents": {"onStartupFinished": True},
    "entry": "./dist/index",
    "headerMenus": {
        "home": [{"id": "edaAgentWbHome", "title": "AI 硬件工作台", "menuItems": _MENU_ITEMS}],
        "sch": [{"id": "edaAgentWbSch", "title": "AI 硬件工作台", "menuItems": _MENU_ITEMS}],
        "pcb": [{"id": "edaAgentWbPcb", "title": "AI 硬件工作台", "menuItems": _MENU_ITEMS}],
    },
}

DIST_INDEX_JS = """// Native JLCEDA Pro Extension Entrypoint (verified for v2.2 - v4.1.x)
async function openWorkbench() {
  if (typeof eda !== 'undefined' && eda.sys_IFrame && typeof eda.sys_IFrame.openIFrame === 'function') {
    await eda.sys_IFrame.openIFrame('/iframe/index.html', 460, 740, 'eda-agent-workbench', {
      title: 'AI 硬件工作台 (eda-concept-to-fab)',
      minimizeButton: true,
      maximizeButton: true,
      grayscaleMask: false,
    });
  }
}
function aboutWorkbench() {
  if (typeof eda !== 'undefined' && eda.sys_Dialog && typeof eda.sys_Dialog.showInformationMessage === 'function') {
    eda.sys_Dialog.showInformationMessage(
      'eda-concept-to-fab AI 硬件工作台 v10.2.1\\n请在本地运行: python scripts/eda_skill.py jlc-bridge serve --port 8766',
      'AI 硬件工作台'
    );
  }
}
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { openWorkbench, aboutWorkbench };
}
if (typeof globalThis !== 'undefined') {
  globalThis.openWorkbench = openWorkbench;
  globalThis.aboutWorkbench = aboutWorkbench;
}
"""


def build_iframe_html(default_bridge_url: str = "http://127.0.0.1:8766") -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>AI 硬件工作台 (JLCEDA Embedded)</title>
<style>
  :root {{ --bg:#0f172a; --card:#1e293b; --border:#334155; --text:#f8fafc; --muted:#94a3b8; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; --fail:#ef4444; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:12px; background:var(--bg); color:var(--text); font-family:'Segoe UI',system-ui,sans-serif; font-size:12.5px; }}
  h1 {{ margin:0 0 6px; font-size:15px; display:flex; justify-content:space-between; align-items:center; }}
  .pill {{ font-size:11px; padding:2px 7px; border-radius:999px; background:#0b1120; border:1px solid var(--border); color:var(--accent); font-family:monospace; }}
  .pill.ok {{ color:var(--ok); border-color:#166534; }}
  .pill.warn {{ color:var(--warn); border-color:#92400e; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:8px; padding:10px 12px; margin-bottom:10px; }}
  .card h2 {{ margin:0 0 6px; font-size:13px; color:#e2e8f0; }}
  input, textarea, select {{ width:100%; background:#0b1120; border:1px solid var(--border); color:var(--text); border-radius:6px; padding:7px 9px; font-size:12.5px; font-family:inherit; }}
  textarea {{ min-height:66px; resize:vertical; }}
  .row {{ display:flex; gap:6px; flex-wrap:wrap; margin-top:7px; }}
  button {{ background:#0284c7; border:none; color:#fff; padding:6px 11px; border-radius:6px; cursor:pointer; font-size:12px; font-weight:600; }}
  button:hover {{ background:#0369a1; }}
  button.sec {{ background:#0f172a; border:1px solid var(--border); }}
  button.ok {{ background:#16a34a; }}
  .list {{ max-height:240px; overflow:auto; display:flex; flex-direction:column; gap:7px; margin-top:8px; }}
  .item {{ background:#0b1120; border:1px solid var(--border); border-radius:6px; padding:8px; }}
  .item.applied {{ border-left:3px solid var(--ok); }}
  .item.pending {{ border-left:3px solid var(--warn); }}
  .item.rejected {{ border-left:3px solid var(--fail); }}
  .meta {{ color:var(--muted); font-size:11px; display:flex; justify-content:space-between; margin-bottom:4px; }}
  .reply {{ color:#86efac; font-size:11.5px; margin-top:5px; padding-top:4px; border-top:1px dashed #1e293b; }}
  pre {{ background:#020617; border:1px solid var(--border); border-radius:6px; padding:8px; font-size:11px; color:#cbd5e1; white-space:pre-wrap; max-height:110px; overflow:auto; margin:6px 0 0; }}
</style>
</head>
<body>
  <h1>
    <span>AI 硬件工作台</span>
    <span class="pill" id="bridge-status">连接中...</span>
  </h1>

  <div class="card">
    <h2>1. 嘉立创 EDA 实时上下文 (In-EDA API)</h2>
    <div id="eda-ctx" style="color:#94a3b8">点击下方刷新按钮读取当前打开的 .eprj3 工程状态...</div>
    <div class="row">
      <button class="sec" onclick="refreshEdaContext()">读取工程状态</button>
      <button class="sec" onclick="runInEdaDrc()">实机快速 DRC</button>
      <button class="sec" onclick="rebuildInEdaPour()">一键重建铺铜</button>
    </div>
    <pre id="eda-log">就绪（支持嘉立创 EDA 专业版内嵌 IFrame 或本地浏览器调试）</pre>
  </div>

  <div class="card">
    <h2>2. 提交实时修改建议（Agent 自动读取执行）</h2>
    <div class="row" style="margin-top:0;margin-bottom:6px">
      <select id="sug-scope" style="flex:1">
        <option value="sch">原理图修改 (SCH / 真实导线 / 换料)</option>
        <option value="pcb">PCB 修改 (布局 / 走线 / 铺铜 / RF净空)</option>
        <option value="eco">锁约束 ECO 改版 (保留 Unique ID / 锁定接口)</option>
        <option value="bom">BOM / 选型 / 成本优化</option>
      </select>
      <input id="sug-target" placeholder="目标位号/网络 (如 U1, GND)" style="flex:1"/>
    </div>
    <textarea id="sug-text" placeholder="输入您的修改建议，例如：把 U1 LDO 换成 RT9193，或把同模块未连线器件用真实导线连起来..."></textarea>
    <div class="row">
      <button class="ok" onclick="submitSuggestion()" style="flex:1">提交修改建议给 Agent</button>
      <button class="sec" onclick="pollSuggestions()">立即刷新队列</button>
    </div>
  </div>

  <div class="card">
    <h2>3. 实时修改建议队列与执行回执</h2>
    <div class="row" style="margin-top:0">
      <input id="bridge-url" value="{default_bridge_url}" style="flex:1;font-family:monospace;font-size:11px"/>
    </div>
    <div class="list" id="sug-list"></div>
  </div>

<script>
let liveContext = {{ project: 'unknown', sheets: 0, pcbComps: 0, pcbPours: 0 }};

function getEda() {{
  try {{ return window.eda || (window.parent && window.parent.eda) || null; }} catch (_) {{ return null; }}
}}

async function refreshEdaContext() {{
  const api = getEda();
  const log = document.getElementById('eda-log');
  if (!api) {{
    document.getElementById('eda-ctx').textContent = '未检测到 window.eda（当前为独立浏览器预览模式；导入嘉立创 .eext 后自动直连）';
    return;
  }}
  try {{
    const p = api.dmt_Project?.getCurrentProjectInfo ? await api.dmt_Project.getCurrentProjectInfo() : null;
    const sh = api.dmt_Schematic?.getAllSchematicPagesInfo ? (await api.dmt_Schematic.getAllSchematicPagesInfo()) || [] : [];
    const pc = api.pcb_PrimitiveComponent?.getAll ? (await api.pcb_PrimitiveComponent.getAll()) || [] : [];
    const pr = api.pcb_PrimitivePour?.getAll ? (await api.pcb_PrimitivePour.getAll()) || [] : [];
    liveContext = {{ project: p?.friendlyName || p?.name || 'ActiveProject', sheets: sh.length, pcbComps: pc.length, pcbPours: pr.length }};
    document.getElementById('eda-ctx').textContent =
      `工程: ${{liveContext.project}} | 原理图页: ${{liveContext.sheets}} | PCB器件: ${{liveContext.pcbComps}} | 铺铜数: ${{liveContext.pcbPours}}`;
    log.textContent = '[OK] 已同步嘉立创 EDA 实时上下文';
  }} catch (err) {{
    log.textContent = '[WARN] 读取上下文失败: ' + String(err);
  }}
}}

async function runInEdaDrc() {{
  const api = getEda();
  const log = document.getElementById('eda-log');
  if (!api || !api.pcb_Drc?.checkDetailed) {{ log.textContent = '请在嘉立创 EDA 专业版 PCB 窗口中点击此按钮。'; return; }}
  const det = await api.pcb_Drc.checkDetailed();
  log.textContent = `[DRC] totalCount=${{det?.totalCount ?? 0}} | errors=${{det?.errorCount ?? 0}} | warnings=${{det?.warningCount ?? 0}}`;
}}

async function rebuildInEdaPour() {{
  const api = getEda();
  const log = document.getElementById('eda-log');
  if (!api || !api.pcb_PrimitivePour?.rebuildAllCopperRegions) {{ log.textContent = '请在嘉立创 EDA 专业版 PCB 窗口中点击此按钮。'; return; }}
  await api.pcb_PrimitivePour.rebuildAllCopperRegions();
  log.textContent = '[OK] 已触发全板真实铺铜重建 (rebuildAllCopperRegions)';
}}

function bridgeUrl() {{ return document.getElementById('bridge-url').value.replace(/\\/+$/, ''); }}

async function submitSuggestion() {{
  const text = document.getElementById('sug-text').value.trim();
  if (!text) return;
  const payload = {{
    scope: document.getElementById('sug-scope').value,
    target: document.getElementById('sug-target').value.trim(),
    text,
    context: liveContext,
  }};
  try {{
    const resp = await fetch(bridgeUrl() + '/api/suggestions', {{
      method: 'POST', headers: {{ 'Content-Type': 'application/json' }}, body: JSON.stringify(payload)
    }});
    if (resp.ok) {{
      document.getElementById('sug-text').value = '';
      await pollSuggestions();
    }}
  }} catch (e) {{
    document.getElementById('eda-log').textContent = '[ERR] 无法连接本地桥接服务，请运行: python scripts/eda_skill.py jlc-bridge serve';
  }}
}}

async function pollSuggestions() {{
  const st = document.getElementById('bridge-status');
  try {{
    const resp = await fetch(bridgeUrl() + '/api/suggestions');
    const data = await resp.json();
    st.textContent = '实时桥接在线';
    st.className = 'pill ok';
    const items = (data.suggestions || []).slice().reverse();
    document.getElementById('sug-list').innerHTML = items.length ? items.map(s => `
      <div class="item ${{s.status}}">
        <div class="meta"><span><b>${{s.id}}</b> [${{s.scope.toUpperCase()}}] ${{s.target || ''}}</span><span>${{s.status.toUpperCase()}}</span></div>
        <div>${{s.text}}</div>
        ${{s.reply ? `<div class="reply">Agent 回执: ${{s.reply}}</div>` : ''}}
      </div>
    `).join('') : '<div style="color:#94a3b8">暂无待处理修改建议</div>';
  }} catch (_) {{
    st.textContent = '桥接离线';
    st.className = 'pill warn';
  }}
}}

refreshEdaContext();
pollSuggestions();
setInterval(pollSuggestions, 2000);
</script>
</body>
</html>
"""


_QUEUE_LOCK = threading.Lock()


def _load_queue(queue_path: Path) -> list[dict]:
    if not queue_path.exists():
        return []
    try:
        data = json.loads(queue_path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, list) else (data.get("suggestions") or [])
    except Exception:
        return []


def _save_queue(queue_path: Path, items: list[dict]) -> None:
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    queue_path.write_text(
        json.dumps({"schema": "jlc-workbench-suggestions-v1", "suggestions": items}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def add_suggestion(queue_path: Path, text: str, scope: str = "sch", target: str = "", context: dict | None = None) -> dict:
    with _QUEUE_LOCK:
        items = _load_queue(queue_path)
        entry = {
            "id": f"SUG-{len(items) + 1}",
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "scope": scope,
            "target": target,
            "text": text,
            "context": context or {},
            "status": "pending",
            "reply": "",
        }
        items.append(entry)
        _save_queue(queue_path, items)
        return entry


def resolve_suggestion(queue_path: Path, sug_id: str, status: str, reply: str) -> dict | None:
    with _QUEUE_LOCK:
        items = _load_queue(queue_path)
        for it in items:
            if str(it.get("id")).upper() == sug_id.upper():
                it["status"] = status
                it["reply"] = reply
                it["resolved_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                _save_queue(queue_path, items)
                return it
        return None


def pack_eext(out_path: Path, bridge_url: str = "http://127.0.0.1:8766") -> dict:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    iframe_html = build_iframe_html(bridge_url)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("extension.json", json.dumps(EXTENSION_JSON, indent=2, ensure_ascii=False) + "\n")
        zf.writestr("dist/index.js", DIST_INDEX_JS)
        zf.writestr("iframe/index.html", iframe_html)
        zf.writestr("images/logo.png", _make_logo_png(64))
        zf.writestr("LICENSE", "MIT License\n")
        zf.writestr("README.md", "# AI 硬件工作台 (eda-concept-to-fab)\n\nImport this `.eext` file into JLCEDA Pro -> Settings -> Extensions -> Import Extension.\n")
    return {"passed": True, "out": str(out_path), "uuid": EXTENSION_UUID, "bridge_url": bridge_url}


def make_bridge_handler(queue_path: Path, bridge_url: str):
    preview_bytes = build_iframe_html(bridge_url).encode("utf-8")

    class BridgeHandler(BaseHTTPRequestHandler):
        def _cors(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

        def _send_json(self, obj: dict, code: int = 200) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_GET(self) -> None:
            if self.path in ("/", "/iframe/index.html"):
                self.send_response(200)
                self._cors()
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(preview_bytes)))
                self.end_headers()
                self.wfile.write(preview_bytes)
                return
            if self.path == "/api/health":
                self._send_json({"ok": True, "queue": str(queue_path), "time": time.time()})
                return
            if self.path.startswith("/api/suggestions"):
                items = _load_queue(queue_path)
                if "pending=1" in self.path:
                    items = [x for x in items if x.get("status") == "pending"]
                self._send_json({"ok": True, "count": len(items), "suggestions": items})
                return
            self._send_json({"ok": False, "error": "Not found"}, code=404)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except Exception:
                self._send_json({"ok": False, "error": "Invalid JSON"}, code=400)
                return

            if self.path == "/api/suggestions":
                text = str(data.get("text") or "").strip()
                if not text:
                    self._send_json({"ok": False, "error": "Suggestion text required"}, code=400)
                    return
                entry = add_suggestion(
                    queue_path,
                    text=text,
                    scope=str(data.get("scope") or "sch"),
                    target=str(data.get("target") or ""),
                    context=data.get("context") if isinstance(data.get("context"), dict) else {},
                )
                self._send_json({"ok": True, "suggestion": entry}, code=201)
                return

            if self.path == "/api/resolve":
                updated = resolve_suggestion(
                    queue_path,
                    sug_id=str(data.get("id") or ""),
                    status=str(data.get("status") or "applied"),
                    reply=str(data.get("reply") or ""),
                )
                if not updated:
                    self._send_json({"ok": False, "error": "Suggestion ID not found"}, code=404)
                    return
                self._send_json({"ok": True, "suggestion": updated})
                return

            self._send_json({"ok": False, "error": "Unknown endpoint"}, code=404)

        def log_message(self, fmt: str, *args) -> None:
            pass

    return BridgeHandler


def main() -> int:
    ap = argparse.ArgumentParser(description="JLCEDA Pro embedded .eext workbench packager & real-time suggestion bridge")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_pack = sub.add_parser("pack", help="Pack native JLCEDA Pro .eext extension workbench")
    p_pack.add_argument("--out", type=Path, required=True, help="Output .eext archive path")
    p_pack.add_argument("--bridge-url", default="http://127.0.0.1:8766", help="Default local bridge URL embedded in IFrame")
    p_pack.add_argument("--json", action="store_true")

    p_srv = sub.add_parser("serve", help="Run CORS-enabled real-time user suggestion bridge server")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8766)
    p_srv.add_argument("--queue", type=Path, default=Path("eda_workbench_queue.json"))

    p_add = sub.add_parser("add", help="Append a user modification suggestion to the queue")
    p_add.add_argument("--queue", type=Path, default=Path("eda_workbench_queue.json"))
    p_add.add_argument("--scope", choices=("sch", "pcb", "eco", "bom"), default="sch")
    p_add.add_argument("--target", default="")
    p_add.add_argument("--text", required=True)
    p_add.add_argument("--json", action="store_true")

    p_ls = sub.add_parser("list", help="Read user modification suggestions from the queue")
    p_ls.add_argument("--queue", type=Path, default=Path("eda_workbench_queue.json"))
    p_ls.add_argument("--pending", action="store_true", help="Show only pending suggestions")
    p_ls.add_argument("--json", action="store_true")

    p_res = sub.add_parser("resolve", help="Mark a suggestion applied/rejected and push reply back to JLCEDA workbench")
    p_res.add_argument("--queue", type=Path, default=Path("eda_workbench_queue.json"))
    p_res.add_argument("--id", required=True)
    p_res.add_argument("--status", choices=("applied", "rejected"), default="applied")
    p_res.add_argument("--reply", required=True)
    p_res.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
        except Exception:
            pass

    if args.cmd == "pack":
        res = pack_eext(args.out, bridge_url=args.bridge_url)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"[jlc-bridge:pack] PASS | Built JLCEDA Pro extension -> {args.out} (uuid={res['uuid']})")
        return 0

    if args.cmd == "serve":
        url = f"http://{args.host}:{args.port}"
        srv = ThreadingHTTPServer((args.host, args.port), make_bridge_handler(args.queue, url))
        print(f"[jlc-bridge:serve] Real-time suggestion bridge running at {url} | queue={args.queue}")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
        return 0

    if args.cmd == "add":
        entry = add_suggestion(args.queue, text=args.text, scope=args.scope, target=args.target)
        print(json.dumps(entry, indent=2, ensure_ascii=False) if args.json else f"[jlc-bridge:add] PASS | {entry['id']} ({entry['scope']})")
        return 0

    if args.cmd == "list":
        items = _load_queue(args.queue)
        if args.pending:
            items = [x for x in items if x.get("status") == "pending"]
        if args.json:
            print(json.dumps({"count": len(items), "suggestions": items}, indent=2, ensure_ascii=False))
        else:
            print(f"[jlc-bridge:list] count={len(items)}")
            for it in items:
                print(f"  - {it['id']} [{it['status']}] ({it['scope']}/{it.get('target','')}) {it['text']}")
        return 0

    updated = resolve_suggestion(args.queue, sug_id=args.id, status=args.status, reply=args.reply)
    if not updated:
        print(f"[jlc-bridge:resolve] FAIL | Suggestion '{args.id}' not found")
        return 1
    print(json.dumps(updated, indent=2, ensure_ascii=False) if args.json else f"[jlc-bridge:resolve] PASS | {updated['id']} -> {updated['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
