#!/usr/bin/env python3
"""
jlc_workbench_bridge.py - Native JLCEDA Pro Embedded Workbench Extension (`.eext`) Packager
& Ultra-Low-Latency Real-Time User Suggestion Bridge (`eda_skill.py jlc-bridge`).

Enables a polished, high-performance workbench embedded directly INSIDE JLCEDA Pro / EasyEDA Pro
(`sys_IFrame.openIFrame`) that reads live EDA project state AND streams user modification
suggestions in real time to the AI Agent:
  - `pack --out jlc_agent_workbench.eext`:
      Builds a ready-to-import JLCEDA Pro `.eext` extension archive (`extension.json`,
      `dist/index.js`, `iframe/index.html`, `images/logo.png`).
  - `serve --port 8766 --queue eda_workbench_queue.json`:
      Runs an ultra-low-latency HTTP/1.1 Keep-Alive + TCP_NODELAY CORS bridge with:
        * Thread-safe in-memory `_QueueStore` + O(1) ID index + stat-coalesced cache
        * Incremental Server-Sent Events (`event: delta` ~220 B push, shared watcher thread)
        * Cached HTML, lazy gzip for JSON, `ETag` / `304 Not Modified` + `?since_rev` / `?limit`
        * Atomic write-and-replace persistence & instant clean SSE shutdown
  - `add` / `list` / `resolve`:
      CLI/Agent interface to read pending user suggestions from JLCEDA Pro and push back
      applied status & diff notes (automatically detected and pushed to live UI via SSE).

Usage:
  python scripts/jlc_workbench_bridge.py pack --out jlc_agent_workbench.eext
  python scripts/jlc_workbench_bridge.py serve --port 8766 --queue eda_workbench_queue.json
  python scripts/jlc_workbench_bridge.py list --queue eda_workbench_queue.json --pending
  python scripts/jlc_workbench_bridge.py resolve --queue eda_workbench_queue.json --id SUG-1 --status applied --reply "Done"
"""
from __future__ import annotations

import argparse
import functools
import gzip
import hashlib
import json
import math
import os
import queue
import struct
import sys
import threading
import time
import urllib.parse
import zipfile
import zlib
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

EXTENSION_UUID = "d0a7e8b24c1f4a8e9b3d6f1a2c4e8b01"
WORKBENCH_VERSION = "10.36.0"


@functools.lru_cache(maxsize=4)
def _make_logo_png(size: int = 128) -> bytes:
    """Generate a cached anti-aliased pure-stdlib PNG emblem (emerald PCB + cyan traces + gold IC)."""
    cx = (size - 1) * 0.5
    cy = (size - 1) * 0.5
    radius = size * 0.44
    corner_r = size * 0.18
    r_inner = radius - corner_r

    vias = (
        (size * 0.22, size * 0.22),
        (size * 0.78, size * 0.22),
        (size * 0.22, size * 0.78),
        (size * 0.78, size * 0.78),
    )
    chip_half = size * 0.17
    chip_r = size * 0.04
    chip_inner = chip_half - chip_r
    pin_outer = chip_half + size * 0.065
    pin_span = chip_half * 0.72
    pin_pitch = size * 0.065
    pin_half_w = size * 0.015
    via_r = size * 0.055
    via_r_pad = via_r + 0.8
    via_r_pad_sq = via_r_pad * via_r_pad
    via_hole = size * 0.024
    via_hole_pad = via_hole + 0.6
    trace_w = max(1.6, size * 0.022)
    trace_pad = trace_w + 0.8
    trace_span = size * 0.30
    p1_x = -chip_half * 0.52
    p1_y = -chip_half * 0.52
    p1_r_sq = (size * 0.028) ** 2
    hypot = math.hypot
    inv_sz = 1.0 / max(1, size - 1)

    rows = []
    for y in range(size):
        row = bytearray([0])
        dy = y - cy
        ady = abs(dy)
        qy = ady - r_inner
        qy_pos = qy if qy > 0.0 else 0.0
        grad_t = y * inv_sz
        r_bg = int(6 + 6 * (1.0 - grad_t))
        g_bg = int(42 + 34 * (1.0 - grad_t))
        b_bg = int(52 + 24 * grad_t)
        in_pin_y = ady <= pin_span
        in_pin_v_y = chip_half <= ady <= pin_outer
        pin_h_hit = in_pin_y and abs(((dy + pin_pitch * 0.5) % pin_pitch) - pin_pitch * 0.5) <= pin_half_w
        nearby_vias = [v for v in vias if abs(y - v[1]) <= via_r_pad]

        for x in range(size):
            dx = x - cx
            adx = abs(dx)
            qx = adx - r_inner
            qx_pos = qx if qx > 0.0 else 0.0
            sd_card = hypot(qx_pos, qy_pos) + (qx if qx > qy else qy if qy < 0.0 else 0.0) - corner_r
            if qx > 0.0 or qy > 0.0:
                sd_card = hypot(qx_pos, qy_pos) - corner_r
            else:
                sd_card = (qx if qx > qy else qy) - corner_r
            if sd_card > 1.2:
                row.extend((0, 0, 0, 0))
                continue

            r, g, b = r_bg, g_bg, b_bg

            # Subtle inner rim highlight
            if -2.5 <= sd_card <= 0.5:
                r = int(r * 0.45 + 34 * 0.55)
                g = int(g * 0.45 + 211 * 0.55)
                b = int(b * 0.45 + 238 * 0.55)

            # Diagonal 45-deg PCB differential traces
            if adx <= trace_span and ady <= trace_span:
                d1 = abs(dx - dy) * 0.70710678
                if d1 <= trace_pad:
                    a = trace_pad - d1
                    if a > 1.0:
                        a = 1.0
                    ia = 1.0 - a
                    r = int(r * ia + 56 * a)
                    g = int(g * ia + 189 * a)
                    b = int(b * ia + 248 * a)
                d2 = abs(dx + dy) * 0.70710678
                if d2 <= trace_pad:
                    a = trace_pad - d2
                    if a > 1.0:
                        a = 1.0
                    ia = 1.0 - a
                    r = int(r * ia + 16 * a)
                    g = int(g * ia + 185 * a)
                    b = int(b * ia + 129 * a)

            # Horizontal & vertical IC pins
            if (pin_h_hit and chip_half <= adx <= pin_outer) or (
                in_pin_v_y and adx <= pin_span and abs(((dx + pin_pitch * 0.5) % pin_pitch) - pin_pitch * 0.5) <= pin_half_w
            ):
                r, g, b = 250, 204, 21

            # Corner gold vias with dark drill holes (bounding-box culled)
            for vx, vy in nearby_vias:
                dvx = x - vx
                if abs(dvx) <= via_r_pad:
                    dvy = y - vy
                    dsq = dvx * dvx + dvy * dvy
                    if dsq <= via_r_pad_sq:
                        dv = math.sqrt(dsq)
                        a = via_r_pad - dv
                        if a > 1.0:
                            a = 1.0
                        ia = 1.0 - a
                        r = int(r * ia + 250 * a)
                        g = int(g * ia + 204 * a)
                        b = int(b * ia + 21 * a)
                        if dv <= via_hole_pad:
                            a2 = via_hole_pad - dv
                            if a2 > 1.0:
                                a2 = 1.0
                            ia2 = 1.0 - a2
                            r = int(r * ia2 + 11 * a2)
                            g = int(g * ia2 + 17 * a2)
                            b = int(b * ia2 + 32 * a2)

            # Center IC package body (bounding-box culled)
            if adx <= chip_half + 1.0 and ady <= chip_half + 1.0:
                cqx = adx - chip_inner
                cqy = ady - chip_inner
                if cqx > 0.0 or cqy > 0.0:
                    sd_chip = hypot(cqx if cqx > 0.0 else 0.0, cqy if cqy > 0.0 else 0.0) - chip_r
                else:
                    sd_chip = (cqx if cqx > cqy else cqy) - chip_r
                if sd_chip <= 0.8:
                    a = 0.8 - sd_chip
                    if a > 1.0:
                        a = 1.0
                    ia = 1.0 - a
                    if -2.0 <= sd_chip <= 0.0:
                        r = int(r * ia + 56 * a)
                        g = int(g * ia + 189 * a)
                        b = int(b * ia + 248 * a)
                    else:
                        r = int(r * ia + 15 * a)
                        g = int(g * ia + 23 * a)
                        b = int(b * ia + 42 * a)
                    if (dx - p1_x) ** 2 + (dy - p1_y) ** 2 <= p1_r_sq:
                        r, g, b = 34, 211, 238

            alpha = 255 if sd_card <= 0.0 else int(255 * max(0.0, 1.0 - sd_card))
            row.extend((r, g, b, alpha))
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
    "description": "Embedded JLCEDA Pro AI Hardware Workbench: live project cockpit, parallel In-EDA quick actions & ultra-low-latency SSE delta suggestion queue.",
    "version": WORKBENCH_VERSION,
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

DIST_INDEX_JS = f"""// Native JLCEDA Pro Extension Entrypoint (verified for v2.2 - v4.1.x)
async function openWorkbench() {{
  if (typeof eda !== 'undefined' && eda.sys_IFrame && typeof eda.sys_IFrame.openIFrame === 'function') {{
    await eda.sys_IFrame.openIFrame('/iframe/index.html', 1120, 660, 'eda-agent-workbench', {{
      title: 'AI 硬件工作台 · 横版驾驶舱 (eda-concept-to-fab v{WORKBENCH_VERSION})',
      minimizeButton: true,
      maximizeButton: true,
      grayscaleMask: false,
    }});
  }}
}}
function aboutWorkbench() {{
  if (typeof eda !== 'undefined' && eda.sys_Dialog && typeof eda.sys_Dialog.showInformationMessage === 'function') {{
    eda.sys_Dialog.showInformationMessage(
      'eda-concept-to-fab AI 硬件工作台 v{WORKBENCH_VERSION}（横版宽屏驾驶舱）\\n高清字效 + 六套精工主题 + TCP_NODELAY + SSE 增量推送 + 列表按帧增量更新\\n本地桥接命令: python scripts/eda_skill.py jlc-bridge serve --port 8766',
      'AI 硬件工作台'
    );
  }}
}}
if (typeof module !== 'undefined' && module.exports) {{
  module.exports = {{ openWorkbench, aboutWorkbench }};
}}
if (typeof globalThis !== 'undefined') {{
  globalThis.openWorkbench = openWorkbench;
  globalThis.aboutWorkbench = aboutWorkbench;
}}
"""


def build_iframe_html(default_bridge_url: str = "http://127.0.0.1:8766") -> str:
    safe_url = default_bridge_url.replace('"', "&quot;")
    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="obsidian" data-font="normal">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>AI 硬件工作台 · JLCEDA Pro Studio</title>
<style>
  /* Theme 1: Obsidian Cyan (High-Contrast Studio Dark — WCAG AAA text legibility) */
  :root, [data-theme="obsidian"] {{
    color-scheme: dark;
    --fs-base: 14px;
    --bg: #070c16;
    --bg-grid: rgba(56, 189, 248, 0.05);
    --bg-dot: rgba(56, 189, 248, 0.12);
    --aurora-1: rgba(34, 211, 238, 0.14);
    --aurora-2: rgba(16, 185, 129, 0.11);
    --surface: #111b2e;
    --surface-top: #0c1424;
    --surface-2: #0b1322;
    --surface-3: #16233b;
    --surface-hover: #1c2d4a;
    --border: rgba(148, 163, 184, 0.24);
    --border-hi: rgba(255, 255, 255, 0.08);
    --border-strong: rgba(56, 189, 248, 0.56);
    --text: #ffffff;
    --text-2: #e2e8f0;
    --muted: #a8bbd3;
    --placeholder: #8ca3bf;
    --accent: #38bdf8;
    --accent-2: #34d399;
    --accent-ink: #03151d;
    --accent-glow: rgba(56, 189, 248, 0.18);
    --ok: #4ade80;
    --ok-bg: rgba(34, 197, 94, 0.15);
    --warn: #fcd34d;
    --warn-bg: rgba(245, 158, 11, 0.16);
    --fail: #fda4af;
    --fail-bg: rgba(244, 63, 94, 0.16);
    --purple: #d8b4fe;
    --shadow: 0 10px 28px rgba(0, 0, 0, 0.44);
    --term-bg: #050a14;
  }}

  /* Theme 2: ENIG Solder-Mask Gold (Authentic Hardware PCB Aesthetic) */
  html[data-theme="enig"] {{
    --bg: #05130f;
    --bg-grid: rgba(250, 204, 21, 0.05);
    --bg-dot: rgba(52, 211, 153, 0.12);
    --aurora-1: rgba(250, 204, 21, 0.13);
    --aurora-2: rgba(16, 185, 129, 0.15);
    --surface: #0c221c;
    --surface-top: #081914;
    --surface-2: #071713;
    --surface-3: #123027;
    --surface-hover: #173c31;
    --border: rgba(74, 222, 128, 0.25);
    --border-hi: rgba(250, 204, 21, 0.10);
    --border-strong: rgba(250, 204, 21, 0.58);
    --text: #ffffff;
    --text-2: #d1fae5;
    --muted: #9bd4c2;
    --placeholder: #7fb8a6;
    --accent: #fde047;
    --accent-2: #4ade80;
    --accent-ink: #061811;
    --accent-glow: rgba(250, 204, 21, 0.18);
    --ok: #4ade80;
    --ok-bg: rgba(52, 211, 153, 0.16);
    --warn: #fde047;
    --warn-bg: rgba(250, 204, 21, 0.16);
    --fail: #fda4af;
    --fail-bg: rgba(244, 63, 94, 0.16);
    --purple: #7dd3fc;
    --shadow: 0 10px 28px rgba(0, 0, 0, 0.46);
    --term-bg: #030c09;
  }}

  /* Theme 3: Cyber Violet (Midnight Indigo + Electric Violet-Cyan) */
  html[data-theme="violet"] {{
    --bg: #080716;
    --bg-grid: rgba(167, 139, 250, 0.055);
    --bg-dot: rgba(56, 189, 248, 0.13);
    --aurora-1: rgba(168, 85, 247, 0.17);
    --aurora-2: rgba(56, 189, 248, 0.12);
    --surface: #13112b;
    --surface-top: #0d0b20;
    --surface-2: #0c0a1d;
    --surface-3: #1b183d;
    --surface-hover: #24204f;
    --border: rgba(192, 132, 252, 0.24);
    --border-hi: rgba(255, 255, 255, 0.09);
    --border-strong: rgba(192, 132, 252, 0.58);
    --text: #ffffff;
    --text-2: #e9d5ff;
    --muted: #b5a8d6;
    --placeholder: #9486bd;
    --accent: #c084fc;
    --accent-2: #38bdf8;
    --accent-ink: #0c061c;
    --accent-glow: rgba(192, 132, 252, 0.20);
    --ok: #4ade80;
    --ok-bg: rgba(34, 197, 94, 0.16);
    --warn: #fcd34d;
    --warn-bg: rgba(245, 158, 11, 0.16);
    --fail: #fda4af;
    --fail-bg: rgba(244, 63, 94, 0.16);
    --purple: #38bdf8;
    --shadow: 0 12px 32px rgba(0, 0, 0, 0.48);
    --term-bg: #050412;
  }}

  /* Theme 4: Matte Carbon Copper (Warm FR4 Copper & Oscilloscope Amber) */
  html[data-theme="copper"] {{
    color-scheme: dark;
    --bg: #100b08;
    --bg-grid: rgba(245, 158, 11, 0.055);
    --bg-dot: rgba(251, 146, 60, 0.13);
    --aurora-1: rgba(249, 115, 22, 0.16);
    --aurora-2: rgba(234, 179, 8, 0.11);
    --surface: #1b130e;
    --surface-top: #140e0a;
    --surface-2: #120c09;
    --surface-3: #261b14;
    --surface-hover: #33241b;
    --border: rgba(251, 146, 60, 0.25);
    --border-hi: rgba(255, 237, 213, 0.09);
    --border-strong: rgba(251, 146, 60, 0.60);
    --text: #fffaf5;
    --text-2: #fed7aa;
    --muted: #c9a78e;
    --placeholder: #a4826a;
    --accent: #fb923c;
    --accent-2: #facc15;
    --accent-ink: #1a0d05;
    --accent-glow: rgba(251, 146, 60, 0.20);
    --ok: #4ade80;
    --ok-bg: rgba(34, 197, 94, 0.16);
    --warn: #fde047;
    --warn-bg: rgba(245, 158, 11, 0.18);
    --fail: #fda4af;
    --fail-bg: rgba(244, 63, 94, 0.16);
    --purple: #f9a8d4;
    --shadow: 0 12px 30px rgba(0, 0, 0, 0.48);
    --term-bg: #0b0705;
  }}

  /* Theme 5: Titanium Graphite (Neutral Matte Space-Gray + Precision Mint) */
  html[data-theme="titanium"] {{
    color-scheme: dark;
    --bg: #0c0e11;
    --bg-grid: rgba(148, 163, 184, 0.05);
    --bg-dot: rgba(203, 213, 225, 0.11);
    --aurora-1: rgba(94, 234, 212, 0.11);
    --aurora-2: rgba(148, 163, 184, 0.10);
    --surface: #15181d;
    --surface-top: #101317;
    --surface-2: #111419;
    --surface-3: #1d2229;
    --surface-hover: #262c36;
    --border: rgba(203, 213, 225, 0.18);
    --border-hi: rgba(255, 255, 255, 0.08);
    --border-strong: rgba(94, 234, 212, 0.50);
    --text: #f8fafc;
    --text-2: #cbd5e1;
    --muted: #94a3b8;
    --placeholder: #7b8798;
    --accent: #5eead4;
    --accent-2: #38bdf8;
    --accent-ink: #041917;
    --accent-glow: rgba(94, 234, 212, 0.16);
    --ok: #4ade80;
    --ok-bg: rgba(34, 197, 94, 0.15);
    --warn: #fcd34d;
    --warn-bg: rgba(245, 158, 11, 0.16);
    --fail: #fda4af;
    --fail-bg: rgba(244, 63, 94, 0.16);
    --purple: #c4b5fd;
    --shadow: 0 12px 30px rgba(0, 0, 0, 0.46);
    --term-bg: #080a0c;
  }}

  /* Theme 6: Studio Blueprint Light (matches JLCEDA Pro Light) */
  html[data-theme="light"] {{
    color-scheme: light;
    --bg: #eef3f9;
    --bg-grid: rgba(2, 132, 199, 0.06);
    --bg-dot: rgba(2, 132, 199, 0.13);
    --aurora-1: rgba(14, 165, 233, 0.12);
    --aurora-2: rgba(16, 185, 129, 0.08);
    --surface: #ffffff;
    --surface-top: #ffffff;
    --surface-2: #f5f8fc;
    --surface-3: #eaf1f8;
    --surface-hover: #e1ecf7;
    --border: rgba(15, 23, 42, 0.16);
    --border-hi: rgba(255, 255, 255, 0.95);
    --border-strong: rgba(2, 132, 199, 0.52);
    --text: #090e1a;
    --text-2: #1e293b;
    --muted: #475569;
    --placeholder: #64748b;
    --accent: #0369a1;
    --accent-2: #047857;
    --accent-ink: #ffffff;
    --accent-glow: rgba(2, 132, 199, 0.13);
    --ok: #047857;
    --ok-bg: rgba(5, 150, 105, 0.12);
    --warn: #b45309;
    --warn-bg: rgba(217, 119, 6, 0.12);
    --fail: #be123c;
    --fail-bg: rgba(225, 29, 72, 0.11);
    --purple: #6d28d9;
    --shadow: 0 6px 20px rgba(15, 23, 42, 0.075);
    --term-bg: #0f172a;
  }}

  [data-font="large"] {{ --fs-base: 15.5px; }}
  [data-font="large"] .brand-title {{ font-size: 17.5px; }}
  [data-font="large"] .card-title {{ font-size: 16.5px; }}
  [data-font="large"] .btn, [data-font="large"] input, [data-font="large"] textarea, [data-font="large"] .sug-body {{ font-size: 15px; }}
  [data-font="large"] .seg-btn, [data-font="large"] .chip, [data-font="large"] .fpill, [data-font="large"] .kpi-lbl, [data-font="large"] .progress-head, [data-font="large"] .sug-reply {{ font-size: 13.5px; }}
  [data-font="large"] .kpi-val {{ font-size: 25px; }}

  * {{ box-sizing: border-box; }}
  ::selection {{ background: var(--accent-glow); color: var(--text); }}
  button:focus-visible, input:focus-visible, textarea:focus-visible {{
    outline: 2px solid var(--accent); outline-offset: 1.5px;
  }}
  html, body {{ height: 100%; }}
  body {{
    margin: 0;
    min-height: 100vh;
    display: flex;
    flex-direction: column;
    background-color: var(--bg);
    background-image:
      radial-gradient(660px 260px at 14% 0%, var(--aurora-1), transparent 72%),
      radial-gradient(540px 240px at 88% 6%, var(--aurora-2), transparent 70%),
      radial-gradient(720px 240px at 50% 100%, color-mix(in srgb, var(--aurora-1) 55%, transparent), transparent 75%),
      linear-gradient(var(--bg-grid) 1px, transparent 1px),
      linear-gradient(90deg, var(--bg-grid) 1px, transparent 1px),
      radial-gradient(var(--bg-dot) 1px, transparent 1px);
    background-size: 100% 100%, 100% 100%, 100% 100%, 40px 40px, 40px 40px, 20px 20px;
    background-attachment: fixed;
    color: var(--text);
    /* Windows DirectWrite ClearType-optimized CJK font stack */
    font-family: 'Microsoft YaHei UI', 'Microsoft YaHei', 'PingFang SC', 'Segoe UI', system-ui, sans-serif;
    font-size: var(--fs-base);
    line-height: 1.5;
    -webkit-font-smoothing: auto;
    text-rendering: optimizeLegibility;
    position: relative;
  }}
  .pcb-backdrop {{
    position: fixed; inset: 0; width: 100%; height: 100%; pointer-events: none; z-index: 0;
    color: var(--accent); opacity: .075;
  }}
  html[data-theme="light"] .pcb-backdrop {{ opacity: .09; }}
  .topbar, .wrap {{ position: relative; z-index: 1; }}

  /* Precision Top Studio Bar (Frosted Glass + Luminous Hairline) */
  .topbar {{
    position: sticky;
    top: 0;
    z-index: 20;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 9px 18px;
    background: color-mix(in srgb, var(--surface-top) 90%, transparent);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border-top: 2px solid transparent;
    border-bottom: 1px solid var(--border);
    box-shadow: 0 4px 18px rgba(0, 0, 0, 0.22);
    contain: layout style;
  }}
  .topbar::before {{
    content: ""; position: absolute; left: 0; right: 0; top: -2px; height: 2px;
    background: linear-gradient(90deg, var(--accent) 0%, var(--accent-2) 50%, var(--accent) 100%);
    pointer-events: none;
  }}
  .topbar::after {{
    content: ""; position: absolute; left: 0; right: 0; bottom: -1px; height: 1.5px;
    background: linear-gradient(90deg, transparent 0%, var(--accent) 28%, var(--accent-2) 72%, transparent 100%);
    opacity: .68; pointer-events: none;
  }}
  .brand {{ display: flex; align-items: center; gap: 11px; min-width: 0; }}
  .brand-icon {{
    width: 36px; height: 36px; border-radius: 10px; flex-shrink: 0;
    background: linear-gradient(145deg, #065f46 0%, #0f172a 100%);
    border: 1.5px solid var(--border-strong);
    display: grid; place-items: center;
    box-shadow: 0 0 0 2px var(--accent-glow), 0 4px 14px var(--accent-glow), inset 0 1px 0 rgba(255,255,255,0.28);
    transition: box-shadow .22s ease, transform .22s ease;
  }}
  .brand-icon.rx-pulse {{
    box-shadow: 0 0 0 5px var(--accent-glow), 0 0 22px var(--accent), inset 0 1px 0 rgba(255,255,255,0.45);
    transform: scale(1.04);
  }}
  .brand-title {{ font-size: 15.5px; font-weight: 700; color: var(--text); display: flex; align-items: center; gap: 7px; line-height: 1.2; }}
  .brand-name {{
    background: linear-gradient(180deg, var(--text) 35%, color-mix(in srgb, var(--accent) 44%, var(--text)) 100%);
    -webkit-background-clip: text; background-clip: text; color: transparent;
  }}
  .ver-tag {{
    font-size: 11px; font-weight: 700; padding: 1.5px 7.5px; border-radius: 999px;
    background: linear-gradient(135deg, var(--accent-glow), transparent);
    color: var(--accent); border: 1px solid var(--border-strong);
    font-family: 'Cascadia Mono', Consolas, monospace;
    box-shadow: inset 0 1px 0 var(--border-hi);
  }}
  .pin1-led {{ animation: pinPulse 2.8s ease-in-out infinite; }}
  @keyframes pinPulse {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: .42; }} }}
  .brand-sub {{ font-size: 11.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}

  .top-center {{
    display: flex; align-items: center; gap: 9px; min-width: 0; cursor: pointer;
    padding: 4.5px 12px 4.5px 11px; border-radius: 999px;
    background: linear-gradient(180deg, rgba(255,255,255,0.03), transparent), var(--surface-2);
    border: 1px solid var(--border);
    box-shadow: inset 0 1px 0 var(--border-hi), 0 2px 10px rgba(0,0,0,0.16);
    transition: border-color .16s, box-shadow .16s;
  }}
  .top-center:hover {{ border-color: var(--border-strong); box-shadow: 0 3px 14px var(--accent-glow); }}
  .proj-sync-ico {{ color: var(--muted); flex-shrink: 0; opacity: .7; transition: color .16s, transform .28s ease, opacity .16s; }}
  .top-center:hover .proj-sync-ico {{ color: var(--accent); opacity: 1; transform: rotate(120deg); }}
  .proj-dot {{
    width: 8px; height: 8px; border-radius: 2px; transform: rotate(45deg);
    background: linear-gradient(135deg, var(--accent), var(--accent-2)); flex-shrink: 0;
    box-shadow: 0 0 8px var(--accent-glow);
  }}
  .proj-sep {{ width: 1px; height: 13px; background: var(--border); flex-shrink: 0; }}
  .proj-name {{ font-weight: 700; font-size: 13px; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 220px; }}
  .proj-mode {{
    font-size: 11px; font-weight: 700; color: var(--accent); background: var(--accent-glow);
    border: 1px solid var(--border-strong); padding: 1.5px 8.5px; border-radius: 999px; flex-shrink: 0;
    box-shadow: inset 0 1px 0 var(--border-hi);
  }}

  .top-actions {{ display: flex; align-items: center; gap: 7px; flex-shrink: 0; }}
  .status-pill {{
    display: inline-flex; align-items: center; gap: 6px;
    padding: 5px 10.5px; border-radius: 999px; font-size: 12px; font-weight: 700;
    background: var(--surface-2); border: 1px solid var(--border); color: var(--muted);
    box-shadow: inset 0 1px 0 var(--border-hi);
    transition: border-color .2s, color .2s, box-shadow .2s;
  }}
  .status-pill.ok {{
    color: var(--ok); border-color: rgba(74, 222, 128, 0.48); background: var(--ok-bg);
    box-shadow: 0 0 14px var(--ok-bg), inset 0 1px 0 rgba(255,255,255,0.14);
  }}
  .status-pill.warn {{ color: var(--warn); border-color: rgba(252, 211, 77, 0.45); background: var(--warn-bg); }}
  .pulse-dot {{ width: 8px; height: 8px; border-radius: 50%; background: currentColor; position: relative; }}
  .status-pill.ok .pulse-dot::after {{
    content: ""; position: absolute; inset: -3px; border-radius: 50%;
    border: 1.5px solid currentColor; opacity: 0; animation: ping 2.4s cubic-bezier(0,0,.2,1) infinite;
  }}
  @keyframes ping {{ 0% {{ transform: scale(.7); opacity: .8; }} 100% {{ transform: scale(2.0); opacity: 0; }} }}
  .lat-badge {{
    font-family: 'Cascadia Mono', Consolas, monospace; font-size: 11px;
    padding-left: 6px; border-left: 1px solid color-mix(in srgb, currentColor 28%, transparent);
    opacity: .92;
  }}
  .lat-badge:empty {{ display: none; }}
  .sse-wave {{ display: none; width: 20px; height: 11px; flex-shrink: 0; opacity: .9; }}
  .status-pill.ok .sse-wave {{ display: block; }}
  .sse-wave path {{
    stroke-dasharray: 28; stroke-dashoffset: 28;
    animation: waveSweep 2.6s linear infinite;
  }}
  @keyframes waveSweep {{ 0% {{ stroke-dashoffset: 28; }} 60%, 100% {{ stroke-dashoffset: 0; }} }}

  .icon-btn {{
    width: 32px; height: 32px; border-radius: 8px; border: 1px solid var(--border);
    background: var(--surface-2); color: var(--text-2); cursor: pointer;
    display: grid; place-items: center; padding: 0;
    box-shadow: inset 0 1px 0 var(--border-hi);
    transition: border-color .15s, color .15s, background .15s, transform .12s;
  }}
  .icon-btn:hover {{ border-color: var(--border-strong); color: var(--accent); background: var(--surface-hover); transform: translateY(-1px); }}
  .icon-btn svg {{ transition: transform .22s ease; }}
  .icon-btn.active {{ border-color: var(--border-strong); color: var(--accent); background: var(--accent-glow); box-shadow: 0 0 12px var(--accent-glow); }}
  .icon-btn.active svg {{ transform: rotate(45deg); }}
  .ctrl-pill {{
    display: inline-flex; align-items: center; gap: 5px; height: 32px; padding: 0 10px;
    border-radius: 8px; border: 1px solid var(--border); background: var(--surface-2);
    color: var(--text); font-size: 12px; font-weight: 600; cursor: pointer;
    box-shadow: inset 0 1px 0 var(--border-hi);
    transition: border-color .15s, color .15s, background .15s;
  }}
  .ctrl-pill:hover {{ border-color: var(--border-strong); color: var(--accent); background: var(--surface-hover); }}
  .ctrl-pill.is-large {{ border-color: var(--border-strong); color: var(--accent); background: var(--accent-glow); }}
  .font-ico {{
    font-family: 'Cascadia Mono', Consolas, monospace; font-size: 11px; font-weight: 800;
    padding: 1px 5px; border-radius: 5px;
    background: var(--surface-3); border: 1px solid var(--border); color: var(--accent);
    line-height: 1.25;
  }}
  .ctrl-pill.is-large .font-ico {{ background: var(--accent); color: var(--accent-ink); border-color: transparent; }}
  .theme-dock {{
    display: inline-flex; align-items: center; gap: 6px; height: 32px; padding: 0 9px 0 7px;
    border-radius: 9px; border: 1px solid var(--border); background: var(--surface-2);
    box-shadow: inset 0 1px 0 var(--border-hi);
    transition: border-color .16s, box-shadow .16s;
  }}
  .theme-dock:hover {{ border-color: var(--border-strong); box-shadow: 0 2px 12px var(--accent-glow), inset 0 1px 0 var(--border-hi); }}
  .theme-swatches {{ display: inline-flex; align-items: center; gap: 5px; }}
  .tsw {{
    width: 14px; height: 14px; border-radius: 50%; padding: 0; cursor: pointer;
    border: 1.5px solid rgba(255,255,255,0.32); position: relative;
    box-shadow: inset 0 1px 1px rgba(255,255,255,0.45);
    transition: transform .15s, box-shadow .15s, border-color .15s;
  }}
  [data-theme="light"] .tsw {{ border-color: rgba(15,23,42,0.24); }}
  .tsw:hover {{ transform: scale(1.18); }}
  .tsw.active {{
    border-color: var(--text);
    box-shadow: 0 0 0 2px var(--surface-2), 0 0 0 3.5px var(--accent), 0 0 10px var(--accent-glow);
    transform: scale(1.08);
  }}
  .theme-sep {{ width: 1px; height: 14px; background: var(--border); flex-shrink: 0; }}
  .theme-cycle-btn {{
    border: none; background: transparent; color: var(--text); font-size: 12px; font-weight: 600;
    cursor: pointer; padding: 0 2px; line-height: 1; white-space: nowrap;
    transition: color .15s;
  }}
  .theme-cycle-btn:hover {{ color: var(--accent); }}

  /* Landscape Widescreen Studio Container */
  .wrap {{
    flex: 1;
    min-height: 0;
    width: 100%;
    max-width: 1480px;
    margin: 0 auto;
    padding: 12px 16px 14px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}

  /* Collapsible Settings Drawer */
  .settings-drawer {{
    display: none; flex-shrink: 0;
    background: linear-gradient(180deg, rgba(255,255,255,0.03), transparent 45%), var(--surface);
    border: 1.5px solid var(--border-strong);
    border-radius: 13px; padding: 11px 15px;
    box-shadow: var(--shadow), 0 0 0 3px var(--accent-glow), inset 0 1px 0 var(--border-hi);
  }}
  .settings-drawer.open {{ display: block; animation: fadeIn .16s ease; }}
  .settings-head {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; }}
  .settings-row {{ display: flex; gap: 8px; align-items: center; margin-top: 8px; }}
  .settings-label {{ display: inline-flex; align-items: center; gap: 7px; font-size: 12.5px; color: var(--text); font-weight: 700; }}
  .settings-tag {{
    font-size: 11px; font-family: 'Cascadia Mono', Consolas, monospace; font-weight: 600;
    color: var(--accent); background: var(--accent-glow); border: 1px solid var(--border-strong);
    padding: 1.5px 8px; border-radius: 999px;
  }}

  /* Horizontal Telemetry Strip (Single-Row KPI + Progress + In-EDA Actions) */
  .telemetry-bar {{
    position: relative;
    flex-shrink: 0;
    background: linear-gradient(180deg, rgba(255,255,255,0.032) 0%, transparent 45%), var(--surface);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 10px 14px;
    box-shadow: var(--shadow), inset 0 1px 0 var(--border-hi);
    display: grid;
    grid-template-columns: minmax(0, 1.58fr) minmax(154px, 0.44fr) auto;
    align-items: center;
    gap: 13px;
    contain: layout style;
  }}
  .telemetry-bar::before {{
    content: ""; position: absolute; left: 22px; right: 22px; top: 0; height: 1.5px; border-radius: 999px;
    background: linear-gradient(90deg, transparent, var(--accent) 30%, var(--accent-2) 70%, transparent);
    opacity: .52; pointer-events: none;
  }}
  .telemetry-bar::after {{
    content: ""; position: absolute; left: 32px; right: 32px; bottom: 0; height: 1px; border-radius: 999px;
    background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--accent-2) 55%, var(--accent)) 50%, transparent);
    opacity: .34; pointer-events: none;
  }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; }}
  .kpi {{
    height: 60px;
    background:
      radial-gradient(90px 56px at 100% 0%, color-mix(in srgb, var(--kpi-c, var(--accent)) 14%, transparent), transparent 72%),
      linear-gradient(160deg, var(--surface-3) 0%, var(--surface-2) 100%);
    border: 1px solid var(--border); border-radius: 11px;
    padding: 8px 11px; display: flex; align-items: center; justify-content: space-between; gap: 8px;
    position: relative; overflow: hidden;
    box-shadow: inset 0 1px 0 var(--border-hi);
    contain: layout style paint;
    transition: border-color .16s, transform .14s, box-shadow .16s;
  }}
  .kpi:hover {{ border-color: var(--kpi-c, var(--accent)); transform: translateY(-1.5px); box-shadow: 0 7px 18px rgba(0,0,0,0.24); }}
  .kpi:hover .kpi-ico-box {{ transform: scale(1.07); box-shadow: 0 0 14px color-mix(in srgb, var(--kpi-c, var(--accent)) 32%, transparent); }}
  .kpi::before {{
    content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 3.5px;
    background: linear-gradient(180deg, var(--kpi-c, var(--accent)), color-mix(in srgb, var(--kpi-c, var(--accent)) 45%, transparent));
  }}
  .kpi::after {{
    content: ""; position: absolute; left: 10px; right: 10px; bottom: 0; height: 1.5px; border-radius: 999px;
    background: linear-gradient(90deg, transparent, var(--kpi-c, var(--accent)), transparent);
    opacity: 0; pointer-events: none; transition: opacity .18s ease;
  }}
  .kpi:hover::after {{ opacity: .82; }}
  .kpi-meta {{ display: flex; flex-direction: column; gap: 2px; min-width: 0; }}
  .kpi-lbl {{ font-size: 12px; color: var(--text-2); font-weight: 600; white-space: nowrap; }}
  .kpi-val-row {{ display: inline-flex; align-items: baseline; gap: 4px; }}
  .kpi-val {{
    font-size: 20.5px; font-weight: 700; font-family: 'Cascadia Mono', Consolas, monospace;
    font-variant-numeric: tabular-nums; line-height: 1.1; color: var(--text); letter-spacing: -0.02em;
    transition: color .18s, transform .18s;
  }}
  .kpi-unit {{ font-size: 11px; font-weight: 600; color: var(--muted); opacity: .78; }}
  .kpi-val.is-dash {{ color: var(--muted); opacity: .72; }}
  .kpi-val.is-dash + .kpi-unit {{ opacity: .45; }}
  @keyframes kpiBump {{ 0% {{ transform: scale(1); }} 45% {{ transform: scale(1.12); }} 100% {{ transform: scale(1); }} }}
  .kpi-val.bump {{ animation: kpiBump .28s ease; }}
  .kpi-ico-box {{
    width: 31px; height: 31px; border-radius: 9px; flex-shrink: 0;
    display: grid; place-items: center;
    color: var(--kpi-c, var(--accent));
    background: color-mix(in srgb, var(--kpi-c, var(--accent)) 13%, var(--surface));
    border: 1px solid color-mix(in srgb, var(--kpi-c, var(--accent)) 34%, var(--border));
    box-shadow: inset 0 1px 0 var(--border-hi), 0 2px 10px -2px color-mix(in srgb, var(--kpi-c, var(--accent)) 22%, transparent);
    transition: transform .16s ease, box-shadow .16s ease;
  }}

  .progress-wrap {{
    position: relative; overflow: hidden;
    display: flex; align-items: center; gap: 10px; height: 60px;
    padding: 6px 12px 6px 10px; border-radius: 11px;
    background:
      radial-gradient(64px 52px at 26px 50%, color-mix(in srgb, var(--accent) 14%, transparent), transparent 72%),
      linear-gradient(160deg, var(--surface-3) 0%, var(--surface-2) 100%);
    border: 1px solid var(--border);
    box-shadow: inset 0 1px 0 var(--border-hi);
    transition: border-color .16s, transform .14s, box-shadow .16s;
  }}
  .progress-wrap::before {{
    content: ""; position: absolute; left: 12px; right: 12px; top: 0; height: 2px; border-radius: 999px;
    background: linear-gradient(90deg, transparent, var(--accent), var(--accent-2), transparent);
    opacity: .65; pointer-events: none; transition: opacity .16s;
  }}
  .progress-wrap::after {{
    content: ""; position: absolute; left: 12px; right: 12px; bottom: 0; height: 1.5px; border-radius: 999px;
    background: linear-gradient(90deg, transparent, var(--accent), var(--accent-2), transparent);
    opacity: 0; pointer-events: none; transition: opacity .18s ease;
  }}
  .progress-wrap:hover {{
    border-color: var(--border-strong); transform: translateY(-1.5px);
    box-shadow: 0 7px 18px rgba(0,0,0,0.24), inset 0 1px 0 var(--border-hi);
  }}
  .progress-wrap:hover::before {{ opacity: 1; }}
  .progress-wrap:hover::after {{ opacity: .78; }}
  .prog-ring {{
    width: 42px; height: 42px; flex-shrink: 0; position: relative; display: grid; place-items: center;
  }}
  .prog-ring svg {{ width: 42px; height: 42px; transform: rotate(-90deg); }}
  .prog-ring-bg {{ fill: none; stroke: var(--border); stroke-width: 3.2; opacity: .82; }}
  .prog-ring-ticks {{
    fill: none; stroke: var(--accent); stroke-width: 1; stroke-dasharray: 1.3 2.55; opacity: .34;
  }}
  .prog-ring-fg {{
    fill: none; stroke: url(#progGrad); stroke-width: 3.4; stroke-linecap: round;
    stroke-dasharray: 94.25; stroke-dashoffset: 94.25;
    filter: drop-shadow(0 0 5px var(--accent-glow));
    transition: stroke-dashoffset .4s cubic-bezier(.22, 1, .36, 1), stroke .2s;
  }}
  .prog-ring-pct {{
    position: absolute; font-size: 11px; font-weight: 700;
    font-family: 'Cascadia Mono', Consolas, monospace; font-variant-numeric: tabular-nums; color: var(--text);
  }}
  .prog-info {{ flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 5px; }}
  .progress-head {{ display: flex; justify-content: space-between; align-items: center; gap: 6px; font-size: 12px; color: var(--text-2); font-weight: 600; white-space: nowrap; }}
  .progress-track {{
    height: 6.5px; border-radius: 999px;
    background: repeating-linear-gradient(90deg, color-mix(in srgb, var(--accent) 8%, var(--surface-2)) 0 9px, color-mix(in srgb, var(--border) 88%, transparent) 9px 10.5px);
    border: 1px solid var(--border); overflow: hidden;
    box-shadow: inset 0 1px 3px rgba(0,0,0,0.34);
  }}
  .progress-fill {{
    height: 100%; width: 0%; border-radius: 999px;
    background: linear-gradient(90deg, var(--accent) 0%, var(--accent-2) 100%);
    box-shadow: 0 0 10px var(--accent-glow);
    transition: width .35s cubic-bezier(.22, 1, .36, 1);
  }}

  .btn-row {{ display: flex; gap: 7px; align-items: stretch; flex-wrap: nowrap; }}
  .act-tile {{
    position: relative; overflow: hidden;
    height: 60px; min-width: 94px; padding: 8px 11px; border-radius: 11px;
    display: flex; flex-direction: column; align-items: flex-start; justify-content: center; gap: 3.5px;
    background:
      radial-gradient(72px 46px at 100% 0%, color-mix(in srgb, var(--act-c, var(--accent)) 14%, transparent), transparent 72%),
      linear-gradient(160deg, var(--surface-3) 0%, var(--surface-2) 100%);
    border: 1px solid var(--border); color: var(--text); cursor: pointer; user-select: none;
    box-shadow: inset 0 1px 0 var(--border-hi);
    transition: border-color .16s, background .16s, transform .14s, box-shadow .16s;
  }}
  .act-tile::before {{
    content: ""; position: absolute; left: 10px; right: 10px; top: 0; height: 2px; border-radius: 999px;
    background: linear-gradient(90deg, transparent, var(--act-c, var(--accent)), transparent);
    opacity: .62; pointer-events: none; transition: opacity .16s;
  }}
  .act-tile:hover::before {{ opacity: 1; }}
  .act-tile:hover {{ transform: translateY(-1.5px); background: var(--surface-hover); }}
  .act-tile:active {{ transform: translateY(0); }}
  .act-tile-top {{ display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; font-weight: 700; white-space: nowrap; }}
  .act-tile-sub {{ font-size: 10.5px; color: var(--muted); font-weight: 500; white-space: nowrap; padding-left: 20px; line-height: 1.1; }}
  .act-tile.act-sync {{ --act-c: var(--accent); }}
  .act-tile.act-drc {{ --act-c: var(--ok); }}
  .act-tile.act-pour {{ --act-c: var(--purple); }}
  .act-tile svg {{ color: var(--act-c, var(--accent)); transition: transform .16s ease; }}
  .act-tile:hover svg {{ transform: scale(1.1); }}
  .act-tile:hover {{ border-color: var(--act-c, var(--accent)); box-shadow: 0 6px 16px color-mix(in srgb, var(--act-c, var(--accent)) 22%, transparent); }}

  /* Widescreen 2-Column Split Workspace */
  .split-grid {{
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(420px, 1.02fr) minmax(420px, 1.18fr);
    gap: 12px;
    align-items: stretch;
  }}

  /* Beveled Instrument Cards with Subtle Top Sheen & Precision Corner Fiducials */
  .card {{
    background: linear-gradient(180deg, rgba(255,255,255,0.032) 0%, transparent 24%), var(--surface);
    border: 1px solid var(--border);
    border-radius: 15px;
    padding: 15px 17px;
    box-shadow: var(--shadow), inset 0 1px 0 var(--border-hi);
    position: relative;
    display: flex;
    flex-direction: column;
    min-height: 0;
    contain: layout style;
  }}
  .card::after {{
    content: ""; position: absolute; right: 10px; bottom: 10px; width: 10px; height: 10px;
    border-right: 1.5px solid var(--border-strong); border-bottom: 1.5px solid var(--border-strong);
    border-bottom-right-radius: 3px; opacity: .35; pointer-events: none;
  }}
  .card.composer-card {{
    background:
      radial-gradient(420px 160px at 18% 0%, color-mix(in srgb, var(--scope-c, var(--accent)) 9%, transparent), transparent 72%),
      linear-gradient(180deg, rgba(255,255,255,0.032) 0%, transparent 24%),
      var(--surface);
    border-color: var(--scope-border, var(--border));
    box-shadow: var(--shadow), 0 0 0 1px var(--scope-glow, transparent), inset 0 1px 0 var(--border-hi);
    transition: border-color .22s, box-shadow .22s;
  }}
  .card.composer-card::before {{
    content: ""; position: absolute; left: 18px; right: 18px; top: 0; height: 2px; border-radius: 999px;
    background: linear-gradient(90deg, transparent, var(--scope-c, var(--accent)), transparent);
    opacity: .8; pointer-events: none; transition: opacity .22s;
  }}
  .composer-card .title-ico {{
    color: var(--scope-c, var(--accent));
    background: color-mix(in srgb, var(--scope-c, var(--accent)) 16%, transparent);
    border: 1px solid color-mix(in srgb, var(--scope-c, var(--accent)) 35%, transparent);
    transition: color .2s, background .2s, border-color .2s;
  }}
  .card-head {{
    position: relative;
    flex-shrink: 0;
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    margin-bottom: 11px; padding-bottom: 9px;
    border-bottom: 1px solid color-mix(in srgb, var(--border) 62%, transparent);
  }}
  .card-head::after {{
    content: ""; position: absolute; left: 0; bottom: -1px; width: 42%; height: 1.5px; border-radius: 999px;
    background: linear-gradient(90deg, var(--accent), transparent);
    opacity: .56; pointer-events: none; transition: background .2s ease, opacity .2s ease;
  }}
  .composer-card .card-head::after {{
    background: linear-gradient(90deg, var(--scope-c, var(--accent)), transparent);
  }}
  .queue-card .card-head::after {{
    background: linear-gradient(90deg, var(--accent-2), transparent);
  }}
  .card-title {{
    display: flex; align-items: center; gap: 8px; font-size: 15px; font-weight: 700; color: var(--text);
  }}
  .title-ico {{
    width: 26px; height: 26px; border-radius: 7px; display: grid; place-items: center;
    background: color-mix(in srgb, var(--accent) 16%, transparent);
    border: 1px solid color-mix(in srgb, var(--accent) 35%, transparent);
    color: var(--accent); flex-shrink: 0;
  }}
  .card.queue-card {{
    background:
      radial-gradient(420px 160px at 82% 0%, color-mix(in srgb, var(--accent-2) 8%, transparent), transparent 72%),
      linear-gradient(180deg, rgba(255,255,255,0.032) 0%, transparent 24%),
      var(--surface);
    transition: border-color .2s;
  }}
  .card.queue-card:hover {{ border-color: color-mix(in srgb, var(--border-strong) 65%, var(--border)); }}
  .card.queue-card::before {{
    content: ""; position: absolute; left: 18px; right: 18px; top: 0; height: 2px; border-radius: 999px;
    background: linear-gradient(90deg, transparent, var(--accent-2), var(--accent), transparent);
    opacity: .62; pointer-events: none; transition: opacity .2s;
  }}
  .card.queue-card:hover::before {{ opacity: .9; }}
  .card-meta {{
    display: inline-flex; align-items: center; gap: 6px;
    font-size: 12px; color: var(--text-2); font-family: 'Cascadia Mono', Consolas, monospace; font-weight: 600;
    padding: 3px 9.5px; border-radius: 7px;
    background: linear-gradient(180deg, rgba(255,255,255,0.03), transparent), var(--surface-2);
    border: 1px solid var(--border);
    box-shadow: inset 0 1px 0 var(--border-hi), 0 1px 4px rgba(0,0,0,0.16);
    transition: color .16s, border-color .16s, background .16s, box-shadow .16s;
  }}
  #rev-badge::before {{
    content: ""; width: 5.5px; height: 5.5px; border-radius: 50%; flex-shrink: 0;
    background: var(--accent-2); box-shadow: 0 0 7px var(--accent-2);
  }}
  .card-meta.delta-flash {{
    color: var(--ok); border-color: rgba(74,222,128,0.52); background: var(--ok-bg);
    box-shadow: 0 0 12px var(--ok-bg);
  }}
  .card-meta.active {{
    color: var(--scope-c, var(--accent));
    border-color: color-mix(in srgb, var(--scope-c, var(--accent)) 45%, var(--border));
    background: color-mix(in srgb, var(--scope-c, var(--accent)) 12%, var(--surface-2));
  }}

  /* Tactile Action Buttons */
  .btn {{
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    padding: 8px 12px; border-radius: 9px; font-size: 13px; font-weight: 600;
    border: 1px solid var(--border); background: var(--surface-3); color: var(--text);
    box-shadow: inset 0 1px 0 var(--border-hi); white-space: nowrap;
    cursor: pointer; transition: border-color .15s, background .15s, transform .12s, box-shadow .15s; user-select: none;
  }}
  .btn:hover {{ border-color: var(--border-strong); background: var(--surface-hover); transform: translateY(-1px); }}
  .btn:active {{ transform: translateY(0); }}
  .btn:disabled {{ opacity: .55; cursor: not-allowed; transform: none; }}
  .btn.primary {{
    position: relative; overflow: hidden;
    background: linear-gradient(135deg, var(--accent) 0%, color-mix(in srgb, var(--accent) 45%, var(--accent-2)) 54%, var(--accent-2) 100%);
    color: var(--accent-ink); border: none; font-weight: 700; padding: 8.5px 18px;
    box-shadow: 0 4px 16px var(--accent-glow), inset 0 1px 0 rgba(255,255,255,0.45);
  }}
  .btn.primary::after {{
    content: ""; position: absolute; inset: 0;
    background: linear-gradient(115deg, transparent 30%, rgba(255,255,255,0.34) 50%, transparent 70%);
    transform: translateX(-120%); transition: transform .55s ease; pointer-events: none;
  }}
  .btn.primary:hover::after {{ transform: translateX(120%); }}
  .btn.primary svg {{ transition: transform .18s ease; }}
  .btn.primary:hover svg {{ transform: translate(2px, -1.5px); }}
  .btn.primary:hover {{ filter: brightness(1.06); box-shadow: 0 6px 22px var(--accent-glow); }}
  .btn.primary.ready {{ box-shadow: 0 0 0 3px var(--accent-glow), 0 6px 20px var(--accent-glow), inset 0 1px 0 rgba(255,255,255,0.45); }}

  /* Collapsible Terminal Drawer (Machined Status Bar Module Pinned to Left Card Footer) */
  .console-wrap {{ flex-shrink: 0; margin-top: 10px; }}
  .console-toggle {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px; cursor: pointer;
    font-size: 12px; color: var(--muted); font-weight: 600;
    padding: 5px 8px 5px 11px; border-radius: 9px;
    background: linear-gradient(90deg, color-mix(in srgb, var(--ok) 6%, var(--surface-2)), var(--surface-2) 38%);
    border: 1px solid var(--border); border-left: 2.5px solid var(--ok);
    box-shadow: inset 0 1px 0 var(--border-hi);
    user-select: none; transition: border-color .15s, color .15s, background .15s;
  }}
  .console-toggle:hover {{ color: var(--text); border-color: var(--border-strong); background: var(--surface-3); }}
  .console-toggle:hover .console-pill {{ border-color: var(--border-strong); color: var(--accent); }}
  .console-pill {{
    flex-shrink: 0; white-space: nowrap;
    font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px;
    background: var(--surface-2); border: 1px solid var(--border); color: var(--muted);
    transition: border-color .15s, color .15s;
  }}
  .console-title {{ display: inline-flex; align-items: center; gap: 7px; min-width: 0; flex: 1; }}
  #console-summary {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .term-led {{
    width: 7px; height: 7px; border-radius: 50%; background: var(--ok); flex-shrink: 0;
    box-shadow: 0 0 8px var(--ok);
    animation: pinPulse 3s ease-in-out infinite;
  }}
  .console-drawer {{
    display: none; margin-top: 8px; border-radius: 10px; overflow: hidden;
    background: var(--term-bg); border: 1px solid var(--border);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.06);
  }}
  .console-drawer.open {{ display: block; animation: fadeIn .15s ease; }}
  .console-bar {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 5px 10px; background: rgba(255,255,255,0.04); border-bottom: 1px solid rgba(148,163,184,0.16);
    font-family: 'Cascadia Mono', Consolas, monospace; font-size: 10.5px; color: #94a3b8;
  }}
  .console-dots {{ display: inline-flex; align-items: center; gap: 5px; }}
  .console-dots i {{ width: 7px; height: 7px; border-radius: 50%; display: block; }}
  .console-copy {{
    border: 1px solid rgba(148,163,184,0.25); background: transparent; color: #cbd5e1;
    border-radius: 5px; padding: 1.5px 7px; font-size: 10.5px; font-weight: 600; cursor: pointer;
    transition: border-color .14s, color .14s;
  }}
  .console-copy:hover {{ border-color: var(--accent); color: var(--accent); }}
  pre.console {{
    margin: 0; padding: 8px 11px;
    background: transparent; color: #86efac; border: none;
    font-family: 'Cascadia Mono', Consolas, monospace; font-size: 12px; line-height: 1.5;
    white-space: pre-wrap; word-break: break-word; max-height: 90px; overflow-y: auto;
  }}

  /* Color-Coded Discipline Scope Selector (Swiss-Grid 38px Matched to Queue Bar) */
  .seg-group {{
    flex-shrink: 0; height: 38px;
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 5px; align-items: center;
    padding: 3.5px; border-radius: 10px; background: var(--surface-2); border: 1px solid var(--border);
    box-shadow: inset 0 1px 3px rgba(0,0,0,0.28), 0 1px 0 var(--border-hi);
    margin-bottom: 10px;
  }}
  .seg-btn {{
    position: relative; height: 29px;
    display: inline-flex; align-items: center; justify-content: center; gap: 5.5px;
    padding: 0 5px; border-radius: 7px; border: 1px solid transparent; background: transparent;
    color: var(--text-2); font-size: 12.5px; font-weight: 600; cursor: pointer; transition: all .15s; white-space: nowrap;
  }}
  .seg-btn svg {{ opacity: .78; transition: opacity .15s, transform .15s; }}
  .seg-btn[data-scope="sch"] svg {{ color: var(--accent); }}
  .seg-btn[data-scope="pcb"] svg {{ color: var(--purple); }}
  .seg-btn[data-scope="eco"] svg {{ color: var(--warn); }}
  .seg-btn[data-scope="bom"] svg {{ color: var(--ok); }}
  .seg-btn:hover svg, .seg-btn.active svg {{ opacity: 1; transform: scale(1.06); }}
  .seg-btn:hover {{ color: var(--text); background: var(--surface-hover); }}
  .seg-btn:active, .chip:active, .fpill:active, .estart-btn:active {{ transform: scale(0.97); }}
  .seg-btn.active {{ box-shadow: inset 0 1px 0 rgba(255,255,255,0.16), 0 2px 10px rgba(0,0,0,0.18); }}
  .seg-btn.active::after {{
    content: ""; position: absolute; left: 22%; right: 22%; bottom: -1px; height: 2px; border-radius: 999px;
    background: currentColor; box-shadow: 0 0 8px currentColor;
  }}
  .seg-btn.active[data-scope="sch"] {{ background: rgba(56,189,248,0.18); color: var(--accent); border-color: rgba(56,189,248,0.48); }}
  .seg-btn.active[data-scope="pcb"] {{ background: rgba(216,180,254,0.18); color: var(--purple); border-color: rgba(216,180,254,0.48); }}
  .seg-btn.active[data-scope="eco"] {{ background: rgba(252,211,77,0.18); color: var(--warn); border-color: rgba(252,211,77,0.50); }}
  .seg-btn.active[data-scope="bom"] {{ background: rgba(74,222,128,0.18); color: var(--ok); border-color: rgba(74,222,128,0.48); }}

  /* Quick Prompt Chips (Flush Full-Width 5-Column Strip) */
  .chips {{
    flex-shrink: 0; display: grid; grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 6px; margin: 0 0 10px;
  }}
  .chip {{
    display: inline-flex; align-items: center; justify-content: center; gap: 5px; min-width: 0;
    font-size: 12px; font-weight: 600; padding: 5px 6px; border-radius: 999px; cursor: pointer;
    background: linear-gradient(180deg, rgba(255,255,255,0.025), transparent), var(--surface-2);
    border: 1px solid var(--border); color: var(--text-2); white-space: nowrap;
    box-shadow: inset 0 1px 0 var(--border-hi);
    transition: border-color .15s, color .15s, background .15s, transform .12s, box-shadow .15s;
  }}
  .chip-dot {{ width: 6.5px; height: 6.5px; border-radius: 50%; flex-shrink: 0; background: var(--chip-c, var(--accent)); box-shadow: 0 0 6px var(--chip-c, var(--accent)); }}
  .chip.scope-match {{
    border-color: color-mix(in srgb, var(--chip-c, var(--accent)) 46%, var(--border));
    background: color-mix(in srgb, var(--chip-c, var(--accent)) 10%, var(--surface-2));
    color: var(--text);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.14), 0 2px 10px -2px color-mix(in srgb, var(--chip-c, var(--accent)) 22%, transparent);
  }}
  .chip:hover {{
    border-color: var(--chip-c, var(--accent)); color: var(--text);
    background: color-mix(in srgb, var(--chip-c, var(--accent)) 14%, var(--surface-2));
    transform: translateY(-1px); box-shadow: 0 4px 12px rgba(0,0,0,0.18);
  }}

  /* Unified Studio Composer Box (Fills Left Pane Flexibly) */
  .field-row {{ flex-shrink: 0; display: flex; gap: 7px; align-items: center; margin-bottom: 9px; }}
  .target-wrap {{ position: relative; flex: 1; min-width: 0; }}
  .target-wrap svg {{
    position: absolute; left: 10px; top: 50%; transform: translateY(-50%);
    color: var(--muted); pointer-events: none; transition: color .16s;
  }}
  .target-wrap:focus-within svg {{ color: var(--scope-c, var(--accent)); }}
  .target-input {{
    height: 36px; padding: 0 11px 0 31px; font-size: 13px;
    box-shadow: inset 0 1px 3px rgba(0, 0, 0, 0.22);
  }}
  html[data-theme="light"] .target-input {{ box-shadow: inset 0 1px 2px rgba(15, 23, 42, 0.06); }}
  .target-input:focus {{ border-color: var(--scope-c, var(--accent)); box-shadow: 0 0 0 3px var(--scope-glow, var(--accent-glow)); }}
  input {{
    width: 100%; background: var(--surface-2); color: var(--text);
    border: 1px solid var(--border); border-radius: 9px; padding: 8.5px 12px;
    font-size: 13.5px; font-family: inherit; outline: none; transition: border-color .15s, box-shadow .15s;
  }}
  input:focus {{ border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-glow); }}
  input::placeholder, textarea::placeholder {{ color: var(--placeholder); opacity: 1; }}

  .editor-shell {{
    flex: 1;
    min-height: 148px;
    display: flex;
    flex-direction: column;
    background-color: var(--surface-2);
    background-image: radial-gradient(var(--bg-dot) 1px, transparent 1px);
    background-size: 18px 18px;
    border: 1px solid var(--border); border-radius: 12px;
    overflow: hidden; transition: border-color .15s, box-shadow .15s;
  }}
  .editor-shell:focus-within {{
    border-color: var(--scope-c, var(--accent)); box-shadow: 0 0 0 3px var(--scope-glow, var(--accent-glow));
  }}
  .editor-shell.flash {{ animation: editorFlash .42s ease; }}
  @keyframes editorFlash {{
    0% {{ box-shadow: 0 0 0 0 var(--scope-c, var(--accent)); }}
    40% {{ box-shadow: 0 0 0 4px var(--scope-glow, var(--accent-glow)); }}
    100% {{ box-shadow: 0 0 0 0 transparent; }}
  }}
  textarea:focus::placeholder {{ opacity: .62; transition: opacity .15s; }}
  .editor-bar {{
    position: relative;
    flex-shrink: 0;
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 6.5px 12px;
    background:
      radial-gradient(240px 44px at 0% 50%, color-mix(in srgb, var(--scope-c, var(--accent)) 14%, transparent), transparent 76%),
      var(--surface-3);
    border-bottom: 1px solid var(--border);
    font-size: 11.5px; color: var(--muted); font-weight: 600;
    transition: background .2s ease;
  }}
  .editor-bar::before {{
    content: ""; position: absolute; left: 0; right: 0; top: 0; height: 2px;
    background: linear-gradient(90deg, var(--scope-c, var(--accent)) 0%, color-mix(in srgb, var(--scope-c, var(--accent)) 36%, transparent) 52%, transparent 100%);
    opacity: .85; pointer-events: none; transition: background .2s ease;
  }}
  .editor-progress {{
    position: absolute; left: 0; bottom: -1px; height: 2px; width: 0%;
    background: linear-gradient(90deg, var(--scope-c, var(--accent)), var(--accent-2));
    box-shadow: 0 0 8px var(--scope-c, var(--accent));
    transition: width .2s ease; pointer-events: none;
  }}
  .editor-ctx {{ display: inline-flex; align-items: center; gap: 6px; min-width: 0; flex-wrap: wrap; }}
  .editor-ctx-dot {{
    width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0;
    background: var(--scope-c, var(--accent)); box-shadow: 0 0 8px var(--scope-c, var(--accent));
  }}
  .ctx-pill {{
    font-size: 11px; font-weight: 700; padding: 1.5px 7px; border-radius: 999px;
    background: color-mix(in srgb, var(--scope-c, var(--accent)) 15%, var(--surface-2));
    color: var(--scope-c, var(--accent));
    border: 1px solid color-mix(in srgb, var(--scope-c, var(--accent)) 36%, transparent);
  }}
  .ctx-pill.prio {{
    background: var(--surface-2); color: var(--text-2); border-color: var(--border);
  }}
  .ctx-pill.prio.high {{ background: var(--warn-bg); color: var(--warn); border-color: rgba(252,211,77,0.42); }}
  .ctx-pill.prio.urgent {{ background: var(--fail-bg); color: var(--fail); border-color: rgba(253,164,175,0.45); }}
  .ctx-note {{ font-size: 11px; color: var(--muted); }}
  .editor-clear {{
    display: inline-flex; align-items: center; gap: 4px;
    border: none; background: transparent; color: var(--muted); font-size: 11.5px; font-weight: 600;
    cursor: pointer; padding: 2px 7px; border-radius: 6px; opacity: .45;
    transition: color .14s, background .14s, opacity .15s;
  }}
  .editor-clear.has-content {{ opacity: 1; color: var(--text-2); }}
  .editor-clear:hover {{ opacity: 1; color: var(--fail); background: var(--fail-bg); }}
  .editor-canvas {{
    position: relative; flex: 1; display: flex; min-height: 92px;
  }}
  .editor-watermark {{
    position: absolute; right: 14px; bottom: 10px; width: 82px; height: 82px;
    color: var(--scope-c, var(--accent)); opacity: .075; pointer-events: none;
    transition: color .22s ease, opacity .22s ease, transform .24s ease;
  }}
  .editor-shell:focus-within .editor-watermark {{ opacity: .115; transform: scale(1.04); }}
  textarea {{
    position: relative; z-index: 1;
    flex: 1;
    width: 100%; background: transparent; color: var(--text); border: none; outline: none;
    padding: 11px 13px 8px; font-size: 14px; font-family: inherit;
    min-height: 92px; resize: none; line-height: 1.65; display: block;
  }}
  .editor-foot {{
    flex-shrink: 0;
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 8px 12px;
    background: linear-gradient(180deg, rgba(255,255,255,0.025), transparent), var(--surface-3);
    border-top: 1px solid var(--border);
  }}
  .kbd-hint {{ display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text-2); font-weight: 500; }}
  kbd {{
    font-family: 'Cascadia Mono', Consolas, monospace; font-size: 11px; font-weight: 700;
    padding: 2px 6.5px; border-radius: 5px;
    background: linear-gradient(180deg, var(--surface-3) 0%, var(--surface-2) 100%);
    border: 1px solid var(--border); border-bottom-width: 2px;
    box-shadow: inset 0 1px 0 var(--border-hi), 0 1.5px 0 rgba(0,0,0,0.28); color: var(--text);
  }}
  html[data-theme="light"] kbd {{
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.9), 0 1px 0 rgba(15,23,42,0.12);
  }}

  /* Right Pane Toolbar: Filter Pills + Search on Compact Landscape Row */
  .queue-controls {{
    flex-shrink: 0;
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    margin-bottom: 10px; flex-wrap: wrap;
  }}
  .filter-pills {{
    display: inline-flex; align-items: center; gap: 4px; flex-wrap: nowrap; height: 38px;
    padding: 3.5px; border-radius: 10px; background: var(--surface-2); border: 1px solid var(--border);
    box-shadow: inset 0 1px 3px rgba(0,0,0,0.28), 0 1px 0 var(--border-hi);
  }}
  .fpill {{
    display: inline-flex; align-items: center; gap: 5px; height: 29px;
    font-size: 12px; font-weight: 600; padding: 0 6px 0 9px; border-radius: 7px; cursor: pointer;
    border: 1px solid transparent; background: transparent; color: var(--text-2); transition: all .15s; white-space: nowrap;
  }}
  .fpill:hover {{ color: var(--text); background: var(--surface-hover); }}
  .fpill.active {{ background: var(--accent-glow); color: var(--accent); border-color: var(--border-strong); }}
  .fpill.active[data-f="pending"] {{ background: var(--warn-bg); color: var(--warn); border-color: rgba(252,211,77,0.48); }}
  .fpill.active[data-f="applied"] {{ background: var(--ok-bg); color: var(--ok); border-color: rgba(74,222,128,0.48); }}
  .fpill.active[data-f="rejected"] {{ background: var(--fail-bg); color: var(--fail); border-color: rgba(253,164,175,0.48); }}
  .fcnt {{
    font-family: 'Cascadia Mono', Consolas, monospace; font-size: 11px; font-weight: 700;
    font-variant-numeric: tabular-nums; padding: 1px 6px; border-radius: 999px;
    background: var(--surface-3); color: var(--text-2); min-width: 20px; text-align: center;
  }}
  .fpill.active .fcnt {{ background: var(--accent); color: var(--accent-ink); }}
  .fpill.active[data-f="pending"] .fcnt {{ background: var(--warn); color: #1c1204; }}
  .fpill.active[data-f="applied"] .fcnt {{ background: var(--ok); color: #051c0f; }}
  .fpill.active[data-f="rejected"] .fcnt {{ background: var(--fail); color: #2a0610; }}

  .search-row {{ flex-shrink: 0; display: flex; gap: 7px; align-items: center; margin-bottom: 10px; }}
  .search-wrap {{ position: relative; flex: 1; }}
  .search-wrap::after {{
    content: ""; position: absolute; left: 12px; right: 12px; bottom: 0; height: 2px; border-radius: 999px;
    background: linear-gradient(90deg, var(--accent), var(--accent-2));
    transform: scaleX(0); opacity: 0; pointer-events: none;
    transition: transform .22s cubic-bezier(.22, 1, .36, 1), opacity .18s ease;
  }}
  .search-wrap:focus-within::after {{ transform: scaleX(1); opacity: .92; }}
  .search-wrap svg {{ position: absolute; left: 11px; top: 50%; transform: translateY(-50%); color: var(--muted); pointer-events: none; transition: color .15s; }}
  .search-wrap:focus-within svg {{ color: var(--accent); }}
  .search-input {{
    height: 36px; padding: 0 38px 0 34px; font-size: 13px; border-radius: 9px;
    box-shadow: inset 0 1px 3px rgba(0, 0, 0, 0.22);
  }}
  html[data-theme="light"] .search-input {{ box-shadow: inset 0 1px 2px rgba(15, 23, 42, 0.06); }}
  .search-kbd {{
    position: absolute; right: 9px; top: 50%; transform: translateY(-50%);
    pointer-events: none; opacity: .85; transition: opacity .15s;
  }}
  .search-clear {{
    position: absolute; right: 7px; top: 50%; transform: translateY(-50%);
    width: 22px; height: 22px; border-radius: 6px; border: none; background: var(--surface-3);
    color: var(--text-2); font-size: 13px; font-weight: 700; cursor: pointer; display: none; place-items: center;
  }}
  .search-clear:hover {{ color: var(--fail); background: var(--fail-bg); }}
  .search-wrap.has-val .search-kbd {{ opacity: 0; }}
  .search-wrap.has-val .search-clear {{ display: grid; }}

  /* Full-Height Dedicated Scrollable Queue List */
  .sug-list {{
    flex: 1;
    min-height: 200px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 9px;
    padding-right: 3px;
    scrollbar-width: thin;
    scrollbar-color: var(--border-strong) transparent;
    contain: layout style;
  }}
  .sug-item {{
    flex: none;
    background: linear-gradient(180deg, rgba(255,255,255,0.02) 0%, transparent 40%), var(--surface-2);
    border: 1px solid var(--border); border-radius: 12px;
    padding: 11px 14px 11px 16px; position: relative; overflow: hidden;
    box-shadow: inset 0 1px 0 var(--border-hi);
    content-visibility: auto;
    contain-intrinsic-size: 0 108px;
    contain: layout style paint;
    transition: border-color .15s, background .15s, transform .14s;
  }}
  .sug-item.enter {{ animation: cardIn .22s cubic-bezier(.22, 1, .36, 1); }}
  .sug-item[hidden] {{ display: none !important; }}
  .sug-item:hover {{ border-color: var(--border-strong); background: var(--surface-3); transform: translateY(-1px); box-shadow: 0 8px 22px rgba(0,0,0,0.22), inset 0 1px 0 var(--border-hi); }}
  .sug-item.prio-urgent {{
    background: radial-gradient(240px 80px at 0% 0%, rgba(244,63,94,0.12), transparent 72%), var(--surface-2);
  }}
  .sug-item.prio-high {{
    background: radial-gradient(240px 80px at 0% 0%, rgba(245,158,11,0.10), transparent 72%), var(--surface-2);
  }}
  .sug-item::before {{ content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 4px; transition: box-shadow .16s; }}
  .sug-item::after {{
    content: ""; position: absolute; left: 4px; right: 16px; top: 0; height: 1.5px;
    opacity: .42; pointer-events: none; transition: opacity .16s;
  }}
  .sug-item:hover::after {{ opacity: .82; }}
  .sug-item.pending::before {{ background: linear-gradient(180deg, var(--warn), rgba(245,158,11,0.4)); }}
  .sug-item.applied::before {{ background: linear-gradient(180deg, var(--ok), rgba(16,185,129,0.4)); }}
  .sug-item.rejected::before {{ background: linear-gradient(180deg, var(--fail), rgba(244,63,94,0.4)); }}
  .sug-item.pending::after {{ background: linear-gradient(90deg, var(--warn), transparent 68%); }}
  .sug-item.applied::after {{ background: linear-gradient(90deg, var(--ok), transparent 68%); }}
  .sug-item.rejected::after {{ background: linear-gradient(90deg, var(--fail), transparent 68%); }}
  .sug-item.pending:hover::before {{ box-shadow: 0 0 12px var(--warn); }}
  .sug-item.applied:hover::before {{ box-shadow: 0 0 12px var(--ok); }}
  .sug-item.rejected:hover::before {{ box-shadow: 0 0 12px var(--fail); }}

  .sug-head {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; margin-bottom: 6px; }}
  .sug-tags {{ display: flex; align-items: center; gap: 5px; flex-wrap: wrap; min-width: 0; flex: 1; }}
  .badge {{
    font-size: 11.5px; font-weight: 700; padding: 2px 7.5px; border-radius: 6px;
    font-family: 'Cascadia Mono', Consolas, monospace;
  }}
  .badge.id {{ background: rgba(148,163,184,0.16); color: var(--text); border: 1px solid var(--border); }}
  .badge.sch {{ background: rgba(56,189,248,0.18); color: var(--accent); }}
  .badge.pcb {{ background: rgba(216,180,254,0.18); color: var(--purple); }}
  .badge.eco {{ background: rgba(252,211,77,0.18); color: var(--warn); }}
  .badge.bom {{ background: rgba(74,222,128,0.18); color: var(--ok); }}
  .badge.tgt {{
    background: var(--surface); border: 1px solid var(--border); color: var(--text-2);
    display: inline-flex; align-items: center; gap: 4px;
  }}
  .badge.tgt::before {{
    content: ""; width: 5px; height: 5px; border-radius: 50%; background: var(--accent); opacity: .85;
  }}
  .badge.p-high {{ background: var(--warn-bg); color: var(--warn); border: 1px solid rgba(252,211,77,0.4); }}
  .badge.p-urgent {{
    display: inline-flex; align-items: center; gap: 4.5px;
    background: var(--fail-bg); color: var(--fail); border: 1px solid rgba(253,164,175,0.45);
  }}
  .badge.p-urgent::before {{
    content: ""; width: 5.5px; height: 5.5px; border-radius: 50%; background: currentColor;
    animation: pinPulse 1.8s ease-in-out infinite;
  }}

  .prio-group {{
    display: inline-flex; align-items: center; gap: 3px; height: 36px; padding: 3px; border-radius: 9px;
    background: var(--surface-2); border: 1px solid var(--border); flex-shrink: 0;
    box-shadow: inset 0 1px 3px rgba(0,0,0,0.28), 0 1px 0 var(--border-hi);
  }}
  .prio-btn {{
    display: inline-flex; align-items: center; gap: 4.5px; height: 28px;
    border: 1px solid transparent; background: transparent; color: var(--muted);
    font-size: 12px; font-weight: 600; padding: 0 8.5px; border-radius: 6px; cursor: pointer; transition: all .14s; white-space: nowrap;
  }}
  .prio-dot {{ width: 5.5px; height: 5.5px; border-radius: 50%; flex-shrink: 0; }}
  .prio-btn:hover {{ color: var(--text); }}
  .prio-btn.active[data-prio="normal"] {{ background: var(--surface-3); color: var(--text); border-color: var(--border); }}
  .prio-btn.active[data-prio="high"] {{ background: var(--warn-bg); color: var(--warn); border-color: rgba(252,211,77,0.45); }}
  .prio-btn.active[data-prio="urgent"] {{ background: var(--fail-bg); color: var(--fail); border-color: rgba(253,164,175,0.48); }}

  .queue-actions {{
    display: inline-flex; align-items: center; gap: 3px; height: 38px;
    padding: 3.5px; border-radius: 10px; background: var(--surface-2); border: 1px solid var(--border);
    box-shadow: inset 0 1px 3px rgba(0,0,0,0.28), 0 1px 0 var(--border-hi);
  }}
  .mini-tool-btn {{
    display: inline-flex; align-items: center; gap: 4.5px; height: 29px; padding: 0 9px;
    border-radius: 7px; border: 1px solid transparent; background: transparent;
    color: var(--text-2); font-size: 12px; font-weight: 600; cursor: pointer; transition: all .14s; white-space: nowrap;
  }}
  .mini-tool-btn svg {{ color: var(--accent); opacity: .88; transition: color .14s, opacity .14s; }}
  .mini-tool-btn.danger svg {{ color: var(--muted); }}
  .mini-tool-btn:hover svg {{ opacity: 1; }}
  .mini-tool-btn:hover {{ border-color: var(--border-strong); color: var(--accent); background: var(--surface-hover); }}
  .mini-tool-btn.danger:hover {{ border-color: rgba(253,164,175,0.55); color: var(--fail); background: var(--fail-bg); }}
  .mini-tool-btn.danger:hover svg {{ color: var(--fail); }}
  .queue-actions .icon-btn {{
    width: 29px; height: 29px; border-radius: 7px; border-color: transparent; background: transparent; box-shadow: none;
  }}
  .queue-actions .icon-btn:hover {{ border-color: var(--border-strong); background: var(--surface-hover); transform: none; }}
  .is-spinning svg {{ animation: spinOnce .48s cubic-bezier(.22, 1, .36, 1); }}
  @keyframes spinOnce {{ from {{ transform: rotate(0deg); }} to {{ transform: rotate(360deg); }} }}

  .sug-head-r {{ display: flex; align-items: center; gap: 5px; flex-shrink: 0; }}
  .copy-mini {{
    display: inline-flex; align-items: center; gap: 3.5px; white-space: nowrap; flex-shrink: 0;
    background: var(--surface-3); border: 1px solid var(--border); color: var(--text-2);
    border-radius: 6px; padding: 2.5px 7.5px; font-size: 11.5px; font-weight: 600; cursor: pointer;
    box-shadow: inset 0 1px 0 var(--border-hi);
    transition: all .14s;
  }}
  .copy-mini:hover {{ border-color: var(--border-strong); color: var(--accent); background: var(--surface-hover); transform: translateY(-0.5px); }}
  .copy-mini.del:hover {{ border-color: rgba(253,164,175,0.55); color: var(--fail); background: var(--fail-bg); }}

  .st-chip {{
    display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; flex-shrink: 0;
    font-size: 12px; font-weight: 700; padding: 2.5px 9px; border-radius: 999px;
  }}
  .st-chip::before {{ content: ""; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }}
  .st-chip.pending {{ background: var(--warn-bg); color: var(--warn); }}
  .st-chip.applied {{ background: var(--ok-bg); color: var(--ok); }}
  .st-chip.rejected {{ background: var(--fail-bg); color: var(--fail); }}

  .sug-body {{ color: var(--text); font-size: 14px; word-break: break-word; line-height: 1.58; }}
  .sug-foot {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    margin-top: 8px; padding-top: 6px;
    border-top: 1px dashed color-mix(in srgb, var(--border) 60%, transparent);
  }}
  .sug-time {{
    display: inline-flex; align-items: center; gap: 5px;
    font-size: 11.5px; color: var(--muted); font-family: 'Cascadia Mono', Consolas, monospace;
  }}
  .sug-meta-tag {{
    font-size: 10.5px; font-weight: 600; color: var(--muted);
    font-family: 'Cascadia Mono', Consolas, monospace; letter-spacing: 0.04em;
  }}
  .sug-reply {{
    margin-top: 9px; padding: 9px 11.5px; border-radius: 9px;
    background: linear-gradient(90deg, var(--ok-bg), color-mix(in srgb, var(--ok-bg) 55%, transparent));
    border: 1px solid rgba(74, 222, 128, 0.34);
    border-left: 3px solid var(--ok);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.12);
    color: var(--ok); font-size: 13px; line-height: 1.5; display: flex; gap: 8px; align-items: flex-start;
  }}
  .sug-item.rejected .sug-reply {{
    background: linear-gradient(90deg, var(--fail-bg), color-mix(in srgb, var(--fail-bg) 55%, transparent));
    border-color: rgba(253, 164, 175, 0.34); border-left-color: var(--fail); color: var(--fail);
  }}
  .reply-ico {{
    width: 18px; height: 18px; border-radius: 50%; flex-shrink: 0; margin-top: 1px;
    background: currentColor; color: var(--surface); display: grid; place-items: center; font-size: 11px; font-weight: 900;
  }}

  .load-more-btn {{ flex-shrink: 0; width: 100%; margin-top: 8px; font-size: 12.5px; padding: 7.5px; display: none; }}
  .empty-state {{
    flex: 1;
    position: relative; overflow: hidden;
    justify-content: center;
    text-align: center; padding: 24px 20px; color: var(--text-2); font-size: 13.5px;
    border: 1px dashed var(--border); border-radius: 13px;
    background:
      linear-gradient(var(--accent), var(--accent)) right 12px top 12px / 12px 1.5px no-repeat,
      linear-gradient(var(--accent), var(--accent)) right 12px top 12px / 1.5px 12px no-repeat,
      linear-gradient(var(--accent-2), var(--accent-2)) left 12px bottom 12px / 12px 1.5px no-repeat,
      linear-gradient(var(--accent-2), var(--accent-2)) left 12px bottom 12px / 1.5px 12px no-repeat,
      linear-gradient(90deg, transparent 14%, color-mix(in srgb, var(--accent) 16%, transparent) 50%, transparent 86%) 50% 34% / 74% 1px no-repeat,
      linear-gradient(180deg, transparent 8%, color-mix(in srgb, var(--accent-2) 15%, transparent) 34%, transparent 66%) 50% 34% / 1px 64% no-repeat,
      radial-gradient(380px 190px at 50% 34%, var(--accent-glow), transparent 72%),
      radial-gradient(var(--bg-dot) 1px, transparent 1px),
      var(--surface-2);
    background-size: 12px 1.5px, 1.5px 12px, 12px 1.5px, 1.5px 12px, 74% 1px, 1px 64%, 100% 100%, 22px 22px, 100% 100%;
    display: flex; flex-direction: column; align-items: center; gap: 10px;
  }}
  .empty-state::before, .empty-state::after {{
    content: ""; position: absolute; width: 12px; height: 12px; pointer-events: none; opacity: .62;
  }}
  .empty-state::before {{ left: 12px; top: 12px; border-left: 1.5px solid var(--accent); border-top: 1.5px solid var(--accent); border-top-left-radius: 3px; }}
  .empty-state::after {{ right: 12px; bottom: 12px; border-right: 1.5px solid var(--accent-2); border-bottom: 1.5px solid var(--accent-2); border-bottom-right-radius: 3px; }}
  .empty-coord {{
    position: absolute; font-family: 'Cascadia Mono', Consolas, monospace; font-size: 9.5px; font-weight: 600;
    letter-spacing: 0.1em; color: var(--muted); opacity: .44; pointer-events: none; user-select: none;
  }}
  .empty-coord.tl {{ left: 26px; top: 13px; }}
  .empty-coord.br {{ right: 26px; bottom: 13px; }}
  .empty-title {{
    font-size: 15.5px; font-weight: 700; letter-spacing: 0.01em;
    background: linear-gradient(180deg, var(--text) 34%, color-mix(in srgb, var(--accent) 34%, var(--text)) 100%);
    -webkit-background-clip: text; background-clip: text; color: transparent;
  }}
  html[data-theme="light"] .empty-title {{ background: none; color: var(--text); }}
  .empty-kicker {{
    display: inline-flex; align-items: center; gap: 7px;
    font-family: 'Cascadia Mono', Consolas, monospace; font-size: 10.5px; font-weight: 700;
    letter-spacing: 0.13em; color: var(--accent); text-transform: uppercase;
    padding: 3px 11px 3px 9px; border-radius: 999px;
    background: color-mix(in srgb, var(--accent) 10%, var(--surface));
    border: 1px solid color-mix(in srgb, var(--accent) 26%, transparent);
    box-shadow: inset 0 1px 0 var(--border-hi);
  }}
  .kicker-dot {{
    width: 6px; height: 6px; border-radius: 50%; background: var(--ok);
    box-shadow: 0 0 8px var(--ok); animation: pinPulse 2.4s ease-in-out infinite;
  }}
  .empty-divider {{
    width: 46px; height: 2px; border-radius: 999px;
    background: linear-gradient(90deg, var(--accent), var(--accent-2));
    opacity: .85; box-shadow: 0 0 10px var(--accent-glow);
  }}
  .empty-starters {{
    display: flex; align-items: center; justify-content: center; gap: 8px; flex-wrap: wrap; margin-top: 4px;
  }}
  .estart-btn {{
    display: inline-flex; align-items: center; gap: 5px;
    font-size: 11.5px; font-weight: 600; padding: 4.5px 10.5px; border-radius: 999px; cursor: pointer;
    background: color-mix(in srgb, var(--st-c, var(--accent)) 9%, var(--surface));
    border: 1px solid color-mix(in srgb, var(--st-c, var(--accent)) 30%, var(--border));
    box-shadow: inset 0 1px 0 var(--border-hi);
    color: var(--text-2); transition: all .15s; white-space: nowrap;
  }}
  .estart-btn svg {{ color: var(--st-c, var(--warn)); flex-shrink: 0; }}
  .estart-btn:hover {{
    border-color: var(--st-c, var(--accent)); color: var(--text);
    background: color-mix(in srgb, var(--st-c, var(--accent)) 18%, var(--surface));
    box-shadow: 0 4px 14px color-mix(in srgb, var(--st-c, var(--accent)) 22%, transparent), inset 0 1px 0 var(--border-hi);
    transform: translateY(-1px);
  }}
  .empty-specs {{
    display: flex; align-items: center; justify-content: center; gap: 8px; flex-wrap: wrap;
    margin-top: 8px; padding-top: 10px;
    border-top: 1px dashed color-mix(in srgb, var(--border) 62%, transparent);
    width: min(440px, 92%);
  }}
  .espec {{
    display: inline-flex; align-items: center; gap: 5px;
    font-family: 'Cascadia Mono', Consolas, monospace; font-size: 10.5px; font-weight: 600;
    color: var(--muted); padding: 2.5px 8.5px; border-radius: 999px;
    background: color-mix(in srgb, var(--surface) 82%, transparent);
    border: 1px solid color-mix(in srgb, var(--border) 75%, transparent);
    transition: border-color .15s, color .15s;
  }}
  .espec:hover {{ border-color: var(--border-strong); color: var(--text-2); }}
  .espec i {{ width: 5.5px; height: 5.5px; border-radius: 50%; display: block; }}
  .empty-ico-wrap {{
    position: relative; width: 176px; height: 108px; display: grid; place-items: center;
  }}
  .empty-orbit {{
    position: absolute; width: 106px; height: 106px; border-radius: 50%;
    border: 1px dashed color-mix(in srgb, var(--accent-2) 32%, transparent);
    pointer-events: none;
    animation: reticleSpin 46s linear infinite reverse;
  }}
  .empty-reticle {{
    position: absolute; width: 88px; height: 88px; pointer-events: none; opacity: .34; color: var(--accent);
    animation: reticleSpin 28s linear infinite;
  }}
  @keyframes reticleSpin {{ to {{ transform: rotate(360deg); }} }}
  .empty-traces {{
    position: absolute; inset: 0; width: 100%; height: 100%; opacity: .62; pointer-events: none; color: var(--accent);
  }}
  .trace-pulse {{
    stroke-dasharray: 8 44; stroke-dashoffset: 52;
    animation: traceFlow 3.2s linear infinite;
  }}
  @keyframes traceFlow {{ to {{ stroke-dashoffset: 0; }} }}
  .empty-halo {{
    position: absolute; width: 72px; height: 72px; border-radius: 20px;
    border: 1px solid var(--accent); opacity: 0; pointer-events: none;
    animation: chipHalo 3.6s cubic-bezier(0.22, 1, 0.36, 1) infinite;
  }}
  @keyframes chipHalo {{
    0% {{ transform: scale(0.86); opacity: 0.45; }}
    100% {{ transform: scale(1.42); opacity: 0; }}
  }}
  .empty-ico {{
    position: relative; z-index: 1; cursor: pointer;
    width: 58px; height: 58px; border-radius: 16px;
    background: linear-gradient(145deg, var(--surface-3), var(--surface));
    border: 1.5px solid var(--border-strong);
    color: var(--accent); display: grid; place-items: center;
    box-shadow: 0 0 0 6px var(--accent-glow), 0 10px 26px var(--accent-glow), inset 0 1px 0 var(--border-hi);
    transition: transform .18s ease, box-shadow .18s ease;
  }}
  .empty-ico:hover {{
    transform: scale(1.06);
    box-shadow: 0 0 0 8px var(--accent-glow), 0 12px 30px var(--accent-glow), inset 0 1px 0 var(--border-hi);
  }}
  .empty-steps {{
    display: flex; align-items: center; justify-content: center; gap: 7px; flex-wrap: wrap; margin-top: 4px;
  }}
  .estep {{
    display: inline-flex; align-items: center; gap: 6px;
    font-size: 12px; font-weight: 600; color: var(--text-2);
    padding: 4.5px 11px 4.5px 6px; border-radius: 999px;
    background: var(--surface); border: 1px solid var(--border);
    box-shadow: inset 0 1px 0 var(--border-hi);
    transition: border-color .15s, color .15s, transform .14s;
  }}
  .estep-num {{
    width: 18px; height: 18px; border-radius: 50%; display: grid; place-items: center;
    font-size: 11px; font-weight: 700; font-family: 'Cascadia Mono', Consolas, monospace;
    background: var(--accent-glow); color: var(--accent); border: 1px solid var(--border-strong);
  }}
  .estep.actionable {{ cursor: pointer; }}
  .estep.actionable:hover {{ border-color: var(--accent); color: var(--accent); transform: translateY(-1px); }}
  .estep-arrow {{
    color: var(--accent); display: inline-flex; align-items: center; opacity: .55;
    animation: arrowFlow 2.8s ease-in-out infinite;
  }}
  .estep-arrow:nth-of-type(2) {{ animation-delay: .45s; }}
  @keyframes arrowFlow {{
    0%, 100% {{ opacity: .4; transform: translateX(0); }}
    50% {{ opacity: .95; transform: translateX(2px); }}
  }}
  html.theme-instant *, html.theme-instant *::before, html.theme-instant *::after {{ transition: none !important; }}
  html[data-theme="light"] .topbar {{ box-shadow: 0 3px 14px rgba(15, 23, 42, 0.06); }}
  html[data-theme="light"] .card-meta {{ box-shadow: inset 0 1px 0 rgba(255,255,255,0.9), 0 1px 2px rgba(15,23,42,0.06); }}
  html[data-theme="light"] .kpi:hover,
  html[data-theme="light"] .progress-wrap:hover,
  html[data-theme="light"] .sug-item:hover {{ box-shadow: 0 6px 18px rgba(15, 23, 42, 0.09); }}
  html[data-theme="light"] .empty-state {{ box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.85); }}
  html[data-theme="light"] .progress-track {{ box-shadow: inset 0 1px 2px rgba(15, 23, 42, 0.12); }}
  html[data-theme="light"] .seg-group,
  html[data-theme="light"] .filter-pills,
  html[data-theme="light"] .queue-actions,
  html[data-theme="light"] .prio-group {{ box-shadow: inset 0 1px 2px rgba(15, 23, 42, 0.08), 0 1px 0 rgba(255, 255, 255, 0.9); }}

  /* Refined Scrollbars */
  .sug-list::-webkit-scrollbar, pre.console::-webkit-scrollbar {{ width: 6px; height: 6px; }}
  .sug-list::-webkit-scrollbar-thumb, pre.console::-webkit-scrollbar-thumb {{ background: var(--border); border-radius: 999px; }}
  .sug-list::-webkit-scrollbar-thumb:hover, pre.console::-webkit-scrollbar-thumb:hover {{ background: var(--border-strong); }}

  /* Floating Frosted Glass Toast */
  .toast {{
    position: fixed; bottom: 18px; left: 50%; transform: translateX(-50%) translateY(16px);
    display: inline-flex; align-items: center; gap: 8px;
    background: color-mix(in srgb, var(--surface-top) 92%, transparent);
    backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);
    color: var(--text); border: 1.5px solid var(--border-strong);
    padding: 8.5px 16px; border-radius: 999px; font-size: 13px; font-weight: 700;
    box-shadow: 0 10px 28px rgba(0,0,0,0.42), inset 0 1px 0 var(--border-hi); opacity: 0; pointer-events: none;
    will-change: transform, opacity;
    transition: opacity .2s, transform .2s; z-index: 50; white-space: nowrap;
  }}
  .toast::before {{
    content: ""; width: 7px; height: 7px; border-radius: 50%;
    background: var(--accent); box-shadow: 0 0 8px var(--accent); flex-shrink: 0;
  }}
  .toast.show {{ opacity: 1; transform: translateX(-50%) translateY(0); }}

  @keyframes fadeIn {{ from {{ opacity: 0; transform: translateY(-4px); }} to {{ opacity: 1; transform: translateY(0); }} }}
  @keyframes cardIn {{ from {{ opacity: 0; transform: translateY(-6px) scale(0.99); }} to {{ opacity: 1; transform: translateY(0) scale(1); }} }}

  /* Responsive Landscape -> Compact Fallback */
  @media (max-width: 1060px) {{
    .telemetry-bar {{ grid-template-columns: 1fr; gap: 10px; }}
    .top-center {{ display: none; }}
    .btn-row {{ flex-wrap: wrap; }}
    .btn-row .act-tile {{ flex: 1; }}
  }}
  @media (max-width: 860px) {{
    body {{ height: auto; }}
    .split-grid {{ grid-template-columns: 1fr; }}
    .sug-list {{ max-height: 360px; }}
  }}
  @media (max-width: 520px) {{
    .kpi-grid {{ grid-template-columns: repeat(2, 1fr); }}
    .seg-group {{ grid-template-columns: repeat(2, 1fr); }}
    .chips {{ grid-template-columns: repeat(2, 1fr); }}
    .theme-label {{ display: none; }}
  }}
  @media (prefers-reduced-motion: reduce) {{
    *, *::before, *::after {{ animation: none !important; transition-duration: 0.01ms !important; }}
  }}
</style>
</head>
<body>
  <svg class="pcb-backdrop" viewBox="0 0 1440 900" preserveAspectRatio="xMidYMid slice" fill="none" aria-hidden="true">
    <g stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round">
      <path d="M-20 150 H120 L185 215 H310 M-20 175 H108 L173 240 H260 M1460 120 H1300 L1235 185 H1110 M1460 148 H1312 L1247 213 H1160"/>
      <path d="M-20 760 H140 L215 685 H330 M-20 790 H155 L230 715 H370 M1460 740 H1290 L1215 665 H1090 M1460 770 H1275 L1200 695 H1120"/>
      <circle cx="310" cy="215" r="4.5"/><circle cx="260" cy="240" r="3.5"/>
      <circle cx="1110" cy="185" r="4.5"/><circle cx="1160" cy="213" r="3.5"/>
      <circle cx="330" cy="685" r="4.5"/><circle cx="370" cy="715" r="3.5"/>
      <circle cx="1090" cy="665" r="4.5"/><circle cx="1120" cy="695" r="3.5"/>
    </g>
  </svg>
  <header class="topbar">
    <div class="brand">
      <div class="brand-icon" id="brand-icon" aria-hidden="true">
        <svg width="21" height="21" viewBox="0 0 24 24" fill="none">
          <rect x="6" y="6" width="12" height="12" rx="2.5" stroke="#38bdf8" stroke-width="1.9" fill="#0b1324"/>
          <circle class="pin1-led" cx="9.2" cy="9.2" r="1.3" fill="#38bdf8"/>
          <path d="M9 2.5v3.5M15 2.5v3.5M9 18v3.5M15 18v3.5M2.5 9h3.5M2.5 15h3.5M18 9h3.5M18 15h3.5" stroke="#fde047" stroke-width="1.8" stroke-linecap="round"/>
        </svg>
      </div>
      <div style="min-width:0">
        <div class="brand-title"><span class="brand-name">AI 硬件工作台</span> <span class="ver-tag">v{WORKBENCH_VERSION}</span></div>
        <div class="brand-sub">JLCEDA Pro 横版宽屏驾驶舱 · 实时协同</div>
      </div>
    </div>

    <div class="top-center" title="点击同步当前嘉立创 EDA 工程状态" onclick="refreshEdaContext(true)">
      <span class="proj-dot"></span>
      <span class="proj-name" id="proj-name">等待读取工程…</span>
      <span class="proj-sep" aria-hidden="true"></span>
      <span class="proj-mode" id="eda-mode">检测中</span>
      <svg class="proj-sync-ico" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/></svg>
    </div>

    <div class="top-actions">
      <div class="status-pill" id="bridge-status" title="本地桥接通道状态">
        <span class="pulse-dot"></span>
        <svg class="sse-wave" viewBox="0 0 22 12" fill="none" aria-hidden="true">
          <path d="M1 6h4l2-4 3 8 2.5-6 2 2H21" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <span id="bridge-label">连接中</span>
        <span class="lat-badge" id="bridge-lat"></span>
      </div>
      <button class="ctrl-pill" id="btn-font" title="切换标准 / 大字模式" onclick="toggleFontSize()">
        <span class="font-ico">Aa</span>
        <span id="font-label">标准</span>
      </button>
      <div class="theme-dock" role="group" aria-label="视觉主题直选">
        <div class="theme-swatches">
          <button class="tsw active" data-t="obsidian" style="background:linear-gradient(135deg,#38bdf8,#065f46)" title="深邃电路 (Obsidian Cyan)" onclick="pickTheme('obsidian')" aria-label="深邃电路"></button>
          <button class="tsw" data-t="enig" style="background:linear-gradient(135deg,#fde047,#047857)" title="焊盘黑金 (ENIG Gold)" onclick="pickTheme('enig')" aria-label="焊盘黑金"></button>
          <button class="tsw" data-t="violet" style="background:linear-gradient(135deg,#c084fc,#38bdf8)" title="极光紫晶 (Cyber Violet)" onclick="pickTheme('violet')" aria-label="极光紫晶"></button>
          <button class="tsw" data-t="copper" style="background:linear-gradient(135deg,#fb923c,#9a3412)" title="铜箔琥珀 (Matte Copper)" onclick="pickTheme('copper')" aria-label="铜箔琥珀"></button>
          <button class="tsw" data-t="titanium" style="background:linear-gradient(135deg,#5eead4,#334155)" title="钛金岩灰 (Titanium Graphite)" onclick="pickTheme('titanium')" aria-label="钛金岩灰"></button>
          <button class="tsw" data-t="light" style="background:linear-gradient(135deg,#f8fafc,#0369a1)" title="净白图纸 (Blueprint Light)" onclick="pickTheme('light')" aria-label="净白图纸"></button>
        </div>
        <span class="theme-sep" aria-hidden="true"></span>
        <button class="theme-cycle-btn" id="btn-theme" title="点击循环切换主题" onclick="cycleTheme()">
          <span class="theme-label" id="theme-label">深邃电路</span>
        </button>
      </div>
      <button class="icon-btn" id="btn-settings" title="桥接地址设置" onclick="toggleSettings()" aria-label="设置">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>
        </svg>
      </button>
    </div>
  </header>

  <main class="wrap">
    <section class="settings-drawer" id="settings-drawer">
      <div class="settings-head">
        <div class="settings-label">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--accent)" stroke-width="2.2"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/></svg>
          本地实时桥接服务设置
        </div>
        <span class="settings-tag">TCP_NODELAY · SSE Δ · gzip</span>
      </div>
      <div class="settings-row">
        <input id="bridge-url" value="{safe_url}" style="font-family:'Cascadia Mono',Consolas,monospace;font-size:13px" oninput="onBridgeUrlInput()"/>
        <button class="btn" onclick="resetBridgeUrl()">默认</button>
        <button class="btn primary" style="padding:8px 14px" onclick="reconnectBridge()">重连</button>
      </div>
    </section>

    <!-- Row 1: Compact Widescreen Telemetry & Quick In-EDA Action Strip -->
    <section class="telemetry-bar" aria-label="嘉立创 EDA 实时状态栏">
      <div class="kpi-grid">
        <div class="kpi" style="--kpi-c:var(--accent)">
          <div class="kpi-meta">
            <span class="kpi-lbl">原理图页</span>
            <span class="kpi-val-row"><span class="kpi-val is-dash" id="kpi-sheets">-</span><span class="kpi-unit">页</span></span>
          </div>
          <span class="kpi-ico-box"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg></span>
        </div>
        <div class="kpi" style="--kpi-c:var(--purple)">
          <div class="kpi-meta">
            <span class="kpi-lbl">PCB 器件</span>
            <span class="kpi-val-row"><span class="kpi-val is-dash" id="kpi-comps">-</span><span class="kpi-unit">颗</span></span>
          </div>
          <span class="kpi-ico-box"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/></svg></span>
        </div>
        <div class="kpi" style="--kpi-c:var(--ok)">
          <div class="kpi-meta">
            <span class="kpi-lbl">真实铺铜</span>
            <span class="kpi-val-row"><span class="kpi-val is-dash" id="kpi-pours">-</span><span class="kpi-unit">块</span></span>
          </div>
          <span class="kpi-ico-box"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg></span>
        </div>
        <div class="kpi" id="kpi-rat-card" style="--kpi-c:var(--ok)">
          <div class="kpi-meta">
            <span class="kpi-lbl">未连飞线</span>
            <span class="kpi-val-row"><span class="kpi-val is-dash" id="kpi-ratlines">-</span><span class="kpi-unit">条</span></span>
          </div>
          <span class="kpi-ico-box"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M5 19L19 5"/><circle cx="6" cy="18" r="2.2"/><circle cx="18" cy="6" r="2.2"/></svg></span>
        </div>
        <div class="kpi" style="--kpi-c:var(--warn)">
          <div class="kpi-meta">
            <span class="kpi-lbl">待处理</span>
            <span class="kpi-val-row"><span class="kpi-val" id="kpi-pending">0</span><span class="kpi-unit">项</span></span>
          </div>
          <span class="kpi-ico-box"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg></span>
        </div>
      </div>

      <div class="progress-wrap">
        <div class="prog-ring" aria-hidden="true">
          <svg viewBox="0 0 36 36">
            <defs>
              <linearGradient id="progGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="var(--accent)"/>
                <stop offset="100%" stop-color="var(--accent-2)"/>
              </linearGradient>
            </defs>
            <circle class="prog-ring-bg" cx="18" cy="18" r="15"/>
            <circle class="prog-ring-ticks" cx="18" cy="18" r="11.2"/>
            <circle class="prog-ring-fg" id="prog-ring-fg" cx="18" cy="18" r="15"/>
          </svg>
          <span class="prog-ring-pct" id="prog-pct">0%</span>
        </div>
        <div class="prog-info">
          <div class="progress-head">
            <span>Agent 进度</span>
            <span id="prog-text" style="font-family:'Cascadia Mono',Consolas,monospace">0 / 0</span>
          </div>
          <div class="progress-track"><div class="progress-fill" id="prog-fill"></div></div>
        </div>
      </div>

      <div class="btn-row">
        <button class="act-tile act-sync" id="btn-sync" onclick="refreshEdaContext(true)">
          <span class="act-tile-top">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/></svg>
            同步工程
          </span>
          <span class="act-tile-sub">实时拉取</span>
        </button>
        <button class="act-tile act-drc" onclick="runInEdaDrc()">
          <span class="act-tile-top">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>
            快速 DRC
          </span>
          <span class="act-tile-sub">规则体检</span>
        </button>
        <button class="act-tile act-pour" onclick="rebuildInEdaPour()">
          <span class="act-tile-top">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>
            重建铺铜
          </span>
          <span class="act-tile-sub">全板重铺</span>
        </button>
      </div>
    </section>

    <!-- Row 2: Horizontal Side-by-Side Split Workspace (Left Composer | Right Live Queue) -->
    <div class="split-grid">
      <!-- Left Pane: Suggestion Composer + Terminal Drawer -->
      <section class="card composer-card" id="composer-card">
        <div class="card-head">
          <div class="card-title">
            <span class="title-ico">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z"/></svg>
            </span>
            <span>提交实时修改建议</span>
          </div>
          <span class="card-meta" id="char-count">0 字</span>
        </div>

        <div class="seg-group" role="tablist" aria-label="修改范围">
          <button class="seg-btn active" data-scope="sch" onclick="selectScope('sch')">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
            原理图 SCH
          </button>
          <button class="seg-btn" data-scope="pcb" onclick="selectScope('pcb')">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="4" y="4" width="16" height="16" rx="2"/><circle cx="9" cy="9" r="1.5"/><circle cx="15" cy="15" r="1.5"/><path d="M10.5 9h3.5v4.5"/></svg>
            PCB 布线
          </button>
          <button class="seg-btn" data-scope="eco" onclick="selectScope('eco')">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
            锁约束 ECO
          </button>
          <button class="seg-btn" data-scope="bom" onclick="selectScope('bom')">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/></svg>
            BOM 换料
          </button>
        </div>

        <div class="chips" aria-label="常用指令模板">
          <button class="chip scope-match" data-chip-scope="sch" style="--chip-c:var(--accent)" onclick="applyQuick('sch','','补齐同模块器件之间的真实物理导线并消除悬空网络标签')"><span class="chip-dot"></span>同模块导线</button>
          <button class="chip" data-chip-scope="pcb" style="--chip-c:var(--purple)" onclick="applyQuick('pcb','DIFF','执行障碍感知关键线预布与多波峰45°差分等长调谐并补打GND回流过孔')"><span class="chip-dot"></span>绕障+差分</button>
          <button class="chip" data-chip-scope="pcb" style="--chip-c:var(--ok)" onclick="applyQuick('pcb','In1/In2','构建2L/4L分割电源平面真实铺铜、执行RF天线净空裁切并校验铜箔审计')"><span class="chip-dot"></span>分割铺铜</button>
          <button class="chip" data-chip-scope="bom" style="--chip-c:var(--accent-2)" onclick="applyQuick('bom','U1','检查缺货器件并按封装与引脚兼容性自动替换为立创现货')"><span class="chip-dot"></span>缺货换料</button>
          <button class="chip" data-chip-scope="eco" style="--chip-c:var(--warn)" onclick="applyQuick('eco','LOCKED','在锁定外框、安装孔与接插件坐标前提下执行增量 ECO 改版')"><span class="chip-dot"></span>锁约束ECO</button>
        </div>

        <div class="field-row">
          <div class="target-wrap">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="7"/><line x1="12" y1="2" x2="12" y2="5"/><line x1="12" y1="19" x2="12" y2="22"/><line x1="2" y1="12" x2="5" y2="12"/><line x1="19" y1="12" x2="22" y2="12"/></svg>
            <input class="target-input" id="sug-target" placeholder="位号 / 网络名（如 U1, GND, USB_DP）" oninput="onTextInput()"/>
          </div>
          <div class="prio-group" role="radiogroup" aria-label="建议优先级">
            <button class="prio-btn active" data-prio="normal" onclick="selectPriority('normal')"><span class="prio-dot" style="background:var(--accent)"></span>普通</button>
            <button class="prio-btn" data-prio="high" onclick="selectPriority('high')"><span class="prio-dot" style="background:var(--warn)"></span>P1 高优</button>
            <button class="prio-btn" data-prio="urgent" onclick="selectPriority('urgent')"><span class="prio-dot" style="background:var(--fail)"></span>P0 紧急</button>
          </div>
        </div>

        <div class="editor-shell" id="editor-shell">
          <div class="editor-bar">
            <span class="editor-ctx">
              <span class="editor-ctx-dot"></span>
              <span class="ctx-pill" id="editor-scope-pill">原理图 SCH</span>
              <span class="ctx-pill prio" id="editor-prio-pill">普通</span>
              <span class="ctx-note">草稿自动保存</span>
            </span>
            <button type="button" class="editor-clear" id="btn-clear-draft" onclick="clearDraft()" title="清空当前输入内容">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1"><path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/></svg>
              清空
            </button>
            <span class="editor-progress" id="editor-progress" aria-hidden="true"></span>
          </div>
          <div class="editor-canvas">
            <textarea id="sug-text" placeholder="描述希望 AI Agent 实时修改的内容，例如：把 U1 LDO 换成 RT9193，或对 RS-485 差分对做 45° 多波峰蛇形等长…" oninput="onTextInput()" onkeydown="onComposerKeydown(event)"></textarea>
            <svg class="editor-watermark" id="editor-watermark" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>
            </svg>
          </div>
          <div class="editor-foot">
            <span class="kbd-hint"><kbd>Ctrl</kbd> + <kbd>Enter</kbd> 快速发送 · 按 <kbd>/</kbd> 检索队列</span>
            <button class="btn primary" id="btn-submit" onclick="submitSuggestion()">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
              发送给 AI Agent
            </button>
          </div>
        </div>

        <div class="console-wrap">
          <div class="console-toggle" onclick="toggleConsole()">
            <span class="console-title"><span class="term-led"></span><span id="console-summary">执行终端日志 · 横版高清引擎就绪</span></span>
            <span class="console-pill" id="console-btn-lbl">展开日志 ▾</span>
          </div>
          <div class="console-drawer" id="console-drawer">
            <div class="console-bar">
              <span class="console-dots"><i style="background:#f87171"></i><i style="background:#fbbf24"></i><i style="background:#4ade80"></i><span style="margin-left:4px">JLCEDA IPC CONSOLE</span></span>
              <button type="button" class="console-copy" onclick="copyConsoleLog()">复制日志</button>
            </div>
            <pre class="console" id="eda-log">[READY] 横版双栏驾驶舱 + 高清高对比字体 + SSE 增量推送 + 列表按帧增量更新已就绪。</pre>
          </div>
        </div>
      </section>

      <!-- Right Pane: Full-Height Live Suggestion Queue -->
      <section class="card queue-card">
        <div class="card-head">
          <div class="card-title">
            <span class="title-ico">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
            </span>
            <span>实时建议队列与 Agent 回执</span>
          </div>
          <span class="card-meta" id="rev-badge">rev 0 · DOM Δ0</span>
        </div>

        <div class="queue-controls">
          <div class="filter-pills" id="filter-pills">
            <button class="fpill active" data-f="all" onclick="setFilter('all')">全部 <span class="fcnt" id="cnt-all">0</span></button>
            <button class="fpill" data-f="pending" onclick="setFilter('pending')">待处理 <span class="fcnt" id="cnt-pending">0</span></button>
            <button class="fpill" data-f="applied" onclick="setFilter('applied')">已应用 <span class="fcnt" id="cnt-applied">0</span></button>
            <button class="fpill" data-f="rejected" onclick="setFilter('rejected')">已驳回 <span class="fcnt" id="cnt-rejected">0</span></button>
          </div>
          <div class="queue-actions">
            <button class="mini-tool-btn" title="导出 Markdown 修改日志" onclick="exportMarkdownLog()">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
              导出 MD
            </button>
            <button class="mini-tool-btn danger" title="清理所有已应用/已驳回条目" onclick="clearResolved()">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
              清已办
            </button>
            <button class="icon-btn" id="btn-refresh-q" title="手动同步队列" onclick="triggerRefreshQueue()" aria-label="手动刷新">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/></svg>
            </button>
          </div>
        </div>

        <div class="search-row">
          <div class="search-wrap" id="search-wrap">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
            <input class="search-input" id="sug-search" placeholder="快速检索建议编号、位号、网络或关键词…" oninput="onSearchInput()"/>
            <kbd class="search-kbd">/</kbd>
            <button type="button" class="search-clear" onclick="clearSearch()" title="清除检索 (Esc)" aria-label="清除检索">×</button>
          </div>
        </div>

        <div class="sug-list" id="sug-list"></div>
        <button class="btn load-more-btn" id="btn-more" onclick="loadMore()">加载更多历史记录</button>
      </section>
    </div>
  </main>

  <div class="toast" id="toast" role="status" aria-live="polite"></div>

<script>
(() => {{
  const STATUS_LABEL = {{ pending: '待处理', applied: '已应用', rejected: '已驳回' }};
  const VALID_ST = new Set(['pending', 'applied', 'rejected']);
  const VALID_SC = new Set(['sch', 'pcb', 'eco', 'bom']);
  const THEMES = [
    {{ id: 'obsidian', name: '深邃电路' }},
    {{ id: 'enig', name: '焊盘黑金' }},
    {{ id: 'violet', name: '极光紫晶' }},
    {{ id: 'copper', name: '铜箔琥珀' }},
    {{ id: 'titanium', name: '钛金岩灰' }},
    {{ id: 'light', name: '净白图纸' }},
  ];
  const SCOPE_NAME = {{ sch: '原理图 SCH', pcb: 'PCB 布线', eco: '锁约束 ECO', bom: 'BOM 换料' }};
  const SCOPE_WM_SVG = {{
    sch: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    pcb: '<rect x="5" y="5" width="14" height="14" rx="2"/><circle cx="9.5" cy="9.5" r="1.4"/><circle cx="14.5" cy="14.5" r="1.4"/><path d="M11 9.5h3.5v3.5M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/>',
    eco: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/><circle cx="12" cy="16" r="1.3"/>',
    bom: '<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/>',
  }};
  const PRIO_NAME = {{ normal: '普通', high: 'P1 高优', urgent: 'P0 紧急' }};
  const SCOPE_COLOR = {{
    sch: 'var(--accent)',
    pcb: 'var(--purple)',
    eco: 'var(--warn)',
    bom: 'var(--ok)',
  }};
  const SCOPE_BORDER = {{
    sch: 'rgba(56, 189, 248, 0.48)',
    pcb: 'rgba(216, 180, 254, 0.48)',
    eco: 'rgba(252, 211, 77, 0.50)',
    bom: 'rgba(74, 222, 128, 0.48)',
  }};
  const SCOPE_GLOW = {{
    sch: 'rgba(56, 189, 248, 0.12)',
    pcb: 'rgba(216, 180, 254, 0.12)',
    eco: 'rgba(252, 211, 77, 0.12)',
    bom: 'rgba(74, 222, 128, 0.12)',
  }};

  const state = {{
    themeIdx: 0,
    fontMode: 'normal',
    scope: 'sch',
    priority: 'normal',
    filter: 'all',
    search: '',
    rev: -1,
    etag: '',
    items: [],
    itemById: new Map(),
    cardMap: new Map(),
    counts: {{pending: 0, applied: 0, rejected: 0}},
    searchText: new WeakMap(),
    view: null,
    dirty: new Set(),
    framePending: false,
    received: false,
    newestId: null,
    request: null,
    generation: 0,
    gapRev: -1,
    renderLimit: 50,
    lastDomOps: 0,
    sse: null,
    pollTimer: null,
    pollDelayMs: 2500,
    urlDebounce: null,
    refreshingEda: false,
    consoleOpen: false,
    liveContext: {{ project: 'unknown', sheets: 0, pcbComps: 0, pcbPours: 0, ratlines: null }},
  }};

  const $ = (id) => document.getElementById(id);

  function escHtml(str) {{
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }}

  function withTimeout(promise, ms) {{
    let timer;
    return Promise.race([
      promise,
      new Promise((_, reject) => {{ timer = setTimeout(() => reject(new Error('IPC timeout')), ms); }}),
    ]).finally(() => clearTimeout(timer));
  }}

  let toastTimer = null;
  function showToast(msg) {{
    const el = $('toast');
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), 2200);
  }}

  function setLog(msg, autoOpen = false) {{
    $('eda-log').textContent = msg;
    $('console-summary').textContent = msg.split('\\n')[0].slice(0, 54);
    if (autoOpen && !state.consoleOpen) toggleConsole(true);
  }}

  function toggleConsole(forceOpen) {{
    state.consoleOpen = typeof forceOpen === 'boolean' ? forceOpen : !state.consoleOpen;
    const dr = $('console-drawer');
    if (dr) dr.classList.toggle('open', state.consoleOpen);
    const first = $('eda-log').textContent.split('\\n')[0].slice(0, 54);
    $('console-summary').textContent = first;
    const lbl = $('console-btn-lbl');
    if (lbl) lbl.textContent = state.consoleOpen ? '收起日志 ▴' : '展开日志 ▾';
  }}

  function copyConsoleLog() {{
    const txt = $('eda-log').textContent || '';
    if (navigator.clipboard && navigator.clipboard.writeText) {{
      navigator.clipboard.writeText(txt).then(() => showToast('已复制终端日志')).catch(() => showToast('复制失败'));
    }} else {{
      showToast('已就绪');
    }}
  }}

  function resetBridgeUrl() {{
    $('bridge-url').value = '{safe_url}';
    reconnectBridge();
    showToast('已恢复默认桥接地址');
  }}

  function applyFontMode(mode) {{
    state.fontMode = mode === 'large' ? 'large' : 'normal';
    document.documentElement.setAttribute('data-font', state.fontMode);
    $('font-label').textContent = state.fontMode === 'large' ? '大字' : '标准';
    const fb = $('btn-font');
    if (fb) fb.classList.toggle('is-large', state.fontMode === 'large');
    try {{ localStorage.setItem('eda_wb_font', state.fontMode); }} catch (_) {{}}
  }}

  function toggleFontSize() {{
    applyFontMode(state.fontMode === 'normal' ? 'large' : 'normal');
    showToast(state.fontMode === 'large' ? '已切换为高清大字模式' : '已切换为标准字号');
  }}

  function applyThemeById(themeId) {{
    const idx = THEMES.findIndex(t => t.id === themeId);
    state.themeIdx = idx >= 0 ? idx : 0;
    const t = THEMES[state.themeIdx];
    const root = document.documentElement;
    root.classList.add('theme-instant');
    root.setAttribute('data-theme', t.id);
    void root.offsetWidth;
    requestAnimationFrame(() => root.classList.remove('theme-instant'));
    $('theme-label').textContent = t.name;
    document.querySelectorAll('.tsw').forEach(b => b.classList.toggle('active', b.dataset.t === t.id));
    try {{ localStorage.setItem('eda_wb_theme', t.id); }} catch (_) {{}}
  }}

  function pickTheme(themeId) {{
    applyThemeById(themeId);
    showToast(`已切换主题：${{THEMES[state.themeIdx].name}}`);
  }}

  function cycleTheme() {{
    state.themeIdx = (state.themeIdx + 1) % THEMES.length;
    applyThemeById(THEMES[state.themeIdx].id);
    showToast(`已切换主题：${{THEMES[state.themeIdx].name}}`);
  }}

  function toggleSettings() {{
    const open = $('settings-drawer').classList.toggle('open');
    const sb = $('btn-settings');
    if (sb) sb.classList.toggle('active', open);
  }}

  function updateEditorContext() {{
    const sp = $('editor-scope-pill');
    const pp = $('editor-prio-pill');
    const wm = $('editor-watermark');
    if (sp) sp.textContent = SCOPE_NAME[state.scope] || '原理图 SCH';
    if (wm) wm.innerHTML = SCOPE_WM_SVG[state.scope] || SCOPE_WM_SVG.sch;
    if (pp) {{
      pp.textContent = PRIO_NAME[state.priority] || '普通';
      pp.className = 'ctx-pill prio' + (state.priority === 'urgent' ? ' urgent' : (state.priority === 'high' ? ' high' : ''));
    }}
  }}

  function selectScope(sc) {{
    state.scope = VALID_SC.has(sc) ? sc : 'sch';
    document.querySelectorAll('.seg-btn').forEach(b => b.classList.toggle('active', b.dataset.scope === state.scope));
    document.querySelectorAll('.chip[data-chip-scope]').forEach(c => c.classList.toggle('scope-match', c.dataset.chipScope === state.scope));
    $('composer-card').style.setProperty('--scope-c', SCOPE_COLOR[state.scope] || 'var(--accent)');
    $('composer-card').style.setProperty('--scope-border', SCOPE_BORDER[state.scope] || 'var(--border)');
    $('composer-card').style.setProperty('--scope-glow', SCOPE_GLOW[state.scope] || 'transparent');
    updateEditorContext();
    saveDraft();
  }}

  function selectPriority(pr) {{
    state.priority = ['normal', 'high', 'urgent'].includes(pr) ? pr : 'normal';
    document.querySelectorAll('.prio-btn').forEach(b => b.classList.toggle('active', b.dataset.prio === state.priority));
    updateEditorContext();
    saveDraft();
  }}

  function clearDraft() {{
    $('sug-target').value = '';
    $('sug-text').value = '';
    onTextInput();
    $('sug-text').focus();
    showToast('已清空当前草稿');
  }}

  function saveDraft() {{
    try {{
      localStorage.setItem('eda_wb_draft', JSON.stringify({{
        scope: state.scope,
        priority: state.priority,
        target: $('sug-target').value,
        text: $('sug-text').value,
      }}));
    }} catch (_) {{}}
  }}

  function onTextInput() {{
    updateCharCount();
    saveDraft();
  }}

  function applyQuick(sc, target, text) {{
    selectScope(sc);
    if (target) $('sug-target').value = target;
    $('sug-text').value = text;
    onTextInput();
    const sh = $('editor-shell');
    if (sh) {{
      sh.classList.remove('flash');
      void sh.offsetWidth;
      sh.classList.add('flash');
    }}
    $('sug-text').focus();
  }}

  function reuseCard(id) {{
    const s = state.itemById.get(id);
    if (!s) return;
    selectScope(s.scope || 'sch');
    selectPriority(s.priority || 'normal');
    $('sug-target').value = s.target || '';
    $('sug-text').value = s.text || '';
    onTextInput();
    $('sug-text').focus();
    showToast(`已载入 ${{s.id}} 到编辑区`);
  }}

  async function deleteCard(id) {{
    try {{
      const resp = await fetch(bridgeUrl() + '/api/delete', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ id }}),
      }});
      const data = await resp.json();
      if (resp.ok && data.ok) {{
        showToast(`已移除 ${{id}}`);
        if (!state.sse || state.sse.readyState !== 1) await fetchSuggestions(true);
      }} else {{
        showToast('移除失败: ' + (data.error || resp.status));
      }}
    }} catch (_) {{
      showToast('桥接服务离线，无法移除');
    }}
  }}

  async function clearResolved() {{
    const doneCnt = state.counts.applied + state.counts.rejected;
    if (!doneCnt) {{ showToast('当前没有已办条目可清理'); return; }}
    try {{
      const resp = await fetch(bridgeUrl() + '/api/clear', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ status: 'resolved' }}),
      }});
      const data = await resp.json();
      if (resp.ok && data.ok) {{
        showToast(`已清理 ${{data.removed ?? doneCnt}} 条已办记录`);
        if (!state.sse || state.sse.readyState !== 1) await fetchSuggestions(true);
      }}
    }} catch (_) {{
      showToast('桥接服务离线，清理失败');
    }}
  }}

  function exportMarkdownLog() {{
    if (!state.items.length) {{ showToast('队列为空，无需导出'); return; }}
    const lines = [
      `# AI 硬件工作台修改记录 (${{state.liveContext.project}})`,
      '',
      `- 导出时间: ${{new Date().toISOString()}}`,
      `- 总条目: ${{state.items.length}} | 原理图页: ${{state.liveContext.sheets}} | PCB器件: ${{state.liveContext.pcbComps}} | 铺铜: ${{state.liveContext.pcbPours}}`,
      '',
      '| ID | 范围 | 优先级 | 目标 | 状态 | 修改建议 | Agent 回执 |',
      '| :--- | :--- | :--- | :--- | :--- | :--- | :--- |',
    ];
    const clean = (v) => String(v || '').replace(/\\|/g, '\\\\|').replace(/\\r?\\n/g, ' ');
    for (const s of state.items) {{
      lines.push(`| ${{clean(s.id)}} | ${{clean((s.scope || '').toUpperCase())}} | ${{clean(s.priority || 'normal')}} | ${{clean(s.target)}} | ${{clean(s.status)}} | ${{clean(s.text)}} | ${{clean(s.reply)}} |`);
    }}
    const blob = new Blob([lines.join('\\n') + '\\n'], {{ type: 'text/markdown;charset=utf-8' }});
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'eda_workbench_log.md';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    showToast(`已导出 ${{state.items.length}} 条记录为 Markdown`);
  }}

  function updateCharCount() {{
    const len = $('sug-text').value.trim().length;
    const tgtLen = ($('sug-target').value || '').trim().length;
    const el = $('char-count');
    el.textContent = len + ' 字';
    el.classList.toggle('active', len > 0);
    const submitBtn = $('btn-submit');
    if (submitBtn) submitBtn.classList.toggle('ready', len > 0);
    const clrBtn = $('btn-clear-draft');
    if (clrBtn) clrBtn.classList.toggle('has-content', len > 0 || tgtLen > 0);
    const ep = $('editor-progress');
    if (ep) ep.style.width = len > 0 ? Math.min(100, Math.max(8, Math.round((len / 120) * 100))) + '%' : '0%';
  }}

  function setKpiVal(id, valStr) {{
    const el = $(id);
    if (!el) return;
    const changed = el.textContent !== valStr;
    if (!changed) return;
    el.textContent = valStr;
    el.classList.toggle('is-dash', valStr === '-');
    if (valStr !== '-') {{
      el.classList.remove('bump');
      el.classList.add('bump');
      el.onanimationend = () => el.classList.remove('bump');
    }}
  }}

  function onComposerKeydown(e) {{
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {{
      e.preventDefault();
      submitSuggestion();
    }}
  }}

  function onSearchInput() {{
    const query = $('sug-search').value.trim().toLowerCase();
    if (state.search === query) return;
    state.search = query;
    $('search-wrap')?.classList.toggle('has-val', query.length > 0);
    resetView();
  }}

  function clearSearch() {{
    $('sug-search').value = '';
    onSearchInput();
    $('sug-search').focus();
  }}

  function copyCardText(id) {{
    const s = state.itemById.get(id);
    if (!s) return;
    const txt = `[${{s.id}}][${{(s.scope || '').toUpperCase()}}]${{s.target ? ' ' + s.target : ''}}: ${{s.text}}${{s.reply ? ' | 回执: ' + s.reply : ''}}`;
    if (navigator.clipboard && navigator.clipboard.writeText) {{
      navigator.clipboard.writeText(txt).then(() => showToast(`已复制 ${{s.id}}`)).catch(() => showToast('复制失败'));
    }} else {{
      showToast(s.id);
    }}
  }}

  function bridgeUrl() {{
    return ($('bridge-url').value || '').trim().replace(/\\/+$/, '');
  }}

  function setBridgeBadge(ok, label, latMs) {{
    const pill = $('bridge-status');
    pill.className = 'status-pill ' + (ok ? 'ok' : 'warn');
    $('bridge-label').textContent = label;
    $('bridge-lat').textContent = typeof latMs === 'number' ? `${{Math.max(1, Math.round(latMs))}}ms` : '';
  }}

  function getEda() {{
    try {{ return window.eda || (window.parent && window.parent.eda) || null; }} catch (_) {{ return null; }}
  }}

  function spinBtn(id) {{
    const el = $(id);
    if (!el) return;
    el.classList.remove('is-spinning');
    void el.offsetWidth;
    el.classList.add('is-spinning');
  }}

  function triggerRefreshQueue() {{
    spinBtn('btn-refresh-q');
    fetchSuggestions(true);
  }}

  async function refreshEdaContext(userTriggered = false) {{
    if (state.refreshingEda) return;
    if (userTriggered) spinBtn('btn-sync');
    state.refreshingEda = true;
    const t0 = performance.now();
    const api = getEda();
    try {{
      if (!api) {{
        $('proj-name').textContent = '独立浏览器预览';
        $('eda-mode').textContent = '导入 .eext 后自动直连';
        setKpiVal('kpi-sheets', '-');
        setKpiVal('kpi-comps', '-');
        setKpiVal('kpi-pours', '-');
        setKpiVal('kpi-ratlines', '-');
        if (userTriggered) showToast('当前为浏览器预览；导入嘉立创 .eext 后自动直连');
        return;
      }}
      const [pRes, shRes, pcRes, prRes, rlRes] = await Promise.allSettled([
        api.dmt_Project?.getCurrentProjectInfo ? withTimeout(api.dmt_Project.getCurrentProjectInfo(), 3500) : Promise.resolve(null),
        api.dmt_Schematic?.getAllSchematicPagesInfo ? withTimeout(api.dmt_Schematic.getAllSchematicPagesInfo(), 3500) : Promise.resolve([]),
        api.pcb_PrimitiveComponent?.getAll ? withTimeout(api.pcb_PrimitiveComponent.getAll(), 3500) : Promise.resolve([]),
        api.pcb_PrimitivePour?.getAll ? withTimeout(api.pcb_PrimitivePour.getAll(), 3500) : Promise.resolve([]),
        api.pcb_Drc?.getRatlines ? withTimeout(api.pcb_Drc.getRatlines(), 3500) : Promise.resolve(null),
      ]);
      const p = pRes.status === 'fulfilled' ? pRes.value : null;
      const sh = (shRes.status === 'fulfilled' && Array.isArray(shRes.value)) ? shRes.value : [];
      const pc = (pcRes.status === 'fulfilled' && Array.isArray(pcRes.value)) ? pcRes.value : [];
      const pr = (prRes.status === 'fulfilled' && Array.isArray(prRes.value)) ? prRes.value : [];
      const rat = (rlRes.status === 'fulfilled' && Array.isArray(rlRes.value)) ? rlRes.value.length : null;
      const dt = Math.round(performance.now() - t0);
      state.liveContext = {{
        project: p?.friendlyName || p?.name || 'ActiveProject',
        sheets: sh.length,
        pcbComps: pc.length,
        pcbPours: pr.length,
        ratlines: rat,
      }};
      $('proj-name').textContent = state.liveContext.project;
      $('eda-mode').textContent = `In-EDA 直连 · ${{dt}}ms`;
      setKpiVal('kpi-sheets', String(state.liveContext.sheets));
      setKpiVal('kpi-comps', String(state.liveContext.pcbComps));
      setKpiVal('kpi-pours', String(state.liveContext.pcbPours));
      setKpiVal('kpi-ratlines', rat === null ? '-' : String(rat));
      $('kpi-rat-card').style.setProperty('--kpi-c', rat && rat > 0 ? 'var(--fail)' : 'var(--ok)');
      setLog(`[OK ${{dt}}ms] 同步工程 "${{state.liveContext.project}}" | 原理图=${{sh.length}} | 器件=${{pc.length}} | 铺铜=${{pr.length}} | 飞线=${{rat ?? 'N/A'}}`);
      if (userTriggered) showToast(`工程状态已同步 (${{dt}}ms)`);
    }} catch (err) {{
      setLog('[WARN] 读取上下文失败: ' + String(err), true);
    }} finally {{
      state.refreshingEda = false;
    }}
  }}

  async function runInEdaDrc() {{
    const api = getEda();
    if (!api || !api.pcb_Drc?.checkDetailed) {{
      setLog('[INFO] 请在嘉立创 EDA 专业版 PCB 窗口中运行快速 DRC。', true);
      showToast('需在嘉立创 PCB 窗口中使用');
      return;
    }}
    const t0 = performance.now();
    try {{
      const det = await api.pcb_Drc.checkDetailed();
      const dt = Math.round(performance.now() - t0);
      const errs = det?.errorCount ?? 0;
      const warns = det?.warningCount ?? 0;
      setLog(`[DRC ${{dt}}ms] total=${{det?.totalCount ?? 0}} | errors=${{errs}} | warnings=${{warns}}`, true);
      showToast(errs === 0 ? `DRC PASS (${{dt}}ms)` : `DRC 发现 ${{errs}} 个错误`);
    }} catch (e) {{
      setLog('[ERR] DRC 调用异常: ' + String(e), true);
    }}
  }}

  async function rebuildInEdaPour() {{
    const api = getEda();
    if (!api || !api.pcb_PrimitivePour?.rebuildAllCopperRegions) {{
      setLog('[INFO] 请在嘉立创 EDA 专业版 PCB 窗口中重建铺铜。', true);
      showToast('需在嘉立创 PCB 窗口中使用');
      return;
    }}
    const t0 = performance.now();
    try {{
      await api.pcb_PrimitivePour.rebuildAllCopperRegions();
      const dt = Math.round(performance.now() - t0);
      setLog(`[OK ${{dt}}ms] 已触发全板真实铺铜重建 (rebuildAllCopperRegions)`, true);
      showToast(`铺铜重建完成 (${{dt}}ms)`);
      refreshEdaContext(false);
    }} catch (e) {{
      setLog('[ERR] 铺铜重建异常: ' + String(e), true);
    }}
  }}

  function fmtTime(iso) {{
    if (!iso) return '';
    try {{
      const d = new Date(iso);
      const pad = (n) => String(n).padStart(2, '0');
      return `${{pad(d.getHours())}}:${{pad(d.getMinutes())}}:${{pad(d.getSeconds())}}`;
    }} catch (_) {{ return String(iso); }}
  }}

  function renderTargetChips(rawTarget) {{
    const parts = String(rawTarget || '').split(/[,，;；]+/).map(x => x.trim()).filter(Boolean);
    if (!parts.length) return '';
    const shown = parts.slice(0, 4).map(p => `<span class="badge tgt">${{escHtml(p)}}</span>`).join('');
    const extra = parts.length > 4 ? `<span class="badge tgt">+${{parts.length - 4}}</span>` : '';
    return shown + extra;
  }}

  function renderCardInner(s) {{
    const st = VALID_ST.has(s.status) ? s.status : 'pending';
    const sc = VALID_SC.has(s.scope) ? s.scope : 'sch';
    const pr = s.priority === 'urgent' ? 'urgent' : (s.priority === 'high' ? 'high' : 'normal');
    const safeId = escHtml(s.id);
    const prioBadge = pr === 'urgent'
      ? '<span class="badge p-urgent">P0 紧急</span>'
      : (pr === 'high' ? '<span class="badge p-high">P1 高优</span>' : '');
    return `
      <div class="sug-head">
        <div class="sug-tags">
          <span class="badge id">${{safeId}}</span>
          <span class="badge ${{sc}}">${{escHtml(sc.toUpperCase())}}</span>
          ${{prioBadge}}
          ${{renderTargetChips(s.target)}}
        </div>
        <div class="sug-head-r">
          <button class="copy-mini" onclick="reuseCard(this.closest('.sug-item').dataset.id)" title="载入到编辑区继续修改"><svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/></svg>复用</button>
          <button class="copy-mini" onclick="copyCardText(this.closest('.sug-item').dataset.id)" title="复制条目内容"><svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>复制</button>
          <button class="copy-mini del" onclick="deleteCard(this.closest('.sug-item').dataset.id)" title="${{st === 'pending' ? '撤回该建议' : '删除记录'}}"><svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>${{st === 'pending' ? '撤回' : '删除'}}</button>
          <span class="st-chip ${{st}}">${{STATUS_LABEL[st] || escHtml(st)}}</span>
        </div>
      </div>
      <div class="sug-body">${{escHtml(s.text)}}</div>
      <div class="sug-foot">
        <div class="sug-time">
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
          <span>${{escHtml(fmtTime(s.created_at))}}${{s.resolved_at ? ' → ' + escHtml(fmtTime(s.resolved_at)) : ''}}</span>
        </div>
        <span class="sug-meta-tag">${{st === 'applied' ? 'AGENT APPLIED' : (st === 'rejected' ? 'AGENT REJECTED' : 'SSE LIVE QUEUE')}}</span>
      </div>
      ${{s.reply ? `<div class="sug-reply"><span class="reply-ico">${{st === 'rejected' ? '!' : '✓'}}</span><span><b>Agent 回执：</b>${{escHtml(s.reply)}}</span></div>` : ''}}
    `;
  }}

  function cardClassName(s, animate = false) {{
    const st = VALID_ST.has(s.status) ? s.status : 'pending';
    const pr = s.priority === 'urgent' ? ' prio-urgent' : (s.priority === 'high' ? ' prio-high' : '');
    return `sug-item ${{st}}${{pr}}${{animate ? ' enter' : ''}}`;
  }}

  function buildCardNode(s, animate = false) {{
    const st = VALID_ST.has(s.status) ? s.status : 'pending';
    const card = document.createElement('div');
    card.className = cardClassName(s, animate);
    card.dataset.id = String(s.id);
    card.dataset.status = st;
    card.innerHTML = renderCardInner(s);
    return card;
  }}

  function setText(id, text) {{
    const node = $(id);
    if (node.textContent !== text) node.textContent = text;
  }}

  function updateCounters(domOps) {{
    const {{pending: cPend, applied: cApp, rejected: cRej}} = state.counts;
    const total = state.items.length;
    const pct = total ? Math.round((cApp / total) * 100) : 0;
    setText('cnt-all', String(total));
    setText('cnt-pending', String(cPend));
    setText('cnt-applied', String(cApp));
    setText('cnt-rejected', String(cRej));
    setKpiVal('kpi-pending', String(cPend));
    $('kpi-pending').style.color = cPend > 0 ? 'var(--warn)' : 'var(--text)';
    setText('prog-text', `${{cApp}} / ${{total}}`);
    setText('prog-pct', `${{pct}}%`);
    $('prog-fill').style.width = `${{pct}}%`;
    const ring = $('prog-ring-fg');
    if (ring) {{
      const circ = 94.25;
      ring.style.strokeDashoffset = String((circ * (1 - pct / 100)).toFixed(2));
      ring.style.stroke = pct === 100 && total > 0 ? 'var(--ok)' : 'url(#progGrad)';
    }}
    state.lastDomOps = domOps;
    setText('rev-badge', `rev ${{Math.max(0, state.rev)}} · DOM Δ${{domOps}}`);
    const rb = $('rev-badge');
    if (domOps > 0) {{
      rb.classList.add('delta-flash');
      clearTimeout(state.deltaFlashTimer);
      state.deltaFlashTimer = setTimeout(() => rb.classList.remove('delta-flash'), 650);
    }}
  }}

  function matchesFilter(it) {{
    if (state.filter !== 'all' && it.status !== state.filter) return false;
    if (!state.search) return true;
    let text = state.searchText.get(it);
    if (text === undefined) {{
      text = [it.id, it.target, it.text, it.reply].join('\\n').toLowerCase();
      state.searchText.set(it, text);
    }}
    return text.includes(state.search);
  }}

  function syncEmptyAndMore(container, matchedTotal, visibleCount) {{
    const emptyEl = container.querySelector('.empty-state');
    if (matchedTotal === 0) {{
      const filtered = !!state.search || state.filter !== 'all';
      if (!emptyEl || emptyEl.dataset.filtered !== String(filtered)) {{
        if (emptyEl) emptyEl.remove();
        const d = document.createElement('div');
        d.className = 'empty-state';
        d.dataset.filtered = String(filtered);
        d.innerHTML = `
          <span class="empty-coord tl" aria-hidden="true">ORIGIN · 0,0</span>
          <span class="empty-coord br" aria-hidden="true">JLCEDA · READY</span>
          <div class="empty-kicker"><span class="kicker-dot"></span>SCH · PCB · ECO · BOM · SSE Δ-SYNC</div>
          <div class="empty-ico-wrap">
            <svg class="empty-traces" viewBox="0 0 176 102" fill="none" aria-hidden="true">
              <path d="M8 32h38l10 10M8 70h38l10-10M168 32h-38l-10 10M168 70h-38l-10-10M88 6v14M88 82v14" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" opacity=".55"/>
              <path class="trace-pulse" d="M8 32h38l10 10M8 70h38l10-10M168 32h-38l-10 10M168 70h-38l-10-10" stroke="var(--accent-2)" stroke-width="1.8" stroke-linecap="round"/>
              <circle cx="8" cy="32" r="2.5" fill="currentColor"/><circle cx="8" cy="70" r="2.5" fill="currentColor"/>
              <circle cx="168" cy="32" r="2.5" fill="currentColor"/><circle cx="168" cy="70" r="2.5" fill="currentColor"/>
              <circle cx="88" cy="6" r="2.2" fill="var(--accent-2)"/><circle cx="88" cy="96" r="2.2" fill="var(--accent-2)"/>
            </svg>
            <span class="empty-orbit" aria-hidden="true"></span>
            <svg class="empty-reticle" viewBox="0 0 88 88" fill="none" aria-hidden="true">
              <circle cx="44" cy="44" r="41" stroke="currentColor" stroke-width="1" stroke-dasharray="4 6"/>
              <path d="M44 1v6M44 81v6M1 44h6M81 44h6" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>
            </svg>
            <span class="empty-halo" aria-hidden="true"></span>
            <div class="empty-ico" onclick="focusComposer()" title="点击开始输入硬件修改指令">
              <svg width="30" height="30" viewBox="0 0 24 24" fill="none">
                <rect x="6" y="6" width="12" height="12" rx="2.5" stroke="currentColor" stroke-width="1.8"/>
                <circle class="pin1-led" cx="9.2" cy="9.2" r="1.3" fill="currentColor"/>
                <path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4" stroke="#fde047" stroke-width="1.75" stroke-linecap="round"/>
              </svg>
            </div>
          </div>
          <div class="empty-title">${{filtered ? '没有符合当前条件的建议' : '等待您的第一条硬件修改指令'}}</div>
          <span class="empty-divider" aria-hidden="true"></span>
          <div style="font-size:12.5px;color:var(--muted);max-width:390px">${{filtered ? '试试清空搜索或切换到全部状态。' : '在左侧提交修改建议。处理后，回执会自动出现在这里。'}}</div>
          <div class="empty-steps">
            <button type="button" class="estep actionable" onclick="focusComposer()"><span class="estep-num">1</span>选择范围 / 模板</button>
            <span class="estep-arrow" aria-hidden="true"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polyline points="9 18 15 12 9 6"/></svg></span>
            <span class="estep"><span class="estep-num">2</span>写入本地队列</span>
            <span class="estep-arrow" aria-hidden="true"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polyline points="9 18 15 12 9 6"/></svg></span>
            <span class="estep"><span class="estep-num">3</span>接收回执 / 导出日志</span>
          </div>
          <div class="empty-starters">
            <button type="button" class="estart-btn" style="--st-c:var(--purple)" onclick="applyQuick('pcb','USB_DP, USB_DM','执行障碍感知关键线预布与多波峰 45° 差分等长调谐并补打 GND 回流过孔')">
              <svg width="12.5" height="12.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
              试填：PCB 差分等长
            </button>
            <button type="button" class="estart-btn" style="--st-c:var(--accent)" onclick="applyQuick('pcb','In1_GND, In2_PWR','构建 4L 分割电源平面真实铺铜、执行 RF 天线净空裁切并校验铜箔审计')">
              <svg width="12.5" height="12.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
              试填：4L 分割铺铜
            </button>
            <button type="button" class="estart-btn" style="--st-c:var(--ok)" onclick="applyQuick('bom','U1, U2','核查缺货器件并按封装与引脚兼容性自动替换为立创现货')">
              <svg width="12.5" height="12.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
              试填：BOM 现货换料
            </button>
          </div>
          <div class="empty-specs" aria-hidden="true">
            <span class="espec"><i style="background:var(--ok)"></i>TCP_NODELAY</span>
            <span class="espec"><i style="background:var(--accent)"></i>SSE Δ 增量推送</span>
            <span class="espec"><i style="background:var(--purple)"></i>按帧增量渲染</span>
          </div>
        `;
        container.appendChild(d);
      }}
    }} else if (emptyEl) {{
      emptyEl.remove();
    }}
    const remaining = Math.max(0, matchedTotal - visibleCount);
    const moreBtn = $('btn-more');
    if (remaining > 0) {{
      moreBtn.style.display = 'block';
      moreBtn.textContent = `加载更多历史记录（剩余 ${{remaining}} 条）`;
    }} else {{
      moreBtn.style.display = 'none';
    }}
  }}

  function resetView() {{
    state.renderLimit = 50;
    state.view = null;
    $('sug-list').scrollTop = 0;
    scheduleQueueRender();
  }}

  function scheduleQueueRender() {{
    if (state.framePending) return;
    state.framePending = true;
    requestAnimationFrame(renderQueue);
  }}

  function renderQueue() {{
    state.framePending = false;
    if (state.received) {{
      state.received = false;
      const bi = $('brand-icon');
      if (bi) {{
        bi.classList.add('rx-pulse');
        clearTimeout(state.rxPulseTimer);
        state.rxPulseTimer = setTimeout(() => bi.classList.remove('rx-pulse'), 420);
      }}
    }}
    const container = $('sug-list');
    // Only materialize a separate result set when a filter is active.
    const filtered = state.search || state.filter !== 'all';
    if (filtered && !state.view) state.view = state.items.filter(matchesFilter);
    const rows = filtered ? state.view : state.items;
    const visible = rows.slice(-state.renderLimit).reverse();
    const keep = new Set(visible.map(it => it.id));
    let ops = 0;
    for (const [id, card] of state.cardMap) {{
      if (keep.has(id)) continue;
      card.remove();
      state.cardMap.delete(id);
      ops++;
    }}
    let cursor = container.firstChild;
    for (const it of visible) {{
      let card = state.cardMap.get(it.id);
      if (!card) {{
        card = buildCardNode(it, it.id === state.newestId);
        state.cardMap.set(it.id, card);
      }} else if (state.dirty.has(it.id)) {{
        const st = VALID_ST.has(it.status) ? it.status : 'pending';
        card.className = cardClassName(it, false);
        card.dataset.status = st;
        card.innerHTML = renderCardInner(it);
        ops++;
      }}
      if (card !== cursor) {{
        container.insertBefore(card, cursor);
        ops++;
      }}
      cursor = card.nextSibling;
    }}
    state.newestId = null;
    state.dirty.clear();
    syncEmptyAndMore(container, rows.length, visible.length);
    updateCounters(ops);
  }}

  function patchSingleDelta(s) {{
    if (!s || !s.id) return;
    const existing = state.itemById.get(s.id);
    if (existing) {{
      const matched = state.view && matchesFilter(existing);
      if (VALID_ST.has(existing.status)) state.counts[existing.status]--;
      Object.assign(existing, s);
      state.searchText.delete(existing);
      if (state.view && matched !== matchesFilter(existing)) state.view = null;
      if (state.cardMap.has(s.id)) state.dirty.add(s.id);
    }} else {{
      state.newestId = s.id;
      state.items.push(s);
      state.itemById.set(s.id, s);
      if (state.view && matchesFilter(s)) state.view.push(s);
    }}
    const status = (existing || s).status;
    if (VALID_ST.has(status)) state.counts[status]++;
    scheduleQueueRender();
  }}

  function setFilter(f) {{
    if (state.filter === f) return;
    state.filter = f;
    document.querySelectorAll('.fpill').forEach(p => p.classList.toggle('active', p.dataset.f === f));
    resetView();
  }}

  function loadMore() {{
    state.renderLimit += 50;
    scheduleQueueRender();
  }}

  function applySnapshot(data, latMs, viaLabel) {{
    if (!data || !data.ok) return;
    setBridgeBadge(true, viaLabel, latMs);
    if (data.unchanged || !Array.isArray(data.suggestions)) return;
    state.rev = typeof data.rev === 'number' ? data.rev : state.rev;
    state.items = data.suggestions;
    state.view = null;
    state.newestId = null;
    state.counts = {{pending: 0, applied: 0, rejected: 0}};
    const oldItems = state.itemById;
    state.itemById = new Map();
    for (const it of state.items) {{
      state.itemById.set(it.id, it);
      if (VALID_ST.has(it.status)) state.counts[it.status]++;
    }}
    for (const id of state.cardMap.keys()) {{
      const old = oldItems.get(id), next = state.itemById.get(id);
      if (next && (!old || ['status','text','reply','target','scope','priority','created_at','resolved_at']
          .some(key => old[key] !== next[key]))) state.dirty.add(id);
    }}
    scheduleQueueRender();
  }}

  function patchDeleteDelta(delId) {{
    const removed = state.itemById.get(delId);
    if (!removed) {{ scheduleQueueRender(); return; }}
    state.itemById.delete(delId);
    if (VALID_ST.has(removed.status)) state.counts[removed.status]--;
    const index = state.items.indexOf(removed);
    if (index >= 0) state.items.splice(index, 1);
    if (state.view && matchesFilter(removed)) state.view = null;
    state.dirty.delete(delId);
    scheduleQueueRender();
  }}

  function applyDelta(data) {{
    if (!data || !data.ok || (data.op !== 'delete' && !data.suggestion)) return;
    if (typeof data.rev === 'number' && data.rev <= state.rev) return;
    if (state.rev < 0 || data.prev_rev !== state.rev) {{
      state.gapRev = Math.max(state.gapRev, data.rev || 0);
      fetchSuggestions(true);
      return;
    }}
    state.rev = data.rev;
    if (state.rev >= state.gapRev) state.gapRev = -1;
    state.etag = '"rev-' + data.rev + '"';
    state.received = true;
    if (data.op === 'delete') patchDeleteDelta(data.id);
    else patchSingleDelta(data.suggestion);
  }}

  function cancelSnapshot() {{
    if (state.request) state.request.controller.abort();
    state.request = null;
    state.gapRev = -1;
  }}

  function fetchSuggestions(force = false) {{
    if (!force && document.visibilityState === 'hidden') return;
    if (state.request) return state.request.promise;
    const task = {{controller: new AbortController()}};
    state.request = task;
    task.promise = readSnapshot(task, force);
    return task.promise;
  }}

  async function readSnapshot(task, force) {{
    const t0 = performance.now();
    const startRev = state.rev;
    const timeout = setTimeout(() => task.controller.abort(), 10000);
    let retry = false;
    try {{
      const headers = {{}};
      if (!force && state.etag) headers['If-None-Match'] = state.etag;
      const qs = (!force && state.rev >= 0) ? '?since_rev=' + state.rev : '';
      const resp = await fetch(bridgeUrl() + '/api/suggestions' + qs, {{headers, signal: task.controller.signal}});
      if (task !== state.request) return;
      if (!resp.ok && resp.status !== 304) throw new Error('HTTP ' + resp.status);
      const data = resp.status === 304 ? null : await resp.json();
      if (task !== state.request) return;
      const dt = performance.now() - t0;
      state.pollDelayMs = 2500;
      if (!data || data.unchanged) {{
        setBridgeBadge(true, state.sse?.readyState === 1 ? 'SSE 实时' : '在线(缓存)', dt);
      }} else if (state.rev === startRev || data.rev > state.rev) {{
        state.etag = resp.headers.get('ETag') || '';
        applySnapshot(data, dt, state.sse?.readyState === 1 ? 'SSE 实时' : '轮询在线');
        if (force && state.gapRev < 0) showToast('队列已刷新');
      }}
      retry = state.gapRev > state.rev;
      if (!retry) state.gapRev = -1;
    }} catch (_) {{
      if (task !== state.request) return;
      setBridgeBadge(false, '桥接离线');
      state.pollDelayMs = Math.min(10000, Math.round(state.pollDelayMs * 1.6));
      retry = state.gapRev > state.rev;
    }} finally {{
      clearTimeout(timeout);
      if (task === state.request) {{
        state.request = null;
        if (retry) {{
          stopPolling();
          state.pollTimer = setTimeout(() => {{
            state.pollTimer = null;
            if (state.gapRev > state.rev) fetchSuggestions(true);
          }}, state.pollDelayMs);
        }}
      }}
    }}
  }}

  function stopPolling() {{
    if (state.pollTimer) {{ clearTimeout(state.pollTimer); state.pollTimer = null; }}
  }}

  function scheduleFallbackPoll() {{
    stopPolling();
    if (state.sse && state.sse.readyState === 1) return;
    const generation = state.generation;
    state.pollTimer = setTimeout(async () => {{
      state.pollTimer = null;
      await fetchSuggestions(false);
      if (generation === state.generation) scheduleFallbackPoll();
    }}, state.pollDelayMs);
  }}

  function connectSSE() {{
    if (state.sse) {{ try {{ state.sse.close(); }} catch (_) {{}} state.sse = null; }}
    if (typeof EventSource === 'undefined') {{
      fetchSuggestions(true);
      scheduleFallbackPoll();
      return;
    }}
    const t0 = performance.now();
    let firstEvent = true;
    try {{
      const es = new EventSource(bridgeUrl() + '/api/events');
      state.sse = es;
      es.addEventListener('queue', (ev) => {{
        if (state.sse !== es) return;
        try {{
          const data = JSON.parse(ev.data);
          cancelSnapshot();
          stopPolling();
          state.etag = typeof data.rev === 'number' ? `"rev-${{data.rev}}"` : '';
          const lat = firstEvent ? (performance.now() - t0) : undefined;
          firstEvent = false;
          applySnapshot(data, lat, 'SSE Δ实时');
        }} catch (_) {{}}
      }});
      es.addEventListener('delta', (ev) => {{
        if (state.sse !== es) return;
        try {{
          firstEvent = false;
          applyDelta(JSON.parse(ev.data));
        }} catch (_) {{}}
      }});
      es.onopen = () => {{
        if (state.sse !== es) return;
        stopPolling();
        if (firstEvent) setBridgeBadge(true, 'SSE Δ实时', performance.now() - t0);
      }};
      es.onerror = () => {{
        if (state.sse !== es) return;
        if (es.readyState === 2) state.sse = null;
        setBridgeBadge(false, '重连中');
        if (!state.pollTimer) scheduleFallbackPoll();
      }};
    }} catch (_) {{
      fetchSuggestions(true);
      scheduleFallbackPoll();
    }}
  }}

  function reconnectBridge() {{
    state.generation++;
    stopPolling();
    cancelSnapshot();
    state.rev = -1;
    state.etag = '';
    state.pollDelayMs = 2500;
    state.items = [];
    state.itemById.clear();
    state.counts = {{pending: 0, applied: 0, rejected: 0}};
    resetView();
    try {{ localStorage.setItem('eda_wb_url', bridgeUrl()); }} catch (_) {{}}
    connectSSE();
  }}

  function onBridgeUrlInput() {{
    clearTimeout(state.urlDebounce);
    state.urlDebounce = setTimeout(reconnectBridge, 450);
  }}

  async function submitSuggestion() {{
    const text = $('sug-text').value.trim();
    if (!text) {{ showToast('请先输入修改建议内容'); $('sug-text').focus(); return; }}
    const btn = $('btn-submit');
    if (btn.disabled) return;
    const generation = state.generation;
    btn.disabled = true;
    const t0 = performance.now();
    try {{
      const resp = await fetch(bridgeUrl() + '/api/suggestions', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{
          scope: state.scope,
          priority: state.priority,
          target: $('sug-target').value.trim(),
          text,
          context: state.liveContext,
        }}),
      }});
      const data = await resp.json();
      if (generation !== state.generation) return;
      if (resp.ok && data.ok) {{
        if ($('sug-text').value.trim() === text) $('sug-text').value = '';
        onTextInput();
        showToast(`已发送 ${{data.suggestion?.id || ''}} (${{Math.max(1, Math.round(performance.now() - t0))}}ms)`);
        if (!state.sse || state.sse.readyState !== 1) await fetchSuggestions(true);
      }} else {{
        showToast('提交失败: ' + (data.error || resp.status));
      }}
    }} catch (_) {{
      setLog('[ERR] 无法连接本地桥接服务，请运行: python scripts/eda_skill.py jlc-bridge serve', true);
      showToast('桥接服务离线，请检查本地终端');
    }} finally {{
      btn.disabled = false;
    }}
  }}

  function focusComposer() {{
    const el = $('sug-text');
    if (el) el.focus();
  }}

  window.pickTheme = pickTheme;
  window.cycleTheme = cycleTheme;
  window.focusComposer = focusComposer;
  window.toggleFontSize = toggleFontSize;
  window.toggleSettings = toggleSettings;
  window.toggleConsole = toggleConsole;
  window.copyConsoleLog = copyConsoleLog;
  window.resetBridgeUrl = resetBridgeUrl;
  window.selectScope = selectScope;
  window.selectPriority = selectPriority;
  window.clearDraft = clearDraft;
  window.clearSearch = clearSearch;
  window.saveDraft = saveDraft;
  window.onTextInput = onTextInput;
  window.applyQuick = applyQuick;
  window.reuseCard = reuseCard;
  window.deleteCard = deleteCard;
  window.clearResolved = clearResolved;
  window.exportMarkdownLog = exportMarkdownLog;
  window.updateCharCount = updateCharCount;
  window.onComposerKeydown = onComposerKeydown;
  window.onSearchInput = onSearchInput;
  window.copyCardText = copyCardText;
  window.setFilter = setFilter;
  window.loadMore = loadMore;
  window.refreshEdaContext = refreshEdaContext;
  window.runInEdaDrc = runInEdaDrc;
  window.rebuildInEdaPour = rebuildInEdaPour;
  window.submitSuggestion = submitSuggestion;
  window.fetchSuggestions = fetchSuggestions;
  window.triggerRefreshQueue = triggerRefreshQueue;
  window.reconnectBridge = reconnectBridge;
  window.onBridgeUrlInput = onBridgeUrlInput;

  document.addEventListener('keydown', (e) => {{
    const tag = (document.activeElement && document.activeElement.tagName) || '';
    if (e.key === '/' && tag !== 'INPUT' && tag !== 'TEXTAREA') {{
      e.preventDefault();
      $('sug-search').focus();
    }} else if (e.key === 'Escape') {{
      $('settings-drawer').classList.remove('open');
      const sb = $('btn-settings');
      if (sb) sb.classList.remove('active');
      if (document.activeElement === $('sug-search') && $('sug-search').value) {{
        $('sug-search').value = '';
        onSearchInput();
      }}
    }}
  }});

  document.addEventListener('visibilitychange', () => {{
    if (document.visibilityState === 'visible') {{
      if (!state.sse || state.sse.readyState !== 1) fetchSuggestions(false);
    }}
  }});

  let restoredDraft = false;
  try {{
    const savedTheme = localStorage.getItem('eda_wb_theme');
    if (savedTheme === 'dark') applyThemeById('obsidian');
    else if (savedTheme) applyThemeById(savedTheme);
    else applyThemeById('obsidian');
    const savedFont = localStorage.getItem('eda_wb_font');
    applyFontMode(savedFont === 'large' ? 'large' : 'normal');
    const savedUrl = localStorage.getItem('eda_wb_url');
    if (savedUrl && /^https?:\\/\\//i.test(savedUrl)) $('bridge-url').value = savedUrl;
    const rawDraft = localStorage.getItem('eda_wb_draft');
    if (rawDraft) {{
      const d = JSON.parse(rawDraft);
      if (d && typeof d === 'object') {{
        if (d.scope) selectScope(d.scope);
        if (d.priority) selectPriority(d.priority);
        if (typeof d.target === 'string') $('sug-target').value = d.target;
        if (typeof d.text === 'string') $('sug-text').value = d.text;
        onTextInput();
        restoredDraft = true;
      }}
    }}
  }} catch (_) {{}}

  if (!restoredDraft) {{ selectScope('sch'); selectPriority('normal'); }}
  refreshEdaContext(false);
  connectSSE();
}})();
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


def _encode_row(item: dict) -> bytes:
    return json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _write_rows(queue_path: Path, rows: list[bytes]) -> None:
    """Keep the v1 JSON schema and replace the file only after a complete write."""
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = queue_path.with_name(f".{queue_path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with tmp_path.open("wb") as out:
            out.write(b'{"schema":"jlc-workbench-suggestions-v1","suggestions":[\n')
            out.write(b",\n".join(rows))
            out.write(b"\n]}\n")
        os.replace(tmp_path, queue_path)
    finally:
        tmp_path.unlink(missing_ok=True)


def _save_queue(queue_path: Path, items: list[dict]) -> None:
    _write_rows(queue_path, [_encode_row(item) for item in items])


def _next_sug_id(items: list[dict]) -> str:
    max_num = 0
    for it in items:
        raw_id = str(it.get("id") or "").upper()
        if raw_id.startswith("SUG-") and raw_id[4:].isdigit():
            max_num = max(max_num, int(raw_id[4:]))
    return f"SUG-{max(max_num, len(items)) + 1}"


def add_suggestion(
    queue_path: Path,
    text: str,
    scope: str = "sch",
    target: str = "",
    context: dict | None = None,
    priority: str = "normal",
) -> dict:
    with _QUEUE_LOCK:
        items = _load_queue(queue_path)
        prio = priority if priority in ("normal", "high", "urgent") else "normal"
        entry = {
            "id": _next_sug_id(items),
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "scope": scope,
            "priority": prio,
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


class _QueueStore:
    """
    High-performance thread-safe in-memory queue cache:
      - O(1) ID lookup index (`_id_index`)
      - Stat-coalesced external CLI edit detection (`_stat_interval_s = 0.15`)
      - Reusable encoded rows for atomic writes, cached SSE frames and lazy gzip
      - Incremental SSE `event: delta` (~220 B) broadcasting + single lazy shared file-watcher thread
    """

    def __init__(self, queue_path: Path):
        self.queue_path = queue_path
        self._lock = threading.RLock()
        self._items: list[dict] = _load_queue(queue_path)
        self._id_index: dict[str, int] = {str(it.get("id", "")).upper(): i for i, it in enumerate(self._items)}
        self._sig: tuple[int, int] = self._stat_sig()
        self._last_stat_at: float = time.monotonic()
        self._rev: int = 1 if self._items else 0
        self._json_cache: dict[tuple[bool, int], tuple[int, bytes, bytes]] = {}
        self._rows: list[bytes] | None = None
        self._full_frame: bytes | None = None
        self._subscribers: set[queue.Queue[bytes]] = set()
        self._watcher_stop = threading.Event()
        self._watcher_thread: threading.Thread | None = None
        self._cache_hits: int = 0
        self._delta_pushes: int = 0
        self._started_at: float = time.time()

    def _stat_sig(self) -> tuple[int, int]:
        try:
            st = self.queue_path.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return (0, 0)

    def _rebuild_index_locked(self) -> None:
        self._id_index = {str(it.get("id", "")).upper(): i for i, it in enumerate(self._items)}

    def _publish_locked(self, op: str = "", entry: dict | None = None) -> None:
        prev_rev = self._rev
        self._rev += 1
        self._json_cache.clear()
        self._full_frame = None
        if self._subscribers:
            if op == "delete":
                payload = _encode_row({"ok": True, "op": op, "rev": self._rev, "prev_rev": prev_rev, "id": entry["id"]})
                self._delta_pushes += 1
                frame = b"event: delta\ndata: " + payload + b"\n\n"
            elif entry is None:
                frame = self._build_full_sse_frame_locked()
            else:
                self._delta_pushes += 1
                frame = self._build_delta_sse_frame_locked(op, prev_rev, entry)
            self._push_frame_locked(frame)

    def _single_edit_locked(self, items: list[dict]) -> int | None:
        """Recognize a CLI append or in-place update. Reordering and deletions need a snapshot."""
        size = len(self._items)
        if len(items) == size + 1:
            key = str(items[-1].get("id", "")).upper()
            if key and key not in self._id_index and items[:-1] == self._items:
                return size
        elif len(items) == size:
            changed = None
            for idx, (before, after) in enumerate(zip(self._items, items)):
                if before == after:
                    continue
                if (changed is not None or not after.get("id") or before.get("id") != after["id"]
                        or not before.keys() <= after.keys()):
                    return None
                changed = idx
            return changed
        return None

    def _sync_external_locked(self, force: bool = False) -> bool:
        """Detect out-of-band CLI edits while coalescing stat() syscalls under burst traffic."""
        now = time.monotonic()
        if not force and (now - self._last_stat_at) < 0.15:
            return False
        self._last_stat_at = now
        sig = self._stat_sig()
        if sig == self._sig:
            return False
        items = _load_queue(self.queue_path)
        idx = self._single_edit_locked(items)
        self._sig = sig
        if idx is None:
            self._items = items
            self._rebuild_index_locked()
            self._rows = None
            self._publish_locked()
        else:
            entry = items[idx]
            adding = idx == len(self._items)
            if adding:
                self._id_index[str(entry["id"]).upper()] = idx
            if self._rows is not None:
                self._rows[idx:idx+1] = [_encode_row(entry)]
            self._items = items
            self._publish_locked("add" if adding else "resolve", entry)
        return True

    def _build_full_sse_frame_locked(self) -> bytes:
        if self._full_frame is None:
            raw = self._snapshot_locked(False, 0, False)[1]
            self._full_frame = b"event: queue\ndata: " + raw + b"\n\n"
        return self._full_frame

    def _build_delta_sse_frame_locked(self, op: str, prev_rev: int, entry: dict) -> bytes:
        payload = json.dumps(
            {"ok": True, "op": op, "rev": self._rev, "prev_rev": prev_rev, "suggestion": entry},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return f"event: delta\ndata: {payload}\n\n".encode("utf-8")

    def _push_frame_locked(self, frame: bytes) -> None:
        if not self._subscribers:
            return
        for q in self._subscribers:
            try:
                q.put_nowait(frame)
            except queue.Full:
                # A missing delta invalidates the backlog. Send one current snapshot instead.
                while True:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
                q.put_nowait(self._build_full_sse_frame_locked())

    def _ensure_watcher_locked(self) -> None:
        if self._watcher_thread and self._watcher_thread.is_alive() and not self._watcher_stop.is_set():
            return
        stop = self._watcher_stop = threading.Event()

        def _watch() -> None:
            while not stop.wait(0.45):
                with self._lock:
                    if stop.is_set() or not self._subscribers:
                        return
                    self._sync_external_locked(force=True)

        self._watcher_thread = threading.Thread(target=_watch, name="jlc-queue-watcher", daemon=True)
        self._watcher_thread.start()

    def current_revision(self) -> int:
        with self._lock:
            self._sync_external_locked()
            return self._rev

    def snapshot_payload(self, pending_only: bool = False, limit: int = 0,
                         compress: bool = True) -> tuple[int, bytes, bytes, bool]:
        with self._lock:
            self._sync_external_locked()
            return self._snapshot_locked(pending_only, limit, compress)

    def _snapshot_locked(self, pending_only: bool, limit: int, compress: bool) -> tuple[int, bytes, bytes, bool]:
        key = (pending_only, limit if 0 < limit < len(self._items) else 0)
        cached = self._json_cache.get(key)
        if cached:
            self._cache_hits += 1
            _, raw, gz = cached
        else:
            items = [x for x in self._items if x.get("status") == "pending"] if pending_only else self._items
            total = len(items)
            if 0 < limit < total:
                items = items[-limit:]
            if items is self._items and self._rows is not None:
                header = _encode_row({"ok": True, "rev": self._rev, "count": total, "total": total})
                raw = b"".join((header[:-1], b',"suggestions":[', b",".join(self._rows), b"]}"))
            else:
                raw = _encode_row({"ok": True, "rev": self._rev, "count": len(items),
                                   "total": total, "suggestions": items})
            gz = b""
            if len(self._json_cache) >= 16:
                self._json_cache.pop(next(iter(self._json_cache)))
        if compress and not gz and len(raw) >= 512:
            gz = gzip.compress(raw, compresslevel=5)
        self._json_cache[key] = (self._rev, raw, gz)
        return self._rev, raw, gz if compress else b"", bool(cached)

    def _commit_locked(self, idx: int, entry: dict) -> tuple[int, dict]:
        """Encode only the changed row on warm writes. Publish after os.replace succeeds."""
        adding = idx == len(self._items)
        rows = self._rows.copy() if self._rows is not None else [_encode_row(it) for it in self._items]
        if adding:
            rows.append(_encode_row(entry))
        else:
            rows[idx] = _encode_row(entry)
        _write_rows(self.queue_path, rows)
        self._rows = rows
        if adding:
            self._id_index[entry["id"].upper()] = idx
            self._items.append(entry)
        else:
            self._items[idx] = entry
        self._sig = self._stat_sig()
        self._last_stat_at = time.monotonic()
        self._publish_locked("add" if adding else "resolve", entry)
        return self._rev, entry

    def add(
        self,
        text: str,
        scope: str = "sch",
        target: str = "",
        context: dict | None = None,
        priority: str = "normal",
    ) -> tuple[int, dict]:
        with self._lock:
            self._sync_external_locked(force=True)
            prio = priority if priority in ("normal", "high", "urgent") else "normal"
            entry = {
                "id": _next_sug_id(self._items),
                "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "scope": scope,
                "priority": prio,
                "target": target,
                "text": text,
                "context": context or {},
                "status": "pending",
                "reply": "",
            }
            return self._commit_locked(len(self._items), entry)

    def _remove_locked(self, indices: set[int], deleted: dict | None = None) -> None:
        # Stage the entire edit before changing either the published queue or its row cache.
        items = [item for i, item in enumerate(self._items) if i not in indices]
        if self._rows is None:
            rows = [_encode_row(item) for item in items]
        else:
            rows = [row for i, row in enumerate(self._rows) if i not in indices]
        _write_rows(self.queue_path, rows)
        self._items, self._rows = items, rows
        self._rebuild_index_locked()
        self._sig = self._stat_sig()
        self._last_stat_at = time.monotonic()
        self._publish_locked("delete" if deleted else "", deleted)

    def delete(self, sug_id: str) -> tuple[int, str | None]:
        with self._lock:
            self._sync_external_locked(force=True)
            idx = self._id_index.get(sug_id.upper())
            if idx is None:
                return self._rev, None
            removed = self._items[idx]
            self._remove_locked({idx}, removed)
            return self._rev, removed["id"]

    def clear(self, status: str = "resolved") -> tuple[int, int]:
        with self._lock:
            self._sync_external_locked(force=True)
            states = {"applied", "rejected"} if status == "resolved" else {status}
            remove = {i for i, it in enumerate(self._items) if status == "all" or it.get("status") in states}
            if remove:
                self._remove_locked(remove)
            return self._rev, len(remove)

    def resolve(self, sug_id: str, status: str, reply: str) -> tuple[int, dict | None]:
        with self._lock:
            self._sync_external_locked(force=True)
            idx = self._id_index.get(sug_id.upper())
            if idx is None:
                return self._rev, None
            entry = dict(self._items[idx], status=status, reply=reply,
                         resolved_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
            return self._commit_locked(idx, entry)

    def subscribe(self) -> tuple[queue.Queue[bytes], bytes]:
        with self._lock:
            self._sync_external_locked(force=True)
            q: queue.Queue[bytes] = queue.Queue(maxsize=32)
            self._subscribers.add(q)
            self._ensure_watcher_locked()
            return q, self._build_full_sse_frame_locked()

    def unsubscribe(self, q: queue.Queue[bytes]) -> None:
        with self._lock:
            self._subscribers.discard(q)
            if not self._subscribers:
                self._watcher_stop.set()

    def close_all(self) -> None:
        with self._lock:
            self._watcher_stop.set()
            for q in self._subscribers:
                while True:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
                q.put_nowait(b"")
            self._subscribers.clear()

    def metrics(self) -> dict:
        with self._lock:
            return {
                "version": WORKBENCH_VERSION,
                "rev": self._rev,
                "count": len(self._items),
                "sse_clients": len(self._subscribers),
                "cache_hits": self._cache_hits,
                "delta_pushes": self._delta_pushes,
                "uptime_s": round(time.time() - self._started_at, 2),
            }


class FastBridgeServer(ThreadingHTTPServer):
    """Low-latency ThreadingHTTPServer with instant SSE teardown & socket reuse."""

    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 64

    def shutdown(self) -> None:
        store = getattr(self.RequestHandlerClass, "_queue_store", None)
        if store is not None:
            store.close_all()
        super().shutdown()


def pack_eext(out_path: Path, bridge_url: str = "http://127.0.0.1:8766") -> dict:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    iframe_html = build_iframe_html(bridge_url)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("extension.json", json.dumps(EXTENSION_JSON, indent=2, ensure_ascii=False) + "\n")
        zf.writestr("dist/index.js", DIST_INDEX_JS)
        zf.writestr("iframe/index.html", iframe_html)
        zf.writestr("images/logo.png", _make_logo_png(128))
        zf.writestr("LICENSE", "MIT License\n")
        zf.writestr(
            "README.md",
            f"# AI 硬件工作台 (eda-concept-to-fab v{WORKBENCH_VERSION})\n\n"
            "Import this `.eext` file into JLCEDA Pro -> Settings -> Extensions -> Import Extension.\n",
        )
    return {
        "passed": True,
        "out": str(out_path),
        "uuid": EXTENSION_UUID,
        "version": WORKBENCH_VERSION,
        "bridge_url": bridge_url,
    }


def make_bridge_handler(queue_path: Path, bridge_url: str):
    preview_bytes = build_iframe_html(bridge_url).encode("utf-8")
    preview_gzip = gzip.compress(preview_bytes, compresslevel=6)
    html_etag = f'"html-{hashlib.sha256(preview_bytes).hexdigest()[:12]}"'
    store = _QueueStore(queue_path)

    class BridgeHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True  # Sets TCP_NODELAY: eliminates Windows 40ms loopback stalls
        _queue_store = store

        def _cors(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, If-None-Match")
            self.send_header("Access-Control-Expose-Headers", "ETag, X-Cache, X-Rev")

        def _send_bytes(
            self,
            raw: bytes,
            content_type: str,
            code: int = 200,
            etag: str | None = None,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            if etag:
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            if raw:
                self.wfile.write(raw)

        def _send_json(self, obj: dict, code: int = 200, etag: str | None = None) -> None:
            raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self._send_bytes(raw, "application/json; charset=utf-8", code=code, etag=etag)

        def _send_not_modified(self, etag: str) -> None:
            self.send_response(304)
            self._cors()
            self.send_header("ETag", etag)
            self.send_header("X-Cache", "HIT-304")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            wants_gzip = "gzip" in self.headers.get("Accept-Encoding", "").lower()

            if path in ("/", "/iframe/index.html"):
                if self.headers.get("If-None-Match") == html_etag:
                    self._send_not_modified(html_etag)
                    return
                if wants_gzip:
                    self._send_bytes(
                        preview_gzip,
                        "text/html; charset=utf-8",
                        etag=html_etag,
                        extra_headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"},
                    )
                else:
                    self._send_bytes(preview_bytes, "text/html; charset=utf-8", etag=html_etag)
                return

            if path == "/api/health":
                m = store.metrics()
                m.update({"ok": True, "queue": str(queue_path), "time": time.time()})
                self._send_json(m)
                return

            if path == "/api/suggestions":
                pending_only = qs.get("pending", ["0"])[0] == "1"
                lim_str = qs.get("limit", ["0"])[0]
                limit = int(lim_str) if lim_str.isdigit() else 0
                since_str = qs.get("since_rev", [""])[0]
                validator = self.headers.get("If-None-Match")
                if validator or since_str:
                    rev = store.current_revision()
                    etag = f'"rev-{rev}"'
                    if validator == etag:
                        self._send_not_modified(etag)
                        return
                    if since_str == str(rev):
                        self._send_json({"ok": True, "rev": rev, "unchanged": True}, etag=etag)
                        return
                rev, raw, gz, hit = store.snapshot_payload(pending_only, limit, compress=wants_gzip)
                etag = f'"rev-{rev}"'
                hdrs = {"X-Cache": "HIT" if hit else "MISS", "X-Rev": str(rev), "Vary": "Accept-Encoding"}
                if wants_gzip and gz:
                    hdrs["Content-Encoding"] = "gzip"
                    self._send_bytes(gz, "application/json; charset=utf-8", etag=etag, extra_headers=hdrs)
                else:
                    self._send_bytes(raw, "application/json; charset=utf-8", etag=etag, extra_headers=hdrs)
                return

            if path == "/api/events":
                self.close_connection = True
                sub_q, init_frame = store.subscribe()
                self.send_response(200)
                self._cors()
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                try:
                    self.wfile.write(init_frame)
                    self.wfile.flush()
                    while not getattr(self.server, "_BaseServer__shutdown_request", False):
                        try:
                            frame = sub_q.get(timeout=15.0)
                            if not frame:  # Clean server shutdown sentinel
                                break
                            self.wfile.write(frame)
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": heartbeat\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
                finally:
                    store.unsubscribe(sub_q)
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
                rev, entry = store.add(
                    text=text,
                    scope=str(data.get("scope") or "sch"),
                    target=str(data.get("target") or ""),
                    context=data.get("context") if isinstance(data.get("context"), dict) else {},
                    priority=str(data.get("priority") or "normal"),
                )
                self._send_json({"ok": True, "rev": rev, "suggestion": entry}, code=201, etag=f'"rev-{rev}"')
                return

            if self.path == "/api/resolve":
                rev, updated = store.resolve(
                    sug_id=str(data.get("id") or ""),
                    status=str(data.get("status") or "applied"),
                    reply=str(data.get("reply") or ""),
                )
                if not updated:
                    self._send_json({"ok": False, "error": "Suggestion ID not found"}, code=404)
                    return
                self._send_json({"ok": True, "rev": rev, "suggestion": updated}, etag=f'"rev-{rev}"')
                return

            if self.path == "/api/delete":
                rev, removed_id = store.delete(sug_id=str(data.get("id") or ""))
                if not removed_id:
                    self._send_json({"ok": False, "error": "Suggestion ID not found"}, code=404)
                    return
                self._send_json({"ok": True, "rev": rev, "deleted": removed_id}, etag=f'"rev-{rev}"')
                return

            if self.path == "/api/clear":
                rev, removed = store.clear(status=str(data.get("status") or "resolved"))
                self._send_json({"ok": True, "rev": rev, "removed": removed}, etag=f'"rev-{rev}"')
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

    p_srv = sub.add_parser("serve", help="Run CORS-enabled HTTP/1.1 + TCP_NODELAY + SSE delta bridge server")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8766)
    p_srv.add_argument("--queue", type=Path, default=Path("eda_workbench_queue.json"))

    p_add = sub.add_parser("add", help="Append a user modification suggestion to the queue")
    p_add.add_argument("--queue", type=Path, default=Path("eda_workbench_queue.json"))
    p_add.add_argument("--scope", choices=("sch", "pcb", "eco", "bom"), default="sch")
    p_add.add_argument("--priority", choices=("normal", "high", "urgent"), default="normal")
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
            print(f"[jlc-bridge:pack] PASS | Built JLCEDA Pro extension v{WORKBENCH_VERSION} -> {args.out} (uuid={res['uuid']})")
        return 0

    if args.cmd == "serve":
        url = f"http://{args.host}:{args.port}"
        srv = FastBridgeServer((args.host, args.port), make_bridge_handler(args.queue, url))
        print(f"[jlc-bridge:serve] High-perf TCP_NODELAY + SSE delta bridge v{WORKBENCH_VERSION} running at {url} | queue={args.queue}")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
        return 0

    if args.cmd == "add":
        entry = add_suggestion(args.queue, text=args.text, scope=args.scope, target=args.target, priority=args.priority)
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
